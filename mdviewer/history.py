"""Memory-only history and the non-content preferences shared by Studio and the picker."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import tempfile
import unicodedata
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path

from mdviewer.config import get_config_dir

HARD_BYTES = 16 * 1024 * 1024
MAX_ITEM_BYTES = 1024 * 1024
MAX_PROJECTS = 4


@dataclass(frozen=True)
class HistoryLimits:
    count: int = 100
    size_kib: int = 64

    def __post_init__(self) -> None:
        if type(self.count) is not int or not 1 <= self.count <= 1000:
            raise ValueError("Entry count must be an integer from 1 to 1,000.")
        if type(self.size_kib) is not int or not 1 <= self.size_kib <= 1024:
            raise ValueError("Item size must be an integer from 1 to 1,024 KiB.")

    @property
    def item_bytes(self) -> int:
        return self.size_kib * 1024


@dataclass(frozen=True)
class HistoryPreferences:
    enabled: bool = False
    limits: HistoryLimits = HistoryLimits()
    mirror_project_clips: bool = False


def payload_size(text: str, limit: int = MAX_ITEM_BYTES) -> int | None:
    if len(text) > limit or "\0" in text or not text.strip():
        return None
    try:
        size = len(text.encode("utf-8"))
    except UnicodeError:
        return None
    return size if size <= limit else None


def _preview(text: str) -> str:
    out = []
    lines = 1
    for char in text[:180]:
        if char == "\n":
            if lines == 3:
                break
            lines += 1
        elif char == "\t":
            char = "⇥ "
        elif unicodedata.category(char) in {"Cc", "Cf", "Zl", "Zp"}:
            char = f"\\u{ord(char):04x}"
        out.append(char)
    return "".join(out) + ("…" if len(out) < len(text) else "")


def match_ranges(text: str, query: str, limit: int = 64) -> Iterator[tuple[int, int]]:
    """Return original character offsets for case-folded matches, including ß → ss."""
    if not query:
        return
    folded, needle = text.casefold(), query.casefold()
    offset = original = mapped = 0
    for _ in range(limit):
        start = folded.find(needle, offset)
        if start < 0:
            return
        offset = start + len(needle)
        if len(text) == len(folded):
            yield start, offset
            continue
        # Scan only as far as each match. A table of all source offsets for
        # a large clip would cost much more memory than the clip itself.
        while mapped < start:
            mapped += len(text[original].casefold())
            original += 1
        begin = original - int(mapped > start)
        while mapped < offset:
            mapped += len(text[original].casefold())
            original += 1
        yield begin, original
        offset = mapped


@dataclass(frozen=True, eq=False)
class HistoryEntry:
    text: str
    source: str
    size: int
    preview: str
    key: str = field(default_factory=lambda: secrets.token_hex(12), repr=False)

    def excerpt(self, query: str) -> str:
        """A single safe display line near the match, even in a long clip."""
        preview = self.preview
        if query:
            if match := next(match_ranges(self.text, query, limit=1), None):
                offset, _ = match
                line = self.text.rfind("\n", 0, offset) + 1
                start = max(line, offset - 16)
                preview = ("…" if start > line else "") + _preview(self.text[start:start + 181])
        return next((line.strip() for line in preview.splitlines() if line.strip()), "(blank)")


class History:
    def __init__(self, limits: HistoryLimits = HistoryLimits()) -> None:
        self.limits = limits
        self.entries: list[HistoryEntry] = []
        self._bytes = 0

    def add(self, text: str, source: str = "Text") -> HistoryEntry | None:
        size = payload_size(text, self.limits.item_bytes)
        if size is None:
            return None
        duplicate = self.find(text)
        if duplicate is not None:
            self.remove(duplicate)
        if duplicate is not None and duplicate.source == source:
            entry = duplicate
        else:
            entry = HistoryEntry(text, source, size, _preview(text))
        self.entries.insert(0, entry)
        self._bytes += size
        self._trim()
        return entry

    def find(self, text: str) -> HistoryEntry | None:
        return next((entry for entry in self.entries if entry.text == text), None)

    def remove(self, entry: HistoryEntry) -> None:
        if entry in self.entries:
            self.entries.remove(entry)
            self._bytes -= entry.size

    def clear(self) -> None:
        self.entries.clear()
        self._bytes = 0

    def set_limits(self, limits: HistoryLimits) -> None:
        self.limits = limits
        self.entries = [entry for entry in self.entries if entry.size <= limits.item_bytes]
        self._bytes = sum(entry.size for entry in self.entries)
        self._trim()

    def _trim(self) -> None:
        while len(self.entries) > self.limits.count or self._bytes > HARD_BYTES:
            self._bytes -= self.entries.pop().size

    def search(self, query: str) -> list[HistoryEntry]:
        if not query:
            return list(self.entries)
        folded = query.casefold()
        return [entry for entry in self.entries if folded in entry.text.casefold()]


def _autostart_path() -> Path:
    return get_config_dir().parent / "autostart" / "dev.abby.markveil.history.desktop"


def load_preferences() -> HistoryPreferences:
    path = get_config_dir() / "clipboard-history.json"
    mirror = False
    try:
        with path.open(encoding="utf-8") as stream:
            data = json.loads(stream.read(4096))
        limits = HistoryLimits(data.get("count", 100), data.get("size_kib", 64))
        mirror = data.get("mirror_project_clips") is True
    except (OSError, AttributeError, TypeError, ValueError):
        limits = HistoryLimits()
    return HistoryPreferences(_autostart_path().is_file(), limits, mirror)


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as stream:
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(stream.name, path)
        finally:
            Path(stream.name).unlink(missing_ok=True)


def save_preferences(preferences: HistoryPreferences) -> None:
    path = get_config_dir() / "clipboard-history.json"
    data = {**asdict(preferences.limits), "mirror_project_clips": preferences.mirror_project_clips}
    _atomic_write(path, json.dumps(data) + "\n")


def save_limits(limits: HistoryLimits) -> None:
    save_preferences(HistoryPreferences(limits=limits, mirror_project_clips=load_preferences().mirror_project_clips))


def launch_command() -> list[str]:
    entry_point = Path(__file__).resolve().parent.parent / "md_viewer.py"
    return [sys.executable, str(entry_point)]


def set_autostart(enabled: bool) -> None:
    path = _autostart_path()
    if not enabled:
        path.unlink(missing_ok=True)
        return

    # Desktop Entry Exec quoting applies after general value escaping.
    def quote(argument: str) -> str:
        escaped = "".join("\\" + char if char in '\\"$`' else char for char in argument)
        return '"' + escaped.replace("\\", "\\\\").replace("%", "%%") + '"'

    command = " ".join(quote(argument) for argument in launch_command())
    _atomic_write(
        path,
        "[Desktop Entry]\nType=Application\nName=Markveil Clipboard History\n"
        f"Exec={command} --clipboard-history-service\nNoDisplay=true\n",
    )


def picker_id() -> str:
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    wayland = os.environ.get("WAYLAND_DISPLAY", "")
    host, separator, screen = os.environ.get("DISPLAY", "").rpartition(":")
    display = host + separator + screen.partition(".")[0]
    if wayland:
        display = str(Path(runtime) / wayland)
    identity = (os.environ.get("XDG_SEAT") or "seat0", display)
    digest = hashlib.sha256("\0".join(identity).encode()).hexdigest()[:24]
    return f"dev.abby.markveil.History.s{digest}"
