"""Reuse rendered blocks when a Markdown edit is local to independent paragraphs."""

from __future__ import annotations

from dataclasses import dataclass, replace
import re
import secrets

from mdviewer.markdown_engine import RenderResult, extract_headings, render_paragraph_slice

_BREAK = re.compile(r"\n{2,}")
_HEADING = re.compile(r"#{1,6} +[^\n]+\Z")
# These can span blocks, introduce definitions, affect vendor assets, or be
# rewritten by Markdown's preprocessing before its paragraph parser runs.
_NONLOCAL = re.compile(r"[<$\\&\x00-\x09\x0b-\x1f\x85\u2028\u2029]|!\[|\[\^|\]\s*:")
_ELEMENT_BOUNDARY = re.compile(r"\n(?=<(?:p>|h[1-6] ))")


def _paragraph(block: str) -> bool:
    # Each line must begin as prose, ruling out indentation, lists, Setext
    # underlines, tables, fences, raw HTML, TOC markers and block directives.
    return (
        bool(block)
        and not _NONLOCAL.search(block)
        and all(line[:1].isalpha() for line in block.split("\n"))
    )


def _split_blocks(source: str) -> tuple[list[str], bool]:
    """Use the literal separator when every gap is exactly one blank line."""
    body = source.strip("\n")
    if "\n\n\n" in body:
        return _BREAK.split(body), False
    return body.split("\n\n"), not source.startswith("\n")


@dataclass(slots=True)
class ParagraphEdit:
    start: int
    removed: int
    fragments: list[str]
    result: RenderResult


@dataclass(slots=True)
class ParagraphPreview:
    blocks: list[str]
    fragments: list[str]
    regular_gaps: bool
    revision: int = 0

    @classmethod
    def from_render(cls, source: str, result: RenderResult) -> ParagraphPreview | None:
        if (result.file_kind != "markdown" or result.front_matter is not None
                or result.vendor_assets or _NONLOCAL.search(source)):
            return None
        blocks, regular_gaps = _split_blocks(source)
        fragments = _ELEMENT_BOUNDARY.split(result.body_markup)
        if len(blocks) != len(fragments):
            return None
        for block, fragment in zip(blocks, fragments):
            if fragment.startswith("<p>") and fragment.endswith("</p>") and _paragraph(block):
                continue
            if fragment.startswith("<h") and _HEADING.fullmatch(block):
                continue
            return None
        return cls(blocks, fragments, regular_gaps)

    def update(
        self, source: str, previous: RenderResult, *, theme: str, hard_breaks: bool
    ) -> ParagraphEdit | None:
        blocks, regular_gaps = _split_blocks(source)
        old = self.blocks
        start = 0
        shared_size = min(len(old), len(blocks))
        while start < shared_size and old[start] == blocks[start]:
            start += 1
        old_end, new_end = len(old), len(blocks)
        while old_end > start and new_end > start and old[old_end - 1] == blocks[new_end - 1]:
            old_end -= 1
            new_end -= 1
        changed = blocks[start:new_end]
        removed = old_end - start
        if max(removed, len(changed)) > 8 or not all(_paragraph(b) for b in changed):
            return None
        if not all(f.startswith("<p>") for f in self.fragments[start:old_end]):
            return None

        # Use the real renderer (including its sanitizer) for the new slice.
        # A structure-changing edit always goes through the full document path.
        added = []
        if changed:
            markup = render_paragraph_slice("\n\n".join(changed), theme=theme, hard_breaks=hard_breaks)
            if markup is None:
                return None
            added = _ELEMENT_BOUNDARY.split(markup)
            if len(added) != len(changed) or not all(f.startswith("<p>") and f.endswith("</p>") for f in added):
                return None

        # Only paragraph blocks can have changed. With unchanged separators
        # and line counts, no heading could have moved, even for a paste.
        lines_unchanged = (
            self.regular_gaps and regular_gaps and removed == len(changed)
            and all(a.count("\n") == b.count("\n") for a, b in zip(old[start:old_end], changed))
        )
        self.blocks = blocks
        self.regular_gaps = regular_gaps
        self.fragments[start:old_end] = added
        body = "\n".join(self.fragments)
        # The live WebKit document keeps its navigation's CSP. The standalone
        # HTML for this revision must carry its own matching policy and script.
        nonce = secrets.token_urlsafe(16)
        header = previous.html[:previous.body_start].replace(
            f"'nonce-{previous.nonce}'", f"'nonce-{nonce}'", 1
        )
        footer = previous.html[previous.body_end:].replace(
            f'<script nonce="{previous.nonce}">', f'<script nonce="{nonce}">', 1
        )
        headings = previous.headings
        if not lines_unchanged:
            positions = [n for n, line in enumerate(source.splitlines(), 1) if line.startswith("#")]
            if len(positions) != len(headings):
                headings = extract_headings(source)
            elif any(h.line != n for h, n in zip(headings, positions)):
                headings = [replace(h, line=n) for h, n in zip(headings, positions)]
        result = replace(previous, html=header + body + footer, nonce=nonce,
                         body_start=len(header), body_end=len(header) + len(body), headings=headings)
        self.revision += 1
        return ParagraphEdit(start, removed, added, result)
