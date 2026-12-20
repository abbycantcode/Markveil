"""Literal, case-insensitive spans shared by note and clipboard search."""

from __future__ import annotations

from collections.abc import Iterator


def match_ranges(text: str, query: str, *, limit: int = 64,
                 folded: str | None = None) -> Iterator[tuple[int, int]]:
    """Return original character offsets for case-folded matches, including ß → ss."""
    if not query:
        return
    if folded is None:
        folded = text.casefold()
    needle = query.casefold()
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
        # a long document would cost much more memory than the text itself.
        while mapped < start:
            mapped += len(text[original].casefold())
            original += 1
        begin = original - int(mapped > start)
        while mapped < offset:
            mapped += len(text[original].casefold())
            original += 1
        yield begin, original
        offset = mapped
