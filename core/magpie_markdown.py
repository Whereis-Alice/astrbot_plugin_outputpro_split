"""Consume meme Magpie's optional QQ Markdown image registration."""

import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from urllib.request import url2pathname

from astrbot.api.message_components import Image, Plain

PROTOCOL_KEY = "magpie_qq_markdown_images"
OFFICIAL_PLATFORMS = frozenset({"qq_official", "qq_official_webhook"})


def canonical_path(value: Any) -> str:
    if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
        return ""
    try:
        parsed = urlsplit(value)
        is_drive = len(value) > 2 and value[1] == ":" and value[2] in "/\\"
        if parsed.scheme == "file":
            value = url2pathname(parsed.path)
            if parsed.netloc and parsed.netloc != "localhost":
                value = f"//{parsed.netloc}{value}"
        elif parsed.scheme and not is_drive:
            return ""
        return os.path.normcase(str(Path(value).expanduser().resolve()))
    except (OSError, ValueError):
        return ""


def safe_reference(value: Any) -> str:
    if not isinstance(value, str) or not value:
        return ""
    if any(ord(char) < 32 for char in value) or any(
        ord(char) < 32 for char in unquote(value)
    ):
        return ""
    value = value.strip()
    value = re.sub(r"%(?![0-9a-fA-F]{2})", "%25", value)
    try:
        parts = urlsplit(value)
        if parts.username or parts.password:
            return ""
        if parts.scheme == "qqbot-media":
            if parts.netloc != "image" or not re.fullmatch(r"/v1/[^\s/]+", parts.path):
                return ""
            if parts.query or parts.fragment:
                return ""
            if any(char in "()[]<>\\\"'" for char in parts.path):
                return ""
        elif parts.scheme in {"http", "https"}:
            if not parts.hostname:
                return ""
            if any(
                char.isspace() or ord(char) <= 32 or char in "()<>\\\"'"
                for char in parts.netloc
            ):
                return ""
            _ = parts.port
        else:
            return ""
    except (ValueError, TypeError):
        return ""
    # Escape URL data while keeping valid IPv6 authority brackets intact.
    safe = "/:@!$&*+,;=%-._~"
    return urlunsplit((
        parts.scheme, parts.netloc, quote(parts.path, safe=safe),
        quote(parts.query, safe=safe + "?"), quote(parts.fragment, safe=safe + "?"),
    ))


def registrations(event: Any) -> dict[str, dict]:
    try:
        if event is None or event.get_platform_name() not in OFFICIAL_PLATFORMS:
            return {}
        data = event.get_extra(PROTOCOL_KEY)
    except (AttributeError, TypeError, ValueError):
        return {}
    if (
        not isinstance(data, dict) or type(data.get("version")) is not int
        or data["version"] != 1
    ):
        return {}
    entries = data.get("images")
    if not isinstance(entries, list):
        return {}
    result = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        path = canonical_path(entry.get("path"))
        url = safe_reference(entry.get("url"))
        width, height = entry.get("width"), entry.get("height")
        if (
            not path or not url
            or type(width) is not int or type(height) is not int
            or not 1 <= width <= 100_000 or not 1 <= height <= 100_000
        ):
            continue
        scale = min(1.0, 320 / width)
        result[path] = {
            "url": url, "width": max(1, round(width * scale)),
            "height": max(1, round(height * scale)),
        }
    return result


def registered_image(event: Any, image: Image) -> dict | None:
    entries = registrations(event)
    for attribute in ("path", "file", "url"):
        path = canonical_path(getattr(image, attribute, None))
        if path and path in entries:
            return entries[path]
    return None


def requests_markdown(event: Any) -> bool:
    return bool(registrations(event))


def prepare_images(event: Any, chain: list) -> list:
    """Convert only registered images, after all text splitting has finished."""
    prepared = []
    for component in chain:
        entry = registered_image(event, component) if isinstance(component, Image) else None
        if entry is None:
            prepared.append(component)
            continue
        prepared.append(Plain(text=(
            f"\n\n![表情 #{entry['width']}px #{entry['height']}px]"
            f"({entry['url']})\n"
        )))
    return prepared
