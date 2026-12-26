"""Message Boards workspace embedded in Studio."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from itertools import groupby
from threading import Thread
from uuid import uuid4

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from mdviewer.board_alerts import MUTED, show_chat  # noqa: E402
from mdviewer.board_notice import destination, origin, subject  # noqa: E402
from mdviewer.board_layout import BoardPanes  # noqa: E402
from mdviewer.board_host import OwnerClient  # noqa: E402
from mdviewer.boards import BoardStore, MAX_TEXT, PAGE, Sender, STATES  # noqa: E402
from mdviewer.board_team import TeamPanel, avatar, badge, caption, identity_label, label, styled, timestamp  # noqa: E402
from mdviewer.controls import ActionMenu, ActionPopover, attach_shared_menu, icon_button, text_scale  # noqa: E402
from mdviewer.gtk_styles import install_note_header  # noqa: E402
from mdviewer.themes import THEMES  # noqa: E402


def _scroll(child):
    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroll.add(child)
    return scroll


def _column(spacing=0, **kwargs):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, **kwargs)


def _icon(name, size=16):
    icon = Gtk.Image.new_from_icon_name(f"markveil-board-{name}-symbolic", Gtk.IconSize.MENU)
    icon.set_pixel_size(size)
    return icon


def _quiet(text, callback):
    button = styled(Gtk.Button(label=text, relief=Gtk.ReliefStyle.NONE), "board-quiet")
    button.connect("clicked", lambda _b: callback())
    return button


def _panel(title, content):
    panel = styled(_column(), "board-side")
    heading = styled(Gtk.Box(spacing=8), "board-panel-header")
    back = styled(icon_button("go-previous-symbolic", "Back to conversation"), "board-quiet", "board-icon")
    heading.add(back)
    panel.title = caption(title, "board-panel-title", max_width_chars=1)
    heading.pack_start(panel.title, True, True, 0)
    count = label("", "board-meta", "board-count", valign=Gtk.Align.CENTER)
    heading.add(count)
    panel.add(heading)
    panel.pack_start(_scroll(content), True, True, 0)
    return panel, back, count


def _popup_at(popover, button):
    popover._trigger = button
    position = Gdk.Rectangle()
    position.x, position.y = button.translate_coordinates(popover.get_relative_to(), 0, 0)
    position.width = button.get_allocated_width()
    position.height = button.get_allocated_height()
    popover.set_pointing_to(position)
    popover.popup()


class _Replies(Gtk.Popover):
    """Navigate the replies in the current page without losing a draft."""

    def __init__(self, anchor, jump):
        super().__init__(relative_to=anchor)
        styled(self, "boards", "markveil-popover", "board-thread")
        self._jump = jump
        self.items = _column(2, margin=5)
        self.scroll = _scroll(self.items)
        self.scroll.set_propagate_natural_height(True)
        self.add(self.scroll)

    def open(self, button, parent, replies):
        for child in self.items.get_children():
            child.destroy()
        bounds = button.get_toplevel().get_allocation()
        self.scroll.set_max_content_height(max(120, min(350, bounds.height // 2 - 54)))
        self.scroll.set_size_request(max(190, min(350, bounds.width - 82)), -1)
        title = f'Replies to {parent["name"]} on this page'
        self.get_accessible().set_name(title)
        self.items.add(caption(title, "board-meta", margin=7, max_width_chars=1))
        for row in replies:
            action = styled(Gtk.Button(relief=Gtk.ReliefStyle.NONE), "board-quiet", "board-response")
            line = Gtk.Box(spacing=9)
            line.add(avatar(row, size=28))
            content = _column(3)
            byline = Gtk.Box(spacing=6)
            byline.add(caption(row["name"], "board-author", max_width_chars=16))
            byline.pack_start(identity_label(row["instance"], max_width_chars=1), True, True, 0)
            byline.add(caption(timestamp(row["sent"]), "board-meta"))
            content.add(byline)
            body = caption(row["text"], wrap=True)
            body.set_lines(2)
            body.set_ellipsize(Pango.EllipsizeMode.END)
            content.add(body)
            line.pack_start(content, True, True, 0)
            action.add(line)
            action.set_tooltip_text(row["text"])
            action.get_accessible().set_name(f'Show reply from {row["name"]} · {row["instance"]} · {row["text"]}')
            action.connect("clicked", self._show_post, row["id"])
            self.items.add(action)
        self.scroll.show_all()
        self.scroll.get_vadjustment().set_value(0)
        _popup_at(self, button)

    def _show_post(self, _button, message):
        self.popdown()
        self._jump(message)


class _Byline(Gtk.Box):
    """Keep the sender and instance distinguishable in a narrow conversation."""

    def __init__(self, row):
        super().__init__(spacing=8)
        self.who = Gtk.Box(spacing=8)
        self.when = Gtk.Box(spacing=8, valign=Gtk.Align.START)
        self.pack_start(self.who, True, True, 0)
        self.add(self.when)
        self.who.add(caption(row["name"], "board-author", max_width_chars=24))
        info = origin(row)
        instance = info["machine"] if info else row["instance"]
        if row["source"] != "local":
            instance = row["source"] + " · " + instance
        self.who.pack_start(identity_label(instance), True, True, 0)
        if row["state"]:
            state = badge(row["state"])
            if info:
                state.get_children()[-1].set_text(subject(row["state"]))
            state.set_halign(Gtk.Align.END)
            self.when.add(state)
        self.posted = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        self.when.add(self.posted)
        self.replies = None
        when = caption(timestamp(row["sent"]), "board-meta")
        when.set_xalign(1)
        self.posted.pack_end(when, False, False, 0)

    def set_replies(self, row, count, open_replies):
        if self.replies is None:
            self.replies = styled(Gtk.Button(relief=Gtk.ReliefStyle.NONE), "board-replies")
            self.replies._opens_popover = True
            self.replies.set_always_show_image(True)
            icon = Gtk.Image.new_from_icon_name("markveil-comments-symbolic", Gtk.IconSize.MENU)
            icon.set_pixel_size(13)
            self.replies.set_image(icon)
            self.replies.connect("clicked", open_replies, row)
            self.posted.add(self.replies)
        if self.replies.get_label() != str(count):
            self.replies.set_label(str(count))
            noun = "reply" if count == 1 else "replies"
            hint = f'Show {count} {noun} to {row["name"]} on this page'
            self.replies.get_accessible().set_name(hint)
            self.replies.set_tooltip_text(hint)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_get_preferred_height_for_width(self, width):
        # Report the height of the *next* orientation. Otherwise the viewport
        # can reserve a single line for two rows of metadata after a resize.
        compact = width < 254 * text_scale(self)
        heights = []
        for group in (self.who, self.when):
            lines = [child.get_preferred_height()[1] for child in group.get_children()]
            heights.append(sum(lines) + len(lines) - 1 if compact else max(lines))
        return max(heights), max(heights)

    def do_size_allocate(self, allocation):
        compact = allocation.width < 254 * text_scale(self)
        orientation = Gtk.Orientation.VERTICAL if compact else Gtk.Orientation.HORIZONTAL
        if self.who.get_orientation() != orientation:
            for group in (self.who, self.when):
                group.set_orientation(orientation)
                group.set_spacing(1 if compact else 8)
        Gtk.Box.do_size_allocate(self, allocation)


class BoardPage(Gtk.Box):
    def __init__(self, store: BoardStore | OwnerClient, theme, config=None, save_layout=lambda: None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        styled(self, "boards")
        self.store = store
        self.theme = THEMES[theme]
        self.active = None
        self.boards = []
        self.rows = []
        self.drafts = {}
        self._post_attempts = {}
        self.seen = {}
        self.reply = None
        self.state = ""
        self.author = Sender("Human", "studio", "human")
        self._anchors = {}  # board -> first visible message, inset and end of page
        self._before = {}  # board -> exclusive cursor of an older page
        self._nav_rows = {}
        self._nav_structure = None
        self._displayed = None
        self._closed = True
        self._jump_target = None
        self._highlighted = None
        self._restore_source = 0
        self._retry = False
        self._loading = self._reload = False
        self._destroyed = False

        self.actions = styled(Gtk.Box(spacing=4, valign=Gtk.Align.CENTER), "board-tools")
        self.switcher = styled(Gtk.ToggleButton(relief=Gtk.ReliefStyle.NONE), "board-icon")
        self.switcher.set_image(_icon("list", 18))
        self.switcher.set_tooltip_text("Show or hide the board list")
        self.switcher.get_accessible().set_name("Switch boards")
        self.actions.add(self.switcher)
        self.create = styled(icon_button("markveil-board-new-symbolic", "New board"), "board-icon")
        self.create.connect("clicked", self._create)
        self.actions.add(self.create)
        self.menu = styled(ActionMenu("Board options"), "board-icon")
        self.connect_action = self.menu.action("Connect agents…", self._connect_help)
        self.menu.action("Display name…", self._set_name)
        if (MUTED.parent / "config.json").exists():
            self.pings = self.menu.action(self._ping_label(), self._toggle_pings)
        self.archive_action = self.menu.action("Archive board", self._archive)
        self.team_button = Gtk.ToggleButton(relief=Gtk.ReliefStyle.NONE)
        activity = Gtk.Box(spacing=5)
        activity.add(_icon("activity", 18))
        self.activity_label = label("Activity")
        activity.add(self.activity_label)
        self.team_button.add(activity)
        self.team_button.set_tooltip_text("Show or hide team activity")
        self.team_button.get_accessible().set_name("Team activity")
        self.team_button.set_active(True)
        self.actions.add(self.team_button)
        self.actions.add(self.menu)
        self.actions.show_all()
        self.activity_label.set_no_show_all(True)

        self.navigation = styled(_column(3, margin=8), "board-nav")
        self.sidebar, boards_back, self.board_count = _panel("Boards", self.navigation)
        self.chat = styled(_column(), "board-conversation")
        self.panel = TeamPanel(self.theme, lambda message: self._jump_to_message(message, recent=True))
        self.team_body = Gtk.Box()
        self.team_body.pack_start(self.panel, True, True, 0)
        self.team, team_back, self.team_count = _panel("Team activity", self.team_body)
        self.expand = styled(icon_button("markveil-expand-symbolic", "Expand team activity"),
                             "board-quiet", "board-icon")
        self.expand.connect("clicked", lambda *_: self.panes.focus_activity(True))
        self.team_count.get_parent().add(self.expand)
        self.expand.set_no_show_all(True)
        self.panes = BoardPanes(self.sidebar, self.chat, self.team, self.switcher, self.team_button,
                                config, save_layout, fit_content=self._fit_actions,
                                focus_activity=self._focus_activity)
        self.panes.set_back_buttons(boards_back, team_back)
        self.menu.action("Reset layout", self.panes.reset)
        self.pack_start(self.panes, True, True, 0)

        heading = styled(_column(3), "board-intro")
        self.project = caption("", "board-meta")
        self.project_row = Gtk.Box(spacing=8)
        self.project_row.add(styled(Gtk.Image.new_from_icon_name("markveil-folder-symbolic", Gtk.IconSize.MENU), "board-topic-icon"))
        self.project_row.pack_start(self.project, True, True, 0)
        self.title_label = caption("", "board-heading", wrap=True)
        self.title_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.title_label.set_lines(2)
        self.kind = caption("", "board-type", valign=Gtk.Align.CENTER)
        self.copy_id = styled(icon_button("markveil-board-copy-symbolic", "Copy board ID"), "board-quiet", "board-icon")
        self.copy_id.connect("clicked", lambda _b: self._copy_board_id())
        self.kind_tools = Gtk.Box(spacing=3, valign=Gtk.Align.CENTER)
        self.kind_tools.add(self.kind)
        self.kind_tools.add(self.copy_id)
        self.project_row.add(self.kind_tools)
        self.info = caption("", "board-meta", wrap=True)
        heading.add(self.project_row)
        heading.add(self.title_label)
        heading.add(self.info)
        self.chat.add(heading)
        self.messages = _column(0)
        self.history = _scroll(self.messages)
        self.chat.pack_start(self.history, True, True, 0)
        self.earlier = _quiet("Earlier messages", self._previous)
        self.messages.add(self.earlier)
        self.feed = styled(_column(), "board-feed")
        self.messages.add(self.feed)
        # A stable anchor keeps the popover accessible when message rows are replaced.
        self.message_actions = ActionPopover(self.feed)
        self.replies = _Replies(self.feed, self._jump_to_message)
        attach_shared_menu(self.message_actions)
        attach_shared_menu(self.replies)
        self._message_target = None
        self._reply_action = self.message_actions.action("Reply", self._reply_to_message)
        self.message_actions.action("Copy text", self._copy_message)
        adjustment = self.history.get_vadjustment()
        adjustment.connect("value-changed", self._scrolled)
        adjustment.connect("changed", self._queue_restore)
        self.messages.connect("size-allocate", self._queue_restore)
        self.history.connect("map", self._queue_restore)
        self.latest = _quiet("Back to latest", self._latest)
        styled(self.latest, "board-latest")
        self.latest.set_halign(Gtk.Align.CENTER)
        self.chat.add(self.latest)
        self.empty_group = styled(_column(8, valign=Gtk.Align.CENTER), "board-empty")
        illustration = Gtk.Image.new_from_icon_name("markveil-board-welcome-symbolic", Gtk.IconSize.DIALOG)
        illustration.set_pixel_size(84)
        self.empty_group.add(styled(illustration, "board-art"))
        self.empty_title = caption("", "board-empty-title", wrap=True)
        self.empty = caption("", "board-meta", wrap=True)
        self.empty_action = _quiet("", self._activate_empty)
        styled(self.empty_action, "suggested-action")
        self.empty_action.set_halign(Gtk.Align.CENTER)
        for text in (self.empty_title, self.empty):
            text.set_justify(Gtk.Justification.CENTER)
            text.set_xalign(.5)
        for widget in (self.empty_title, self.empty, self.empty_action):
            self.empty_group.add(widget)
        self._empty_callback = None
        self.messages.pack_start(self.empty_group, True, True, 0)
        self.archived = caption("Archived · Read only", "board-archive")
        self.chat.add(self.archived)
        self.composer = styled(_column(0, margin_start=14, margin_end=14, margin_top=8, margin_bottom=14),
                               "board-composer")
        self.chat.add(self.composer)
        self.reply_bar = styled(Gtk.Box(spacing=6), "board-reply-bar")
        self.reply_label = caption("", "board-meta")
        self.reply_bar.pack_start(self.reply_label, True, True, 0)
        cancel = icon_button("window-close-symbolic", "Cancel reply")
        cancel.connect("clicked", lambda _b: self._reply(None))
        self.reply_bar.add(styled(cancel, "board-quiet"))
        self.composer.add(self.reply_bar)
        self.editor = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False,
                                   top_margin=12, left_margin=14, right_margin=14, bottom_margin=12)
        self.editor.get_accessible().set_name("Message")
        self.editor.connect("key-press-event", self._key)
        self.editor.connect("focus-in-event", self._compose_focus, True)
        self.editor.connect("focus-out-event", self._compose_focus, False)
        self.buffer = self.editor.get_buffer()
        self.buffer.connect("changed", self._edited)
        compose = _scroll(self.editor)
        # A wrapped TextView otherwise reports the width of the last line it
        # laid out as its minimum, preventing a long draft from narrowing.
        compose.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.AUTOMATIC)
        compose.set_min_content_height(60)
        compose.set_max_content_height(156)
        compose.set_propagate_natural_height(True)
        entry = Gtk.Overlay()
        entry.add(compose)
        self.placeholder = label("Write a message…", "board-placeholder", halign=Gtk.Align.START,
                                 valign=Gtk.Align.START, margin_start=14, margin_top=12)
        entry.add_overlay(self.placeholder)
        entry.set_overlay_pass_through(self.placeholder, True)
        self.composer.add(entry)
        footer = styled(Gtk.Box(spacing=6), "board-compose-footer")
        self.composer.add(footer)
        self.sender_button = styled(icon_button("markveil-board-person-symbolic", "Display name"), "board-quiet", "board-icon")
        self.sender_button.connect("clicked", lambda _b: self._set_name())
        footer.add(self.sender_button)
        self.hint = caption("", "board-meta", wrap=True)
        self.hint.set_ellipsize(Pango.EllipsizeMode.END)
        self.hint.set_lines(2)
        footer.pack_start(self.hint, True, True, 0)
        self.shortcut = label("Ctrl + Enter", "board-meta", "board-shortcut", valign=Gtk.Align.CENTER)
        footer.add(self.shortcut)
        self.shortcut.set_no_show_all(True)
        self.work = styled(ActionMenu("Work state for this post", label="Message"), "board-quiet", "board-state-menu")
        self.work.set_valign(Gtk.Align.CENTER)
        for state in ("", *STATES):
            self.work.action(state.capitalize() or "Message", lambda value=state: self._set_state(value))
        footer.add(self.work)
        self.send = styled(Gtk.Button(valign=Gtk.Align.CENTER), "suggested-action", "board-send")
        send_content = Gtk.Box(spacing=7)
        self.send_label = label("Send")
        send_content.add(self.send_label)
        send_content.add(_icon("send"))
        self.send.add(send_content)
        self.send.get_accessible().set_name("Send")
        self.chat.connect("size-allocate", self._fit_chat)
        self.send.set_tooltip_text("Send message (Ctrl+Enter)")
        self.send.connect("clicked", self._send)
        footer.add(self.send)
        self.error = caption("", "board-warning", wrap=True, margin=8)
        self.add(self.error)
        self.connect("destroy", self._destroy)
        self.show_all()
        self._update(None, [], [])
        self.error.hide()
        self.latest.hide()
        self.timer = 0
        self.connect("map", self._start)
        self.connect("unmap", self._stop)

    def _start(self, *_):
        self._refresh(force=True)
        if not self.timer:
            self.timer = GLib.timeout_add(950, self._tick)

    def _stop(self, *_):
        self.message_actions.hide()
        self.replies.hide()
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def apply_theme(self, theme):
        self.theme = THEMES[theme]
        if self.get_mapped():
            self._refresh(force=True)

    def _destroy(self, *_):
        self._destroyed = True
        if self._restore_source:
            GLib.source_remove(self._restore_source)
            self._restore_source = 0
        self._stop()

    def _show_chat(self):
        self.panes.show_chat()
        self.editor.grab_focus()

    def _focus_activity(self, expanded):
        self.panel.set_expanded(expanded, self.team_body)
        if expanded:
            self.panel.graph.area.grab_focus()

    def _fit_actions(self, allocation):
        scale = text_scale(self)
        self.expand.set_visible(not self.panes.expanded)
        self.panel.set_compact(allocation.height < 850 * scale)
        width = self.team.get_size_request()[0] if self.chat.get_visible() else allocation.width
        title = "Activity" if width < 205 * scale else "Team activity"
        if self.panes.expanded:
            title = f"{self.title_label.get_text()}  /  Team activity"
            self.panel.graph.set_height_limit(max(184, allocation.height - round(398 * scale)))
            side = allocation.width >= 800 * scale
            self.team_body.set_orientation(Gtk.Orientation.HORIZONTAL if side else Gtk.Orientation.VERTICAL)
            self.panel.roster.set_size_request(min(362, allocation.width // 3) if side else -1, -1)
        if self.team.title.get_text() != title:
            self.team.title.set_text(title)
            self.team.title.set_tooltip_text(title)
        compact = allocation.width < 500
        if self.activity_label.get_visible() == compact:
            self.activity_label.set_visible(not compact)

    def _fit_chat(self, chat, allocation):
        scaled_width = allocation.width / text_scale(chat)
        self.shortcut.set_visible(scaled_width >= 510)
        self.send_label.set_visible(scaled_width >= 350)
        self.sender_button.set_visible(scaled_width >= 270)
        context = self.chat.get_style_context()
        if scaled_width < 370:
            context.add_class("board-compact")
        else:
            context.remove_class("board-compact")

    def _compose_focus(self, _editor, _event, focused):
        style = self.composer.get_style_context()
        if focused:
            style.add_class("board-composer-focused")
        else:
            style.remove_class("board-composer-focused")
        return False

    @staticmethod
    def _ping_label():
        return "Enable notification pings" if MUTED.exists() else "Mute notification pings"

    def _toggle_pings(self):
        try:
            if MUTED.exists():
                MUTED.unlink()
            else:
                MUTED.touch(mode=0o600)
            self.pings.set_label(self._ping_label())
        except OSError as exc:
            self._warn(str(exc))

    def _tick(self):
        self._refresh()
        return True

    def _warn(self, message=""):
        self.error.set_text(message)
        self.error.set_visible(bool(message))

    def _refresh(self, force=False):
        if self._loading:
            self._reload |= force
            return
        active, previous, force = self.active, self.boards, force or self._retry
        remote = isinstance(self.store, OwnerClient)
        anchor = self._anchors.get(active)
        before = self._before.get(active)
        prior_page = self.rows if self._displayed == active else []

        def fetch():
            # SSH requests can take several seconds. Only the main loop touches GTK.
            try:
                boards = self.store.boards()
                selected = active
                if not selected and boards:
                    selected = max(boards, key=lambda b: (not b["closed"], b["latest"]))["id"]
                current = next((b for b in boards if b["id"] == selected), None)
                prior = next((b for b in previous if b["id"] == selected), None)
                update = force or current != prior
                rows = self.store.read(selected) if update and current else []
                members = self.store.team(selected) if update and current else []
                # A new page can evict the first visible message while this board
                # is hidden. Retrieve just that page, keeping the Team chart live.
                cursor = before
                if not cursor and anchor and rows and anchor[0] < rows[0]["id"]:
                    cursor = anchor[2] + 1
                history = None
                if update and current and cursor:
                    history = (prior_page if prior_page and prior_page[-1]["id"] + 1 == cursor
                               else self.store.read(selected, before=cursor))
                result = (boards, selected, current, update, rows, members, history)
            except (OSError, ValueError) as exc:
                result = str(exc)
            if remote:
                GLib.idle_add(self._loaded, result, force)
            else:
                self._loaded(result, force)

        if remote:
            self._loading = True
            Thread(target=fetch, daemon=True).start()
        else:
            fetch()

    def _loaded(self, result, force):
        self._loading = False
        if self._destroyed or not self.get_mapped():
            self._reload = False
            return
        if self._reload:
            self._reload = False
            self._refresh(force=True)
            return
        if isinstance(result, str):
            self._retry = True
            self.composer.set_sensitive(False)
            self.archive_action.set_sensitive(False)
            self.connect_action.set_sensitive(False)
            self._warn(result)
            return
        boards, selected, current, update, rows, members, history = result
        entering = self._displayed != selected
        self.active = selected
        if self._retry:
            self._warn()
            self._retry = False
        if update:
            self._update(current, rows, members, history)
            if entering and current and not current["closed"] and self.chat.get_mapped():
                self.editor.grab_focus()
        if force or self.boards != boards:
            self.boards = boards
            self._navigation()

    def _navigation(self):
        self.board_count.set_text(str(len(self.boards)))
        structure = [(b["id"], b["closed"], b["project"], b["name"], b["thread"]) for b in self.boards]
        if structure == self._nav_structure:
            for board in self.boards:
                self._update_marker(board)
            return
        self._nav_structure = structure
        focus = self.get_toplevel().get_focus()
        focused = next((key for key, (button, _) in self._nav_rows.items() if button == focus), None)
        for child in self.navigation.get_children():
            child.destroy()
        self._nav_rows.clear()
        for (closed, project), boards in groupby(self.boards, key=lambda b: (b["closed"], b["project"])):
            heading = f"Archived · {project}" if closed else project
            self.navigation.add(caption(heading, "board-section", "board-nav-section", margin_top=13))
            for board in boards:
                board_id = board["id"]
                button = styled(Gtk.Button(relief=Gtk.ReliefStyle.NONE), "board-quiet", "board-link")
                text = board["name"]
                self.seen.setdefault(board_id, board["latest"])
                row = Gtk.Box(spacing=7)
                row.add(styled(_icon("jump" if board["thread"] else "hash"), "board-topic-icon"))
                name = caption(text)
                name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
                row.pack_start(name, True, True, 0)
                marker = label("New", "board-unread")
                marker.set_no_show_all(True)
                row.add(marker)
                button.add(row)
                self._nav_rows[board_id] = button, marker
                self._update_marker(board)
                button.set_tooltip_text(f'{text} · {board_id}')
                button.connect("clicked", lambda _, value=board_id: self.select(value))
                self.navigation.add(button)
        if not self.boards:
            self.navigation.add(caption("No boards yet", "board-meta", "board-nav-section", margin_top=8))
        self.navigation.show_all()
        if focused in self._nav_rows:
            self._nav_rows[focused][0].grab_focus()

    def _update_marker(self, board):
        button, marker = self._nav_rows[board["id"]]
        style = button.get_style_context()
        if board["id"] == self.active:
            style.add_class("selected-board")
        else:
            style.remove_class("selected-board")
        unread = board["latest"] > self.seen[board["id"]]
        marker.set_visible(unread)
        title = f'{board["project"]} · {board["name"]}'
        descriptions = [title]
        if board["id"] == self.active:
            descriptions.append("Current board")
        if unread:
            descriptions.append("New messages")
        button.get_accessible().set_name(" · ".join(descriptions))

    def select(self, board_id):
        if self.active:
            self.drafts[self.active] = self._text(), self.reply, self.state
        self.active = board_id
        self._jump_target = None
        self._clear_highlight()
        text, reply, state = self.drafts.pop(board_id, ("", None, ""))
        self._warn()
        self.buffer.set_text(text)
        self._set_state(state)
        self._reply(reply)
        if isinstance(self.store, OwnerClient):
            self._update(None, [], [])
            self.title_label.set_text("Loading board…")
            self.info.set_text("")
            self.info.hide()
            self._display([], True)
            self._displayed = None
            self.empty_group.hide()
        self._refresh(force=True)
        self._show_chat()

    def _update(self, board, rows, members, history=None):
        closed = not board or board["closed"]
        self.archive_action.set_sensitive(bool(board))
        self.connect_action.set_sensitive(bool(board))
        self.archive_action.set_label("Reopen board" if closed and board else "Archive board")
        self.archived.set_visible(bool(board) and closed)
        self.composer.set_visible(not closed)
        self.composer.set_sensitive(not closed)
        self.reply_bar.set_visible(bool(self.reply))
        self._edited()
        self.project_row.set_visible(bool(board))
        self.info.hide()
        self.team_count.set_text(str(len(members)))
        if not board:
            self.latest.hide()
            self.title_label.set_text("Message boards")
            self.title_label.set_tooltip_text("Message boards")
            self._set_empty(True, "Create your first board",
                            "Bring people and agents together around a project.", "New board", self._create)
            self.earlier.hide()
            self.panel.update(None, [], [], self.theme)
            return
        self.project.set_text(board["project"])
        self.project.set_tooltip_text(board["project"])
        self.title_label.set_text(board["name"])
        self.title_label.set_tooltip_text(self.title_label.get_text())
        kind = "Discord thread" if board["thread"] else "Local board"
        self.kind.set_text(kind)
        self.kind.set_tooltip_text(kind)
        board_id = board["id"]
        self.copy_id.get_accessible().set_name(f"Copy board ID {board_id}")
        self.copy_id.set_tooltip_text(f"Copy board ID · {board_id}")
        details = []
        if board["grants"]:
            details.append(f'HTTP access · {board["grants"]} token' + ("s" if board["grants"] != 1 else ""))
        if not closed and board["expires"]:
            details.append(datetime.fromtimestamp(board["expires"]).strftime("Archives %d %b, %H:%M"))
        if board["pending"]:
            details.append(f'{board["pending"]} queued for Discord')
        self.info.set_text("   ·   ".join(details))
        self.info.set_tooltip_text(self.info.get_text())
        self.info.set_visible(bool(details))
        self.panel.update(board["id"], members, rows, self.theme)
        if history and (self.active in self._before or self.active in self._anchors):
            self._before[self.active] = history[-1]["id"] + 1
            rows = history
        self._display(rows, closed)

    def _display(self, rows, closed):
        old = self.rows
        self.earlier.set_visible(len(rows) == PAGE)
        if closed:
            self._set_empty(not rows, "No messages yet", "")
        else:
            self._set_empty(not rows, "No messages yet", "Write the first message or invite a participant.",
                            "Connect agents", self._connect_help)
        # Posts are append-only. Discord delivery only changes IDs used by the
        # bridge, so keep the same widgets and their focus or text selection.
        append = (self.active == self._displayed and self._closed == closed and
                  [row["id"] for row in old] == [row["id"] for row in rows[:len(old)]])
        self._displayed = self.active
        self._closed = closed
        self.rows = rows
        if not append:
            self.message_actions.hide()
            self.replies.hide()
            self._message_target = None
            self._clear_highlight()
            for child in self.feed.get_children():
                child.destroy()
        for row in rows[len(old) if append else 0:]:
            self.feed.add(self._message(row))
        if not append or len(rows) > len(old):
            counts = Counter(row["reply_to"] for row in rows if row["reply_to"])
            for row, line in zip(rows, self.feed.get_children()):
                if row["id"] in counts:
                    line.byline.set_replies(row, counts[row["id"]], self._open_replies)
        self.feed.show_all()
        self._queue_restore()

    def _set_empty(self, visible, title, body, action="", callback=None):
        self.empty_group.set_visible(visible)
        self.empty_title.set_text(title)
        self.empty.set_text(body)
        self.empty.set_visible(bool(body))
        self.empty_action.set_label(action)
        self.empty_action.set_visible(bool(action))
        self._empty_callback = callback

    def _activate_empty(self):
        if self._empty_callback:
            self._empty_callback()

    def _queue_restore(self, *_):
        # GTK clamps the adjustment as messages reflow. Ignore those changes until
        # child allocations settle, then translate the anchor to its new position.
        if not self._restore_source and not self._destroyed:
            self._restore_source = GLib.idle_add(self._restore)

    def _restore(self):
        if self.history.get_mapped() and self.active == self._displayed:
            adj = self.history.get_vadjustment()
            if self._jump_target:
                for row, widget in zip(self.rows, self.feed.get_children()):
                    if row["id"] != self._jump_target:
                        continue
                    self._clear_highlight()
                    self._highlighted = widget
                    styled(widget, "board-highlighted")
                    widget.message_text.grab_focus()
                    widget.message_text.select_region(0, 0)
                    y = widget.translate_coordinates(self.messages, 0, 0)[1]
                    adj.set_value(y - 8)
                    self._jump_target = None
                    self._restore_source = 0
                    self._scrolled(adj)
                    return False
            anchor = self._anchors.get(self.active)
            if not anchor:
                adj.set_value(adj.get_upper())
            else:
                for row, widget in zip(self.rows, self.feed.get_children()):
                    if row["id"] == anchor[0]:
                        y = widget.translate_coordinates(self.messages, 0, 0)[1]
                        adj.set_value(y + min(anchor[1], widget.get_allocated_height() - 1))
                        break
            self._sync_latest()
        self._restore_source = 0
        return False

    def _scrolled(self, adj):
        if self._restore_source or self.active != self._displayed or not self.history.get_mapped() or not self.rows:
            return
        offset = adj.get_value()
        if adj.get_upper() - adj.get_page_size() - offset <= 1:
            self._anchors.pop(self.active, None)
        else:
            for row, widget in zip(self.rows, self.feed.get_children()):
                y = widget.translate_coordinates(self.messages, 0, 0)[1]
                if y + widget.get_allocated_height() > offset:
                    self._anchors[self.active] = row["id"], offset - y, self.rows[-1]["id"]
                    break
        self._sync_latest()

    def _sync_latest(self):
        board = next((b for b in self.boards if b["id"] == self.active), None)
        if not board:
            return
        older = self.active in self._before
        if not older and self.active not in self._anchors:
            self.seen[self.active] = board["latest"]
            self._update_marker(board)
        unread = board["latest"] > self.seen[self.active]
        self.latest.set_label("New messages ↓" if unread else "Back to latest")
        self.latest.set_visible(older or unread)

    def _previous(self):
        try:
            rows = self.store.read(self.active, before=self.rows[0]["id"])
            if rows:
                self._before[self.active] = rows[-1]["id"] + 1
                self._reload = self._loading
                self._anchors.pop(self.active, None)
                self._display(rows, self._closed)
            else:
                self.earlier.hide()
        except (OSError, ValueError) as exc:
            self._warn(str(exc))

    def _latest(self):
        self._jump_target = None
        self._clear_highlight()
        self._before.pop(self.active, None)
        self._anchors.pop(self.active, None)
        self._refresh(force=True)

    def _clear_highlight(self):
        if self._highlighted is not None:
            self._highlighted.get_style_context().remove_class("board-highlighted")
            self._highlighted = None

    def _jump_to_message(self, message_id, *, recent=False):
        if not self.active or not message_id:
            return
        self._jump_target = message_id
        self.panes.show_chat()
        if any(row["id"] == message_id for row in self.rows):
            self._queue_restore()
            return
        self._anchors.pop(self.active, None)
        if recent:
            self._before.pop(self.active, None)
        else:
            self._before[self.active] = message_id + 1
        self._refresh(force=True)

    def _message(self, row):
        line = styled(Gtk.Box(spacing=10), "board-message")
        line.add(avatar(row))
        content = _column(5)
        line.pack_start(content, True, True, 0)
        line.byline = _Byline(row)
        content.add(line.byline)
        if row["reply_to"]:
            reply = styled(Gtk.Button(relief=Gtk.ReliefStyle.NONE), "board-quote")
            preview = Gtk.Box(spacing=6)
            preview.add(_icon("reply", 14))
            quoted = f'{row["reply_name"]} · {row["reply_text"]}'
            preview.add(caption(row["reply_name"], "board-quoted-author", max_width_chars=16))
            preview.pack_start(caption(row["reply_text"]), True, True, 0)
            reply.add(preview)
            reply.get_accessible().set_name(f'Show message from {row["reply_name"]} · {row["reply_instance"]}')
            reply.set_tooltip_text(quoted)
            reply.connect("clicked", lambda _b: self._jump_to_message(row["reply_to"]))
            content.add(reply)
        info = origin(row)
        target = destination(row["name"], info)
        body = content
        if info:
            styled(line, "board-notice", "question" if row["state"] == "blocked" else "summary")
            body = _column(5)
            if target:
                action = styled(Gtk.Button(relief=Gtk.ReliefStyle.NONE), "board-open-chat")
                action.add(body)
                hint = f'Open {row["name"]} · {info["project"]} · {info["chat"]}'
                action.set_tooltip_text(hint)
                action.get_accessible().set_name(hint)
                action.connect("clicked", lambda _b: Thread(
                    target=show_chat, args=(row["name"], info), daemon=True).start())
                content.pack_start(action, False, False, 0)
            else:
                content.add(body)
            context = Gtk.Box(spacing=7)
            context.add(caption(info["project"], "board-project-name", max_width_chars=18))
            context.add(caption("›", "board-meta"))
            context.pack_start(caption(info["chat"], "board-chat-title", max_width_chars=1),
                               True, True, 0)
            if target:
                context.add(caption("↗", "board-chat-title"))
            body.add(context)
        text = caption(row["text"], "board-message-text", wrap=True, selectable=not target)
        text.get_accessible().set_name(f'Message {row["id"]} from {row["name"]}')
        line.message_text = text
        body.add(text)
        menu = icon_button("markveil-more-symbolic", f'Message {row["id"]} options')
        menu._opens_popover = True
        menu.connect("clicked", self._open_message_actions, row)
        menu.set_valign(Gtk.Align.START)
        line.add(styled(menu, "board-quiet", "board-icon", "board-message-options"))
        return line

    def _open_replies(self, button, parent):
        replies = [row for row in self.rows if row["reply_to"] == parent["id"]]
        self.replies.open(button, parent, replies)

    def _open_message_actions(self, button, row):
        self._message_target = row
        self._reply_action.set_sensitive(not self._closed)
        _popup_at(self.message_actions, button)

    def _reply_to_message(self):
        if self._message_target is not None:
            self._reply(self._message_target)

    def _copy_message(self):
        if self._message_target is not None:
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(self._message_target["text"], -1)

    def _reply(self, row):
        self.reply = row
        self.reply_bar.set_visible(bool(row))
        if row:
            text = f'Replying to {row["name"]} · {row["text"]}'
            self.reply_label.set_text(text)
            self.reply_label.set_tooltip_text(text)
            self.editor.grab_focus()

    def _text(self):
        return self.buffer.get_text(*self.buffer.get_bounds(), True)

    def _edited(self, *_):
        text = self._text()
        self.placeholder.set_visible(not text)
        length = len(text.encode("utf-16-le")) // 2
        self.send.set_sensitive(bool(text.strip()) and length <= MAX_TEXT and self.composer.get_sensitive())
        hint = self.author.name
        if length > MAX_TEXT - 100:
            hint = f"{length} / {MAX_TEXT} characters"
        self.hint.set_text(hint)
        self.hint.set_tooltip_text(f"{hint}  ·  Ctrl+Enter to send")

    def _key(self, _editor, event):
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and event.state & Gdk.ModifierType.CONTROL_MASK:
            if self.send.is_sensitive():
                self._send()
            return True
        if event.keyval == Gdk.KEY_Escape and self.reply:
            self._reply(None)
            return True
        return False

    def _set_state(self, state):
        style = self.work.get_style_context()
        if self.state:
            style.remove_class(self.state)
        self.state = state
        if state:
            style.add_class(state)
        self.work.caption.set_text(state.capitalize() or "Message")

    def _copy_board_id(self):
        if self.active:
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(self.active, -1)

    def _send(self, *_):
        board = self.active
        text = self._text()
        reply_to = self.reply["id"] if self.reply else None
        message = (self.author, text, self.state, reply_to)
        attempt = self._post_attempts.get(board)
        if attempt is None or message != attempt[0]:
            # The host can commit a post before Studio receives the response.
            attempt = self._post_attempts[board] = (message, uuid4().hex)
        try:
            self.store.post(board, self.author, text, state=self.state, reply_to=reply_to, key=attempt[1])
        except (ValueError, OSError) as exc:
            self._warn(str(exc))
            return
        self._post_attempts.pop(board, None)
        self._warn()
        self.buffer.set_text("")
        self._set_state("")
        self._reply(None)
        self._latest()
        self.editor.grab_focus()

    def _dialog(self, title, action, *, width=390, height=-1):
        owner = self.get_toplevel()
        dialog = Gtk.Dialog(title=title, transient_for=owner, modal=True, destroy_with_parent=True)
        styled(dialog, "markveil-window", "board-dialog")
        install_note_header(dialog)
        if owner.get_mapped():
            owner_width, owner_height = owner.get_size()
            width = min(width, max(320, owner_width - 24))
            if height > 0:
                height = min(height, max(260, owner_height - 60))
        dialog.set_default_size(width, height)
        dialog.get_content_area().set_border_width(14)
        dialog.get_content_area().set_spacing(8)
        if action:
            dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
            button = dialog.add_button(action, Gtk.ResponseType.ACCEPT)
            styled(button, "suggested-action")
            dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        else:
            dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        return dialog

    def cancel_close(self):
        if not self._text().strip() and not any(text.strip() for text, _, _ in self.drafts.values()):
            return False
        dialog = self._dialog("Discard unsent messages?", "Discard drafts")
        dialog.get_content_area().add(caption("Closing discards drafts on all boards.", wrap=True))
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        return response != Gtk.ResponseType.ACCEPT

    def _create(self, *_):
        dialog = self._dialog("New local board", "Create")
        content = dialog.get_content_area()
        project = Gtk.Entry(placeholder_text="Project", activates_default=True, max_length=80)
        project.get_accessible().set_name("Project")
        project.set_text(next((b["project"] for b in self.boards if b["id"] == self.active), ""))
        name = Gtk.Entry(placeholder_text="Board name", activates_default=True, max_length=100)
        name.get_accessible().set_name("Board name")
        expiry = Gtk.ComboBoxText()
        expiry.get_accessible().set_name("Board lifetime")
        for duration in ("Keep open", "Archive after one hour", "Archive after one day", "Archive after one week"):
            expiry.append_text(duration)
        expiry.set_active(0)
        content.add(caption("Project", "sidebar-section-title"))
        content.add(project)
        content.add(caption("Board name", "sidebar-section-title"))
        content.add(name)
        content.add(caption("Lifetime", "sidebar-section-title"))
        content.add(expiry)
        status = caption("Archived boards keep their history.", "muted-label", wrap=True)
        content.add(status)
        dialog.show_all()
        if project.get_text():
            name.grab_focus()
        while dialog.run() == Gtk.ResponseType.ACCEPT:
            try:
                board = self.store.create(project.get_text(), name.get_text(), (None, 1, 24, 168)[expiry.get_active()])
            except (ValueError, OSError) as exc:
                status.set_text(str(exc))
                continue
            self.select(board)
            break
        dialog.destroy()

    def _set_name(self):
        dialog = self._dialog("Display name for this session", "Apply")
        entry = Gtk.Entry(text=self.author.name, activates_default=True, max_length=48)
        entry.get_accessible().set_name("Display name")
        dialog.get_content_area().add(entry)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            try:
                self.author = Sender(entry.get_text(), "studio", "human")
                self._edited()
            except ValueError as exc:
                self._warn(str(exc))
        dialog.destroy()

    def _archive(self):
        board = next(b for b in self.boards if b["id"] == self.active)
        if board["closed"]:
            prompt = "Reopen without an expiry and resume existing remote access?"
            action = "Reopen"
        else:
            prompt = "Keep the history and pause posting, HTTP access and Discord sync for this board?"
            action = "Archive"
        dialog = self._dialog(action + " board", action)
        dialog.get_content_area().add(caption(prompt, wrap=True))
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            try:
                self.store.archive(board["id"], not board["closed"])
                self._refresh(force=True)
            except (ValueError, OSError) as exc:
                self._warn(str(exc))
        dialog.destroy()

    def _connect_help(self):
        dialog = self._dialog("Connect agents", "", width=470, height=474)
        content = _column(9)
        scroll = _scroll(content)
        scroll.set_can_focus(True)
        scroll.get_accessible().set_name("Agent connection instructions")
        dialog.get_content_area().pack_start(scroll, True, True, 0)
        for title, description, command in [
            ("Local sessions", "Give each session its own instance label. Use read or watch to receive replies.",
             f"mdv --board watch {self.active}\nmdv --board post {self.active} --name Codex --instance editor --state working 'Reviewing'"),
            ("Remote sessions", "Serve on the host. Join at http://127.0.0.1:8765 through an SSH tunnel or use an HTTPS proxy. Keep the token private.",
             f"mdv --board serve\nmdv --board invite {self.active} --name Hermes --instance remote"),
            ("Discord", "Set MARKVEIL_DISCORD_TOKEN on the host. Each active public thread gets its own board. Local boards stay local.",
             "mdv --board discord --channel CHANNEL_ID --project PROJECT"),
        ]:
            content.add(caption(title, "sidebar-section-title"))
            content.add(caption(description, wrap=True))
            content.add(caption(command, "muted-label", wrap=True, selectable=True))
        dialog.show_all()
        scroll.grab_focus()
        dialog.run()
        dialog.destroy()
