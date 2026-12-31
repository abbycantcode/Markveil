"""Document tab widget combining WebKit2 preview, GtkSourceView editor, Watch Mode, Diff, Search, and JS Bridge."""

from __future__ import annotations

import json
import re
import sys
import time
from bisect import bisect_right
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname
from uuid import UUID, uuid4

import gi

from mdviewer.session import TabSnapshot
from mdviewer.note_binding import NoteBinding
from mdviewer.note_excerpts import Excerpt
from mdviewer.notes_store import Note, NoteStore

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
for _gtksource_ver in ("300", "3.0", "4"):
    try:
        gi.require_version("GtkSource", _gtksource_ver)
        break
    except ValueError:
        continue
else:
    gi.require_version("GtkSource", "3.0")

from gi.repository import Gdk, Gio, GLib, Gtk, GtkSource, Pango, WebKit2  # noqa: E402

from mdviewer.agentic_env import classify_agentic_file, sync_live_metadata  # noqa: E402
from mdviewer.clipboard import (  # noqa: E402
    read_clipboard_smart,
    record_clipboard_history,
    write_clipboard_text,
)
from mdviewer.context_inspector import DocumentContextReport, analyze_document  # noqa: E402
from mdviewer.controls import ActionMenu, icon_button, search_field, text_scale  # noqa: E402
from mdviewer.dialogs import (  # noqa: E402
    CommentEditorDialog,
    clipboard_history_button,
    prompt_discard_changes,
)
from mdviewer.diff_engine import DiffReport, compute_changed_lines, diff_texts  # noqa: E402
from mdviewer.typography import preview_fonts  # noqa: E402
from mdviewer.gtk_styles import (  # noqa: E402
    get_gtksource_scheme_candidates,
    get_webview_bg_rgba,
)
from mdviewer.markdown_engine import (  # noqa: E402
    HeadingItem,
    MERMAID_JS_PATH,
    RenderResult,
    detect_file_kind,
    extract_headings,
    is_supported_local_file,
    preview_stylesheet,
    render_document,
    restyle_preview,
    toggle_task_checkbox_in_text,
)
from mdviewer.review_comments import (  # noqa: E402
    ReviewComment,
    ReviewSession,
    find_sidecar_review_path,
    locate_quote,
)
from mdviewer.vim_editor import VimEditor  # noqa: E402
from mdviewer.preview_edits import ParagraphPreview  # noqa: E402
from mdviewer.themes import THEMES, resolve_theme_id  # noqa: E402

_MAX_REVISIONS = 25
_WATCH_DEBOUNCE_MS = 150
_SPLIT_DEBOUNCE_MS = 180
_PREVIEW_MATCH_LIMIT = 1000

_LINE_ANCHOR_RE = re.compile(r"^L(\d+)(?:-L?(\d+))?$", re.IGNORECASE)

_DESTRUCTIVE_CONTEXT_ACTIONS = frozenset(
    action
    for name in (
        "RELOAD",
        "GO_BACK",
        "GO_FORWARD",
        "STOP",
        "OPEN_LINK_IN_NEW_WINDOW",
        "DOWNLOAD_LINK_TO_DISK",
        "OPEN_IMAGE_IN_NEW_WINDOW",
        "OPEN_FRAME_IN_NEW_WINDOW",
    )
    if (action := getattr(WebKit2.ContextMenuAction, name, None)) is not None
)


def _style_source_insert(
    buffer: Gtk.TextBuffer, end: Gtk.TextIter, text: str, _byte_count: int, tag: Gtk.TextTag
) -> None:
    # GTK 3's text layout ignores CSS font features. Without a text tag,
    # Geist Mono can draw operators like "--" across the preceding space.
    start = end.copy()
    start.backward_chars(len(text))
    buffer.apply_tag(tag, start, end)


def _parse_line_anchor(fragment: str | None) -> tuple[int, int | None] | None:
    if not fragment:
        return None
    m = _LINE_ANCHOR_RE.match(fragment.strip())
    if not m:
        return None
    start = int(m.group(1))
    end = int(m.group(2)) if m.group(2) else None
    if start < 1:
        return None
    if end is not None and end < start:
        end = start
    return (start, end)


def _can_open_local_file(target: Path) -> bool:
    if is_supported_local_file(target):
        return True
    # An excerpt can cite a text file whose name has no recognized extension.
    try:
        info = Gio.File.new_for_path(str(target)).query_info(
            "standard::content-type", Gio.FileQueryInfoFlags.NONE, None,
        )
    except GLib.Error:
        return False
    content_type = info.get_content_type()
    return bool(content_type and Gio.content_type_is_a(content_type, "text/plain"))


def _file_uri_to_path(uri: str) -> str:
    try:
        path, _host = GLib.filename_from_uri(uri)
        return path
    except (GLib.Error, ValueError):
        parsed = urlparse(uri)
        return url2pathname(unquote(parsed.path))


@dataclass(frozen=True)
class _DiskVersion:
    """Check exact bytes even when the editor normalizes line endings."""

    text: str
    digest: str
    etag: str | None


@dataclass(frozen=True)
class _ReviewVersion:
    """A file buffer pinned independently of the rolling Watch history."""

    text: str
    revision: int | None

    @property
    def label(self) -> str:
        return f"Revision {self.revision}" if self.revision is not None else "Unsaved edits"


class _DocumentNotice(Gtk.InfoBar):
    """Place actions under the message when there is no room beside it."""

    def __init__(self, message_type, breakpoint):
        super().__init__(message_type=message_type)
        self.breakpoint = breakpoint
        self.layout = Gtk.Box(spacing=6)
        self.get_content_area().pack_start(self.layout, True, True, 0)
        self.get_action_area().set_no_show_all(True)
        self.get_action_area().hide()
        self.message = Gtk.Label(xalign=0, width_chars=12, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        self.layout.pack_start(self.message, True, True, 0)
        self.actions = Gtk.Box(spacing=4, halign=Gtk.Align.END)
        self.actions.get_style_context().add_class("notice-actions")
        self.layout.add(self.actions)

    def action(self, label, response):
        button = Gtk.Button(label=label)
        button.get_child().set_line_wrap(True)
        button.get_child().set_justify(Gtk.Justification.CENTER)
        button.connect("clicked", lambda _button: self.response(response))
        self.actions.add(button)
        return button

    def fit(self, width):
        if not self.get_visible():
            return
        compact = width < self.breakpoint * text_scale(self)
        direction = Gtk.Orientation.VERTICAL if compact else Gtk.Orientation.HORIZONTAL
        if self.layout.get_orientation() != direction:
            self.layout.set_orientation(direction)

        # Leave room for the InfoBar's margins and optional close button.
        # Measure the individual buttons so a stacked group can expand again.
        stack = False
        if compact:
            chrome = self.get_preferred_width()[0] - self.layout.get_preferred_width()[0]
            widths = [b.get_preferred_width()[0] for b in self.actions.get_children() if b.get_visible()]
            row = sum(widths) + self.actions.get_spacing() * (len(widths) - 1)
            stack = row + chrome > width
        direction = Gtk.Orientation.VERTICAL if stack else Gtk.Orientation.HORIZONTAL
        if self.actions.get_orientation() != direction:
            self.actions.set_orientation(direction)
            self.actions.set_halign(Gtk.Align.FILL if stack else Gtk.Align.END)


class _DocumentSplit(Gtk.Paned):
    """Keep the chosen split across mode changes and tiny temporary allocations."""

    def __init__(self, tab):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, wide_handle=True)
        self.tab = tab
        self._extent = None
        self._allocating = False
        self.get_accessible().set_name("Editor and preview")
        self.get_style_context().add_class("editor-divider")
        self.connect("notify::position", self._remember_position)

    def do_size_allocate(self, allocation):
        split = self.tab.view_mode == "split" and not self.tab.diff_active
        vertical = split and allocation.width < 680
        direction = Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL
        self._allocating = True
        try:
            if self.get_orientation() != direction:
                self.set_orientation(direction)
            Gtk.Paned.do_size_allocate(self, allocation)
            if not split:
                self._extent = None
                return
            # Measure the panes after GTK has sized the grip. Changing axis
            # or desktop theme must not change the user's preferred ratio.
            dimension = Gtk.Widget.get_allocated_height if vertical else Gtk.Widget.get_allocated_width
            extent = dimension(self.get_child1()) + dimension(self.get_child2())
            self._extent = extent
            target = self._fit(round(extent * self.tab.split_ratio))
            if self.get_position() != target:
                self.set_position(target)
                # A resize queued from inside size_allocate can be discarded.
                # Finish the correction before painting the two scroll views.
                Gtk.Paned.do_size_allocate(self, allocation)
        finally:
            self._allocating = False

    def _fit(self, position):
        vertical = self.get_orientation() == Gtk.Orientation.VERTICAL
        # Keep both views usable at either end of the drag. A temporary
        # reduction in window size must not overwrite the preferred split.
        minimum = min(self._extent // 2, max(105 if vertical else 165, round(self._extent * .15)))
        return max(minimum, min(position, self._extent - minimum))

    def _remember_position(self, *_args):
        if self._allocating or not self._extent or not self.get_mapped():
            return
        extent = self._extent
        position = self._fit(self.get_position())
        if self.get_position() != position:
            self.set_position(position)
        if position == self._fit(round(extent * self.tab.split_ratio)):
            return
        ratio = max(0.15, min(0.85, position / extent))
        self.tab.split_ratio = ratio
        if self.tab._on_split_resized:
            self.tab._on_split_resized(ratio)


class DocumentTab(Gtk.Box):
    """Self-contained document studio tab with Preview, Split, Edit, Watch Mode, Diff, and Search."""

    def __init__(
        self,
        *,
        file_path: str | None = None,
        initial_text: str | None = None,
        display_name: str | None = None,
        theme_id: str = "folio",
        zoom_level: float = 1.0,
        view_mode: str = "preview",
        readonly: bool = False,
        watch_enabled: bool = False,
        allow_remote_images: bool = False,
        vim_enabled: bool = True,
        vim_editing: bool = False,
        custom_css: str = "",
        split_ratio: float = 0.5,
        clipboard_mode: bool = False,
        clipboard_was_html: bool = False,
        clipboard_project: bool = False,
        initial_line: int | None = None,
        initial_section: str | None = None,
        restored: TabSnapshot | None = None,
        on_state_changed: Callable[[DocumentTab], None] | None = None,
        on_buffer_edited: Callable[[DocumentTab], None] | None = None,
        on_split_edit: Callable[[DocumentTab], None] | None = None,
        on_split_resized: Callable[[float], None] | None = None,
        on_heading_changed: Callable[[DocumentTab], None] | None = None,
        on_cursor_changed: Callable[[DocumentTab], None] | None = None,
        on_open_file_request: Callable[[str, bool, str | None], None] | None = None,
        on_always_allow_remote: Callable[[], None] | None = None,
        on_comment_added: Callable[[DocumentTab], None] | None = None,
        on_open_comment: Callable[[DocumentTab, str], None] | None = None,
        on_add_excerpt: Callable[[Excerpt], None] | None = None,
        on_open_note: Callable[[str], None] | None = None,
        on_status_message: Callable[[str], None] | None = None,
        on_confirm_leave: Callable[[DocumentTab], bool] | None = None,
        on_file_navigated: Callable[[str], None] | None = None,
        on_document_replaced: Callable[[DocumentTab], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        if restored is not None:
            file_path = restored.file_path
            if restored.dirty or not file_path:
                initial_text = restored.text
            display_name = restored.display_name
            view_mode = restored.view_mode
            readonly = restored.readonly
            watch_enabled = restored.watch_enabled
            clipboard_mode = restored.clipboard_mode
            clipboard_was_html = restored.clipboard_was_html
            clipboard_project = restored.clipboard_project

        self.current_file: str | None = file_path or None
        self.member_id = (restored.member_id if restored else None) or str(uuid4())
        self.resumed_members = dict(restored.resumed_members or {}) if restored else {}
        self.recovery_notice = restored.recovery_notice if restored else ""
        self.next_step = ""
        self.note_binding: NoteBinding | None = None
        self.import_source: str | None = None
        self.edit_generation = 0
        if self.current_file and restored is None:
            self.current_file = str(Path(self.current_file).resolve())
        self.display_name: str = (
            display_name
            or (Path(self.current_file).name if self.current_file else "Untitled.md")
        )
        self.dirty: bool = False
        self.readonly: bool = bool(readonly)
        self.view_mode: str = view_mode if view_mode in ("preview", "split", "edit") else "preview"
        if self.readonly and self.view_mode != "preview":
            self.view_mode = "preview"

        self.theme_id: str = theme_id
        self.zoom_level: float = max(0.5, min(3.0, float(zoom_level)))
        self.allow_remote_images: bool = (
            bool(allow_remote_images) and not (clipboard_mode or clipboard_project)
        )
        self.vim_enabled: bool = bool(vim_enabled)
        self.custom_css: str = custom_css or ""
        self.split_ratio: float = max(0.15, min(0.85, float(split_ratio)))
        self.clipboard_mode: bool = bool(clipboard_mode)
        self.clipboard_project: bool = bool(clipboard_project)
        self._clipboard_was_html = bool(clipboard_was_html)

        # Document metadata & analysis
        self.headings: list[HeadingItem] = []
        self.last_render_result: RenderResult | None = None
        self._loaded_preview_settings: tuple | None = None
        self._paragraph_preview: ParagraphPreview | None = None
        self._page_settings: tuple | None = None
        self._context_report: DocumentContextReport | None = None
        self._context_source: str | None = None
        self._reading_words: int | None = None
        self.review_session: ReviewSession = ReviewSession()
        self._preview_heading_slug = ""
        self.scroll_ratio: float = 0.0
        self.cursor_line: int = 1
        self.cursor_col: int = 1
        self.render_count: int = 0
        self._base_agentic_meta: dict[str, Any] | None = None
        self._agentic_meta: dict[str, Any] | None = None

        # Link navigation history
        self.history_back: list[str] = []
        self.history_forward: list[str] = []

        # Watch Mode state
        self.watch_enabled: bool = False
        self.watch_paused: bool = False
        self.follow_new_content: bool = False
        self.revisions: list[tuple[float, str]] = []
        self.revision_count: int = 0
        self.last_updated_ts: float | None = None
        self.pending_updates: int = 0
        self._file_monitor: Gio.FileMonitor | None = None
        self._watch_debounce_id: int = 0
        self._disk_digest: str | None = None
        self._conflict_digest: str | None = None
        self._remote_img_banner_dismissed: bool = False

        # Diff overlay state
        self.diff_active: bool = False
        self._diff_nonce: str | None = None
        self._diff_source_kind: str = ""
        self._diff_mode: str = "unified"
        self._diff_regen_fn: Callable[[str], DiffReport] | None = None
        self._reviewed: _ReviewVersion | None = None
        self._review_target: _ReviewVersion | None = None

        # Internal guards
        self._suppress_buffer_changed: bool = False
        self._suppress_scroll_sync: bool = False
        self._preview_update_id: int = 0
        self._full_preview_delay_ms = _SPLIT_DEBOUNCE_MS
        self._expected_base_uri: str = "about:blank"
        self._replace_mode: bool = False
        self._on_split_resized = on_split_resized
        self._cleaned_up: bool = False
        self._selection_pane: str | None = None
        self._ctx_actions: list[Gio.SimpleAction] = []

        # Callbacks
        self._on_state_changed = on_state_changed
        self._on_buffer_edited = on_buffer_edited
        self._on_split_edit = on_split_edit
        self._on_heading_changed = on_heading_changed
        self._on_cursor_changed = on_cursor_changed
        self._on_open_file_request = on_open_file_request
        self._on_always_allow_remote = on_always_allow_remote
        self._on_comment_added = on_comment_added
        self._on_open_comment = on_open_comment
        self._review_key = None
        self._on_add_excerpt = on_add_excerpt
        self._on_open_note = on_open_note
        self._on_status_message = on_status_message
        self._on_confirm_leave = on_confirm_leave
        self._on_file_navigated = on_file_navigated
        self._on_document_replaced = on_document_replaced

        # Build UI components
        self._tool_captions: list[tuple[int, Gtk.Label, Gtk.Image]] = []
        self._build_infobars()
        self._build_clipboard_bar(clipboard_was_html)
        self._build_watch_bar()
        self._build_diff_bar()
        self._build_search_bar()
        self._build_editor_and_preview()
        self.vim_editor = VimEditor(self.source_view, self._notify_cursor_changed)
        self.vim_editor.set_enabled(vim_editing and not self.readonly)

        # Load initial content
        text = initial_text or ""
        if self.current_file:
            disk = self._read_disk_file(self.current_file)
            if restored is not None and restored.dirty:
                self._disk_digest = restored.disk_digest
                if disk and disk.digest != self._disk_digest:
                    self._show_conflict(disk)
            elif disk:
                self._disk_digest = disk.digest
                if initial_text is None:
                    text = disk.text
        self._record_revision(text)
        self._set_buffer_text(text, mark_clean=True)
        if self.current_file and restored is None:
            # New files open at the top. Anchors and restored cursors below
            # can then move both the editor and its status to the requested line.
            self.source_buffer.place_cursor(self.source_buffer.get_start_iter())
        if restored is not None and restored.dirty:
            self.dirty = True
            self.source_buffer.set_modified(True)
        self._source_language_pending = True
        self._refresh_agentic_meta()
        if restored is not None and restored.comments is not None:
            self.review_session = ReviewSession(
                restored.comments, has_unexported_changes=restored.comments_dirty
            )
        else:
            self._load_sidecar_reviews()
        self.apply_theme(self.theme_id, rerender=False)
        self.set_zoom_level(self.zoom_level)

        # Configure pane visibility without triggering a redundant render,
        # then perform the single initial preview render.
        self.set_view_mode(self.view_mode, rerender=False, notify=False)

        line_range = _parse_line_anchor(initial_section)
        if line_range is None and initial_line is not None and initial_line > 0:
            line_range = (initial_line, None)
        self.render_preview(
            initial_scroll_ratio=0.0,
            initial_section=initial_section or (f"L{initial_line}" if line_range else None),
        )
        if line_range is not None:
            self._position_source_range(*line_range)

        if watch_enabled and self.current_file:
            self.set_watch_enabled(True)
        if restored is not None:
            self.restore_cursor(restored.cursor_line, restored.cursor_column)
            if restored.next_step:
                self.show_next_step(restored.next_step)
            if self.recovery_notice:
                self.show_notice(self.recovery_notice, Gtk.MessageType.WARNING)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _responsive_action(self, button, icon, minimum, name=None):
        """Keep one action and accelerator, changing only its presentation."""
        label = button.get_child()
        button.get_accessible().set_name(name or label.get_text())
        button.remove(label)
        image = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU)
        content = Gtk.Box(halign=Gtk.Align.CENTER)
        for child in (label, image):
            child.set_no_show_all(True)
            content.add(child)
        image.show()
        content.show()
        button.add(content)
        self._tool_captions.append((minimum, label, image))

    def do_get_preferred_width(self):
        # Keep hidden tabs and wide toolbar labels from locking the whole
        # notebook to the size of a desktop layout.
        minimum, natural = Gtk.Box.do_get_preferred_width(self)
        return min(minimum, 240), natural

    def do_get_preferred_width_for_height(self, _height):
        return self.do_get_preferred_width()

    def do_size_allocate(self, allocation):
        width = allocation.width / text_scale(self)
        for minimum, label, icon in self._tool_captions:
            label.set_visible(width >= minimum)
            icon.set_visible(width < minimum)
        self._conflict_infobar.fit(allocation.width)
        self._remote_img_infobar.fit(allocation.width)
        Gtk.Box.do_size_allocate(self, allocation)

    def _build_infobars(self) -> None:
        # 1. Conflict InfoBar (dirty + file changed externally)
        self._conflict_infobar = _DocumentNotice(Gtk.MessageType.WARNING, 675)
        self._conflict_label = self._conflict_infobar.message
        discard = self._conflict_infobar.action("Discard edits", 1)
        discard.set_tooltip_text("Discard local edits and reload the version on disk")
        compare = self._conflict_infobar.action("Compare", 2)
        compare.set_tooltip_text("Compare your edits with the version on disk")
        self._keep_edits_btn = self._conflict_infobar.action("Allow overwrite", 3)
        self._keep_edits_btn.set_tooltip_text("Allow your next save to replace this version on disk")
        self._cancel_reload_btn = self._conflict_infobar.action("Cancel", Gtk.ResponseType.CANCEL)
        self._conflict_infobar.connect("response", self._on_conflict_response)
        self._conflict_infobar.show_all()
        self._conflict_infobar.set_no_show_all(True)
        self._conflict_infobar.hide()
        self.pack_start(self._conflict_infobar, False, False, 0)

        # 2. Remote Images Blocked InfoBar
        self._remote_img_infobar = _DocumentNotice(Gtk.MessageType.INFO, 510)
        self._remote_img_infobar.set_show_close_button(True)
        self._remote_img_label = self._remote_img_infobar.message
        self._remote_img_label.set_text("Remote images blocked for privacy.")
        self._remote_img_allow_buttons = (
            self._remote_img_infobar.action("Load images", 1),
            self._remote_img_infobar.action("Always allow", 2),
        )
        self._remote_img_infobar.connect("response", self._on_remote_img_response)
        self._remote_img_infobar.show_all()
        self._remote_img_infobar.set_no_show_all(True)
        self._remote_img_infobar.hide()
        self.pack_start(self._remote_img_infobar, False, False, 0)

        # 3. General Notice / Error InfoBar
        self._notice_infobar = Gtk.InfoBar()
        self._notice_infobar.set_message_type(Gtk.MessageType.INFO)
        self._notice_infobar.set_show_close_button(True)
        self._notice_label = Gtk.Label(label="")
        self._notice_label.set_xalign(0.0)
        self._notice_label.set_line_wrap(True)
        self._notice_label.set_width_chars(13)
        self._notice_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self._notice_infobar.get_content_area().pack_start(
            self._notice_label, True, True, 0
        )
        self._notice_infobar.connect("response", lambda bar, _r: bar.hide())
        self._notice_infobar.show_all()
        self._notice_infobar.set_no_show_all(True)
        self._notice_infobar.hide()
        self.pack_start(self._notice_infobar, False, False, 0)

    def _build_clipboard_bar(self, was_html: bool) -> None:
        self._clipboard_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._clipboard_bar.get_style_context().add_class("search-bar")

        self._clipboard_status_lbl = Gtk.Label(
            label="From HTML" if was_html else "Plain text",
            xalign=0, ellipsize=Pango.EllipsizeMode.END,
        )
        self._clipboard_status_lbl.get_style_context().add_class("muted-label")
        self._clipboard_bar.pack_start(self._clipboard_status_lbl, True, True, 0)

        paste_btn = Gtk.Button(label="Paste", tooltip_text="Paste and convert HTML to Markdown if available")
        paste_btn.connect("clicked", lambda _b: self.paste_from_clipboard(True))
        self._clipboard_bar.pack_start(paste_btn, False, False, 0)

        paste_plain_btn = Gtk.Button(label="Paste text", tooltip_text="Paste as plain text")
        paste_plain_btn.connect("clicked", lambda _b: self.paste_from_clipboard(False))
        self._clipboard_bar.pack_start(paste_plain_btn, False, False, 0)

        self._clip_history_btn = clipboard_history_button(
            "Switch between recent clipboard captures",
            lambda text, was_html: self.load_clipboard_payload(text, was_html, record_history=False),
            label_limit=46,
            allow_clear=True,
        )
        self._clipboard_bar.pack_start(self._clip_history_btn, False, False, 0)

        self._keep_markdown = Gtk.Button(label="Keep as Markdown", tooltip_text="Keep this conversion in Clipboard History")
        self._keep_markdown.set_no_show_all(True)
        self._keep_markdown.connect("clicked", self._keep_clipboard_markdown)
        self._clipboard_bar.pack_start(self._keep_markdown, False, False, 0)
        self._keep_markdown.set_visible(was_html)

        copy_md_btn = Gtk.Button(label="Copy", tooltip_text="Copy Markdown")
        copy_md_btn.connect("clicked", self._on_copy_markdown_clicked)
        self._clipboard_bar.pack_start(copy_md_btn, False, False, 0)

        self._responsive_action(paste_btn, "edit-paste-symbolic", 300, "Paste as Markdown")
        self._responsive_action(paste_plain_btn, "insert-text-symbolic", 515, "Paste as plain text")
        self._responsive_action(self._clip_history_btn, "markveil-history-symbolic", 465, "Clipboard history")
        self._responsive_action(self._keep_markdown, "markveil-note-symbolic", 385)
        self._responsive_action(copy_md_btn, "edit-copy-symbolic", 435, "Copy Markdown")
        self._keep_markdown.get_style_context().add_class("tool-action")
        self._clipboard_bar.show_all()
        self._clipboard_bar.set_no_show_all(True)
        if not self.clipboard_mode:
            self._clipboard_bar.hide()
        self.pack_start(self._clipboard_bar, False, False, 0)

    def _build_watch_bar(self) -> None:
        self._watch_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._watch_bar.get_style_context().add_class("search-bar")

        self._watch_bar.get_style_context().add_class("review-bar")
        self._watch_pause_btn = icon_button("media-playback-pause-symbolic", "Pause watching")
        self._watch_icon = self._watch_pause_btn.get_image()
        self._watch_pause_btn.connect("clicked", self._on_watch_pause_clicked)
        self._watch_bar.add(self._watch_pause_btn)
        self._watch_info_lbl = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self._watch_bar.pack_start(self._watch_info_lbl, True, True, 0)

        self._watch_mark_btn = Gtk.Button(label="Mark reviewed")
        self._watch_mark_btn.connect("clicked", lambda _: self.mark_reviewed())
        self._watch_since_btn = Gtk.Button(label="Since reviewed")
        self._watch_since_btn.connect("clicked", lambda _: self.show_since_reviewed())
        for button in (self._watch_mark_btn, self._watch_since_btn):
            button.get_style_context().add_class("review-action")
            button.set_no_show_all(True)
            self._watch_bar.add(button)

        self._responsive_action(self._watch_mark_btn, "object-select-symbolic", 295)
        self._responsive_action(self._watch_since_btn, "markveil-split-symbolic", 295)
        self._watch_menu = ActionMenu("Watch options")
        self._watch_diff_btn = self._watch_menu.action("Last revision", self.show_last_revision_diff)
        self._watch_replace_mark = self._watch_menu.action("Mark reviewed", self.mark_reviewed)
        self._watch_follow_btn = Gtk.CheckButton(label="Follow changes")
        self._watch_follow_btn.set_tooltip_text("Scroll to changed blocks on reload")
        self._watch_follow_btn.connect("toggled", self._on_watch_follow_toggled)
        self._watch_menu.items.add(self._watch_follow_btn)
        self._watch_follow_btn.show_all()
        self._watch_bar.add(self._watch_menu)
        self._watch_bar.show_all()
        self._watch_bar.set_no_show_all(True)
        self._watch_bar.hide()
        self.pack_start(self._watch_bar, False, False, 0)

    def _build_diff_bar(self) -> None:
        self._diff_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._diff_bar.get_style_context().add_class("search-bar")

        self._diff_bar.get_style_context().add_class("review-bar")
        self._diff_layout = ActionMenu("Comparison layout", label="Unified")
        self._diff_unified_btn = Gtk.RadioButton.new_with_label(None, "Unified")
        self._diff_split_btn = Gtk.RadioButton.new_with_label_from_widget(
            self._diff_unified_btn, "Side by side"
        )
        for button, mode in ((self._diff_unified_btn, "unified"), (self._diff_split_btn, "split")):
            button.connect("toggled", self._on_diff_layout_toggled, mode)
            self._diff_layout.items.add(button)
            button.show_all()
        self._diff_bar.add(self._diff_layout)
        self._diff_bar.pack_start(Gtk.Box(), True, True, 0)

        self._diff_mark = Gtk.Button(label="Mark reviewed")
        self._diff_mark.set_tooltip_text("Mark the version shown in this comparison as reviewed")
        self._diff_mark.connect("clicked", lambda _: self.mark_reviewed())
        self._review_update = Gtk.Button(label="Refresh diff")
        self._review_update.set_tooltip_text("New revision available. Refresh the comparison.")
        self._review_update.get_accessible().set_name("New revision available. Refresh diff")
        self._review_update.connect("clicked", lambda _: self.show_since_reviewed(self._diff_mode))
        for action in (self._diff_mark, self._review_update):
            action.get_style_context().add_class("review-action")
            action.set_no_show_all(True)
            self._diff_bar.add(action)
        self._responsive_action(self._diff_mark, "object-select-symbolic", 340)
        self._responsive_action(self._review_update, "view-refresh-symbolic", 340,
                                "New revision available. Refresh diff")
        close = icon_button("window-close-symbolic", "Close diff")
        close.connect("clicked", lambda _: self.hide_diff_overlay())
        self._diff_bar.add(close)
        self._diff_bar.show_all()
        self._diff_bar.set_no_show_all(True)
        self._diff_bar.hide()
        self.pack_start(self._diff_bar, False, False, 0)

    def _build_search_bar(self) -> None:
        self._search_revealer = Gtk.Revealer()
        self._search_revealer.set_transition_type(Gtk.RevealerTransitionType.NONE)
        self._search_revealer.set_reveal_child(False)

        container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        container.get_style_context().add_class("search-bar")

        # Row 1: Find
        find_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._search_entry = Gtk.Entry()
        self._search_entry.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY, "markveil-search-symbolic")
        self._search_entry.set_placeholder_text("Find…")
        self._search_entry.set_width_chars(5)
        self._search_entry.set_size_request(100, -1)
        self._search_entry.get_accessible().set_name("Find in document")
        self._search_entry.connect("changed", self._on_search_changed)
        self._search_entry.connect("activate", lambda _e: self.search_next())
        self._search_entry.connect("key-press-event", self._on_search_key_press)
        find_row.pack_start(search_field(self._search_entry), True, True, 0)

        self._search_match_label = Gtk.Label(ellipsize=Pango.EllipsizeMode.END)
        self._search_match_label.get_style_context().add_class("search-match-label")
        find_row.pack_start(self._search_match_label, False, False, 0)

        prev_btn = Gtk.Button.new_from_icon_name("go-up-symbolic", Gtk.IconSize.MENU)
        prev_btn.set_tooltip_text("Previous match")
        prev_btn.get_accessible().set_name("Previous match")
        prev_btn.connect("clicked", lambda _b: self.search_prev())
        find_row.pack_start(prev_btn, False, False, 0)

        next_btn = Gtk.Button.new_from_icon_name("go-down-symbolic", Gtk.IconSize.MENU)
        next_btn.set_tooltip_text("Next match")
        next_btn.get_accessible().set_name("Next match")
        next_btn.connect("clicked", lambda _b: self.search_next())
        find_row.pack_start(next_btn, False, False, 0)

        self._case_btn = Gtk.ToggleButton(label="Aa")
        self._case_btn.set_tooltip_text("Case-sensitive search")
        self._case_btn.get_accessible().set_name("Match case")
        self._case_btn.connect("toggled", self._on_search_changed)
        find_row.pack_start(self._case_btn, False, False, 0)

        close_btn = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        close_btn.set_tooltip_text("Close search (Esc)")
        close_btn.get_accessible().set_name("Close search")
        close_btn.connect("clicked", lambda _b: self.close_search())
        find_row.pack_end(close_btn, False, False, 0)

        container.pack_start(find_row, False, False, 0)

        # Row 2: Replace (edit/split only)
        self._replace_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        self._replace_entry = Gtk.Entry()
        self._replace_entry.set_placeholder_text("Replace with…")
        self._replace_entry.set_width_chars(6)
        self._replace_entry.get_accessible().set_name("Replace with")
        self._replace_entry.connect("activate", lambda _e: self.replace_current())
        self._replace_entry.connect("key-press-event", self._on_search_key_press)
        self._replace_row.pack_start(search_field(self._replace_entry), True, True, 0)

        rep_btn = Gtk.Button(label="Replace")
        rep_btn.get_style_context().add_class("tool-action")
        rep_btn.connect("clicked", lambda _b: self.replace_current())
        self._replace_row.pack_start(rep_btn, False, False, 0)

        rep_all_btn = Gtk.Button(label="Replace All")
        rep_all_btn.get_style_context().add_class("tool-action")
        rep_all_btn.connect("clicked", lambda _b: self.replace_all())
        self._replace_row.pack_start(rep_all_btn, False, False, 0)

        rep_btn.set_tooltip_text("Replace the current match")
        rep_all_btn.set_tooltip_text("Replace all matches")
        self._responsive_action(rep_btn, "edit-find-replace-symbolic", 330)
        self._responsive_action(rep_all_btn, "edit-select-all-symbolic", 260)
        self._replace_row.show_all()
        self._replace_row.set_no_show_all(True)
        self._replace_row.hide()
        container.pack_start(self._replace_row, False, False, 0)
        self._search_revealer.add(container)
        self.pack_start(self._search_revealer, False, False, 0)

    def _build_editor_and_preview(self) -> None:
        self._paned = _DocumentSplit(self)

        # Source editor (GtkSourceView)
        self.source_buffer = GtkSource.Buffer()
        literal = self.source_buffer.create_tag(None, font_features="liga=0, calt=0")
        self.source_buffer.connect_after("insert-text", _style_source_insert, literal)
        self.source_buffer.set_highlight_syntax(True)
        self.source_buffer.set_highlight_matching_brackets(True)
        self.source_buffer.connect("changed", self._on_buffer_changed)

        self._search_settings = GtkSource.SearchSettings()
        self._search_settings.set_wrap_around(True)
        self._search_context = GtkSource.SearchContext.new(
            self.source_buffer, self._search_settings
        )
        self._search_context.set_highlight(True)
        self._search_context.connect(
            "notify::occurrences-count", self._on_source_search_count_changed
        )

        self.source_view = GtkSource.View.new_with_buffer(self.source_buffer)
        self.source_buffer.connect("mark-set", self._on_cursor_moved)
        self.source_view.get_style_context().add_class("editor-source")
        self.source_view.set_show_line_numbers(True)
        self.source_view.set_highlight_current_line(True)
        self.source_view.set_auto_indent(True)
        self.source_view.set_indent_on_tab(True)
        self.source_view.set_tab_width(4)
        self.source_view.set_insert_spaces_instead_of_tabs(True)
        self.source_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.source_view.set_left_margin(16)
        self.source_view.set_right_margin(16)
        self.source_view.set_top_margin(24)
        self.source_view.set_bottom_margin(18)
        self.source_view.set_pixels_above_lines(2)
        self.source_view.set_pixels_below_lines(2)
        self.source_view.set_pixels_inside_wrap(2)
        self.source_view.set_editable(not self.readonly)
        self.source_view.set_cursor_visible(not self.readonly)
        self.source_view.connect("populate-popup", self._on_source_context_menu)

        self._source_scrolled = Gtk.ScrolledWindow()
        self._source_scrolled.get_style_context().add_class("source-scrolled")
        self._source_scrolled.set_policy(
            Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC
        )
        self._source_scrolled.add(self.source_view)
        self._source_scrolled.show_all()
        self._source_scrolled.set_no_show_all(True)
        self._source_scrolled.get_vadjustment().connect(
            "value-changed", self._on_editor_scrolled
        )

        # WebKit2 Preview with JS Bridge
        self._ucm = WebKit2.UserContentManager()
        self._ucm.add_style_sheet(preview_fonts())
        self._ucm.register_script_message_handler("mdv")
        self._ucm.connect("script-message-received::mdv", self._on_js_message)

        self.webview = WebKit2.WebView.new_with_user_content_manager(self._ucm)
        settings = self.webview.get_settings()
        settings.set_enable_javascript(True)
        settings.set_allow_universal_access_from_file_urls(False)
        settings.set_allow_file_access_from_file_urls(True)
        settings.set_enable_page_cache(False)
        if hasattr(settings, "set_enable_write_console_messages_to_stdout"):
            settings.set_enable_write_console_messages_to_stdout(False)

        self.webview.connect("decide-policy", self._on_decide_policy)
        self.webview.connect("context-menu", self._on_webview_context_menu)
        self.webview.connect("load-changed", self._on_preview_load_changed)
        # Start this tab's WebKit process while Python prepares its first page.
        if not (self.clipboard_mode and self.view_mode == "edit"):
            self._eval_js("void 0")

        self._find_controller = self.webview.get_find_controller()
        self._find_controller.connect("counted-matches", self._on_webkit_counted_matches)

        self._preview_scrolled = Gtk.ScrolledWindow()
        self._preview_scrolled.get_style_context().add_class("preview-scrolled")
        self._preview_scrolled.set_policy(
            Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC
        )
        self._preview_scrolled.add(self.webview)
        self._preview_scrolled.show_all()
        self._preview_scrolled.set_no_show_all(True)

        self._paned.pack1(self._source_scrolled, True, False)
        self._paned.pack2(self._preview_scrolled, True, False)
        self.pack_start(self._paned, True, True, 0)

    def _on_source_context_menu(self, _view: GtkSource.View, menu: Gtk.Widget) -> None:
        if not isinstance(menu, Gtk.Menu):
            return
        menu.get_style_context().add_class("markveil-menu")

        def add(label: str, action: Callable[[], None]) -> None:
            item = Gtk.MenuItem(label=label)
            item.connect("activate", lambda _item: action())
            menu.append(item)
            item.show()

        selected = self.source_buffer.get_has_selection()
        if self.can_paste_markdown:
            add("Paste as Markdown here", self.paste_markdown)
            if self.can_paste_image:
                add("Paste image…", self.paste_image)
            if selected:
                add("Make link from clipboard", lambda: self.paste_markdown(as_link=True))
        if selected and self._on_add_excerpt:
            add("Add selection to note…", lambda: self.request_add_excerpt(pane="source"))

    @property
    def can_paste_markdown(self) -> bool:
        return not self.readonly and not self.diff_active and self.view_mode in ("edit", "split")

    @property
    def can_paste_image(self) -> bool:
        return bool(self.can_paste_markdown and self.current_file and not self.note_binding
                    and detect_file_kind(self.current_file) == "markdown")

    def paste_image(self) -> None:
        from mdviewer.image_paste import ImagePasteDialog, save_image

        if self._cleaned_up or not self.can_paste_image:
            return

        def target():
            buf = self.source_buffer
            return (self.current_file, self.member_id, self.edit_generation,
                    buf.get_iter_at_mark(buf.get_insert()).get_offset(),
                    buf.get_iter_at_mark(buf.get_selection_bound()).get_offset())

        before = target()
        image = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_image()
        if self._cleaned_up or not self.can_paste_image or target() != before:
            return
        if image is None:
            self.show_notice("Copy an image or a screenshot first.")
            return
        if image.get_width() * image.get_height() > 32_000_000:
            self.show_notice("Choose a smaller image (up to 32 megapixels).")
            return
        document = Path(self.current_file)
        parent = self.get_toplevel()
        dialog = ImagePasteDialog(parent if isinstance(parent, Gtk.Window) else None, image, document)
        try:
            if dialog.run() != Gtk.ResponseType.ACCEPT:
                return
            alt = dialog.alt.get_text()
        finally:
            dialog.destroy()
        if self._cleaned_up or not self.can_paste_image or target() != before:
            return
        try:
            reference = save_image(document, image, alt)
        except (OSError, GLib.Error) as exc:
            self.show_notice(f"Could not save the image. {exc}", Gtk.MessageType.ERROR)
            return
        self._insert_at_selection(reference)

    def paste_markdown(self, *, as_link: bool = False) -> None:
        """Insert at the cursor without creating a clipboard tab or a history entry."""
        if not self.can_paste_markdown or self._cleaned_up:
            return
        before = (self.member_id, self.edit_generation)
        text = read_clipboard_smart(prefer_html_convert=not as_link, record_history=False).text
        # GTK can dispatch other events while waiting for the clipboard.
        if self._cleaned_up or not self.can_paste_markdown or before != (self.member_id, self.edit_generation):
            return
        buf = self.source_buffer
        if as_link:
            bounds = buf.get_selection_bounds()
            if not bounds:
                return
            url = text.strip()
            try:
                parsed = urlparse(url)
                valid = parsed.scheme in ("http", "https") and parsed.hostname
            except ValueError:
                valid = False
            if not valid or re.search(r'[\s<>\\\x00-\x1f]', url):
                self.show_notice("Copy a single HTTP or HTTPS link first.")
                return
            label = buf.get_text(*bounds, True)
            if not label.strip() or "\n" in label:
                self.show_notice("Select link text on one line.")
                return
            label = re.sub(r"([\\\[\]])", r"\\\1", label)
            url = url.replace("(", "%28").replace(")", "%29")
            text = f"[{label}]({url})"
        if not text:
            self.show_notice("No text on the clipboard.")
            return
        self._insert_at_selection(text)

    def _insert_at_selection(self, text: str) -> None:
        buf = self.source_buffer
        self.vim_editor.interrupt()
        buf.begin_user_action()
        try:
            buf.delete_selection(False, True)
            buf.insert_at_cursor(text)
        finally:
            buf.end_user_action()
        self.source_view.grab_focus()

    def _on_webview_context_menu(
        self,
        _webview: WebKit2.WebView,
        context_menu: WebKit2.ContextMenu,
        _event: Gdk.Event,
        hit_test: WebKit2.HitTestResult,
    ) -> bool:
        """Add document actions to the embedded browser menu."""
        for item in list(context_menu.get_items()):
            if item.get_stock_action() in _DESTRUCTIVE_CONTEXT_ACTIONS:
                context_menu.remove(item)

        if context_menu.get_n_items() > 0:
            context_menu.append(WebKit2.ContextMenuItem.new_separator())

        actions = [
            ("add-review-comment", "Add Review Comment", self.request_add_comment),
        ]
        if self._on_add_excerpt is not None and hit_test.context_is_selection():
            actions.append((
                "add-selection-to-note", "Add selection to note…", self.request_add_excerpt,
            ))
        self._ctx_actions.clear()
        for name, label, callback in actions:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, run=callback: run(pane="preview"))
            self._ctx_actions.append(action)
            context_menu.append(WebKit2.ContextMenuItem.new_from_gaction(action, label, None))
        return False

    # ------------------------------------------------------------------
    # Document Text, Loading, Agentic Metadata, Sidecar Reviews, and Saving
    # ------------------------------------------------------------------
    def _refresh_agentic_meta(self) -> None:
        self._base_agentic_meta = None
        self._agentic_meta = None
        if not self.current_file:
            return
        try:
            artifact = classify_agentic_file(self.current_file)
            if artifact is not None:
                banner = artifact.to_banner_dict()
                self._base_agentic_meta = dict(banner)
                self._agentic_meta = dict(banner)
        except Exception as exc:
            print(
                f"[markveil] Failed to classify agentic file {self.current_file}: {exc}",
                file=sys.stderr,
            )
            self._base_agentic_meta = None
            self._agentic_meta = None

    def _load_sidecar_reviews(self) -> None:
        sidecar = find_sidecar_review_path(self.current_file)
        if sidecar is None:
            return
        try:
            self.review_session.load_from_sidecar(str(sidecar))
            count = len(self.review_session)
            if count > 0 and self._on_status_message:
                noun = "comment" if count == 1 else "comments"
                self._on_status_message(
                    f"Loaded {count} review {noun} from {sidecar.name}"
                )
        except (OSError, ValueError) as exc:
            print(
                f"[markveil] Failed to load sidecar reviews from {sidecar}: {exc}",
                file=sys.stderr,
            )

    def has_unexported_comments(self) -> bool:
        return self.review_session.has_unexported_changes

    def mark_comments_exported(self) -> None:
        self.review_session.mark_exported()
        self._notify_state_changed()

    def get_text(self) -> str:
        return self.source_buffer.get_text(
            self.source_buffer.get_start_iter(),
            self.source_buffer.get_end_iter(),
            True,
        )

    def append_project_clip(self, text: str) -> None:
        """Append verbatim, adding only a missing line break between clips."""
        if not text:
            return
        # A captured clip is its own undo step, even while the user is typing.
        self.vim_editor.interrupt()
        buffer = self.source_buffer
        end = buffer.get_end_iter()
        separator = ""
        if not end.is_start() and text[0] not in "\r\n":
            tail_iter = end.copy()
            tail_iter.backward_char()
            if tail_iter.get_char() not in "\r\n":
                separator = "\n"

        cursor = buffer.get_iter_at_mark(buffer.get_insert()).get_offset()
        selection = buffer.get_iter_at_mark(buffer.get_selection_bound()).get_offset()
        old_end = end.get_offset()
        buffer.begin_user_action()
        try:
            buffer.insert(end, separator + text)
            if cursor == old_end or selection == old_end:
                buffer.select_range(
                    buffer.get_iter_at_offset(cursor), buffer.get_iter_at_offset(selection),
                )
        finally:
            buffer.end_user_action()

    def snapshot(self, *, flush_note: bool = True) -> TabSnapshot:
        if flush_note and self.note_binding and not self.note_binding.flush():
            raise OSError(f"Could not save “{self.display_name}”: {self.note_binding.error}")
        comments_dirty = self.has_unexported_comments()
        keep_comments = comments_dirty or not self.current_file
        cursor = self.source_buffer.get_iter_at_mark(self.source_buffer.get_insert())
        return TabSnapshot(
            display_name=self.display_name,
            file_path=self.current_file,
            view_mode=self.view_mode,
            readonly=self.readonly,
            watch_enabled=self.watch_enabled,
            clipboard_mode=self.clipboard_mode,
            clipboard_was_html=self._clipboard_was_html,
            text=self.get_text() if not self.note_binding and (self.dirty or keep_comments) else None,
            dirty=self.dirty,
            disk_digest=self._disk_digest if self.current_file and self.dirty else None,
            comments=deepcopy(self.review_session.list()) if keep_comments else None,
            comments_dirty=comments_dirty,
            clipboard_project=self.clipboard_project,
            note_id=self.note_binding.note_id if self.note_binding else None,
            member_id=self.member_id,
            cursor_line=cursor.get_line() + 1,
            cursor_column=cursor.get_line_offset(),
            resumed_members=dict(self.resumed_members) or None,
            recovery_notice=self.recovery_notice,
            next_step=self.next_step,
        )

    def refresh_note(self, stored: Note | None = None) -> None:
        """Pick up external appends without replacing pending edits or conflicts."""
        binding = self.note_binding
        if (self._cleaned_up or not binding or self.dirty or binding.error or not binding.note
                or binding.body != binding.note.body):
            return
        if stored is None:
            try:
                stored = binding.store.get(binding.note_id)
            except OSError as exc:
                self.show_notice(f"Could not refresh this note: {exc}", Gtk.MessageType.WARNING)
                return
        if not stored or stored.id != binding.note_id or stored.revision <= binding.revision:
            return
        buf = self.source_buffer
        cursor = buf.get_iter_at_mark(buf.get_insert()).get_offset()
        anchor = buf.get_iter_at_mark(buf.get_selection_bound()).get_offset()
        self.bind_note(binding.store, stored)
        buf.select_range(buf.get_iter_at_offset(cursor), buf.get_iter_at_offset(anchor))

    def bind_note(self, store: NoteStore, note: Note) -> None:
        """Attach a committed Inbox revision; keep review comments on this tab."""
        new_binding = self.note_binding is None or self.note_binding.note_id != note.id
        if new_binding:
            try:
                self.import_source = store.import_source(note.id)
            except OSError:
                self.import_source = None
        if self.note_binding:
            if self.note_binding.note_id != note.id:
                self.member_id = str(uuid4())
                self.resumed_members.clear()
            self.note_binding.discard()
        self.note_binding = NoteBinding(store, note, on_status=self._on_note_status)
        self.display_name = note.title
        if self.get_text() != note.body:
            self._set_buffer_text(note.body, mark_clean=True)
            self.render_preview(initial_scroll_ratio=self.scroll_ratio)
        self.dirty = False
        self.source_buffer.set_modified(False)
        if new_binding and self.import_source:
            self.show_notice(f"Imported from Sublime: {self.import_source}")
        else:
            self.hide_notice()
        self._notify_state_changed()

    def _on_note_status(self, binding: NoteBinding, message: str) -> None:
        if self._cleaned_up or self.note_binding is not binding:
            return
        if binding.error:
            self.show_notice(f"{message}  Press Ctrl+S to resolve or retry.", Gtk.MessageType.WARNING)
        elif message == "Saved" and binding.note is not None:
            self.display_name = binding.note.title
            self.dirty = False
            self.source_buffer.set_modified(False)
            self.hide_notice()
            self._notify_state_changed()

    def _set_buffer_text(self, text: str, *, mark_clean: bool = False) -> None:
        self.vim_editor.reset()
        self._suppress_buffer_changed = True
        try:
            self.source_buffer.begin_not_undoable_action()
            self.source_buffer.set_text(text)
            self.source_buffer.end_not_undoable_action()
            if mark_clean:
                self.dirty = False
                self.source_buffer.set_modified(False)
        finally:
            self._suppress_buffer_changed = False
        if self.clipboard_mode and self.view_mode == "edit":
            # Private drafts skip the initial preview entirely.
            self._set_editor_metadata(text)
        self._sync_cursor_position()

    def _read_disk_file(self, path: str, *, navigating: bool = False) -> _DiskVersion | None:
        try:
            if not Path(path).is_file():
                raise OSError("File is missing or inaccessible")
            _, data, etag = Gio.File.new_for_path(path).load_contents(None)
        except (OSError, GLib.Error) as exc:
            self.show_notice(
                f"Could not read {Path(path).name}: {exc}. Use Save As to keep a copy.",
                Gtk.MessageType.ERROR,
            )
            return None
        text = data.decode("utf-8", errors="replace")
        if navigating or not self.clipboard_project:
            text = text.replace("\r\n", "\n").replace("\r", "\n")
        return _DiskVersion(text, sha256(data).hexdigest(), etag)

    def _configure_source_language(self) -> None:
        if self.view_mode == "preview":
            self._source_language_pending = True
            return
        lm = GtkSource.LanguageManager.get_default()
        lang = None
        if self.current_file:
            lang = lm.guess_language(self.current_file, None)
        if lang is None:
            lang = lm.get_language("markdown")
        self.source_buffer.set_language(lang)
        self._source_language_pending = False

    def _reset_revision_history(self) -> None:
        self._reviewed = None
        self._review_target = None
        self._diff_regen_fn = None
        self.revisions.clear()
        self.revision_count = 0
        self.pending_updates = 0

    def _record_revision(self, text: str) -> None:
        if self.revisions and self.revisions[-1][1] == text:
            return
        ts = time.time()
        self.revisions.append((ts, text))
        if len(self.revisions) > _MAX_REVISIONS:
            self.revisions = self.revisions[-_MAX_REVISIONS:]
        self.revision_count += 1
        self.last_updated_ts = ts
        self._update_watch_bar()

    def _write_document(self, path: str, text: str) -> bool:
        """Check the original contents on every write, independent of Watch."""
        etag = None
        try:
            target = Path(path)
            if self.current_file and (
                path == self.current_file
                or target.resolve() == Path(self.current_file)
                or (target.exists() and Path(self.current_file).exists() and target.samefile(self.current_file))
            ):
                disk = self._read_disk_file(path)
                if disk is None:
                    return False
                if disk.digest != self._disk_digest:
                    self._show_conflict(disk)
                    return False
                etag = disk.etag

            data = text.encode("utf-8")
            # Check the etag again at replacement, and let GIO choose a safe
            # write strategy for regular files, symbolic links and hard links.
            Gio.File.new_for_path(path).replace_contents(data, etag, False, Gio.FileCreateFlags.NONE)
        except (GLib.Error, OSError) as exc:
            self.show_notice(f"Failed to save file: {exc}", Gtk.MessageType.ERROR)
            return False
        self._disk_digest = sha256(data).hexdigest()
        self.pending_updates = 0
        return True

    def save(self, target_path: str | None = None) -> bool:
        if self.readonly:
            self.show_notice("Document is open in read-only mode.", Gtk.MessageType.WARNING)
            return False
        if self.note_binding:
            if not target_path:
                return self.note_binding.flush()
            try:
                Path(target_path).write_text(self.get_text(), encoding="utf-8")
            except OSError as exc:
                self.show_notice(f"Could not export Markdown: {exc}", Gtk.MessageType.ERROR)
                return False
            if self._on_status_message:
                self._on_status_message(f"Exported {Path(target_path).name}")
            return True
        dest = target_path or self.current_file
        if not dest:
            return False

        self.vim_editor.interrupt()
        text = self.get_text()
        if not self._write_document(dest, text):
            return False

        old_file = self.current_file
        self.current_file = str(Path(dest).resolve())
        self.display_name = Path(self.current_file).name
        self.dirty = False
        self.source_buffer.set_modified(False)
        self._dismiss_conflict()
        if old_file != self.current_file:
            self._reset_revision_history()
            self.hide_diff_overlay()
            if self.view_mode == "edit" and not self._preview_update_id:
                self._set_editor_metadata(text)
        self._record_revision(text)
        self._configure_source_language()
        self._refresh_agentic_meta()

        if self.clipboard_mode:
            self.clipboard_mode = False
            self._clipboard_bar.hide()

        if self.watch_enabled and old_file != self.current_file:
            self._restart_file_monitor()

        self._notify_state_changed()
        if self._on_status_message:
            self._on_status_message(f"Saved {self.display_name}")
        return True

    def reload_from_disk(self, *, highlight_changes: bool = False) -> None:
        if not self.current_file:
            self.render_preview(initial_scroll_ratio=self.scroll_ratio)
            return
        disk = self._read_disk_file(self.current_file)
        if disk is None:
            return
        if self.dirty:
            self._show_conflict(disk, manual_reload=True)
            return
        self._apply_disk_text(disk, highlight_changes=highlight_changes)

    def _apply_disk_text(
        self, disk: _DiskVersion, *, highlight_changes: bool = True
    ) -> None:
        changed = compute_changed_lines(self.get_text(), disk.text) if highlight_changes else None
        self._disk_digest = disk.digest
        self._conflict_infobar.hide()
        self._set_buffer_text(disk.text, mark_clean=True)
        self._record_revision(disk.text)
        self._refresh_agentic_meta()
        self.pending_updates = 0
        self._update_watch_bar()

        if not self.diff_active:
            self.render_preview(
                changed_lines=changed,
                initial_scroll_ratio=self.scroll_ratio,
                follow_changed=highlight_changes and self.follow_new_content,
            )
        self._notify_state_changed()

    # ------------------------------------------------------------------
    # Rendering, Theme, Zoom & View Modes
    # ------------------------------------------------------------------
    def _base_uri(self) -> str:
        if self.current_file:
            parent = Path(self.current_file).parent
            if parent.is_dir():
                uri = parent.as_uri()
                return uri if uri.endswith("/") else uri + "/"
        return "about:blank"

    def _preview_settings(self) -> tuple:
        return (
            self.current_file, self.theme_id, self.allow_remote_images, self.clipboard_project,
            self.custom_css, self.vim_enabled,
        )

    def get_context_report(self) -> DocumentContextReport | None:
        if self._context_source is not None and self._context_report is None:
            self._context_report = analyze_document(self._context_source, file_path=self.current_file)
        return self._context_report

    context_report = property(get_context_report)

    @property
    def reading_words(self) -> int:
        # The reading-time label is only visible in Preview.
        if self._reading_words is None:
            self._reading_words = len((self._context_source or "").split())
        return self._reading_words

    def _set_context_source(self, text: str) -> None:
        self._context_source = text
        self._context_report = None
        self._reading_words = None

    def _set_editor_metadata(self, text: str) -> None:
        self._set_context_source(text)
        self.headings = extract_headings(text) if detect_file_kind(self.current_file) == "markdown" else []

    def render_preview(
        self,
        *,
        changed_lines: set[int] | None = None,
        initial_scroll_ratio: float | None = None,
        initial_section: str | None = None,
        follow_changed: bool = False,
        local_edit: bool = False,
    ) -> None:
        if self._cleaned_up or (self.clipboard_mode and self.view_mode == "edit"):
            return
        if self._preview_update_id:
            GLib.source_remove(self._preview_update_id)
            self._preview_update_id = 0
        if local_edit and self._update_paragraph_preview():
            return
        started = time.perf_counter()
        text = self.get_text()
        ratio = self.scroll_ratio if initial_scroll_ratio is None else initial_scroll_ratio
        self._set_context_source(text)
        base_meta = self._base_agentic_meta
        if base_meta is not None:
            report = self.get_context_report()
            self._agentic_meta = sync_live_metadata(
                base_meta, text, report.est_tokens
            )
        else:
            self._agentic_meta = None

        previous = self.last_render_result
        result = render_document(
            text,
            file_path=self.current_file,
            theme=self.theme_id,
            allow_remote_images=self.allow_remote_images,
            hard_breaks=self.clipboard_project,
            literal_domain_wildcards=self.clipboard_project,
            custom_css=self.custom_css,
            changed_lines=changed_lines,
            vim_enabled=self.vim_enabled,
            initial_scroll_ratio=ratio,
            initial_section=initial_section,
            follow_changed=follow_changed,
            agentic_meta=self._agentic_meta,
        )
        self.render_count += 1
        self.last_render_result = result
        self.headings = list(result.headings)

        if result.blocked_remote_images > 0 and not self._remote_img_banner_dismissed:
            n = result.blocked_remote_images
            noun = "image" if n == 1 else "images"
            self._remote_img_label.set_text(
                f"{n} remote {noun} blocked for privacy."
            )
            self._remote_img_infobar.show_all()
            if self.clipboard_project:
                for button in self._remote_img_allow_buttons:
                    button.hide()
            self._remote_img_infobar.show()
        else:
            self._remote_img_infobar.hide()

        base = self._base_uri()
        self._expected_base_uri = base
        reuse_page = (
            local_edit and previous is not None and self._page_settings == self._preview_settings()
            and previous.vendor_assets == result.vendor_assets and MERMAID_JS_PATH not in result.vendor_assets
            and not self.webview.is_loading()
        )
        # Watch markers last until the next ordinary preview.
        self._page_settings = self._preview_settings()
        self._loaded_preview_settings = None if changed_lines else self._page_settings
        self._paragraph_preview = None
        if not changed_lines and not self._agentic_meta:
            self._paragraph_preview = ParagraphPreview.from_render(text, result)
        if reuse_page:
            self._apply_preview_edit("replaceBody", [previous.nonce, result.nonce, result.body_markup, ratio])
        else:
            self.webview.load_html(result.html, base)
        elapsed_ms = (time.perf_counter() - started) * 1000
        self._full_preview_delay_ms = max(16, min(_SPLIT_DEBOUNCE_MS, round(elapsed_ms)))
        self._notify_state_changed()

    def _update_paragraph_preview(self) -> bool:
        preview = self._paragraph_preview
        previous = self.last_render_result
        if (preview is None or previous is None or self.diff_active or self.webview.is_loading()
                or self._page_settings != self._preview_settings()):
            return False
        source = self.get_text()
        revision = preview.revision
        size = len(preview.fragments)
        edit = preview.update(source, previous, theme=self.theme_id, hard_breaks=self.clipboard_project)
        if edit is None:
            return False
        self._set_context_source(source)
        self.last_render_result = edit.result
        self.headings = edit.result.headings
        self.render_count += 1
        self._loaded_preview_settings = self._page_settings

        args = [previous.nonce, edit.result.nonce, revision, size,
                edit.start, edit.removed, "\n".join(edit.fragments)]
        self._apply_preview_edit("editParagraphs", args)
        if self.view_mode == "split" and self._on_split_edit is not None:
            self._on_split_edit(self)
        else:
            self._notify_state_changed()
        return True

    def _page_token(self) -> str | None:
        if self.diff_active:
            return self._diff_nonce
        return self.last_render_result.nonce if self.last_render_result else None

    def _apply_preview_edit(self, method: str, args: list) -> None:
        nonce = self._page_token()

        def applied(value: str | None) -> None:
            if self._cleaned_up or self._page_token() != nonce:
                return
            if value != "true":
                # A navigation or failed edit invalidates every dependent edit.
                self.rerender_active_view()
            elif method != "setTheme":
                self.sync_review_markers()
                if self.is_search_open() and self.view_mode == "preview":
                    self._run_search_query()

        self._eval_js(f"window.__mdv?.{method}(...{json.dumps(args)})", applied)

    def apply_theme(self, theme_id: str, *, rerender: bool = True) -> None:
        theme_id = resolve_theme_id(theme_id)
        changed = self.theme_id != theme_id
        current = self._page_settings == self._preview_settings()
        self.theme_id = theme_id
        rgba = Gdk.RGBA(*get_webview_bg_rgba(theme_id))
        self.webview.set_background_color(rgba)

        sm = GtkSource.StyleSchemeManager.get_default()
        directory = str(Path(__file__).resolve().parent.parent / "assets" / "styles")
        if directory not in sm.get_search_path():
            sm.append_search_path(directory)
        for sid in get_gtksource_scheme_candidates(theme_id):
            scheme = sm.get_scheme(sid)
            if scheme is not None:
                self.source_buffer.set_style_scheme(scheme)
                break

        if not rerender or not changed or (self.view_mode == "edit" and not self.diff_active):
            return

        # Most documents use classes for all syntax colors. Mermaid embeds
        # the palette in its SVG, so its diagrams must be regenerated.
        token = self._page_token()
        result = self.last_render_result
        if not token or self.webview.is_loading() or (not self.diff_active and (
                not current or not result or MERMAID_JS_PATH in result.vendor_assets)):
            self.rerender_active_view()
            return
        if not self.diff_active:
            self.last_render_result = restyle_preview(
                result, theme_id, allow_remote_images=self.allow_remote_images,
                custom_css=self.custom_css, vim_enabled=self.vim_enabled,
                initial_scroll_ratio=self.scroll_ratio,
            )
            self._page_settings = self._preview_settings()
            if self._loaded_preview_settings is not None:
                self._loaded_preview_settings = self._page_settings

        palette = THEMES[theme_id]
        self._apply_preview_edit("setTheme", [
            token, theme_id, palette.is_dark, palette.bg, preview_stylesheet(theme_id),
        ])

    def rerender_active_view(self) -> None:
        """Re-render either the active diff overlay or the document preview once."""
        if self.diff_active and self._diff_regen_fn is not None:
            report = self._diff_regen_fn(self._diff_mode)
            self.show_diff_report(
                report,
                self._diff_source_kind,
                mode=self._diff_mode,
                regenerate_fn=self._diff_regen_fn,
            )
        else:
            self.render_preview(initial_scroll_ratio=self.scroll_ratio)

    def apply_preferences(
        self,
        *,
        vim_enabled: bool,
        vim_editing: bool | None = None,
        allow_remote_images: bool,
        custom_css: str,
        rerender: bool = True,
    ) -> bool:
        if vim_editing is not None:
            self.vim_editor.set_enabled(vim_editing and not self.readonly)
        if self.clipboard_project:
            allow_remote_images = False
        elif self.clipboard_mode:
            allow_remote_images = self.allow_remote_images
        changed = (
            self.vim_enabled != vim_enabled
            or self.allow_remote_images != allow_remote_images
            or self.custom_css != custom_css
        )
        self.vim_enabled = vim_enabled
        self.allow_remote_images = allow_remote_images
        self.custom_css = custom_css
        if changed and rerender and not self.diff_active:
            self.render_preview(initial_scroll_ratio=self.scroll_ratio)
        return changed

    def set_zoom_level(self, zoom: float) -> None:
        self.zoom_level = max(0.5, min(3.0, float(zoom)))
        self.webview.set_zoom_level(self.zoom_level)

    def set_view_mode(
        self,
        mode: str,
        *,
        rerender: bool = True,
        notify: bool = True,
    ) -> None:
        if mode not in ("preview", "split", "edit"):
            return
        if self.readonly and mode != "preview":
            mode = "preview"
        prev_mode = self.view_mode
        self.view_mode = mode
        if mode == "preview":
            self.vim_editor.reset()

        if self.diff_active:
            self._source_scrolled.hide()
            self._preview_scrolled.show_all()
            self._preview_scrolled.show()
            return

        if mode != "preview" and self._source_language_pending:
            self._configure_source_language()

        should_render = rerender and (
            self.last_render_result is None
            or (prev_mode != mode and self._loaded_preview_settings != self._preview_settings())
        )

        if mode == "preview":
            self._source_scrolled.hide()
            self._preview_scrolled.show_all()
            self._preview_scrolled.show()
            self._replace_row.hide()
            if should_render:
                self.render_preview(initial_scroll_ratio=self.scroll_ratio, local_edit=True)
        elif mode == "edit":
            self._preview_scrolled.hide()
            self._source_scrolled.show_all()
            self._source_scrolled.show()
            if self._replace_mode and not self.readonly:
                self._replace_row.show_all()
                self._replace_row.show()
            self.source_view.grab_focus()
        elif mode == "split":
            self._source_scrolled.show_all()
            self._source_scrolled.show()
            self._preview_scrolled.show_all()
            self._preview_scrolled.show()
            if self._replace_mode and not self.readonly:
                self._replace_row.show_all()
                self._replace_row.show()
            if should_render:
                self.render_preview(initial_scroll_ratio=self.scroll_ratio, local_edit=True)

        if self._search_revealer.get_reveal_child():
            self._run_search_query()
        if notify:
            self._notify_state_changed()

    # ------------------------------------------------------------------
    # Editor Signals & Split Sync
    # ------------------------------------------------------------------
    def _on_buffer_changed(self, _buf: GtkSource.Buffer) -> None:
        self.edit_generation += 1
        self._loaded_preview_settings = None
        if self._suppress_buffer_changed:
            return
        # Typing and backspacing move the insert mark without emitting mark-set.
        self._sync_cursor_position()
        if not self.dirty:
            self.dirty = True
            self._notify_state_changed()
        if self.note_binding:
            self.note_binding.edit(self.get_text())
        if not self._cleaned_up and self._on_buffer_edited:
            self._on_buffer_edited(self)

        if self.diff_active:
            self._update_review_controls()
            return
        if self.view_mode in ("edit", "split"):
            if self._preview_update_id:
                GLib.source_remove(self._preview_update_id)
            if self.view_mode == "edit":
                # Read the buffer once after typing settles. Keep WebKit idle.
                self._preview_update_id = GLib.timeout_add(_SPLIT_DEBOUNCE_MS, self._flush_preview_update)
            elif self._paragraph_preview is not None:
                # Coalesce the current input burst, then dispatch the small
                # WebKit patch before GTK lays out and paints the source view.
                self._preview_update_id = GLib.idle_add(
                    self._flush_paragraph_edit, priority=GLib.PRIORITY_HIGH_IDLE
                )
            else:
                self._preview_update_id = GLib.timeout_add(self._full_preview_delay_ms, self._flush_preview_update)
        elif self.clipboard_project and self.view_mode == "preview" and not self._preview_update_id:
            self._preview_update_id = GLib.idle_add(self._flush_preview_update)

    def _flush_paragraph_edit(self) -> bool:
        if self.view_mode == "edit":
            return self._flush_preview_update()
        self._preview_update_id = 0
        if (not self._cleaned_up and self.view_mode == "split" and not self.diff_active
                and not self._update_paragraph_preview()):
            self._preview_update_id = GLib.timeout_add(self._full_preview_delay_ms, self._flush_preview_update)
        return False

    def _flush_preview_update(self) -> bool:
        self._preview_update_id = 0
        if self._cleaned_up or self.diff_active:
            return False
        if self.view_mode == "edit":
            previous = self.active_heading_slug
            self._set_editor_metadata(self.get_text())
            if self._on_split_edit:
                self._on_split_edit(self)
            if previous != self.active_heading_slug and self._on_heading_changed:
                self._on_heading_changed(self)
        elif self.view_mode == "split" or self.clipboard_project:
            self.render_preview(initial_scroll_ratio=self.scroll_ratio, local_edit=True)
        return False

    def _on_cursor_moved(
        self, buf: GtkSource.Buffer, _location: Gtk.TextIter, mark: Gtk.TextMark
    ) -> None:
        if (
            self.source_view.is_focus()
            and mark in (buf.get_insert(), buf.get_selection_bound())
            and buf.get_has_selection()
        ):
            self._selection_pane = "source"
        if mark == buf.get_insert():
            self._sync_cursor_position()

    def _sync_cursor_position(self) -> None:
        buf = self.source_buffer
        it = buf.get_iter_at_mark(buf.get_insert())
        line, column = it.get_line() + 1, it.get_line_offset() + 1
        if (line, column) == (self.cursor_line, self.cursor_col):
            return
        moved_section = (
            self.view_mode == "edit" and line != self.cursor_line
            and self._heading_at_line(line) is not self._heading_at_line(self.cursor_line)
        )
        self.cursor_line, self.cursor_col = line, column
        self._notify_cursor_changed()
        if moved_section and self._on_heading_changed and not self._cleaned_up:
            self._on_heading_changed(self)

    def _notify_cursor_changed(self) -> None:
        if not self._cleaned_up and self._on_cursor_changed:
            self._on_cursor_changed(self)

    def _on_editor_scrolled(self, adj: Gtk.Adjustment) -> None:
        if self._suppress_scroll_sync or self.view_mode != "split" or self.diff_active:
            return
        upper = adj.get_upper() - adj.get_page_size()
        if upper <= 0:
            return
        ratio = max(0.0, min(1.0, adj.get_value() / upper))
        self.scroll_ratio = ratio
        self._eval_js(f"window.__mdv && window.__mdv.scrollToRatio({ratio:.4f});")

    # ------------------------------------------------------------------
    # Safe JS Evaluator & Bridge
    # ------------------------------------------------------------------
    def _eval_js(
        self,
        script: str,
        callback: Callable[[str | None], None] | None = None,
    ) -> None:
        if self._cleaned_up:
            if callback:
                callback(None)
            return

        def _finish_eval(wv: WebKit2.WebView, res: Gio.AsyncResult, _data: Any) -> None:
            if callback is None:
                return
            if self._cleaned_up:
                return
            val_str: str | None = None
            try:
                if hasattr(wv, "evaluate_javascript_finish"):
                    js_val = wv.evaluate_javascript_finish(res)
                    if js_val is not None and not js_val.is_null() and not js_val.is_undefined():
                        val_str = js_val.to_string()
                elif hasattr(wv, "run_javascript_finish"):
                    js_res = wv.run_javascript_finish(res)
                    js_val = js_res.get_js_value() if js_res is not None else None
                    if js_val is not None and not js_val.is_null() and not js_val.is_undefined():
                        val_str = js_val.to_string()
            except GLib.Error:
                val_str = None
            except Exception as exc:
                print(f"[markveil] JS evaluation callback error: {exc}", file=sys.stderr)
                val_str = None
            callback(val_str)

        try:
            cb = _finish_eval if callback is not None else None
            if hasattr(self.webview, "evaluate_javascript"):
                self.webview.evaluate_javascript(script, -1, None, None, None, cb, None)
            elif hasattr(self.webview, "run_javascript"):
                self.webview.run_javascript(script, None, cb, None)
            elif callback is not None:
                callback(None)
        except Exception as exc:
            print(f"[markveil] JS evaluation dispatch error: {exc}", file=sys.stderr)
            if callback is not None:
                callback(None)

    def scroll_to_top(self) -> None:
        self.scroll_ratio = 0.0
        self._eval_js("window.scrollTo({top: 0, behavior: 'auto'});")
        self.jump_to_line(1)

    def scroll_to_slug(self, slug: str) -> None:
        if not slug:
            return
        escaped = json.dumps(slug)
        self._eval_js(
            f"(window.__markveilScrollToHeading ? window.__markveilScrollToHeading({escaped}) "
            f": (window.__mdv && window.__mdv.scrollToSlug({escaped})));"
        )

    def scroll_to_heading(self, heading_or_slug: str) -> None:
        if not heading_or_slug:
            return
        # Match against extracted headings first to get exact slug
        needle = heading_or_slug.strip().lower()
        for h in self.headings:
            if h.slug.lower() == needle or h.text.strip().lower() == needle:
                self.scroll_to_slug(h.slug)
                return
        self.scroll_to_slug(heading_or_slug)

    def scroll_to_line(self, start_line: int, end_line: int | None = None) -> None:
        if start_line < 1:
            return
        self._position_source_range(start_line, end_line)
        end_arg = "null" if end_line is None else str(int(end_line))
        self._eval_js(
            f"(function(){{"
            f"if (window.__markveilScrollToLine) {{ window.__markveilScrollToLine({int(start_line)}, {end_arg}); return; }}"
            f"var el = document.querySelector('[data-source-line=\"{int(start_line)}\"]') || document.getElementById('L{int(start_line)}');"
            f"if (el) el.scrollIntoView({{behavior:'smooth', block:'center'}});"
            f"}})();"
        )

    def _position_source_range(self, start_line: int, end_line: int | None) -> None:
        self.jump_to_line(start_line)
        if end_line is None:
            return
        buffer = self.source_buffer
        start = buffer.get_iter_at_mark(buffer.get_insert())
        if end_line < buffer.get_line_count():
            end = buffer.get_iter_at_line(end_line)
        else:
            end = buffer.get_end_iter()
        buffer.select_range(start, end)

    def jump_to_line(self, line_1based: int) -> None:
        self.restore_cursor(line_1based, 0)

    def restore_cursor(self, line_1based: int, column: int) -> None:
        line_idx = max(0, int(line_1based) - 1)
        total = max(1, self.source_buffer.get_line_count())
        line_idx = min(line_idx, total - 1)
        it = self.source_buffer.get_iter_at_line(line_idx)
        end = it.copy()
        if not end.ends_line():
            end.forward_to_line_end()
        it.set_line_offset(min(max(0, column), end.get_line_offset()))
        self.source_buffer.place_cursor(it)
        self.source_view.scroll_to_iter(it, 0.15, True, 0.0, 0.2)

    def _heading_at_line(self, line: int) -> HeadingItem | None:
        end = bisect_right(self.headings, line, key=lambda h: h.line)
        return self.headings[end - 1] if end else None

    @property
    def active_heading_slug(self) -> str:
        if self.view_mode == "edit":
            heading = self._heading_at_line(self.cursor_line)
            return heading.slug if heading else ""
        return self._preview_heading_slug

    def _current_heading_for_line(self, line_1based: int) -> str:
        # A comment can be requested before the pending outline refresh runs.
        if self.view_mode == "edit" and self._preview_update_id:
            GLib.source_remove(self._preview_update_id)
            self._flush_preview_update()
        heading = self._heading_at_line(line_1based)
        return heading.text if heading else self._current_heading_title()

    def _current_heading_title(self) -> str:
        if self.active_heading_slug:
            for h in self.headings:
                if h.slug == self.active_heading_slug:
                    return h.text
        return "Document"

    def _on_js_message(
        self, _ucm: WebKit2.UserContentManager, js_result: object
    ) -> None:
        if self._cleaned_up:
            return
        try:
            if hasattr(js_result, "get_js_value"):
                js_val = js_result.get_js_value()
                raw = js_val.to_string() if js_val is not None else ""
            elif hasattr(js_result, "get_value"):
                js_val = js_result.get_value()
                raw = js_val.to_string() if js_val is not None else ""
            else:
                return
            payload = json.loads(raw)
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            print(f"[markveil] Ignored malformed JS bridge message: {exc}", file=sys.stderr)
            return

        if not isinstance(payload, dict):
            return
        msg_type = payload.get("type")

        if msg_type == "scroll-update":
            if self.diff_active:
                return
            try:
                self.scroll_ratio = max(0.0, min(1.0, float(payload.get("ratio", 0.0))))
            except (TypeError, ValueError):
                pass
            slug = str(payload.get("activeSlug") or "")
            if slug != self._preview_heading_slug:
                self._preview_heading_slug = slug
                if self.view_mode != "edit" and self._on_heading_changed:
                    self._on_heading_changed(self)

        elif msg_type == "copy-text":
            text = str(payload.get("text") or "")
            if text:
                ok = write_clipboard_text(text)
                if self._on_status_message:
                    self._on_status_message(
                        "Copied to clipboard" if ok else "Failed to copy to clipboard"
                    )

        elif msg_type == "open-comment":
            item = payload.get("id")
            if (self._on_open_comment and not self.diff_active and self._page_token()
                    and payload.get("token") == self._page_token()
                    and any(c.id == item and not c.resolved for c in self.review_session.list())):
                self._on_open_comment(self, item)

        elif msg_type == "copy-heading":
            slug = str(payload.get("slug") or "")
            if slug:
                prefix = Path(self.current_file).name if self.current_file else ""
                ref = f"{prefix}#{slug}" if prefix else f"#{slug}"
                ok = write_clipboard_text(ref)
                if self._on_status_message:
                    self._on_status_message(
                        f"Copied {ref}" if ok else "Failed to copy link to clipboard"
                    )

        elif msg_type == "checkbox-toggle":
            self._handle_checkbox_toggle(payload)

        elif msg_type == "note-file-link" and self.note_binding:
            uri = payload.get("uri")
            if isinstance(uri, str) and urlparse(uri).scheme == "file":
                self._follow_local_file(uri, open_new_tab=True)

        elif msg_type == "unmapped-line":
            start, end = payload.get("start"), payload.get("end")
            if (type(start) is int and type(end) is int and start == self.cursor_line
                    and self.view_mode == "preview" and not self.diff_active):
                if self.readonly:
                    buffer = self.source_buffer
                    first = buffer.get_iter_at_line(start - 1)
                    last = buffer.get_iter_at_line(min(end, buffer.get_line_count()))
                    self.show_notice(f"Line {start} · {buffer.get_text(first, last, True)[:500]}")
                else:
                    self.set_view_mode("split", rerender=False)
                    self._position_source_range(start, end)

        elif msg_type == "preview-selection":
            self._selection_pane = "preview"

        elif msg_type == "add-comment":
            heading = str(payload.get("heading") or self._current_heading_title())
            quote = str(payload.get("quote") or "")
            self._prompt_add_comment(heading, quote)

        elif msg_type == "open-search":
            self.open_search(replace=False)

    def _handle_checkbox_toggle(self, payload: dict[str, object]) -> None:
        if self.readonly:
            self.render_preview(initial_scroll_ratio=self.scroll_ratio)
            return
        try:
            task_index = int(payload.get("index", 0))
        except (TypeError, ValueError):
            task_index = 0
        raw_line = payload.get("line")
        line_hint = int(raw_line) if isinstance(raw_line, int) else None
        checked = bool(payload.get("checked", False))

        old_text = self.get_text()
        new_text = toggle_task_checkbox_in_text(
            old_text, task_index, line_hint, checked
        )
        if new_text == old_text:
            return

        was_clean = not self.dirty
        # Keep the checkbox and existing edits undoable even if saving fails.
        offset = next(i for i, (a, b) in enumerate(zip(old_text, new_text)) if a != b)
        self.vim_editor.interrupt()
        buffer = self.source_buffer
        self._suppress_buffer_changed = True
        buffer.begin_user_action()
        try:
            start = buffer.get_iter_at_offset(offset)
            buffer.delete(start, buffer.get_iter_at_offset(offset + 1))
            buffer.insert(start, new_text[offset])
        finally:
            buffer.end_user_action()
            self._suppress_buffer_changed = False
        self.dirty = True
        if was_clean and self.current_file and self._write_document(self.current_file, new_text):
            self.dirty = False
            buffer.set_modified(False)
            self._dismiss_conflict()
            self._record_revision(new_text)

        if self.note_binding:
            self.note_binding.edit(new_text)

        self.render_preview(initial_scroll_ratio=self.scroll_ratio)
        self._notify_state_changed()

    # ------------------------------------------------------------------
    # Review Comments Flow
    # ------------------------------------------------------------------
    def request_add_comment(self, *, pane: str | None = None) -> None:
        def use_selection(
            quote: str, heading: str, start_line: int | None, _end_line: int | None,
        ) -> None:
            if start_line is not None:
                heading = self._current_heading_for_line(start_line)
            self._prompt_add_comment(
                heading or self._current_heading_title(), quote.strip(), line=start_line,
            )

        self._request_selection(use_selection, pane=pane)

    def request_add_excerpt(self, *, pane: str | None = None) -> None:
        callback = self._on_add_excerpt
        if callback is None:
            return

        def use_selection(
            quote: str, heading: str, start_line: int | None, end_line: int | None,
        ) -> None:
            if not quote:
                if self._on_status_message:
                    self._on_status_message("Select text in the document to add to a note.")
                return
            callback(Excerpt(
                quote=quote,
                source_label=self.display_name,
                source_path=self.current_file,
                source_note_id=self.note_binding.note_id if self.note_binding else None,
                start_line=start_line,
                end_line=end_line,
                heading=heading or None,
            ))

        self._request_selection(use_selection, pane=pane, for_excerpt=True)

    def _request_selection(
        self,
        callback: Callable[[str, str, int | None, int | None], None],
        *,
        pane: str | None,
        for_excerpt: bool = False,
    ) -> None:
        if self._cleaned_up:
            return

        if pane is None:
            if self.diff_active or self.view_mode == "preview":
                pane = "preview"
            elif self.view_mode == "edit":
                pane = "source"
            else:
                pane = self._selection_pane
                if pane is None and self.source_view.is_focus():
                    pane = "source"

        if pane == "source":
            bounds = self.source_buffer.get_selection_bounds()
            if not bounds:
                callback("", "", self.cursor_line, None)
                return
            start, end = bounds
            last = end.copy()
            last.backward_char()
            callback(self.source_buffer.get_text(start, end, True), "",
                     start.get_line() + 1, last.get_line() + 1)
            return

        source_id = self.member_id

        def on_payload(raw: str | None) -> None:
            if self.member_id != source_id:
                return
            data = {}
            if raw:
                try:
                    data = json.loads(raw)
                    if isinstance(data, str):
                        data = json.loads(data)
                    if not isinstance(data, dict):
                        data = {}
                except (json.JSONDecodeError, TypeError, ValueError) as exc:
                    print(f"[markveil] Failed to parse selection payload: {exc}", file=sys.stderr)
            heading_key = "excerptHeading" if for_excerpt else "heading"
            callback(str(data.get("quote") or ""), str(data.get(heading_key) or ""), None, None)

        self._eval_js("window.__markveilGetSelectionPayload?.()", callback=on_payload)

    def _prompt_add_comment(
        self,
        heading: str,
        quote: str,
        *,
        line: int | None = None,
    ) -> None:
        toplevel = self.get_toplevel()
        parent = toplevel if isinstance(toplevel, Gtk.Window) else None
        dialog = CommentEditorDialog(
            parent,
            heading=heading,
            quote=quote,
            title="Add Review Comment",
        )
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            feedback = dialog.get_feedback()
            final_heading = dialog.get_heading()
            final_quote = dialog.get_quote()
            if feedback:
                self.review_session.add(
                    heading=final_heading,
                    quote=final_quote,
                    feedback=feedback,
                    line=line,
                )
                if self._on_comment_added:
                    self._on_comment_added(self)
                self._notify_state_changed()
        dialog.destroy()

    def edit_review_comment(self, comment: ReviewComment) -> None:
        toplevel = self.get_toplevel()
        parent = toplevel if isinstance(toplevel, Gtk.Window) else None
        dialog = CommentEditorDialog(
            parent,
            heading=comment.heading,
            quote=comment.quote,
            initial_feedback=comment.feedback,
            title="Edit Review Comment",
        )
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            feedback = dialog.get_feedback()
            final_heading = dialog.get_heading()
            final_quote = dialog.get_quote()
            if feedback:
                self.review_session.update(
                    comment.id,
                    feedback=feedback,
                    heading=final_heading,
                    quote=final_quote,
                )
                self._notify_state_changed()
        dialog.destroy()

    def delete_review_comment(self, comment_id: str) -> None:
        if self.review_session.delete(comment_id):
            self._notify_state_changed()

    def reattach_comment(self, comment: ReviewComment) -> None:
        """Explicitly replace a stale anchor without changing review status."""
        if self.diff_active:
            self.show_notice("Close the comparison to select a new passage.")
            return
        session = self.review_session

        def attach(quote: str, _heading: str, _start: int | None, _end: int | None) -> None:
            if session is not self.review_session or self._cleaned_up:
                return
            line = locate_quote(self.get_text(), quote.strip())
            if line is None:
                self.show_notice("Select a unique passage in Edit or Split, then choose Reattach.")
                return
            if session.update(comment.id, quote=quote, heading=self._current_heading_for_line(line), line=line):
                self.hide_notice()
                self._notify_state_changed()
                if self._on_status_message:
                    self._on_status_message(f"Comment attached to line {line}")

        self._request_selection(attach, pane=None)

    def sync_review_markers(self) -> None:
        """Send only unambiguous open anchors for the current page, never feedback."""
        if (self._cleaned_up or not self._on_open_comment or self.diff_active or self.view_mode == "edit"
                or not self.last_render_result or self.webview.is_loading()):
            return
        if not self._review_key and not len(self.review_session):
            return
        token = self.last_render_result.nonce
        anchors = tuple((c.id, i, c.quote) for i, c in enumerate(self.review_session.list(), 1)
                        if c.quote and not c.resolved)
        if self._review_key == (token, anchors):
            return
        if self._review_key or anchors:
            self._review_key = (token, anchors) if anchors else None
            unique = [a for a in anchors if locate_quote(self._context_source or "", a[2]) is not None]
            self._eval_js(f"window.__mdv?.reviewMarks(...{json.dumps([token, unique])})")

    def scroll_to_comment(self, comment: ReviewComment) -> None:
        """Scroll Preview and Editor to a review comment's anchored section/line."""
        if self.diff_active:
            self.show_notice("Close the comparison to go to the quoted passage.")
            return
        if comment.quote:
            line = locate_quote(self.get_text(), comment.quote)
            if line is None:
                self.show_notice("Quote missing or repeated. Select a unique passage and choose Reattach.")
                return
            end = line + comment.quote.count("\n")
            if self.view_mode == "edit" or not self._review_key or comment.resolved:
                self.scroll_to_line(line, end)
                return
            token = self._page_token()
            self._position_source_range(line, end)

            def revealed(value):
                if value != "true" and self._page_token() == token and not self._cleaned_up:
                    self.scroll_to_line(line, end)

            self._eval_js(f"window.__mdv?.revealReview(...{json.dumps([token, comment.id])})", revealed)
            return
        if comment.line and comment.line > 0:
            self.scroll_to_line(comment.line)
            return
        heading = (comment.heading or "").strip()
        if heading and heading.lower() != "document":
            needle = heading.lower()
            matched_line: int | None = None
            for h in self.headings:
                if h.text.strip().lower() == needle or h.slug.lower() == needle:
                    self.scroll_to_slug(h.slug)
                    matched_line = h.line
                    break
            else:
                self.scroll_to_heading(heading)
            if matched_line and matched_line > 0:
                self.jump_to_line(matched_line)
        else:
            self.scroll_to_top()

    # ------------------------------------------------------------------
    # Navigation Policy & History
    # ------------------------------------------------------------------
    def _on_decide_policy(
        self,
        _webview: WebKit2.WebView,
        decision: WebKit2.PolicyDecision,
        decision_type: WebKit2.PolicyDecisionType,
    ) -> bool:
        if decision_type not in (
            WebKit2.PolicyDecisionType.NAVIGATION_ACTION,
            WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION,
        ):
            return False

        nav_action = decision.get_navigation_action()
        req = nav_action.get_request()
        uri = req.get_uri() if req else ""
        nav_type = nav_action.get_navigation_type()

        # Allow our own load_html() initial navigation
        if nav_type == WebKit2.NavigationType.OTHER and (
            not uri
            or uri == "about:blank"
            or uri == self._expected_base_uri
        ):
            decision.use()
            return True

        parsed = urlparse(uri)

        # Same-document #fragment navigation
        base_without_frag = uri.split("#", 1)[0]
        if parsed.fragment and base_without_frag in (
            "",
            "about:blank",
            self._expected_base_uri,
            self._expected_base_uri.rstrip("/"),
        ):
            decision.ignore()
            frag = unquote(parsed.fragment)
            prefix = "markveil-note-"
            if frag.startswith(prefix) and self._on_open_note is not None:
                try:
                    note_id = str(UUID(frag.removeprefix(prefix)))
                except ValueError:
                    pass
                else:
                    self._on_open_note(note_id)
                    return True
            line_range = _parse_line_anchor(frag)
            if line_range is not None:
                self.scroll_to_line(*line_range)
            else:
                self.scroll_to_slug(frag)
            return True

        # Local file:// links
        if parsed.scheme == "file":
            decision.ignore()
            open_new_tab = (
                decision_type == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION
                or nav_action.get_mouse_button() == 2
                or bool(nav_action.get_modifiers() & Gdk.ModifierType.CONTROL_MASK)
            )
            self._follow_local_file(uri, open_new_tab=open_new_tab)
            return True

        # External http / https / mailto links
        if parsed.scheme in ("http", "https", "mailto"):
            decision.ignore()
            toplevel = self.get_toplevel()
            win = toplevel if isinstance(toplevel, Gtk.Window) else None
            try:
                Gtk.show_uri_on_window(win, uri, Gdk.CURRENT_TIME)
            except GLib.Error as exc:
                print(f"[markveil] Could not open URI {uri}: {exc}", file=sys.stderr)
            return True

        # Block javascript:, vbscript:, data:, and everything else
        decision.ignore()
        return True

    def _follow_local_file(self, uri: str, *, open_new_tab: bool) -> None:
        parsed = urlparse(uri)
        local_path = _file_uri_to_path(uri.split("#", 1)[0])
        target = Path(local_path)
        if not target.is_file() and self.current_file:
            rel_candidate = Path(self.current_file).parent / local_path.lstrip("/")
            if rel_candidate.is_file():
                target = rel_candidate

        if not target.is_file():
            msg = f"Link target not found: {target.name or local_path}"
            if self._on_status_message:
                self._on_status_message(msg)
            else:
                self.show_notice(msg, Gtk.MessageType.WARNING)
            return

        if _can_open_local_file(target):
            target_str = str(target.resolve())
            frag = unquote(parsed.fragment) if parsed.fragment else None
            if self.current_file and target_str == self.current_file and frag:
                line_range = _parse_line_anchor(frag)
                if line_range is not None:
                    self.scroll_to_line(line_range[0], line_range[1])
                else:
                    self.scroll_to_slug(frag)
                return

            if (open_new_tab or self.note_binding) and self._on_open_file_request:
                self._on_open_file_request(target_str, True, frag)
            else:
                self.navigate_to_file(target_str, section=frag)
        else:
            if self._on_status_message:
                self._on_status_message(
                    f"Unsupported local file type: {target.name}"
                )

    def _confirm_standalone_leave(self) -> bool:
        """Fallback confirmation prompt when navigate_to_file runs without an app host."""
        toplevel = self.get_toplevel()
        parent = toplevel if isinstance(toplevel, Gtk.Window) else None
        if self.dirty:
            resp = prompt_discard_changes(
                parent,
                f"Save changes to “{self.display_name}” before navigating away?",
                "Your unsaved edits will be lost if you navigate without saving.",
                "Save",
            )
            if resp == Gtk.ResponseType.CANCEL:
                return False
            if resp == Gtk.ResponseType.YES and not self.save():
                return False
        if self.has_unexported_comments():
            return prompt_discard_changes(
                parent,
                f"Discard unexported review comments on “{self.display_name}”?",
                "You have review comments that have not been exported yet.",
            ) == Gtk.ResponseType.NO
        return True

    def navigate_to_file(
        self,
        target_path: str,
        *,
        section: str | None = None,
        push_history: bool = True,
        force: bool = False,
    ) -> bool:
        resolved = str(Path(target_path).resolve())
        if not Path(resolved).is_file():
            self.show_notice(f"File not found: {target_path}", Gtk.MessageType.ERROR)
            return False

        if self.note_binding or (not force and (self.dirty or self.has_unexported_comments())):
            if self._on_confirm_leave is not None:
                if not self._on_confirm_leave(self):
                    return False
            elif not self._confirm_standalone_leave():
                return False

        disk = self._read_disk_file(resolved, navigating=True)
        if disk is None:
            return False

        if push_history and self.current_file and self.current_file != resolved:
            self.history_back.append(self.current_file)
            self.history_forward.clear()

        if self._on_document_replaced:
            self._on_document_replaced(self)
        if self.note_binding:
            if not self.note_binding.close():
                return False
            self.note_binding = None
        self.clipboard_project = False
        self.member_id = str(uuid4())
        self.resumed_members.clear()
        self.recovery_notice = ""
        if self.next_step:
            self.show_next_step("")
        self.current_file = resolved
        self.display_name = Path(resolved).name
        self.hide_diff_overlay(rerender=False)
        self.scroll_ratio = 0.0
        self._remote_img_banner_dismissed = False

        # Isolate/reset review session per file and load sidecar if present
        self.review_session = ReviewSession()
        self._load_sidecar_reviews()

        self._disk_digest = disk.digest
        self._conflict_infobar.hide()
        self._reset_revision_history()
        self._record_revision(disk.text)
        self._set_buffer_text(disk.text, mark_clean=True)
        self._configure_source_language()
        self._refresh_agentic_meta()
        if self.watch_enabled:
            self._restart_file_monitor()

        self.render_preview(initial_scroll_ratio=0.0, initial_section=section)
        line_range = _parse_line_anchor(section)
        if line_range is not None:
            self._position_source_range(*line_range)

        if self._on_file_navigated:
            self._on_file_navigated(resolved)
        self._notify_state_changed()
        return True

    def can_go_back(self) -> bool:
        return bool(self.history_back)

    def can_go_forward(self) -> bool:
        return bool(self.history_forward)

    def go_back(self) -> bool:
        if not self.history_back:
            return False
        prev = self.history_back[-1]
        current = self.current_file
        if not self.navigate_to_file(prev, push_history=False):
            return False
        self.history_back.pop()
        if current:
            self.history_forward.append(current)
        return True

    def go_forward(self) -> bool:
        if not self.history_forward:
            return False
        nxt = self.history_forward[-1]
        current = self.current_file
        if not self.navigate_to_file(nxt, push_history=False):
            return False
        self.history_forward.pop()
        if current:
            self.history_back.append(current)
        return True

    # ------------------------------------------------------------------
    # Agent Watch Mode
    # ------------------------------------------------------------------
    def set_watch_enabled(self, enabled: bool) -> None:
        if enabled and not self.current_file:
            self.show_notice(
                "Save the document to a file before enabling Watch Mode.",
                Gtk.MessageType.INFO,
            )
            self.watch_enabled = False
            self._watch_bar.hide()
            self._notify_state_changed()
            return

        self.watch_enabled = bool(enabled)
        if self.watch_enabled:
            self.watch_paused = False
            self.pending_updates = 0
            self._restart_file_monitor()
            self._update_watch_bar()
            self._watch_bar.set_visible(self.watch_enabled and not self.diff_active)
        else:
            self._stop_file_monitor()
            self.pending_updates = 0
            self._watch_bar.hide()

        self._notify_state_changed()

    def _restart_file_monitor(self) -> None:
        self._stop_file_monitor()
        if not self.current_file:
            return
        try:
            gfile = Gio.File.new_for_path(self.current_file)
            self._file_monitor = gfile.monitor_file(Gio.FileMonitorFlags.NONE, None)
            self._file_monitor.connect("changed", self._on_file_monitor_event)
        except Exception as exc:
            self.show_notice(f"Watch Mode unavailable: {exc}", Gtk.MessageType.WARNING)
            self.watch_enabled = False
            self._watch_bar.hide()

    def _stop_file_monitor(self) -> None:
        if self._watch_debounce_id:
            GLib.source_remove(self._watch_debounce_id)
            self._watch_debounce_id = 0
        if self._file_monitor is not None:
            try:
                self._file_monitor.cancel()
            except GLib.Error as exc:
                print(f"[markveil] File monitor cancel error: {exc}", file=sys.stderr)
            self._file_monitor = None

    def _on_file_monitor_event(
        self,
        _monitor: Gio.FileMonitor,
        _file: Gio.File,
        _other_file: Gio.File | None,
        event_type: Gio.FileMonitorEvent,
    ) -> None:
        if self._cleaned_up or not self.watch_enabled:
            return
        if event_type not in (
            Gio.FileMonitorEvent.CHANGED,
            Gio.FileMonitorEvent.CHANGES_DONE_HINT,
            Gio.FileMonitorEvent.CREATED,
            Gio.FileMonitorEvent.MOVED_IN,
        ):
            return
        if self._watch_debounce_id:
            GLib.source_remove(self._watch_debounce_id)
        self._watch_debounce_id = GLib.timeout_add(
            _WATCH_DEBOUNCE_MS, self._handle_watch_debounced
        )

    def _handle_watch_debounced(self) -> bool:
        self._watch_debounce_id = 0
        if self._cleaned_up or not self.watch_enabled or not self.current_file:
            return False
        disk = self._read_disk_file(self.current_file)
        if disk is None or disk.digest == self._disk_digest:
            return False

        if self.watch_paused:
            self.pending_updates += 1
            self._update_watch_bar()
            self._notify_state_changed()
            return False

        if self.dirty:
            self._show_conflict(disk)
            return False

        self._apply_disk_text(disk)
        return False

    def _update_watch_bar(self) -> None:
        if self._cleaned_up:
            return
        rev_num = max(1, self.revision_count)
        self._watch_icon.set_from_icon_name(
            "media-playback-start-symbolic" if self.watch_paused else "media-playback-pause-symbolic",
            Gtk.IconSize.MENU,
        )
        if self.watch_paused:
            status = f"{self.pending_updates} pending" if self.pending_updates else "Paused"
            detail = f"Paused at revision {rev_num}"
            action = "Resume watching"
        else:
            status = f"Revision {rev_num}"
            detail = f"Watching revision {rev_num}"
            action = "Pause watching"
        self._watch_pause_btn.set_tooltip_text(action)
        self._watch_pause_btn.get_accessible().set_name(action)
        if self._reviewed:
            status += f" · Reviewed {self._reviewed.revision or 'draft'}"
            detail += f" · Reviewed {self._reviewed.label.lower()}"
        self._watch_info_lbl.set_text(status)
        self._watch_info_lbl.set_tooltip_text(detail)
        self._watch_diff_btn.set_sensitive(len(self.revisions) >= 2)
        self._update_review_controls()

    def _on_watch_pause_clicked(self, _btn: Gtk.Button) -> None:
        self.watch_paused = not self.watch_paused
        if not self.watch_paused and self.pending_updates > 0:
            self.pending_updates = 0
            if not self._watch_debounce_id:
                self._handle_watch_debounced()
        self._update_watch_bar()
        self._notify_state_changed()

    def _on_watch_follow_toggled(self, btn: Gtk.ToggleButton) -> None:
        self.follow_new_content = btn.get_active()

    # ------------------------------------------------------------------
    # Diff Overlay
    # ------------------------------------------------------------------
    @property
    def reviewed_label(self) -> str | None:
        return self._reviewed.label if self._reviewed else None

    @property
    def can_mark_reviewed(self) -> bool:
        return bool(self.current_file) and (not self.diff_active or self._review_target is not None)

    def _update_review_controls(self) -> None:
        self._watch_bar.set_visible(self.watch_enabled and not self.diff_active)
        self._watch_mark_btn.set_visible(self._reviewed is None)
        self._watch_mark_btn.set_tooltip_text("Mark this version as reviewed until the tab closes")
        self._watch_replace_mark.set_visible(self._reviewed is not None)
        self._watch_since_btn.set_visible(self._reviewed is not None)
        self._watch_since_btn.set_sensitive(self._reviewed is not None)
        if self._reviewed:
            self._watch_since_btn.set_tooltip_text(f"Compare with {self._reviewed.label.lower()}")
        newer = self._review_target is not None and self.get_text() != self._review_target.text
        self._review_update.set_visible(newer)
        self._diff_mark.set_visible(self._review_target is not None and not newer)

    def _review_version(self) -> _ReviewVersion:
        return _ReviewVersion(self.get_text(), None if self.dirty else self.revision_count)

    def mark_reviewed(self) -> None:
        if not self.can_mark_reviewed:
            return
        # Watch may have advanced while the user was reading the comparison.
        self._reviewed = self._review_target or self._review_version()
        self.hide_diff_overlay()
        self._update_watch_bar()
        self._notify_state_changed()
        if self._on_status_message:
            self._on_status_message(f"{self._reviewed.label} marked reviewed for this tab")

    def show_since_reviewed(self, mode: str = "unified") -> None:
        baseline = self._reviewed
        if baseline is None:
            self.show_notice("Choose Mark reviewed to set a starting point for this file.")
            return
        target = self._review_version()
        self._review_target = target

        def _regen(layout: str) -> DiffReport:
            return diff_texts(
                baseline.text, target.text,
                old_label=f"Reviewed {baseline.label.lower()}", new_label=target.label, mode=layout,
            )

        self.show_diff_report(_regen(mode), "reviewed", mode=mode, regenerate_fn=_regen)

    def show_diff_report(
        self,
        report: DiffReport,
        source_kind: str = "diff",
        *,
        mode: str = "unified",
        regenerate_fn: Callable[[str], DiffReport] | None = None,
    ) -> None:
        if report.error:
            self.show_notice(report.error, Gtk.MessageType.WARNING)
            return

        self.diff_active = True
        self._paragraph_preview = None
        self._page_settings = None
        self._loaded_preview_settings = None
        self.vim_editor.reset()
        self._diff_source_kind = source_kind
        self._diff_mode = mode if mode in ("unified", "split") else "unified"
        self._diff_regen_fn = regenerate_fn
        if source_kind != "reviewed":
            self._review_target = None
        self._update_review_controls()

        if self._diff_mode == "split":
            self._diff_split_btn.set_active(True)
        else:
            self._diff_unified_btn.set_active(True)
        self._diff_layout.caption.set_text("Side by side" if self._diff_mode == "split" else "Unified")
        self._diff_bar.show_all()
        self._diff_layout.set_visible(regenerate_fn is not None)
        self._diff_bar.show()
        self._remote_img_infobar.hide()
        self._replace_row.hide()
        self._source_scrolled.hide()
        self._preview_scrolled.show_all()
        self._preview_scrolled.show()

        result = render_document(
            "",
            file_path=self.current_file,
            theme=self.theme_id,
            allow_remote_images=False,
            custom_css=self.custom_css,
            body_html_override=report.html,
            vim_enabled=self.vim_enabled,
        )
        self._diff_nonce = result.nonce
        base = self._base_uri()
        self._expected_base_uri = base
        self.webview.load_html(result.html, base)
        self._notify_state_changed()

    def show_last_revision_diff(self, mode: str = "unified") -> None:
        if len(self.revisions) < 2:
            self.show_notice(
                "Need at least two revisions to compare.", Gtk.MessageType.INFO
            )
            return
        old_text = self.revisions[-2][1]
        new_text = self.revisions[-1][1]
        rev_new = self.revision_count
        rev_old = max(1, rev_new - 1)

        def _regen(m: str) -> DiffReport:
            return diff_texts(
                old_text,
                new_text,
                old_label=f"Rev {rev_old}",
                new_label=f"Rev {rev_new}",
                mode=m,
            )

        self.show_diff_report(_regen(mode), "revision", mode=mode, regenerate_fn=_regen)

    def hide_diff_overlay(self, *, rerender: bool = True) -> None:
        if not self.diff_active:
            return
        self.diff_active = False
        self._diff_nonce = None
        self._diff_regen_fn = None
        self._review_target = None
        self._update_review_controls()
        self._diff_bar.hide()
        self.set_view_mode(self.view_mode, rerender=False, notify=False)
        if rerender:
            self.render_preview(initial_scroll_ratio=self.scroll_ratio)

    def _on_diff_layout_toggled(self, btn: Gtk.ToggleButton, mode: str) -> None:
        if not btn.get_active() or not self.diff_active:
            return
        if mode == self._diff_mode or self._diff_regen_fn is None:
            return
        self._diff_layout.panel.popdown()
        report = self._diff_regen_fn(mode)
        self.show_diff_report(
            report,
            self._diff_source_kind,
            mode=mode,
            regenerate_fn=self._diff_regen_fn,
        )

    # ------------------------------------------------------------------
    # InfoBar & Clipboard Bar Handlers
    # ------------------------------------------------------------------
    def show_notice(
        self, message: str, msg_type: Gtk.MessageType = Gtk.MessageType.INFO
    ) -> None:
        self._notice_infobar.set_message_type(msg_type)
        self._notice_label.set_text(message)
        self._notice_infobar.show_all()
        self._notice_infobar.show()

    def hide_notice(self) -> None:
        self._notice_infobar.hide()

    def show_next_step(self, text: str) -> None:
        self.next_step = text
        if not hasattr(self, "_next_step_label"):
            self._next_step_label = Gtk.Label(xalign=0, margin=6, selectable=True, wrap=True)
            self._next_step_label.set_no_show_all(True)
            self.pack_start(self._next_step_label, False, False, 0)
            self.reorder_child(self._next_step_label, 0)
        self._next_step_label.set_text(f"Next step: {text}" if text else "")
        self._next_step_label.set_visible(bool(text))

    def show_empty_clipboard_prompt(self) -> None:
        """Focus the editor when the clipboard is empty."""
        if not self.readonly and self.view_mode == "preview":
            self.set_view_mode("edit", rerender=False)
        self._clipboard_status_lbl.set_text("")
        self._keep_markdown.hide()
        self.show_notice(
            "No text could be read from the clipboard. Focus Studio, copy text, and choose Paste to retry.",
            Gtk.MessageType.INFO,
        )

    def load_clipboard_payload(
        self,
        text: str,
        was_html: bool = False,
        *,
        record_history: bool = True,
        mark_dirty: bool = True,
    ) -> None:
        """Populate this Clipboard tab with text and update status/history cleanly."""
        if not text:
            self.show_empty_clipboard_prompt()
            return
        if record_history:
            record_clipboard_history(text, was_html=was_html, share=True)
        self.hide_notice()
        self.allow_remote_images = False
        self._remote_img_banner_dismissed = False
        self._set_buffer_text(text, mark_clean=not mark_dirty)
        self.dirty = bool(mark_dirty)
        self._record_revision(text)
        self._clipboard_was_html = bool(was_html)
        self._clipboard_status_lbl.set_text("From HTML" if was_html else "Plain text")
        self._keep_markdown.set_visible(was_html)
        self.render_preview(initial_scroll_ratio=0.0)
        self._notify_state_changed()

    def _dismiss_conflict(self) -> None:
        self._conflict_infobar.hide()
        if self.diff_active and self._diff_source_kind == "conflict":
            self.hide_diff_overlay()

    def _show_conflict(self, disk: _DiskVersion, *, manual_reload: bool = False) -> None:
        # Keep the version offered to the user stable across further Watch events.
        if self._conflict_infobar.get_visible():
            if self._cancel_reload_btn.get_visible() == manual_reload:
                return
            self._dismiss_conflict()
        self._conflict_digest = disk.digest
        self._conflict_label.set_text(
            "Reloading will discard your unsaved edits."
            if manual_reload else
            "File changed on disk. Save a copy with Ctrl+Shift+S."
        )
        self._keep_edits_btn.set_visible(not manual_reload)
        self._cancel_reload_btn.set_visible(manual_reload)
        self._conflict_infobar.set_show_close_button(not manual_reload)
        self._conflict_infobar.show()

    def _on_conflict_response(self, _bar: Gtk.InfoBar, response_id: int) -> None:
        if response_id not in (1, 2, 3) or not self.current_file:
            self._dismiss_conflict()
            return

        disk = self._read_disk_file(self.current_file)
        if disk is None:
            return
        if response_id == 2:  # Compare the latest disk version with the draft.
            self._conflict_digest = disk.digest
            buf_text = self.get_text()

            def _regen(m: str) -> DiffReport:
                return diff_texts(
                    disk.text, buf_text, old_label="On Disk", new_label="Your Edits", mode=m,
                )

            self.show_diff_report(
                _regen("unified"), "conflict", mode="unified", regenerate_fn=_regen
            )
            return
        if disk.digest != self._conflict_digest:
            self._conflict_digest = disk.digest
            self._conflict_label.set_text("File changed again. Compare the latest version before continuing.")
            if self.diff_active and self._diff_source_kind == "conflict":
                self.hide_diff_overlay()
            return

        self._dismiss_conflict()
        if response_id == 1:  # Discard & reload
            self._apply_disk_text(disk)
        else:  # Allow overwrite on the next save, subject to another version check.
            self._disk_digest = disk.digest
            self.dirty = True
            self.source_buffer.set_modified(True)
            self._notify_state_changed()
            if self._on_status_message:
                self._on_status_message("Kept your edits. Press Ctrl+S to replace the version on disk.")

    def _on_remote_img_response(self, bar: Gtk.InfoBar, response_id: int) -> None:
        bar.hide()
        if self.clipboard_project:
            self._remote_img_banner_dismissed = True
        elif response_id == 1:  # Load Remote Images (this tab)
            self.allow_remote_images = True
            self.render_preview(initial_scroll_ratio=self.scroll_ratio)
        elif response_id == 2:  # Always Allow
            self.allow_remote_images = True
            if self._on_always_allow_remote:
                self._on_always_allow_remote()
            self.render_preview(initial_scroll_ratio=self.scroll_ratio)
        else:
            self._remote_img_banner_dismissed = True

    def paste_from_clipboard(self, prefer_html_convert: bool = True) -> None:
        payload = read_clipboard_smart(prefer_html_convert=prefer_html_convert, record_history=False)
        if not payload.text:
            self.show_empty_clipboard_prompt()
            return
        self.load_clipboard_payload(
            payload.text, payload.was_html, record_history=True, mark_dirty=True
        )

    def _keep_clipboard_markdown(self, _button: Gtk.Button) -> None:
        kept = record_clipboard_history(self.get_text(), was_html=True, explicit=True, share=True)
        if self._on_status_message:
            self._on_status_message(
                "Sent to Clipboard History" if kept else "No Markdown kept. The item may be empty or too large."
            )

    def _on_copy_markdown_clicked(self, _btn: Gtk.Button) -> None:
        ok = write_clipboard_text(self.get_text())
        if self._on_status_message:
            self._on_status_message(
                "Copied Markdown to clipboard"
                if ok
                else "Failed to copy Markdown to clipboard"
            )

    # ------------------------------------------------------------------
    # Inline Search & Replace
    # ------------------------------------------------------------------
    def open_search(self, *, replace: bool = False) -> None:
        self._replace_mode = bool(replace)
        self._search_revealer.set_reveal_child(True)
        if self._replace_mode and self.view_mode != "preview" and not self.readonly:
            self._replace_row.show_all()
            self._replace_row.show()
        else:
            self._replace_row.hide()
        self._search_entry.grab_focus()
        self._search_entry.select_region(0, -1)
        self._run_search_query()

    def close_search(self) -> None:
        self._search_revealer.set_reveal_child(False)
        self._search_match_label.set_text("")
        self._search_match_label.set_tooltip_text(None)
        self._search_match_label.get_accessible().set_name("")
        self._find_controller.search_finish()
        self._search_settings.set_search_text(None)
        if self.view_mode == "edit":
            self.source_view.grab_focus()
        else:
            self.webview.grab_focus()

    def is_search_open(self) -> bool:
        return bool(self._search_revealer.get_reveal_child())

    def _on_search_key_press(self, _widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self.close_search()
            return True
        return False

    def _on_search_changed(self, *_args: object) -> None:
        self._run_search_query()

    def _run_search_query(self) -> None:
        query = self._search_entry.get_text()
        case_sensitive = self._case_btn.get_active()

        self._search_match_label.set_text("")
        self._search_match_label.set_tooltip_text(None)
        self._search_match_label.get_accessible().set_name("")
        if not query:
            self._find_controller.search_finish()
            self._search_settings.set_search_text(None)
            return

        if self.view_mode == "preview" or self.diff_active:
            if self.webview.is_loading():
                return
            opts = WebKit2.FindOptions.WRAP_AROUND
            if not case_sensitive:
                opts |= WebKit2.FindOptions.CASE_INSENSITIVE
            self._find_controller.search(query, opts, _PREVIEW_MATCH_LIMIT)
            self._find_controller.count_matches(query, opts, _PREVIEW_MATCH_LIMIT)
        else:
            self._search_settings.set_case_sensitive(case_sensitive)
            self._search_settings.set_search_text(query)
            self._search_source(forward=True, from_start_of_selection=True)

    def _on_preview_load_changed(
        self, _webview: WebKit2.WebView, event: WebKit2.LoadEvent
    ) -> None:
        if event == WebKit2.LoadEvent.FINISHED:
            self._review_key = None
            self.sync_review_markers()
        if (
            event == WebKit2.LoadEvent.FINISHED
            and self.is_search_open()
            and (self.view_mode == "preview" or self.diff_active)
        ):
            self._run_search_query()

    def search_next(self) -> None:
        query = self._search_entry.get_text()
        if not query:
            return
        if self.view_mode == "preview" or self.diff_active:
            self._find_controller.search_next()
        else:
            self._search_source(forward=True, from_start_of_selection=False)

    def search_prev(self) -> None:
        query = self._search_entry.get_text()
        if not query:
            return
        if self.view_mode == "preview" or self.diff_active:
            self._find_controller.search_previous()
        else:
            self._search_source(forward=False, from_start_of_selection=False)

    def _search_source(
        self, *, forward: bool, from_start_of_selection: bool
    ) -> bool:
        buf = self.source_buffer
        bounds = buf.get_selection_bounds()
        if bounds:
            start_it = bounds[0] if (from_start_of_selection or not forward) else bounds[1]
        else:
            start_it = buf.get_iter_at_mark(buf.get_insert())

        res = (
            self._search_context.forward(start_it)
            if forward
            else self._search_context.backward(start_it)
        )
        found = bool(res[0])
        if found:
            match_start, match_end = res[1], res[2]
            buf.select_range(match_start, match_end)
            self.source_view.scroll_to_iter(match_start, 0.15, False, 0.0, 0.5)
        return found

    def replace_current(self) -> None:
        if self.readonly or self.view_mode == "preview":
            return
        bounds = self.source_buffer.get_selection_bounds()
        if not bounds:
            if not self._search_source(forward=True, from_start_of_selection=True):
                return
            bounds = self.source_buffer.get_selection_bounds()
        if not bounds:
            return
        replacement = self._replace_entry.get_text()
        try:
            self._search_context.replace(bounds[0], bounds[1], replacement, -1)
        except Exception as exc:
            print(f"[markveil] replace_current failed: {exc}", file=sys.stderr)
        self.search_next()

    def replace_all(self) -> None:
        if self.readonly or self.view_mode == "preview":
            return
        replacement = self._replace_entry.get_text()
        try:
            self._search_context.replace_all(replacement, -1)
        except Exception as exc:
            print(f"[markveil] replace_all failed: {exc}", file=sys.stderr)

    def _on_webkit_counted_matches(
        self, _controller: WebKit2.FindController, count: int
    ) -> None:
        if (
            self.is_search_open()
            and self._search_entry.get_text()
            and (self.view_mode == "preview" or self.diff_active)
        ):
            self._set_search_match_count(count, limit=_PREVIEW_MATCH_LIMIT)

    def _on_source_search_count_changed(
        self, ctx: GtkSource.SearchContext, _pspec: object
    ) -> None:
        if self.view_mode == "preview" or self.diff_active or not self.is_search_open():
            return
        count = ctx.get_occurrences_count()
        if count >= 0:
            self._set_search_match_count(count)

    def _set_search_match_count(self, count: int, *, limit: int | None = None) -> None:
        value = f"{limit:,}+" if limit is not None and count > limit else f"{count:,}"
        if count == 0:
            description = "No matches"
        elif count == 1:
            description = "1 match"
        else:
            description = f"{value} matches"
        self._search_match_label.set_text(value)
        self._search_match_label.set_tooltip_text(description)
        self._search_match_label.get_accessible().set_name(description)

    # ------------------------------------------------------------------
    # Print & Cleanup
    # ------------------------------------------------------------------
    def print_document(self, parent_window: Gtk.Window | None = None) -> None:
        op = WebKit2.PrintOperation.new(self.webview)
        op.run_dialog(parent_window)

    def get_file_kind(self) -> str:
        if self.last_render_result is not None:
            return self.last_render_result.file_kind
        return detect_file_kind(self.current_file)

    def _notify_state_changed(self) -> None:
        if not self._cleaned_up and self._on_state_changed:
            self._on_state_changed(self)

    def cleanup(self) -> None:
        """Release the document's monitors, callbacks and preview before destruction."""
        if self._cleaned_up:
            return
        self._cleaned_up = True
        self._reset_revision_history()
        if self.note_binding:
            self.note_binding.close()
        self._stop_file_monitor()
        if self._preview_update_id:
            GLib.source_remove(self._preview_update_id)
            self._preview_update_id = 0

        # Popovers live outside the tab's widget tree. Their actions and the
        # non-widget editor objects otherwise retain bound methods on this tab.
        for button in (self._watch_menu, self._diff_layout, self._clip_history_btn):
            popover = button.get_popover()
            if popover is not None:
                popover.destroy()
        self.source_buffer.disconnect_by_func(self._on_buffer_changed)
        self.source_buffer.disconnect_by_func(self._on_cursor_moved)
        self._search_context.disconnect_by_func(self._on_source_search_count_changed)

        # Release WebKit now, even if a pending GTK event still owns the tab.
        self.webview.destroy()
        self.webview = self._find_controller = self._ucm = None
