"""Document sidebar with Outline, Context Inspector, Review Comments, and Agentic Env tabs."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from html import escape
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")

from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from mdviewer.clipboard import write_clipboard_text  # noqa: E402
from mdviewer.context_inspector import DocumentContextReport, SectionStats  # noqa: E402
from mdviewer.controls import ActionMenu, icon_button  # noqa: E402
from mdviewer.env_browser import AgenticEnvBrowser  # noqa: E402
from mdviewer.markdown_engine import HeadingItem  # noqa: E402
from mdviewer.notes_store import NoteStore  # noqa: E402
from mdviewer.review_comments import (  # noqa: E402
    ReviewComment,
    default_review_path,
    export_markdown,
)


_backlinks = ThreadPoolExecutor(max_workers=1, thread_name_prefix="note-backlinks")


class DocumentRow(Gtk.ListBoxRow):
    """Move an open document within this notebook without exporting file data."""

    def __init__(self, document, label, move):
        super().__init__()
        self.document = document
        self._move = move
        # ListBoxRow shares its parent's event window. Give the label a
        # pointer target while leaving the close button's own window on top.
        drag = Gtk.EventBox(visible_window=False)
        drag.add(label)
        self.add(drag)
        target = [Gtk.TargetEntry.new("application/x-markveil-tab", Gtk.TargetFlags.SAME_APP, 0)]
        drag.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, target, Gdk.DragAction.MOVE)
        # A drag takes the release event away from GtkListBox. Don't leave
        # its click gesture waiting for a release on the next document.
        self._pending_click = False
        drag.connect("button-press-event", self._press)
        drag.connect("drag-begin", self._begin_drag)
        drag.connect("drag-end", self._end_drag)
        drag.connect("button-release-event", self._clicked)
        self.drag_dest_set(Gtk.DestDefaults.MOTION, target, Gdk.DragAction.MOVE)
        self.connect("drag-motion", self._motion)
        self.connect("drag-leave", self._clear_drop)
        self.connect("drag-drop", self._drop)
        self.connect("key-press-event", self._key)

    def _press(self, _widget, event):
        self._pending_click = event.button == 1
        return self._pending_click

    def _begin_drag(self, _widget, context):
        self._pending_click = False
        title = self.get_accessible().get_name()
        self._ghost = Gtk.Label(label=title, width_chars=min(26, len(title) + 2),
                                ellipsize=Pango.EllipsizeMode.MIDDLE)
        self._ghost.get_style_context().add_class("markveil-tab-drag")
        self._ghost.show()
        Gtk.drag_set_icon_widget(context, self._ghost, -12, -12)

    def _end_drag(self, _widget, _context):
        self._ghost.destroy()
        self._ghost = None

    def _clicked(self, widget, event):
        if event.button != 1:
            return False
        pending, self._pending_click = self._pending_click, False
        if (pending and 0 <= event.x < widget.get_allocated_width()
                and 0 <= event.y < widget.get_allocated_height()):
            self.activate()
        return True

    def _key(self, _row, event):
        if event.state & Gtk.accelerator_get_default_mod_mask() != Gdk.ModifierType.MOD1_MASK:
            return False
        if event.keyval not in (Gdk.KEY_Up, Gdk.KEY_Down):
            return False
        index = self.get_index() + (1 if event.keyval == Gdk.KEY_Down else -1)
        if index >= 0 and self.get_parent().get_row_at_index(index):
            self._move(self.document, index)
        return True

    def _destination(self, context, y):
        widget = Gtk.drag_get_source_widget(context)
        source = widget.get_parent() if widget else None
        if not isinstance(source, DocumentRow) or source.get_parent() is not self.get_parent():
            return None
        after = y >= self.get_allocated_height() / 2
        index = self.get_index() + int(after)
        if source.get_index() < index:
            index -= 1
        return source, index, after

    def _motion(self, _row, context, _x, y, _time):
        self._clear_drop()
        destination = self._destination(context, y)
        if destination:
            source, index, after = destination
            if source.get_index() != index:
                self.get_style_context().add_class("drop-after" if after else "drop-before")
        return False  # GTK negotiates MOVE, and still accepts external file drops on the window.

    def _clear_drop(self, *_args):
        self.get_style_context().remove_class("drop-before")
        self.get_style_context().remove_class("drop-after")

    def _drop(self, _row, context, _x, y, timestamp):
        self._clear_drop()
        destination = self._destination(context, y)
        if not destination:
            return False
        source, index, _ = destination
        if source.get_index() != index:
            self._move(source.document, index)
        Gtk.drag_finish(context, True, False, timestamp)
        return True


def _empty_inspector(icon: str, title: str, hint: str) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5,
                  valign=Gtk.Align.START, halign=Gtk.Align.CENTER,
                  margin_start=14, margin_end=14, margin_top=22, margin_bottom=12)
    glyph = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR)
    glyph.set_halign(Gtk.Align.CENTER)
    glyph.get_style_context().add_class("inspector-glyph")
    box.add(glyph)
    for text, style in ((title, "sidebar-section-title"), (hint, "muted-label")):
        line = Gtk.Label(label=text, justify=Gtk.Justification.CENTER,
                         max_width_chars=26, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        line.get_style_context().add_class(style)
        box.add(line)
    return box


def _format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


class _OutlineTitle(Gtk.CellRendererText):
    """Draw one continuous reading position guide, even in a virtualized tree."""

    def do_render(self, cr, widget, background, cell, flags):
        cr.save()
        context = widget.get_style_context()
        ink = context.get_color(Gtk.StateFlags.NORMAL)
        center = background.x + 7
        cr.set_source_rgba(ink.red, ink.green, ink.blue, .14)
        cr.rectangle(center, background.y, 1, background.height)
        cr.fill()
        if flags & Gtk.CellRendererState.SELECTED:
            ink = context.get_color(Gtk.StateFlags.SELECTED)
            cr.set_source_rgba(ink.red, ink.green, ink.blue, 1)
            cr.set_line_cap(1)
            cr.set_line_width(3)
            cr.move_to(center + .5, background.y + 7)
            cr.line_to(center + .5, background.y + background.height - 7)
            cr.stroke()
        cr.restore()
        # GtkCellRendererText reserves equal padding on the right. Spend that
        # space on the heading instead, keeping the copy column independent.
        cell.width += max(0, self.props.xpad - 5)
        Gtk.CellRendererText.do_render(self, cr, widget, background, cell, flags)


class DocumentSidebar(Gtk.Box):
    """Four-tab document sidebar: Outline, Context Inspector, Review Comments, and Agentic Env."""

    def __init__(
        self,
        *,
        on_new_document: Callable[[], None] | None = None,
        on_heading_clicked: Callable[[HeadingItem], None] | None = None,
        on_section_clicked: Callable[[SectionStats], None] | None = None,
        on_add_comment: Callable[[], None] | None = None,
        on_comment_clicked: Callable[[ReviewComment], None] | None = None,
        on_edit_comment: Callable[[ReviewComment], None] | None = None,
        on_toggle_resolved: Callable[[ReviewComment], None] | None = None,
        on_reattach_comment: Callable[[ReviewComment], None] | None = None,
        on_delete_comment: Callable[[str], None] | None = None,
        on_comments_exported: Callable[[str], None] | None = None,
        on_open_agentic_file: Callable[[str], None] | None = None,
        backlink_source: Callable[[], tuple[NoteStore, str, str] | None] | None = None,
        on_open_note: Callable[[str], object] | None = None,
        on_tab_changed: Callable[[str], None] | None = None,
        on_status_message: Callable[[str], None] | None = None,
        project_root: str | Path | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.get_style_context().add_class("mdv-sidebar")
        self.set_size_request(180, -1)

        self._on_heading_clicked = on_heading_clicked
        self._on_section_clicked = on_section_clicked
        self._on_add_comment = on_add_comment
        self._on_comment_clicked = on_comment_clicked
        self._on_edit_comment = on_edit_comment
        self._on_toggle_resolved = on_toggle_resolved
        self._on_reattach_comment = on_reattach_comment
        self._on_delete_comment = on_delete_comment
        self._on_comments_exported = on_comments_exported
        self._on_open_agentic_file = on_open_agentic_file
        self._backlink_source = backlink_source
        self._on_open_note = on_open_note
        self._backlink_job = None
        self._backlink_card = None
        self._on_tab_changed = on_tab_changed
        self._on_status_message = on_status_message

        self._current_file: str | None = None
        self._current_comments: list[ReviewComment] = []
        self._outline_rows: dict[str, Gtk.TreeIter] = {}
        self._shown_headings: list[HeadingItem] | None = None
        self._shown_report: DocumentContextReport | None = None
        self._get_report: Callable[[], DocumentContextReport | None] | None = None
        self._active_slug: str = ""

        self._context_sibling_buttons: list[Gtk.Button] = []
        self._agentic_context_card: Gtk.Box | None = None

        heading = Gtk.Box(spacing=6)
        heading.get_style_context().add_class("rail-heading")
        section = Gtk.Label(label="Documents", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        section.get_style_context().add_class("rail-title")
        heading.pack_start(section, False, False, 0)
        self._document_count = Gtk.Label(valign=Gtk.Align.CENTER)
        self._document_count.get_style_context().add_class("document-count")
        heading.pack_start(self._document_count, False, False, 0)
        if on_new_document:
            new = Gtk.Button.new_from_icon_name("list-add-symbolic", Gtk.IconSize.MENU)
            new.set_tooltip_text("New document (Ctrl+N)")
            new.get_accessible().set_name("New document")
            new.connect("clicked", lambda _button: on_new_document())
            heading.pack_end(new, False, False, 0)
        self._sections = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, wide_handle=True)
        self._sections.get_style_context().add_class("section-divider")
        self._sections.get_accessible().set_name("Documents and inspector")
        self.pack_start(self._sections, True, True, 0)
        documents = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._sections.pack1(documents, False, False)
        documents.add(heading)
        self.documents = Gtk.ListBox()
        self.documents.get_style_context().add_class("open-documents")
        self.documents.set_selection_mode(Gtk.SelectionMode.SINGLE)
        files = Gtk.ScrolledWindow()
        files.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        files.set_min_content_height(43)
        files.set_max_content_height(186)
        files.set_propagate_natural_height(True)
        files.add(self.documents)
        self._files_scroll = files.get_vadjustment()
        self.documents.connect("row-selected", self._reveal_document)
        self.documents.connect("map", self._reveal_document)
        # A newly opened row may not have an allocation on row-selected.
        # 'changed' is about the scroll range, separate from manual scrolling.
        self._files_scroll.connect("changed", self._reveal_document)
        documents.pack_start(files, True, True, 0)
        self._auto_height = None
        self._sections.connect("size-allocate", self._fit_documents)
        inspector = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._sections.pack2(inspector, True, False)

        self.stack = Gtk.Stack()
        # Keep the reading column still when switching inspectors.
        self.stack.set_hhomogeneous(True)
        self.stack.set_vhomogeneous(False)
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(115)
        self.stack.connect("notify::visible-child-name", self._handle_stack_changed)

        self.switcher = Gtk.StackSwitcher()
        self.switcher.set_stack(self.stack)
        self.switcher.set_homogeneous(False)
        self.switcher.set_spacing(2)
        self.switcher.get_style_context().add_class("sidebar-tabs")
        inspector.add(self.switcher)
        self._tab_captions = {}

        # Build the 4 tabs
        self._build_outline_tab()
        self._build_context_tab()
        self._build_comments_tab()
        self.env_browser = AgenticEnvBrowser(
            on_open_agentic_file, project_root=project_root, compact=True
        )
        self.stack.add_titled(self.env_browser, "env", "Agents")

        inspector.pack_start(self.stack, True, True, 0)
        # GtkStackSwitcher creates its final labels when each page becomes visible.
        self.stack.show_all()
        for button, key, icon in zip(
            self.switcher.get_children(), ("outline", "context", "comments", "env"),
            ("markveil-outline-symbolic", "markveil-context-symbolic",
             "markveil-comments-symbolic", "markveil-agent-symbolic"),
        ):
            button.set_hexpand(True)
            label = button.get_child()
            if not isinstance(label, Gtk.Label):
                continue
            name = label.get_text()
            button.remove(label)
            content = Gtk.Box(spacing=5, halign=Gtk.Align.CENTER)
            content.add(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
            label.set_no_show_all(True)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            self._tab_captions[key] = label
            content.add(label)
            button.add(content)
            button.get_accessible().set_name("Agent environments" if name == "Agents" else name)
            button.set_tooltip_text("Browse agent environments" if name == "Agents" else name)
        self._fit_captions()

    def do_size_allocate(self, allocation) -> None:
        # Update captions before allocating the row. GTK ignores a resize
        # queued from the switcher's own size-allocate callback.
        self._fit_captions(allocation.width)
        Gtk.Box.do_size_allocate(self, allocation)

    def set_document_count(self, count: int) -> None:
        value = str(count)
        if self._document_count.get_text() != value:
            self._document_count.set_text(value)
            self._document_count.get_accessible().set_name(f"Open documents: {count}")

    def _reveal_document(self, *_args) -> None:
        row = self.documents.get_selected_row()
        if row is not None and self.documents.get_mapped():
            rect = row.get_allocation()
            self._files_scroll.clamp_page(rect.y, rect.y + rect.height)

    def _fit_documents(self, paned, allocation) -> None:
        # The default GtkPaned allocation uses the scroll view's minimum.
        # Fit the list to its rows until the user chooses a height.
        if self._auto_height is not None and paned.get_position() != self._auto_height:
            return
        height = paned.get_child1().get_preferred_height()[1]
        target = min(height, max(96, int(allocation.height * 0.46)))
        if target != self._auto_height:
            self._auto_height = target
            paned.set_position(target)

    def _fit_captions(self, width: int | None = None) -> None:
        if width is None:
            width = self.get_allocated_width()
        for name, label in self._tab_captions.items():
            label.set_visible(self.get_active_tab() == name and width >= 225)

    # ------------------------------------------------------------------
    # Tab Builders
    # ------------------------------------------------------------------
    def _build_outline_tab(self) -> None:
        scrolled = Gtk.ScrolledWindow(margin_start=10, margin_end=10)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        # One pair of cell renderers serves the entire outline. Large documents
        # can scroll directly to any heading without allocating per-row widgets.
        self._outline_list = Gtk.TreeView(headers_visible=False, activate_on_single_click=True)
        self._outline_list.get_style_context().add_class("document-outline")
        self._outline_list.get_accessible().set_name("Document outline")
        label = _OutlineTitle(ellipsize=Pango.EllipsizeMode.END, ypad=8)
        title = Gtk.TreeViewColumn("Heading", label, text=0, xpad=1, weight=2)
        title.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
        title.set_expand(True)
        self._outline_list.append_column(title)
        # An icon-name cell also tries "markveil", which can resolve to the desktop launcher.
        copy = Gtk.CellRendererPixbuf(gicon=Gio.ThemedIcon.new("markveil-link-symbolic"), xalign=0.5)
        self._copy_column = Gtk.TreeViewColumn("Copy heading link", copy)
        self._copy_column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
        self._copy_column.set_fixed_width(30)
        self._hovered_heading = None
        self._copy_column.set_cell_data_func(copy, self._link_visibility)
        self._outline_list.connect("motion-notify-event", self._hover_heading)
        self._outline_list.connect("leave-notify-event", self._hover_heading, True)
        self._outline_list.append_column(self._copy_column)
        self._outline_list.set_fixed_height_mode(True)
        self._outline_list.set_tooltip_column(3)
        self._outline_list.connect("row-activated", self._handle_outline_activated)
        scrolled.add(self._outline_list)
        self._outline_content = Gtk.Stack()
        self._outline_content.add_named(scrolled, "headings")
        empty = _empty_inspector("markveil-outline-symbolic", "No headings yet",
                                 "Start a line with # and a space to add a heading.")
        self._outline_content.add_named(empty, "empty")
        self.stack.add_titled(self._outline_content, "outline", "Outline")

    def _build_context_tab(self) -> None:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._context_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._context_refresh_id = 0
        self._context_box.connect("map", self._show_context)
        self._context_box.connect("unmap", self._cancel_context_refresh)
        self._context_box.set_margin_start(13)
        self._context_box.set_margin_end(13)
        self._context_box.set_margin_top(2)
        self._context_box.set_margin_bottom(10)
        scrolled.add(self._context_box)

        self.stack.add_titled(scrolled, "context", "Context")

    def _build_comments_tab(self) -> None:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        self._comments_count_label = Gtk.Label(xalign=0, margin_start=15,
                                                ellipsize=Pango.EllipsizeMode.END)
        self._comments_count_label.get_style_context().add_class("sidebar-section-title")

        actions = Gtk.Box(spacing=2, margin_top=2, margin_end=8)
        actions.pack_start(self._comments_count_label, True, True, 0)
        self._add_comment_btn = icon_button("list-add-symbolic", "Add review comment (Ctrl+Shift+M)")
        self._add_comment_btn.connect("clicked", self._handle_add_comment)
        actions.add(self._add_comment_btn)
        self._review_menu = ActionMenu("Review actions")
        self._review_menu.set_no_show_all(True)
        self._copy_open_btn = self._review_menu.action("Copy open", lambda: self._handle_copy_review(True))
        self._copy_review_btn = self._review_menu.action("Copy all", self._handle_copy_review)
        self._export_review_btn = self._review_menu.action("Export comments…", self.export_review_dialog)
        actions.add(self._review_menu)
        outer.pack_start(actions, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._comments_list = Gtk.ListBox()
        self._comments_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._comments_list.get_style_context().add_class("review-list")
        self._comments_list.get_accessible().set_name("Review comments")
        self._comments_list.set_activate_on_single_click(True)
        self._comments_list.connect("row-activated", self._handle_comment_row_activated)

        empty = _empty_inspector("markveil-comments-symbolic", "No comments yet",
                                 "Select a passage and press Ctrl+Shift+M to comment.")
        self._comments_list.set_placeholder(empty)
        empty.show_all()

        scrolled.add(self._comments_list)
        outer.pack_start(scrolled, True, True, 0)

        self.stack.add_titled(outer, "comments", "Comments")

    # ------------------------------------------------------------------
    # Tab Selection API
    # ------------------------------------------------------------------
    def set_active_tab(self, tab_name: str) -> None:
        if tab_name in ("outline", "context", "comments", "env"):
            self.stack.set_visible_child_name(tab_name)

    def get_active_tab(self) -> str:
        return self.stack.get_visible_child_name() or "outline"

    def _handle_stack_changed(self, stack: Gtk.Stack, _pspec: object) -> None:
        name = stack.get_visible_child_name()
        self._fit_captions()
        if name and self._on_tab_changed:
            self._on_tab_changed(name)

    # ------------------------------------------------------------------
    # Outline Updates
    # ------------------------------------------------------------------
    def update_outline(
        self, headings: list[HeadingItem], file_path: str | None = None
    ) -> None:
        self._current_file = file_path
        if headings == self._shown_headings:
            return
        self._shown_headings = headings
        self._outline_rows.clear()
        self._hovered_heading = None
        model = Gtk.ListStore(str, int, int, str)
        for heading in headings:
            row = model.append((
                heading.text, 17 + 12 * (heading.level - 1),
                Pango.Weight.SEMIBOLD if heading.level == 1 else Pango.Weight.NORMAL,
                escape(f"H{heading.level}: {heading.text} (line {heading.line})"),
            ))
            self._outline_rows.setdefault(heading.slug, row)
        self._outline_list.set_model(model)
        self._select_active_heading()
        self._outline_content.set_visible_child_name("headings" if headings else "empty")

    def set_active_heading(self, slug: str) -> None:
        slug = slug or ""
        if slug == self._active_slug:
            return
        self._active_slug = slug
        self._select_active_heading()

    def _select_active_heading(self) -> None:
        selection = self._outline_list.get_selection()
        active = self._outline_rows.get(self._active_slug)
        if active is not None:
            selection.select_iter(active)
            path = self._outline_list.get_model().get_path(active)
            self._outline_list.scroll_to_cell(path, None, False, 0, 0)
        else:
            selection.unselect_all()

    def _hover_heading(self, tree, event, leave=False):
        hit = None if leave else tree.get_path_at_pos(int(event.x), int(event.y))
        row = hit[0].get_indices()[0] if hit else None
        if row != self._hovered_heading:
            self._hovered_heading = row
            tree.queue_draw()
        return False

    def _link_visibility(self, _column, cell, model, item, *_args):
        selected = self._outline_list.get_selection().iter_is_selected(item)
        hovered = (self._hovered_heading is not None and
                   self._hovered_heading == model.get_path(item).get_indices()[0])
        cell.set_visible(selected or hovered)

    def _handle_outline_activated(self, _tree, path, column) -> None:
        if not self._shown_headings:
            return
        heading = self._shown_headings[path.get_indices()[0]]
        if column != self._copy_column:
            if self._on_heading_clicked:
                self._on_heading_clicked(heading)
            return
        self._select_active_heading()
        prefix = Path(self._current_file).name if self._current_file else ""
        ref = f"{prefix}#{heading.slug}" if prefix else f"#{heading.slug}"
        ok = write_clipboard_text(ref)
        if self._on_status_message:
            self._on_status_message(
                f"Copied {ref}" if ok else "Failed to copy link to clipboard"
            )

    # ------------------------------------------------------------------
    # Context Inspector Updates
    # ------------------------------------------------------------------
    def _add_context_card(self, title: str, spacing: int = 6) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
        card.get_style_context().add_class("context-metric-card")
        heading = Gtk.Label(label=title, xalign=0.0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        heading.get_style_context().add_class("sidebar-section-title")
        card.pack_start(heading, False, False, 0)
        self._context_box.pack_start(card, False, False, 0)
        return card

    def _cancel_context_refresh(self, *_args) -> None:
        if _args and self._backlink_job:
            self._backlink_job.cancel()
            self._backlink_job = None
        if self._context_refresh_id:
            GLib.source_remove(self._context_refresh_id)
            self._context_refresh_id = 0

    def _refresh_context(self) -> bool:
        self._context_refresh_id = 0
        self._show_context()
        return False

    def update_context(
        self, get_report: Callable[[], DocumentContextReport | None] | None, *, defer: bool = False
    ) -> None:
        self._cancel_context_refresh()
        self._get_report = get_report
        if not self._context_box.get_mapped():
            return
        if defer:
            # Rebuild the visible section list once after a burst of typing.
            self._context_refresh_id = GLib.timeout_add(150, self._refresh_context)
        else:
            self._show_context()

    def _show_context(self, _widget: Gtk.Widget | None = None) -> None:
        report = self._get_report() if self._get_report else None
        if report is not None and report is self._shown_report:
            if _widget is not None:
                self.refresh_backlinks()
            return
        self._shown_report = report
        self._context_sibling_buttons = []
        self._agentic_context_card = None
        for child in list(self._context_box.get_children()):
            self._context_box.remove(child)

        if report is None:
            if self._backlink_job:
                self._backlink_job.cancel()
                self._backlink_job = None
            lbl = Gtk.Label(label="Open a document to inspect context metrics.")
            lbl.get_style_context().add_class("muted-label")
            lbl.set_margin_top(20)
            lbl.set_line_wrap(True)
            self._context_box.pack_start(lbl, False, False, 0)
            self._context_box.show_all()
            return

        metrics_card = self._add_context_card("Document metrics")
        lead = Gtk.Box(spacing=8, homogeneous=True, margin_top=2, margin_bottom=4)
        duration = f"~{report.reading_minutes} min" if report.reading_minutes else "< 1 min"
        for name, value in (("Words", f"{report.words:,}"), ("Reading time", duration)):
            metric = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            total = Gtk.Label(label=value, xalign=0, ellipsize=Pango.EllipsizeMode.END)
            total.get_style_context().add_class("context-total")
            total.set_tooltip_text(f"{name} · {value}")
            caption = Gtk.Label(label=name, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
            caption.get_style_context().add_class("muted-label")
            metric.add(total)
            metric.add(caption)
            lead.add(metric)
        metrics_card.add(lead)

        def metric_row(box, label, value, role=None):
            row = Gtk.Box(spacing=8)
            if role:
                dot = Gtk.Label(label="●")
                dot.get_style_context().add_class(role)
                row.add(dot)
            key = Gtk.Label(label=label, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
            key.get_style_context().add_class("muted-label")
            row.pack_start(key, True, True, 0)
            number = Gtk.Label(label=value, xalign=1)
            number.get_style_context().add_class("context-number")
            row.pack_end(number, False, False, 0)
            box.add(row)

        metric_row(metrics_card, "Characters", f"{report.chars:,}")
        metric_row(metrics_card, "Size", _format_bytes(report.bytes_size))
        metric_row(metrics_card, "Lines", f"{report.lines:,}")

        token_card = self._add_context_card("Estimated tokens")
        metric_row(token_card, "Total", f"{report.est_tokens:,}")
        total = report.prose_tokens + report.code_tokens
        if total and report.code_tokens:
            distribution = Gtk.ProgressBar(fraction=report.prose_tokens / total)
            distribution.get_style_context().add_class("context-breakdown")
            distribution.get_accessible().set_name("Prose share of estimated tokens")
            distribution.set_tooltip_text(f"{report.prose_tokens / total:.0%} prose · "
                                          f"{report.code_tokens / total:.0%} code")
            token_card.add(distribution)
        metric_row(token_card, "Prose", f"{report.prose_tokens:,}", "prose-key")
        metric_row(token_card, "Code", f"{report.code_tokens:,}", "code-key")

        art = report.agentic_artifact
        if art is not None or report.is_skill_doc:
            meta_card = self._add_context_card("Agentic artifact" if art is not None else "Agent metadata")
            self._agentic_context_card = meta_card

            if art is not None:
                environment = art.env_source.strip()
                scope = art.scope.strip()
                meta_grid = Gtk.Grid(column_spacing=8, row_spacing=4)
                meta_row = 0
                for name, value in (
                    ("Name", art.name.strip()),
                    ("Environment", environment),
                    ("Type", art.kind.strip()),
                    ("Scope", scope if scope.casefold() != environment.casefold() else ""),
                    ("Always apply", "Yes" if art.always_apply else ""),
                    ("Triggers", ", ".join(filter(None, (trigger.strip() for trigger in art.triggers)))),
                    ("Globs", ", ".join(filter(None, (glob.strip() for glob in art.globs)))),
                    ("Front-matter", ", ".join(report.front_matter_keys)),
                ):
                    if not value:
                        continue
                    key_label = Gtk.Label(label=name, xalign=0.0)
                    key_label.get_style_context().add_class("muted-label")
                    key_label.set_valign(Gtk.Align.START)
                    value_label = Gtk.Label(label=value, xalign=0.0, hexpand=True, wrap=True)
                    value_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                    value_label.set_max_width_chars(18)
                    meta_grid.attach(key_label, 0, meta_row, 1, 1)
                    meta_grid.attach(value_label, 1, meta_row, 1, 1)
                    meta_row += 1
                if meta_row:
                    meta_card.pack_start(meta_grid, False, False, 0)

                normalized_links = [
                    (label.strip(), target.strip())
                    for label, target in art.sibling_links
                    if label.strip() and target.strip()
                ]
                if normalized_links:
                    links_hdr = Gtk.Label(label="Related files")
                    links_hdr.get_style_context().add_class("muted-label")
                    links_hdr.set_xalign(0.0)
                    meta_card.pack_start(links_hdr, False, False, 0)

                    for lbl_text, target in normalized_links:
                        link_btn = Gtk.Button(label=lbl_text)
                        link_btn.set_focus_on_click(False)
                        link_btn.set_tooltip_text(target)
                        link_btn.sibling_path = target  # type: ignore[attr-defined]
                        child_lbl = link_btn.get_child()
                        if isinstance(child_lbl, Gtk.Label):
                            child_lbl.set_xalign(0.0)
                            child_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                        link_btn.connect(
                            "clicked", self._handle_open_sibling_link, target
                        )
                        self._context_sibling_buttons.append(link_btn)
                        meta_card.pack_start(link_btn, False, False, 0)
            else:
                fm_info = (
                    "Front-matter keys: " + ", ".join(report.front_matter_keys)
                    if report.front_matter_keys
                    else "No YAML front-matter keys found."
                )
                skill_lbl = Gtk.Label(label=f"Agent instruction doc · {fm_info}")
                skill_lbl.get_style_context().add_class("muted-label")
                skill_lbl.set_xalign(0.0)
                skill_lbl.set_line_wrap(True)
                skill_lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                meta_card.pack_start(skill_lbl, False, False, 0)

        if report.warnings:
            warn_card = self._add_context_card(
                f"Checks and warnings ({len(report.warnings)})", spacing=4
            )
            for warning in report.warnings:
                wl = Gtk.Label(label=f"• {warning}")
                wl.set_xalign(0.0)
                wl.set_line_wrap(True)
                wl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                wl.set_max_width_chars(30)
                warn_card.pack_start(wl, False, False, 0)

        # Per-section breakdown
        if report.sections:
            sec_hdr = Gtk.Label(label="Tokens by section")
            sec_hdr.get_style_context().add_class("sidebar-section-title")
            sec_hdr.set_xalign(0.0)
            sec_hdr.set_margin_start(3)
            sec_hdr.set_margin_top(4)
            self._context_box.pack_start(sec_hdr, False, False, 0)

            sec_list = Gtk.ListBox()
            sec_list.get_style_context().add_class("token-sections")
            sec_list.set_selection_mode(Gtk.SelectionMode.NONE)
            sec_list.set_activate_on_single_click(True)
            sec_list.connect("row-activated", self._handle_section_activated)

            for sec in report.sections:
                row = Gtk.ListBoxRow()
                row.section_stats = sec  # type: ignore[attr-defined]

                sbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
                top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

                name_lbl = Gtk.Label(label=sec.title)
                name_lbl.set_tooltip_text(sec.title)
                name_lbl.set_xalign(0.0)
                name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                top.pack_start(name_lbl, True, True, 0)

                meta_lbl = Gtk.Label(label=f"~{sec.est_tokens:,} ({sec.pct_of_total:.0f}%)")
                meta_lbl.get_style_context().add_class("muted-label")
                top.pack_end(meta_lbl, False, False, 0)
                sbox.pack_start(top, False, False, 0)

                bar = Gtk.ProgressBar()
                bar.set_fraction(max(0.0, min(1.0, sec.pct_of_total / 100.0)))
                sbox.pack_start(bar, False, False, 0)

                row.add(sbox)
                sec_list.add(row)

            self._context_box.pack_start(sec_list, False, False, 0)

        self._context_box.show_all()
        self.refresh_backlinks()

    def refresh_backlinks(self) -> None:
        """Only query while Context is visible. Ignore results for a previous tab."""
        if not self._context_box.get_mapped() or not self._backlink_source:
            return
        if self._backlink_job:
            self._backlink_job.cancel()
            self._backlink_job = None
        if self._backlink_card:
            self._backlink_card.destroy()
            self._backlink_card = None
        source = self._backlink_source()
        if source:
            store, key, text = source
            self._backlink_job = _backlinks.submit(store.backlinks, key, text)
            self._backlink_job.add_done_callback(lambda job: GLib.idle_add(self._show_backlinks, job))

    def _show_backlinks(self, job) -> bool:
        if job is not self._backlink_job or not self._context_box.get_mapped():
            return False
        self._backlink_job = None
        try:
            links = job.result()
        except (OSError, ValueError) as exc:
            if self._on_status_message:
                self._on_status_message(f"Could not load backlinks. {exc}")
            return False
        if not links:
            return False
        card = self._add_context_card(f"Backlinks ({len(links)})", spacing=2)
        self._backlink_card = card
        self._context_box.reorder_child(card, 1)
        for link in links:
            button = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
            detail = "Quote changed" if link.changed else ("1 excerpt" if link.count == 1 else f"{link.count} excerpts")
            button.get_accessible().set_name(f"{link.title} · {detail}")
            button.set_tooltip_text(link.title)
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            content.add(Gtk.Label(label=link.title, xalign=0, ellipsize=Pango.EllipsizeMode.END))
            hint = Gtk.Label(label=detail, xalign=0)
            hint.get_style_context().add_class("muted-label")
            content.add(hint)
            button.add(content)
            button.connect("clicked", lambda _button, note_id: self._on_open_note(note_id), link.note_id)
            card.add(button)
        card.show_all()
        return False

    def _handle_section_activated(
        self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow | None
    ) -> None:
        if row is None:
            return
        sec = getattr(row, "section_stats", None)
        if sec is not None and self._on_section_clicked:
            self._on_section_clicked(sec)

    def _handle_open_sibling_link(self, _btn: Gtk.Button, target_path: str) -> None:
        if not target_path or not self._on_open_agentic_file:
            return
        candidate = Path(target_path)
        if not candidate.is_absolute() and self._current_file:
            candidate = Path(self._current_file).parent / candidate
        self._on_open_agentic_file(str(candidate))

    # ------------------------------------------------------------------
    # Review Comments Updates
    # ------------------------------------------------------------------
    def update_comments(
        self,
        comments: list[ReviewComment],
        source_path: str | None = None,
        *,
        has_active_document: bool = True,
    ) -> None:
        self._current_file = source_path
        self._add_comment_btn.set_sensitive(has_active_document)

        count = len(comments)
        open_count = sum(not item.resolved for item in comments)
        if not count:
            summary = "Review"
        elif not open_count:
            summary = "All resolved"
        elif open_count < count:
            summary = f"{open_count} open"
        else:
            summary = "1 comment" if count == 1 else f"{count} comments"
        self._comments_count_label.set_text(summary)
        self._copy_open_btn.set_visible(0 < open_count < count)
        self._copy_open_btn.set_sensitive(open_count > 0)
        self._review_menu.set_visible(count > 0)
        self._copy_review_btn.set_sensitive(count > 0)
        self._export_review_btn.set_sensitive(count > 0)

        if (
            self._comments_list.get_children()
            and comments == self._current_comments
        ):
            return
        # The review session edits its comment objects in place.
        self._current_comments = [replace(comment) for comment in comments]

        for child in list(self._comments_list.get_children()):
            self._comments_list.remove(child)

        if not comments:
            return

        for number, comment in enumerate(comments, 1):
            row = Gtk.ListBoxRow()
            row.get_accessible().set_name(f"Comment {number}, {comment.heading}")
            row.get_accessible().set_description(comment.feedback)
            row.comment_item = comment  # type: ignore[attr-defined]
            row.set_tooltip_text("Go to quoted passage" if comment.quote else "Go to section")

            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            card.get_style_context().add_class("review-comment-card")

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            if comment.resolved:
                done = Gtk.Image.new_from_icon_name("emblem-ok-symbolic", Gtk.IconSize.MENU)
                done.get_accessible().set_name("Resolved")
                done.get_style_context().add_class("resolved")
                done.set_tooltip_text("Resolved")
                hdr.add(done)
            else:
                marker = Gtk.Label(label=str(number), valign=Gtk.Align.CENTER)
                marker.get_style_context().add_class("comment-index")
                marker.set_tooltip_text(f"Open comment {number}")
                hdr.add(marker)
            heading_lbl = Gtk.Label(label=comment.heading)
            heading_lbl.get_style_context().add_class("sidebar-section-title")
            heading_lbl.set_xalign(0.0)
            heading_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            hdr.pack_start(heading_lbl, True, True, 0)

            menu = ActionMenu(f"Comment actions for {comment.heading}")
            if self._on_toggle_resolved:
                menu.action("Reopen" if comment.resolved else "Resolve",
                            lambda item=comment: self._on_toggle_resolved(item))
            if self._on_edit_comment:
                menu.action("Edit…", lambda item=comment: self._on_edit_comment(item))
            if self._on_reattach_comment:
                menu.action("Reattach", lambda item=comment: self._on_reattach_comment(item))
            if self._on_delete_comment:
                menu.action("Delete comment", lambda item=comment: self._on_delete_comment(item.id))
            hdr.pack_end(menu, False, False, 0)
            card.pack_start(hdr, False, False, 0)

            if comment.quote:
                snippet = comment.quote.replace("\n", " ")
                if len(snippet) > 140:
                    snippet = snippet[:137] + "…"
                quote_lbl = Gtk.Label(label=snippet)
                quote_lbl.get_style_context().add_class("review-quote")
                quote_lbl.get_style_context().add_class("muted-label")
                quote_lbl.set_xalign(0.0)
                quote_lbl.set_line_wrap(True)
                quote_lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                quote_lbl.set_max_width_chars(28)
                card.pack_start(quote_lbl, False, False, 0)

            fb_lbl = Gtk.Label(label=comment.feedback)
            fb_lbl.set_xalign(0.0)
            fb_lbl.set_line_wrap(True)
            fb_lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            fb_lbl.set_max_width_chars(28)
            card.pack_start(fb_lbl, False, False, 0)

            row.add(card)
            self._comments_list.add(row)

        self._comments_list.show_all()

    def focus_comment(self, comment_id: str) -> None:
        for row in self._comments_list:
            if row.comment_item.id == comment_id:
                self._comments_list.select_row(row)
                row.grab_focus()
                return

    def _handle_add_comment(self, _btn: Gtk.Button) -> None:
        if self._on_add_comment:
            self._on_add_comment()

    def _handle_comment_row_activated(
        self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow | None
    ) -> None:
        if row is None:
            return
        comment = getattr(row, "comment_item", None)
        if comment is not None and self._on_comment_clicked:
            self._on_comment_clicked(comment)

    def _handle_copy_review(self, only_open: bool = False) -> None:
        source_name = self._current_file or "Document"
        comments = [c for c in self._current_comments if not only_open or not c.resolved]
        if not comments:
            return
        md = export_markdown(source_name, comments, include_metadata=False)
        ok = write_clipboard_text(md)
        if self._on_status_message:
            self._on_status_message(
                "Copied review comments as Markdown"
                if ok
                else "Failed to copy review comments to clipboard"
            )

    def export_review_dialog(self, parent_window: Gtk.Window | None = None) -> str | None:
        """Open a Save dialog prefilled with <stem>.review.md and write exported Markdown."""
        toplevel = parent_window or self.get_toplevel()
        if not isinstance(toplevel, Gtk.Window):
            toplevel = None

        suggested = Path(default_review_path(self._current_file))
        dialog = Gtk.FileChooserNative.new(
            "Export Review Comments",
            toplevel,
            Gtk.FileChooserAction.SAVE,
            "_Save",
            "_Cancel",
        )
        dialog.set_do_overwrite_confirmation(True)
        if suggested.parent.is_dir():
            dialog.set_current_folder(str(suggested.parent))
        dialog.set_current_name(suggested.name)

        md_filter = Gtk.FileFilter()
        md_filter.set_name("Markdown files (*.md)")
        md_filter.add_pattern("*.md")
        dialog.add_filter(md_filter)

        saved_path: str | None = None
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            filename = dialog.get_filename()
            if filename:
                content = export_markdown(
                    self._current_file or "Document", self._current_comments
                )
                try:
                    Path(filename).write_text(content, encoding="utf-8")
                    saved_path = filename
                    if self._on_comments_exported:
                        self._on_comments_exported(filename)
                    if self._on_status_message:
                        self._on_status_message(f"Exported review to {Path(filename).name}")
                except OSError as exc:
                    if self._on_status_message:
                        self._on_status_message(f"Export failed: {exc}")
        dialog.destroy()
        return saved_path
