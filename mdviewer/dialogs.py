"""Welcome view and modal/utility dialogs for Markveil."""

from __future__ import annotations

from os.path import isfile
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")

from gi.repository import Gdk, GLib, Gtk, Pango, WebKit2  # noqa: E402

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
from mdviewer.env_browser import AgenticEnvBrowser  # noqa: E402
from mdviewer.gtk_styles import get_webview_bg_rgba  # noqa: E402
from mdviewer.markdown_engine import render_document  # noqa: E402
from mdviewer.themes import THEMES, THEME_ORDER  # noqa: E402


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
    box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=2,
        margin=6,
        width_request=260,
    )
    popover.add(box)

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

        from mdviewer.history import load_preferences

        picker = Gtk.ModelButton()
        picker.set_label("Open Clipboard History…")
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
                item.connect("clicked", open_entry, entry.text, was_html)
                box.pack_start(item, False, False, 0)

            if allow_clear:
                separator = Gtk.Separator(
                    orientation=Gtk.Orientation.HORIZONTAL, margin_top=3, margin_bottom=3
                )
                clear = Gtk.ModelButton()
                clear.set_label("Clear History")
                clear.connect("clicked", clear_history)
                box.pack_start(separator, False, False, 0)
                box.pack_start(clear, False, False, 0)
        else:
            label = Gtk.Label(
                label="No clipboard captures yet.",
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
    button.set_popover(popover)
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
    dialog.add_button("Discard", Gtk.ResponseType.NO)
    dialog.add_button("_Cancel", Gtk.ResponseType.CANCEL)
    if action_label is None:
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
    else:
        action_button = dialog.add_button(action_label, Gtk.ResponseType.YES)
        action_button.get_style_context().add_class("suggested-action")
        dialog.set_default_response(Gtk.ResponseType.YES)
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
        minimum, natural = Gtk.Box.do_get_preferred_width(self)
        return minimum, max(640, natural)


class WelcomeView(Gtk.ScrolledWindow):
    """Open a document or resume work from the welcome view."""

    def __init__(
        self,
        *,
        recent_files: list[str] | None = None,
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

        self._on_open_recent = on_open_recent
        outer = _WelcomeColumn(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.set_halign(Gtk.Align.CENTER)
        outer.set_valign(Gtk.Align.START)
        outer.set_margin_start(16)
        outer.set_margin_end(16)
        outer.set_margin_top(44)
        outer.set_margin_bottom(24)

        brand = Gtk.Box(spacing=12, margin_bottom=24)
        logo = Path(__file__).resolve().parent.parent / "assets" / "icons" / "markveil-48.png"
        if logo.is_file():
            brand.add(Gtk.Image.new_from_file(str(logo)))
        title = Gtk.Label(label="Markveil", xalign=0)
        title.get_style_context().add_class("welcome-title")
        brand.add(title)
        outer.pack_start(brand, False, False, 0)

        actions = Gtk.Grid(column_homogeneous=True, column_spacing=12, row_spacing=4)
        actions.get_style_context().add_class("welcome-actions")
        outer.pack_start(actions, False, False, 0)
        self._shortcut_hints: list[Gtk.Label] = []

        def launch_button(
            column: int, row: int, title: str, icon: str, shortcut: str,
            callback: Callable[[], None] | None,
        ) -> Gtk.Box:
            group = Gtk.Box(spacing=2)
            button = Gtk.Button()
            button.get_style_context().add_class("launch-command" if row else "launch-primary")
            if (column, row) == (0, 0):
                button.get_style_context().add_class("suggested-action")
            button.get_accessible().set_name(title)
            button.set_tooltip_text(f"{title} ({shortcut})" if shortcut else title)
            content = Gtk.Box(spacing=10)
            content.add(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
            label = Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END)
            content.pack_start(label, True, True, 0)
            if shortcut:
                hint = Gtk.Label(label=shortcut, valign=Gtk.Align.CENTER,
                                 ellipsize=Pango.EllipsizeMode.END)
                hint.get_style_context().add_class("shortcut-hint")
                hint.set_no_show_all(True)
                self._shortcut_hints.append(hint)
                content.pack_end(hint, False, False, 0)
            button.add(content)
            if callback:
                button.connect("clicked", lambda _b: callback())
            group.pack_start(button, True, True, 0)
            actions.attach(group, column, row, 1, 1)
            return group

        launch_button(0, 0, "Open file…", "document-open-symbolic", "Ctrl+O", on_open_file)
        launch_button(1, 0, "New document", "document-new-symbolic", "Ctrl+N", on_new_document)
        clipboard_row = launch_button(
            0, 1, "Open clipboard", "edit-paste-symbolic", "Ctrl+Shift+V", on_open_clipboard
        )
        clipboard_row.get_style_context().add_class("launch-clipboard")
        launch_button(1, 1, "Find Notes", "edit-find-symbolic", "Ctrl+Shift+F", on_find_notes)
        launch_button(0, 2, "Resume work…", "document-revert-symbolic", "", on_resume_work)
        inbox_icon = "mail-inbox-symbolic"
        if not Gtk.IconTheme.get_default().has_icon(inbox_icon):
            inbox_icon = "mail-unread-symbolic"
        launch_button(1, 2, "Inbox", inbox_icon, "", on_open_inbox)

        self._clip_history_btn = clipboard_history_button(
            "Recent clipboard captures", on_open_clipboard_entry, label_limit=48
        )
        self._clip_history_btn.get_style_context().add_class("launch-command")
        self._clip_history_btn.get_style_context().add_class("launch-history")
        self._clip_history_btn.set_label("")
        self._clip_history_btn.set_image(
            Gtk.Image.new_from_icon_name("document-open-recent-symbolic", Gtk.IconSize.MENU)
        )
        self._clip_history_btn.set_always_show_image(True)
        self._clip_history_btn.get_accessible().set_name("Clipboard history")
        clipboard_row.pack_end(self._clip_history_btn, False, False, 0)

        library = Gtk.Stack()
        library.set_vhomogeneous(False)
        library.set_hhomogeneous(False)
        switcher = Gtk.StackSwitcher(stack=library)
        switcher.get_style_context().add_class("library-tabs")
        outer.pack_start(switcher, False, False, 0)
        outer.pack_start(library, False, False, 0)

        self._recent_list = Gtk.ListBox()
        self._recent_list.get_style_context().add_class("welcome-recent")
        self._recent_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self._recent_list.set_activate_on_single_click(True)
        self._recent_list.connect("row-activated", self._handle_recent_activated)
        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        empty.get_style_context().add_class("empty-library")
        empty.add(Gtk.Image.new_from_icon_name("folder-open-symbolic", Gtk.IconSize.DND))
        empty.add(Gtk.Label(label="Drop a file here to open it"))
        self._recent_list.set_placeholder(empty)
        empty.show_all()
        library.add_titled(self._recent_list, "recent", "Recent files")

        self.env_browser = AgenticEnvBrowser(on_open_recent, project_root=project_root)
        self.env_browser.get_style_context().add_class("welcome-env")
        library.add_titled(self.env_browser, "agents", "Agent environments")
        library.show_all()

        self.add(outer)
        self.set_recent_files(recent_files or [])

    def set_compact(self, compact: bool) -> None:
        # Keep the shortcuts available in tooltips when the labels need the space.
        for hint in self._shortcut_hints:
            hint.set_visible(not compact)

    def set_recent_files(self, paths: list[str]) -> None:
        for child in list(self._recent_list.get_children()):
            self._recent_list.remove(child)

        existing = [p for p in paths if isfile(p)]
        for file_path in existing[:8]:
            path = Path(file_path)
            row = Gtk.ListBoxRow()
            row.file_path = file_path  # type: ignore[attr-defined]
            row.set_tooltip_text(file_path)

            labels = Gtk.Box(spacing=10)
            labels.pack_start(
                Gtk.Image.new_from_icon_name("text-x-generic-symbolic", Gtk.IconSize.MENU),
                False, False, 0,
            )
            name = Gtk.Label(label=path.name, xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
            name.set_max_width_chars(32)
            name.get_style_context().add_class("recent-name")
            labels.pack_start(name, False, True, 0)

            parent_path = path.parent
            if parent_path.is_relative_to(Path.home()):
                parent_path = Path("~") / parent_path.relative_to(Path.home())
            parent = Gtk.Label(label=str(parent_path), xalign=1, ellipsize=Pango.EllipsizeMode.START)
            parent.get_style_context().add_class("muted-label")
            parent.set_max_width_chars(32)
            labels.pack_end(parent, True, True, 0)

            row.add(labels)
            self._recent_list.add(row)

        self._recent_list.show_all()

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
        self.get_style_context().add_class("markveil-window")
        self.set_default_size(760, 560)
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
        content.set_spacing(8)
        content.set_margin_top(10)
        content.set_margin_bottom(10)
        content.set_margin_start(12)
        content.set_margin_end(12)

        self._backends = list(detect_installed_agents())

        # Backend selector + preset buttons
        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        agent_lbl = Gtk.Label(label="Agent:")
        agent_lbl.get_style_context().add_class("muted-label")
        top_row.pack_start(agent_lbl, False, False, 0)

        self._backend_combo = Gtk.ComboBoxText()
        selected_idx = 0
        for idx, backend in enumerate(self._backends):
            self._backend_combo.append(backend.id, f"{backend.name} ({backend.id})")
            if backend.id == preferred_agent:
                selected_idx = idx
        if self._backends:
            self._backend_combo.set_active(selected_idx)
            self._backend_combo.connect("changed", self._on_backend_changed)
        else:
            self._backend_combo.append("none", "No local agent CLI found")
            self._backend_combo.set_active(0)
            self._backend_combo.set_sensitive(False)
        top_row.pack_start(self._backend_combo, False, False, 0)

        self._spinner = Gtk.Spinner()
        top_row.pack_end(self._spinner, False, False, 0)

        supported_list = ", ".join(SUPPORTED_AGENT_IDS)
        self._status_lbl = Gtk.Label(
            label=(
                "Ready"
                if self._backends
                else f"Install a supported CLI ({supported_list}) to enable."
            )
        )
        self._status_lbl.get_style_context().add_class("muted-label")
        self._status_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        top_row.pack_end(self._status_lbl, True, True, 4)
        content.pack_start(top_row, False, False, 0)

        # Preset prompt buttons
        presets_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for _preset_key, (label, prompt_text) in PROMPT_PRESETS.items():
            btn = Gtk.Button(label=label)
            btn.set_sensitive(bool(self._backends))
            btn.connect("clicked", self._on_preset_clicked, prompt_text)
            presets_row.pack_start(btn, False, False, 0)
        content.pack_start(presets_row, False, False, 0)

        # Custom question row
        q_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._question_entry = Gtk.Entry()
        self._question_entry.set_placeholder_text(
            "Ask a question about this document…"
        )
        self._question_entry.set_sensitive(bool(self._backends))
        self._question_entry.connect("activate", lambda _e: self._run_query())
        q_row.pack_start(self._question_entry, True, True, 0)

        self._ask_btn = Gtk.Button(label="Ask")
        self._ask_btn.get_style_context().add_class("suggested-action")
        self._ask_btn.set_sensitive(bool(self._backends))
        self._ask_btn.connect("clicked", lambda _b: self._run_query())
        q_row.pack_start(self._ask_btn, False, False, 0)

        self._cancel_btn = Gtk.Button(label="Cancel")
        self._cancel_btn.set_sensitive(False)
        self._cancel_btn.connect("clicked", lambda _b: self._cancel_active())
        q_row.pack_start(self._cancel_btn, False, False, 0)
        content.pack_start(q_row, False, False, 0)

        # Hardened WebKit2 answer preview
        self._webview = WebKit2.WebView()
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
        scrolled.set_shadow_type(Gtk.ShadowType.IN)
        scrolled.add(self._webview)
        content.pack_start(scrolled, True, True, 0)

        # Bottom action buttons
        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._copy_btn = Gtk.Button(label="Copy Answer")
        self._copy_btn.set_sensitive(False)
        self._copy_btn.connect("clicked", self._on_copy_answer)
        bottom.pack_start(self._copy_btn, False, False, 0)

        self._new_tab_btn = Gtk.Button(label="Open in New Tab")
        self._new_tab_btn.set_sensitive(False)
        self._new_tab_btn.connect("clicked", self._on_open_new_tab)
        bottom.pack_start(self._new_tab_btn, False, False, 0)

        close_btn = Gtk.Button(label="Close")
        close_btn.connect("clicked", lambda _b: self.destroy())
        bottom.pack_end(close_btn, False, False, 0)
        content.pack_start(bottom, False, False, 0)

        supported_md = ", ".join(f"`{a}`" for a in SUPPORTED_AGENT_IDS)
        self._render_markdown(
            "_Choose a preset or enter a question to query a local agent CLI._"
            if self._backends
            else f"> [!NOTE]\n> No supported local agent CLI ({supported_md}) was detected."
        )
        self.show_all()

    def _on_backend_changed(self, combo: Gtk.ComboBoxText) -> None:
        backend_id = combo.get_active_id()
        if backend_id and backend_id != "none" and self._on_agent_selected:
            self._on_agent_selected(backend_id)

    def _render_markdown(self, md_text: str) -> None:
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

    def _on_preset_clicked(self, _btn: Gtk.Button, prompt_text: str) -> None:
        self._question_entry.set_text(prompt_text)
        self._run_query()

    def _run_query(self) -> None:
        backend_id = self._backend_combo.get_active_id()
        if not backend_id or backend_id == "none":
            return
        if self._on_agent_selected:
            self._on_agent_selected(backend_id)
        question = self._question_entry.get_text().strip()
        if not question:
            question = PROMPT_PRESETS["summarize"][1]
            self._question_entry.set_text(question)

        self._cancel_active()
        self._set_running(True, f"Running {backend_id}…")

        def _dispatch(fn: Callable[[], None]) -> None:
            def _idle() -> bool:
                if not self._destroyed:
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
        self._cancel_btn.set_sensitive(running)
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
        self._render_markdown(f"> [!CAUTION]\n> **Agent Error**\n>\n> {message}")

    def _cancel_active(self) -> None:
        if self._active_handle is not None:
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
        self.get_style_context().add_class("markveil-window")
        self.add_buttons(
            "_Cancel",
            Gtk.ResponseType.CANCEL,
            "Show Diff",
            Gtk.ResponseType.ACCEPT,
        )
        self.set_default_response(Gtk.ResponseType.ACCEPT)
        self.set_default_size(460, -1)

        content = self.get_content_area()
        content.set_spacing(10)
        content.set_margin_top(12)
        content.set_margin_bottom(12)
        content.set_margin_start(14)
        content.set_margin_end(14)

        hint = "Choose Mark reviewed first" if current_file else "Open a file first"
        self._radio_reviewed = Gtk.RadioButton.new_with_label_from_widget(
            None, f"Since reviewed  ·  {reviewed_label or hint}"
        )
        self._radio_reviewed.set_sensitive(reviewed_label is not None)
        content.pack_start(self._radio_reviewed, False, False, 0)

        self._radio_rev = Gtk.RadioButton.new_with_label_from_widget(
            self._radio_reviewed, "Compare with Last Watched Revision"
        )
        self._radio_rev.set_sensitive(has_revisions)
        content.pack_start(self._radio_rev, False, False, 0)

        self._radio_git = Gtk.RadioButton.new_with_label_from_widget(
            self._radio_rev, "Compare Current File with Git HEAD"
        )
        self._radio_git.set_sensitive(bool(current_file))
        content.pack_start(self._radio_git, False, False, 0)

        self._radio_files = Gtk.RadioButton.new_with_label_from_widget(
            self._radio_rev, "Compare Two Files…"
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

        lbl_a = Gtk.Label(label="Before (A):")
        lbl_a.set_xalign(0.0)
        self._chooser_a = Gtk.FileChooserButton(
            title="Select Base File (Before)",
            action=Gtk.FileChooserAction.OPEN,
        )
        self._chooser_a.set_hexpand(True)

        lbl_b = Gtk.Label(label="After (B):")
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
        mode_row.set_margin_top(6)
        mode_lbl = Gtk.Label(label="Layout:")
        mode_lbl.get_style_context().add_class("muted-label")
        mode_row.pack_start(mode_lbl, False, False, 0)

        self._mode_combo = Gtk.ComboBoxText()
        self._mode_combo.append("unified", "Unified Diff")
        self._mode_combo.append("split", "Side-by-Side")
        self._mode_combo.set_active(0)
        mode_row.pack_start(self._mode_combo, True, True, 0)
        content.pack_start(mode_row, False, False, 0)

        for rb in (self._radio_reviewed, self._radio_rev, self._radio_git, self._radio_files):
            rb.connect("toggled", self._sync_file_pickers)
        self._sync_file_pickers()
        self.show_all()

    def _sync_file_pickers(self, *_args: object) -> None:
        self._files_grid.set_sensitive(self._radio_files.get_active())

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
        self.get_style_context().add_class("markveil-window")
        self.add_buttons(
            "_Cancel",
            Gtk.ResponseType.CANCEL,
            "Apply",
            Gtk.ResponseType.ACCEPT,
        )
        self.set_default_response(Gtk.ResponseType.ACCEPT)
        self.get_widget_for_response(Gtk.ResponseType.ACCEPT).get_style_context().add_class("suggested-action")
        self.set_default_size(480, -1)

        content = self.get_content_area()
        content.set_spacing(10)
        content.set_margin_top(14)
        content.set_margin_bottom(14)
        content.set_margin_start(16)
        content.set_margin_end(16)

        grid = Gtk.Grid(column_spacing=16, row_spacing=12)

        # Theme
        row = 0
        grid.attach(self._make_label("Theme"), 0, row, 1, 1)
        self._theme_combo = Gtk.ComboBoxText()
        self._theme_combo.append("auto", "Auto (Follow System)")
        for tid in THEME_ORDER:
            self._theme_combo.append(tid, THEMES[tid].name)
        self._theme_combo.set_active_id(config.theme)
        self._theme_combo.set_hexpand(True)
        grid.attach(self._theme_combo, 1, row, 1, 1)

        # Preferred local agent
        row += 1
        grid.attach(self._make_label("Preferred local agent"), 0, row, 1, 1)
        self._agent_combo = Gtk.ComboBoxText()
        self._agent_combo.append("auto", "Auto (First Available)")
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
        self._agent_combo.set_hexpand(True)
        grid.attach(self._agent_combo, 1, row, 1, 1)

        # Preview Vim navigation
        row += 1
        vim_navigation_label = self._make_label("Preview Vim navigation")
        grid.attach(vim_navigation_label, 0, row, 1, 1)
        self._vim_navigation_switch = Gtk.Switch()
        self._vim_navigation_switch.set_active(config.vim_navigation)
        self._vim_navigation_switch.set_halign(Gtk.Align.END)
        self._vim_navigation_switch.get_accessible().set_name(vim_navigation_label.get_text())
        grid.attach(self._vim_navigation_switch, 1, row, 1, 1)

        # Vim editing
        row += 1
        vim_editing_label = self._make_label("Vim editing (Normal / Insert)")
        grid.attach(vim_editing_label, 0, row, 1, 1)
        self._vim_editing_switch = Gtk.Switch()
        self._vim_editing_switch.set_active(config.vim_editing)
        self._vim_editing_switch.set_halign(Gtk.Align.END)
        self._vim_editing_switch.get_accessible().set_name(vim_editing_label.get_text())
        grid.attach(self._vim_editing_switch, 1, row, 1, 1)

        # Remote images
        row += 1
        grid.attach(self._make_label("Allow remote images by default"), 0, row, 1, 1)
        self._remote_img_switch = Gtk.Switch()
        self._remote_img_switch.set_active(config.allow_remote_images)
        self._remote_img_switch.set_halign(Gtk.Align.END)
        grid.attach(self._remote_img_switch, 1, row, 1, 1)

        # Status bar
        row += 1
        grid.attach(self._make_label("Show bottom status bar"), 0, row, 1, 1)
        self._status_bar_switch = Gtk.Switch()
        self._status_bar_switch.set_active(config.status_bar_visible)
        self._status_bar_switch.set_halign(Gtk.Align.END)
        grid.attach(self._status_bar_switch, 1, row, 1, 1)

        # Custom CSS file
        row += 1
        grid.attach(self._make_label("Custom CSS file"), 0, row, 1, 1)
        css_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._css_path_entry = Gtk.Entry()
        self._css_path_entry.set_text(config.custom_css_path or "")
        self._css_path_entry.set_placeholder_text("Optional .css path…")
        css_box.pack_start(self._css_path_entry, True, True, 0)

        browse_btn = Gtk.Button(label="Browse…")
        browse_btn.connect("clicked", self._browse_css)
        css_box.pack_start(browse_btn, False, False, 0)

        clear_btn = Gtk.Button(label="Clear")
        clear_btn.connect("clicked", lambda _b: self._css_path_entry.set_text(""))
        css_box.pack_start(clear_btn, False, False, 0)

        grid.attach(css_box, 1, row, 1, 1)
        content.pack_start(grid, True, True, 0)
        self.show_all()

    @staticmethod
    def _make_label(text: str) -> Gtk.Label:
        lbl = Gtk.Label(label=text)
        lbl.set_xalign(0.0)
        return lbl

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
                ("Ctrl+Tab / Ctrl+Shift+Tab", "Next / previous tab"),
                ("Ctrl+Q", "Quit"),
            ],
        ),
        (
            "Views and navigation",
            [
                ("Alt+1 / Alt+2 / Alt+3", "Documents / Message Boards / Live Clipboard"),
                ("Ctrl+E", "Cycle Preview / Split / Edit"),
                ("Ctrl+\\", "Toggle Split view"),
                ("Ctrl+R", "Reload from disk / refresh"),
                ("Ctrl+B / F9", "Toggle sidebar"),
                ("Ctrl++ / Ctrl+- / Ctrl+0", "Zoom in / out / reset"),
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
                ("Ctrl+Shift+V", "Open Clipboard Studio"),
                ("Ctrl+Shift+W", "Toggle Agent Watch Mode"),
                ("Ctrl+D", "Open Visual Diff picker"),
                ("Ctrl+Shift+A", "Ask Local Agent"),
                ("Ctrl+T", "Cycle Theme (Folio / Paper / Obsidian / Sepia / Nordic)"),
                ("Super+Shift+M", "Global Clipboard Studio launcher"),
                ("Ctrl+? / F1", "Show keyboard shortcuts"),
            ],
        ),
    )

    def __init__(self, parent: Gtk.Window | None) -> None:
        super().__init__(
            title="Keyboard Shortcuts",
            transient_for=parent,
            modal=True,
        )
        self.get_style_context().add_class("markveil-window")
        close = self.add_button("Close", Gtk.ResponseType.CLOSE)
        close.set_margin_end(12)
        close.set_margin_top(8)
        close.set_margin_bottom(8)
        self.set_default_size(580, 540)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        grid = Gtk.Grid(column_spacing=18, row_spacing=6, margin=16)
        row = 0
        for group_title, items in self._GROUPS:
            hdr = Gtk.Label(label=group_title, xalign=0, margin_top=12 if row else 0, margin_bottom=6)
            hdr.get_style_context().add_class("shortcut-title")
            grid.attach(hdr, 0, row, 2, 1)
            row += 1
            for keys, desc in items:
                kl = Gtk.Label(label=keys, halign=Gtk.Align.START)
                kl.get_style_context().add_class("shortcut-key")
                dl = Gtk.Label(label=desc, wrap=True, xalign=0, hexpand=True)
                grid.attach(kl, 0, row, 1, 1)
                grid.attach(dl, 1, row, 1, 1)
                row += 1

        scrolled.add(grid)
        self.get_content_area().pack_start(scrolled, True, True, 0)
        self.show_all()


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
        self.get_style_context().add_class("markveil-window")
        self.add_buttons(
            "_Cancel",
            Gtk.ResponseType.CANCEL,
            "Save Comment",
            Gtk.ResponseType.ACCEPT,
        )
        self.set_default_response(Gtk.ResponseType.ACCEPT)
        self.set_default_size(480, 340)

        self._save_btn = self.get_widget_for_response(Gtk.ResponseType.ACCEPT)
        if self._save_btn is not None:
            self._save_btn.get_style_context().add_class("suggested-action")

        content = self.get_content_area()
        content.set_spacing(8)
        content.set_margin_top(12)
        content.set_margin_bottom(12)
        content.set_margin_start(14)
        content.set_margin_end(14)

        # Editable Section / Heading
        sec_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        sec_lbl = Gtk.Label(label="Section", xalign=0.0)
        sec_lbl.get_style_context().add_class("sidebar-section-title")
        sec_row.pack_start(sec_lbl, False, False, 0)

        self._heading_entry = Gtk.Entry()
        self._heading_entry.set_text((heading or "").strip() or "Document")
        self._heading_entry.set_placeholder_text("Section or heading name…")
        sec_row.pack_start(self._heading_entry, True, True, 0)
        content.pack_start(sec_row, False, False, 0)

        # Optional Quote field
        quote_lbl = Gtk.Label(label="Quote (optional)", xalign=0.0)
        quote_lbl.get_style_context().add_class("sidebar-section-title")
        content.pack_start(quote_lbl, False, False, 0)

        quote_scrolled = Gtk.ScrolledWindow()
        quote_scrolled.set_shadow_type(Gtk.ShadowType.IN)
        quote_scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        quote_scrolled.set_min_content_height(46)
        quote_scrolled.set_max_content_height(78)

        self._quote_view = Gtk.TextView(left_margin=10, right_margin=10, top_margin=8, bottom_margin=8)
        self._quote_view.get_accessible().set_name("Quote")
        self._quote_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._quote_view.get_buffer().set_text((quote or "").strip())
        quote_scrolled.add(self._quote_view)
        content.pack_start(quote_scrolled, False, False, 0)

        # Feedback field
        fb_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        fb_lbl = Gtk.Label(label="Feedback", xalign=0.0)
        fb_lbl.get_style_context().add_class("sidebar-section-title")
        fb_hdr.pack_start(fb_lbl, True, True, 0)

        shortcut_lbl = Gtk.Label(label="Ctrl+Enter to save", xalign=1.0)
        shortcut_lbl.get_style_context().add_class("muted-label")
        fb_hdr.pack_end(shortcut_lbl, False, False, 0)
        content.pack_start(fb_hdr, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_shadow_type(Gtk.ShadowType.IN)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_min_content_height(100)

        self._textview = Gtk.TextView(left_margin=10, right_margin=10, top_margin=8, bottom_margin=8)
        self._textview.get_accessible().set_name("Feedback")
        self._textview.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._textview.get_buffer().set_text(initial_feedback)
        self._textview.get_buffer().connect("changed", self._sync_validation)
        scrolled.add(self._textview)
        content.pack_start(scrolled, True, True, 0)

        self._validation_lbl = Gtk.Label(
            label="Enter review feedback to enable saving.",
            xalign=0.0,
        )
        self._validation_lbl.get_style_context().add_class("muted-label")
        content.pack_start(self._validation_lbl, False, False, 0)

        self.connect("key-press-event", self._on_key_press)
        self.show_all()
        self._sync_validation()
        self._textview.grab_focus()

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
