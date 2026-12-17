"""Streamlit UI for the tracker scraper workflow."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from functools import partial
from queue import Empty, Queue
from threading import Event, Thread
from typing import Any

import pandas as pd
import streamlit as st

from tracker_scraper.config import (
    ALLOWED_PORTIONS,
    ALLOWED_QUALITIES,
    ARTIST_NAME,
    BASE_FOLDER,
    COLUMN_SELECTORS,
    USE_COVERS,
    DOWNLOAD_WORKERS,
    GENRE,
    INVALID_LINK_PLACEHOLDERS,
    NORMALIZE_MP3_SAMPLE_RATE,
    SELECTED_ERAS,
    SHEET_ID,
    SHEET_NAME,
)
from tracker_scraper.links import DEFAULT_UNSUPPORTED_PAGE_HOSTS, is_placeholder_link
from tracker_scraper.sheet import (
    fetch_sheet_data,
    filter_rows,
    format_era_selection,
    get_column_mapping,
    normalize_era_selection,
    normalize_invalid_link_placeholders,
)
from tracker_scraper.engine import download_rows, format_summary, retry_rows


PROFILE_FILE = os.path.join(os.path.dirname(__file__), "streamlit_profile.json")


@dataclass
class AppSettings:
    sheet_id: str
    sheet_name: str
    artist_name: str
    genre: str
    base_folder: str
    download_workers: int
    normalize_mp3_sample_rate: bool
    selected_eras: list[str] | None
    invalid_link_placeholders: set[str]
    allowed_portions: list[str]
    allowed_qualities: list[str]
    unsupported_page_hosts: set[str]
    column_selectors: dict[str, int | str]
    use_covers: bool


@dataclass
class DownloadJob:
    label: str
    queue: Queue[dict[str, Any]]
    cancel_event: Event
    thread: Thread | None = None
    result: dict[str, Any] | None = None
    finalized: bool = False


def _default_profile() -> dict[str, Any]:
    return {
        "sheet_id": SHEET_ID,
        "sheet_name": SHEET_NAME,
        "artist_name": ARTIST_NAME,
        "genre": GENRE,
        "base_folder": BASE_FOLDER,
        "use_covers": USE_COVERS,
        "download_workers": DOWNLOAD_WORKERS,
        "normalize_mp3_sample_rate": NORMALIZE_MP3_SAMPLE_RATE,
        "selected_eras": [] if SELECTED_ERAS is None else list(SELECTED_ERAS),
        "invalid_link_placeholders": sorted(INVALID_LINK_PLACEHOLDERS),
        "allowed_portions": list(ALLOWED_PORTIONS),
        "allowed_qualities": list(ALLOWED_QUALITIES),
        "unsupported_page_hosts": sorted(DEFAULT_UNSUPPORTED_PAGE_HOSTS),
        "column_era": COLUMN_SELECTORS["era"],
        "column_name": COLUMN_SELECTORS["name"],
        "column_portion": COLUMN_SELECTORS["portion"],
        "column_quality": COLUMN_SELECTORS["quality"],
        "column_links": COLUMN_SELECTORS["links"],
    }


def _load_profile() -> dict[str, Any]:
    profile = _default_profile()
    if not os.path.exists(PROFILE_FILE):
        return profile

    try:
        with open(PROFILE_FILE, "r", encoding="utf-8") as file_handle:
            saved = json.load(file_handle)
    except Exception:
        return profile

    if isinstance(saved, dict):
        profile.update(saved)
    return profile


def _save_profile(settings: AppSettings) -> None:
    profile = {
        "sheet_id": settings.sheet_id,
        "sheet_name": settings.sheet_name,
        "artist_name": settings.artist_name,
        "genre": settings.genre,
        "base_folder": settings.base_folder,
        "use_covers": settings.use_covers,
        "download_workers": settings.download_workers,
        "normalize_mp3_sample_rate": settings.normalize_mp3_sample_rate,
        "selected_eras": settings.selected_eras or [],
        "invalid_link_placeholders": sorted(settings.invalid_link_placeholders),
        "allowed_portions": settings.allowed_portions,
        "allowed_qualities": settings.allowed_qualities,
        "unsupported_page_hosts": sorted(settings.unsupported_page_hosts),
        "column_era": settings.column_selectors["era"],
        "column_name": settings.column_selectors["name"],
        "column_portion": settings.column_selectors["portion"],
        "column_quality": settings.column_selectors["quality"],
        "column_links": settings.column_selectors["links"],
    }

    try:
        with open(PROFILE_FILE, "w", encoding="utf-8") as file_handle:
            json.dump(profile, file_handle, indent=2, ensure_ascii=True)
    except Exception:
        pass


def _parse_csv_list(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _parse_column_selector(value: str) -> int | str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("Column selector cannot be empty.")
    if stripped.lstrip("-").isdigit():
        return int(stripped)
    return stripped


def _selector_to_string(value: int | str) -> str:
    return str(value)


def _normalize_hosts(values: list[str]) -> set[str]:
    return {value.strip().casefold() for value in values if value.strip()}


def _truncate_label(value: str, max_length: int = 35) -> str:
    return value[:max_length]


def _initialize_state() -> None:
    profile = _load_profile()
    for key, value in profile.items():
        if key not in st.session_state:
            st.session_state[key] = value

    widget_defaults = {
        "normalize_mp3_sample_rate": bool(profile["normalize_mp3_sample_rate"]),
        "allowed_portions_text": ", ".join(profile["allowed_portions"]),
        "allowed_qualities_text": ", ".join(profile["allowed_qualities"]),
        "invalid_link_placeholders_text": ", ".join(profile["invalid_link_placeholders"]),
        "selected_eras_text": ", ".join(profile["selected_eras"]),
        "unsupported_page_hosts_text": ", ".join(profile["unsupported_page_hosts"]),
        "column_era": _selector_to_string(profile["column_era"]),
        "column_name": _selector_to_string(profile["column_name"]),
        "column_portion": _selector_to_string(profile["column_portion"]),
        "column_quality": _selector_to_string(profile["column_quality"]),
        "column_links": _selector_to_string(profile["column_links"]),
    }
    for key, value in widget_defaults.items():
        if key not in st.session_state or not isinstance(st.session_state[key], str):
            st.session_state[key] = value

    st.session_state.setdefault("preview_rows", None)
    st.session_state.setdefault("preview_columns", None)
    st.session_state.setdefault("preview_stats", None)
    st.session_state.setdefault("last_run_result", None)
    st.session_state.setdefault("log_lines", [])
    st.session_state.setdefault("download_job", None)


def _current_settings() -> AppSettings:
    selected_eras_raw = _parse_csv_list(str(st.session_state.get("selected_eras_text", "")))
    invalid_placeholders_raw = _parse_csv_list(
        str(st.session_state.get("invalid_link_placeholders_text", ""))
    )
    unsupported_hosts_raw = _parse_csv_list(
        str(st.session_state.get("unsupported_page_hosts_text", ""))
    )

    artist = str(st.session_state.get("artist_name", ARTIST_NAME)).strip() or "Unknown Artist"
    return AppSettings(
        sheet_id=str(st.session_state.get("sheet_id", SHEET_ID)).strip(),
        sheet_name=str(st.session_state.get("sheet_name", SHEET_NAME)).strip(),
        artist_name=artist,
        use_covers=st.session_state.use_covers,
        genre=str(st.session_state.get("genre", GENRE)).strip(),
        base_folder=str(st.session_state.get("base_folder", BASE_FOLDER)).strip() or "songs",
        download_workers=max(1, int(st.session_state.get("download_workers", DOWNLOAD_WORKERS))),
        normalize_mp3_sample_rate=bool(st.session_state.get("normalize_mp3_sample_rate", NORMALIZE_MP3_SAMPLE_RATE)),
        selected_eras=selected_eras_raw or None,
        invalid_link_placeholders=_normalize_hosts(invalid_placeholders_raw),
        allowed_portions=_parse_csv_list(str(st.session_state.get("allowed_portions_text", ""))),
        allowed_qualities=_parse_csv_list(str(st.session_state.get("allowed_qualities_text", ""))),
        unsupported_page_hosts=_normalize_hosts(unsupported_hosts_raw),
        column_selectors={
            "era": _parse_column_selector(str(st.session_state.get("column_era", 0))),
            "name": _parse_column_selector(str(st.session_state.get("column_name", 1))),
            "portion": _parse_column_selector(str(st.session_state.get("column_portion", 7))),
            "quality": _parse_column_selector(str(st.session_state.get("column_quality", 8))),
            "links": _parse_column_selector(str(st.session_state.get("column_links", -1))),
        },
    )


def _build_sidebar() -> AppSettings:
    st.sidebar.header("Settings")

    st.sidebar.text_input("Sheet ID", key="sheet_id")
    st.sidebar.text_input("Sheet Name", key="sheet_name")

    st.sidebar.text_input("Artist", key="artist_name")
    st.sidebar.text_input("Genre", key="genre")
    st.sidebar.text_input("Base Folder", key="base_folder")
    st.sidebar.checkbox("Use local album covers", key="use_covers")
    st.sidebar.number_input(
        "Download Workers",
        min_value=1,
        max_value=16,
        step=1,
        key="download_workers",
        help="Set to 1 for sequential downloads, or a small number like 3-5 for bounded parallelism.",
    )
    st.sidebar.checkbox(
        "Normalize MP3s and lossy M4As to 44100 Hz",
        key="normalize_mp3_sample_rate",
        help="MP3s are only re-encoded if needed. AAC M4A files are converted to MP3. ALAC M4A files are left alone.",
    )

    st.sidebar.subheader("Filters")
    st.sidebar.text_area(
        "Allowed Portions (comma-separated)",
        key="allowed_portions_text",
        height=90,
    )
    st.sidebar.text_area(
        "Allowed Qualities (comma-separated)",
        key="allowed_qualities_text",
        height=90,
    )
    st.sidebar.text_area(
        "Invalid Link Placeholders (comma-separated)",
        key="invalid_link_placeholders_text",
        height=80,
    )
    st.sidebar.text_input(
        "Selected Eras (comma-separated, blank = all)",
        key="selected_eras_text",
    )

    st.sidebar.subheader("Link Classification")
    st.sidebar.text_area(
        "Unsupported Page Hosts (comma-separated)",
        key="unsupported_page_hosts_text",
        height=80,
    )

    st.sidebar.subheader("Column Selectors")
    st.sidebar.text_input("Era", key="column_era")
    st.sidebar.text_input("Name", key="column_name")
    st.sidebar.text_input("Portion", key="column_portion")
    st.sidebar.text_input("Quality", key="column_quality")
    st.sidebar.text_input("Links", key="column_links")

    return _current_settings()


def _build_filtered_rows(settings: AppSettings) -> tuple[pd.DataFrame, dict[str, str], dict[str, int]]:
    df = fetch_sheet_data(settings.sheet_id, settings.sheet_name)
    columns = get_column_mapping(df, settings.column_selectors)

    era_col = columns["era"]
    links_col = columns["links"]

    filtered = filter_rows(df, columns, settings.allowed_portions, settings.allowed_qualities)

    invalid_link_placeholders = normalize_invalid_link_placeholders(
        settings.invalid_link_placeholders
    )
    placeholder_rows = filtered[links_col].astype(str).apply(
        lambda link: is_placeholder_link(link, invalid_link_placeholders)
    )
    placeholder_count = int(placeholder_rows.sum())
    if placeholder_count:
        filtered = filtered[~placeholder_rows].reset_index(drop=True)

    selected_eras = normalize_era_selection(settings.selected_eras)
    if selected_eras:
        filtered = filtered[
            filtered[era_col].astype(str).str.strip().str.casefold().isin(selected_eras)
        ].reset_index(drop=True)

    stats = {
        "loaded_rows": len(df),
        "filtered_rows": len(filtered),
        "placeholder_skipped": placeholder_count,
    }
    return filtered, columns, stats


def _start_job(operation, label: str) -> None:
    current = st.session_state.get("download_job")
    if current and current.thread and current.thread.is_alive():
        st.warning("A download is already running.")
        return

    job = DownloadJob(label=label, queue=Queue(), cancel_event=Event())

    def run() -> None:
        try:
            job.result = operation(job=job)
        except Exception as exc:
            job.result = {"fatal_error": str(exc)}

    job.thread = Thread(target=run, daemon=True)
    st.session_state.download_job = job
    st.session_state.log_lines = []
    st.session_state.last_run_result = None
    st.session_state.run_progress_current = 0
    st.session_state.run_progress_total = 0
    job.thread.start()


def _drain_job_events() -> None:
    job = st.session_state.get("download_job")
    if not job:
        return

    while True:
        try:
            event = job.queue.get_nowait()
        except Empty:
            break

        event_type = event.get("type")
        if event_type == "log":
            st.session_state.log_lines.append(str(event.get("message", "")))
        elif event_type == "progress":
            st.session_state["run_progress_current"] = int(event.get("current", 0))
            st.session_state["run_progress_total"] = int(event.get("total", 0))


def _finalize_completed_job() -> None:
    job = st.session_state.get("download_job")
    if not job or job.finalized or (job.thread and job.thread.is_alive()):
        return

    result = job.result or {}
    st.session_state.last_run_result = result
    st.session_state.log_lines = result.get("log_lines", st.session_state.get("log_lines", []))
    job.finalized = True


def _render_log_panel() -> None:
    st.subheader("Run Log")
    log_text = "\n".join(st.session_state.get("log_lines", []))
    st.code(log_text or "No log output yet.", language="text")


def main() -> None:
    st.set_page_config(page_title="Tracker Scraper", page_icon="🎵", layout="wide")
    _initialize_state()

    st.title("Tracker Scraper")
    st.caption("Preview tracker rows, then download and tag matched songs.")

    settings = _build_sidebar()
    _save_profile(settings)

    _drain_job_events()
    _finalize_completed_job()

    job = st.session_state.get("download_job")
    is_running = bool(job and not job.finalized)
    if is_running:
        st.info("A download is currently running. You can stop it between files.")

    if settings.normalize_mp3_sample_rate:
        st.caption(
            "MP3/M4A normalization: enabled, resampling MP3s that are not already at 44100 Hz and converting lossy AAC M4A files to 44100 Hz MP3s."
        )
    else:
        st.caption("MP3/M4A normalization: disabled.")

    controls_left, controls_middle, controls_right, controls_stop = st.columns(4)

    preview_clicked = controls_left.button("Preview Matching Rows", use_container_width=True)
    start_clicked = controls_middle.button(
        "Start Download",
        use_container_width=True,
        disabled=is_running,
    )
    retry_clicked = controls_right.button(
        "Retry Partial and Failed",
        use_container_width=True,
        disabled=is_running or not (st.session_state.last_run_result or {}).get("retry_items"),
    )
    stop_clicked = controls_stop.button(
        "Stop Current Run",
        use_container_width=True,
        disabled=not is_running,
    )

    if stop_clicked and job and job.thread and job.thread.is_alive():
        job.cancel_event.set()
        st.warning("Stop requested. Active files will finish processing. Remaining rows will stay untouched.")

    if preview_clicked:
        try:
            filtered_rows, columns, stats = _build_filtered_rows(settings)
            st.session_state.preview_rows = filtered_rows
            st.session_state.preview_columns = columns
            st.session_state.preview_stats = stats
            st.session_state.preview_error = None
        except Exception as exc:
            st.session_state.preview_error = str(exc)
            st.error(f"Preview failed: {exc}")

    preview_rows = st.session_state.get("preview_rows")
    preview_columns = st.session_state.get("preview_columns")
    preview_stats = st.session_state.get("preview_stats")

    if start_clicked:
        try:
            preview_rows, preview_columns, preview_stats = _build_filtered_rows(settings)
            st.session_state.preview_rows = preview_rows
            st.session_state.preview_columns = preview_columns
            st.session_state.preview_stats = preview_stats
            st.session_state.preview_error = None
        except Exception as exc:
            st.error(f"Preview failed: {exc}")
            st.stop()

        _start_job(partial(download_rows, preview_rows.copy(), preview_columns.copy(), settings), "download")
        st.rerun()

    if retry_clicked:
        _start_job(partial(retry_rows, st.session_state.last_run_result), "retry")
        st.rerun()

    if isinstance(preview_rows, pd.DataFrame) and isinstance(preview_columns, dict) and isinstance(preview_stats, dict):
        st.subheader("Preview")
        st.write(
            f"Loaded rows: {preview_stats['loaded_rows']} | "
            f"Matching rows: {preview_stats['filtered_rows']} | "
            f"Placeholder rows skipped: {preview_stats['placeholder_skipped']}"
        )
        st.write(f"Selected era filter: {format_era_selection(settings.selected_eras)}")
        st.write("Columns in use:")
        for field_name in ["era", "name", "portion", "quality", "links"]:
            st.write(f"- {field_name}: {_truncate_label(preview_columns[field_name])}")

        if len(preview_rows) == 0:
            st.warning("No matching songs found. Adjust your filters and preview again.")
        else:
            preview_columns_order = [
                preview_columns["era"],
                preview_columns["name"],
                preview_columns["portion"],
                preview_columns["quality"],
                preview_columns["links"],
            ]
            st.dataframe(preview_rows[preview_columns_order], use_container_width=True, height=360)

    if st.session_state.get("last_run_result"):
        result = st.session_state.last_run_result
        st.subheader("Last Run Summary")
        if result.get("fatal_error"):
            st.error(result["fatal_error"])
        else:
            st.write(format_summary(result))
            if result["retry_items"]:
                st.caption("Retry uses the original artist, folder and audio settings. Only failed transfers use the network.")
                st.dataframe([
                    {"Title": item.track.title, "Status": item.status, "File": item.path,
                     "Step": item.steps[-1].step, "Error": item.error}
                    for item in result["retry_items"]
                ], hide_index=True)

    _render_log_panel()

    if is_running:
        progress_current = int(st.session_state.get("run_progress_current", 0))
        progress_total = int(st.session_state.get("run_progress_total", 0))
        if progress_total > 0:
            st.progress(min(1.0, progress_current / progress_total))
        time.sleep(1)
        st.rerun()


if __name__ == "__main__":
    main()
