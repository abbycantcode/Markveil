"""Searchable native clipboard history picker and live project controls."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

from gi.repository import Atk, Gdk, GLib, Gtk, Pango

from mdviewer.clip_views import ClipFilter, ClipPreview, ClipSplit, clip_column, clip_row
from mdviewer.controls import ActionMenu, attach_menu, fit_dialog_width, icon_button, register_icons
from mdviewer.desktop import is_gnome
from mdviewer.gtk_styles import CaptureAppearance
from mdviewer.history import MAX_PROJECTS, HistoryEntry, HistoryLimits
from mdviewer.history_batch import ClipBatchWindow
from mdviewer.history_shortcut import set_gnome_shortcut
from mdviewer.notes_store import NoteStore

if TYPE_CHECKING:
    from mdviewer.history_app import HistoryApplication


def _shortcut(key: str, action: str, callback) -> Gtk.Button:
    button = Gtk.Button(relief=Gtk.ReliefStyle.NONE, focus_on_click=False)
    button.get_accessible().set_name(f"{key} to {action.lower()}")
    button.get_style_context().add_class("clipboard-shortcut")
    content = Gtk.Box(spacing=6)
    cap = Gtk.Label(label=key)
    cap.get_style_context().add_class("capture-key")
    content.add(cap)
    content.add(Gtk.Label(label=action))
    button.add(content)
    button.connect("clicked", lambda _: callback())
    return button


class _ProjectRow(Gtk.Box):
    def __init__(self, token: str, title: str, action, *, embedded=False) -> None:
        super().__init__(spacing=6)
        self.get_style_context().add_class("clipboard-project-row")
        self.title = title
        name = Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END, tooltip_text=title)
        self.state = Gtk.Label(xalign=1)
        self.state.get_style_context().add_class("clipboard-project-state")
        self.embedded = embedded
        if embedded:
            self.open = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
            self._name_button(self.open, f"Open {title} in Documents")
            self.open.connect("clicked", lambda _: action(token, "open", timestamp=Gtk.get_current_event_time()))
            content = Gtk.Box(spacing=6)
            content.pack_start(name, True, True, 0)
            content.add(self.state)
            self.open.add(content)
            self.pack_start(self.open, True, True, 0)
            menu = ActionMenu(f"{title} project options")
            self.toggle = menu.action("Pause recording", lambda: action(token, "toggle"))
            menu.action("Close project", lambda: action(token, "close"))
            self.add(menu)
            return
        self.pack_start(name, True, True, 0)
        self.pack_start(self.state, False, False, 4)

        self.toggle = icon_button("media-playback-start-symbolic", f"Resume recording for {title}")
        self.open = icon_button("document-open-symbolic", f"Open {title} in Markveil")
        close = icon_button("window-close-symbolic", f"Close project {title}")
        self.open.connect("clicked", lambda _button: action(token, "open", timestamp=Gtk.get_current_event_time()))
        for button, verb in ((self.toggle, "toggle"), (close, "close")):
            button.connect("clicked", lambda _button, verb=verb: action(token, verb))
        for button in (self.toggle, self.open, close):
            self.pack_start(button, False, False, 0)

    @staticmethod
    def _name_button(button: Gtk.Button, name: str) -> None:
        button.set_tooltip_text(name)
        button.get_accessible().set_name(name)

    def update(self, *, ready: bool, active: bool, observing: bool, all_paused: bool) -> None:
        state = "Paused"
        if not ready:
            state = "Starting…"
        elif active and not all_paused:
            state = "Recording" if observing else "Waiting for capture"
        self.state.set_text(state)
        style = self.state.get_style_context()
        if state == "Recording":
            style.add_class("project-recording")
        else:
            style.remove_class("project-recording")
        self.toggle.set_sensitive(ready and not all_paused)
        self.open.set_sensitive(ready)
        verb = "Pause" if active else "Resume"
        if self.embedded:
            self.toggle.set_label(f"{verb} recording")
            return
        toggle_style = self.toggle.get_style_context()
        icon = "media-playback-pause-symbolic" if active else "media-playback-start-symbolic"
        if state == "Recording":
            toggle_style.add_class("recording-stop")
            icon = "media-playback-stop-symbolic"
        else:
            toggle_style.remove_class("recording-stop")
        self.toggle.get_image().set_from_icon_name(icon, Gtk.IconSize.MENU)
        self._name_button(self.toggle, f"{verb} recording for {self.title}")


class HistoryContent:
    """Shared history, project and action controls for the picker and Studio."""

    embedded = False

    def _build_content(self) -> None:
        self.connect("destroy", self._cancel_refresh)
        self._refresh_source = 0
        self._excerpt_query = ""
        self._preview_entry: HistoryEntry | None = None
        self._batch: ClipBatchWindow | None = None

        register_icons()
        self._build_header()
        layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9, margin=12)
        layout.get_style_context().add_class("clipboard-layout")
        if self.embedded:
            self.pack_start(layout, True, True, 0)
        else:
            self.add(layout)
        # A hidden reading pane can still have its desktop-size controls.
        # Only the visible page should set the window's minimum width.
        self.pages = Gtk.Stack(hhomogeneous=False)
        layout.pack_start(self.pages, True, True, 0)
        history = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        if self.embedded:
            self.history_panes = ClipSplit()
            self.history_panes.pack1(history, resize=False, shrink=True)
        else:
            self.history_panes = history
        self.pages.add_named(self.history_panes, "history")

        self.search = Gtk.SearchEntry(placeholder_text="Search clips")
        self.search.get_accessible().set_name("Search clipboard history")
        self.search.set_max_length(1024)
        self.search.get_style_context().add_class("clipboard-search")
        self.search.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY, "markveil-search-symbolic")
        self.search.connect("changed", lambda _entry: self.schedule_refresh())
        self.search.connect("key-press-event", self._search_key)
        self.search.connect("activate", self._activate_search)
        self.search.connect("notify::has-focus", self._search_hint_changed)
        self.search.connect("changed", self._search_hint_changed)
        self.filter_menu = ClipFilter(self)
        history.pack_start(self.filter_menu.field(), False, False, 0)

        self.project_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, margin=5)
        self.project_list.get_accessible().set_name("Clipboard projects")
        self.project_scroll = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            propagate_natural_height=True, max_content_height=152,
        )
        self.project_scroll.get_style_context().add_class("clipboard-projects")
        self.project_scroll.set_no_show_all(True)
        self.project_scroll.add(self.project_list)
        heading = Gtk.Label(label="Projects", xalign=0)
        heading.get_style_context().add_class("clipboard-section-title")
        self.project_list.pack_start(heading, False, False, 0)
        self.project_scroll.get_child().show_all()
        self.project_list.hide()
        history.pack_start(self.project_scroll, False, False, 0)
        self._project_rows: dict[str, _ProjectRow] = {}

        section = Gtk.Box(spacing=8, margin_start=9, margin_end=9)
        self.section_title = Gtk.Label(label="Recent clips", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.section_title.get_style_context().add_class("clipboard-section-title")
        section.add(self.section_title)
        self.clear_type = icon_button("window-close-symbolic", "Clear type filter")
        self.clear_type.get_style_context().add_class("clip-clear")
        self.clear_type.connect("clicked", self.filter_menu._choose, "")
        self.clear_type.set_no_show_all(True)
        section.add(self.clear_type)
        self.state = Gtk.Label(xalign=1)
        self.state.get_accessible().set_role(Atk.Role.STATUSBAR)
        self.state.get_style_context().add_class("clipboard-count")
        section.pack_end(self.state, False, False, 0)
        self.section = section
        history.add(section)
        self.rows = Gtk.ListStore(str, str, object, str)
        self.results = Gtk.TreeView(model=self.rows, headers_visible=False, enable_search=False, tooltip_column=1)
        self.results.get_style_context().add_class("clipboard-results")
        accessible = self.results.get_accessible()
        accessible.set_name("Clipboard entries")
        accessible.set_description("Use the arrow keys to select, Enter to copy, and Space to preview.")
        self.results.connect("row-activated", self._activate_row)
        self.results.connect("key-press-event", self._results_key)
        self._selection_handler = self.results.get_selection().connect("changed", self._selection_changed)
        self.results.append_column(clip_column(3, lambda: self._excerpt_query))
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.add(self.results)
        self.list_area = Gtk.Stack()
        self.list_area.get_style_context().add_class("clipboard-list-frame")
        self.list_area.add_named(scroll, "entries")
        blank = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=14,
                        halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.empty_icon = Gtk.Image.new_from_icon_name("markveil-clip-stack-symbolic", Gtk.IconSize.DIALOG)
        self.empty_icon.get_style_context().add_class("clipboard-empty-icon")
        self.empty_icon.set_pixel_size(90)
        blank.add(self.empty_icon)
        self.empty_title = Gtk.Label(label="Clipboard history", justify=Gtk.Justification.CENTER, wrap=True)
        self.empty_title.get_style_context().add_class("clipboard-pane-title")
        blank.add(self.empty_title)
        self.empty = Gtk.Label(label="History is empty", justify=Gtk.Justification.CENTER, wrap=True,
                               max_width_chars=30)
        self.empty.get_style_context().add_class("clipboard-empty-text")
        blank.add(self.empty)
        self.start_capture = Gtk.Button(label="Enable capture…", halign=Gtk.Align.CENTER)
        self.start_capture.get_style_context().add_class("suggested-action")
        self.start_capture.set_no_show_all(True)
        self.start_capture.connect("clicked", lambda _: self._toggle_capture())
        blank.add(self.start_capture)
        self.list_area.add_named(blank, "empty")
        history.pack_start(self.list_area, True, True, 0)
        self.preview = ClipPreview(self)
        self.preview_text = self.preview.text
        self.pages.add_named(self.preview, "preview")

        self.notice_panel = Gtk.Box(spacing=8)
        self.notice_panel.set_no_show_all(True)
        self.notice_panel.get_style_context().add_class("clipboard-status")
        self.notice_icon = Gtk.Image.new_from_icon_name("dialog-information-symbolic", Gtk.IconSize.MENU)
        self.notice_icon.set_valign(Gtk.Align.START)
        self.notice_panel.pack_start(self.notice_icon, False, False, 0)
        self.notice = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        self.notice.get_accessible().set_role(Atk.Role.STATUSBAR)
        self.notice_panel.pack_start(self.notice, True, True, 0)
        self.notice_icon.show()
        self.notice.show()
        layout.pack_start(self.notice_panel, False, False, 0)
        self.footer = Gtk.Box(spacing=6)
        self.footer.get_style_context().add_class("clipboard-footer")
        self.copy_hint = _shortcut("Enter", "Copy", self._restore_selected)
        self.preview_hint = _shortcut("Space", "Preview", self._preview_selected)
        self.back_hint = _shortcut("Esc", "Back", self._close_preview)
        self.back_hint.set_no_show_all(True)
        self.back_hint.get_child().show_all()
        self.footer.add(self.copy_hint)
        self.footer.add(self.preview_hint)
        self.footer.add(self.back_hint)
        self.capture_state = Gtk.Label(label="●  Live", xalign=1, tooltip_text="Capturing clipboard history")
        self.capture_state.get_style_context().add_class("clipboard-live")
        self.footer.pack_end(self.capture_state, False, False, 6)
        layout.pack_end(self.footer, False, False, 0)

    def _build_header(self) -> None:
        if self.embedded:
            self.actions = Gtk.Box(spacing=4, valign=Gtk.Align.CENTER)
        else:
            header = Gtk.HeaderBar(
                title=self.get_title(), has_subtitle=False, show_close_button=True, decoration_layout=":close", spacing=3,
            )
            header.get_style_context().add_class("main-headerbar")
            title_label = Gtk.Label(label="Clipboard History", ellipsize=Pango.EllipsizeMode.END)
            title_label.get_style_context().add_class("clipboard-window-title")
            header.set_custom_title(title_label)
            header.get_style_context().add_class("capture-header")
            self.set_titlebar(header)

        self.preview_back = icon_button("go-previous-symbolic", "Back to history")
        self.preview_back.set_no_show_all(True)
        self.preview_back.connect("clicked", lambda _button: self._close_preview())

        self.menu_button = Gtk.MenuButton(relief=Gtk.ReliefStyle.NONE, tooltip_text="Clipboard actions")
        self.menu_button.set_image(Gtk.Image.new_from_icon_name("markveil-more-symbolic", Gtk.IconSize.MENU))
        self.menu_button.get_accessible().set_name("Clipboard actions")
        self.add_project = icon_button("list-add-symbolic", "New clipboard project")
        self.add_project.set_no_show_all(True)
        self.add_project.connect("clicked", self._show_new_project)
        if self.embedded:
            self.actions.add(self.preview_back)
            self.actions.add(self.add_project)
            self.actions.add(self.menu_button)
            self.actions.show_all()
        else:
            header.pack_start(self.preview_back)
            header.pack_end(self.menu_button)
            header.pack_end(self.add_project)
        self.add_project.show()
        self.menu = Gtk.Popover.new(self.menu_button)
        self.menu.get_style_context().add_class("markveil-popover")
        self.menu.get_style_context().add_class("app-menu")
        self.menu.get_style_context().add_class("clipboard-actions")
        items = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin=5)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                    overlay_scrolling=False)
        scroll.add(items)
        self.menu.add(scroll)
        self.menu.connect("show", lambda *_: scroll.set_max_content_height(max(160, self.get_allocated_height() - 96)))
        attach_menu(self.menu_button, self.menu)

        self.preview_action = self._menu_action(items, "Preview", self._preview_selected)
        self.studio = self._menu_action(items, "Open in Documents" if self.embedded else "Open in Markveil", self._open_selected)
        self.keep_note = self._menu_action(items, "Keep in Inbox", self._keep_selected)
        self.select_clips = self._menu_action(items, "Select clips", self._select_clips)
        self.remove = self._menu_action(items, "Remove", self._remove_selected)
        items.pack_start(Gtk.Separator(), False, False, 3)
        self.capture = self._menu_action(items, "Capture Current", self.app.capture_current)
        self.pause_all = self._menu_action(
            items, "Pause all capture", lambda: self.app.set_all_paused(not self.app.all_paused),
        )
        self.pause_all.set_no_show_all(True)
        self.pause = self._menu_action(items, "Pause capture", self.app.toggle_pause)
        self.pause.set_no_show_all(True)
        self.enable = self._menu_action(items, "Enable capture…", self._toggle_capture)
        self.retry = self._menu_action(items, "Retry observation", self.app.retry)
        self.retry.set_no_show_all(True)
        self.clear = self._menu_action(items, "Clear history…", self._confirm_clear)
        items.pack_start(Gtk.Separator(), False, False, 3)
        self._menu_action(items, "History limits…", self._show_limits)
        self.mirror_project_clips = Gtk.CheckButton(label="Also save project clips to clipboard history")
        mirror_label = self.mirror_project_clips.get_child()
        mirror_label.set_line_wrap(True)
        mirror_label.set_max_width_chars(28)
        self.mirror_project_clips.set_tooltip_text("Applies while clipboard history capture is on and unpaused.")
        self.mirror_project_clips.connect("toggled", self._toggle_project_mirroring)
        items.pack_start(self.mirror_project_clips, False, False, 0)
        if is_gnome():
            self._menu_action(items, "Set Super+V…", self._set_shortcut)
        scroll.show_all()

    def _menu_action(self, box: Gtk.Box, label: str, action) -> Gtk.Button:
        button = Gtk.Button(label=label)
        button.get_child().set_xalign(0)
        button.get_style_context().add_class("menu-action")

        def activate(_button):
            self.menu.popdown()
            action()

        button.connect("clicked", activate)
        box.pack_start(button, False, False, 0)
        return button

    def _search_hint_changed(self, *_args) -> None:
        key = "Alt+P" if self.search.has_focus() and self.search.get_text() else "Space"
        self.preview_hint.get_child().get_children()[0].set_text(key)
        self.preview_hint.get_accessible().set_name(f"{key} to preview")

    def focus_search(self) -> None:
        if not self.embedded:
            self._appearance.refresh()
        if self._batch is not None:
            self._batch.present()
            return
        if self._preview_entry is not None:
            self._close_preview()
        self.search.grab_focus()

    def schedule_refresh(self) -> None:
        if not self._refresh_source:
            self._refresh_source = GLib.timeout_add(75, self._refresh_on_timeout)

    def _refresh_on_timeout(self) -> bool:
        self._refresh_source = 0
        self.refresh()
        return GLib.SOURCE_REMOVE

    def _cancel_refresh(self, *_args) -> None:
        if self._refresh_source:
            GLib.source_remove(self._refresh_source)
            self._refresh_source = 0

    def refresh(self) -> None:
        self._cancel_refresh()
        if self._preview_entry is not None and self.app.history.find(self._preview_entry.text) is None:
            self._close_preview()
        prior = self._selected()
        query = self.search.get_text()
        if not self.app.history.entries and self.filter_menu.kind:
            self.filter_menu.set_kind("")
        matches = self.filter_menu.matches(self.app.history.search(query))
        kind = self.filter_menu.kind
        filtering = bool(kind or query)
        displayed = [row[2] for row in self.rows]
        if self.embedded and self._preview_entry is None and displayed and prior is displayed[0]:
            prior = None  # Follow new clips until the reader selects an older entry.
        if displayed != matches or query != self._excerpt_query:
            # Only publish the final selection below. A transient empty row
            # would discard the reader's highlight and scroll on every copy.
            with self.results.get_selection().handler_block(self._selection_handler):
                self.rows.clear()
                selected_path = None
                self._excerpt_query = query
                for entry in matches:
                    markup, icon = clip_row(entry, query)
                    detail = f"{entry.source}  ·  {entry.size:,} B"
                    item = self.rows.append((markup, GLib.markup_escape_text(detail), entry, icon))
                    if prior is not None and prior.text == entry.text:
                        selected_path = self.rows.get_path(item)
                if matches:
                    selection = selected_path or Gtk.TreePath.new_from_indices([0])
                    self.results.set_cursor(selection, None, False)
        self._refresh_projects()
        has_projects = bool(self.app.projects)
        enabled = self.app.preferences.enabled
        capture_label = "history capture" if has_projects else "capture"
        suspended = self.app.all_paused
        self.pause_all.set_visible(suspended or has_projects or enabled)
        self.pause_all.get_child().set_text("Resume all capture" if suspended else "Pause all capture")
        self.capture.set_sensitive(not suspended)
        self.enable.set_sensitive(not suspended or enabled)
        self.mirror_project_clips.set_sensitive(not suspended)
        self.enable.get_child().set_text(f"{'Disable' if enabled else 'Enable'} {capture_label}…")
        self.pause.set_visible(
            enabled and self.app.capture_available and (has_projects or self.app.paused) and not suspended
        )
        self.pause.get_child().set_text(f"{'Resume' if self.app.paused else 'Pause'} {capture_label}")
        self.retry.set_visible(bool(self.app.capture_error) or self.app.disable_pending)
        self.retry.get_child().set_text("Retry saving opt-out" if self.app.disable_pending else "Retry observation")
        capture_action = "Capture in Studio"
        if self.app.capture_available:
            if self.app.active_project is not None:
                capture_action = "Capture current for project"
            elif enabled:
                capture_action = "Capture current clipboard"
        self.capture.get_child().set_text(capture_action)
        self.mirror_project_clips.set_active(self.app.preferences.mirror_project_clips)
        total = len(self.app.history.entries)
        self.select_clips.set_sensitive(bool(total))
        if self._batch is not None:
            self._batch.refresh()
        self.clear.set_sensitive(bool(total) or self.app.capture is not None)
        query = self.search.get_text()
        self.list_area.set_visible_child_name("entries" if matches else "empty")
        self.empty_title.set_text("No matching clips" if filtering else "Clipboard history")
        hint = "Try another type or clear the filter." if kind else "Try a shorter search."
        self.empty.set_text(hint if filtering else "No clips yet.")
        self.empty_icon.set_from_icon_name(
            "markveil-search-symbolic" if filtering else "markveil-clip-stack-symbolic", Gtk.IconSize.DIALOG,
        )
        self.empty_icon.set_pixel_size(40 if filtering else 90)
        self.start_capture.set_visible(not (query or enabled or suspended or self.app.locked or has_projects))
        if not query and not total:
            if self.app.active_project:
                self.empty.set_text("Project clips go to the recording document.")
            elif self.app.observing:
                self.empty_title.set_text("Ready to capture")
                self.empty.set_text("Copy text in any app to see it here.")
            elif not enabled and not suspended:
                self.empty.set_text("Keep copied text in memory for this session.")
        self.state.set_text(f"{len(matches)} of {total}" if filtering else f"{total} {'clip' if total == 1 else 'clips'}")
        self.section.set_visible(bool(total))
        self.filter_menu.set_sensitive(bool(total))
        self.clear_type.set_visible(bool(kind))
        self.section_title.set_text(self.filter_menu.TYPES[kind] if kind else "Search results" if query else "Recent")
        self.footer.set_visible(bool(matches))
        self.capture_state.set_visible(enabled and self.app.observing and not (
            suspended or self.app.paused or self.app.locked or self.app.capture_error or self.app.active_project
        ))
        self.copy_hint.set_visible(bool(matches))
        self.preview_hint.set_visible(bool(matches) and self._preview_entry is None)
        self._update_notice()
        self._selection_changed(self.results.get_selection())

    def _refresh_projects(self) -> None:
        projects = self.app.projects
        at_limit = len(projects) >= MAX_PROJECTS
        self.add_project.set_sensitive(not at_limit and not self.app.all_paused)
        limit_message = f"Close a project to start another ({MAX_PROJECTS} maximum)."
        self.add_project.set_tooltip_text(limit_message if at_limit else "New clipboard project")
        self.add_project.get_accessible().set_description(limit_message if at_limit else "")
        focus = self.get_toplevel().get_focus()
        for token in self._project_rows.keys() - projects.keys():
            row = self._project_rows.pop(token)
            if focus is not None and focus.is_ancestor(row):
                self.search.grab_focus()
            row.destroy()
        for token, project in projects.items():
            row = self._project_rows.get(token)
            if row is None:
                row = _ProjectRow(token, project.title, self.app.project_action, embedded=self.embedded)
                self._project_rows[token] = row
                self.project_list.pack_start(row, False, False, 0)
                row.show_all()
            row.update(
                ready=project.ready,
                active=token == self.app.active_project,
                observing=self.app.observing and not self.app.locked,
                all_paused=self.app.all_paused,
            )
        self.project_list.set_visible(bool(projects))
        self.project_scroll.set_visible(bool(projects))
        self.list_area.set_size_request(-1, 96 if projects else -1)

    def _update_notice(self) -> None:
        notices = []
        capture = "Clipboard history capture" if self.app.projects else "Capture"
        if self.app.capture_error:
            notices.append(self.app.capture_error)
        if self.app.all_paused:
            notices.append("All capture paused.")
        elif not self.app.capture_error or self.app.projects:
            if self.app.paused:
                notices.append(f"{capture} is paused." if self.app.projects else "Capture paused.")
            elif not self.app.preferences.enabled:
                notices.append(f"{capture} is off.")
            elif self.app.capture_available and not self.app.lock_known:
                notices.append("Screen lock detection is unavailable.")
        if self.app.status:
            notices.append(self.app.status)
        style = self.notice_panel.get_style_context()
        style.remove_class("clipboard-status-error")
        style.remove_class("clipboard-status-paused")
        icon = "dialog-information-symbolic"
        if self.app.capture_error:
            style.add_class("clipboard-status-error")
            icon = "dialog-warning-symbolic"
        elif self.app.all_paused or self.app.paused:
            style.add_class("clipboard-status-paused")
            icon = "media-playback-pause-symbolic"
        self.notice_icon.set_from_icon_name(icon, Gtk.IconSize.MENU)
        self.notice.set_text(" ".join(notices))
        self.notice_panel.set_visible(bool(notices))

    def _selected(self) -> HistoryEntry | None:
        model, row = self.results.get_selection().get_selected()
        return model.get_value(row, 2) if row is not None else None

    def _selection_changed(self, _selection) -> None:
        selected = self._selected() is not None
        for button in (self.preview_action, self.studio, self.keep_note, self.remove):
            button.set_sensitive(selected)
        if self._preview_entry is not None:
            self.preview.set_position(self._selected_index(), len(self.rows))

    def _selected_index(self):
        model, row = self.results.get_selection().get_selected()
        return model.get_path(row).get_indices()[0] if row is not None else -1

    def _step_preview(self, step):
        index = self._selected_index() + step
        if 0 <= index < len(self.rows):
            self.results.set_cursor(index)
            if self._preview_entry is not None:
                self._preview_selected()

    def _activate_row(self, _view, path, _column) -> None:
        self.app.restore(self.rows[path][2])

    def _results_key(self, _widget, event) -> bool:
        if event.keyval != Gdk.KEY_space:
            return False
        if not event.state & Gtk.accelerator_get_default_mod_mask():
            self._preview_selected()
        return True

    def _preview_selected(self) -> None:
        entry = self._selected()
        if entry is None:
            return
        entry = self.app.history.find(entry.text)
        if entry is None:
            self.app.report("This entry is no longer in history.")
            return
        self._preview_entry = entry
        self.preview.display(entry, self._excerpt_query)
        self.preview.set_position(self._selected_index(), len(self.rows))
        self.preview_back.show()
        self.add_project.hide()
        self.menu_button.hide()
        self.preview_hint.hide()
        self.back_hint.show()
        self.pages.set_visible_child_name("preview")
        self.preview_text.grab_focus()

    def _close_preview(self) -> None:
        self._preview_entry = None
        self.preview.display(None)
        self.preview_back.hide()
        self.add_project.show()
        self.menu_button.show()
        self.preview_hint.set_visible(self._selected() is not None)
        self.back_hint.hide()
        self.pages.set_visible_child_name("history")
        self.results.grab_focus()

    def _restore_selected(self) -> None:
        entry = self._preview_entry or self._selected()
        if entry is not None:
            self.app.restore(entry)

    def _open_selected(self) -> None:
        entry = self._preview_entry or self._selected()
        if entry is not None:
            self.app.open_in_studio(entry)

    def _remove_selected(self) -> None:
        entry = self._selected()
        if entry is not None:
            self.app.remove(entry)

    def _keep_selected(self) -> None:
        entry = self._preview_entry or self._selected()
        if entry is None:
            return
        if self.app.history.find(entry.text) is None:
            self.app.report("This entry is no longer in history.")
            return
        try:
            NoteStore().create(str(uuid4()), entry.text)
        except (OSError, ValueError) as exc:
            self.app.report(f"Could not keep this clip: {exc}")
            return
        self.app.report("Kept in Inbox.")

    def _select_clips(self) -> None:
        if self._batch is None:
            self._batch = ClipBatchWindow(self)
            self._batch.connect("destroy", lambda *_: setattr(self, "_batch", None))
        else:
            # Only raise an existing window. ClipBatchWindow maps itself.
            self._batch.present()

    def _window_key(self, _widget, event) -> bool:
        mask = event.state & Gtk.accelerator_get_default_mod_mask()
        if (mask == Gdk.ModifierType.MOD1_MASK and event.keyval in (Gdk.KEY_Left, Gdk.KEY_Right)
                and (self._preview_entry is not None or self.embedded and self.detail.get_mapped())):
            self._step_preview(-1 if event.keyval == Gdk.KEY_Left else 1)
            return True
        if (mask == Gdk.ModifierType.MOD1_MASK and Gdk.keyval_to_lower(event.keyval) == Gdk.KEY_t
                and self.filter_menu.is_sensitive() and self._preview_entry is None):
            self.filter_menu.clicked()
            return True
        if mask == Gdk.ModifierType.CONTROL_MASK and Gdk.keyval_to_lower(event.keyval) == Gdk.KEY_f:
            self.focus_search()
            return True
        if mask == Gdk.ModifierType.MOD1_MASK and Gdk.keyval_to_lower(event.keyval) == Gdk.KEY_p:
            self.refresh()
            self._preview_selected()
            return True
        if event.keyval == Gdk.KEY_Escape:
            if self.filter_menu.panel.get_visible():
                self.filter_menu.panel.popdown()
            elif self.menu.get_visible():
                self.menu.popdown()
            elif self._preview_entry is None:
                if self.embedded:
                    self.search.set_text("")
                    self.focus_search()
                else:
                    self.destroy()
            else:
                self._close_preview()
            return True
        if (
            self._preview_entry is not None and self.get_toplevel().get_focus() is self.preview_text
            and event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
            and not mask
        ):
            self._restore_selected()
            return True
        return False

    def _activate_search(self, _entry) -> None:
        self.refresh()
        self._restore_selected()

    def _search_key(self, _widget, event) -> bool:
        if (event.keyval == Gdk.KEY_space and not self.search.get_text()
                and not event.state & Gtk.accelerator_get_default_mod_mask() and self._selected()):
            self._preview_selected()
            return True
        if event.keyval not in (Gdk.KEY_Up, Gdk.KEY_Down):
            return False
        self.refresh()
        self._step_preview(1 if event.keyval == Gdk.KEY_Down else -1)
        return True

    def _show_new_project(self, _button) -> None:
        dialog = Gtk.Dialog(
            title="New Clipboard Project", transient_for=self.get_toplevel(), modal=True, destroy_with_parent=True,
        )
        dialog.get_style_context().add_class("markveil-window")
        dialog.get_style_context().add_class("capture-dialog")
        dialog.set_default_size(448, -1)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        create = dialog.add_button("Create project", Gtk.ResponseType.OK)
        create.get_style_context().add_class("suggested-action")
        fit_dialog_width(dialog)
        dialog.set_default_response(Gtk.ResponseType.OK)
        dialog.set_response_sensitive(Gtk.ResponseType.OK, False)
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=16)
        dialog.get_content_area().add(form)
        label = Gtk.Label(label="Project name", xalign=0)
        label.get_style_context().add_class("capture-field-name")
        entry = Gtk.Entry(activates_default=True)
        entry.get_accessible().set_name("Project name")
        label.set_mnemonic_widget(entry)
        form.pack_start(label, False, False, 0)
        form.pack_start(entry, False, False, 0)
        detail = Gtk.Label(
            label="While recording, copied text is appended to the project document in Markveil.",
            xalign=0, wrap=True, max_width_chars=45,
        )
        detail.get_style_context().add_class("capture-dialog-help")
        form.pack_start(detail, False, False, 0)
        error = Gtk.Label(wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, xalign=0, max_width_chars=45)
        error.get_style_context().add_class("capture-dialog-error")
        error.get_accessible().set_role(Atk.Role.STATUSBAR)
        form.pack_start(error, False, False, 0)

        def respond(_dialog, response) -> None:
            if response == Gtk.ResponseType.OK:
                if self.app.create_project(entry.get_text().strip()):
                    if self.embedded:
                        dialog.destroy()
                    else:
                        self.destroy()
                else:
                    error.set_text(self.app.status or "Could not start the project.")
                    entry.grab_focus()
                return
            dialog.destroy()
            self.focus_search()

        entry.connect("changed", lambda _entry: dialog.set_response_sensitive(
            Gtk.ResponseType.OK, bool(entry.get_text().strip()),
        ))
        dialog.connect("response", respond)
        dialog.show_all()
        entry.grab_focus()

    def _toggle_project_mirroring(self, checkbox: Gtk.CheckButton) -> None:
        saved = self.app.preferences.mirror_project_clips
        enabled = checkbox.get_active()
        if enabled != saved and not self.app.set_project_mirroring(enabled):
            checkbox.set_active(saved)

    def _confirmation(self, title: str, detail: str, label: str, action, *, destructive=False) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self.get_toplevel(), modal=True, destroy_with_parent=True, text=title,
            message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.CANCEL,
        )
        dialog.get_style_context().add_class("markveil-window")
        dialog.get_style_context().add_class("capture-dialog")
        dialog.format_secondary_text(detail)
        confirm = dialog.add_button(label, Gtk.ResponseType.OK)
        confirm.get_style_context().add_class("destructive-action" if destructive else "suggested-action")
        fit_dialog_width(dialog)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)

        def respond(_dialog, response) -> None:
            dialog.destroy()
            if response == Gtk.ResponseType.OK:
                action()

        dialog.connect("response", respond)
        dialog.show_all()

    def _toggle_capture(self) -> None:
        has_projects = bool(self.app.projects)
        if self.app.preferences.enabled:
            detail = "This clears clipboard history for this session. Your current clipboard stays available."
            if self.app.active_project is not None:
                detail += " The active project stays selected for recording."
            self._confirmation(
                "Disable clipboard history capture?" if has_projects else "Disable background capture?",
                detail,
                "Disable and Clear", lambda: self.app.set_enabled(False),
                destructive=True,
            )
            return
        limits = self.app.history.limits
        pause_hint = (
            "Pause clipboard history and any active project before copying private text."
            if has_projects else "Use Pause before copying private text."
        )
        self._confirmation(
            "Enable clipboard history capture?" if has_projects else "Enable clipboard capture?",
            f"Markveil keeps up to {limits.count:,} items of {limits.size_kib:,} KiB each "
            "in memory for this session, up to 16 MiB total. Ordinary clipboard text can include "
            "passwords or other private information. Recognized exclusion hints are skipped. "
            f"{pause_hint} This preference applies to future logins.",
            "Enable Capture", lambda: self.app.set_enabled(True),
        )

    def _set_shortcut(self) -> None:
        result = set_gnome_shortcut(replace_custom=True)
        self.app.report(result.message)
        if result.can_reassign_notifications:
            self._confirmation(
                "Use Super+V for Clipboard History?",
                "GNOME Notifications will keep its other configured keyboard shortcuts.",
                "Use Super+V", lambda: self.app.report(
                    set_gnome_shortcut(reassign_notifications=True, replace_custom=True).message
                ),
            )

    def _confirm_clear(self) -> None:
        self._confirmation(
            "Clear this session’s history?", "Your current clipboard stays available.",
            "Clear History", self.app.clear, destructive=True,
        )

    def _show_limits(self) -> None:
        dialog = Gtk.Dialog(
            title="Clipboard History Limits", transient_for=self.get_toplevel(), modal=True, destroy_with_parent=True,
        )
        dialog.get_style_context().add_class("markveil-window")
        dialog.get_style_context().add_class("capture-dialog")
        dialog.set_default_size(448, 312)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        apply = dialog.add_button("Apply", Gtk.ResponseType.OK)
        apply.get_style_context().add_class("suggested-action")
        fit_dialog_width(dialog)
        dialog.set_default_response(Gtk.ResponseType.OK)
        body = dialog.get_content_area()
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=16)
        body.pack_start(form, False, False, 0)
        limits = self.app.history.limits
        count = self._limit_field(form, "Entry count (1–1,000)", limits.count)
        size = self._limit_field(form, "Item size in KiB (1–1,024)", limits.size_kib)
        budget = Gtk.Label(
            label="History keeps up to 16 MiB of text. Large entries can fill it before the count limit.",
            max_width_chars=40, wrap=True, xalign=0,
        )
        budget.get_style_context().add_class("capture-dialog-help")
        form.pack_start(budget, False, False, 0)
        error = Gtk.Label(wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, xalign=0)
        error.get_style_context().add_class("capture-dialog-error")
        error.get_accessible().set_role(Atk.Role.STATUSBAR)
        error.set_no_show_all(True)
        error.connect("notify::label", lambda label, _: label.set_visible(bool(label.get_text())))
        form.pack_start(error, False, False, 0)

        def respond(_dialog, response) -> None:
            if response != Gtk.ResponseType.OK:
                dialog.destroy()
                return
            try:
                text_count = count.get_text().strip()
                text_size = size.get_text().strip()
                if not (text_count.isdecimal() and text_size.isdecimal()):
                    raise ValueError("Enter whole numbers for both limits.")
                updated = HistoryLimits(int(text_count), int(text_size))
            except ValueError as exc:
                error.set_text(str(exc))
                return
            if self.app.apply_limits(updated):
                dialog.destroy()
            else:
                error.set_text("Could not save the limits. The previous limits are still in use.")

        dialog.connect("response", respond)
        dialog.show_all()

    @staticmethod
    def _limit_field(form: Gtk.Box, name: str, value: int) -> Gtk.Entry:
        field = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        label = Gtk.Label(label=name, xalign=0, wrap=True)
        label.get_style_context().add_class("capture-field-name")
        entry = Gtk.Entry(text=str(value), input_purpose=Gtk.InputPurpose.DIGITS, max_length=8, width_chars=8)
        label.set_mnemonic_widget(entry)
        entry.get_accessible().set_name(name)
        entry.set_activates_default(True)
        field.pack_start(label, False, False, 0)
        field.pack_start(entry, False, False, 0)
        form.pack_start(field, False, False, 0)
        return entry


class Picker(HistoryContent, Gtk.ApplicationWindow):
    def __init__(self, app: HistoryApplication) -> None:
        super().__init__(application=app, title="Markveil Clipboard History", icon_name="markveil-history")
        self.app = app
        self.set_default_size(508, 524)
        style = self.get_style_context()
        style.add_class("markveil-window")
        style.add_class("clipboard-picker")
        self._appearance = CaptureAppearance(self)
        self.connect("key-press-event", self._window_key)
        self._build_content()
