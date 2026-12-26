"""Welcome view and modal/utility dialogs for Markveil."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from stat import S_ISREG
from typing import Callable
from urllib.parse import urlparse

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")

from gi.repository import Gdk, GLib, Gtk, Pango, WebKit2  # noqa: E402

from mdviewer.artwork import DocumentGlyph, Horizon  # noqa: E402
from mdviewer.agent_cli import (  # noqa: E402
    PROMPT_PRESETS,
    SUPPORTED_AGENT_IDS,
    SUPPORTED_AGENT_LABELS,
    AgentTaskHandle,
    detect_installed_agents,
    run_agent_async,
)
from mdviewer.clipboard import (  # noqa: E402
    get_clipboard_history, show_clipboard_history, write_clipboard_text,
)
from mdviewer.config import AppConfig  # noqa: E402
from mdviewer.controls import ActionMenu, attach_menu, fit_dialog_width, icon_button, register_icons, search_field, text_scale  # noqa: E402
from mdviewer.appearance import ThemeMenu  # noqa: E402
from mdviewer.env_browser import AgenticEnvBrowser  # noqa: E402
from mdviewer.typography import preview_fonts  # noqa: E402
from mdviewer.gtk_styles import get_webview_bg_rgba, install_note_header  # noqa: E402
from mdviewer.markdown_engine import render_document  # noqa: E402


def _dialog_layout(dialog: Gtk.Dialog, width: int, height: int) -> None:
    """Fit the initial size to the owner and keep actions outside the scrolling form."""
    register_icons()
    dialog.get_style_context().add_class("markveil-window")
    dialog.get_style_context().add_class("studio-dialog")
    parent = dialog.get_transient_for()
    if parent is not None and parent.get_mapped():
        width = min(width, max(340, parent.get_size()[0] - 24))
        height = min(height, max(300, parent.get_size()[1] - 76))
    dialog.set_default_size(width, height)
    install_note_header(dialog)


def _field_label(text: str, style: str = "") -> Gtk.Label:
    label = Gtk.Label(label=text, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
    if style:
        label.get_style_context().add_class(style)
    return label


def clipboard_history_button(
    tooltip: str,
    on_open: Callable[[str, bool], None] | None,
    *,
    label_limit: int,
    allow_clear: bool = False,
) -> Gtk.MenuButton:
    button = Gtk.MenuButton(label="History ▾", tooltip_text=tooltip)
    popover = Gtk.Popover.new(button)
    popover.get_style_context().add_class("markveil-popover")
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin=4)
    scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                propagate_natural_height=True)
    scroll.add(box)
    popover.add(scroll)
    scroll.show_all()

    def open_entry(_button: Gtk.ModelButton, text: str, was_html: bool) -> None:
        popover.popdown()
        if on_open:
            on_open(text, was_html)

    def clear_history(_button: Gtk.ModelButton) -> None:
        popover.popdown()
        get_clipboard_history().clear()

    def refresh(_popover: Gtk.Popover) -> None:
        for child in box.get_children():
            box.remove(child)
        window = button.get_toplevel()
        box.set_size_request(max(210, min(408, window.get_allocated_width() - 66)), -1)
        scroll.set_max_content_height(max(120, min(400, window.get_allocated_height() - 170)))
        scroll.get_vadjustment().set_value(0)

        from mdviewer.history import load_preferences

        picker = Gtk.ModelButton()
        picker.set_label("Open Clipboard History…")
        picker.get_child().set_line_wrap(True)
        picker.get_child().set_xalign(0)
        picker.connect("clicked", lambda _button: (popover.popdown(), show_clipboard_history()))
        box.pack_start(picker, False, False, 0)
        if load_preferences().enabled:
            box.show_all()
            return

        entries = get_clipboard_history().entries()
        if entries:
            for entry in entries[:10]:
                first_line = next(
                    (line.strip() for line in entry.text[:label_limit * 4].splitlines() if line.strip()),
                    "(empty)",
                )
                if len(first_line) > label_limit:
                    first_line = first_line[:label_limit - 3] + "…"
                was_html = entry.source.lower() == "html"
                tag = "HTML → MD" if was_html else "Text"
                item = Gtk.ModelButton()
                item.set_label(f"[{tag}] {first_line}")
                item.get_child().set_ellipsize(Pango.EllipsizeMode.END)
                item.get_child().set_xalign(0)
                item.connect("clicked", open_entry, entry.text, was_html)
                box.pack_start(item, False, False, 0)

            if allow_clear:
                separator = Gtk.Separator(
                    orientation=Gtk.Orientation.HORIZONTAL, margin_top=3, margin_bottom=3
                )
                clear = Gtk.ModelButton()
                clear.set_label("Clear History")
                clear.get_child().set_xalign(0)
                clear.connect("clicked", clear_history)
                box.pack_start(separator, False, False, 0)
                box.pack_start(clear, False, False, 0)
        else:
            label = Gtk.Label(
                label="No clipboard captures yet.",
                wrap=True,
                xalign=0.0,
                margin_start=6,
                margin_end=6,
                margin_top=4,
                margin_bottom=4,
            )
            label.get_style_context().add_class("muted-label")
            box.pack_start(label, False, False, 0)

        box.show_all()

    popover.connect("show", refresh)
    attach_menu(button, popover)
    return button


def prompt_discard_changes(
    parent: Gtk.Window | None,
    message: str,
    detail: str,
    action_label: str | None = None,
) -> int:
    dialog = Gtk.MessageDialog(
        transient_for=parent,
        modal=True,
        message_type=Gtk.MessageType.WARNING,
        buttons=Gtk.ButtonsType.NONE,
        text=message,
    )
    dialog.get_style_context().add_class("markveil-window")
    dialog.format_secondary_text(detail)
    dialog.add_button("Discard", Gtk.ResponseType.NO).get_style_context().add_class("destructive-action")
    dialog.add_button("_Cancel", Gtk.ResponseType.CANCEL)
    if action_label is None:
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
    else:
        action_button = dialog.add_button(action_label, Gtk.ResponseType.YES)
        action_button.get_style_context().add_class("suggested-action")
        dialog.set_default_response(Gtk.ResponseType.YES)
    fit_dialog_width(dialog)
    try:
        return dialog.run()
    finally:
        dialog.destroy()


# ---------------------------------------------------------------------------
# WelcomeView (empty / home state)
# ---------------------------------------------------------------------------
class _WelcomeColumn(Gtk.Box):
    """Center the launch controls at a readable width and shrink with the window."""

    def do_get_preferred_width(self) -> tuple[int, int]:
        return 246, 902

    def do_get_preferred_width_for_height(self, _height):
        return self.do_get_preferred_width()


class WelcomeView(Gtk.ScrolledWindow):
    """Open a document or resume work from the welcome view."""

    def __init__(
        self,
        *,
        recent_files: list[str] | None = None,
        pinned_files: list[str] | None = None,
        on_pin: Callable[[str, bool], None] | None = None,
        theme: str = "folio",
        on_quick_note: Callable[[], None] | None = None,
        on_open_file: Callable[[], None] | None = None,
        on_find_notes: Callable[[], None] | None = None,
        on_open_inbox: Callable[[], None] | None = None,
        on_resume_work: Callable[[], None] | None = None,
        on_new_document: Callable[[], None] | None = None,
        on_open_clipboard: Callable[[], None] | None = None,
        on_open_clipboard_entry: Callable[[str, bool], None] | None = None,
        on_open_recent: Callable[[str], None] | None = None,
        project_root: str | Path | None = None,
    ) -> None:
        super().__init__()
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.get_style_context().add_class("preview-scrolled")

        register_icons()
        self._on_open_recent = on_open_recent
        self._on_pin = on_pin
        self._outer = outer = _WelcomeColumn(
            orientation=Gtk.Orientation.VERTICAL, spacing=26, halign=Gtk.Align.CENTER,
            valign=Gtk.Align.START, margin_start=28, margin_end=28, margin_top=64, margin_bottom=24,
        )
        outer.get_style_context().add_class("dashboard")
        self.horizon = Horizon(theme)
        self._cover = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=19)
        self._cover.set_halign(Gtk.Align.START)
        self._cover.set_valign(Gtk.Align.CENTER)
        self.horizon.pack_start(self._cover, True, True, 0)
        outer.add(self.horizon)
        self._title = Gtk.Label(label="Documents", xalign=0)
        self._title.get_style_context().add_class("welcome-title")
        self._cover.add(self._title)
        self._start = Gtk.Box(spacing=10)
        self._start.get_style_context().add_class("start-actions")
        self._cover.add(self._start)
        self._layout = Gtk.Box(spacing=44)
        outer.pack_start(self._layout, True, True, 0)
        self._commands = commands = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        tools = Gtk.Label(label="Shortcuts", xalign=0)
        tools.get_style_context().add_class("library-heading")
        commands.add(tools)
        self._shortcut_hints: list[Gtk.Label] = []

        def launch_button(title, icon, callback, shortcut="", *, start=False, primary=False):
            group = Gtk.Box(spacing=2)
            button = Gtk.Button()
            button.get_style_context().add_class("launch-command")
            if primary:
                button.get_style_context().add_class("suggested-action")
            button.get_accessible().set_name(title)
            button.set_tooltip_text(f"{title} ({shortcut})" if shortcut else title)
            content = Gtk.Box(spacing=10)
            glyph = Gtk.Image.new_from_icon_name(f"markveil-{icon}-symbolic", Gtk.IconSize.MENU)
            glyph.set_pixel_size(17 if start else 18)
            content.add(glyph)
            label = Gtk.Label(label=title, xalign=0)
            content.pack_start(label, True, True, 0)
            if shortcut:
                hint = Gtk.Label(label=shortcut.replace("+", " "), valign=Gtk.Align.CENTER)
                hint.get_style_context().add_class("shortcut-hint")
                hint.set_no_show_all(True)
                self._shortcut_hints.append(hint)
                content.pack_end(hint, False, False, 0)
            button.add(content)
            if callback:
                button.connect("clicked", lambda _b: callback())
            group.pack_start(button, True, True, 0)
            (self._start if start else commands).add(group)
            return group

        launch_button("Open file…", "folder", on_open_file, "Ctrl+O", start=True, primary=True)
        launch_button("New document", "note", on_new_document, "Ctrl+N", start=True)
        launch_button("Resume work…", "history", on_resume_work)
        if on_quick_note:
            launch_button("Quick Note", "note", on_quick_note)
        launch_button("Find Notes", "search", on_find_notes, "Ctrl+Shift+F")
        launch_button("Inbox", "inbox", on_open_inbox)
        clipboard_row = launch_button("Open clipboard", "clipboard", on_open_clipboard, "Ctrl+Shift+V")
        self._clip_history_btn = clipboard_history_button(
            "Recent clipboard captures", on_open_clipboard_entry, label_limit=48
        )
        self._clip_history_btn.get_style_context().add_class("launch-history")
        self._clip_history_btn.set_label("")
        self._clip_history_btn.set_image(
            Gtk.Image.new_from_icon_name("markveil-history-symbolic", Gtk.IconSize.MENU)
        )
        self._clip_history_btn.set_always_show_image(True)
        self._clip_history_btn.get_accessible().set_name("Clipboard history")
        clipboard_row.pack_end(self._clip_history_btn, False, False, 0)

        browse = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._library = library = Gtk.Stack(vhomogeneous=False, hhomogeneous=False)
        library.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        library.set_transition_duration(125)
        switcher = Gtk.StackSwitcher(stack=library)
        switcher.get_style_context().add_class("library-tabs")
        browse.add(switcher)
        browse.pack_start(library, True, True, 0)
        self._layout.pack_start(browse, True, True, 0)
        self._layout.pack_end(commands, False, False, 0)

        self._recent_list = Gtk.ListBox()
        self._recent_list.get_style_context().add_class("welcome-recent")
        self._recent_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self._recent_list.set_activate_on_single_click(True)
        self._recent_list.connect("row-activated", self._handle_recent_activated)
        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        empty.get_style_context().add_class("empty-library")
        empty.add(Gtk.Image.new_from_icon_name("markveil-folder-symbolic", Gtk.IconSize.DND))
        empty.add(Gtk.Label(label="Drop a file here to open it"))
        hint = Gtk.Label(label="Files you open will appear here.")
        hint.get_style_context().add_class("muted-label")
        empty.add(hint)
        self._recent_list.set_placeholder(empty)
        empty.show_all()
        library.add_titled(self._recent_list, "recent", "Recent files")

        self.env_browser = AgenticEnvBrowser(on_open_recent, project_root=project_root)
        self.env_browser.get_style_context().add_class("welcome-env")
        library.add_titled(self.env_browser, "agents", "Agent environments")
        library.show_all()

        self.add(outer)
        self._short_titles = False
        self._recent_dates = []
        self.set_recent_files(recent_files or [], pinned_files or [])

    def do_size_allocate(self, allocation) -> None:
        scale = text_scale(self)
        width = allocation.width
        compact = width < 728 + 390 * (scale - 1)
        tight = width / scale < 455
        if tight != self._short_titles:
            self._short_titles = tight
            self._library.child_set_property(self._recent_list, "title", "Recent" if tight else "Recent files")
            self._library.child_set_property(self.env_browser, "title", "Agent files" if tight else "Agent environments")
        self._layout.set_orientation(Gtk.Orientation.VERTICAL if compact else Gtk.Orientation.HORIZONTAL)
        self._layout.set_spacing(20 if compact else 44)
        self._outer.set_margin_top(18 if compact else max(26, min(88, (allocation.height - 468) // 4)))
        self._outer.set_margin_start(16 if tight else 32)
        self._outer.set_margin_end(16 if tight else 32)
        self._outer.set_spacing(17 if compact else 28)
        self._commands.set_size_request(-1 if compact else 264, -1)
        self._start.set_orientation(
            Gtk.Orientation.VERTICAL if width / scale < 366 else Gtk.Orientation.HORIZONTAL
        )
        self._cover.set_margin_top(16 if tight else 28)
        self._cover.set_margin_bottom(18 if tight else 30)
        self._cover.set_margin_start(16 if tight else 30)
        self._cover.set_spacing(10 if tight else 20)
        self.horizon.set_size_request(-1, 120 if tight else 176)
        context = self._outer.get_style_context()
        if tight:
            context.add_class("compact")
        else:
            context.remove_class("compact")
        for hint in self._shortcut_hints:
            hint.set_visible(width / scale >= 546)
        for date in self._recent_dates:
            date.set_visible(width / scale >= 540)
        Gtk.ScrolledWindow.do_size_allocate(self, allocation)

    def set_recent_files(self, paths: list[str], pinned: list[str] | None = None) -> None:
        pinned = pinned or []
        pins = set(pinned)
        focus = None
        for row in self._recent_list.get_children():
            if row.pin and row.pin.is_focus():
                focus = row.file_path
            row.destroy()
        self._recent_dates.clear()
        today = datetime.now().date()
        unpinned = 0
        for file_path in dict.fromkeys([*pinned, *paths]):
            path = Path(file_path)
            is_pinned = file_path in pins
            if not is_pinned and unpinned >= 8:
                break
            try:
                info = path.stat()
                available = S_ISREG(info.st_mode)
            except (OSError, ValueError):
                available = False
            if not available and not is_pinned:
                continue
            if not is_pinned:
                unpinned += 1
            row = Gtk.ListBoxRow(activatable=available)
            row.file_path = file_path
            row.pin = None
            row.set_tooltip_text(file_path)
            row.get_accessible().set_name(path.name)
            row.get_accessible().set_description(file_path)
            content = Gtk.Box(spacing=12)
            content.pack_start(DocumentGlyph(file_path, large=True), False, False, 0)
            labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER)
            content.pack_start(labels, True, True, 0)
            name = Gtk.Label(label=path.name, xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
            name.get_style_context().add_class("recent-name")
            labels.add(name)
            folder = path.parent
            if folder.is_relative_to(Path.home()):
                folder = Path("~") / folder.relative_to(Path.home())
            location = str(folder) if available else f"Unavailable · {folder}"
            parent = Gtk.Label(label=location, xalign=0, ellipsize=(Pango.EllipsizeMode.START if available
                                                                  else Pango.EllipsizeMode.END))
            parent.get_style_context().add_class("muted-label" if available else "missing-file")
            labels.add(parent)
            if available:
                try:
                    changed = datetime.fromtimestamp(info.st_mtime)
                except (ValueError, OverflowError, OSError):
                    changed = None
                if changed:
                    days = (today - changed.date()).days
                    date = {0: "Today", 1: "Yesterday"}.get(days, changed.strftime(
                        "%b %-d" if changed.year == today.year else "%b %-d, %Y"))
                    modified = Gtk.Label(label=date, xalign=1)
                    modified.set_tooltip_text(changed.strftime("Modified %b %-d, %Y at %H:%M"))
                    modified.get_style_context().add_class("recent-date")
                    modified.set_no_show_all(True)
                    self._recent_dates.append(modified)
                    content.add(modified)
            if self._on_pin:
                title = f"Unpin {path.name}" if is_pinned else f"Pin {path.name} to Home"
                icon = "markveil-pinned-symbolic" if is_pinned else "markveil-pin-symbolic"
                row.pin = icon_button(icon, title)
                row.pin.get_style_context().add_class("pinned" if is_pinned else "pin-file")
                row.pin.set_valign(Gtk.Align.CENTER)
                row.pin.connect("clicked", lambda _, p=file_path, value=not is_pinned: self._on_pin(p, value))
                content.add(row.pin)
            row.add(content)
            self._recent_list.add(row)
        self._recent_list.show_all()
        if focus:
            rows = self._recent_list.get_children()
            if rows:
                next((r for r in rows if r.file_path == focus), rows[0]).pin.grab_focus()

    def _handle_recent_activated(
        self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow | None
    ) -> None:
        if row is None:
            return
        file_path = getattr(row, "file_path", None)
        if file_path and self._on_open_recent:
            self._on_open_recent(file_path)


# ---------------------------------------------------------------------------
# AskAgentDialog
# ---------------------------------------------------------------------------
class AskAgentDialog(Gtk.Dialog):
    """Query a local coding agent CLI about the active document."""

    def __init__(
        self,
        parent: Gtk.Window | None,
        *,
        document_text: str,
        file_path: str | None,
        theme_id: str,
        preferred_agent: str = "auto",
        on_open_in_tab: Callable[[str, str], None] | None = None,
        on_agent_selected: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(
            title="Ask Local Agent",
            transient_for=parent,
            modal=False,
        )
        _dialog_layout(self, 700, 590)
        self.set_destroy_with_parent(True)
        self.get_style_context().add_class("agent-dialog")
        self._document_text = document_text
        self._file_path = file_path
        self._theme_id = theme_id
        self._on_open_in_tab = on_open_in_tab
        self._on_agent_selected = on_agent_selected
        self._active_handle: AgentTaskHandle | None = None
        self._last_answer: str = ""
        self._destroyed = False

        self.connect("destroy", self._on_destroy)

        content = self.get_content_area()
        self._backends = list(detect_installed_agents())
        self._answer_source = ""
        self._generation = 0
        self._split = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, wide_handle=True)
        self._split.get_style_context().add_class("editor-divider")
        self._split.get_accessible().set_name("Question and answer")
        content.pack_start(self._split, True, True, 0)

        prompt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9,
                         margin_start=18, margin_end=18, margin_top=12, margin_bottom=8)
        self._split.pack1(prompt, False, False)
        top = Gtk.Box(spacing=10)
        filename = Path(file_path).name if file_path else "Current document"
        name = Gtk.Label(label=filename, xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
        name.get_style_context().add_class("form-title")
        name.set_tooltip_text(file_path or filename)
        top.pack_start(name, True, True, 0)
        self._backend_combo = Gtk.ComboBoxText()
        self._backend_combo.get_accessible().set_name("Local agent")
        for backend in self._backends:
            self._backend_combo.append(backend.id, f"{backend.name} ({backend.id})")
        if self._backends:
            if not self._backend_combo.set_active_id(preferred_agent):
                self._backend_combo.set_active(0)
            self._backend_combo.connect("changed", self._on_backend_changed)
        else:
            self._backend_combo.append("none", "No agent found")
            self._backend_combo.set_active(0)
            self._backend_combo.set_sensitive(False)
        top.add(self._backend_combo)
        prompt.add(top)

        self._question_entry = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=11, right_margin=11,
            top_margin=9, bottom_margin=9, accepts_tab=False,
        )
        self._question_entry.set_sensitive(bool(self._backends))
        self._question_entry.get_accessible().set_name("Question about the document")
        self._question_entry.set_tooltip_text("Enter to ask · Shift+Enter for a new line")
        self._question_entry.connect("key-press-event", self._question_key)
        scroll = Gtk.ScrolledWindow(min_content_height=54)
        scroll.get_style_context().add_class("text-field")
        scroll.add(self._question_entry)
        overlay = Gtk.Overlay()
        overlay.add(scroll)
        placeholder = _field_label("Ask about this document…" if self._backends else "No local agent available",
                                   "muted-label")
        placeholder.set_no_show_all(True)
        placeholder.set_valign(Gtk.Align.START)
        placeholder.set_margin_start(15)
        placeholder.set_margin_top(13)
        overlay.add_overlay(placeholder)
        overlay.set_overlay_pass_through(placeholder, True)
        placeholder.show()
        self._question_entry.get_buffer().connect(
            "changed", lambda buf: placeholder.set_visible(buf.get_char_count() == 0)
        )
        prompt.pack_start(overlay, True, True, 0)
        actions = Gtk.Box(spacing=6)
        presets = ActionMenu("Prompt presets", label="Presets")
        presets.set_sensitive(bool(self._backends))
        for label, question in PROMPT_PRESETS.values():
            button = presets.action(label, lambda value=question: self._on_preset_clicked(value))
            button.set_tooltip_text(question)
        actions.add(presets)
        self._spinner = Gtk.Spinner()
        actions.add(self._spinner)
        self._status_lbl = Gtk.Label(label="Ready" if self._backends else "", xalign=0,
                                     ellipsize=Pango.EllipsizeMode.END)
        self._status_lbl.get_style_context().add_class("muted-label")
        actions.pack_start(self._status_lbl, True, True, 0)
        self._ask_btn = Gtk.Button(label="Ask")
        self._ask_btn.set_tooltip_text("Ask the selected agent (Enter)")
        self._ask_btn.get_style_context().add_class("suggested-action")
        self._ask_btn.set_sensitive(bool(self._backends))
        self._ask_btn.connect("clicked", lambda _b: self._run_query())
        actions.add(self._ask_btn)
        self._cancel_btn = Gtk.Button(label="Cancel")
        self._cancel_btn.set_no_show_all(True)
        self._cancel_btn.connect("clicked", lambda _b: self._cancel_active())
        actions.add(self._cancel_btn)
        prompt.add(actions)
        self._split.set_position(198)

        # Hardened WebKit2 answer preview
        self._webview = WebKit2.WebView()
        self._webview.get_user_content_manager().add_style_sheet(preview_fonts())
        settings = self._webview.get_settings()
        settings.set_enable_javascript(True)
        settings.set_allow_universal_access_from_file_urls(False)
        settings.set_allow_file_access_from_file_urls(True)
        settings.set_enable_page_cache(False)

        rgba = Gdk.RGBA(*get_webview_bg_rgba(theme_id))
        self._webview.set_background_color(rgba)
        self._webview.connect("decide-policy", self._on_decide_policy)

        scrolled = Gtk.ScrolledWindow()
        scrolled.get_style_context().add_class("preview-scrolled")
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_shadow_type(Gtk.ShadowType.NONE)
        scrolled.set_min_content_height(90)
        scrolled.add(self._webview)
        self._split.pack2(scrolled, True, False)

        bottom = Gtk.Box(spacing=4)
        bottom.get_style_context().add_class("dialog-footer")
        self._copy_btn = Gtk.Button(label="Copy", tooltip_text="Copy answer")
        self._copy_btn.get_accessible().set_name("Copy answer")
        self._copy_btn.set_sensitive(False)
        self._copy_btn.connect("clicked", self._on_copy_answer)
        bottom.add(self._copy_btn)
        self._new_tab_btn = Gtk.Button(label="Open in new tab")
        self._new_tab_btn.set_sensitive(False)
        self._new_tab_btn.connect("clicked", self._on_open_new_tab)
        bottom.add(self._new_tab_btn)
        close = Gtk.Button(label="Close")
        close.connect("clicked", lambda _b: self.destroy())
        bottom.pack_end(close, False, False, 0)
        content.add(bottom)

        supported_md = ", ".join(f"`{a}`" for a in SUPPORTED_AGENT_IDS)
        self._render_markdown(
            "### Ask about this document\n\nChoose a preset or write a question. "
            "Press **Enter** to ask or **Shift+Enter** for a new line."
            if self._backends else
            f"### No local agent found\n\nInstall one of {supported_md} and reopen this window."
        )
        self.show_all()
        self._question_entry.grab_focus()

    def apply_theme(self, theme_id: str) -> None:
        if theme_id != self._theme_id:
            self._theme_id = theme_id
            self._webview.set_background_color(Gdk.RGBA(*get_webview_bg_rgba(theme_id)))
            self._render_markdown(self._answer_source)

    def _question_key(self, _widget, event) -> bool:
        if event.keyval not in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            return False
        if event.state & Gdk.ModifierType.SHIFT_MASK:
            return False
        self._run_query()
        return True

    def _on_backend_changed(self, combo: Gtk.ComboBoxText) -> None:
        backend_id = combo.get_active_id()
        if backend_id and backend_id != "none" and self._on_agent_selected:
            self._on_agent_selected(backend_id)

    def _render_markdown(self, md_text: str) -> None:
        self._answer_source = md_text
        result = render_document(
            md_text,
            file_path="agent-response.md",
            theme=self._theme_id,
            allow_remote_images=False,
            vim_enabled=False,
        )
        self._webview.load_html(result.html, "about:blank")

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
        if nav_type == WebKit2.NavigationType.OTHER and (
            not uri or uri == "about:blank"
        ):
            decision.use()
            return True
        parsed = urlparse(uri)
        if parsed.scheme in ("http", "https", "mailto"):
            decision.ignore()
            try:
                Gtk.show_uri_on_window(self, uri, Gdk.CURRENT_TIME)
            except Exception:
                pass
            return True
        decision.ignore()
        return True

    def _on_preset_clicked(self, prompt_text: str) -> None:
        self._question_entry.get_buffer().set_text(prompt_text)
        self._run_query()

    def _run_query(self) -> None:
        backend_id = self._backend_combo.get_active_id()
        if not backend_id or backend_id == "none":
            return
        if self._on_agent_selected:
            self._on_agent_selected(backend_id)
        buf = self._question_entry.get_buffer()
        question = buf.get_text(*buf.get_bounds(), True).strip()
        if not question:
            question = PROMPT_PRESETS["summarize"][1]
            buf.set_text(question)

        self._cancel_active()
        self._generation += 1
        generation = self._generation
        self._set_running(True, f"Running {backend_id}…")

        def _dispatch(fn: Callable[[], None]) -> None:
            def _idle() -> bool:
                if not self._destroyed and generation == self._generation:
                    fn()
                return False

            GLib.idle_add(_idle)

        self._active_handle = run_agent_async(
            backend_id=backend_id,
            document_text=self._document_text,
            file_path=self._file_path,
            question=question,
            on_done=self._handle_done,
            on_error=self._handle_error,
            timeout_sec=90,
            dispatch=_dispatch,
        )

    def _set_running(self, running: bool, status: str) -> None:
        self._status_lbl.set_text(status)
        self._ask_btn.set_sensitive((not running) and bool(self._backends))
        self._ask_btn.set_visible(not running)
        self._cancel_btn.set_visible(running)
        self._status_lbl.set_tooltip_text(status)
        if running:
            self._spinner.start()
        else:
            self._spinner.stop()

    def _handle_done(self, output: str) -> None:
        self._active_handle = None
        self._last_answer = output or "_Agent returned an empty response._"
        self._set_running(False, "Done")
        self._copy_btn.set_sensitive(bool(output))
        self._new_tab_btn.set_sensitive(bool(output) and self._on_open_in_tab is not None)
        self._render_markdown(self._last_answer)

    def _handle_error(self, message: str) -> None:
        self._active_handle = None
        self._set_running(False, "Error")
        self._last_answer = ""
        self._copy_btn.set_sensitive(False)
        self._new_tab_btn.set_sensitive(False)
        self._render_markdown(f"> [!CAUTION]\n> **Agent Error**\n>\n> {message}")

    def _cancel_active(self) -> None:
        if self._active_handle is not None:
            self._generation += 1
            self._active_handle.cancel()
            self._active_handle = None
            self._set_running(False, "Cancelled")

    def _on_copy_answer(self, _btn: Gtk.Button) -> None:
        if self._last_answer:
            ok = write_clipboard_text(self._last_answer)
            self._status_lbl.set_text(
                "Copied answer to clipboard"
                if ok
                else "Failed to copy answer to clipboard"
            )

    def _on_open_new_tab(self, _btn: Gtk.Button) -> None:
        if self._last_answer and self._on_open_in_tab:
            stem = Path(self._file_path).stem if self._file_path else "document"
            self._on_open_in_tab(f"{stem}-agent.md", self._last_answer)

    def _on_destroy(self, _widget: Gtk.Widget) -> None:
        self._destroyed = True
        if self._active_handle is not None:
            self._generation += 1
            self._active_handle.cancel()
            self._active_handle = None


# ---------------------------------------------------------------------------
# DiffPickerDialog
# ---------------------------------------------------------------------------
class DiffPickerDialog(Gtk.Dialog):
    """Choose a comparison and layout. Prefer an explicit review checkpoint."""

    def __init__(
        self,
        parent: Gtk.Window | None,
        *,
        has_revisions: bool,
        current_file: str | None,
        reviewed_label: str | None = None,
    ) -> None:
        super().__init__(
            title="Compare / Visual Diff",
            transient_for=parent,
            modal=True,
        )
        _dialog_layout(self, 470, 440)
        self.add_buttons(
            "_Cancel",
            Gtk.ResponseType.CANCEL,
            "Show Diff",
            Gtk.ResponseType.ACCEPT,
        )
        self.set_default_response(Gtk.ResponseType.ACCEPT)
        self.get_widget_for_response(Gtk.ResponseType.ACCEPT).get_style_context().add_class("suggested-action")
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.get_content_area().pack_start(scroll, True, True, 0)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=18)
        scroll.add(content)
        content.add(_field_label("Compare against", "form-title"))

        hint = "Mark a revision first" if current_file else "Open a file first"
        self._radio_reviewed = Gtk.RadioButton.new_with_label_from_widget(
            None, f"Since reviewed  ·  {reviewed_label or hint}"
        )
        self._radio_reviewed.set_sensitive(reviewed_label is not None)
        content.pack_start(self._radio_reviewed, False, False, 0)

        self._radio_rev = Gtk.RadioButton.new_with_label_from_widget(
            self._radio_reviewed, "Last watched revision"
        )
        self._radio_rev.set_sensitive(has_revisions)
        content.pack_start(self._radio_rev, False, False, 0)

        self._radio_git = Gtk.RadioButton.new_with_label_from_widget(
            self._radio_rev, "Current file in Git HEAD"
        )
        self._radio_git.set_sensitive(bool(current_file))
        content.pack_start(self._radio_git, False, False, 0)

        self._radio_files = Gtk.RadioButton.new_with_label_from_widget(
            self._radio_rev, "Two files"
        )
        content.pack_start(self._radio_files, False, False, 0)

        if reviewed_label is not None:
            self._radio_reviewed.set_active(True)
        elif has_revisions:
            self._radio_rev.set_active(True)
        elif current_file:
            self._radio_git.set_active(True)
        else:
            self._radio_files.set_active(True)

        self._files_grid = Gtk.Grid(column_spacing=8, row_spacing=6)
        self._files_grid.set_margin_start(22)

        lbl_a = Gtk.Label(label="Before")
        lbl_a.set_xalign(0.0)
        self._chooser_a = Gtk.FileChooserButton(
            title="Select Base File (Before)",
            action=Gtk.FileChooserAction.OPEN,
        )
        self._chooser_a.set_hexpand(True)

        lbl_b = Gtk.Label(label="After")
        lbl_b.set_xalign(0.0)
        self._chooser_b = Gtk.FileChooserButton(
            title="Select Target File (After)",
            action=Gtk.FileChooserAction.OPEN,
        )
        self._chooser_b.set_hexpand(True)
        if current_file and Path(current_file).is_file():
            self._chooser_b.set_filename(current_file)

        self._files_grid.attach(lbl_a, 0, 0, 1, 1)
        self._files_grid.attach(self._chooser_a, 1, 0, 1, 1)
        self._files_grid.attach(lbl_b, 0, 1, 1, 1)
        self._files_grid.attach(self._chooser_b, 1, 1, 1, 1)
        content.pack_start(self._files_grid, False, False, 0)

        # Layout mode
        mode_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        content.add(Gtk.Separator(margin_top=8, margin_bottom=6))
        mode_lbl = Gtk.Label(label="Layout")
        mode_lbl.get_style_context().add_class("muted-label")
        mode_row.pack_start(mode_lbl, False, False, 0)

        self._mode_combo = Gtk.ComboBoxText()
        self._mode_combo.append("unified", "Unified")
        self._mode_combo.append("split", "Side by side")
        self._mode_combo.get_accessible().set_name("Comparison layout")
        self._mode_combo.set_active(0)
        mode_row.pack_start(self._mode_combo, True, True, 0)
        content.pack_start(mode_row, False, False, 0)

        for rb in (self._radio_reviewed, self._radio_rev, self._radio_git, self._radio_files):
            rb.get_child().set_line_wrap(True)
            rb.get_child().set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            rb.connect("toggled", self._sync_file_pickers)
        self._files_grid.set_no_show_all(True)
        for child in self._files_grid.get_children():
            child.show_all()
        self._sync_file_pickers()
        self.show_all()

    def _sync_file_pickers(self, *_args: object) -> None:
        self._files_grid.set_sensitive(self._radio_files.get_active())
        self._files_grid.set_visible(self._radio_files.get_active())

    def get_selection(self) -> dict[str, str | None]:
        if self._radio_reviewed.get_active():
            source = "reviewed"
        elif self._radio_rev.get_active():
            source = "revision"
        elif self._radio_git.get_active():
            source = "git"
        else:
            source = "files"
        return {
            "source": source,
            "mode": self._mode_combo.get_active_id() or "unified",
            "file_a": self._chooser_a.get_filename(),
            "file_b": self._chooser_b.get_filename(),
        }


# ---------------------------------------------------------------------------
# PreferencesDialog
# ---------------------------------------------------------------------------
class PreferencesDialog(Gtk.Dialog):
    """Application preferences editor synced with AppConfig."""

    def __init__(self, parent: Gtk.Window | None, config: AppConfig) -> None:
        super().__init__(
            title="Preferences",
            transient_for=parent,
            modal=True,
        )
        _dialog_layout(self, 504, 570)
        self.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Apply", Gtk.ResponseType.ACCEPT)
        self.set_default_response(Gtk.ResponseType.ACCEPT)
        self.get_widget_for_response(Gtk.ResponseType.ACCEPT).get_style_context().add_class("suggested-action")

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.get_content_area().pack_start(scroll, True, True, 0)
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=11, margin=20)
        scroll.add(form)

        def section(text):
            if form.get_children():
                form.add(Gtk.Separator(margin_top=7, margin_bottom=4))
            form.add(_field_label(text, "form-title"))

        def option(text, enabled):
            row = Gtk.Box(spacing=12)
            label = _field_label(text)
            row.pack_start(label, True, True, 0)
            control = Gtk.Switch(active=enabled, valign=Gtk.Align.CENTER)
            control.get_accessible().set_name(text)
            label.set_mnemonic_widget(control)
            row.add(control)
            form.add(row)
            return control

        section("Appearance")
        theme = Gtk.Box(spacing=16)
        theme.pack_start(_field_label("Theme"), True, True, 0)
        self._theme_combo = ThemeMenu(config.theme)
        theme.add(self._theme_combo)
        form.add(theme)
        self._status_bar_switch = option("Show status bar", config.status_bar_visible)

        section("Editor and preview")
        self._vim_navigation_switch = option("Vim navigation in preview", config.vim_navigation)
        self._vim_editing_switch = option("Vim editing · Normal and Insert", config.vim_editing)
        self._remote_img_switch = option("Allow remote images by default", config.allow_remote_images)
        self._remote_img_switch.set_tooltip_text("Load images from remote servers when a document opens")

        css = Gtk.Box(spacing=4)
        self._css_path_entry = Gtk.Entry(width_chars=10, placeholder_text="Custom preview CSS")
        self._css_path_entry.get_accessible().set_name("Custom CSS file")
        self._css_path_entry.set_text(config.custom_css_path or "")
        css.pack_start(search_field(self._css_path_entry), True, True, 0)
        browse = icon_button("markveil-folder-symbolic", "Browse for a CSS file")
        browse.connect("clicked", self._browse_css)
        css.add(browse)
        clear = icon_button("edit-clear-symbolic", "Clear custom CSS")
        clear.connect("clicked", lambda _b: self._css_path_entry.set_text(""))
        css.add(clear)
        form.add(css)

        section("Preferred local agent")
        self._agent_combo = Gtk.ComboBoxText()
        self._agent_combo.get_accessible().set_name("Preferred local agent")
        self._agent_combo.append("auto", "First available")
        installed_by_id = {b.id: b for b in detect_installed_agents()}
        seen_ids: set[str] = {"auto"}
        for b in installed_by_id.values():
            self._agent_combo.append(b.id, f"{b.name} ({b.id}) · installed")
            seen_ids.add(b.id)
        for aid in SUPPORTED_AGENT_IDS:
            if aid not in seen_ids:
                label = "Cline" if aid == "cline" else SUPPORTED_AGENT_LABELS[aid]
                self._agent_combo.append(aid, f"{label} ({aid})")
                seen_ids.add(aid)
        if config.preferred_agent and config.preferred_agent not in seen_ids:
            self._agent_combo.append(config.preferred_agent, config.preferred_agent)
        if not self._agent_combo.set_active_id(config.preferred_agent or "auto"):
            self._agent_combo.set_active_id("auto")
        for cell in self._agent_combo.get_cells():
            if isinstance(cell, Gtk.CellRendererText):
                cell.set_property("ellipsize", Pango.EllipsizeMode.END)
        form.add(self._agent_combo)
        self.show_all()

    def _browse_css(self, _btn: Gtk.Button) -> None:
        fc = Gtk.FileChooserNative.new(
            "Select Custom CSS",
            self,
            Gtk.FileChooserAction.OPEN,
            "_Open",
            "_Cancel",
        )
        css_filter = Gtk.FileFilter()
        css_filter.set_name("CSS stylesheets (*.css)")
        css_filter.add_pattern("*.css")
        fc.add_filter(css_filter)

        if fc.run() == Gtk.ResponseType.ACCEPT:
            fname = fc.get_filename()
            if fname:
                self._css_path_entry.set_text(fname)
        fc.destroy()

    def get_values(self) -> dict[str, object]:
        return {
            "theme": self._theme_combo.get_active_id() or "auto",
            "preferred_agent": self._agent_combo.get_active_id() or "auto",
            "vim_navigation": self._vim_navigation_switch.get_active(),
            "vim_editing": self._vim_editing_switch.get_active(),
            "allow_remote_images": self._remote_img_switch.get_active(),
            "status_bar_visible": self._status_bar_switch.get_active(),
            "custom_css_path": self._css_path_entry.get_text().strip(),
        }


# ---------------------------------------------------------------------------
# ShortcutsDialog
# ---------------------------------------------------------------------------
class ShortcutsDialog(Gtk.Dialog):
    """Clean grouped keyboard shortcut reference."""

    _GROUPS: tuple[tuple[str, list[tuple[str, str]]], ...] = (
        (
            "Files and tabs",
            [
                ("Ctrl+N", "New document tab"),
                ("Ctrl+O", "Open file"),
                ("Ctrl+W", "Close current tab"),
                ("Ctrl+Shift+T", "Reopen closed tab"),
                ("Ctrl+S", "Save document"),
                ("Ctrl+Shift+S", "Save document as…"),
                ("Ctrl+P", "Print / Export PDF"),
                ("Ctrl+Shift+C", "Copy current file path"),
                ("Ctrl+Tab", "Next tab"),
                ("Ctrl+Shift+Tab", "Previous tab"),
                ("Alt+Up / Alt+Down", "Move the focused document in the sidebar"),
                ("Ctrl+Q", "Quit"),
            ],
        ),
        (
            "Views and navigation",
            [
                ("Ctrl+K", "Search Markveil · # heading · : line"),
                ("Ctrl+Shift+P", "Search commands"),
                ("Alt+Home", "Home · Esc returns to the document"),
                ("Alt+1", "Documents"),
                ("Alt+2", "Message Boards"),
                ("Alt+3", "Live Clipboard"),
                ("Ctrl+E", "Cycle Preview / Split / Edit"),
                ("Ctrl+\\", "Toggle Split view"),
                ("Ctrl+R", "Reload from disk / refresh"),
                ("Ctrl+B / F9", "Toggle sidebar"),
                ("Ctrl++ / Ctrl+-", "Zoom in / out"),
                ("Ctrl+0", "Reset zoom"),
                ("Alt+Left / Alt+Right", "Back / forward link history"),
                ("j / k / d / u / gg / G", "Vim scroll in Preview"),
                ("i / Esc", "Enter Insert / Normal mode in the Vim editor"),
                ("h / j / k / l", "Move the cursor in Vim Normal mode"),
                ("[ / ]  and  /", "Prev / next heading & search"),
            ],
        ),
        (
            "Agent Studio and search",
            [
                ("Ctrl+F", "Find in document"),
                ("Ctrl+Shift+F", "Find Notes"),
                ("Ctrl+Enter / Esc", "Save and close Quick Note"),
                ("Ctrl+H", "Find & Replace (Edit / Split)"),
                ("Ctrl+Shift+M", "Add review comment"),
                ("Ctrl+Shift+V", "Open Clipboard Studio (outside text inputs)"),
                ("Ctrl+Shift+W", "Toggle Agent Watch Mode"),
                ("Ctrl+D", "Open Visual Diff picker"),
                ("Ctrl+Shift+A", "Ask Local Agent"),
                ("Ctrl+T", "Cycle through themes"),
                ("Super+Shift+M", "Global Clipboard Studio launcher"),
                ("Ctrl+? / F1", "Show keyboard shortcuts"),
            ],
        ),
        (
            "Clipboard History and Live Clipboard",
            [
                ("Ctrl+F", "Search clips"),
                ("Alt+T", "Filter clips by type"),
                ("Space / Alt+P", "Preview the selected clip"),
                ("Alt+Left / Alt+Right", "Previous / next clip in preview"),
                ("Enter", "Copy the selected clip"),
                ("Ctrl+Enter", "Review a batch in Select clips"),
            ],
        ),
    )

    def __init__(self, parent: Gtk.Window | None) -> None:
        super().__init__(
            title="Keyboard Shortcuts",
            transient_for=parent,
            modal=True,
        )
        _dialog_layout(self, 560, 570)
        self.add_button("Close", Gtk.ResponseType.CLOSE)
        content = self.get_content_area()
        self._filter = Gtk.SearchEntry(placeholder_text="Find a shortcut or command")
        self._filter.get_accessible().set_name("Search shortcuts")
        field = search_field(self._filter)
        field.set_margin_top(14)
        field.set_margin_start(18)
        field.set_margin_end(18)
        field.set_margin_bottom(6)
        content.add(field)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        content.pack_start(scroll, True, True, 0)
        groups = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                         margin_start=20, margin_end=20, margin_bottom=16)
        scroll.add(groups)
        self._commands = []
        for title, commands in self._GROUPS:
            section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            section.get_style_context().add_class("form-section")
            section.add(_field_label(title, "form-title"))
            items = []
            for keys, description in commands:
                row = Gtk.Box(spacing=12)
                row.pack_start(_field_label(description), True, True, 0)
                shortcut = Gtk.Label(label=keys, valign=Gtk.Align.CENTER)
                shortcut.get_style_context().add_class("shortcut-key")
                row.add(shortcut)
                section.add(row)
                items.append((row, f"{title} {description} {keys}".casefold()))
            groups.add(section)
            self._commands.append((section, items))
        self._empty = _field_label("No matching shortcuts", "muted-label")
        self._empty.set_no_show_all(True)
        self._empty.set_margin_top(16)
        groups.add(self._empty)

        def filter_commands(entry):
            query = entry.get_text().strip().casefold().split()
            count = 0
            for section, items in self._commands:
                found = False
                for row, text in items:
                    match = all(part in text for part in query)
                    row.set_visible(match)
                    found |= match
                    count += int(match)
                section.set_visible(found)
            self._empty.set_visible(not count)
            scroll.get_vadjustment().set_value(0)

        self._filter.connect("changed", filter_commands)
        self._filter.connect("stop-search", lambda entry: entry.set_text("") if entry.get_text()
                             else self.response(Gtk.ResponseType.CLOSE))
        self.show_all()
        self._filter.grab_focus()


# ---------------------------------------------------------------------------
# Quick Comment Input Dialog (used by add-comment & edit-comment)
# ---------------------------------------------------------------------------
class CommentEditorDialog(Gtk.Dialog):
    """Compact modal dialog to add or edit an anchored review comment."""

    def __init__(
        self,
        parent: Gtk.Window | None,
        *,
        heading: str,
        quote: str,
        initial_feedback: str = "",
        title: str = "Add Review Comment",
    ) -> None:
        super().__init__(title=title, transient_for=parent, modal=True)
        _dialog_layout(self, 470, 440)
        self.add_buttons(
            "_Cancel",
            Gtk.ResponseType.CANCEL,
            "Save Comment",
            Gtk.ResponseType.ACCEPT,
        )
        self.set_default_response(Gtk.ResponseType.ACCEPT)

        self._save_btn = self.get_widget_for_response(Gtk.ResponseType.ACCEPT)
        if self._save_btn is not None:
            self._save_btn.get_style_context().add_class("suggested-action")
        fit_dialog_width(self)

        content = self.get_content_area()
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                       margin_top=15, margin_bottom=12, margin_start=18, margin_end=18)
        content.pack_start(form, True, True, 0)
        section = Gtk.Box(spacing=16)
        section.add(_field_label("Section", "sidebar-section-title"))
        self._heading_entry = Gtk.Entry(width_chars=10, placeholder_text="Heading")
        self._heading_entry.set_text((heading or "").strip() or "Document")
        self._heading_entry.get_accessible().set_name("Section or heading")
        section.pack_start(self._heading_entry, True, True, 0)
        form.add(section)

        self._split = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, wide_handle=True)
        self._split.get_style_context().add_class("editor-divider")
        self._split.get_accessible().set_name("Quote and feedback")
        form.pack_start(self._split, True, True, 0)

        def field(name, text, hint):
            group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7,
                            margin_top=4, margin_bottom=6)
            row = Gtk.Box(spacing=8)
            row.pack_start(_field_label(name, "sidebar-section-title"), True, True, 0)
            row.add(_field_label(hint, "muted-label"))
            group.add(row)
            scrolled = Gtk.ScrolledWindow(min_content_height=50)
            scrolled.get_style_context().add_class("text-field")
            view = Gtk.TextView(left_margin=11, right_margin=11, top_margin=9, bottom_margin=9,
                                wrap_mode=Gtk.WrapMode.WORD_CHAR)
            view.get_accessible().set_name(name)
            view.get_buffer().set_text(text)
            scrolled.add(view)
            group.pack_start(scrolled, True, True, 0)
            return group, view

        excerpt, self._quote_view = field("Quote", (quote or "").strip(), "Optional")
        feedback, self._textview = field("Feedback", initial_feedback, "Ctrl+Enter to save")
        self._split.pack1(excerpt, False, False)
        self._split.pack2(feedback, True, False)
        self._split.set_position(130 if quote else 91)
        self._textview.get_buffer().connect("changed", self._sync_validation)
        self._validation_lbl = _field_label("Add feedback to save this comment.", "muted-label")
        self._validation_lbl.set_no_show_all(True)
        form.add(self._validation_lbl)

        self.connect("key-press-event", self._on_key_press)
        # Keep the quoted source selected. A transient focus on the heading
        # entry would claim the X11 primary selection before the dialog opens.
        self.set_focus(self._textview)
        self.show_all()
        self._sync_validation()

    def _on_key_press(self, _widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        state = event.state & Gtk.accelerator_get_default_mod_mask()
        if (
            bool(state & Gdk.ModifierType.CONTROL_MASK)
            and event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
        ):
            if self.get_feedback():
                self.response(Gtk.ResponseType.ACCEPT)
            return True
        return False

    def _sync_validation(self, *_args: object) -> None:
        valid = bool(self.get_feedback())
        if self._save_btn is not None:
            self._save_btn.set_sensitive(valid)
        self._validation_lbl.set_visible(not valid)

    def get_heading(self) -> str:
        return self._heading_entry.get_text().strip() or "Document"

    def get_quote(self) -> str:
        buf = self._quote_view.get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True).strip()

    def get_feedback(self) -> str:
        buf = self._textview.get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True).strip()
