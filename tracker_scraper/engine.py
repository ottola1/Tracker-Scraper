"""Central download/processing engine shared by CLI and UI.

This module centralizes the per-row download, conversion and tagging
logic so the CLI and Streamlit UI share one implementation.
"""
from __future__ import annotations

import os
from typing import Any
import pandas as pd

from . import config
from .download import download_imgur_page_music, download_stream_to_file, get_filename_from_link
from .links import fix_link, is_imgur_page_link, is_unsupported_page_link
from .media import apply_metadata, convert_wav_to_flac, normalize_mp3_sample_rate
from .naming import (
    clean_filename,
    clean_song_title,
    find_existing_audio_file_in_dirs,
    sanitize_folder_name,
)


def _default_emit(event_type: str, **payload: Any) -> None:
    if event_type == "log":
        print(payload.get("message", ""))
    elif event_type == "progress":
        current = payload.get("current")
        total = payload.get("total")
        #print(f"Progress: {current}/{total}")


def _extract_candidate_links(cell_value: str) -> list[str]:
    """Extract potential links from a cell that may contain multiple lines.
    
    Filters for lines that look like URLs (start with http:// or https://).
    Returns list of stripped, non-empty candidates in order.
    """
    if not isinstance(cell_value, str):
        return []
    
    candidates = []
    for line in cell_value.split('\n'):
        stripped = line.strip()
        if stripped and (stripped.startswith('http://') or stripped.startswith('https://')):
            candidates.append(stripped)
    
    return candidates


def download_rows(
    rows: pd.DataFrame,
    columns: dict[str, str],
    settings: Any | None = None,
    job: Any | None = None,
) -> dict[str, Any]:
    """Process rows: download, convert and tag.

    - `settings` may be a dataclass/object with attributes used below (used by Streamlit).
      If None, fall back to values in `config`.
    - `job` is an optional object used by the Streamlit UI which provides `.queue`
      and `.cancel_event`. If provided this function will emit events into `job.queue`
      using the same shape as the existing UI code expects.
    """
    era_col = columns["era"]
    links_col = columns["links"]
    name_col = columns["name"]

    # resolve settings
    artist_name = getattr(settings, "artist_name", None) or config.ARTIST_NAME or "Unknown Artist"
    genre = getattr(settings, "genre", None) or config.GENRE or ""
    base_folder = getattr(settings, "base_folder", None) or config.BASE_FOLDER or "songs"
    normalize_flag = getattr(settings, "normalize_mp3_sample_rate", None)
    if normalize_flag is None:
        normalize_flag = config.NORMALIZE_MP3_SAMPLE_RATE
    unsupported_hosts = getattr(settings, "unsupported_page_hosts", None)

    total_rows = len(rows)
    artist_folder = sanitize_folder_name(artist_name)
    artist_dir = os.path.join(base_folder, artist_folder)
    new_dir = os.path.join(artist_dir, config.NEW_FOLDER)
    os.makedirs(new_dir, exist_ok=True)

    saved_count = skipped_count = failed_count = 0
    failed_records: list[dict[str, Any]] = []
    logs: list[str] = []
    cancelled = False

    def emit(event_type: str, **payload: Any) -> None:
        logs.append(f"[{event_type}] {payload}")
        if job is not None:
            try:
                job.queue.put({"type": event_type, **payload})
            except Exception:
                pass
        else:
            _default_emit(event_type, **payload)

    emit("progress", current=0, total=total_rows)
    emit("log", message=f"Starting run for {total_rows} rows")

    for index, (_, row) in enumerate(rows.iterrows(), start=1):
        # cancellation hook
        if job is not None and getattr(job, "cancel_event", None) and job.cancel_event.is_set():
            cancelled = True
            emit("log", message="Cancellation requested. Stopping before the next row.")
            break

        emit("progress", current=index - 1, total=total_rows)

        era = sanitize_folder_name(str(row[era_col]))
        raw_title = str(row[name_col])
        clean_title = clean_song_title(raw_title)

        # Extract candidate links from cell (may have multiple lines).
        candidate_links = _extract_candidate_links(str(row[links_col]))
        
        if not candidate_links:
            skipped_count += 1
            emit("log", message=f"[{index}/{total_rows}] Skipped empty link for: {clean_title}")
            continue

        target_dir = os.path.join(new_dir, era)
        legacy_dir = os.path.join(artist_dir, era)
        os.makedirs(target_dir, exist_ok=True)
        os.makedirs(legacy_dir, exist_ok=True)

        # Try each candidate link in order until one succeeds.
        row_succeeded = False
        row_errors: list[str] = []

        for link_idx, candidate in enumerate(candidate_links, start=1):
            link = fix_link(candidate)
            if not link:
                row_errors.append(f"Link {link_idx}: invalid after normalization")
                continue

            if is_imgur_page_link(link):
                title_hint = clean_filename(clean_title)
                existing_path = find_existing_audio_file_in_dirs([target_dir, legacy_dir], title_hint)
                if existing_path:
                    skipped_count += 1
                    emit("log", message=f"[{index}/{total_rows}] Already downloaded: {existing_path}")
                    row_succeeded = True
                    break

                try:
                    emit("log", message=f"[{index}/{total_rows}] Resolving Imgur page (candidate {link_idx}/{len(candidate_links)}): {link}")
                    save_path = download_imgur_page_music(
                        link, target_dir=target_dir, filename_hint=title_hint
                    )
                    if not save_path:
                        row_errors.append(f"Link {link_idx}: Failed to resolve Imgur link")
                        continue

                    if job is not None and getattr(job, "cancel_event", None) and job.cancel_event.is_set():
                        cancelled = True
                        emit("log", message="Cancellation requested after resolving Imgur page.")
                        break

                    save_path = convert_wav_to_flac(save_path)
                    if normalize_flag:
                        save_path = normalize_mp3_sample_rate(save_path)
                    apply_metadata(save_path, clean_title, artist_name, era, genre)
                    saved_count += 1
                    emit("log", message=f"[{index}/{total_rows}] Saved: {save_path}")
                    row_succeeded = True
                    break
                except Exception as exc:
                    row_errors.append(f"Link {link_idx}: {exc}")
                continue

            if is_unsupported_page_link(link, unsupported_hosts):
                row_errors.append(f"Link {link_idx}: unsupported host")
                continue

            filename = clean_filename(get_filename_from_link(link))
            if not filename:
                row_errors.append(f"Link {link_idx}: non-audio or unsupported")
                continue

            existing_path = find_existing_audio_file_in_dirs([target_dir, legacy_dir], filename)
            if existing_path:
                skipped_count += 1
                emit("log", message=f"[{index}/{total_rows}] Already downloaded: {existing_path}")
                row_succeeded = True
                break

            save_path = os.path.join(target_dir, filename)

            try:
                emit("log", message=f"[{index}/{total_rows}] Downloading (candidate {link_idx}/{len(candidate_links)}): {link}")
                download_stream_to_file(link, save_path)

                if job is not None and getattr(job, "cancel_event", None) and job.cancel_event.is_set():
                    cancelled = True
                    emit("log", message="Cancellation requested after download completed.")
                    break

                save_path = convert_wav_to_flac(save_path)
                if normalize_flag:
                    save_path = normalize_mp3_sample_rate(save_path)
                apply_metadata(save_path, clean_title, artist_name, era, genre)
                saved_count += 1
                emit("log", message=f"[{index}/{total_rows}] Saved: {save_path}")
                row_succeeded = True
                break
            except Exception as exc:
                row_errors.append(f"Link {link_idx}: {exc}")
                continue

        # If all candidates failed, log errors and count as failed.
        if not row_succeeded:
            if cancelled:
                break
            failed_count += 1
            failed_records.append(row.to_dict())
            error_summary = " | ".join(row_errors) if row_errors else "All links failed"
            emit("log", message=f"[X] [{index}/{total_rows}] {error_summary}")

    emit("progress", current=total_rows if not cancelled else max(0, saved_count + skipped_count + failed_count), total=total_rows)

    summary = {
        "saved": saved_count,
        "skipped": skipped_count,
        "failed": failed_count,
        "cancelled": cancelled,
        "total_rows": total_rows,
        "failed_records": failed_records,
        "log_lines": logs,
    }
    emit("log", message=(f"Run complete. Saved: {saved_count} | Skipped: {skipped_count} | Failed: {failed_count}" + (" | Cancelled" if cancelled else "")))
    return summary
