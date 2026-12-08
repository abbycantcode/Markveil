"""Reuse rendered blocks when a Markdown edit is local to independent paragraphs."""

from __future__ import annotations

from dataclasses import dataclass, replace
import re
import secrets

from mdviewer.markdown_engine import RenderResult, extract_headings, render_document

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
    revision: int = 0

    @classmethod
    def from_render(cls, source: str, result: RenderResult) -> ParagraphPreview | None:
        if (result.file_kind != "markdown" or result.front_matter is not None
                or result.vendor_assets or _NONLOCAL.search(source)):
            return None
        blocks = _BREAK.split(source.strip("\n"))
        fragments = _ELEMENT_BOUNDARY.split(result.body_markup)
        if len(blocks) != len(fragments):
            return None
        for block, fragment in zip(blocks, fragments):
            if fragment.startswith("<p>") and fragment.endswith("</p>") and _paragraph(block):
                continue
            if fragment.startswith("<h") and _HEADING.fullmatch(block):
                continue
            return None
        return cls(blocks, fragments)

    def update(
        self, source: str, previous: RenderResult, *, theme: str, hard_breaks: bool
    ) -> ParagraphEdit | None:
        blocks = _BREAK.split(source.strip("\n"))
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
            partial = render_document(
                "\n\n".join(changed), theme=theme, hard_breaks=hard_breaks,
                literal_domain_wildcards=hard_breaks,
            )
            if partial.vendor_assets:
                return None
            added = _ELEMENT_BOUNDARY.split(partial.body_markup)
            if len(added) != len(changed) or not all(f.startswith("<p>") and f.endswith("</p>") for f in added):
                return None
            nonce = partial.nonce
        else:
            nonce = secrets.token_urlsafe(16)
        self.blocks = blocks
        self.fragments[start:old_end] = added
        body = "\n".join(self.fragments)
        # The live WebKit document keeps its navigation's CSP. The standalone
        # HTML for this revision must carry its own matching policy and script.
        header = previous.html[:previous.body_start].replace(
            f"'nonce-{previous.nonce}'", f"'nonce-{nonce}'", 1
        )
        footer = previous.html[previous.body_end:].replace(
            f'<script nonce="{previous.nonce}">', f'<script nonce="{nonce}">', 1
        )
        headings = previous.headings
        positions = [n for n, line in enumerate(source.splitlines(), 1) if line.startswith("#")]
        if len(positions) != len(headings):
            headings = extract_headings(source)
        elif any(h.line != n for h, n in zip(headings, positions)):
            headings = [replace(h, line=n) for h, n in zip(headings, positions)]
        result = replace(previous, html=header + body + footer, nonce=nonce,
                         body_start=len(header), body_end=len(header) + len(body), headings=headings)
        self.revision += 1
        return ParagraphEdit(start, removed, added, result)
