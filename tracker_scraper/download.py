"""Download-related HTTP helpers for direct and page-derived audio URLs."""

import os
import re
from contextlib import nullcontext
from urllib.parse import unquote, urlparse

import requests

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


def _download_audio_response(
    response: requests.Response,
    target_dir: str,
    existing_dirs: list[str] | None = None,
    filename_hint: str | None = None,
) -> tuple[str, bool]:
    """Write an audio response to disk or return an existing matching file."""
    content_type = response.headers.get("Content-Type", "")
    content_disposition = response.headers.get("Content-Disposition", "")

    if not _looks_like_audio_content(content_type, content_disposition, response.url):
        raise ValueError(f"Unsupported non-audio response: {content_type or 'unknown content type'}")

    filename = _safe_filename(_response_filename(response))

    if filename_hint:
        hint = _safe_filename(filename_hint)
        hint_root, hint_ext = os.path.splitext(hint)
        _, scraped_ext = os.path.splitext(filename)
        filename = hint if hint_ext else f"{hint_root}{scraped_ext}"

    search_dirs = existing_dirs or [target_dir]
    existing_path = find_existing_audio_file_in_dirs(search_dirs, filename)
    if existing_path:
        return existing_path, False

    save_path = os.path.join(target_dir, filename)
    temp_path = save_path + ".part"
    os.makedirs(target_dir, exist_ok=True)

    with open(temp_path, "wb") as file_handle:
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if chunk:
                file_handle.write(chunk)

    os.replace(temp_path, save_path)
    return save_path, True


def download_imgur_page_music(
    page_url: str,
    target_dir: str = ".",
    filename_hint: str | None = None,
    existing_dirs: list[str] | None = None,
    session: requests.Session | None = None,
) -> tuple[str, bool] | None:
    """Resolve an imgur.gg page to a direct audio URL and download it."""
    domain = "temp.imgur.gg" if "temp.imgur.gg" in page_url else "imgur.gg"

    patterns = [
        r'https://i\.(?:temp\.)?imgur\.gg/[^\s"\'<>]+?\.(?:m4a|mp3|wav|ogg)',
        r'https://[^\s"\'<>]+?cloudflarestorage\.com/[^\s"\'<>]+?X-Amz-Signature=[a-f0-9]+',
    ]

    os.makedirs(target_dir, exist_ok=True)

    request_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:149.0) Gecko/20100101 Firefox/149.0",
        "Referer": f"https://{domain}/",
    }
    session_context = nullcontext(session) if session is not None else requests.Session()

    with session_context as active_session:
        try:
            res = active_session.get(page_url, timeout=(5, 30), headers=request_headers)
            res.raise_for_status()

            download_url = next(
                (
                    re.search(pattern, res.text).group(0)
                    for pattern in patterns
                    if re.search(pattern, res.text)
                ),
                None,
            )

            if not download_url:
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
                )

        except Exception as e:
            print(f"[!] Error with {page_url}: {e}")
            return None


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
            )
