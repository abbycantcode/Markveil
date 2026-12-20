"""Native clipboard rows and reading pane shared by Studio and the picker."""

from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache
from itertools import islice

from gi.repository import Gio, GLib, Gtk, Pango

from mdviewer.controls import attach_menu, icon_button, search_field, text_scale
from mdviewer.history import HistoryEntry
from mdviewer.search_text import match_ranges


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


class ClipFilter(Gtk.MenuButton):
    """Filter the current search locally, including in the multi-select picker."""

    TYPES = {"": "All types", "Note": "Notes", "Text": "Text", "Link": "Links", "Code": "Code",
             "Markdown": "Markdown", "List": "Lists", "Table": "Tables"}

    def __init__(self, owner, kind=""):
        super().__init__(relief=Gtk.ReliefStyle.NONE)
        self.owner = owner
        self.get_style_context().add_class("clip-filter")
        self.panel = Gtk.Popover.new(self)
        self.panel.get_style_context().add_class("markveil-popover")
        self.panel.get_style_context().add_class("clip-types")
        attach_menu(self, self.panel)
        self.items = {}
        choices = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin=5, width_request=195)
        for key, title in self.TYPES.items():
            item = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
            line = Gtk.Box(spacing=9)
            line.add(Gtk.Image.new_from_icon_name(_icon(key or "stack"), Gtk.IconSize.LARGE_TOOLBAR))
            line.pack_start(Gtk.Label(label=title, xalign=0), True, True, 0)
            count = Gtk.Label()
            line.add(count)
            item.add(line)
            item.connect("clicked", self._choose, key)
            choices.add(item)
            self.items[key] = item, count
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        scroll.add(choices)
        self.panel.add(scroll)
        scroll.show_all()
        self.panel.connect("show", lambda *_: scroll.set_max_content_height(
            max(120, self.get_toplevel().get_allocated_height() - 126)))
        self.set_kind(kind)

    def field(self):
        line = Gtk.Box(spacing=6)
        line.pack_start(search_field(self.owner.search), True, True, 0)
        line.add(self)
        return line

    def set_kind(self, kind):
        self.kind = kind
        name = self.TYPES[kind]
        hint = f"Filter by type · {name} (Alt+T)"
        self.get_accessible().set_name(hint)
        self.set_tooltip_text(hint)
        icon = _icon(kind) if kind else "markveil-filter-symbolic"
        self.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR))
        self._mark(self, bool(kind))
        for key, (item, _) in self.items.items():
            self._mark(item, key == kind)

    @staticmethod
    def _mark(widget, current):
        style = widget.get_style_context()
        if current:
            style.add_class("current")
        else:
            style.remove_class("current")

    def _choose(self, _item, kind):
        self.panel.popdown()
        self.set_kind(kind)
        self.owner.refresh()
        self.owner.search.grab_focus()

    def matches(self, entries):
        counts = Counter()
        result = []
        for entry in entries:
            kind = clip_kind(entry)
            counts[kind] += 1
            if not self.kind or self.kind == kind:
                result.append(entry)
        counts[""] = len(entries)
        for kind, (item, count) in self.items.items():
            count.set_text(str(counts[kind]))
            item.set_sensitive(not kind or bool(counts[kind]))
            suffix = ", selected" if self.kind == kind else ""
            item.get_accessible().set_name(f"{self.TYPES[kind]}, {counts[kind]}{suffix}")
        return result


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


def _highlight_row(_column, cell, _model, _row, query):
    # GtkCellRendererText has already parsed the escaped excerpt. Pango
    # attributes use UTF-8 byte indices, unlike GtkTextBuffer offsets.
    needle = query()
    if not needle:
        return
    primary = cell.props.text.partition("\n")[0]
    styles = cell.props.attributes.copy()
    for start, end in match_ranges(primary, needle, limit=12):
        for attr in (Pango.attr_underline_new(Pango.Underline.SINGLE), Pango.attr_weight_new(Pango.Weight.BOLD)):
            attr.start_index = len(primary[:start].encode())
            attr.end_index = len(primary[:end].encode())
            styles.change(attr)
    cell.props.attributes = styles


@lru_cache(maxsize=16)
def _row_icon(name: str) -> Gio.ThemedIcon:
    # GtkCellRendererPixbuf's icon-name fallback can substitute the installed
    # "markveil" launcher. Keep one exact themed icon per clip type instead.
    return Gio.ThemedIcon.new(name)


def _set_row_icon(_column, cell, model, row, icon_column):
    cell.props.gicon = _row_icon(model.get_value(row, icon_column))


def clip_column(icon_column: int, query) -> Gtk.TreeViewColumn:
    # Keep the glyph and both lines in a single cell so selection has one continuous outline.
    column = Gtk.TreeViewColumn("Clipboard text")
    glyph = Gtk.CellRendererPixbuf(stock_size=Gtk.IconSize.DND, xpad=12)
    column.pack_start(glyph, False)
    column.set_cell_data_func(glyph, _set_row_icon, icon_column)
    text = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END, ypad=8)
    column.pack_start(text, True)
    column.add_attribute(text, "markup", 0)
    column.set_cell_data_func(text, _highlight_row, query)
    column.set_expand(True)
    return column


class ClipPreview(Gtk.Box):
    """Exact clipboard text, with the same actions in split and expanded views."""

    def __init__(self, owner, *, split=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.get_style_context().add_class("clipboard-reading")
        self.heading = heading = Gtk.Box(spacing=6)
        heading.get_style_context().add_class("clip-heading")
        self.glyph = Gtk.Image()
        self.glyph.get_style_context().add_class("clip-kind")
        heading.add(self.glyph)
        self.title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.title.get_style_context().add_class("clipboard-pane-title")
        heading.pack_start(self.title, True, True, 0)
        keep = icon_button("markveil-inbox-symbolic", "Keep in Inbox")
        keep.connect("clicked", lambda _: owner._keep_selected())
        heading.add(keep)
        open_document = icon_button("markveil-folder-symbolic", "Open in Documents" if owner.embedded else "Open in Markveil")
        open_document.connect("clicked", lambda _: owner._open_selected())
        heading.add(open_document)
        copy = Gtk.Button(valign=Gtk.Align.CENTER)
        self.copy_label = Gtk.Stack(homogeneous=False)
        self.copy_label.add_named(Gtk.Label(label="Copy clip"), "label")
        self.copy_label.add_named(Gtk.Image.new_from_icon_name("markveil-board-copy-symbolic", Gtk.IconSize.MENU), "icon")
        copy.add(self.copy_label)
        copy.get_accessible().set_name("Copy clip")
        copy.get_style_context().add_class("suggested-action")
        copy.set_tooltip_text("Copy clip (Enter)")
        copy.connect("clicked", lambda _: owner._restore_selected())
        heading.add(copy)
        self.add(heading)
        self.connect("size-allocate", self._fit_heading)

        self.text = Gtk.TextView(
            editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
            left_margin=16, right_margin=16, top_margin=14, bottom_margin=14,
            pixels_above_lines=3, pixels_below_lines=3, pixels_inside_wrap=4,
        )
        self.text.get_accessible().set_name("Selected clip" if split else "Full clipboard text")
        buffer = self.text.get_buffer()
        self._title_tag = buffer.create_tag(
            "clip-title", size_points=15.0, weight=Pango.Weight.SEMIBOLD,
        )
        self._marker = buffer.create_tag("clip-marker", weight=Pango.Weight.BOLD)
        self._keyword = buffer.create_tag("clip-keyword", weight=Pango.Weight.SEMIBOLD)
        self._table = buffer.create_tag("clip-table", wrap_mode=Gtk.WrapMode.NONE)
        self._match = buffer.create_tag("clip-match", weight=Pango.Weight.BOLD)
        self._palette = {}
        self._pending_scroll = False
        self._scroll_source = 0
        self.text.connect("style-updated", self._apply_palette)
        self.text.connect("map", self._queue_scroll)
        self.text.connect("unmap", self._cancel_scroll)
        self.text.connect("size-allocate", self._measure)
        self.text.get_style_context().add_class("clipboard-preview")
        self._scroll = Gtk.ScrolledWindow()
        self._scroll.add(self.text)
        self.pack_start(self._scroll, True, True, 0)
        foot = Gtk.Box(spacing=6)
        foot.get_style_context().add_class("clip-metadata")
        self.metadata = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        foot.pack_start(self.metadata, True, True, 0)
        if not split:
            self.pager = Gtk.Box(spacing=3)
            self.previous = icon_button("go-previous-symbolic", "Previous clip (Alt+Left)")
            self.next = icon_button("go-next-symbolic", "Next clip (Alt+Right)")
            self.position = Gtk.Label()
            self.previous.connect("clicked", lambda _: owner._step_preview(-1))
            self.next.connect("clicked", lambda _: owner._step_preview(1))
            for widget in (self.previous, self.position, self.next):
                self.pager.add(widget)
            self.pager.show_all()
            self.pager.set_no_show_all(True)
            foot.add(self.pager)
        self.add(foot)

    def set_position(self, index, total):
        self.pager.set_visible(total > 1 and index >= 0)
        self.position.set_text(f"{index + 1} of {total}" if index >= 0 else "")
        self.previous.set_sensitive(index > 0)
        self.next.set_sensitive(0 <= index < total - 1)

    def _fit_heading(self, widget, allocation):
        width = allocation.width / text_scale(widget)
        self.copy_label.set_visible_child_name("icon" if width < 354 else "label")
        self.glyph.set_visible(width >= 287)
        if hasattr(self, "position"):
            self.position.set_visible(width >= 388)
        style = self.heading.get_style_context()
        if width < 354:
            style.add_class("compact")
        else:
            style.remove_class("compact")

    def _apply_palette(self, text):
        style = text.get_style_context()
        for tag, prop, name in (
            (self._title_tag, "foreground-rgba", "title"),
            (self._marker, "foreground-rgba", "marker"),
            (self._keyword, "foreground-rgba", "keyword"),
            (self._match, "foreground-rgba", "title"),
            (self._match, "background-rgba", "match"),
        ):
            found, color = style.lookup_color("mv_clip_" + name)
            if found and self._palette.get((tag, prop)) != color:
                self._palette[tag, prop] = color
                tag.set_property(prop, color)

    def _measure(self, widget, allocation):
        # Center long passages without narrowing preformatted tables or code.
        limit = (970 if widget.get_monospace() else 680) * text_scale(widget)
        margin = max(18, int((allocation.width - limit) / 2))
        if widget.get_left_margin() != margin:
            widget.set_left_margin(margin)
            widget.set_right_margin(margin)

    def _cancel_scroll(self, _text):
        if self._scroll_source:
            GLib.source_remove(self._scroll_source)
            self._scroll_source = 0

    def _queue_scroll(self, text):
        # GTK validates long documents incrementally, after the first
        # allocation. A stack page can even be mapped at 1×1 initially.
        if self._pending_scroll and text.get_mapped() and not self._scroll_source:
            self._scroll_source = GLib.idle_add(self._scroll_to_hit, priority=GLib.PRIORITY_LOW)

    def _scroll_to_hit(self):
        self._scroll_source = 0
        self._pending_scroll = False
        buffer = self.text.get_buffer()
        hit = self.text.get_iter_location(buffer.get_iter_at_mark(buffer.get_insert()))
        # Jump directly on document replacement. An animated scroll can
        # run into a different clip when paging rapidly.
        for adjustment, position in ((self._scroll.get_vadjustment(), hit.y), (self._scroll.get_hadjustment(), hit.x)):
            adjustment.set_value(max(0, position - .18 * adjustment.get_page_size()))
        return GLib.SOURCE_REMOVE

    def _align_table(self, sample):
        # Only measure the first screenful. Let wide tab-separated tables
        # scroll horizontally without substituting spaces in the original.
        rows = [line.split("\t", 16) for line in sample[:16384].splitlines()[:64]]
        if not rows or len(rows[0]) < 2 or any(len(row) != len(rows[0]) for row in rows):
            return
        tabs = Pango.TabArray.new(len(rows[0]) - 1, True)
        offset = 0
        for index, cells in enumerate(zip(*(row[:-1] for row in rows))):
            layout = self.text.create_pango_layout("\n".join(cell[:256] for cell in cells))
            offset += layout.get_pixel_size()[0] + round(24 * text_scale(self))
            tabs.set_tab(index, Pango.TabAlign.LEFT, offset)
        self._table.props.tabs = tabs
        buffer = self.text.get_buffer()
        buffer.apply_tag(self._table, *buffer.get_bounds())

    def display(self, entry: HistoryEntry | None, query: str = ""):
        buffer = self.text.get_buffer()
        self._cancel_scroll(self.text)
        self._pending_scroll = False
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
        # Keep the clip literal. Only decorate a bounded prefix, even for
        # megabyte clips with many thousands of tokens or short lines.
        def mark(tag, start, end):
            buffer.apply_tag(tag, buffer.get_iter_at_offset(start), buffer.get_iter_at_offset(end))

        sample = entry.text[:65536]
        if kind == "Note" and (title := re.match(r"[^\r\n]{1,96}(?=\r?\n[ \t]*\r?\n)", entry.text)):
            mark(self._title_tag, 0, title.end())
        if kind in {"List", "Note", "Markdown"}:
            markers = re.finditer(r"^[ \t]*(?:[-*+>]|\d+[.)]|#{1,6})(?=[ \t])", sample, re.MULTILINE)
            for marker in islice(markers, 256):
                mark(self._marker, *marker.span())
        elif kind == "Table":
            self._align_table(sample)
            mark(self._marker, 0, len(sample.partition("\n")[0]))
        elif kind == "Code":
            words = re.finditer(
                r"\b(?:class|def|import|return|async|await|function|const|let|var|if|else|for|in|from|"
                r"SELECT|FROM|WHERE|AND|OR|JOIN|GROUP|ORDER|BY|LIMIT|AS)\b", sample,
            )
            for word in islice(words, 256):
                mark(self._keyword, *word.span())
        matches = list(match_ranges(entry.text, query))
        for start, end in matches:
            mark(self._match, start, end)
        buffer.place_cursor(buffer.get_iter_at_offset(matches[0][0] if matches else 0))
        self._pending_scroll = True
        self._queue_scroll(self.text)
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
