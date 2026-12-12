"""Local text sources and GTK-independent passage search."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from functools import cached_property
import os
from pathlib import Path
import re
import stat

FILE_LIMIT = 2 * 1024 * 1024
_LINE_END = re.compile(r"\r\n|[\n\r\u2029]")
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


@dataclass(frozen=True)
class Source:
    key: tuple[str, str]
    title: str
    body: str
    label: str
    updated: float = 0
    root: str = ""
    tab_id: int | None = None
    dirty: bool = False
    project_id: str | None = None
    revision: int = 0

    @property
    def is_unsaved(self) -> bool:
        return self.dirty or self.key[0] == "draft"

    @cached_property
    def resolved_key(self):
        if self.key[0] == "file" and self.tab_id is not None:
            return "file", os.path.realpath(self.key[1])
        return self.key

    @cached_property
    def folded_body(self):
        return self.body.casefold()


@dataclass(frozen=True)
class Match:
    source: Source
    line: str
    line_number: int
    start: int  # absolute character offsets, suitable for GtkTextBuffer
    end: int
    rank: int
    column: int = 0

    @property
    def excerpt(self):
        start = max(0, self.column - 16)
        end = min(len(self.line), start + 144)
        return ("…" if start else "") + self.line[start:end] + ("…" if end < len(self.line) else "")


def _original_span(line, folded, offset, length):
    if len(line) == len(folded):
        return offset, offset + length
    # Case folding can expand a single character (ß → ss, İ → i plus a dot).
    pos = 0
    for index, char in enumerate(line):
        next_pos = pos + len(char.casefold())
        if pos <= offset < next_pos:
            start = index
        if next_pos >= offset + length:
            return start, index + 1
        pos = next_pos
    raise ValueError("folded match outside source line")


def _lines(body):
    start = 0
    for end in _LINE_END.finditer(body):
        yield start, body[start:end.start()]
        start = end.end()
    yield start, body[start:]


def match_source(source, needle):
    """Match one source against an already case-folded, single-line query."""
    title = source.title.casefold()
    in_title = needle in title
    if not in_title and needle not in source.folded_body:
        return None
    rank = 0 if not needle or title == needle else (1 if in_title else 2)
    first = None
    for number, (offset, line) in enumerate(_lines(source.body), 1):
        if first is None and line.strip():
            first = Match(source, line, number, offset, offset, rank)
        if not needle:
            if line.strip() and line.strip().lstrip("#").strip() != source.title:
                return Match(source, line, number, offset, offset, rank)
            continue
        folded = line.casefold()
        index = folded.find(needle)
        if index >= 0:
            start, end = _original_span(line, folded, index, len(needle))
            return Match(source, line, number, offset + start, offset + end, rank, start)
    if in_title:
        return first or Match(source, "", 1, 0, 0, rank)
    return None


def find_matches(sources, query, cancelled=lambda: False):
    needle = query.casefold()
    matches = []
    for source in {doc.key: doc for doc in sources}.values():
        if cancelled():
            return []
        match = match_source(source, needle)
        if match is not None:
            matches.append(match)
    return sorted(matches, key=lambda m: (m.rank, -m.source.updated, m.source.key))


@contextmanager
def _open_directory(path):
    """Open a directory without traversing a symlink in any path component."""
    path = Path(os.path.abspath(path))
    fd = os.open(path.anchor, _DIRECTORY)
    try:
        for component in path.parts[1:]:
            child = os.open(component, _DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _read_file(path, root, directory_fd):
    fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > FILE_LIMIT:
            return None
        data = stream.read(FILE_LIMIT + 1)
    if len(data) > FILE_LIMIT or b"\x00" in data:
        return None
    body = data.decode("utf-8")
    if any(ord(char) < 32 and char not in "\t\r\n\f" for char in body[:8192]):
        return None
    return Source(("file", str(path)), path.name, body, root.name or str(root),
                  info.st_mtime, str(root))


def reload_file(source):
    """Recheck the size, type, and content before opening a folder result."""
    path, root = Path(source.key[1]), Path(source.root)
    try:
        with _open_directory(path.parent) as fd:
            return _read_file(path, root, fd)
    except (OSError, UnicodeError):
        return None


def scan_folders(roots, cancelled=lambda: False):
    """Read each eligible path once. The closest selected folder supplies its label."""
    docs = []
    skipped = 0
    visited = set()

    def on_error(_exc):
        nonlocal skipped
        skipped += 1

    roots = {Path(os.path.abspath(root)) for root in roots}
    for root in sorted(roots, key=lambda p: (-len(p.parts), str(p))):
        if cancelled():
            break
        try:
            with _open_directory(root) as root_fd:
                walk = os.fwalk(".", dir_fd=root_fd, onerror=on_error)
                for relative, dirs, names, fd in walk:
                    if cancelled():
                        break
                    parent = root / relative
                    if parent in visited:
                        dirs.clear()
                        continue
                    visited.add(parent)
                    for name in dirs.copy():
                        try:
                            directory = stat.S_ISDIR(os.stat(
                                name, dir_fd=fd, follow_symlinks=False).st_mode)
                        except OSError:
                            directory = False
                        if name.startswith(".") or not directory:
                            dirs.remove(name)
                            skipped += 1
                    for name in names:
                        if cancelled():
                            break
                        path = parent / name
                        if path.suffix.casefold() not in (".md", ".txt"):
                            continue
                        try:
                            doc = _read_file(path, root, fd)
                        except (OSError, UnicodeError):
                            doc = None
                        if doc is None:
                            skipped += 1
                        else:
                            docs.append(doc)
        except OSError as exc:
            on_error(exc)
    return docs, skipped
