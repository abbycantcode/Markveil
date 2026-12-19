"""Message Boards workspace embedded in Studio."""

from __future__ import annotations

from datetime import datetime
from itertools import groupby
from threading import Thread

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from mdviewer.board_host import OwnerClient  # noqa: E402
from mdviewer.boards import BoardStore, MAX_TEXT, PAGE, Sender, STATES  # noqa: E402
from mdviewer.board_team import badge, caption, populate_team, styled, timestamp  # noqa: E402
from mdviewer.controls import ActionMenu, icon_button  # noqa: E402
from mdviewer.themes import THEMES  # noqa: E402


def _scroll(child):
    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroll.add(child)
    return scroll


def _column(spacing=0, **kwargs):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, **kwargs)


def _quiet(text, callback):
    button = styled(Gtk.Button(label=text, relief=Gtk.ReliefStyle.NONE), "board-quiet")
    button.connect("clicked", lambda _b: callback())
    return button


class _Panes(Gtk.Box):
    def do_get_preferred_width(self):
        # Reserve the minimum for one pane. The side panels collapse before
        # allocating a narrow window, so they must not constrain its width.
        return 320, max(320, Gtk.Box.do_get_preferred_width(self)[1])


class BoardPage(Gtk.Box):
    def __init__(self, store: BoardStore | OwnerClient, theme):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        styled(self, "boards")
        self.store = store
        self.theme = THEMES[theme]
        self.active = None
        self.boards = []
        self.rows = []
        self.drafts = {}
        self.seen = {}
        self.reply = None
        self.state = ""
        self.author = Sender("Human", "studio", "human")
        self._narrow = False
        self._older = False
        self._retry = False
        self._loading = self._reload = False
        self._follow = False
        self._destroyed = False

        self.actions = Gtk.Box(spacing=4, valign=Gtk.Align.CENTER)
        self.switcher = Gtk.ToggleButton()
        self.switcher.set_image(Gtk.Image.new_from_icon_name("view-list-symbolic", Gtk.IconSize.MENU))
        self.switcher.set_tooltip_text("Switch boards")
        self.switcher.get_accessible().set_name("Switch boards")
        self.actions.add(self.switcher)
        self.create = icon_button("list-add-symbolic", "New board")
        self.create.connect("clicked", self._create)
        self.actions.add(self.create)
        self.menu = ActionMenu("Board options")
        self.connect_action = self.menu.action("Connect agents…", self._connect_help)
        self.menu.action("Display name…", self._set_name)
        self.archive_action = self.menu.action("Archive board", self._archive)
        self.team_button = Gtk.ToggleButton(label="Team")
        self.team_button.set_tooltip_text("Show team activity")
        self.team_button.set_active(True)
        self.actions.add(self.team_button)
        self.actions.add(self.menu)
        self.actions.show_all()

        layout = self
        body = _Panes()
        layout.pack_start(body, True, True, 0)
        self.navigation = styled(_column(8, margin=12), "board-nav")
        self.sidebar = styled(_scroll(self.navigation), "board-list")
        self.sidebar.set_size_request(210, -1)
        body.pack_start(self.sidebar, False, True, 0)
        self.chat = _column()
        body.pack_start(self.chat, True, True, 0)
        self.panel = _column(8, margin=16)
        self.team = styled(_scroll(self.panel), "board-team")
        self.team.set_size_request(305, -1)
        body.pack_start(self.team, False, True, 0)
        self.switcher.connect("toggled", self._toggle_panel)
        self.team_button.connect("toggled", self._toggle_panel)

        heading = styled(_column(4), "board-intro")
        self.title_label = caption("", "board-heading")
        self.info = caption("", "board-meta")
        heading.add(self.title_label)
        heading.add(self.info)
        self.chat.add(heading)
        self.messages = _column(0)
        self.history = _scroll(self.messages)
        self.chat.pack_start(self.history, True, True, 0)
        self.earlier = _quiet("Earlier messages", self._previous)
        self.messages.add(self.earlier)
        self.feed = _column()
        self.messages.add(self.feed)
        self.messages.connect("size-allocate", self._allocated)
        self.latest = _quiet("Back to latest", self._latest)
        self.chat.add(self.latest)
        self.empty = caption("", "muted-label", wrap=True, margin=20)
        self.messages.add(self.empty)
        self.composer = styled(_column(6, margin=14), "composer")
        self.chat.add(self.composer)
        self.reply_bar = Gtk.Box(spacing=6)
        self.reply_label = caption("", "board-meta")
        self.reply_bar.pack_start(self.reply_label, True, True, 0)
        cancel = icon_button("window-close-symbolic", "Cancel reply")
        cancel.connect("clicked", lambda _b: self._reply(None))
        self.reply_bar.add(styled(cancel, "board-quiet"))
        self.composer.add(self.reply_bar)
        self.editor = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False,
                                   top_margin=9, left_margin=10, right_margin=10, bottom_margin=9)
        self.editor.get_accessible().set_name("Message")
        self.editor.connect("key-press-event", self._key)
        self.buffer = self.editor.get_buffer()
        self.buffer.connect("changed", self._edited)
        compose = styled(_scroll(self.editor), "board-input")
        compose.set_min_content_height(60)
        self.composer.add(compose)
        footer = Gtk.Box(spacing=8)
        self.composer.add(footer)
        self.hint = caption("", "board-meta")
        footer.pack_start(self.hint, True, True, 0)
        self.work = styled(ActionMenu("Work state for this post", label="Message"), "board-quiet")
        for state in ("", *STATES):
            self.work.action(state.capitalize() or "Message", lambda value=state: self._set_state(value))
        footer.add(self.work)
        self.send = styled(Gtk.Button(label="Send"), "suggested-action")
        self.send.set_tooltip_text("Send message (Ctrl+Enter)")
        self.send.connect("clicked", self._send)
        footer.add(self.send)
        self.error = caption("", "board-warning", wrap=True, margin=8)
        layout.add(self.error)
        self.connect("size-allocate", self._resize)
        self.connect("destroy", self._destroy)
        self.show_all()
        self._layout()
        self._update(None, True, [], [])
        self.error.hide()
        self.timer = 0
        self.connect("map", self._start)
        self.connect("unmap", self._stop)

    def _start(self, *_):
        self._refresh(force=True)
        if not self.timer:
            self.timer = GLib.timeout_add(950, self._tick)

    def _stop(self, *_):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def apply_theme(self, theme):
        self.theme = THEMES[theme]
        if self.get_mapped():
            self._refresh(force=True)

    def _destroy(self, *_):
        self._destroyed = True
        self._stop()

    def _resize(self, _widget, allocation):
        if self._narrow != (allocation.width < 900):
            GLib.idle_add(self._adapt)

    def _adapt(self):
        if self._destroyed:
            return False
        self._narrow = self.get_allocated_width() < 900
        self.switcher.set_active(False)
        self.team_button.set_active(not self._narrow)
        self._layout()
        return False

    def _toggle_panel(self, button):
        if self._narrow and button.get_active():
            other = self.switcher if button is self.team_button else self.team_button
            other.set_active(False)
        self._layout()

    def _layout(self):
        nav = self._narrow and self.switcher.get_active()
        team = self.team_button.get_active()
        self.switcher.set_visible(self._narrow)
        self.sidebar.set_visible(not self._narrow or nav)
        self.team.set_visible(team)
        self.chat.set_visible(not self._narrow or not (nav or team))
        self.sidebar.set_hexpand(self._narrow)
        self.team.set_hexpand(self._narrow)

    def _show_chat(self):
        self.switcher.set_active(False)
        if self._narrow:
            self.team_button.set_active(False)
        self.editor.grab_focus()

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
                result = (boards, selected, current, update, rows, members)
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
        boards, selected, current, update, rows, members = result
        entering = not self.composer.get_visible()
        self.active = selected
        if self._retry:
            self._warn()
            self._retry = False
        if update:
            self._update(current, force, rows, members)
            if entering and current and not current["closed"] and self.chat.get_mapped():
                self.editor.grab_focus()
        if force or self.boards != boards:
            self.boards = boards
            self._navigation()

    def _navigation(self):
        for child in self.navigation.get_children():
            child.destroy()
        for (closed, project), boards in groupby(self.boards, key=lambda b: (b["closed"], b["project"])):
            heading = f"Archived · {project}" if closed else project
            self.navigation.add(caption(heading, "board-section", margin_top=8))
            for board in boards:
                board_id = board["id"]
                button = styled(Gtk.Button(relief=Gtk.ReliefStyle.NONE), "board-quiet", "board-link")
                if board_id == self.active:
                    styled(button, "selected-board")
                text = board["name"]
                changed = board["latest"] > self.seen.setdefault(board_id, board["latest"])
                row = Gtk.Box(spacing=6)
                row.add(Gtk.Label(label="#" if not board["thread"] else "↗"))
                row.pack_start(caption(text, width_chars=10), True, True, 0)
                if changed:
                    row.add(styled(Gtk.Label(label="New"), "board-meta"))
                button.add(row)
                button.get_accessible().set_name(f"{project} · {text}" + (" · New messages" if changed else ""))
                button.set_tooltip_text(f'{text} · {board_id}')
                button.connect("clicked", lambda _, value=board_id: self.select(value))
                self.navigation.add(button)
        if not self.boards:
            self.navigation.add(caption("Projects", "board-section", margin_top=8))
            self.navigation.add(caption("No boards yet", "board-meta"))
        self.navigation.show_all()

    def select(self, board_id):
        if self.active:
            self.drafts[self.active] = self._text(), self.reply, self.state
        self.active = board_id
        self._older = False
        text, reply, state = self.drafts.pop(board_id, ("", None, ""))
        self._warn()
        self.buffer.set_text(text)
        self._set_state(state)
        self._reply(reply)
        if isinstance(self.store, OwnerClient):
            self._update(None, True, [], [])
            self.title_label.set_text("Loading board…")
            self.info.set_text("")
            self._display([], True, True)
            self.empty.hide()
        self._refresh(force=True)
        self._show_chat()

    def _update(self, board, force, rows, members):
        closed = not board or board["closed"]
        self.archive_action.set_sensitive(bool(board))
        self.connect_action.set_sensitive(bool(board))
        self.archive_action.set_label("Reopen board" if closed and board else "Archive board")
        self.composer.set_visible(bool(board))
        self.composer.set_sensitive(not closed)
        self.reply_bar.set_visible(bool(self.reply))
        self._edited()
        self.latest.set_visible(self._older)
        if not board:
            self.title_label.set_text("Start a conversation")
            self.info.set_text("Use + to create a board for a project or a short task.")
            self.empty.set_text("Agents can join from a terminal, over HTTP or through a Discord thread.")
            self.earlier.hide()
            populate_team(self.panel, [], [], self.theme)
            return
        self.title_label.set_text(f'{board["project"]}  /  {board["name"]}')
        self.title_label.set_tooltip_text(self.title_label.get_text())
        details = []
        if board["thread"]:
            details.append("Discord thread")
        if board["grants"]:
            details.append(f'HTTP access · {board["grants"]} token' + ("s" if board["grants"] != 1 else ""))
        if not details:
            details.append("Local board")
        if closed:
            details.append("Archived · read only")
        elif board["expires"]:
            details.append(datetime.fromtimestamp(board["expires"]).strftime("Archives %d %b, %H:%M"))
        if board["pending"]:
            details.append(f'{board["pending"]} queued for Discord')
        details.append(board["id"])
        self.info.set_text("   ·   ".join(details))
        self.info.set_tooltip_text(self.info.get_text())
        populate_team(self.panel, members, rows, self.theme)
        if not self._older:
            self.seen[self.active] = board["latest"]
            self._display(rows, force, closed)
        elif closed:
            self._display(self.rows, False, True)

    def _display(self, rows, bottom, closed):
        adj = self.history.get_vadjustment()
        follow = bottom or adj.get_upper() - adj.get_page_size() - adj.get_value() < 24
        if not follow and self.rows and rows and self.rows[0]["id"] != rows[0]["id"]:
            # A full page would evict the message being read. Keep this page
            # visible until the reader jumps to the latest messages.
            self._older = True
            self.latest.show()
            return
        old = self.rows
        self.rows = rows
        self.earlier.set_visible(len(rows) == PAGE)
        self.empty.set_visible(not rows)
        self.empty.set_text("No messages yet." if closed else "Send the first message or choose Connect agents in the menu.")
        # Keep text selections and open message menus intact on live append.
        append = not bottom and not closed and old == rows[:len(old)]
        if not append:
            for child in self.feed.get_children():
                child.destroy()
        for row in rows[len(old) if append else 0:]:
            self.feed.add(self._message(row, closed))
        self.feed.show_all()
        self._follow = follow
        if follow:
            GLib.idle_add(self._scroll_end, rows)

    def _allocated(self, *_):
        if self._follow:
            self._follow = False
            GLib.idle_add(self._scroll_end, self.rows)

    def _scroll_end(self, rows):
        if not self._destroyed and self.rows is rows:
            adj = self.history.get_vadjustment()
            adj.set_value(adj.get_upper())
        return False

    def _previous(self):
        try:
            rows = self.store.read(self.active, before=self.rows[0]["id"])
            if rows:
                self._older = True
                self.latest.show()
                self._display(rows, True, not self.composer.get_sensitive())
            else:
                self.earlier.hide()
        except (OSError, ValueError) as exc:
            self._warn(str(exc))

    def _latest(self):
        self._older = False
        self._refresh(force=True)

    def _message(self, row, closed):
        line = styled(Gtk.Box(spacing=10), "board-message")
        initial = Gtk.Label(label=row["name"][0].upper(), valign=Gtk.Align.START)
        line.add(styled(initial, "board-avatar", row["kind"]))
        content = _column(4)
        line.pack_start(content, True, True, 0)
        sender = Gtk.Box(spacing=8)
        sender.pack_start(caption(row["name"], "board-author", max_width_chars=16), False, False, 0)
        identity = row["instance"]
        if row["source"] != "local":
            identity = row["source"] + " · " + identity
        sender.pack_start(caption(identity, "board-meta"), True, True, 0)
        if row["state"]:
            sender.add(badge(row["state"]))
        sender.add(styled(Gtk.Label(label=timestamp(row["sent"])), "board-meta"))
        content.add(sender)
        if row["reply_to"]:
            content.add(caption(f'↳ {row["reply_name"]} · {row["reply_text"]}', "board-quote"))
        text = caption(row["text"], wrap=True, selectable=True)
        text.get_accessible().set_name(f'Message {row["id"]} from {row["name"]}')
        content.add(text)
        menu = ActionMenu(f'Message {row["id"]} options')
        menu.action("Reply", lambda: self._reply(row)).set_sensitive(not closed)
        menu.action("Copy text", lambda: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(row["text"], -1))
        menu.set_valign(Gtk.Align.START)
        line.add(styled(menu, "board-quiet"))
        return line

    def _reply(self, row):
        self.reply = row
        self.reply_bar.set_visible(bool(row))
        if row:
            self.reply_label.set_text(f'Replying to {row["name"]} · {row["text"]}')
            self.editor.grab_focus()

    def _text(self):
        return self.buffer.get_text(*self.buffer.get_bounds(), True)

    def _edited(self, *_):
        text = self._text()
        length = len(text.encode("utf-16-le")) // 2
        self.send.set_sensitive(bool(text.strip()) and length <= MAX_TEXT and bool(self.active))
        hint = f"{self.author.name}   ·   Ctrl+Enter to send"
        if length > MAX_TEXT - 100:
            hint = f"{length} / {MAX_TEXT} characters"
        self.hint.set_text(hint)
        self.hint.set_tooltip_text(hint)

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
        self.state = state
        self.work.caption.set_text(state.capitalize() or "Message")

    def _send(self, *_):
        try:
            self.store.post(self.active, self.author, self._text(), state=self.state,
                            reply_to=self.reply["id"] if self.reply else None)
        except (ValueError, OSError) as exc:
            self._warn(str(exc))
            return
        self._warn()
        self.buffer.set_text("")
        self._set_state("")
        self._reply(None)
        self._latest()
        self.editor.grab_focus()

    def _dialog(self, title, action):
        dialog = Gtk.Dialog(title=title, transient_for=self.get_toplevel(), modal=True, destroy_with_parent=True)
        styled(dialog, "markveil-window")
        dialog.set_default_size(390, -1)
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
        dialog = self._dialog("Connect agents", "")
        dialog.set_default_size(470, 474)
        content = _column(9)
        dialog.get_content_area().pack_start(_scroll(content), True, True, 0)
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
        dialog.run()
        dialog.destroy()
