"""Central download/processing engine shared by CLI and UI.

This module centralizes the per-row download, conversion and tagging
logic so the CLI and Streamlit UI share one implementation.
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from typing import Any

import requests
import pandas as pd
from requests.adapters import HTTPAdapter

from . import config
from .download import download_imgur_page_music, download_stream_to_file
from .links import fix_link, is_imgur_page_link, is_unsupported_page_link
from .media import apply_metadata, convert_wav_to_flac, normalize_mp3_sample_rate
from .naming import (
    clean_filename,
    clean_song_title,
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


def _resolve_download_workers(settings: Any | None) -> int:
    """Return the bounded worker count to use for downloads."""
    configured = getattr(settings, "download_workers", None)
    if configured is None:
        configured = getattr(config, "DOWNLOAD_WORKERS", 1)

    try:
        workers = int(configured)
    except Exception:
        workers = 1

    return max(1, workers)


def _create_download_session(max_workers: int) -> requests.Session:
    """Create a requests session with a connection pool sized for the worker count."""
    session = requests.Session()
    pool_size = max(2, max_workers + 1)
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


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
    download_workers = min(total_rows or 1, _resolve_download_workers(settings))
    artist_folder = sanitize_folder_name(artist_name)
    artist_dir = os.path.join(base_folder, artist_folder)
    new_dir = os.path.join(artist_dir, config.NEW_FOLDER)
    os.makedirs(new_dir, exist_ok=True)

    saved_count = skipped_count = failed_count = 0
    failed_records: list[dict[str, Any]] = []
    logs: list[str] = []
    cancelled = False
    completed_rows = 0
    state_lock = Lock()

    def emit(event_type: str, **payload: Any) -> None:
        message = f"[{event_type}] {payload}"
        with state_lock:
            logs.append(message)
        if job is not None:
            try:
                job.queue.put({"type": event_type, **payload})
            except Exception:
                pass
        else:
            _default_emit(event_type, **payload)

    def _set_cancelled(message: str) -> None:
        nonlocal cancelled
        with state_lock:
            if cancelled:
                return
            cancelled = True
        emit("log", message=message)

    def _mark_row_complete() -> None:
        nonlocal completed_rows
        with state_lock:
            completed_rows += 1
            current = completed_rows
        emit("progress", current=current, total=total_rows)

    def _download_row(index: int, row_data: dict[str, Any]) -> None:
        nonlocal saved_count, skipped_count, failed_count

        if job is not None and getattr(job, "cancel_event", None) and job.cancel_event.is_set():
            _set_cancelled("Cancellation requested. Stopping before the next row.")
            _mark_row_complete()
            return

        era = sanitize_folder_name(str(row_data[era_col]))
        raw_title = str(row_data[name_col])
        clean_title = clean_song_title(raw_title)

        candidate_links = _extract_candidate_links(str(row_data[links_col]))

        if not candidate_links:
            with state_lock:
                skipped_count += 1
            emit("log", message=f"[{index}/{total_rows}] Skipped empty link for: {clean_title}")
            _mark_row_complete()
            return

        target_dir = os.path.join(new_dir, era)
        legacy_dir = os.path.join(artist_dir, era)
        os.makedirs(target_dir, exist_ok=True)
        os.makedirs(legacy_dir, exist_ok=True)

        row_succeeded = False
        row_errors: list[str] = []

        for link_idx, candidate in enumerate(candidate_links, start=1):
            if job is not None and getattr(job, "cancel_event", None) and job.cancel_event.is_set():
                _set_cancelled("Cancellation requested. Stopping before the next row.")
                break

            link = fix_link(candidate)
            if not link:
                row_errors.append(f"Link {link_idx}: invalid after normalization")
                continue

            if is_imgur_page_link(link):
                title_hint = clean_filename(clean_title)

                try:
                    emit("log", message=f"[{index}/{total_rows}] Resolving Imgur page (candidate {link_idx}/{len(candidate_links)}): {link}")
                    download_result = download_imgur_page_music(
                        link,
                        target_dir=target_dir,
                        filename_hint=title_hint,
                        existing_dirs=[target_dir, legacy_dir],
                        session=session,
                    )
                    if not download_result:
                        row_errors.append(f"Link {link_idx}: Failed to resolve Imgur link")
                        continue

                    save_path, downloaded = download_result
                    if not downloaded:
                        with state_lock:
                            skipped_count += 1
                        emit("log", message=f"[{index}/{total_rows}] Already downloaded: {save_path}")
                        row_succeeded = True
                        break

                    if job is not None and getattr(job, "cancel_event", None) and job.cancel_event.is_set():
                        _set_cancelled("Cancellation requested after resolving Imgur page.")
                        break

                    save_path = convert_wav_to_flac(save_path)
                    if normalize_flag:
                        save_path = normalize_mp3_sample_rate(save_path)
                    apply_metadata(save_path, clean_title, artist_name, era, genre)
                    with state_lock:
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

            try:
                emit("log", message=f"[{index}/{total_rows}] Downloading (candidate {link_idx}/{len(candidate_links)}): {link}")
                download_result = download_stream_to_file(
                    link,
                    target_dir=target_dir,
                    existing_dirs=[target_dir, legacy_dir],
                    session=session,
                )

                if not download_result:
                    row_errors.append(f"Link {link_idx}: non-audio or unsupported")
                    continue

                save_path, downloaded = download_result
                if not downloaded:
                    with state_lock:
                        skipped_count += 1
                    emit("log", message=f"[{index}/{total_rows}] Already downloaded: {save_path}")
                    row_succeeded = True
                    break

                if job is not None and getattr(job, "cancel_event", None) and job.cancel_event.is_set():
                    _set_cancelled("Cancellation requested after download completed.")
                    break

                save_path = convert_wav_to_flac(save_path)
                if normalize_flag:
                    save_path = normalize_mp3_sample_rate(save_path)
                apply_metadata(save_path, clean_title, artist_name, era, genre)
                with state_lock:
                    saved_count += 1
                emit("log", message=f"[{index}/{total_rows}] Saved: {save_path}")
                row_succeeded = True
                break
            except Exception as exc:
                row_errors.append(f"Link {link_idx}: {exc}")
                continue

        if not row_succeeded:
            if cancelled:
                _mark_row_complete()
                return
            with state_lock:
                failed_count += 1
                failed_records.append(row_data)
            error_summary = " | ".join(row_errors) if row_errors else "All links failed"
            emit("log", message=f"[X] [{index}/{total_rows}] {error_summary}")

        _mark_row_complete()

    emit("progress", current=0, total=total_rows)
    emit("log", message=f"Starting run for {total_rows} rows")

    row_records = list(rows.to_dict(orient="records"))

    with _create_download_session(download_workers) as session:
        if download_workers <= 1 or total_rows <= 1:
            for index, row_data in enumerate(row_records, start=1):
                _download_row(index, row_data)
        else:
            with ThreadPoolExecutor(max_workers=download_workers) as executor:
                futures = [
                    executor.submit(_download_row, index, row_data)
                    for index, row_data in enumerate(row_records, start=1)
                ]
                for future in as_completed(futures):
                    future.result()

    emit("progress", current=completed_rows if cancelled else total_rows, total=total_rows)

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
