"""Link normalization and link classification helpers."""

from collections.abc import Collection
import re
from typing import Any
from urllib.parse import urlparse


DEFAULT_UNSUPPORTED_PAGE_HOSTS = frozenset(
    {
        "discord.gg",
        "discord.com",
    }
)


def is_placeholder_link(value: Any, invalid_placeholders: Collection[str]) -> bool:
    """Return True when a value matches one of the configured placeholder links."""
    if not isinstance(value, str):
        return False
    return value.strip().casefold() in invalid_placeholders


def fix_link(link: Any) -> str | None:
    """Normalize known host URL variants into direct download URLs when possible."""
    if not isinstance(link, str):
        return None

    link = link.strip()
    parsed = urlparse(link)
    domain = parsed.netloc.lower()
    path = parsed.path.strip("/")

    if "pillows.su" in domain:
        parts = path.split("/")
        if len(parts) >= 2 and parts[0] == "f":
            song_id = parts[1]
            return f"https://api.pillows.su/api/download/{song_id}"
        return link

    if "music.froste.lol" in domain:
        if link.endswith("/download"):
            return link
        if link.endswith("/play"):
            return link[:-5] + "/download"
        if not link.endswith("/"):
            link += "/"
        return link + "download"

    return link


def is_imgur_page_link(link: Any) -> bool:
    """Detect imgur.gg page URLs that still require HTML scraping for audio URLs."""
    if not isinstance(link, str):
        return False
    parsed = urlparse(link.strip())
    domain = parsed.netloc.lower()
    if "imgur.gg" not in domain:
        return False
    return (
        re.search(r"\.(m4a|mp3|wav|ogg)(?:$|\?)", parsed.path, flags=re.IGNORECASE)
        is None
    )


def is_unsupported_page_link(
    link: Any,
    unsupported_hosts: Collection[str] | None = None,
) -> bool:
    """Return True for links that are known page/invite URLs rather than audio files."""
    if not isinstance(link, str):
        return True

    hosts = unsupported_hosts or DEFAULT_UNSUPPORTED_PAGE_HOSTS
    normalized_hosts = {str(host).strip().casefold() for host in hosts if str(host).strip()}

    parsed = urlparse(link.strip())
    domain = parsed.netloc.lower()
    path = parsed.path.strip("/")

    if domain in normalized_hosts:
        if domain == "discord.gg":
            return True
        if domain == "discord.com" and path.startswith("invite"):
            return True

    return False
