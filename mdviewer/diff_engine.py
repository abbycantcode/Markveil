"""Diff engine: line change tracking, git HEAD diffing, and semantic HTML rendering."""

from __future__ import annotations

import bisect
import difflib
import html
import os
import re
import subprocess
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path

_FENCE_OPEN_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})(.*)$")
_ATX_HEADING_RE = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_INLINE_TOKEN_RE = re.compile(r"\w+|\s+|[^\w\s]+")
_MAX_INLINE_DIFF_LINES = 200


@dataclass
class DiffReport:
    """Result of comparing two text revisions or files."""

    old_label: str
    new_label: str
    additions: int
    deletions: int
    hunks_count: int
    html: str
    error: str | None = None


def compute_changed_lines(old_text: str, new_text: str) -> set[int]:
    """Return 1-based line numbers in new_text that were inserted or replaced."""
    if old_text == new_text:
        return set()
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=True)
    changed: set[int] = set()
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag in ("insert", "replace"):
            changed.update(range(j1 + 1, j2 + 1))
    return changed


def _index_headings(lines: list[str]) -> list[tuple[int, str]]:
    """Return sorted list of (1-based line, heading_text) outside fenced code blocks."""
    headings: list[tuple[int, str]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for idx, line in enumerate(lines, start=1):
        if not in_fence:
            if "`" in line or "~" in line:
                fm = _FENCE_OPEN_RE.match(line)
                if fm:
                    seq = fm.group(1)
                    info = fm.group(2)
                    if not (seq[0] == "`" and "`" in info):
                        in_fence = True
                        fence_char = seq[0]
                        fence_len = len(seq)
                        continue
            if "#" in line:
                hm = _ATX_HEADING_RE.match(line)
                if hm:
                    headings.append((idx, f"{hm.group(1)} {hm.group(2).strip()}"))
        else:
            if fence_char in line:
                stripped = line.strip()
                if (
                    stripped
                    and len(stripped) >= fence_len
                    and stripped == fence_char * len(stripped)
                ):
                    in_fence = False
                    fence_char = ""
                    fence_len = 0
    return headings


def _nearest_heading(headings: list[tuple[int, str]], line_no_1based: int) -> str | None:
    """Find the nearest Markdown heading at or before line_no_1based."""
    if not headings:
        return None
    idx = bisect.bisect_right(headings, (line_no_1based, "\uffff")) - 1
    if idx < 0:
        return None
    return headings[idx][1]


def _render_inline_pair(old_line: str, new_line: str) -> tuple[str, str]:
    """Compute HTML with inline <del class='diff-word'> / <ins class='diff-word'> spans."""
    if len(old_line) > 1000 or len(new_line) > 1000:
        return html.escape(old_line), html.escape(new_line)

    old_tokens = _INLINE_TOKEN_RE.findall(old_line)
    new_tokens = _INLINE_TOKEN_RE.findall(new_line)
    matcher = difflib.SequenceMatcher(a=old_tokens, b=new_tokens, autojunk=True)

    old_out: list[str] = []
    new_out: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        old_seg = html.escape("".join(old_tokens[i1:i2]))
        new_seg = html.escape("".join(new_tokens[j1:j2]))
        if tag == "equal":
            old_out.append(old_seg)
            new_out.append(new_seg)
        elif tag == "delete":
            old_out.append(f'<del class="diff-word">{old_seg}</del>')
        elif tag == "insert":
            new_out.append(f'<ins class="diff-word">{new_seg}</ins>')
        elif tag == "replace":
            if old_seg:
                old_out.append(f'<del class="diff-word">{old_seg}</del>')
            if new_seg:
                new_out.append(f'<ins class="diff-word">{new_seg}</ins>')
    return "".join(old_out), "".join(new_out)


def _hunk_sections(
    group: list[tuple[str, int, int, int, int]],
    new_headings: list[tuple[int, str]],
    old_headings: list[tuple[int, str]],
    new_lines: list[str],
    old_lines: list[str],
) -> str:
    """Name the changed lines, not the surrounding context or the next surviving heading."""
    sections: dict[str, None] = {}
    for tag, i1, i2, j1, j2 in group:
        if tag == "equal":
            continue
        # Include removed headings, even when the section was at the end of the file.
        for headings, lines, start, end in (
            (old_headings, old_lines, i1, i2), (new_headings, new_lines, j1, j2),
        ):
            while start < end and not lines[start].strip():
                start += 1
            if start == end:
                continue
            first = bisect.bisect_left(headings, (start + 1,))
            last = bisect.bisect_left(headings, (end + 1,))
            if first == last or headings[first][0] > start + 1:
                heading = _nearest_heading(headings, start + 1)
                if heading:
                    sections[heading] = None
            for _, title in headings[first:last]:
                sections[title] = None
    return " · ".join(sections)


def _format_hunk_header(group: list[tuple[str, int, int, int, int]]) -> str:
    i_start = group[0][1] + 1
    i_len = group[-1][2] - group[0][1]
    j_start = group[0][3] + 1
    j_len = group[-1][4] - group[0][3]

    return f"@@ -{i_start},{i_len} +{j_start},{j_len} @@"


def _render_diff_row(
    css_class: str,
    old: tuple[int | str, str],
    new: tuple[int | str, str],
    *,
    split: bool,
    sign: str = " ",
) -> str:
    old_no, old_code = old
    new_no, new_code = new
    if split:
        cells = (
            f'<td class="diff-ln">{old_no}</td><td class="diff-code">{old_code}</td>'
            f'<td class="diff-ln">{new_no}</td><td class="diff-code">{new_code}</td>'
        )
    else:
        code = old_code if sign == "-" else new_code
        cells = (
            f'<td class="diff-ln">{old_no}</td><td class="diff-ln">{new_no}</td>'
            f'<td class="diff-sign">{sign}</td><td class="diff-code">{code}</td>'
        )
    return f'<tr class="{css_class}">{cells}</tr>'


def render_diff_html(
    old_text: str,
    new_text: str,
    old_label: str = "Before",
    new_label: str = "After",
    mode: str = "unified",
    context_lines: int = 3,
) -> tuple[str, int, int, int]:
    """Render escaped semantic HTML diff and return (html, additions, deletions, hunks_count)."""
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=True)
    groups = list(matcher.get_grouped_opcodes(n=context_lines))

    additions = 0
    deletions = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("insert", "replace"):
            additions += j2 - j1
        if tag in ("delete", "replace"):
            deletions += i2 - i1

    hunks_count = len(groups)
    before, after = html.escape(old_label), html.escape(new_label)
    if mode == "split":
        header_html = (
            '<div class="diff-sides">'
            '<div class="diff-header">'
            f'<span class="diff-labels" title="{before}">{before}</span>'
            f'<span class="diff-stat-del" aria-label="{deletions} deletions">-{deletions}</span></div>'
            '<div class="diff-header">'
            f'<span class="diff-labels" title="{after}">{after}</span>'
            f'<span class="diff-stat-add" aria-label="{additions} additions">+{additions}</span></div>'
            '</div>'
        )
    else:
        header_html = (
            '<div class="diff-header">'
            f'<span class="diff-labels">{before} &rarr; {after}</span>'
            f'<span class="diff-stats"><span class="diff-stat-add">+{additions}</span>'
            f'<span class="diff-stat-del">-{deletions}</span></span>'
            "</div>"
        )

    if not groups:
        body = (
            '<div class="diff-container">'
            f"{header_html}"
            '<p class="diff-empty">No changes between revisions.</p>'
            "</div>"
        )
        return body, 0, 0, 0

    old_headings = _index_headings(old_lines)
    new_headings = _index_headings(new_lines)

    is_split = mode == "split"
    table_cls = "diff-table diff-split" if is_split else "diff-table"
    gutter = '<col class="diff-gutter">'
    columns = (
        f"{gutter}<col>{gutter}<col>" if is_split
        else f'{gutter}{gutter}<col class="diff-sign"><col>'
    )
    colspan = 4
    rows: list[str] = []

    links: list[str] = []
    for number, group in enumerate(groups, 1):
        sections = html.escape(_hunk_sections(group, new_headings, old_headings, new_lines, old_lines))
        position = _format_hunk_header(group)
        title = f"{position} &mdash; {sections}" if sections else position
        anchor = f"diff-change-{number}"
        controls = []
        if hunks_count > 1:
            links.append(f'<li><a href="#{anchor}">{sections or position}</a></li>')
            if number > 1:
                controls.append(f'<a href="#diff-change-{number - 1}">Previous</a>')
            controls.append(f'<a href="#diff-index">{number} of {hunks_count}</a>')
            if number < hunks_count:
                controls.append(f'<a href="#diff-change-{number + 1}">Next</a>')
            title = f'{" · ".join(controls)} &nbsp; {title}'
        rows.append(
            f'<tr class="diff-hunk-heading" id="{anchor}"><td colspan="{colspan}">{title}</td></tr>'
        )
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                for offset in range(i2 - i1):
                    code = html.escape(old_lines[i1 + offset])
                    rows.append(_render_diff_row(
                        "diff-line-ctx",
                        (i1 + offset + 1, code),
                        (j1 + offset + 1, code),
                        split=is_split,
                    ))
                continue

            old_slice = old_lines[i1:i2]
            new_slice = new_lines[j1:j2]
            paired = min(len(old_slice), len(new_slice))
            if paired > _MAX_INLINE_DIFF_LINES:
                paired = 0

            inline_old: list[str] = []
            inline_new: list[str] = []
            for old_line, new_line in zip(old_slice[:paired], new_slice[:paired]):
                old_code, new_code = _render_inline_pair(old_line, new_line)
                inline_old.append(old_code)
                inline_new.append(new_code)
            inline_old.extend(html.escape(line) for line in old_slice[paired:])
            inline_new.extend(html.escape(line) for line in new_slice[paired:])
            old_rows = enumerate(inline_old, start=i1 + 1)
            new_rows = enumerate(inline_new, start=j1 + 1)
            empty = ("", "")

            if is_split:
                for old_row, new_row in zip_longest(old_rows, new_rows, fillvalue=empty):
                    if old_row == empty:
                        css_class = "diff-line-add"
                    elif new_row == empty:
                        css_class = "diff-line-del"
                    else:
                        css_class = "diff-line-del diff-line-add"
                    rows.append(_render_diff_row(css_class, old_row, new_row, split=True))
            else:
                rows.extend(
                    _render_diff_row("diff-line-del", old_row, empty, split=False, sign="-")
                    for old_row in old_rows
                )
                rows.extend(
                    _render_diff_row("diff-line-add", empty, new_row, split=False, sign="+")
                    for new_row in new_rows
                )

    index_html = (
        '<details id="diff-index" class="diff-header">'
        f'<summary>{hunks_count} changes by section</summary><ol>{"".join(links)}</ol></details>'
        if links else ""
    )
    full_html = (
        '<div class="diff-container">'
        f"{header_html}{index_html}"
        f'<table class="{table_cls}"><colgroup>{columns}</colgroup>'
        f'<tbody>{"".join(rows)}</tbody></table>'
        "</div>"
    )
    return full_html, additions, deletions, hunks_count


def diff_texts(
    old_text: str,
    new_text: str,
    old_label: str = "Before",
    new_label: str = "After",
    mode: str = "unified",
) -> DiffReport:
    """Compare two strings and produce a DiffReport with rendered HTML."""
    norm_mode = mode if mode in ("unified", "split") else "unified"
    diff_html, adds, dels, hunks = render_diff_html(
        old_text, new_text, old_label=old_label, new_label=new_label, mode=norm_mode
    )
    return DiffReport(
        old_label=old_label,
        new_label=new_label,
        additions=adds,
        deletions=dels,
        hunks_count=hunks,
        html=diff_html,
        error=None,
    )


def diff_files(path_a: str, path_b: str, mode: str = "unified") -> DiffReport:
    """Read two files and compare them, returning a non-crashing DiffReport on error."""
    try:
        text_a = Path(path_a).read_text(encoding="utf-8", errors="replace")
        text_b = Path(path_b).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return DiffReport(
            old_label=path_a,
            new_label=path_b,
            additions=0,
            deletions=0,
            hunks_count=0,
            html="",
            error=f"Failed to read file for diff: {exc}",
        )
    return diff_texts(
        text_a,
        text_b,
        old_label=Path(path_a).name,
        new_label=Path(path_b).name,
        mode=mode,
    )


def diff_git_head(
    file_path: str, revision: str = "HEAD", mode: str = "unified"
) -> DiffReport:
    """Compare a working-tree file against a git revision without crashing on errors."""
    if not revision or revision.startswith("-"):
        return DiffReport(
            old_label=revision or "HEAD",
            new_label=file_path,
            additions=0,
            deletions=0,
            hunks_count=0,
            html="",
            error=f"Invalid git revision: {revision!r}",
        )

    target = Path(file_path).resolve()
    if not target.is_file():
        return DiffReport(
            old_label=f"{revision}:{file_path}",
            new_label=file_path,
            additions=0,
            deletions=0,
            hunks_count=0,
            html="",
            error=f"File not found: {file_path}",
        )

    try:
        top_proc = subprocess.run(
            ["git", "-C", str(target.parent), "rev-parse", "--show-toplevel"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as exc:
        return DiffReport(
            old_label=f"{revision}:{target.name}",
            new_label=target.name,
            additions=0,
            deletions=0,
            hunks_count=0,
            html="",
            error=f"Git command failed: {exc}",
        )

    if top_proc.returncode != 0:
        err = top_proc.stderr.strip() or "Not inside a git repository."
        return DiffReport(
            old_label=f"{revision}:{target.name}",
            new_label=target.name,
            additions=0,
            deletions=0,
            hunks_count=0,
            html="",
            error=err,
        )

    repo_root = str(Path(top_proc.stdout.strip()).resolve())
    relpath = Path(os.path.relpath(target, repo_root)).as_posix()

    try:
        ls_proc = subprocess.run(
            ["git", "-C", repo_root, "ls-files", "--error-unmatch", "--", relpath],
            shell=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if ls_proc.returncode != 0:
            return DiffReport(
                old_label=f"{revision}:{relpath}",
                new_label=relpath,
                additions=0,
                deletions=0,
                hunks_count=0,
                html="",
                error=f"File is untracked in git: {relpath}",
            )

        show_proc = subprocess.run(
            ["git", "-C", repo_root, "show", f"{revision}:{relpath}"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as exc:
        return DiffReport(
            old_label=f"{revision}:{relpath}",
            new_label=relpath,
            additions=0,
            deletions=0,
            hunks_count=0,
            html="",
            error=f"Git command failed: {exc}",
        )

    if show_proc.returncode != 0:
        err = show_proc.stderr.strip() or f"Revision {revision}:{relpath} not found."
        return DiffReport(
            old_label=f"{revision}:{relpath}",
            new_label=relpath,
            additions=0,
            deletions=0,
            hunks_count=0,
            html="",
            error=err,
        )

    try:
        new_text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return DiffReport(
            old_label=f"{revision}:{relpath}",
            new_label=relpath,
            additions=0,
            deletions=0,
            hunks_count=0,
            html="",
            error=f"Failed to read working file: {exc}",
        )

    return diff_texts(
        show_proc.stdout,
        new_text,
        old_label=f"{relpath} ({revision})",
        new_label=f"{relpath} (Working Tree)",
        mode=mode,
    )
