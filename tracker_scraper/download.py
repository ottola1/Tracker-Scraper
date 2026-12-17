"""Download-related HTTP helpers for direct and page-derived audio URLs."""

import hashlib
import os
import re
from collections.abc import Callable
from contextlib import nullcontext
from html import unescape
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlparse

import requests
from filelock import FileLock

from .naming import find_existing_audio_file_in_dirs, sanitize_name


_AUDIO_EXTENSIONS = {".flac", ".m4a", ".mp3", ".ogg", ".wav"}


def _safe_filename(name: str) -> str:
    """Return a sanitized filename-safe value."""
    return sanitize_name(name, max_len=200)


def _has_audio_extension(value: str | None) -> bool:
    if not value:
        return False
    return os.path.splitext(value.lower())[1] in _AUDIO_EXTENSIONS


def _looks_like_audio_content(content_type: str, content_disposition: str, url: str) -> bool:
    content_type = content_type.lower()
    if content_type.startswith("audio/"):
        return True

    if "octet-stream" in content_type:
        return True

    if "html" in content_type or content_type.startswith("text/"):
        return False

    if _has_audio_extension(urlparse(url).path):
        return True

    if "filename=" in content_disposition:
        filename = content_disposition.split("filename=")[-1].strip('"\'')
        return _has_audio_extension(filename)

    return False


def _response_filename(response: requests.Response) -> str:
    """Derive a filename from response headers or the final URL."""
    content_disposition = response.headers.get("Content-Disposition", "")

    if "filename*=" in content_disposition:
        filename = content_disposition.split("filename*=", 1)[-1].split("''")[-1]
        return unquote(filename.strip('"\''))

    if "filename=" in content_disposition:
        match = re.search(r'filename="?([^";]+)"?', content_disposition)
        if match:
            return unquote(match.group(1).strip())

    parsed_url = urlparse(response.url)
    fallback = os.path.basename(parsed_url.path.rstrip("/"))
    if fallback:
        return unquote(fallback)

    return "downloaded_file"


def track_lock(target: Path, filename: str) -> FileLock:
    # Different source formats can converge on the same FLAC or MP3.
    # The directory scopes this lock to one artist and era across app processes.
    lock_dir = target / ".locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    stem = os.path.normcase(Path(filename).stem)
    key = hashlib.sha256(stem.encode()).hexdigest()
    return FileLock(str(lock_dir / f"{key}.lock"))


def publish_new(result: Path, destination: Path) -> None:
    """Publish on the same filesystem without overwriting an existing file."""
    if os.name == "nt":
        os.rename(result, destination)
    else:
        os.link(result, destination)


def _download_audio_response(
    response: requests.Response,
    target_dir: str,
    existing_dirs: list[str] | None = None,
    filename_hint: str | None = None,
    process_file: Callable[[str], str] | None = None,
) -> tuple[str, bool]:
    """Write an audio response to disk or return an existing matching file."""
    content_type = response.headers.get("Content-Type", "")
    content_disposition = response.headers.get("Content-Disposition", "")

    if not _looks_like_audio_content(content_type, content_disposition, response.url):
        raise ValueError(f"Unsupported non-audio response: {content_type or 'unknown content type'}")

    filename = _safe_filename(_response_filename(response))

    if filename_hint:
        hint = _safe_filename(filename_hint)
        _, scraped_ext = os.path.splitext(filename)
        filename = hint if _has_audio_extension(hint) else f"{hint}{scraped_ext}"

    target = Path(target_dir)
    search_dirs = list(dict.fromkeys([target_dir, *(existing_dirs or [])]))

    with track_lock(target, filename):
        existing = find_existing_audio_file_in_dirs(search_dirs, filename)
        if existing:
            return existing, False

        # Keep every intermediate (including encoder output) private and on
        # the same filesystem. Cleanup never touches another worker's files.
        with TemporaryDirectory(dir=target, prefix=".part-") as staging:
            source = Path(staging) / filename
            with source.open("xb") as stream:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        stream.write(chunk)

            result = Path(process_file(str(source))) if process_file else source
            destination = target / result.name
            # Publish atomically without replacing a file added during transfer.
            try:
                publish_new(result, destination)
            except FileExistsError:
                return str(destination), False
            return str(destination), True


def download_imgur_page_music(
    page_url: str,
    target_dir: str = ".",
    filename_hint: str | None = None,
    existing_dirs: list[str] | None = None,
    session: requests.Session | None = None,
    process_file: Callable[[str], str] | None = None,
) -> tuple[str, bool] | None:
    """Resolve an imgur.gg page to a direct audio URL and download it."""
    domain = "temp.imgur.gg" if "temp.imgur.gg" in page_url else "imgur.gg"

    patterns = [
        r'https://(?:b|i|i\.temp)\.imgur\.gg/[^\s"\'<>?#\\]+\.(?:m4a|mp3|wav|ogg|flac)'
        r'(?=$|[\s"\'<>?#\\])(?:\?[^\s"\'<>\\]*)?',
        r'https://[^\s"\'<>]+?cloudflarestorage\.com/[^\s"\'<>]+?X-Amz-Signature=[a-f0-9]+',
    ]

    os.makedirs(target_dir, exist_ok=True)

    request_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:149.0) Gecko/20100101 Firefox/149.0",
        "Referer": f"https://{domain}/",
    }
    session_context = nullcontext(session) if session is not None else requests.Session()

    with session_context as active_session:
        res = active_session.get(page_url, timeout=(5, 30), headers=request_headers)
        res.raise_for_status()
        page = res.text
        for pattern in patterns:
            match = re.search(pattern, page, re.IGNORECASE)
            if match:
                download_url = unescape(match.group(0))
                break
        else:
            print(f"[-] No direct audio link found: {page_url}")
            return None
        download_headers = {
            "User-Agent": request_headers["User-Agent"],
            "Referer": page_url,
        }
        with active_session.get(download_url, stream=True, timeout=(5, 60), headers=download_headers) as response:
            response.raise_for_status()
            return _download_audio_response(
                response,
                target_dir=target_dir,
                existing_dirs=existing_dirs,
                filename_hint=filename_hint,
                process_file=process_file,
            )


def get_filename_from_link(link: str, session: requests.Session | None = None) -> str | None:
    """Infer a filename from a streamed GET response or URL path fallback."""
    session_context = nullcontext(session) if session is not None else requests.Session()

    with session_context as active_session:
        try:
            with active_session.get(link, stream=True, timeout=(5, 30)) as response:
                response.raise_for_status()
                content_type = response.headers.get("Content-Type", "")
                if content_type and (
                    "html" in content_type.lower() or content_type.lower().startswith("text/")
                ):
                    return None

                return _safe_filename(_response_filename(response))
        except Exception:
            return _safe_filename(os.path.basename(link.rstrip("/")))


def download_stream_to_file(
    link: str,
    target_dir: str = ".",
    filename_hint: str | None = None,
    existing_dirs: list[str] | None = None,
    session: requests.Session | None = None,
    process_file: Callable[[str], str] | None = None,
) -> tuple[str, bool] | None:
    """Stream a URL response body directly to disk or reuse an existing file."""
    session_context = nullcontext(session) if session is not None else requests.Session()

    with session_context as active_session:
        with active_session.get(link, stream=True, timeout=(5, 30)) as response:
            response.raise_for_status()
            return _download_audio_response(
                response,
                target_dir=target_dir,
                existing_dirs=existing_dirs,
                filename_hint=filename_hint,
                process_file=process_file,
            )
