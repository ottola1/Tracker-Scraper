"""Shared CLI and Streamlit download, processing and in-session retry engine."""
from __future__ import annotations

import hashlib
import os
import shutil
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from typing import Any

import pandas as pd
import requests
from requests.adapters import HTTPAdapter

from . import config
from .covers import list_covers, match_cover
from .download import download_imgur_page_music, download_stream_to_file, publish_new, track_lock
from .links import fix_link, is_imgur_page_link, is_unsupported_page_link
from .media import StepResult, apply_cover, apply_metadata, convert_wav_to_flac, normalize_mp3_sample_rate
from .naming import clean_filename, clean_song_title, sanitize_folder_name


@dataclass(frozen=True)
class Track:
    title: str
    artist: str
    era: str
    genre: str
    artist_dir: Path
    normalize: bool
    hosts: frozenset[str]
    links: tuple[str, ...]
    cover: Path | None = None


@dataclass(frozen=True)
class RowResult:
    track: Track
    status: str = "untouched"
    path: str = ""
    steps: tuple[StepResult, ...] = ()
    error: str = ""
    digest: str = ""


def _digest(path: Path) -> str:
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def _process(track: Track, source: str, previous: tuple[StepResult, ...] = ()) -> RowResult:
    """Resume at the failed step, keeping prior successful outcomes."""
    steps = list(previous)
    path = source
    if not steps:
        steps.append(StepResult("transfer", "completed", path))
    operations = [
        ("conversion", convert_wav_to_flac),
        ("normalization", normalize_mp3_sample_rate if track.normalize else None),
        ("tagging", lambda p: apply_metadata(p, track.title, track.artist, track.era, track.genre)),
    ]
    if track.cover:
        operations.append(("artwork", lambda p: apply_cover(p, track.cover)))
    finished = {step.step for step in previous}
    for name, operation in operations:
        if name in finished:
            continue
        try:
            step = operation(path) if operation else StepResult(name, "unnecessary", path)
        except Exception as exc:
            step = StepResult(name, "failed", path, str(exc))
        steps.append(step)
        path = step.path
        if step.status == "failed":
            return RowResult(track, "partial", path, tuple(steps),
                             f"{name} failed: {step.error}", _digest(Path(path)))
    return RowResult(track, "saved", path, tuple(steps))


def _published(result: RowResult, path: str) -> RowResult:
    # Never point the user or a future retry at a deleted staging directory.
    return replace(result, path=path, steps=tuple(replace(s, path=path) for s in result.steps))


def _retry_local(previous: RowResult) -> RowResult:
    source = Path(previous.path)
    try:
        with track_lock(source.parent, source.name):
            if source.is_symlink() or not source.is_file() or not source.stat().st_size:
                raise ValueError("File missing, empty or replaced")
            with TemporaryDirectory(dir=source.parent, prefix=".part-") as staging:
                copy = Path(staging) / source.name
                shutil.copyfile(source, copy)
                if _digest(copy) != previous.digest:
                    raise ValueError("File changed since the failed step")
                result = _process(previous.track, str(copy), previous.steps[:-1])
                output = Path(result.path)
                final = source.parent / output.name
                if _digest(source) != previous.digest:
                    raise ValueError("File changed during retry")
                if result.status == "partial" and result.digest == previous.digest and final == source:
                    return _published(result, str(source))
                if final == source:
                    os.replace(output, source)
                else:
                    legacy = previous.track.artist_dir / previous.track.era / final.name
                    if legacy.exists():
                        raise FileExistsError(f"Existing library file: {legacy}")
                    publish_new(output, final)
                    source.unlink()
                return _published(result, str(final))
    except Exception as exc:
        return replace(previous, error=f"{previous.steps[-1].step} retry blocked: {exc}")


def _download(track: Track, session: requests.Session, stop: Event, log) -> RowResult:
    target = track.artist_dir / config.NEW_FOLDER / track.era
    legacy = track.artist_dir / track.era
    errors = []
    processed = None

    def process_file(path: str) -> str:
        nonlocal processed
        processed = _process(track, path)
        return processed.path

    if not track.links:
        return RowResult(track, "empty")
    for number, candidate in enumerate(track.links, 1):
        if stop.is_set():
            break
        try:
            link = fix_link(candidate)
            if not link:
                raise ValueError("Invalid link")
            imgur = is_imgur_page_link(link)
            if not imgur and is_unsupported_page_link(link, track.hosts):
                continue
            download = download_imgur_page_music if imgur else download_stream_to_file
            log(f"Downloading {track.title} (candidate {number}/{len(track.links)})")
            response = download(
                link, target_dir=str(target), existing_dirs=[str(target), str(legacy)],
                filename_hint=clean_filename(track.title) if imgur else None,
                session=session, process_file=process_file,
            )
            if not response:
                raise ValueError("Could not resolve audio")
            path, downloaded = response
            if not downloaded:
                return RowResult(track, "existing", path)
            return _published(processed, path)
        except Exception as exc:
            error = f"Link {number}: {exc}"
            errors.append(error)
            log(error)
            # A different mirror cannot fix a local write or publication error.
            source_error = isinstance(exc, (requests.RequestException, ConnectionError, TimeoutError, ValueError))
            if processed is not None or not source_error:
                break
    if errors:
        message = " | ".join(errors)
        return RowResult(track, "failed", error=message,
                         steps=(StepResult("transfer", "failed", "", message),))
    return RowResult(track, "untouched" if stop.is_set() else "unsupported")


def format_summary(summary: dict) -> str:
    labels = [("saved", "Saved"), ("partial", "Partial"), ("failed", "Failed"),
              ("existing", "Existing"), ("unsupported", "Unsupported"),
              ("empty", "Empty"), ("untouched", "Untouched")]
    text = " | ".join(f"{label}: {summary.get(key, 0)}" for key, label in labels)
    return text + (" | Cancelled" if summary.get("cancelled") else "")


def _run(items: list[RowResult], workers: int, job: Any) -> dict[str, Any]:
    stop = getattr(job, "cancel_event", None) or Event()
    logs = []
    lock = Lock()
    total = len(items)
    results = [None] * total

    def emit(kind, **payload):
        with lock:
            if kind == "log":
                logs.append(payload["message"])
                if job is None:
                    print(payload["message"])
            if job is not None:
                job.queue.put({"type": kind, **payload})

    def log(message):
        emit("log", message=message)

    def work(index):
        item = items[index]
        if stop.is_set():
            return None
        if item.status == "partial":
            return _retry_local(item)
        return _download(item.track, session, stop, lambda msg: log(f"[{index+1}/{total}] {msg}"))

    emit("progress", current=0, total=total)
    limit = min(workers, total or 1)
    with requests.Session() as session, ThreadPoolExecutor(max_workers=limit) as pool:
        adapter = HTTPAdapter(pool_connections=limit, pool_maxsize=limit)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        pending = {}
        next_index = completed = 0
        while pending or (next_index < total and not stop.is_set()):
            while len(pending) < limit and next_index < total and not stop.is_set():
                pending[pool.submit(work, next_index)] = next_index
                next_index += 1
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                index = pending.pop(future)
                result = future.result()
                if result is None or result.status == "untouched":
                    continue
                results[index] = result
                completed += 1
                status = "Name conflict, kept existing file" if result.status == "existing" else result.status.title()
                log(f"[{index+1}/{total}] {status}: {result.track.title} {result.path} {result.error}".rstrip())
                emit("progress", current=completed, total=total)

    outcomes = [result or RowResult(item.track) for result, item in zip(results, items)]
    counts = Counter(r.status for r in outcomes)
    retry = [result or item for result, item in zip(results, items)
             if (result or item).status in ("partial", "failed")]
    summary = {k: counts[k] for k in ("saved", "partial", "failed", "existing", "unsupported", "empty", "untouched")}
    summary.update(skipped=counts["existing"] + counts["unsupported"] + counts["empty"],
                   cancelled=stop.is_set(), total_rows=total, results=outcomes,
                   retry_items=retry, workers=workers, log_lines=logs)
    log(format_summary(summary))
    return summary


def retry_rows(summary: dict, job: Any = None) -> dict[str, Any]:
    """Reuse the original resolved metadata, output directory and source rules."""
    return _run(summary["retry_items"], summary["workers"], job)


def download_rows(rows: pd.DataFrame, columns: dict[str, str], settings: Any = None,
                  job: Any = None) -> dict[str, Any]:
    artist = getattr(settings, "artist_name", None) or config.ARTIST_NAME or "Unknown Artist"
    genre = getattr(settings, "genre", None) or config.GENRE or ""
    base = getattr(settings, "base_folder", None) or config.BASE_FOLDER or "songs"
    artist_dir = Path(base).absolute() / sanitize_folder_name(artist)
    normalize = getattr(settings, "normalize_mp3_sample_rate", None)
    if normalize is None:
        normalize = config.NORMALIZE_MP3_SAMPLE_RATE
    hosts = frozenset(getattr(settings, "unsupported_page_hosts", None) or ())
    try:
        configured = getattr(settings, "download_workers", None)
        workers = max(1, int(config.DOWNLOAD_WORKERS if configured is None else configured))
    except (ValueError, TypeError):
        workers = 1

    files = list_covers(artist) if getattr(settings, "use_covers", config.USE_COVERS) else []
    eras = {}
    items = []
    fields = [columns[key] for key in ("era", "name", "links")]
    for era, name, raw_links in rows[fields].itertuples(index=False, name=None):
        era = str(era)
        if era not in eras:
            eras[era] = sanitize_folder_name(era), match_cover(era, files) if files else None
        folder, cover = eras[era]
        links = tuple(line for line in map(str.strip, str(raw_links).splitlines())
                      if line.startswith(("http://", "https://")))
        track = Track(clean_song_title(str(name)), artist, folder, genre,
                      artist_dir, normalize, hosts, links, cover)
        items.append(RowResult(track))
    return _run(items, workers, job)
