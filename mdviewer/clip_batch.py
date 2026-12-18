"""Build the exact Markdown a user has chosen to keep from clipboard history."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

FORMATS = {
    "plain": "Plain blocks",
    "bullets": "Bullets",
    "numbered": "Numbered list",
    "quotes": "Blockquotes",
    "sections": "Separated sections",
}


def _source(title: str, url: str) -> str:
    title = re.sub(r"([\\`*_{}\[\]<>!&])", r"\\\1", " ".join(title.splitlines())).strip()
    url = url.strip()
    if not url:
        return title
    try:
        parsed = urlsplit(url)
        valid = parsed.scheme in {"http", "https"} and parsed.hostname and parsed.port != 0
    except ValueError:
        valid = False
    if not valid or re.search(r'[\s<>\\\x00-\x1f]', url):
        raise ValueError("Enter an HTTP or HTTPS source URL.")
    if not title:
        return f"<{url}>"
    target = url.replace("(", "%28").replace(")", "%29")
    return f"[{title}]({target})"


def format_clips(
    clips: list[str], style: str = "plain", *, title: str = "", url: str = "", annotation: str = "",
) -> str:
    if not clips or style not in FORMATS:
        raise ValueError("Choose clips and a format.")
    source = _source(title, url)
    if style in {"plain", "sections"}:
        separator = "\n\n---\n\n" if style == "sections" else "\n\n"
        body = separator.join(clips)
    else:
        blocks = []
        for number, text in enumerate(clips, 1):
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            prefix = {"bullets": "- ", "numbered": f"{number}. ", "quotes": "> "}[style]
            continuation = prefix if style == "quotes" else " " * len(prefix)
            blocks.append(prefix + text.replace("\n", "\n" + continuation))
        body = ("\n\n" if style == "quotes" else "\n").join(blocks)
    parts = [body]
    if source:
        parts.append(f"Source: {source}")
    if annotation.strip():
        parts.append(f"**Annotation**\n\n{annotation.strip()}")
    return "\n\n".join(parts)
