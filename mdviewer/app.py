"""Main GTK3 Application, multi-tab window, HeaderBar, StatusBar, and shortcuts for Markveil."""

from __future__ import annotations

import signal
import sys
from collections import Counter, deque
from copy import deepcopy
from dataclasses import dataclass, replace
from io import StringIO
from os.path import isfile
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname
from uuid import uuid4

import gi

from mdviewer.notes_store import NoteConflict, NoteStore
from mdviewer.session import SessionSnapshot, SessionStore, TabSnapshot

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")

from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from mdviewer import APP_ID, clipboard as _clipboard_mod  # noqa: E402
from mdviewer.appearance import ThemeMenu  # noqa: E402
from mdviewer.artwork import DocumentGlyph  # noqa: E402
from mdviewer.controls import (  # noqa: E402
    ActionMenu, attach_menu, fit_dialog_width, icon_button, new_document_button, register_icons, text_scale,
)
from mdviewer.cli import LaunchOptions, parse_args  # noqa: E402
from mdviewer.clipboard import read_clipboard_smart, write_clipboard_text  # noqa: E402
from mdviewer.config import (  # noqa: E402
    AppConfig,
    add_recent_file,
    load_config,
    save_window_config,
)
from mdviewer.context_inspector import SectionStats  # noqa: E402
from mdviewer.desktop import present_window  # noqa: E402
from mdviewer.dialogs import (  # noqa: E402
    AskAgentDialog,
    DiffPickerDialog,
    PreferencesDialog,
    ShortcutsDialog,
    WelcomeView,
    prompt_discard_changes,
)
from mdviewer.diff_engine import diff_files, diff_git_head  # noqa: E402
from mdviewer.excerpt_dialog import ExcerptDialog  # noqa: E402
from mdviewer.typography import register_fonts  # noqa: E402
from mdviewer.gtk_styles import watch_desktop_appearance, build_gtk_css, detect_system_dark  # noqa: E402
from mdviewer.markdown_engine import HeadingItem  # noqa: E402
from mdviewer.parked_work import Claim, Group, ParkedWork  # noqa: E402
from mdviewer.project_document import ProjectDocument  # noqa: E402
from mdviewer.review_comments import ReviewComment, ReviewSession  # noqa: E402
from mdviewer.sidebar import DocumentRow, DocumentSidebar  # noqa: E402
from mdviewer.tab import DocumentTab, _parse_line_anchor  # noqa: E402
from mdviewer.themes import (  # noqa: E402
    THEMES,
    THEME_ORDER,
    theme_preference,
    resolve_theme_id,
)

_VIEW_MODE_CYCLE = ("preview", "split", "edit")
_CONFIG_SAVE_DEBOUNCE_MS = 300
_SESSION_SAVE_DEBOUNCE_MS = 600
_SESSION_SAVE_STRUCTURAL_MS = 250
_SESSION_SAVE_MAX_WAIT_MS = 5000
_RAIL_WIDTH = 820
_WORKSPACES = (
    ("home", "Home", "markveil-home-symbolic"),
    ("documents", "Documents", "markveil-documents-symbolic"),
    ("boards", "Message Boards", "markveil-boards-symbolic"),
    ("clipboard", "Live Clipboard", "markveil-clipboard-symbolic"),
)


def _read_custom_css(path_str: str) -> str:
    if not path_str or not path_str.strip():
        return ""
    p = Path(path_str).expanduser()
    try:
        if p.is_file():
            return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    return ""


@dataclass(frozen=True)
class _ClosedTab:
    path: str | None
    note_id: str | None
    mode: str
    readonly: bool
    line: int
    column: int
    heading: str


def _file_labels(paths: set[str]) -> dict[str, str]:
    """Use the shortest unique suffix of each open path, including its basename."""
    parts = {name: Path(name).parts for name in paths}
    labels = {}
    depth = 1
    while parts:
        suffixes = {name: path[-depth:] for name, path in parts.items()}
        counts = Counter(suffixes.values())
        for name, suffix in suffixes.items():
            if counts[suffix] == 1 or depth >= len(parts[name]):
                labels[name] = str(Path(*suffix))
                del parts[name]
        depth += 1
    return labels


class _WorkspacePane(Gtk.Paned):
    """Let the top-level window cross the breakpoint for single-pane navigation."""

    allocating = False
    preferred_sidebar = 0

    @property
    def document_minimum(self):
        # Leave room for Watch, search and the actions on a conflict notice.
        return round(265 * text_scale(self))

    def single_pane(self, width: int) -> bool:
        return width < self.document_minimum + 245

    def do_get_preferred_width(self):
        minimum, natural = Gtk.Paned.do_get_preferred_width(self)
        # The rail still occupies 55 px during the first desktop-to-phone
        # resize request. Its allocation disappears once the width changes.
        return min(minimum, 265), natural

    def do_get_preferred_width_for_height(self, _height):
        return self.do_get_preferred_width()

    def do_get_preferred_height_for_width(self, width):
        # Before the sidebar folds GTK may measure both panes at the
        # single-pane minimum. Don't give either child a negative width.
        minimum, _ = Gtk.Paned.do_get_preferred_width(self)
        return Gtk.Paned.do_get_preferred_height_for_width(self, max(width, minimum))

    def do_size_allocate(self, allocation):
        self.allocating = True
        try:
            if self.get_child1().get_visible() and self.get_child2().get_visible():
                width = min(self.preferred_sidebar, max(180, allocation.width - self.document_minimum))
                if self.get_position() != width:
                    self.set_position(width)
            Gtk.Paned.do_size_allocate(self, allocation)
        finally:
            self.allocating = False


class _StudioHeader(Gtk.HeaderBar):
    def do_get_preferred_width(self):
        # Let a resize cross the breakpoint at which labels collapse to icons.
        minimum, natural = Gtk.HeaderBar.do_get_preferred_width(self)
        return min(minimum, 320), natural

    def do_get_preferred_width_for_height(self, _height):
        return self.do_get_preferred_width()


class _ViewModeSelector(Gtk.Box):
    """Keyboard-navigable view modes with a compact icon-only presentation."""

    def __init__(self, on_change: Callable[[str], None], *, workspace=False) -> None:
        super().__init__(
            orientation=Gtk.Orientation.VERTICAL if workspace else Gtk.Orientation.HORIZONTAL,
            spacing=5 if workspace else 1, valign=Gtk.Align.CENTER,
        )
        self.get_style_context().add_class("workspace-tabs" if workspace else "mode-selector")
        self.get_accessible().set_name("Workspace tabs" if workspace else "View mode")
        self._buttons: dict[str, Gtk.RadioButton] = {}
        self._labels: list[Gtk.Label] = []
        group = None
        choices = _WORKSPACES if workspace else (
            ("preview", "Preview", "markveil-preview-symbolic"),
            ("split", "Split", "markveil-split-symbolic"),
            ("edit", "Edit", "markveil-edit-symbolic"),
        )
        for index, (mode, name, icon) in enumerate(choices):
            button = Gtk.RadioButton.new_from_widget(group)
            group = button
            button.set_mode(False)
            button.set_focus_on_click(False)
            shortcut = "Home" if mode == "home" else str(index)
            button.set_tooltip_text(f"{name} (Alt+{shortcut})" if workspace else f"{name} view (Ctrl+E to cycle)")
            button.get_accessible().set_name(name if workspace else f"{name} view")
            content = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
            size = Gtk.IconSize.LARGE_TOOLBAR if workspace else Gtk.IconSize.MENU
            content.pack_start(Gtk.Image.new_from_icon_name(icon, size), False, False, 0)
            label = Gtk.Label(label=name)
            label.set_no_show_all(True)
            content.pack_start(label, False, False, 0)
            button.add(content)
            button.connect("toggled", self._on_toggled, mode, on_change)
            self.pack_start(button, False, False, 0)
            self._buttons[mode] = button
            self._labels.append(label)

    @staticmethod
    def _on_toggled(button: Gtk.RadioButton, mode: str, on_change: Callable[[str], None]) -> None:
        if button.get_active():
            on_change(mode)

    def set_active_id(self, mode: str) -> None:
        self._buttons[mode].set_active(True)

    def set_home_visible(self, visible: bool) -> None:
        self._buttons["home"].set_visible(visible)

    def set_compact(self, compact: bool) -> None:
        for label in self._labels:
            label.set_visible(not compact)


class MarkdownViewerApp(Gtk.Application):
    """Multi-tab native GTK3 + WebKit2 Markdown Studio application."""

    def __init__(
        self,
        launch_options: LaunchOptions | None = None,
        *,
        application_id: str | None = APP_ID,
        share_files: bool = False,
    ) -> None:
        options = launch_options or LaunchOptions(files=[])
        flags = Gio.ApplicationFlags.NON_UNIQUE
        if application_id and share_files:
            flags = Gio.ApplicationFlags.HANDLES_COMMAND_LINE | Gio.ApplicationFlags.HANDLES_OPEN
        super().__init__(application_id=application_id, flags=flags, register_session=True)
        self.launch_options = options
        self.config: AppConfig = load_config()
        self._saved_config = deepcopy(self.config)
        self._session_store = SessionStore()
        self.note_store = NoteStore()
        self._last_trashed: tuple[str, int] | None = None
        self.parked_work = ParkedWork(self.note_store)
        self._resumed_work: dict[str, Claim] = {}
        self._deferred_note_snapshots: list[TabSnapshot] = []
        self._session_saved_on_exit = False
        self._session_save_timer: int = 0
        self._session_max_wait_timer: int = 0
        self._session_dirty: bool = False
        self._restoring_session: bool = False
        self._window_destroyed: bool = False
        self._unix_signal_ids: list[int] = []
        if self.launch_options.theme:
            self.config.theme = theme_preference(self.launch_options.theme)

        self.quick_mode: bool = bool(self.launch_options.quick)
        self.system_dark: bool = False
        self.resolved_theme: str = "folio"
        self.custom_css: str = _read_custom_css(self.config.custom_css_path)

        self.window: Gtk.ApplicationWindow | None = None
        self.notebook: Gtk.Notebook | None = None
        self.sidebar: DocumentSidebar | None = None
        self.welcome_view: WelcomeView | None = None

        self._css_provider: Gtk.CssProvider | None = None
        self._suppress_ui_signals: bool = False
        self._status_toast_timer: int = 0
        self._config_save_timer: int = 0
        self._config_dirty: bool = False
        self._clipboard_flushed: bool = False
        self._pending_clipboard_tab: DocumentTab | None = None
        self._pending_clipboard_attempts: int = 0
        self._pending_clipboard_timer: int = 0
        self._pending_clipboard_focus_hid: int = 0
        self._tab_labels: dict[DocumentTab, list[tuple[Gtk.Label, Gtk.Label]]] = {}
        self._tab_paths: dict[DocumentTab, str | None] = {}
        self._file_titles: dict[str, str] = {}
        self._closed_tabs: deque[_ClosedTab] = deque(maxlen=20)
        self._document_rows: dict[DocumentTab, Gtk.ListBoxRow] = {}
        self._project_documents: set[ProjectDocument] = set()
        self._workspace = "documents"
        self._tools = {}
        self._workspace_focus = {}
        self._temporary_sidebar = False
        self._adjusting_sidebar = False

    # ------------------------------------------------------------------
    # Gtk.Application Lifecycle
    # ------------------------------------------------------------------
    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        # Match the desktop entry on both Wayland and X11, including CLI aliases.
        app_id = self.get_application_id()
        if app_id:
            GLib.set_prgname(app_id)
            Gdk.set_program_class(app_id)
        self.connect("query-end", self._on_query_end)
        if hasattr(GLib, "unix_signal_add"):
            for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
                self._unix_signal_ids.append(
                    GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, self._on_unix_signal)
                )

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        if self.window is None:
            self.activate()
        if command_line.get_is_remote():
            # stdin and standalone modes have already been handled by the calling process.
            try:
                options = parse_args(command_line.get_arguments()[1:], stdin_stream=StringIO())
            except SystemExit as exc:
                return int(exc.code)
            cwd = Path(command_line.get_cwd() or ".")
            paths = [str(cwd / Path(name).expanduser()) for name in options.files]
            self._open_launch_files(replace(options, files=paths))
            self._show_workspace(options.workspace)
            present_window(self.window)
        return 0

    def do_open(self, files, _n_files, _hint) -> None:
        paths = [file.get_path() for file in files if file.is_native()]
        options = LaunchOptions(files=paths)
        if self.window is None:
            self.launch_options = options
            self.activate()
        else:
            self._open_launch_files(options)
            present_window(self.window)

    def do_activate(self) -> None:
        if self.window is not None:
            present_window(self.window)
            return

        self.system_dark = detect_system_dark()
        self.resolved_theme = resolve_theme_id(
            self.config.theme, system_dark=self.system_dark
        )

        register_fonts()
        self._build_window()
        self._apply_theme_css()

        assert self.window is not None
        # File and session launches skip constructing the launcher entirely.
        self.window.get_child().show_all()
        self.window.get_titlebar().show_all()
        self._sync_chrome_visibility()
        present_window(self.window)
        self._process_launch_options()
        if self.get_active_tab() is None:
            self._show_welcome()
        self._show_workspace(self.launch_options.workspace)
        self._sync_chrome_visibility()
        self._sync_ui_for_active_tab()

    # ------------------------------------------------------------------
    # Window & Chrome Construction
    # ------------------------------------------------------------------
    def _build_window(self) -> None:
        win = Gtk.ApplicationWindow(application=self)
        win.get_style_context().add_class("markveil-window")
        win.get_style_context().add_class("studio")
        win.set_default_size(self.config.window_width, self.config.window_height)
        win.set_position(Gtk.WindowPosition.CENTER)
        icons = register_icons()
        icon_candidates = (icons / "markveil-128.png", icons / "markveil.svg")
        icon_loaded = False
        for icon_path in icon_candidates:
            if icon_path.is_file():
                try:
                    Gtk.Window.set_default_icon_from_file(str(icon_path))
                    win.set_icon_from_file(str(icon_path))
                    icon_loaded = True
                    break
                except Exception:
                    continue
        if not icon_loaded:
            win.set_icon_name("markveil")
        win.connect("delete-event", self._on_window_delete)
        win.connect("destroy", self._on_window_destroy)
        win.connect("key-press-event", self._on_key_press)
        win.connect("configure-event", self._on_window_configure)
        win.connect("focus-in-event", self._refresh_active_note)

        # Drag-and-drop URIs onto window
        win.drag_dest_set(
            Gtk.DestDefaults.ALL,
            [Gtk.TargetEntry.new("text/uri-list", 0, 0)],
            Gdk.DragAction.COPY,
        )
        win.connect("drag-data-received", self._on_drag_data_received)

        self.window = win

        # HeaderBar
        self._build_headerbar(win)

        # Root container
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        root.get_style_context().add_class("main-root")

        # Main paned: Sidebar (left) + Content Stack (right)
        self._main_paned = _WorkspacePane(orientation=Gtk.Orientation.HORIZONTAL)
        self._main_paned.preferred_sidebar = self.config.sidebar_width
        self._main_paned.get_accessible().set_name("Document sidebar width")
        self._main_paned.set_wide_handle(True)
        self._main_paned.get_style_context().add_class("document-divider")
        self._main_paned.connect("notify::position", self._on_sidebar_width_changed)

        initial_sidebar_tab = self.config.sidebar_tab
        self.sidebar = DocumentSidebar(
            on_new_document=self.action_new_tab,
            on_heading_clicked=self._on_sidebar_heading_clicked,
            on_section_clicked=self._on_sidebar_section_clicked,
            on_add_comment=self.action_add_comment,
            on_comment_clicked=self._on_sidebar_comment_clicked,
            on_edit_comment=self._on_sidebar_edit_comment,
            on_toggle_resolved=self._on_sidebar_toggle_resolved,
            on_reattach_comment=self._on_sidebar_reattach_comment,
            on_delete_comment=self._on_sidebar_delete_comment,
            on_comments_exported=self._on_sidebar_comments_exported,
            on_open_agentic_file=self.open_file,
            backlink_source=self._backlink_source,
            on_open_note=self.open_note,
            on_tab_changed=self._on_sidebar_tab_changed,
            on_status_message=self.show_status_toast,
        )
        self.sidebar.show_all()
        self.sidebar.set_active_tab(initial_sidebar_tab)
        self.sidebar.set_no_show_all(True)
        self.sidebar.hide()

        self._content_stack = Gtk.Stack()
        self._content_stack.get_style_context().add_class("sheets")
        self._content_stack.set_hhomogeneous(False)
        self._content_stack.set_vhomogeneous(False)
        self._content_stack.set_transition_type(Gtk.StackTransitionType.NONE)

        self.notebook = Gtk.Notebook()
        self.notebook.set_scrollable(True)
        self.notebook.set_show_border(False)
        self.notebook.set_show_tabs(False)
        add = new_document_button(self.action_new_tab)
        add.show()
        self.notebook.set_action_widget(add, Gtk.PackType.END)
        self.notebook.connect_after("switch-page", self._on_notebook_switch_page)
        self.notebook.connect("page-reordered", self._on_notebook_page_reordered)
        self.sidebar.documents.set_sort_func(self._compare_document_rows)
        self.sidebar.documents.connect("row-activated", self._activate_document)
        self._content_stack.add_named(self.notebook, "tabs")

        self._main_paned.pack1(self.sidebar, False, False)
        self._sheet = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._sheet.get_style_context().add_class("document-sheet")
        self._sheet.pack_start(self._content_stack, True, True, 0)
        self._main_paned.pack2(self._sheet, True, False)
        self._workspaces = Gtk.Stack(hhomogeneous=False, vhomogeneous=False)
        self._workspaces.add_named(self._main_paned, "documents")
        body = Gtk.Box()
        body.pack_start(self._build_workspace_rail(), False, False, 0)
        body.pack_start(self._workspaces, True, True, 0)
        body.get_style_context().add_class("workspace-body")
        root.pack_start(body, True, True, 0)

        # Bottom StatusBar
        self._build_statusbar(root)

        self._navigator = None
        self._overlay = Gtk.Overlay()
        self._overlay.add(root)
        win.add(self._overlay)
        watch_desktop_appearance(win, self._system_appearance_changed)

    def _show_welcome(self) -> None:
        if self.welcome_view is None:
            self.welcome_view = WelcomeView(
                recent_files=self.config.recent_files,
                pinned_files=self.config.pinned_files,
                on_pin=self._pin_document,
                theme=self.resolved_theme,
                on_quick_note=self.action_quick_note,
                on_open_file=self.action_open_file,
                on_new_document=self.action_new_tab,
                on_open_clipboard=self.action_open_clipboard,
                on_open_clipboard_entry=self._open_clipboard_history_entry,
                on_open_recent=self.open_file,
                on_find_notes=self.action_find_notes,
                on_open_inbox=self.action_open_inbox,
                on_resume_work=self.action_resume_work,
            )
            self._content_stack.add_named(self.welcome_view, "welcome")
            self.welcome_view.show_all()
        else:
            self.welcome_view.set_recent_files(self.config.recent_files, self.config.pinned_files)
        self._content_stack.set_visible_child_name("welcome")

    def _pin_document(self, path: str, pinned: bool) -> None:
        files = self.config.pinned_files
        self.config.pinned_files = ([path] if pinned else []) + [f for f in files if f != path]
        self._schedule_config_save()
        self.welcome_view.set_recent_files(self.config.recent_files, self.config.pinned_files)

    def _build_workspace_rail(self) -> Gtk.Widget:
        rail = self._rail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        rail.get_style_context().add_class("workspace-rail")
        self._workspace_tabs = _ViewModeSelector(self._show_workspace, workspace=True)
        self._workspace_tabs.set_active_id("documents")
        self._workspace_tabs.set_compact(True)
        rail.add(self._workspace_tabs)
        rule = Gtk.Separator()
        rule.get_style_context().add_class("rail-separator")
        rail.add(rule)

        def shortcut(icon, name, callback):
            button = icon_button(f"markveil-{icon}-symbolic", name)
            button.get_image().set_pixel_size(20)
            button.connect("clicked", lambda *_: callback())
            return button

        rail.add(shortcut("note", "Quick Note", self.action_quick_note))
        rail.add(shortcut("search", "Find Notes (Ctrl+Shift+F)", self.action_find_notes))
        rail.pack_end(shortcut("settings", "Preferences", self.action_preferences), False, False, 0)
        self._theme_btn = ThemeMenu(self.config.theme, self.set_theme)
        rail.pack_end(self._theme_btn, False, False, 0)
        return rail

    def _build_headerbar(self, win: Gtk.ApplicationWindow) -> None:
        hb = _StudioHeader(spacing=4)
        hb.set_show_close_button(True)
        hb.get_style_context().add_class("main-headerbar")
        hb.set_has_subtitle(False)
        self._workspace_jump = ActionMenu("Switch workspace")
        self._workspace_jump.get_style_context().add_class("workspace-jump")
        logo = Gtk.Image.new_from_icon_name("markveil-emblem-symbolic", Gtk.IconSize.MENU)
        logo.set_pixel_size(19)
        logo.set_valign(Gtk.Align.CENTER)
        logo.get_style_context().add_class("emblem")
        self._workspace_jump.remove(self._workspace_jump.get_child())
        brand = Gtk.Box(spacing=2)
        brand.add(logo)
        self._workspace_chevron = Gtk.Image.new_from_icon_name("pan-down-symbolic", Gtk.IconSize.MENU)
        self._workspace_chevron.set_pixel_size(12)
        brand.add(self._workspace_chevron)
        self._workspace_jump.add(brand)
        for index, (key, name, _icon) in enumerate(_WORKSPACES):
            shortcut = "Home" if key == "home" else str(index)
            entry = self._workspace_jump.action(
                f"{name}    Alt+{shortcut}", lambda key=key: self._show_workspace(key)
            )
            if key == "home":
                self._menu_home = entry
        self._workspace_jump.items.add(Gtk.Separator(visible=True))
        self._workspace_jump.action("Search Markveil    Ctrl+K", self.action_navigate)
        self._workspace_jump.action("Quick Note", self.action_quick_note)
        self._workspace_jump.action("Find Notes", self.action_find_notes)
        hb.pack_start(self._workspace_jump)
        self._workspace_title = Gtk.Label(xalign=0, margin_start=4, ellipsize=Pango.EllipsizeMode.END)
        self._workspace_title.get_style_context().add_class("brand-label")
        hb.pack_start(self._workspace_title)
        self._return_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self._return_button.set_focus_on_click(False)
        back = Gtk.Box(spacing=6)
        back.add(Gtk.Image.new_from_icon_name("go-previous-symbolic", Gtk.IconSize.MENU))
        self._return_name = Gtk.Label(ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=30)
        back.add(self._return_name)
        self._return_button.add(back)
        self._return_button.get_accessible().set_name("Return to open document")
        self._return_button.connect("clicked", lambda *_: self._show_workspace("documents"))
        hb.pack_start(self._return_button)

        self._directory = Gtk.Label(xalign=0, max_width_chars=17, margin_start=8)
        self._directory.get_style_context().add_class("location-folder")
        self._directory.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self._location = Gtk.Label(label="Workspace", margin_start=5, margin_end=6)
        self._location.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self._location.set_max_width_chars(24)
        self._location.get_style_context().add_class("location")
        self._sidebar_btn = Gtk.ToggleButton()
        self._sidebar_btn.set_image(
            Gtk.Image.new_from_icon_name("markveil-sidebar-symbolic", Gtk.IconSize.BUTTON)
        )
        self._sidebar_btn.set_tooltip_text("Toggle sidebar (Ctrl+B / F9)")
        self._sidebar_btn.get_accessible().set_name("Toggle sidebar")
        self._sidebar_btn.set_active(self.config.sidebar_visible and not self.quick_mode)
        self._sidebar_btn.connect("toggled", self._on_sidebar_btn_toggled)
        hb.pack_start(self._sidebar_btn)

        self._new_btn = new_document_button(self.action_new_tab)
        hb.pack_start(self._new_btn)

        self._open_btn = Gtk.Button.new_from_icon_name("markveil-folder-symbolic", Gtk.IconSize.BUTTON)
        self._open_btn.get_accessible().set_name("Open file")
        self._open_btn.set_tooltip_text("Open file (Ctrl+O)")
        self._open_btn.connect("clicked", lambda _b: self.action_open_file())
        hb.pack_start(self._open_btn)

        self._save_btn = Gtk.Button.new_from_icon_name("markveil-save-symbolic", Gtk.IconSize.BUTTON)
        self._save_btn.get_accessible().set_name("Save")
        self._save_btn.set_tooltip_text("Save (Ctrl+S)")
        self._save_btn.connect("clicked", lambda _b: self.action_save())
        hb.pack_start(self._save_btn)
        self._address = Gtk.Button(valign=Gtk.Align.CENTER, focus_on_click=False)
        self._address.set_tooltip_text("Switch documents or search Markveil (Ctrl+K)")
        self._address.get_accessible().set_name("Switch documents or search Markveil")
        self._address.connect("clicked", lambda *_: self.action_navigate())
        address = Gtk.Box()
        address.add(self._directory)
        address.add(self._location)
        down = Gtk.Image.new_from_icon_name("pan-down-symbolic", Gtk.IconSize.MENU)
        down.set_pixel_size(12)
        address.add(down)
        self._address.add(address)
        hb.pack_start(self._address)

        self._mode_selector = _ViewModeSelector(self._on_mode_changed)
        self._compact_header = self.config.window_width < 860
        self._mode_selector.set_compact(self._compact_header)
        modes = Gtk.Box()
        modes.add(self._mode_selector)
        self._navigate_btn = Gtk.Button(valign=Gtk.Align.CENTER, focus_on_click=False)
        self._navigate_btn.get_style_context().add_class("navigator-trigger")
        self._navigate_btn.get_accessible().set_name("Search Markveil")
        self._navigate_btn.set_tooltip_text("Search documents, commands and themes (Ctrl+K)")
        self._navigate_btn.connect("clicked", lambda *_: self.action_navigate())
        search = Gtk.Box(spacing=8)
        search.add(Gtk.Image.new_from_icon_name("markveil-search-symbolic", Gtk.IconSize.MENU))
        search.pack_start(Gtk.Label(label="Search Markveil", xalign=0, width_chars=20), True, True, 0)
        keys = Gtk.Label(label="Ctrl K", valign=Gtk.Align.CENTER)
        keys.get_style_context().add_class("navigator-keys")
        search.add(keys)
        self._navigate_btn.add(search)
        modes.add(self._navigate_btn)
        hb.set_custom_title(modes)

        # --- End controls (packed right-to-left) ---
        self._menu_btn = Gtk.MenuButton()
        self._menu_btn.set_image(
            Gtk.Image.new_from_icon_name("markveil-menu-symbolic", Gtk.IconSize.BUTTON)
        )
        menu_label = "Application menu"
        self._menu_btn.set_tooltip_text(menu_label)
        self._menu_btn.get_accessible().set_name(menu_label)
        self._command_actions = []
        self._menu_popover = self._build_menu_popover(self._menu_btn)
        attach_menu(self._menu_btn, self._menu_popover)
        hb.pack_end(self._menu_btn)
        self._tool_actions = Gtk.Stack(hhomogeneous=False, vhomogeneous=False)
        self._tool_actions.get_style_context().add_class("tool-actions")
        self._tool_actions.set_no_show_all(True)
        hb.pack_end(self._tool_actions)

        self._search_btn = Gtk.Button.new_from_icon_name(
            "markveil-search-symbolic", Gtk.IconSize.BUTTON
        )
        self._search_btn.set_tooltip_text("Find (Ctrl+F)")
        self._search_btn.get_accessible().set_name("Find")
        self._search_btn.connect("clicked", lambda _b: self.action_open_search(False))
        hb.pack_end(self._search_btn)

        self._watch_btn = Gtk.ToggleButton()
        watch = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        watch.add(Gtk.Image.new_from_icon_name("markveil-watch-symbolic", Gtk.IconSize.MENU))
        self._watch_label = Gtk.Label(label="Watch")
        self._watch_label.set_no_show_all(True)
        self._watch_label.set_visible(not self._compact_header)
        watch.add(self._watch_label)
        self._watch_btn.add(watch)
        self._watch_btn.get_accessible().set_name("Watch file for changes")
        self._watch_btn.set_tooltip_text("Watch for file changes (Ctrl+Shift+W)")
        self._watch_btn.connect("toggled", self._on_watch_btn_toggled)
        hb.pack_end(self._watch_btn)
        for button in (self._workspace_jump, self._sidebar_btn, self._open_btn, self._save_btn,
                       self._watch_btn, self._search_btn, self._menu_btn):
            button.set_valign(Gtk.Align.CENTER)

        win.set_titlebar(hb)

    def _build_menu_popover(self, relative_to: Gtk.Widget) -> Gtk.PopoverMenu:
        pop = Gtk.PopoverMenu(relative_to=relative_to, position=Gtk.PositionType.BOTTOM)
        pop.get_style_context().add_class("markveil-popover")
        pop.get_style_context().add_class("app-menu")

        def page(name: str, title: str = "") -> Gtk.Box:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin=8)
            box.get_style_context().add_class("menu-page")
            scrolled = Gtk.ScrolledWindow()
            scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scrolled.set_propagate_natural_height(True)
            scrolled.set_size_request(310, -1)
            scrolled.add(box)
            pop.add(scrolled)
            pop.child_set_property(scrolled, "submenu", name)
            pop.connect("show", self._size_menu_page, scrolled)
            if title:
                back = Gtk.ModelButton(text=title, menu_name="main", inverted=True, centered=True)
                back.get_style_context().add_class("menu-back")
                back.get_accessible().set_description("Back to application menu")
                box.pack_start(back, False, False, 0)
                separator(box)
            scrolled.show_all()
            return box

        def separator(box: Gtk.Box) -> None:
            box.pack_start(Gtk.Separator(margin_top=3, margin_bottom=3), False, False, 0)

        def submenu(box: Gtk.Box, title: str, name: str) -> None:
            button = Gtk.ModelButton(text=title, menu_name=name)
            box.pack_start(button, False, False, 0)

        main = page("main")
        self._add_menu_action(main, pop, "New document", self.action_new_tab, "Ctrl+N")
        self._add_menu_action(main, pop, "Open file…", self.action_open_file, "Ctrl+O")
        self._menu_find = self._add_menu_action(main, pop, "Find…", self.action_open_search, "Ctrl+F")
        self._menu_watch = self._add_menu_action(main, pop, "Watch file", self.action_toggle_watch, "Ctrl+Shift+W")
        submenu(main, "Recent Files", "recent")
        submenu(main, "Notes", "notes")
        submenu(main, "Clipboard", "clipboard")
        submenu(main, "Workspace", "workspace")

        notes = page("notes", "Notes")
        self._add_menu_action(notes, pop, "Quick Note", self.action_quick_note)
        self._add_menu_action(notes, pop, "Inbox", self.action_open_inbox)
        self._add_menu_action(notes, pop, "Find Notes", self.action_find_notes, "Ctrl+Shift+F")
        self._add_menu_action(notes, pop, "Trash…", self.action_trash)
        self._undo_trash = self._add_menu_action(notes, pop, "Undo move to Trash", self.action_undo_trash)
        self._undo_trash.get_child().show_all()
        self._undo_trash.set_no_show_all(True)
        self._undo_trash.hide()

        clipboard = page("clipboard", "Clipboard")
        self._add_menu_action(clipboard, pop, "Open clipboard", self.action_open_clipboard, "Ctrl+Shift+V")
        self._menu_paste_markdown = self._add_menu_action(
            clipboard, pop, "Paste as Markdown here", self.action_paste_markdown,
        )
        self._menu_paste_image = self._add_menu_action(clipboard, pop, "Paste image…", self.action_paste_image)
        self._add_menu_action(clipboard, pop, "Clipboard history", self.action_clipboard_history)

        workspace = page("workspace", "Workspace")
        self._menu_park = self._add_menu_action(workspace, pop, "Park documents…", self.action_park_documents)
        self._add_menu_action(workspace, pop, "Resume work…", self.action_resume_work)
        self._menu_reopen = self._add_menu_action(
            workspace, pop, "Reopen closed tab", self.action_reopen_tab, "Ctrl+Shift+T",
        )
        self._add_menu_action(workspace, pop, "Import Sublime workspace…", self.action_import_sublime)

        separator(main)
        self._menu_save = self._add_menu_action(main, pop, "Save", self.action_save, "Ctrl+S")
        self._menu_save_as = self._add_menu_action(
            main, pop, "Save As…", self.action_save_as, "Ctrl+Shift+S"
        )
        self._menu_keep_note = self._add_menu_action(
            main, pop, "Keep in Inbox", self.action_keep_in_inbox
        )
        self._menu_export_note = self._add_menu_action(
            main, pop, "Export Markdown…", self.action_save_as, "Ctrl+Shift+S"
        )
        self._menu_delete_note = self._add_menu_action(
            main, pop, "Move to Trash…", self.action_delete_note
        )
        self._menu_print = self._add_menu_action(
            main, pop, "Print / Export PDF…", self.action_print, "Ctrl+P"
        )
        self._menu_copy_path = self._add_menu_action(
            main, pop, "Copy File Path", self.action_copy_file_path, "Ctrl+Shift+C"
        )

        separator(main)
        submenu(main, "Review & Agent", "review")
        submenu(main, "View", "view")
        self._add_menu_action(main, pop, "Preferences…", self.action_preferences)
        self._add_menu_action(main, pop, "Keyboard Shortcuts", self.action_shortcuts, "F1")

        recent = page("recent", "Recent Files")
        self._menu_recent_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        recent.pack_start(self._menu_recent_box, False, False, 0)

        review = page("review", "Review & Agent")
        self._menu_mark_reviewed = self._add_menu_action(
            review, pop, "Mark reviewed", self.action_mark_reviewed
        )
        self._menu_since_reviewed = self._add_menu_action(
            review, pop, "Since reviewed", self.action_since_reviewed
        )
        self._add_menu_action(review, pop, "Visual Diff…", self.action_open_diff_picker, "Ctrl+D")
        self._menu_add_comment = self._add_menu_action(
            review, pop, "Add Review Comment", self.action_add_comment, "Ctrl+Shift+M"
        )
        self._menu_excerpt = self._add_menu_action(
            review, pop, "Add selection to note…", self.action_add_excerpt
        )
        self._menu_export_reviews = self._add_menu_action(
            review, pop, "Export Review Comments…", self.action_export_reviews
        )
        separator(review)
        self._add_menu_action(review, pop, "Message Boards…", self.action_boards)
        self._agent_btn = self._add_menu_action(
            review, pop, "Ask Local Agent…", self.action_ask_agent, "Ctrl+Shift+A"
        )

        view = page("view", "View")
        self._add_menu_action(view, pop, "Cycle Theme", self.cycle_theme, "Ctrl+T")
        self._menu_status_bar_btn = Gtk.CheckButton(label="Show Status Bar")
        self._menu_status_bar_btn.set_active(self.config.status_bar_visible)
        self._menu_status_bar_btn.connect("toggled", self._on_status_bar_menu_toggled)
        view.pack_start(self._menu_status_bar_btn, False, False, 0)

        for box in (main, notes, clipboard, workspace, recent, review, view):
            box.show_all()
        pop.connect("show", self._refresh_recent_menu)
        return pop

    def _size_menu_page(self, _popover: Gtk.Popover, page: Gtk.ScrolledWindow) -> None:
        height = self.window.get_allocated_height() if self.window is not None else 500
        page.set_max_content_height(max(160, min(600, height - 96)))

    def _add_menu_action(
        self,
        box: Gtk.Box,
        popover: Gtk.Popover,
        title: str,
        callback: Callable[[], object],
        shortcut: str = "",
        *,
        subtitle: str = "",
    ) -> Gtk.Button:
        button = Gtk.Button()
        button.get_style_context().add_class("menu-action")
        button.get_accessible().set_name(title)
        if shortcut or subtitle:
            button.get_accessible().set_description(", ".join(filter(None, (subtitle, shortcut))))
        content = Gtk.Box(spacing=18)
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        label = Gtk.Label(label=title, xalign=0)
        button.caption = label
        if not subtitle:
            self._command_actions.append((button, callback, shortcut))
        labels.pack_start(label, False, False, 0)
        if subtitle:
            label.set_ellipsize(Pango.EllipsizeMode.END)
            sublabel = Gtk.Label(label=subtitle, xalign=0, ellipsize=Pango.EllipsizeMode.START)
            sublabel.get_style_context().add_class("menu-secondary")
            labels.pack_start(sublabel, False, False, 0)
        else:
            label.set_line_wrap(True)
        content.pack_start(labels, True, True, 0)
        if shortcut:
            hint = Gtk.Label(label=shortcut, xalign=1)
            hint.get_style_context().add_class("menu-secondary")
            content.pack_end(hint, False, False, 0)
        button.add(content)

        def activate(_button: Gtk.Button) -> None:
            popover.hide()
            callback()

        button.connect("clicked", activate)
        box.pack_start(button, False, False, 0)
        return button

    def _refresh_recent_menu(self, popover: Gtk.Popover) -> None:
        for child in self._menu_recent_box.get_children():
            child.destroy()

        existing = [Path(p) for p in self.config.recent_files if isfile(p)]
        for path in existing:
            try:
                parent = str(Path("~") / path.parent.relative_to(Path.home()))
            except ValueError:
                parent = str(path.parent)
            button = self._add_menu_action(
                self._menu_recent_box, popover, path.name,
                lambda path=path: self.open_file(str(path)),
                subtitle=parent,
            )
            button.set_tooltip_text(str(path))
        if not existing:
            label = Gtk.Label(label="No recent files", xalign=0, margin=8)
            label.get_style_context().add_class("menu-secondary")
            self._menu_recent_box.pack_start(label, False, False, 0)
        self._menu_recent_box.show_all()

    def _build_statusbar(self, root: Gtk.Box) -> None:
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        bar.get_style_context().add_class("mdv-statusbar")
        bar.set_size_request(-1, 26)
        self._statusbar = bar
        self._wide_status = False

        self._reading_stats = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        bar.pack_start(self._reading_stats, False, False, 0)
        self._cursor_lbl = Gtk.Label(label="", ellipsize=Pango.EllipsizeMode.END)
        self._position_btn = Gtk.Button(focus_on_click=False)
        self._position_btn.set_tooltip_text("Go to line (Ctrl+K then :)")
        self._position_btn.get_accessible().set_name("Go to line")
        self._position_btn.add(self._cursor_lbl)
        self._position_btn.connect("clicked", lambda *_: self.action_navigate(":"))
        bar.pack_start(self._position_btn, False, False, 0)
        self._section_btn = Gtk.Button(focus_on_click=False)
        self._section_btn.set_tooltip_text("Go to heading (Ctrl+K then #)")
        self._section_btn.get_accessible().set_name("Go to heading")
        heading = Gtk.Box(spacing=6)
        heading.add(Gtk.Image.new_from_icon_name("markveil-board-hash-symbolic", Gtk.IconSize.MENU))
        self._section_label = Gtk.Label(ellipsize=Pango.EllipsizeMode.END, max_width_chars=32)
        heading.add(self._section_label)
        self._section_btn.add(heading)
        self._section_btn.connect("clicked", lambda *_: self.action_navigate("#"))
        bar.pack_start(self._section_btn, False, False, 0)

        self._toast_lbl = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self._toast_lbl.get_style_context().add_class("status-message")
        bar.pack_start(self._toast_lbl, True, True, 0)

        zoom_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self._zoom_controls = zoom_box

        z_out = Gtk.Button(label="−")
        z_out.set_tooltip_text("Zoom Out (Ctrl+-)")
        z_out.get_accessible().set_name("Zoom out")
        z_out.connect("clicked", lambda _b: self.adjust_zoom(-0.1))
        zoom_box.pack_start(z_out, False, False, 0)

        self._zoom_reset_btn = Gtk.Button(
            label=f"{int(round(self.config.zoom_level * 100))}%"
        )
        self._zoom_reset_btn.set_tooltip_text("Reset Zoom (Ctrl+0)")
        self._zoom_reset_btn.get_accessible().set_description("Reset zoom")
        self._zoom_reset_btn.connect("clicked", lambda _b: self.set_zoom(1.0))
        zoom_box.pack_start(self._zoom_reset_btn, False, False, 0)

        z_in = Gtk.Button(label="+")
        z_in.set_tooltip_text("Zoom In (Ctrl++)")
        z_in.get_accessible().set_name("Zoom in")
        z_in.connect("clicked", lambda _b: self.adjust_zoom(0.1))
        zoom_box.pack_start(z_in, False, False, 0)
        bar.pack_end(zoom_box, False, False, 0)

        bar.show_all()
        bar.set_no_show_all(True)

        root.pack_end(bar, False, False, 0)

    # ------------------------------------------------------------------
    # Launch Options Dispatch & Wayland Deferred Clipboard
    # ------------------------------------------------------------------
    def _process_launch_options(self) -> None:
        opts = self.launch_options

        if opts.clipboard_project is not None:
            token, opts.clipboard_project = opts.clipboard_project, None
            self._open_clipboard_project(token)
            return

        if opts.diff_files:
            file_a, file_b = opts.diff_files
            tab = self.open_file(file_b, mode="preview", readonly=opts.readonly)
            if tab is None:
                tab = self.open_text_tab(
                    text="",
                    display_name=f"Diff: {Path(file_a).name} ↔ {Path(file_b).name}",
                    readonly=True,
                )
            self._apply_file_diff(tab, file_a, file_b, "unified")
            return

        if opts.git_diff_file:
            tab = self.open_file(
                opts.git_diff_file,
                mode="preview",
                watch=opts.watch,
                readonly=opts.readonly,
            )
            if tab is not None:
                self._apply_git_diff(tab, "unified")
            return

        if opts.clipboard:
            self._start_deferred_clipboard_launch()
            return

        if opts.clipboard_history_draft:
            self.open_text_tab(
                text=opts.stdin_text or "",
                display_name="Clipboard.md",
                mode="edit",
                clipboard_mode=True,
                clipboard_was_html=opts.clipboard_history_converted,
            )
            return

        if opts.stdin_text is not None:
            self.open_text_tab(
                text=opts.stdin_text,
                display_name=opts.stdin_label,
                mode=opts.mode,
                readonly=opts.readonly,
                line=opts.line,
                section=opts.section,
            )
            return

        if opts.files:
            # An ordinary first launch may come from Files. Restore unsaved work
            # before focusing the requested paths, just as on a launcher start.
            if self.get_flags() & Gio.ApplicationFlags.HANDLES_OPEN:
                self._restore_session()
            self._open_launch_files(opts)
            return

        if not (opts.quick or opts.readonly):
            self._restore_session()

    def _open_launch_files(self, opts: LaunchOptions) -> None:
        for idx, file_path in enumerate(opts.files):
            tab = self.open_file(
                file_path, mode=opts.mode, watch=opts.watch, readonly=opts.readonly,
                line=opts.line if idx == 0 else None,
                section=opts.section if idx == 0 else None,
            )
            if tab and opts.mode != "preview" and tab.view_mode != opts.mode:
                tab.set_view_mode(opts.mode)

    def _open_clipboard_project(self, token: str, *, embedded: bool = False) -> None:
        def unavailable() -> None:
            self.show_status_toast("Could not connect to the clipboard project.")

        connection = self.get_dbus_connection()
        if connection is None:
            unavailable()
            return
        self._project_documents.add(ProjectDocument(
            connection, token,
            lambda filename: self._add_tab(self._create_document_tab(
                display_name=filename, clipboard_project=True,
            )),
            self._present_project_document,
            unavailable, embedded=embedded, detached=self._project_documents.discard,
        ))

    def _present_project_document(self, tab: DocumentTab) -> None:
        if self.window is not None and self.notebook is not None:
            page = self.notebook.page_num(tab)
            if page >= 0:
                self._show_workspace("documents")
                self.notebook.set_current_page(page)
                present_window(self.window)

    def _release_project_document(self, tab: DocumentTab | None = None) -> None:
        for document in tuple(self._project_documents):
            document.release(tab)

    def _restore_session(self) -> None:
        assert self.notebook is not None
        try:
            snapshots = self._session_store.restore()
        except OSError as exc:
            self.show_status_toast(f"Could not restore the previous session: {exc}")
            return

        self._restoring_session = True
        selected_tab = None
        try:
            for snapshot in snapshots:
                active_tab = None
                for index, saved in enumerate(snapshot.tabs):
                    if saved.note_id:
                        tab = self._restore_note(saved)
                        if tab is None:
                            continue
                    else:
                        if saved.file_path and not isfile(saved.file_path):
                            if saved.text is None and not saved.resumed_members:
                                continue
                            saved = self._missing_parked_file(saved)
                        tab = self._add_tab(self._create_document_tab(restored=saved))
                    selected_tab = tab
                    if index == snapshot.active_tab:
                        active_tab = tab
                selected_tab = active_tab or selected_tab

            if selected_tab is not None:
                self.notebook.set_current_page(self.notebook.page_num(selected_tab))
        finally:
            self._restoring_session = False

    def _restore_note(self, saved: TabSnapshot) -> DocumentTab | None:
        try:
            note = self.note_store.get(saved.note_id)
        except OSError as exc:
            # Keep the session reference and its comments for the next launch.
            self._deferred_note_snapshots.append(saved)
            self.show_status_toast(f"Could not open Inbox note “{saved.display_name}”: {exc}")
            return None
        if note is None:
            message = f"“{saved.display_name}” was deleted from the Inbox."
            if not saved.comments:
                self.show_status_toast(message)
                return None
            tab = self._add_tab(self._create_document_tab(restored=replace(
                saved, note_id=None, file_path=None, text="", dirty=False,
                display_name=f"Reviews for {saved.display_name}",
            )))
            tab.show_notice(f"{message} Your review comments were recovered.", Gtk.MessageType.WARNING)
            return tab

        existing = self._find_note_tab(note.id)
        if existing is None:
            tab = self._create_document_tab(restored=replace(
                saved, text=note.body, display_name=note.title, dirty=False,
            ))
            tab.bind_note(self.note_store, note)
            return self._add_tab(tab)
        # Independent windows can snapshot separate reviews for the same note.
        comments = existing.review_session.list()
        for comment in saved.comments or ():
            if comment not in comments:
                if any(other.id == comment.id for other in comments):
                    comment = replace(comment, id=uuid4().hex)
                comments.append(comment)
        existing.review_session = ReviewSession(
            comments, has_unexported_changes=existing.has_unexported_comments() or saved.comments_dirty,
        )
        existing.resumed_members.update(saved.resumed_members or {})
        if saved.next_step:
            existing.show_next_step(saved.next_step)
        return existing

    @staticmethod
    def _missing_parked_file(saved: TabSnapshot) -> TabSnapshot:
        recovered = saved.text is not None or bool(saved.comments)
        message = (
            f"Recovered draft for {saved.file_path}." if recovered
            else f"File no longer exists at {saved.file_path}."
        )
        return replace(
            saved, file_path=None, watch_enabled=False, readonly=saved.readonly or not recovered,
            dirty=recovered, recovery_notice=message,
        )

    def park_documents(
        self, tabs: list[DocumentTab], name: str, next_step: str = "",
    ) -> Group | None:
        selected = set(tabs)
        ordered = [tab for tab in self.get_all_tabs() if tab in selected]
        if not ordered or set(ordered) != selected or any(self._park_unavailable(tab) for tab in ordered):
            self.show_status_toast("Select open documents that are available to park.")
            return None
        for tab in ordered:
            if tab.note_binding and not self._flush_note(tab):
                return None
        active = self.get_active_tab()
        active_index = ordered.index(active) if active in selected else 0
        snapshots = [tab.snapshot(flush_note=False) for tab in ordered]
        captured = [(tab.edit_generation, tab.get_text()) for tab in ordered]
        try:
            group = self.parked_work.park(name, next_step, snapshots, active_index)
        except (OSError, ValueError) as exc:
            self.show_status_toast(f"Could not park documents: {exc}")
            return None

        changed = 0
        for tab, saved, version in zip(ordered, snapshots, captured):
            if self.notebook.page_num(tab) < 0:
                continue
            if (self._park_unavailable(tab) or tab.snapshot(flush_note=False) != saved
                    or (tab.edit_generation, tab.get_text()) != version):
                changed += 1
            else:
                self._remove_tab(tab)
        if changed:
            self.show_status_toast(f"Parked “{group.name}”. Changed documents stayed open.")
        else:
            self.show_status_toast(f"Parked “{group.name}”.")
        return group

    def resume_work(self, group_id: str) -> bool:
        assert self.notebook is not None
        claim = self._resumed_work.get(group_id)
        already_resumed = claim is not None
        if claim is None:
            try:
                claim = self.parked_work.claim(group_id)
            except BlockingIOError:
                self.show_status_toast("This group is open in another Markveil window.")
                return False
            except (OSError, ValueError, TypeError, KeyError) as exc:
                self.show_status_toast(f"Could not open parked work: {exc}")
                return False
        group = claim.group
        selected = self.get_active_tab()
        try:
            members = [
                self._resume_member(group_id, member, reopen=not already_resumed)
                for member in group.members
            ]
        except (GLib.Error, OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            self.show_status_toast(f"Could not resume all documents: {exc}")
            return False
        else:
            self._resumed_work[group_id] = claim
        finally:
            if group_id not in self._resumed_work:
                claim.release()

        active = members[group.active_index] or next((tab for tab in members if tab), None)
        if active is not None:
            active.show_next_step(group.next_step)
            self.notebook.set_current_page(self.notebook.page_num(active))
        elif selected is not None:
            self.notebook.set_current_page(self.notebook.page_num(selected))
        self._schedule_session_save(_SESSION_SAVE_STRUCTURAL_MS)
        return True

    def _resume_member(
        self, group_id: str, saved: TabSnapshot, *, reopen: bool,
    ) -> DocumentTab | None:
        tabs = self.get_all_tabs()
        for tab in tabs:
            if tab.resumed_members.get(group_id) == saved.member_id:
                return tab
        if not reopen:
            return None

        note = self.note_store.get(saved.note_id) if saved.note_id else None
        missing_file = saved.file_path and not isfile(saved.file_path)
        existing = next((
            tab for tab in tabs
            if tab.member_id == saved.member_id
            or (saved.file_path and tab.current_file == saved.file_path)
            or (saved.note_id and tab.note_binding and tab.note_binding.note_id == saved.note_id)
        ), None)
        if existing is not None:
            current = existing.snapshot(flush_note=False)
            expected_text = note.body if note is not None else saved.text
            if (
                not missing_file and not self._park_unavailable(existing)
                and current.file_path == saved.file_path and current.note_id == saved.note_id
                and current.comments == saved.comments and current.comments_dirty == saved.comments_dirty
                and current.dirty == saved.dirty and current.readonly == saved.readonly
                and current.disk_digest == saved.disk_digest
                and (expected_text is None or existing.get_text() == expected_text)
            ):
                existing.set_view_mode(saved.view_mode)
                existing.set_watch_enabled(saved.watch_enabled)
                existing.restore_cursor(saved.cursor_line, saved.cursor_column)
                existing.resumed_members[group_id] = saved.member_id
                return existing

        restored = saved
        if missing_file:
            restored = self._missing_parked_file(saved)
        elif saved.note_id and note is None:
            restored = replace(
                saved, note_id=None, text="", readonly=not saved.comments,
                recovery_notice=f"“{saved.display_name}” was deleted from the Inbox.",
            )
        elif existing is not None:
            text = note.body if note else saved.text
            if saved.file_path and text is None:
                text = Path(saved.file_path).read_text(encoding="utf-8", errors="replace")
            restored = replace(
                saved, note_id=None, file_path=None, text=text, dirty=True, watch_enabled=False,
                recovery_notice=f"Recovered the parked version of {saved.file_path or saved.display_name}.",
            )
        elif note is not None:
            restored = replace(saved, text=note.body, display_name=note.title)
        if existing is not None:
            restored = replace(restored, member_id=None)
        tab = self._create_document_tab(restored=restored)
        if restored.note_id and note is not None:
            tab.bind_note(self.note_store, note)
            tab.restore_cursor(saved.cursor_line, saved.cursor_column)
        tab.resumed_members[group_id] = saved.member_id
        return self._add_tab(tab)

    def _start_deferred_clipboard_launch(self) -> None:
        """Open Clipboard Studio cleanly under Wayland by deferring read until focus/map."""
        tab = self.open_text_tab(
            text="",
            display_name="Clipboard.md",
            mode="preview",
            clipboard_mode=True,
            clipboard_was_html=False,
        )
        self._cancel_pending_clipboard()
        self._pending_clipboard_tab = tab
        self._pending_clipboard_attempts = 0

        if self.window is not None:
            self._pending_clipboard_focus_hid = self.window.connect(
                "focus-in-event", self._on_startup_clipboard_focus
            )
        GLib.idle_add(self._attempt_startup_clipboard_read)

    def _cancel_pending_clipboard(self) -> None:
        if self._pending_clipboard_timer:
            GLib.source_remove(self._pending_clipboard_timer)
            self._pending_clipboard_timer = 0
        if self._pending_clipboard_focus_hid and self.window is not None:
            try:
                self.window.disconnect(self._pending_clipboard_focus_hid)
            except Exception:
                pass
        self._pending_clipboard_focus_hid = 0
        self._pending_clipboard_tab = None

    def _on_startup_clipboard_focus(
        self, _win: Gtk.Window, _event: Gdk.EventFocus
    ) -> bool:
        GLib.idle_add(self._attempt_startup_clipboard_read)
        return False

    def _attempt_startup_clipboard_read(self) -> bool:
        self._pending_clipboard_timer = 0
        tab = self._pending_clipboard_tab
        if tab is None or tab._cleaned_up:
            self._cancel_pending_clipboard()
            return False

        # If user already typed or loaded content into the tab, stop retrying
        if tab.get_text().strip():
            self._cancel_pending_clipboard()
            return False

        self._pending_clipboard_attempts += 1
        payload = read_clipboard_smart(prefer_html_convert=True, record_history=False)
        if payload.text:
            self._cancel_pending_clipboard()
            tab.load_clipboard_payload(
                payload.text, payload.was_html, record_history=True, mark_dirty=False
            )
            return False

        # Under Wayland seat focus can arrive slightly after map; retry briefly.
        if self._pending_clipboard_attempts < 4:
            delay_ms = 90 * self._pending_clipboard_attempts
            self._pending_clipboard_timer = GLib.timeout_add(
                delay_ms, self._attempt_startup_clipboard_read
            )
            return False

        self._cancel_pending_clipboard()
        tab.show_empty_clipboard_prompt()
        return False

    # ------------------------------------------------------------------
    # Tab Management
    # ------------------------------------------------------------------
    def get_active_tab(self) -> DocumentTab | None:
        if self.notebook is None or self.notebook.get_n_pages() == 0:
            return None
        page = self.notebook.get_nth_page(self.notebook.get_current_page())
        return page if isinstance(page, DocumentTab) else None

    def get_all_tabs(self) -> list[DocumentTab]:
        if self.notebook is None:
            return []
        tabs: list[DocumentTab] = []
        for idx in range(self.notebook.get_n_pages()):
            page = self.notebook.get_nth_page(idx)
            if isinstance(page, DocumentTab):
                tabs.append(page)
        return tabs

    def _compare_document_rows(self, left: Gtk.ListBoxRow, right: Gtk.ListBoxRow) -> int:
        return self.notebook.page_num(left.document) - self.notebook.page_num(right.document)

    def _activate_document(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        self.notebook.set_current_page(self.notebook.page_num(row.document))
        self._return_to_document()

    def _document_label(self, tab: DocumentTab) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        icon = DocumentGlyph(tab.current_file)
        box.pack_start(icon, False, False, 0)
        title = Gtk.Label(xalign=0)
        title.glyph = icon
        title.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        title.set_max_width_chars(26)
        if not self._tab_labels.get(tab):
            title.set_width_chars(10)
        box.pack_start(title, True, True, 0)
        dot = Gtk.Label(label="•")
        dot.get_style_context().add_class("unsaved-dot")
        dot.set_tooltip_text("Unsaved changes")
        dot.set_no_show_all(True)
        box.pack_start(dot, False, False, 0)
        close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        close.get_style_context().add_class("document-close")
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.set_tooltip_text("Close document (Ctrl+W)")
        close.get_accessible().set_name("Close document")
        close.set_focus_on_click(False)
        close.connect("clicked", lambda _button: self.close_tab(tab))
        box.pack_end(close, False, False, 0)
        self._tab_labels.setdefault(tab, []).append((title, dot))
        box.show_all()
        return box

    def _add_tab(self, tab: DocumentTab) -> DocumentTab:
        assert self.notebook is not None and self.sidebar is not None
        self._show_workspace("documents")
        self._return_to_document()
        label_box = self._document_label(tab)
        page_idx = self.notebook.append_page(tab, label_box)
        row = DocumentRow(tab, self._document_label(tab), self.notebook.reorder_child)
        self._document_rows[tab] = row
        self.sidebar.documents.add(row)
        row.show_all()
        self.notebook.set_tab_reorderable(tab, True)
        tab.show_all()
        self.notebook.set_current_page(page_idx)
        self._content_stack.set_visible_child_name("tabs")
        self._update_notebook_tab_bar()
        # Select the page before Edit grabs focus, or GTK can leave it on the tab strip.
        tab.set_view_mode(tab.view_mode, rerender=False, notify=False)
        self._update_tab_label(tab)
        self._sync_chrome_visibility()
        self._sync_ui_for_active_tab()
        if not (tab.clipboard_mode and tab.current_file is None):
            self._schedule_session_save(_SESSION_SAVE_STRUCTURAL_MS)
        return tab

    def _update_notebook_tab_bar(self) -> None:
        if self.notebook is not None:
            self.sidebar.set_document_count(self.notebook.get_n_pages())
            use_strip = self.quick_mode or not self.sidebar.get_visible()
            pages = self.notebook.get_n_pages()
            if pages in (1, 2):
                # Use the available row for a single title, then let GTK
                # distribute space across tabs when the next one opens.
                first = self.notebook.get_nth_page(0)
                if self.notebook.child_get_property(first, "tab-expand") != (pages == 1):
                    self.notebook.child_set_property(first, "tab-expand", pages == 1)
            # At compact sizes even one file needs a visible name and dirty dot.
            single_in_header = pages == 1 and self._location.get_visible()
            self.notebook.set_show_tabs(use_strip and pages > 0 and not single_in_header)
            self._new_btn.set_visible(use_strip and single_in_header)

    def _refresh_tab_titles(self) -> None:
        self._tab_paths = {tab: tab.current_file for tab in self._tab_labels}
        self._file_titles = _file_labels({path for path in self._tab_paths.values() if path})
        for tab in self._tab_labels:
            self._update_tab_label(tab)

    def _tab_title(self, tab: DocumentTab) -> str:
        return self._file_titles.get(tab.current_file, tab.display_name)

    def _update_tab_label(self, tab: DocumentTab) -> None:
        if tab not in self._tab_labels:
            return
        if tab not in self._tab_paths or self._tab_paths[tab] != tab.current_file:
            self._refresh_tab_titles()
            return
        title = self._tab_title(tab)
        for label, dot in self._tab_labels.get(tab, ()):
            label.glyph.set_document(tab.current_file, note=tab.note_binding, clipboard=tab.clipboard_mode,
                                     diff=tab.diff_active)
            label.set_text(title)
            label.set_tooltip_text(tab.current_file or tab.display_name)
            dot.set_visible(tab.dirty)
        row = self._document_rows.get(tab)
        if row is not None:
            row.get_accessible().set_name(title)
            description = [tab.current_file] if tab.current_file else []
            if tab.dirty:
                description.append("Unsaved changes")
            description.append("Drag or press Alt+Up or Alt+Down to move this tab.")
            row.get_accessible().set_description("\n".join(description))

    def open_file(
        self,
        file_path: str,
        *,
        mode: str = "preview",
        watch: bool = False,
        readonly: bool = False,
        line: int | None = None,
        section: str | None = None,
    ) -> DocumentTab | None:
        resolved = str(Path(file_path).expanduser().resolve())
        if not Path(resolved).is_file():
            self.show_status_toast(f"File not found: {file_path}")
            return None

        # Focus existing tab if already open
        if self.notebook is not None:
            for idx, existing in enumerate(self.get_all_tabs()):
                if existing.current_file == resolved:
                    self._show_workspace("documents")
                    self._return_to_document()
                    self.notebook.set_current_page(idx)
                    if section:
                        anchor = _parse_line_anchor(section)
                        if anchor:
                            existing.scroll_to_line(*anchor)
                        else:
                            existing.scroll_to_slug(section)
                    if line:
                        existing.scroll_to_line(line)
                    if watch and not existing.watch_enabled:
                        existing.set_watch_enabled(True)
                    return existing

        tab = self._create_document_tab(
            file_path=resolved,
            view_mode=mode,
            readonly=readonly,
            watch_enabled=watch,
            initial_line=line,
            initial_section=section,
        )
        self._record_recent_file(resolved)
        return self._add_tab(tab)

    def open_text_tab(
        self,
        *,
        text: str,
        display_name: str = "Untitled.md",
        mode: str = "preview",
        readonly: bool = False,
        clipboard_mode: bool = False,
        clipboard_was_html: bool = False,
        line: int | None = None,
        section: str | None = None,
    ) -> DocumentTab:
        tab = self._create_document_tab(
            initial_text=text,
            display_name=display_name,
            view_mode=mode,
            readonly=readonly,
            clipboard_mode=clipboard_mode,
            clipboard_was_html=clipboard_was_html,
            initial_line=line,
            initial_section=section,
        )
        return self._add_tab(tab)

    def _find_note_tab(self, note_id: str) -> DocumentTab | None:
        for tab in self.get_all_tabs():
            if tab.note_binding and tab.note_binding.note_id == note_id:
                return tab
        return None

    def _refresh_active_note(self, *_args) -> None:
        tab = self.get_active_tab()
        if tab and tab.note_binding:
            tab.refresh_note()

    def open_note(
        self, note_id: str, *, mode: str = "edit", line: int | None = None, section: str | None = None,
    ) -> DocumentTab | None:
        existing = self._find_note_tab(note_id)
        if existing is not None:
            self._show_workspace("documents")
            if existing is self.get_active_tab():
                existing.refresh_note()
            else:
                self.notebook.set_current_page(self.notebook.page_num(existing))
            return existing
        try:
            note = self.note_store.get(note_id)
        except OSError as exc:
            self.show_status_toast(f"Could not open the Inbox note: {exc}")
            return None
        if note is None:
            self.show_status_toast("This note was deleted from the Inbox.")
            return None
        tab = self._create_document_tab(
            initial_text=note.body, display_name=note.title, view_mode=mode,
            initial_line=line, initial_section=section,
        )
        tab.bind_note(self.note_store, note)
        return self._add_tab(tab)

    def action_add_excerpt(self) -> None:
        tab = self.get_active_tab()
        if tab:
            tab.request_add_excerpt()

    def _backlink_source(self):
        tab = self.get_active_tab()
        if tab is None:
            return None
        source = tab.note_binding.note_id if tab.note_binding else tab.current_file
        return (self.note_store, source, tab.get_text()) if source else None

    def _review_excerpt(self, excerpt) -> None:
        try:
            notes = self.note_store.list_recent()
        except OSError as exc:
            self.show_status_toast(f"Could not read destination notes: {exc}")
            return
        dialog = ExcerptDialog(self.window, excerpt, notes)
        operation_id, new_note_id = str(uuid4()), str(uuid4())
        try:
            while dialog.run() == Gtk.ResponseType.ACCEPT:
                destination = dialog.notes.get(dialog.destination.get_active_id())
                note_id = destination.id if destination else new_note_id
                tab = self._find_note_tab(note_id)
                if tab and not self._flush_note(tab):
                    dialog.message.set_text("Resolve the open note’s edits or select another destination.")
                    continue
                try:
                    saved = self.note_store.append_excerpt(
                        operation_id, note_id, destination.revision if destination else None,
                        replace(excerpt, observation=dialog.get_observation()),
                    )
                except NoteConflict:
                    try:
                        dialog.set_notes(self.note_store.list_recent())
                    except OSError as exc:
                        dialog.message.set_text(f"Could not reload the destination: {exc}")
                        continue
                    if note_id in dialog.notes:
                        dialog.message.set_text("The destination changed. Review its text and confirm again.")
                    else:
                        dialog.message.set_text("The destination was deleted. Choose where to save the excerpt.")
                    continue
                except (OSError, ValueError) as exc:
                    dialog.message.set_text(f"Could not add the selection: {exc}")
                    continue
                tab = self._find_note_tab(saved.id)
                if tab:
                    tab.bind_note(self.note_store, saved)
                self.sidebar.refresh_backlinks()
                self.show_status_toast(f"Added selection to “{saved.title}”.")
                return
        finally:
            dialog.destroy()

    def _remember_split(self, ratio: float) -> None:
        if self.config.split_ratio != ratio:
            self.config.split_ratio = ratio
            self._schedule_config_save()

    def _create_document_tab(self, **document_options) -> DocumentTab:
        return DocumentTab(
            theme_id=self.resolved_theme,
            zoom_level=self.config.zoom_level,
            allow_remote_images=self.config.allow_remote_images,
            vim_enabled=self.config.vim_navigation,
            vim_editing=self.config.vim_editing,
            custom_css=self.custom_css,
            split_ratio=self.config.split_ratio,
            on_split_resized=self._remember_split,
            on_state_changed=self._on_tab_state_changed,
            on_buffer_edited=self._on_tab_buffer_edited,
            on_split_edit=self._on_tab_split_edit,
            on_heading_changed=self._on_tab_heading_changed,
            on_cursor_changed=self._on_tab_cursor_changed,
            on_open_file_request=self._on_tab_open_file_request,
            on_always_allow_remote=self._on_always_allow_remote,
            on_comment_added=self._on_tab_comment_added,
            on_open_comment=None if self.quick_mode else self._open_review_marker,
            on_add_excerpt=self._review_excerpt,
            on_open_note=self.open_note,
            on_status_message=self.show_status_toast,
            on_confirm_leave=self._confirm_leave_tab,
            on_file_navigated=self._on_tab_file_navigated,
            on_document_replaced=self._release_project_document,
            **document_options,
        )

    def _record_recent_file(self, resolved_path: str) -> None:
        add_recent_file(self.config, resolved_path)
        self._schedule_config_save()

    def _confirm_leave_tab(self, tab: DocumentTab, *, closing: bool = False) -> bool:
        """Confirm discarding/saving unsaved edits or unexported review comments."""
        verb = "closing" if closing else "navigating away"
        if tab.note_binding:
            if not self._flush_note(tab):
                return False
        elif tab.dirty:
            resp = prompt_discard_changes(
                self.window,
                f"Save changes to “{tab.display_name}” before {verb}?",
                "Your unsaved edits will be lost if you continue without saving.",
                "Save",
            )
            if resp == Gtk.ResponseType.CANCEL:
                return False
            if resp == Gtk.ResponseType.YES and not self._save_tab(tab):
                return False

        if tab.has_unexported_comments():
            resp = prompt_discard_changes(
                self.window,
                f"Export review comments for “{tab.display_name}” before {verb}?",
                "You have unexported review comments that will be lost if discarded.",
                "Export…",
            )
            if resp == Gtk.ResponseType.CANCEL:
                return False
            if resp == Gtk.ResponseType.YES:
                if self.sidebar is None:
                    return False
                self.sidebar.update_comments(
                    tab.review_session.list(),
                    tab.current_file,
                    has_active_document=True,
                )
                saved = self.sidebar.export_review_dialog(self.window)
                if not saved:
                    return False
                tab.mark_comments_exported()
        return True

    def close_tab(self, tab: DocumentTab, *, force: bool = False) -> bool:
        if self.notebook is None:
            return False
        if tab.note_binding or (not force and (tab.dirty or tab.has_unexported_comments())):
            if not self._confirm_leave_tab(tab, closing=True):
                return False
        if self.notebook.page_num(tab) < 0:
            return False
        # Store only a reference. Parked tabs, temporary clips and discarded edits
        # must never leak into the reopen history.
        if (tab.current_file or tab.note_binding) and not tab.clipboard_project:
            self._closed_tabs.append(_ClosedTab(
                tab.current_file, tab.note_binding.note_id if tab.note_binding else None,
                tab.view_mode, tab.readonly, tab.cursor_line, tab.cursor_col - 1,
                tab.active_heading_slug if tab.view_mode == "preview" else "",
            ))
        return self._remove_tab(tab)

    def action_reopen_tab(self) -> None:
        while self._closed_tabs:
            item = self._closed_tabs.pop()
            self._menu_reopen.set_sensitive(bool(self._closed_tabs))
            line = None if item.heading else item.line
            if item.note_id:
                if self._find_note_tab(item.note_id):
                    continue
                tab = self.open_note(item.note_id, mode=item.mode, line=line, section=item.heading or None)
            elif item.path and Path(item.path).is_file():
                if any(t.current_file == item.path for t in self.get_all_tabs()):
                    continue
                tab = self.open_file(
                    item.path, mode=item.mode, readonly=item.readonly,
                    line=line, section=item.heading or None,
                )
            else:
                continue
            if tab:
                if item.mode != "preview":
                    tab.restore_cursor(item.line, item.column)
                return
        self.show_status_toast("No closed documents to reopen")

    def _remove_tab(self, tab: DocumentTab) -> bool:
        page_num = self.notebook.page_num(tab)
        if page_num < 0:
            return False
        if tab is self._pending_clipboard_tab:
            self._cancel_pending_clipboard()
        self._release_project_document(tab)
        tab.cleanup()
        self._tab_labels.pop(tab, None)
        self._document_rows.pop(tab).destroy()
        self.notebook.remove_page(page_num)
        tab.destroy()
        self._refresh_tab_titles()
        self._update_notebook_tab_bar()

        if self.notebook.get_n_pages() == 0:
            self._show_welcome()

        self._sync_chrome_visibility()
        self._sync_ui_for_active_tab()
        if not (tab.clipboard_mode and tab.current_file is None):
            self._schedule_session_save(_SESSION_SAVE_STRUCTURAL_MS)
        return True

    # ------------------------------------------------------------------
    # Theme & Zoom
    # ------------------------------------------------------------------
    @staticmethod
    def _on_css_parsing_error(
        _provider: Gtk.CssProvider, section: Gtk.CssSection, error: GLib.Error
    ) -> None:
        line = section.get_start_line() + 1 if section is not None else 0
        print(
            f"[markveil] GTK CSS parse warning (line {line}): {error.message}",
            file=sys.stderr,
        )

    def _apply_theme_css(self) -> None:
        css = build_gtk_css(self.resolved_theme, self.config.zoom_level)
        if self._css_provider is None:
            self._css_provider = Gtk.CssProvider()
            self._css_provider.connect("parsing-error", self._on_css_parsing_error)
            screen = Gdk.Screen.get_default()
            if screen is not None:
                Gtk.StyleContext.add_provider_for_screen(
                    screen,
                    self._css_provider,
                    # GTK 3 resolves ties by provider order, even for a more
                    # specific selector. Keep the scoped editor canvas and
                    # syntax inks paired when the desktop reloads gtk.css.
                    Gtk.STYLE_PROVIDER_PRIORITY_USER + 1,
                )
        try:
            self._css_provider.load_from_data(css.encode("utf-8"))
            self._theme_btn.set_active_id(self.config.theme)
            if self.welcome_view is not None:
                self.welcome_view.horizon.theme_id = self.resolved_theme
                self.welcome_view.horizon.queue_draw()
            for window in Gtk.Window.list_toplevels():
                if isinstance(window, AskAgentDialog) and window.get_transient_for() is self.window:
                    window.apply_theme(self.resolved_theme)
            if "boards" in self._tools:
                self._tools["boards"].apply_theme(self.resolved_theme)
        except Exception as exc:
            print(f"[markveil] Failed to load GTK CSS: {exc}", file=sys.stderr)

    def _system_appearance_changed(self, *_args) -> None:
        self.system_dark = detect_system_dark()
        if (self.config.theme == "auto" and
                self.resolved_theme != resolve_theme_id("auto", self.system_dark)):
            self.set_theme("auto")

    def set_theme(self, theme_id: str) -> None:
        self.config.theme = theme_preference(theme_id)
        self.resolved_theme = resolve_theme_id(theme_id, system_dark=self.system_dark)
        self._apply_theme_css()
        for tab in self.get_all_tabs():
            tab.apply_theme(self.resolved_theme, rerender=True)
        self._schedule_config_save()

    def cycle_theme(self) -> None:
        try:
            idx = THEME_ORDER.index(self.resolved_theme)
        except ValueError:
            idx = -1
        next_theme = THEME_ORDER[(idx + 1) % len(THEME_ORDER)]
        self.set_theme(next_theme)
        self.show_status_toast(f"Theme: {THEMES[next_theme].name}")

    def set_zoom(self, zoom: float) -> None:
        clamped = round(max(0.5, min(3.0, float(zoom))), 2)
        self.config.zoom_level = clamped
        self._zoom_reset_btn.set_label(f"{int(round(clamped * 100))}%")
        self._apply_theme_css()
        for tab in self.get_all_tabs():
            tab.set_zoom_level(clamped)
        self._schedule_config_save()

    def adjust_zoom(self, delta: float) -> None:
        self.set_zoom(self.config.zoom_level + delta)

    # ------------------------------------------------------------------
    # Chrome & State Synchronization
    # ------------------------------------------------------------------
    def _show_workspace(self, name: str) -> None:
        if name == "home" and not self.get_active_tab():
            name = "documents"
        if name == self._workspace:
            return
        if self._navigator:
            self._navigator.close()
        if name not in ("home", "documents") and name not in self._tools:
            if name == "boards":
                from mdviewer.board_host import open_store
                from mdviewer.board_window import BoardPage

                page = BoardPage(open_store(), self.resolved_theme, self.config, self._schedule_config_save)
            else:
                from mdviewer.live_clipboard import ClipboardPage

                page = ClipboardPage(self)
            self._tools[name] = page
            self._workspaces.add_named(page, name)
            self._tool_actions.add_named(page.actions, name)
        if self._workspace != "clipboard":
            self._workspace_focus[self._workspace] = self.window.get_focus()
        self._workspace = name
        # Home uses the same library as a no-file launch. Leave the notebook
        # and every tab's focus, cursors, history and selection intact.
        if name == "home":
            self._show_welcome()
        elif name == "documents" and self.get_active_tab():
            self._content_stack.set_visible_child_name("tabs")
        self._workspaces.set_visible_child_name("documents" if name == "home" else name)
        self._workspace_tabs.set_active_id(name)
        if name in self._tools:
            self._tool_actions.set_visible_child_name(name)
        self._sync_chrome_visibility()
        self._sync_ui_for_active_tab()
        if name == "clipboard":
            self._tools[name].focus_search()
        else:
            focus = self._workspace_focus.pop(name, None)
            if focus and focus.get_mapped() and focus.get_toplevel() == self.window:
                focus.grab_focus()

    def _fit_header(self, width: int) -> None:
        documents = self._workspace == "documents"
        tab = self.get_active_tab() if documents else None
        active = tab is not None
        header = self.window.get_titlebar()
        style = header.get_style_context()
        if width < 700:
            style.add_class("compact")
        else:
            style.remove_class("compact")
        self._compact_header = width < 930 + 350 * (text_scale(header) - 1)
        self._mode_selector.set_compact(self._compact_header)
        self._watch_label.set_visible(not self._compact_header)
        self._rail.set_visible(width >= _RAIL_WIDTH and not self.quick_mode)
        self._workspace_chevron.set_visible(not self._rail.get_visible())
        name = next(label for key, label, _icon in _WORKSPACES if self._workspace == key)
        self._workspace_jump.set_tooltip_text(f"{name} · Switch workspace")
        self._workspace_title.set_text("Markveil" if documents else name)
        home = self._workspace == "home"
        has_document = self.get_active_tab() is not None
        self._workspace_tabs.set_home_visible(has_document)
        self._menu_home.set_visible(has_document)
        self._workspace_title.set_visible(not active and not home and (documents or width >= 620))
        self._return_button.set_visible(home and has_document)
        if home and has_document:
            filename = self._tab_title(self.get_active_tab())
            self._return_button.set_tooltip_text(f"Return to {filename} (Esc)")
            self._return_name.set_text(filename if width > 600 else "Back")
        self._open_btn.set_visible(active and width >= 520)
        header.props.spacing = 1 if width < 370 else 2 if width < 520 else 4
        self._directory.set_visible(active and width >= 1100 * text_scale(header)
                                    and bool(tab.current_file) and not self.quick_mode)
        self._location.set_visible(active and width >= 720)
        self._address.set_visible(self._location.get_visible())
        self._navigate_btn.set_visible(not active and width >= (690 if documents else 920) * text_scale(header))
        self._mode_selector.get_parent().set_visible(
            self._navigate_btn.get_visible() or self._mode_selector.get_visible())
        self._wide_status = width >= 670 * text_scale(header)
        self._sync_statusbar_visibility()
        can_save = active and not tab.readonly and not self.quick_mode
        can_watch = active and not self.quick_mode and bool(tab.current_file)
        self._save_btn.set_visible(can_save and (width >= 450 or (tab.dirty and width >= 330)))
        self._search_btn.set_visible(active and width >= 370)
        self._watch_btn.set_visible(can_watch and width >= 400)
        # Preserve the commands when the window buttons and three view modes
        # take up the available header width.
        self._menu_find.set_visible(active and not self._search_btn.get_visible())
        self._menu_save.set_visible(can_save and not self._save_btn.get_visible())
        self._menu_watch.set_visible(can_watch and not self._watch_btn.get_visible())
        if self._menu_watch.get_visible():
            label = "Stop watching" if tab.watch_enabled else "Watch file"
            self._menu_watch.caption.set_text(label)
            self._menu_watch.get_accessible().set_name(label)
        self._fit_sidebar(width, active)

    def _fit_sidebar(self, width: int, active: bool) -> None:
        if self.sidebar is None:
            return
        # A narrow window opens the navigator in place of the page. Its
        # temporary state never changes the desktop preference or width.
        compact = self._main_paned.single_pane(width)
        if not compact or not active:
            self._temporary_sidebar = False
        visible = active and not self.quick_mode and (
            self._temporary_sidebar if compact else self.config.sidebar_visible
        )
        self._adjusting_sidebar = True
        try:
            self._sidebar_btn.set_active(visible)
            self.sidebar.set_visible(visible)
            self._sheet.set_visible(not (compact and visible))
            # Preserve the full reading width on small windows. On desktop,
            # round the outer sheet independently of WebKit's own surface.
            framed = width >= 760
            self._sheet.set_margin_start(0 if not framed or visible else 8)
            self._sheet.set_margin_end(9 if framed else 0)
            self._sheet.set_margin_bottom(0 if not framed or (
                active and self.config.status_bar_visible and not self.quick_mode
            ) else 9)
            tab = self.get_active_tab() if active else None
            split = framed and tab and tab.view_mode == "split" and not tab.diff_active
            style = self._sheet.get_style_context()
            if split:
                style.add_class("split-sheet")
            else:
                style.remove_class("split-sheet")
            self._content_stack.set_margin_top(8 if framed and not split else 0)
            self._content_stack.set_margin_bottom(8 if framed and not split else 0)

        finally:
            self._adjusting_sidebar = False
        self._update_notebook_tab_bar()

    def _return_to_document(self) -> None:
        if self._temporary_sidebar:
            self._temporary_sidebar = False
            self._sync_chrome_visibility()

    def _sync_chrome_visibility(self) -> None:
        document = self._workspace == "documents"
        self._tool_actions.set_visible(self._workspace in self._tools)
        tab = self.get_active_tab() if document else None
        has_tab = tab is not None
        editing_controls = has_tab and not self.quick_mode and not tab.readonly
        self._sidebar_btn.set_visible(has_tab and not self.quick_mode)
        self._fit_header(self.window.get_size()[0] if self.window.get_mapped() else self.config.window_width)
        self._mode_selector.set_visible(editing_controls and not tab.diff_active)
        self._mode_selector.get_parent().set_visible(
            self._mode_selector.get_visible() or self._navigate_btn.get_visible())
        self._agent_btn.set_sensitive(has_tab and not self.quick_mode)
        self._menu_save_as.set_sensitive(has_tab and not tab.readonly)
        is_note = bool(tab and tab.note_binding)
        self._menu_save_as.set_visible(not is_note)
        self._menu_keep_note.set_visible(bool(tab and not is_note and not tab.current_file))
        self._menu_export_note.set_visible(is_note)
        self._menu_delete_note.set_visible(is_note)
        self._menu_print.set_sensitive(has_tab)
        self._menu_park.set_sensitive(has_tab)
        self._menu_reopen.set_sensitive(bool(self._closed_tabs))
        self._menu_paste_markdown.set_sensitive(has_tab and tab.can_paste_markdown)
        self._menu_paste_image.set_sensitive(has_tab and tab.can_paste_image)
        self._menu_copy_path.set_sensitive(has_tab and bool(tab.current_file))
        self._menu_mark_reviewed.set_sensitive(has_tab and tab.can_mark_reviewed)
        self._menu_since_reviewed.set_sensitive(has_tab and tab.reviewed_label is not None)
        self._menu_add_comment.set_sensitive(has_tab and not tab.diff_active)
        self._menu_excerpt.set_sensitive(has_tab and not tab.diff_active)
        self._menu_export_reviews.set_sensitive(has_tab and len(tab.review_session) > 0)
        self._menu_status_bar_btn.set_sensitive(not self.quick_mode)
        self._sync_statusbar_visibility()

    def _sync_statusbar_visibility(self) -> None:
        show_controls = (
            not self.quick_mode and self.config.status_bar_visible
            and self.get_active_tab() is not None and self._workspace == "documents"
        )
        self._reading_stats.set_visible(
            show_controls and bool(self._reading_stats.get_text()) and not self._toast_lbl.get_text()
        )
        self._zoom_controls.set_visible(show_controls)
        self._cursor_lbl.set_visible(show_controls and bool(self._cursor_lbl.get_text()))
        self._position_btn.set_visible(self._cursor_lbl.get_visible())
        self._section_btn.set_visible(show_controls and self._wide_status
                                      and bool(self._section_label.get_text()) and not self._toast_lbl.get_text())
        self._statusbar.set_visible(show_controls or bool(self._toast_lbl.get_text()))

    def _sync_section(self, tab: DocumentTab | None) -> None:
        title = ""
        if tab and not tab.diff_active and tab.headings:
            slug = tab.active_heading_slug
            title = next((h.text for h in tab.headings if h.slug == slug), "Headings")
        self._section_label.set_text(title)
        self._section_btn.get_accessible().set_description(title)
        self._sync_statusbar_visibility()

    def _sync_cursor_label(self, tab: DocumentTab | None) -> None:
        if tab is not None and tab.view_mode in ("edit", "split") and not tab.diff_active:
            position = f"Ln {tab.cursor_line}, Col {tab.cursor_col}"
            mode = tab.vim_editor.mode
            self._cursor_lbl.set_text(f"{mode.upper()}  ·  {position}" if mode else position)
        else:
            self._cursor_lbl.set_text("")
        self._sync_statusbar_visibility()

    def _sync_ui_for_active_tab(self) -> None:
        if self._workspace != "documents":
            name = next(label for key, label, _ in _WORKSPACES if key == self._workspace)
            self.window.set_title(f"{name} — Markveil")
            return
        tab = self.get_active_tab()
        self._suppress_ui_signals = True
        try:
            if tab is None:
                self.window.set_title("Markveil")
                self._directory.set_text("")
                self._location.set_text("Workspace")
                self._reading_stats.set_text("")
                self._location.set_tooltip_text(None)
                self._location.get_accessible().set_description("")
                self._sync_section(None)
                self._sync_cursor_label(None)
                self._save_btn.get_style_context().remove_class("suggested-action")
                self._watch_btn.set_active(False)
                if self.sidebar is not None:
                    self.sidebar.update_outline([], None)
                    self.sidebar.update_context(None)
                    self.sidebar.update_comments(
                        [], None, has_active_document=False
                    )
                return

            title = self._tab_title(tab) + (" (read-only)" if tab.readonly else "")
            window_title = f"{title} (unsaved)" if tab.dirty else title
            self.window.set_title(f"{window_title} — Markveil")
            location = tab.current_file
            parent = Path(location).parent if location else None
            self._directory.set_text(f"{parent.name}   /" if (
                parent and parent.name and title == tab.display_name
            ) else "")
            self._directory.set_tooltip_text(str(parent) if parent else None)
            self._location.set_text(title)
            if tab.note_binding:
                location = f"Inbox · Imported from Sublime: {tab.import_source}" if tab.import_source else "Inbox"
            self._location.set_tooltip_text(location)
            self._location.get_accessible().set_description("Unsaved changes" if tab.dirty else "")
            row = self._document_rows.get(tab)
            if row is not None:
                self.sidebar.documents.select_row(row)

            # Save button emphasis
            save_ctx = self._save_btn.get_style_context()
            self._save_btn.set_tooltip_text(
                "Save unsaved changes (Ctrl+S)" if tab.dirty else "Save (Ctrl+S)"
            )
            if tab.dirty and not tab.readonly:
                save_ctx.add_class("suggested-action")
            else:
                save_ctx.remove_class("suggested-action")

            self._mode_selector.set_active_id(tab.view_mode)

            self._watch_btn.set_active(tab.watch_enabled)
            if tab.view_mode == "preview" and not tab.diff_active and tab.get_file_kind() == "markdown":
                words = tab.reading_words
                unit = "word" if words == 1 else "words"
                self._reading_stats.set_text(f"{words:,} {unit}  ·  {(words + 199) // 200} min read")
            else:
                self._reading_stats.set_text("")
            self._sync_section(tab)
            self._sync_cursor_label(tab)

            # Sidebar updates
            if self.sidebar is not None:
                tab.sync_review_markers()
                self.sidebar.update_outline(tab.headings, tab.current_file)
                self.sidebar.set_active_heading(tab.active_heading_slug)
                self.sidebar.update_context(tab.get_context_report)
                self.sidebar.update_comments(
                    tab.review_session.list(),
                    tab.current_file,
                    has_active_document=not tab.diff_active,
                )
                self.sidebar.env_browser.set_project_context(tab.current_file)
        finally:
            self._suppress_ui_signals = False

    def show_status_toast(self, message: str) -> None:
        if not hasattr(self, "_toast_lbl"):
            return
        self._toast_lbl.set_text(message)
        self._toast_lbl.set_tooltip_text(message)
        self._sync_statusbar_visibility()
        if self._status_toast_timer:
            GLib.source_remove(self._status_toast_timer)
        self._status_toast_timer = GLib.timeout_add(3000, self._clear_status_toast)

    def _clear_status_toast(self) -> bool:
        self._status_toast_timer = 0
        if hasattr(self, "_toast_lbl"):
            self._toast_lbl.set_text("")
            self._toast_lbl.set_tooltip_text(None)
            self._sync_statusbar_visibility()
        return False

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_new_tab(self) -> None:
        self.open_text_tab(text="", mode="edit")

    def action_open_file(self) -> None:
        fc = Gtk.FileChooserNative.new(
            "Open Markdown or Technical File",
            self.window,
            Gtk.FileChooserAction.OPEN,
            "_Open",
            "_Cancel",
        )
        fc.set_select_multiple(True)

        md_filter = Gtk.FileFilter()
        md_filter.set_name("Markdown & Technical Files")
        for pat in (
            "*.md",
            "*.markdown",
            "*.mdown",
            "*.mkd",
            "*.mdx",
            "*.mdc",
            "*.rules",
            "*.json",
            "*.jsonc",
            "*.yaml",
            "*.yml",
            "*.toml",
            "*.diff",
            "*.patch",
            "*.mmd",
            "*.mermaid",
            "*.txt",
            "*.py",
            "*.sh",
            "*.js",
            "*.ts",
            "*.tsx",
        ):
            md_filter.add_pattern(pat)
        fc.add_filter(md_filter)

        all_filter = Gtk.FileFilter()
        all_filter.set_name("All Files")
        all_filter.add_pattern("*")
        fc.add_filter(all_filter)

        tab = self.get_active_tab()
        if tab and tab.current_file:
            parent = Path(tab.current_file).parent
            if parent.is_dir():
                fc.set_current_folder(str(parent))

        if fc.run() == Gtk.ResponseType.ACCEPT:
            for fname in fc.get_filenames():
                self.open_file(fname)
        fc.destroy()

    def action_clipboard_history(self) -> None:
        self._show_workspace("clipboard")

    def _park_unavailable(self, tab: DocumentTab) -> str:
        if any(doc.is_bound(tab) for doc in self._project_documents):
            return "This document is attached to a clipboard recording."
        if (tab.clipboard_mode or tab.clipboard_project) and not tab.current_file:
            return "This clipboard capture is temporary."
        return ""

    def _save_park_copy(self, tab: DocumentTab, parent: Gtk.Window) -> DocumentTab | None:
        chooser = Gtk.FileChooserNative.new(
            "Save a copy to park", parent, Gtk.FileChooserAction.SAVE, "_Save", "_Cancel",
        )
        chooser.set_do_overwrite_confirmation(True)
        chooser.set_current_name(f"{Path(tab.display_name).stem} copy.md")
        try:
            if chooser.run() != Gtk.ResponseType.ACCEPT or not chooser.get_filename():
                return None
            path = Path(chooser.get_filename()).resolve()
        finally:
            chooser.destroy()
        if any(t.current_file and Path(t.current_file).resolve() == path for t in self.get_all_tabs()):
            self.show_status_toast("Choose a separate file for the copy. This file is already open.")
            return None
        # The original recording can continue receiving clips while the chooser is open.
        saved = replace(tab.snapshot(), display_name=path.name, file_path=None, text=tab.get_text(),
                        clipboard_mode=False, clipboard_project=False, watch_enabled=False,
                        readonly=False, member_id=None, resumed_members=None)
        copy = self._create_document_tab(restored=saved)
        if not copy.save(str(path)):
            copy.cleanup()
            copy.destroy()
            self.show_status_toast(f"Could not save the copy to {path}.")
            return None
        self._record_recent_file(str(path))
        return self._add_tab(copy)

    def action_park_documents(self) -> None:
        from mdviewer.park_dialogs import choose_park_documents

        choices = choose_park_documents(
            self.window, self.get_all_tabs(), unavailable_reason=self._park_unavailable,
            save_copy=self._save_park_copy,
        )
        if choices:
            self.park_documents(*choices)

    def action_resume_work(self) -> None:
        from mdviewer.park_dialogs import choose_resume_work

        try:
            groups = self.parked_work.list_groups()
        except OSError as exc:
            self.show_status_toast(f"Could not list parked work: {exc}")
            return
        group_id = choose_resume_work(self.window, groups)
        if group_id:
            self.resume_work(group_id)

    def action_navigate(self, query: str = "") -> None:
        from mdviewer.navigator import Navigator

        if self._navigator is None:
            tab = self.get_active_tab()
            if tab and tab.source_view.has_focus():
                tab.vim_editor.interrupt()
            self._navigator = Navigator(self, _WORKSPACES)
            self._navigator.present(query)

    def action_boards(self) -> None:
        self._show_workspace("boards")

    def action_quick_note(self) -> None:
        from mdviewer.history_ipc import launch

        try:
            launch(["--quick-note"])
        except OSError as exc:
            self.show_status_toast(f"Could not open Quick Note: {exc}")

    def _show_notes_picker(self, *, inbox_only: bool) -> None:
        from mdviewer.notes_picker import NotesPicker

        picker = NotesPicker(self, inbox_only=inbox_only)
        # Mapping a new modal already raises it. A second request can reach
        # Mutter before the transient has a stacking position on Wayland.
        picker.show_all()
        picker.search.grab_focus()

    def action_find_notes(self) -> None:
        self._show_notes_picker(inbox_only=False)

    def action_open_inbox(self) -> None:
        self._show_notes_picker(inbox_only=True)

    def action_import_sublime(self) -> None:
        chooser = Gtk.FileChooserNative.new("Import Sublime workspace", self.window,
                                             Gtk.FileChooserAction.OPEN, "Preview", "Cancel")
        workspace_filter = Gtk.FileFilter()
        workspace_filter.set_name("Sublime workspace (*.sublime-workspace)")
        workspace_filter.add_pattern("*.sublime-workspace")
        chooser.add_filter(workspace_filter)
        try:
            path = chooser.get_filename() if chooser.run() == Gtk.ResponseType.ACCEPT else None
        finally:
            chooser.destroy()
        if path:
            self._preview_sublime_workspace(path)

    def _preview_sublime_workspace(self, path) -> None:
        from mdviewer.sublime_dialog import SublimeImportDialog
        from mdviewer.sublime_import import load_workspace

        try:
            workspace = load_workspace(path)
            history = self.note_store.import_history(workspace.identity)
        except (ValueError, OSError) as exc:
            error = Gtk.MessageDialog(transient_for=self.window, modal=True,
                                      message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.CLOSE,
                                      text="Could not preview the workspace")
            error.get_style_context().add_class("markveil-window")
            error.format_secondary_text(str(exc))
            fit_dialog_width(error)
            try:
                error.run()
            finally:
                error.destroy()
            return
        dialog = SublimeImportDialog(self.window, workspace, history, self.note_store)
        try:
            while dialog.run() == Gtk.ResponseType.ACCEPT:
                try:
                    imported, skipped = self.note_store.import_buffers(
                        workspace.identity, dialog.selected_buffers(),
                    )
                except (ValueError, OSError) as exc:
                    dialog.status.set_text(f"Could not import the selection: {exc}")
                    continue
                self.show_status_toast(f"Imported {imported} · skipped {skipped} previously imported.")
                break
        finally:
            dialog.destroy()

    def action_keep_in_inbox(self) -> bool:
        tab = self.get_active_tab()
        if tab is None or tab.note_binding or tab.current_file:
            return False
        selected = tab.source_buffer.get_selection_bounds()
        body = tab.source_buffer.get_text(*selected, True) if selected else tab.get_text()
        try:
            note = self.note_store.create(str(uuid4()), body)
        except (OSError, ValueError) as exc:
            tab.show_notice(f"Could not keep this draft: {exc}", Gtk.MessageType.ERROR)
            return False
        self.open_note(note.id)
        self.show_status_toast("Kept in Inbox")
        return True

    def _flush_note(self, tab: DocumentTab) -> bool:
        binding = tab.note_binding
        if binding.flush():
            return True
        if isinstance(binding.error, NoteConflict):
            return self._resolve_note_conflict(tab)
        tab.show_notice(f"Could not save to Inbox: {binding.error}. Press Ctrl+S to retry.",
                        Gtk.MessageType.ERROR)
        return False

    def _resolve_note_conflict(self, tab: DocumentTab) -> bool:
        try:
            stored = self.note_store.get(tab.note_binding.note_id)
        except OSError as exc:
            tab.show_notice(f"Could not read the current note: {exc}", Gtk.MessageType.ERROR)
            return False
        dialog = Gtk.MessageDialog(
            transient_for=self.window, modal=True, message_type=Gtk.MessageType.WARNING,
            text="This note changed in another window." if stored else "This Inbox note was deleted.",
        )
        dialog.get_style_context().add_class("markveil-window")
        dialog.format_secondary_text("Your text is still open in this tab.")
        dialog.add_button("Keep editing", Gtk.ResponseType.CANCEL)
        if stored:
            dialog.add_button("Reload stored version", Gtk.ResponseType.APPLY)
        dialog.add_button("Save as a new note", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        fit_dialog_width(dialog)
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.ACCEPT:
            try:
                stored = self.note_store.create(str(uuid4()), tab.get_text())
            except (OSError, ValueError) as exc:
                tab.show_notice(f"Could not create the new note: {exc}", Gtk.MessageType.ERROR)
                return False
        elif response == Gtk.ResponseType.APPLY:
            try:
                stored = self.note_store.get(tab.note_binding.note_id)
            except OSError as exc:
                tab.show_notice(f"Could not reload the note: {exc}", Gtk.MessageType.ERROR)
                return False
            if stored is None:
                tab.show_notice("The note was deleted. Press Ctrl+S to save a new note.",
                                Gtk.MessageType.WARNING)
                return False
        else:
            return False
        tab.bind_note(self.note_store, stored)
        return True

    def action_delete_note(self) -> bool:
        tab = self.get_active_tab()
        if tab is None or tab.note_binding is None:
            return False
        binding = tab.note_binding
        if not self._confirm_leave_tab(tab, closing=True) or tab.note_binding is not binding:
            return False
        dialog = Gtk.MessageDialog(
            transient_for=self.window, modal=True, message_type=Gtk.MessageType.QUESTION,
            text=f"Move “{tab.display_name}” to Trash?",
        )
        dialog.get_style_context().add_class("markveil-window")
        dialog.format_secondary_text("Restore the note at any time from Notes → Trash.")
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Move to Trash", Gtk.ResponseType.ACCEPT).get_style_context().add_class("destructive-action")
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        fit_dialog_width(dialog)
        response = dialog.run()
        dialog.destroy()
        if response != Gtk.ResponseType.ACCEPT:
            return False
        if not binding.delete():
            if isinstance(binding.error, NoteConflict):
                self._resolve_note_conflict(tab)
            else:
                tab.show_notice(f"Could not delete the note: {binding.error}", Gtk.MessageType.ERROR)
            return False
        binding.discard()
        tab.note_binding = None
        self.close_tab(tab, force=True)
        if binding.trash_revision is not None:
            self._last_trashed = (binding.note_id, binding.trash_revision)
            self._undo_trash.show()
        self.show_status_toast("Moved to Trash. Undo in the Notes menu.")
        return True

    def action_undo_trash(self) -> None:
        if self._last_trashed is None:
            return
        try:
            restored = self.note_store.restore(*self._last_trashed)
        except OSError as exc:
            self.show_status_toast(f"Could not restore the note. {exc}")
            if not isinstance(exc, NoteConflict):
                return
        else:
            self.open_note(restored.id)
        self._last_trashed = None
        self._undo_trash.hide()

    def action_trash(self) -> None:
        from mdviewer.trash import TrashDialog

        dialog = TrashDialog(self.window, self.note_store)
        try:
            dialog.run()
            if self._last_trashed and (dialog.restored and dialog.restored.id == self._last_trashed[0]
                                       or not any(n.id == self._last_trashed[0] for n in dialog.notes)):
                self._last_trashed = None
                self._undo_trash.hide()
        finally:
            dialog.destroy()
        if dialog.restored:
            self.open_note(dialog.restored.id)

    def action_paste_markdown(self) -> None:
        tab = self.get_active_tab()
        if tab:
            tab.paste_markdown()

    def action_paste_image(self) -> None:
        tab = self.get_active_tab()
        if tab:
            tab.paste_image()

    def action_open_clipboard(self) -> None:
        payload = read_clipboard_smart(prefer_html_convert=True, record_history=False)
        if payload.text:
            _clipboard_mod.record_clipboard_history(payload.text, was_html=payload.was_html, share=True)
            self.open_text_tab(
                text=payload.text,
                display_name="Clipboard.md",
                mode="preview",
                clipboard_mode=True,
                clipboard_was_html=payload.was_html,
            )
        else:
            tab = self.open_text_tab(
                text="",
                display_name="Clipboard.md",
                mode="edit",
                clipboard_mode=True,
                clipboard_was_html=False,
            )
            tab.show_empty_clipboard_prompt()

    def _open_clipboard_history_entry(self, text: str, was_html: bool) -> None:
        self.open_text_tab(
            text=text,
            display_name="Clipboard.md",
            mode="preview" if text else "edit",
            clipboard_mode=True,
            clipboard_was_html=was_html,
        )

    def _save_tab(self, tab: DocumentTab) -> bool:
        if tab.readonly:
            return False
        if tab.note_binding:
            return self._flush_note(tab)
        if tab.current_file:
            return tab.save()
        return self._save_tab_as(tab)

    def _save_tab_as(self, tab: DocumentTab) -> bool:
        if tab.readonly:
            return False
        fc = Gtk.FileChooserNative.new(
            "Export Markdown" if tab.note_binding else "Save Document As",
            self.window,
            Gtk.FileChooserAction.SAVE,
            "_Save",
            "_Cancel",
        )
        fc.set_do_overwrite_confirmation(True)
        if tab.current_file:
            p = Path(tab.current_file)
            fc.set_current_folder(str(p.parent))
            fc.set_current_name(p.name)
        elif tab.note_binding:
            name = tab.display_name.replace("/", "-").strip(". ") or "Note"
            fc.set_current_name(f"{name}.md")
        else:
            fc.set_current_name(tab.display_name or "Untitled.md")

        saved = False
        if fc.run() == Gtk.ResponseType.ACCEPT:
            fname = fc.get_filename()
            if fname:
                saved = tab.save(fname)
                if saved and not tab.note_binding:
                    self._record_recent_file(str(Path(fname).resolve()))
        fc.destroy()
        return saved

    def action_save(self) -> None:
        tab = self.get_active_tab()
        if tab is not None:
            self._save_tab(tab)

    def action_save_as(self) -> None:
        tab = self.get_active_tab()
        if tab is not None and not tab.readonly:
            self._save_tab_as(tab)

    def action_close_active_tab(self) -> None:
        tab = self.get_active_tab()
        if tab is not None:
            self.close_tab(tab)

    def action_cycle_view_mode(self) -> None:
        self._return_to_document()
        tab = self.get_active_tab()
        if tab is None or tab.readonly:
            return
        if tab.diff_active:
            tab.hide_diff_overlay()
            return
        idx = _VIEW_MODE_CYCLE.index(tab.view_mode)
        next_mode = _VIEW_MODE_CYCLE[(idx + 1) % len(_VIEW_MODE_CYCLE)]
        tab.set_view_mode(next_mode)

    def action_toggle_split(self) -> None:
        self._return_to_document()
        tab = self.get_active_tab()
        if tab is None or tab.readonly:
            return
        if tab.diff_active:
            tab.hide_diff_overlay()
        tab.set_view_mode("preview" if tab.view_mode == "split" else "split")

    def action_reload(self) -> None:
        tab = self.get_active_tab()
        if tab is not None:
            tab.reload_from_disk(highlight_changes=tab.watch_enabled)

    def action_toggle_sidebar(self) -> None:
        if self.quick_mode:
            return
        self._sidebar_btn.set_active(not self._sidebar_btn.get_active())

    def action_open_search(self, replace: bool = False) -> None:
        self._return_to_document()
        tab = self.get_active_tab()
        if tab is not None:
            tab.open_search(replace=replace)

    def action_toggle_watch(self) -> None:
        tab = self.get_active_tab()
        if tab is None:
            return
        tab.set_watch_enabled(not tab.watch_enabled)

    def action_add_comment(self) -> None:
        tab = self.get_active_tab()
        if tab is None:
            self.show_status_toast("Open a document first to add a review comment.")
            return
        if tab.diff_active:
            self.show_status_toast("Close the comparison to add a comment.")
            return
        tab.request_add_comment()

    def action_mark_reviewed(self) -> None:
        tab = self.get_active_tab()
        if tab is not None:
            tab.mark_reviewed()

    def action_since_reviewed(self) -> None:
        tab = self.get_active_tab()
        if tab is not None:
            tab.show_since_reviewed()

    def action_open_diff_picker(self) -> None:
        tab = self.get_active_tab()
        dlg = DiffPickerDialog(
            self.window,
            has_revisions=bool(tab and len(tab.revisions) >= 2),
            current_file=tab.current_file if tab else None,
            reviewed_label=tab.reviewed_label if tab else None,
        )
        if dlg.run() == Gtk.ResponseType.ACCEPT:
            sel = dlg.get_selection()
            source = sel["source"]
            mode = sel["mode"] or "unified"
            if source == "reviewed" and tab is not None:
                tab.show_since_reviewed(mode=mode)
            elif source == "revision" and tab is not None:
                tab.show_last_revision_diff(mode=mode)
            elif source == "git" and tab is not None:
                self._apply_git_diff(tab, mode)
            elif source == "files":
                fa = sel["file_a"]
                fb = sel["file_b"]
                if fa and fb:
                    target_tab = tab or self.open_text_tab(
                        text="",
                        display_name=f"Diff: {Path(fa).name} ↔ {Path(fb).name}",
                        readonly=True,
                    )
                    self._apply_file_diff(target_tab, fa, fb, mode)
        dlg.destroy()

    def _apply_git_diff(self, tab: DocumentTab, mode: str) -> None:
        if not tab.current_file:
            tab.show_notice("Save the file first to compare against Git HEAD.")
            return
        fp = tab.current_file

        def _regen(m: str):
            return diff_git_head(fp, revision="HEAD", mode=m)

        tab.show_diff_report(_regen(mode), "git", mode=mode, regenerate_fn=_regen)

    def _apply_file_diff(
        self, tab: DocumentTab, file_a: str, file_b: str, mode: str
    ) -> None:
        def _regen(m: str):
            return diff_files(file_a, file_b, mode=m)

        tab.show_diff_report(_regen(mode), "files", mode=mode, regenerate_fn=_regen)

    def action_ask_agent(self) -> None:
        if self.quick_mode:
            return
        tab = self.get_active_tab()
        if tab is None:
            self.show_status_toast("Open a document first to ask a local agent.")
            return
        AskAgentDialog(
            self.window,
            document_text=tab.get_text(),
            file_path=tab.current_file,
            theme_id=self.resolved_theme,
            preferred_agent=self.config.preferred_agent,
            on_open_in_tab=lambda name, md: self.open_text_tab(
                text=md, display_name=name, mode="preview"
            ),
            on_agent_selected=self._on_preferred_agent_selected,
        )

    def _on_preferred_agent_selected(self, backend_id: str) -> None:
        if backend_id and backend_id != self.config.preferred_agent:
            self.config.preferred_agent = backend_id
            self._schedule_config_save()

    def action_export_reviews(self) -> None:
        tab = self.get_active_tab()
        if tab is None or self.sidebar is None:
            return
        if len(tab.review_session) == 0:
            self.show_status_toast("No review comments to export yet.")
            return
        self.sidebar.export_review_dialog(self.window)

    def action_print(self) -> None:
        tab = self.get_active_tab()
        if tab is not None:
            tab.print_document(self.window)

    def action_copy_file_path(self) -> None:
        tab = self.get_active_tab()
        if tab and tab.current_file:
            ok = write_clipboard_text(tab.current_file)
            self.show_status_toast(
                f"Copied path: {tab.current_file}"
                if ok
                else "Failed to copy file path to clipboard"
            )
        else:
            self.show_status_toast("Current tab has no file path yet.")

    def action_preferences(self) -> None:
        dlg = PreferencesDialog(self.window, self.config)
        if dlg.run() == Gtk.ResponseType.ACCEPT:
            vals = dlg.get_values()
            prev_resolved = self.resolved_theme
            self.config.theme = str(vals["theme"])
            self.config.preferred_agent = str(vals.get("preferred_agent", "auto"))
            self.config.vim_navigation = bool(vals["vim_navigation"])
            self.config.vim_editing = bool(vals["vim_editing"])
            self.config.allow_remote_images = bool(vals["allow_remote_images"])
            self.config.status_bar_visible = bool(vals["status_bar_visible"])
            self.config.custom_css_path = str(vals["custom_css_path"])
            self.custom_css = _read_custom_css(self.config.custom_css_path)

            self.resolved_theme = resolve_theme_id(
                self.config.theme, system_dark=self.system_dark
            )
            theme_changed = self.resolved_theme != prev_resolved
            self._apply_theme_css()

            self._suppress_ui_signals = True
            try:
                self._menu_status_bar_btn.set_active(self.config.status_bar_visible)
            finally:
                self._suppress_ui_signals = False

            self._sync_chrome_visibility()

            for tab in self.get_all_tabs():
                prefs_changed = tab.apply_preferences(
                    vim_enabled=self.config.vim_navigation,
                    vim_editing=self.config.vim_editing,
                    allow_remote_images=self.config.allow_remote_images,
                    custom_css=self.custom_css,
                    rerender=False,
                )
                tab.apply_theme(self.resolved_theme, rerender=theme_changed and not prefs_changed)
                if prefs_changed:
                    tab.rerender_active_view()

            self._schedule_config_save()
        dlg.destroy()

    def action_shortcuts(self) -> None:
        dlg = ShortcutsDialog(self.window)
        dlg.run()
        dlg.destroy()

    def action_switch_tab(self, delta: int) -> None:
        self._return_to_document()
        if self.notebook is None:
            return
        n = self.notebook.get_n_pages()
        if n <= 1:
            return
        cur = self.notebook.get_current_page()
        self.notebook.set_current_page((cur + delta) % n)

    # ------------------------------------------------------------------
    # Signal Callbacks
    # ------------------------------------------------------------------
    def _on_sidebar_btn_toggled(self, btn: Gtk.ToggleButton) -> None:
        if self._suppress_ui_signals or self._adjusting_sidebar:
            return
        if self._main_paned.single_pane(self.window.get_size()[0]):
            self._temporary_sidebar = btn.get_active()
        else:
            self.config.sidebar_visible = btn.get_active()
            self._schedule_config_save()
        self._sync_chrome_visibility()

    def _on_mode_changed(self, mode: str) -> None:
        if self._suppress_ui_signals:
            return
        tab = self.get_active_tab()
        if tab is not None:
            self._return_to_document()
            tab.set_view_mode(mode)

    def _on_watch_btn_toggled(self, btn: Gtk.ToggleButton) -> None:
        if self._suppress_ui_signals:
            return
        tab = self.get_active_tab()
        if tab is not None:
            tab.set_watch_enabled(btn.get_active())

    def _on_status_bar_menu_toggled(self, btn: Gtk.CheckButton) -> None:
        if self._suppress_ui_signals:
            return
        self.config.status_bar_visible = btn.get_active()
        self._sync_chrome_visibility()
        self._schedule_config_save()

    def _on_notebook_switch_page(
        self, _nb: Gtk.Notebook, _page: Gtk.Widget, _page_num: int
    ) -> None:
        if self._navigator:
            self._navigator.close()
        self._refresh_active_note()
        self._sync_chrome_visibility()
        self._sync_ui_for_active_tab()
        self._schedule_session_save(_SESSION_SAVE_STRUCTURAL_MS)

    def _on_notebook_page_reordered(self, *_args) -> None:
        if self.sidebar is not None:
            self.sidebar.documents.invalidate_sort()
        self._schedule_session_save(_SESSION_SAVE_STRUCTURAL_MS)

    def _on_tab_state_changed(self, tab: DocumentTab) -> None:
        self._update_tab_label(tab)
        if tab is self.get_active_tab():
            self._sync_chrome_visibility()
            self._sync_ui_for_active_tab()
        if not (tab.clipboard_mode and tab.current_file is None):
            self._schedule_session_save(_SESSION_SAVE_STRUCTURAL_MS)

    def _on_tab_buffer_edited(self, tab: DocumentTab) -> None:
        if not (tab.clipboard_mode and tab.current_file is None):
            self._schedule_session_save(_SESSION_SAVE_DEBOUNCE_MS)

    def _on_tab_cursor_changed(self, tab: DocumentTab) -> None:
        if tab is self.get_active_tab():
            self._sync_cursor_label(tab)

    def _on_tab_split_edit(self, tab: DocumentTab) -> None:
        # Dirty state and cursor changes have their own notifications.
        if tab is self.get_active_tab():
            self._sync_section(tab)
            self.sidebar.update_outline(tab.headings, tab.current_file)
            self.sidebar.update_context(tab.get_context_report, defer=True)

    def _on_tab_heading_changed(self, tab: DocumentTab) -> None:
        if tab is self.get_active_tab():
            self._sync_section(tab)
            self.sidebar.set_active_heading(tab.active_heading_slug)

    def _on_tab_file_navigated(self, resolved_path: str) -> None:
        self._record_recent_file(resolved_path)

    def _on_tab_open_file_request(
        self, file_path: str, _new_tab: bool, section: str | None
    ) -> None:
        self.open_file(file_path, section=section)

    def _on_always_allow_remote(self) -> None:
        self.config.allow_remote_images = True
        self._schedule_config_save()

    def _open_review_marker(self, tab: DocumentTab, comment_id: str) -> None:
        if self._workspace == "documents" and tab is self.get_active_tab():
            self._on_tab_comment_added(tab)
            self.sidebar.focus_comment(comment_id)

    def _on_tab_comment_added(self, tab: DocumentTab) -> None:
        if not self.quick_mode and self.sidebar is not None:
            if not self.sidebar.get_visible():
                self.action_toggle_sidebar()
            self.sidebar.set_active_tab("comments")
        if not (tab.clipboard_mode and tab.current_file is None):
            self._schedule_session_save(_SESSION_SAVE_STRUCTURAL_MS)

    def _on_sidebar_heading_clicked(self, heading: HeadingItem) -> None:
        self._return_to_document()
        tab = self.get_active_tab()
        if tab is None:
            return
        tab.scroll_to_slug(heading.slug)
        if heading.line > 0:
            tab.jump_to_line(heading.line)

    def _on_sidebar_section_clicked(self, section: SectionStats) -> None:
        self._return_to_document()
        tab = self.get_active_tab()
        if tab is None:
            return
        title = (section.title or "").strip()
        if title == "(Preamble)" or section.line <= 1:
            tab.scroll_to_top()
            return

        # Resolve to exact HeadingItem slug by line first, then text
        matched: HeadingItem | None = None
        for h in tab.headings:
            if h.line == section.line:
                matched = h
                break
        if matched is None:
            needle = title.lower()
            for h in tab.headings:
                if h.text.strip().lower() == needle:
                    matched = h
                    break

        if matched is not None:
            tab.scroll_to_slug(matched.slug)
        else:
            tab.scroll_to_heading(title)

        if section.line > 0:
            tab.jump_to_line(section.line)

    def _on_sidebar_comment_clicked(self, comment: ReviewComment) -> None:
        self._return_to_document()
        tab = self.get_active_tab()
        if tab is not None:
            tab.scroll_to_comment(comment)

    def _on_sidebar_edit_comment(self, comment: ReviewComment) -> None:
        tab = self.get_active_tab()
        if tab is not None:
            tab.edit_review_comment(comment)

    def _on_sidebar_toggle_resolved(self, comment: ReviewComment) -> None:
        tab = self.get_active_tab()
        if tab and tab.review_session.update(comment.id, resolved=not comment.resolved):
            self._on_tab_state_changed(tab)

    def _on_sidebar_reattach_comment(self, comment: ReviewComment) -> None:
        tab = self.get_active_tab()
        if tab:
            tab.reattach_comment(comment)

    def _on_sidebar_delete_comment(self, comment_id: str) -> None:
        tab = self.get_active_tab()
        if tab is not None:
            tab.delete_review_comment(comment_id)

    def _on_sidebar_comments_exported(self, _filepath: str) -> None:
        tab = self.get_active_tab()
        if tab is not None:
            tab.mark_comments_exported()

    def _on_sidebar_tab_changed(self, tab_name: str) -> None:
        if (self.window and self.window.get_mapped() and self._main_paned.single_pane(self.window.get_size()[0])
                and self.get_active_tab() and not self.quick_mode and not self._temporary_sidebar):
            self.action_toggle_sidebar()
        if tab_name != self.config.sidebar_tab:
            self.config.sidebar_tab = tab_name
            self._schedule_config_save()

    def _on_sidebar_width_changed(self, paned: Gtk.Paned, _pspec: object) -> None:
        if (self._adjusting_sidebar or self._main_paned.allocating
                or not self.sidebar.get_visible() or self._temporary_sidebar):
            return
        pos = paned.get_position()
        if 140 <= pos <= 800 and pos != self.config.sidebar_width:
            self._main_paned.preferred_sidebar = self.config.sidebar_width = pos
            self._schedule_config_save()

    def _on_window_configure(
        self, win: Gtk.Window, _event: Gdk.EventConfigure
    ) -> bool:
        w, h = win.get_size()
        self._fit_header(w)
        # Live layout must also track sizes too small to persist below.
        if (
            w >= 400
            and h >= 300
            and (w != self.config.window_width or h != self.config.window_height)
        ):
            self.config.window_width = w
            self.config.window_height = h
            self._schedule_config_save()
        return False

    def _on_drag_data_received(
        self,
        _widget: Gtk.Widget,
        _context: Gdk.DragContext,
        _x: int,
        _y: int,
        selection_data: Gtk.SelectionData,
        _info: int,
        _timestamp: int,
    ) -> None:
        uris = selection_data.get_uris()
        for uri in uris:
            parsed = urlparse(uri)
            if parsed.scheme == "file":
                try:
                    path, _host = GLib.filename_from_uri(uri)
                except Exception:
                    path = url2pathname(unquote(parsed.path))
                if path and Path(path).is_file():
                    self.open_file(path)

    def _build_session_snapshot(self, *, flush_note: bool) -> SessionSnapshot:
        tabs = self.get_all_tabs()
        active = self.get_active_tab()
        restorable = [tab for tab in tabs if not tab.clipboard_mode or tab.current_file is not None]
        return SessionSnapshot(
            [tab.snapshot(flush_note=flush_note) for tab in restorable] + self._deferred_note_snapshots,
            restorable.index(active) if active in restorable else max(0, len(restorable) - 1),
        )

    def _cancel_session_timers(self) -> None:
        if self._session_save_timer:
            GLib.source_remove(self._session_save_timer)
            self._session_save_timer = 0
        if self._session_max_wait_timer:
            GLib.source_remove(self._session_max_wait_timer)
            self._session_max_wait_timer = 0

    def _schedule_session_save(self, delay_ms: int = _SESSION_SAVE_DEBOUNCE_MS) -> None:
        if (
            self._restoring_session
            or self._session_saved_on_exit
            or self._window_destroyed
            or self.notebook is None
        ):
            return
        self._session_dirty = True
        if self._session_save_timer:
            GLib.source_remove(self._session_save_timer)
        self._session_save_timer = GLib.timeout_add(
            delay_ms, self._flush_session_checkpoint_async
        )
        if not self._session_max_wait_timer:
            self._session_max_wait_timer = GLib.timeout_add(
                _SESSION_SAVE_MAX_WAIT_MS, self._flush_session_checkpoint_async
            )

    def _flush_session_checkpoint_async(self) -> bool:
        self._cancel_session_timers()
        if (
            self._session_saved_on_exit
            or self._window_destroyed
            or self.notebook is None
            or not self._session_dirty
        ):
            return False
        if any(tab._cleaned_up for tab in self.get_all_tabs()):
            return False
        self._session_dirty = False
        snapshot = self._build_session_snapshot(flush_note=False)
        self._session_store.checkpoint(snapshot)
        return False

    def _save_session_for_shutdown(self) -> None:
        """Flush unsaved session state without prompting on OS logout/signal."""
        self._cancel_session_timers()
        if self._session_saved_on_exit or self._window_destroyed or self.notebook is None:
            return
        tabs = self.get_all_tabs()
        if any(tab._cleaned_up for tab in tabs):
            return
        for tab in tabs:
            if tab.note_binding:
                try:
                    tab.note_binding.flush()
                except Exception as exc:
                    print(f"[markveil] Failed to flush note on shutdown: {exc}", file=sys.stderr)
        try:
            snapshot = self._build_session_snapshot(flush_note=False)
            self._session_store.save(snapshot)
        except OSError as exc:
            print(f"[markveil] Failed to save session on shutdown: {exc}", file=sys.stderr)
            return
        self._session_dirty = False
        self._session_saved_on_exit = True

    def _on_query_end(self, _app: Gtk.Application) -> None:
        self._save_session_for_shutdown()
        self._save_config_safe()

    def _on_unix_signal(self) -> bool:
        self._save_session_for_shutdown()
        self._save_config_safe()
        self.quit()
        return False

    def _on_window_destroy(self, _win: Gtk.Widget) -> None:
        self._window_destroyed = True
        self._cancel_session_timers()

    def _on_window_delete(self, _win: Gtk.Window, _event: Gdk.Event) -> bool:
        if self._session_saved_on_exit:
            return False
        if self._navigator:
            self._navigator.close()
        if "boards" in self._tools and self._tools["boards"].cancel_close():
            return True
        assert self.notebook is not None
        tabs = self.get_all_tabs()
        transient = [tab for tab in tabs if tab.clipboard_mode and tab.current_file is None]
        for tab in transient:
            if not self._confirm_leave_tab(tab, closing=True):
                return True
        for tab in tabs:
            if tab.note_binding and not self._flush_note(tab):
                self.notebook.set_current_page(self.notebook.page_num(tab))
                return True
        self._cancel_session_timers()
        try:
            snapshot = self._build_session_snapshot(flush_note=True)
            self._session_store.save(snapshot)
        except OSError as exc:
            self.show_status_toast(f"Could not save the session. Markveil is still open. {exc}")
            return True
        self._session_dirty = False
        for claim in self._resumed_work.values():
            try:
                claim.finish()
            except OSError as exc:
                claim.release()
                print(f"[markveil] Could not finish resumed work: {exc}", file=sys.stderr)
        self._resumed_work.clear()
        self._session_saved_on_exit = True
        self._cleanup_and_save()
        return False

    def do_shutdown(self) -> None:
        for source_id in self._unix_signal_ids:
            GLib.source_remove(source_id)
        self._unix_signal_ids.clear()
        try:
            if not self._session_saved_on_exit and not self._window_destroyed and self._session_dirty:
                self._save_session_for_shutdown()
            self._cleanup_and_save()
        finally:
            for claim in self._resumed_work.values():
                claim.release()
            self._resumed_work.clear()
            self._session_store.close()
            screen = Gdk.Screen.get_default()
            if self._css_provider is not None and screen is not None:
                Gtk.StyleContext.remove_provider_for_screen(screen, self._css_provider)
                self._css_provider = None
        Gtk.Application.do_shutdown(self)

    def _cleanup_and_save(self) -> None:
        self._cancel_session_timers()
        self._release_project_document()
        self._cancel_pending_clipboard()
        if self._status_toast_timer:
            GLib.source_remove(self._status_toast_timer)
            self._status_toast_timer = 0
        if self._config_save_timer:
            GLib.source_remove(self._config_save_timer)
            self._config_save_timer = 0
        for tab in list(self.get_all_tabs()):
            tab.cleanup()
        if not self._clipboard_flushed:
            self._clipboard_flushed = True
            self._flush_clipboard_on_exit()
        self._save_config_safe()
        self._config_dirty = False

    @staticmethod
    def _flush_clipboard_on_exit() -> None:
        try:
            _clipboard_mod.flush_clipboard()
        except Exception as exc:
            print(f"[markveil] Failed to flush clipboard: {exc}", file=sys.stderr)

    def _schedule_config_save(self, delay_ms: int = _CONFIG_SAVE_DEBOUNCE_MS) -> None:
        """Debounce disk writes so interactive toggles/resizes never stall on fsync."""
        self._config_dirty = True
        if self._config_save_timer:
            GLib.source_remove(self._config_save_timer)
        self._config_save_timer = GLib.timeout_add(delay_ms, self._flush_config_save)

    def _flush_config_save(self) -> bool:
        self._config_save_timer = 0
        if self._config_dirty:
            self._config_dirty = False
            self._save_config_safe()
        return False

    def _save_config_safe(self) -> None:
        try:
            save_window_config(self.config, self._saved_config)
            self._saved_config = deepcopy(self.config)
        except Exception as exc:
            print(f"[markveil] Failed to save config: {exc}", file=sys.stderr)

    # ------------------------------------------------------------------
    # Keyboard Shortcuts
    # ------------------------------------------------------------------
    def _paste_into_focused_input(self) -> bool:
        """Paste plain text into a focused editor or text input instead of opening Clipboard Studio."""
        focus = self.window.get_focus() if self.window is not None else None
        if isinstance(focus, (Gtk.Editable, Gtk.TextView)) and focus.get_mapped():
            if focus.is_sensitive() and focus.get_editable():
                focus.emit("paste-clipboard")
            return True
        return False

    def _on_key_press(self, _win: Gtk.Window, event: Gdk.EventKey) -> bool:
        state = event.state & Gtk.accelerator_get_default_mod_mask()
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        alt = bool(state & Gdk.ModifierType.MOD1_MASK)
        keyval = event.keyval
        key_lower = Gdk.keyval_to_lower(keyval)

        if self._navigator:
            return self._navigator.key_press(key_lower, state)
        if state == Gdk.ModifierType.CONTROL_MASK and key_lower == Gdk.KEY_k:
            self.action_navigate()
            return True
        if state == (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK) and key_lower == Gdk.KEY_p:
            self.action_navigate(">")
            return True
        if state == Gdk.ModifierType.MOD1_MASK and keyval == Gdk.KEY_Home:
            self._show_workspace("home")
            return True
        if self._workspace == "home":
            if keyval == Gdk.KEY_Escape and not state:
                self._show_workspace("documents")
                return True
            if ctrl and not alt and shift and key_lower in (Gdk.KEY_f, Gdk.KEY_v):
                (self.action_find_notes if key_lower == Gdk.KEY_f else self.action_open_clipboard)()
                return True
            if keyval == Gdk.KEY_F1 and not state:
                self.action_shortcuts()
                return True
        if self._temporary_sidebar and keyval == Gdk.KEY_Escape and not state:
            self._return_to_document()
            return True
        if state == Gdk.ModifierType.MOD1_MASK and keyval in (Gdk.KEY_1, Gdk.KEY_2, Gdk.KEY_3):
            self._show_workspace(("documents", "boards", "clipboard")[keyval - Gdk.KEY_1])
            return True
        if self._workspace != "documents":
            if ctrl and not alt and not shift:
                if key_lower == Gdk.KEY_w:
                    self._show_workspace("documents")
                    return True
                if key_lower == Gdk.KEY_f and self._workspace == "clipboard":
                    self._tools["clipboard"].focus_search()
                    return True
                if key_lower in (Gdk.KEY_q, Gdk.KEY_n, Gdk.KEY_o, Gdk.KEY_t):
                    {Gdk.KEY_q: self.window.close, Gdk.KEY_n: self.action_new_tab,
                     Gdk.KEY_o: self.action_open_file, Gdk.KEY_t: self.cycle_theme}[key_lower]()
                    return True
            if self._workspace == "clipboard":
                return self._tools["clipboard"]._window_key(_win, event)
            return False

        # Studio handles shortcuts here before the focused source view sees them.
        if ctrl or alt or state & Gdk.ModifierType.SUPER_MASK:
            tab = self.get_active_tab()
            if tab is not None and tab.source_view.has_focus():
                tab.vim_editor.interrupt()

        # Function keys (no modifier)
        if not ctrl and not alt:
            if keyval == Gdk.KEY_F9:
                self.action_toggle_sidebar()
                return True
            if keyval == Gdk.KEY_F1:
                self.action_shortcuts()
                return True

        # Alt + Left / Right -> link history
        if alt and not ctrl:
            tab = self.get_active_tab()
            if tab is not None:
                if keyval == Gdk.KEY_Left:
                    tab.go_back()
                    return True
                if keyval == Gdk.KEY_Right:
                    tab.go_forward()
                    return True

        if not ctrl or alt:
            return False

        if shift:
            if keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
                self.action_switch_tab(-1)
                return True
            if key_lower == Gdk.KEY_v and self._paste_into_focused_input():
                return True
            action = {
                Gdk.KEY_s: self.action_save_as,
                Gdk.KEY_f: self.action_find_notes,
                Gdk.KEY_w: self.action_toggle_watch,
                Gdk.KEY_t: self.action_reopen_tab,
                Gdk.KEY_a: self.action_ask_agent,
                Gdk.KEY_c: self.action_copy_file_path,
                Gdk.KEY_m: self.action_add_comment,
                Gdk.KEY_v: self.action_open_clipboard,
            }.get(key_lower)
            if action is not None:
                action()
                return True

        # Ctrl + <key> shortcuts (no Shift, or symbol keys like + / ?)
        if keyval == Gdk.KEY_question:
            self.action_shortcuts()
            return True
        if keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.adjust_zoom(0.1)
            return True
        if keyval in (Gdk.KEY_minus, Gdk.KEY_underscore, Gdk.KEY_KP_Subtract):
            self.adjust_zoom(-0.1)
            return True
        if keyval in (Gdk.KEY_0, Gdk.KEY_KP_0):
            self.set_zoom(1.0)
            return True
        if keyval == Gdk.KEY_Tab:
            self.action_switch_tab(1)
            return True
        if keyval == Gdk.KEY_backslash:
            self.action_toggle_split()
            return True

        if shift:
            return False
        if key_lower in (Gdk.KEY_f, Gdk.KEY_h):
            self.action_open_search(replace=key_lower == Gdk.KEY_h)
            return True
        if key_lower == Gdk.KEY_q:
            if self.window is not None:
                self.window.close()
            return True

        action = {
            Gdk.KEY_n: self.action_new_tab,
            Gdk.KEY_o: self.action_open_file,
            Gdk.KEY_w: self.action_close_active_tab,
            Gdk.KEY_s: self.action_save,
            Gdk.KEY_e: self.action_cycle_view_mode,
            Gdk.KEY_r: self.action_reload,
            Gdk.KEY_b: self.action_toggle_sidebar,
            Gdk.KEY_p: self.action_print,
            Gdk.KEY_t: self.cycle_theme,
            Gdk.KEY_d: self.action_open_diff_picker,
        }.get(key_lower)
        if action is not None:
            action()
            return True
        return False
