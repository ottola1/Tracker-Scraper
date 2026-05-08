"""Download-related HTTP helpers for direct and page-derived audio URLs."""

import os
import re
from urllib.parse import unquote, urlparse

import requests

from .naming import sanitize_name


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


def download_imgur_page_music(
    page_url: str,
    target_dir: str = ".",
    filename_hint: str | None = None,
) -> str | None:
    """Resolve an imgur.gg page to a direct audio URL and download it."""
    domain = "temp.imgur.gg" if "temp.imgur.gg" in page_url else "imgur.gg"

    patterns = [
        r'https://i\.(?:temp\.)?imgur\.gg/[^\s"\'<>]+?\.(?:m4a|mp3|wav|ogg)',
        r'https://[^\s"\'<>]+?cloudflarestorage\.com/[^\s"\'<>]+?X-Amz-Signature=[a-f0-9]+',
    ]

    os.makedirs(target_dir, exist_ok=True)

    with requests.Session() as session:
        session.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:149.0) Gecko/20100101 Firefox/149.0",
                "Referer": f"https://{domain}/",
            }
        )

        try:
            res = session.get(page_url, timeout=(5, 30))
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

            with session.get(download_url, stream=True, timeout=(5, 60)) as response:
                response.raise_for_status()

                content_type = response.headers.get("Content-Type", "")
                content_disposition = response.headers.get("Content-Disposition", "")
                if not _looks_like_audio_content(content_type, content_disposition, response.url):
                    raise ValueError(
                        f"Unsupported non-audio response: {content_type or 'unknown content type'}"
                    )

                if "filename=" in content_disposition:
                    name = re.findall(r'filename="?([^"]+)"?', content_disposition)[0]
                else:
                    name = download_url.split("/")[-1].split("?")[0]

                filename = _safe_filename(name)

                if filename_hint:
                    hint = _safe_filename(filename_hint)
                    hint_root, hint_ext = os.path.splitext(hint)
                    _, scraped_ext = os.path.splitext(filename)
                    filename = hint if hint_ext else f"{hint_root}{scraped_ext}"

                save_path = os.path.join(target_dir, filename)

                print(f"[+] Downloading from Imgur page: {filename}")
                with open(save_path, "wb") as file_handle:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            file_handle.write(chunk)

                return save_path

        except Exception as e:
            print(f"[!] Error with {page_url}: {e}")
            return None


def get_filename_from_link(link: str) -> str | None:
    """Infer a filename from HEAD response headers or URL path fallback."""
    filename = None
    try:
        response = requests.head(link, allow_redirects=True, timeout=10)
        content_type = response.headers.get("Content-Type", "")
        if content_type and ("html" in content_type.lower() or content_type.lower().startswith("text/")):
            return None

        content_disposition = response.headers.get("Content-Disposition", "")

        if "filename*=" in content_disposition:
            filename = content_disposition.split("filename*=")[-1].split("''")[-1]
            filename = unquote(filename)
        elif "filename=" in content_disposition:
            filename = content_disposition.split("filename=")[-1].strip('"\'')
        else:
            filename = os.path.basename(link.rstrip("/"))
    except Exception:
        filename = os.path.basename(link.rstrip("/"))

    return filename


def download_stream_to_file(link: str, save_path: str) -> None:
    """Stream a URL response body directly to disk."""
    temp_path = save_path + ".part"
    os.makedirs(os.path.dirname(save_path) or ".", exist_ok=True)
    try:
        with requests.get(link, stream=True, timeout=(5, 30)) as response:
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            content_disposition = response.headers.get("Content-Disposition", "")

            if not _looks_like_audio_content(content_type, content_disposition, response.url):
                raise ValueError(
                    f"Unsupported non-audio response: {content_type or 'unknown content type'}"
                )

            with open(temp_path, "wb") as file_handle:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        file_handle.write(chunk)

        # final atomic replace
        os.replace(temp_path, save_path)
    except Exception:
        # cleanup partial file if anything went wrong
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        except Exception:
            pass
        raise
