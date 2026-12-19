"""Native clipboard rows and reading pane shared by Studio and the picker."""

from __future__ import annotations

import re

from gi.repository import GLib, Gtk, Pango

from mdviewer.controls import icon_button, text_scale
from mdviewer.history import HistoryEntry


def clip_kind(entry: HistoryEntry) -> str:
    """Choose a visual hint from a bounded sample. Never parse or open clipboard data."""
    sample = entry.text[:512].strip()
    if "HTML → Markdown" in entry.source:
        return "Markdown"
    if re.fullmatch(r"https?://\S+", sample, re.IGNORECASE):
        return "Link"
    if re.match(r"```|~~~|(?:def|class|function|import|const|SELECT)\s", sample):
        return "Code"
    if re.match(r"#{1,6}\s|> |!?\[.+?\]\(", sample):
        return "Markdown"
    lines = sample.splitlines()
    if len(lines) > 1:
        if len(lines) > 2 and not lines[1].strip() and not re.match(r"(?:[-+*]|\d+[.)])\s", lines[0]):
            return "Note"
        if re.search(r"^\s*(?:[-+*]|\d+[.)])\s", sample, re.MULTILINE):
            return "List"
        if all(re.search(r"\t|\S {2,}\S|\|", line) for line in lines[:2]):
            return "Table"
        return "Note"
    return "Text"


def _icon(kind: str) -> str:
    return f"markveil-clip-{kind.lower()}-symbolic"


def _count(value: int, noun: str) -> str:
    return f"{value:,} {noun}" if value == 1 else f"{value:,} {noun}s"


def _lines(text: str) -> int:
    return text.count("\n") + int(not text.endswith("\n"))


def clip_row(entry: HistoryEntry, query: str) -> tuple[str, str]:
    kind = clip_kind(entry)
    lines = _lines(entry.text)
    length = _count(lines, "line") if lines > 1 else _count(len(entry.text), "character")
    source = "Manual  ·  " if entry.source.startswith("Manual") else ""
    primary = GLib.markup_escape_text(entry.excerpt(query))
    secondary = f"{source}{kind}  ·  {length}"
    return f'<span weight="medium">{primary}</span>\n<span alpha="76%" size="90%">{secondary}</span>', _icon(kind)


def clip_column(icon_column: int) -> Gtk.TreeViewColumn:
    # Keep the glyph and both lines in a single cell so selection has one continuous outline.
    column = Gtk.TreeViewColumn("Clipboard text")
    glyph = Gtk.CellRendererPixbuf(stock_size=Gtk.IconSize.DND, xpad=12)
    column.pack_start(glyph, False)
    column.add_attribute(glyph, "icon-name", icon_column)
    text = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END, ypad=9)
    column.pack_start(text, True)
    column.add_attribute(text, "markup", 0)
    column.set_expand(True)
    return column


class ClipPreview(Gtk.Box):
    """Exact clipboard text, with the same actions in split and expanded views."""

    def __init__(self, owner, *, split=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.get_style_context().add_class("clipboard-reading")
        heading = Gtk.Box(spacing=9)
        heading.get_style_context().add_class("clip-heading")
        self.glyph = Gtk.Image()
        self.glyph.get_style_context().add_class("clip-kind")
        heading.add(self.glyph)
        self.title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.title.get_style_context().add_class("clipboard-pane-title")
        heading.pack_start(self.title, True, True, 0)
        if split:
            open_document = icon_button("markveil-folder-symbolic", "Open in Documents")
            open_document.connect("clicked", lambda _: owner._open_selected())
            heading.add(open_document)
        copy = Gtk.Button(label="Copy clip", valign=Gtk.Align.CENTER)
        copy.get_style_context().add_class("suggested-action")
        copy.set_tooltip_text("Copy clip (Enter)")
        copy.connect("clicked", lambda _: owner._restore_selected())
        heading.add(copy)
        self.add(heading)

        self.text = Gtk.TextView(
            editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
            left_margin=16, right_margin=16, top_margin=14, bottom_margin=14,
            pixels_above_lines=3, pixels_below_lines=3, pixels_inside_wrap=4,
        )
        self.text.get_accessible().set_name("Selected clip" if split else "Full clipboard text")
        self._title_tag = self.text.get_buffer().create_tag(
            "clip-title", size_points=15.0, weight=Pango.Weight.SEMIBOLD,
        )
        self.text.connect("size-allocate", self._measure)
        self.text.get_style_context().add_class("clipboard-preview")
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.text)
        self.pack_start(scroll, True, True, 0)
        self.metadata = Gtk.Label(xalign=0, wrap=True)
        self.metadata.get_style_context().add_class("clip-metadata")
        self.add(self.metadata)

    def _measure(self, widget, allocation):
        # Center long passages without narrowing preformatted tables or code.
        limit = (970 if widget.get_monospace() else 680) * text_scale(widget)
        margin = max(18, int((allocation.width - limit) / 2))
        if widget.get_left_margin() != margin:
            widget.set_left_margin(margin)
            widget.set_right_margin(margin)

    def display(self, entry: HistoryEntry | None):
        buffer = self.text.get_buffer()
        buffer.set_text(entry.text if entry else "")
        if entry is None:
            self.title.set_text("")
            self.metadata.set_text("")
            self.glyph.clear()
            return
        kind = clip_kind(entry)
        self.title.set_text(kind)
        self.glyph.set_from_icon_name(_icon(kind), Gtk.IconSize.DND)
        self.text.set_monospace(kind in ("Code", "Table", "Markdown"))
        # Use a text tag, keeping selection and copies byte-for-byte faithful.
        if kind == "Note" and (title := re.match(r"[^\r\n]{1,96}(?=\r?\n[ \t]*\r?\n)", entry.text)):
            buffer.apply_tag(self._title_tag, buffer.get_start_iter(), buffer.get_iter_at_offset(title.end()))
        size = f"{entry.size:,} B" if entry.size < 1024 else f"{entry.size / 1024:,.1f} KiB"
        stats = [_count(_lines(entry.text), "line"), _count(len(entry.text), "character"), size]
        if entry.source != "Text":
            stats.insert(0, entry.source)
        self.metadata.set_text("   ·   ".join(stats))


class ClipSplit(Gtk.Paned):
    """Keep both sets of controls reachable as the preview opens and folds."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, wide_handle=True)
        self.get_accessible().set_name("Clipboard list width")
        self.preferred = 0
        self.allocating = False

    def do_get_preferred_width(self):
        # The preview disappears on the next compact allocation.
        minimum, natural = Gtk.Paned.do_get_preferred_width(self)
        return min(220, minimum), natural

    def do_get_preferred_width_for_height(self, _height):
        return self.do_get_preferred_width()

    def fit_width(self, requested: int, available: int) -> int | None:
        scale = text_scale(self)
        left = max(230, round(202 * scale))
        right = max(275, round(228 * scale))
        if available < left + right + 12:
            return None  # The preview folds away after this allocation.
        return max(left, min(requested, available - right - 12))

    def do_size_allocate(self, allocation):
        self.allocating = True
        try:
            if self.get_child2() and self.get_child2().get_visible():
                target = self.preferred or max(284, min(420, round(allocation.width * .39)))
                width = self.fit_width(target, allocation.width)
                if width is not None and self.get_position() != width:
                    self.set_position(width)
            Gtk.Paned.do_size_allocate(self, allocation)
        finally:
            self.allocating = False
