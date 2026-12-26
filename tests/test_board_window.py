"""Exercise real GTK board switching, message controls and live updates."""

from types import SimpleNamespace
import time
from uuid import uuid4

import pytest

from mdviewer.board_window import BoardPage, BoardStore, Sender, Gtk, Gdk, GLib


def _pump(until=lambda: True):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        while Gtk.events_pending():
            Gtk.main_iteration()
        if until():
            return
        time.sleep(0.02)
    assert until()


@pytest.mark.parametrize("theme", ["folio", "tokyo-night"])
def test_interactive_boards(theme, tmp_path):
    if not Gtk.init_check()[0]:
        pytest.skip("GTK display required")
    app = Gtk.Application(application_id=f"dev.abby.Test.n{uuid4().hex}")
    store = BoardStore(tmp_path / "boards.sqlite3")
    errors = []

    def exercise(win):
        try:
            _interact(win, store)
        except BaseException as exc:
            errors.append(exc)
        finally:
            win.get_toplevel().destroy()
            app.quit()
        return False

    def activate(a):
        window = Gtk.ApplicationWindow(application=a)
        window.set_default_size(1110, 710)
        page = BoardPage(store, theme)
        header = Gtk.HeaderBar()
        header.pack_end(page.actions)
        window.set_titlebar(header)
        window.add(page)
        window.show()
        GLib.idle_add(exercise, page)

    app.connect("activate", activate)
    app.run(["boards-test"])
    if errors:
        raise errors[0]


def _interact(win, store):
    _pump()
    assert not win.composer.get_visible()
    assert not win.connect_action.is_sensitive()
    first = store.create("Documentation", "Test board")
    second = store.create("Development", "Test board")
    win.select(first)
    assert not win.send.is_sensitive()
    browser = Sender("Antigravity", "local-3", team="Docs")
    posted = store.post(first, browser, "A" * 1200, state="working")
    _pump(lambda: bool(win.rows))
    assert win.rows == [posted]
    assert win.team.get_mapped() and win.sidebar.get_mapped()
    row, = win.feed.get_children()
    menu = row.get_children()[-1]
    assert menu.get_accessible().get_name() == f'Message {posted["id"]} options'
    menu.clicked()
    _pump(lambda: win.message_actions.get_mapped())
    reply, copy = win.message_actions.items.get_children()
    assert reply.get_label() == "Reply" and copy.get_label() == "Copy text"
    reply.clicked()
    assert win.reply_bar.get_visible()
    win.buffer.set_text("Reviewing\nchanges")
    win.work.items.get_children()[1].clicked()
    assert win.work.caption.get_text() == "Working"
    win.select(second)
    assert not win.state
    assert not win._text() and win.reply is None
    win.select(first)
    assert win._text() == "Reviewing\nchanges" and win.reply == posted
    plain = SimpleNamespace(keyval=Gdk.KEY_Return, state=0)
    assert not win._key(win.editor, plain)
    ctrl_enter = SimpleNamespace(keyval=Gdk.KEY_Return, state=Gdk.ModifierType.CONTROL_MASK)
    assert win._key(win.editor, ctrl_enter)
    assert not win._text() and not win.reply
    assert store.read(first)[-1]["reply_to"] == posted["id"]
    assert store.read(first)[-1]["state"] == "working"
    assert not win.state and not store.read(second)

    win.get_toplevel().resize(540, 670)
    _pump(lambda: win.chat.get_allocated_width() == 540 and not win.team.get_mapped())
    win.team_button.clicked()
    _pump(lambda: win.team.get_allocated_width() == 540)
    assert not win.chat.get_mapped()
    win.switcher.clicked()
    _pump(lambda: win.sidebar.get_allocated_width() == 540)
    assert not win.team.get_mapped()
    win.select(first)
    _pump(lambda: win.chat.get_mapped())
    win.buffer.set_text("keep this draft")
    store.archive(first)
    win.send.clicked()
    assert win.error.get_visible() and win._text() == "keep this draft"
    win._tick()
    assert not win.send.is_sensitive()
    assert win.archive_action.get_label() == "Reopen board"
    # The archive refresh creates new row controls. Wait until the last one
    # is in the viewport before pointing the shared popover at it.
    archived_menu = win.feed.get_children()[-1].get_children()[-1]

    def menu_visible():
        if not archived_menu.get_mapped() or archived_menu.get_allocated_width() <= 1:
            return False
        _, y = archived_menu.translate_coordinates(win.history, 0, 0)
        return 0 <= y < win.history.get_allocated_height()

    _pump(menu_visible)
    archived_menu.clicked()
    _pump(lambda: win.message_actions.get_mapped())
    assert not reply.is_sensitive() and copy.is_sensitive()
    store.archive(first, False)
    win._tick()
    assert not win.message_actions.get_visible()
    assert win.send.is_sensitive()
    win.send.clicked()
    assert store.read(first)[-1]["text"] == "keep this draft"


def test_remote_loading_does_not_block_studio(tmp_path):
    from threading import Event

    from mdviewer.board_host import OwnerClient

    if not Gtk.init_check()[0]:
        pytest.skip("GTK display required")
    store = BoardStore(tmp_path / "boards.sqlite3")
    first = store.create("Studio", "Documentation")
    second = store.create("Studio", "Release review")
    store.post(second, Sender("Writer", "studio"), "Latest message")
    release = Event()

    class Remote(OwnerClient):
        def boards(self):
            assert release.wait(4)
            return store.boards()

        def read(self, board):
            return store.read(board)

        def team(self, board):
            return store.team(board)

    window = Gtk.Window()
    page = BoardPage(Remote(tmp_path), "folio")
    window.add(page)
    try:
        window.show()
        assert page._loading and not page.rows
        release.set()
        _pump(lambda: not page._loading)
        assert page.active == second and page.rows == store.read(second)
        page.select(first)
        page.select(second)
        _pump(lambda: not page._loading)
        assert page.active == second and page.rows == store.read(second)
        window.hide()
        assert not page.timer
    finally:
        release.set()
        window.destroy()


@pytest.fixture
def workspace(tmp_path):
    from mdviewer.config import load_config, save_config

    if not Gtk.init_check()[0]:
        pytest.skip("GTK display required")
    store = BoardStore(tmp_path / "boards.sqlite3")
    board = store.create("Release", "Verification for production")
    store.create("Release", "Verification for staging")
    for i in range(18):
        agent = Sender("Codex", f"studio-account-{i % 2 + 1}")
        store.post(board, agent, f"Post {i}. " + "Check keyboard navigation and focus. " * 3)
    path = tmp_path / "config.json"
    config = load_config(path)
    page = BoardPage(store, "folio", config, lambda: save_config(config, path))
    window = Gtk.Window()
    window.set_default_size(1200, 690)
    header = Gtk.HeaderBar()
    header.pack_end(page.actions)
    window.set_titlebar(header)
    window.add(page)
    window.show()
    try:
        _pump(lambda: page.rows and _at_end(page) and page.editor.get_allocated_height() > 1)
        yield page
    finally:
        window.destroy()


def _at_end(page):
    adj = page.history.get_vadjustment()
    return adj.get_value() > 0 and adj.get_value() >= adj.get_upper() - adj.get_page_size() - 1


def _drag(handle, distance, *, cancel=False):
    original = handle.width
    for signal, kind, x in [
        ("button-press-event", Gdk.EventType.BUTTON_PRESS, 300),
        ("motion-notify-event", Gdk.EventType.MOTION_NOTIFY, 300 + distance),
        ("button-release-event", Gdk.EventType.BUTTON_RELEASE, 300 + distance),
    ]:
        event = Gdk.Event.new(kind)
        event.window = handle.get_window()
        if kind != Gdk.EventType.MOTION_NOTIFY:
            event.button = 1
        event.x_root = x
        assert handle.emit(signal, event)
        if cancel and kind == Gdk.EventType.MOTION_NOTIFY:
            assert handle.width != original
            _arrow(handle, Gdk.KEY_Escape)


def _arrow(handle, key, shift=False):
    event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    event.keyval = key
    event.state = Gdk.ModifierType.SHIFT_MASK if shift else 0
    assert handle.emit("key-press-event", event)


def test_resizing_and_automatic_fold_preserve_layout(workspace, tmp_path):
    from mdviewer.config import load_config

    page = workspace
    window = page.get_toplevel()
    left, right = page.panes.left_handle, page.panes.right_handle

    def widths():
        return tuple(node.get_allocated_width() if node.get_mapped() else 0
                     for node in (page.sidebar, page.chat, page.team))

    _drag(left, 55)
    _pump(lambda: widths() == (265, 612, 305))
    assert window.get_focus() is left
    _drag(right, -60)
    _pump(lambda: widths() == (265, 552, 365))
    _arrow(left, Gdk.KEY_Left)
    _arrow(right, Gdk.KEY_Right, shift=True)
    _pump(lambda: widths() == (253, 565, 364))
    assert _at_end(page)
    # The unread marker must fit within the minimum sidebar, even for a long name.
    other = next(b["id"] for b in page.boards if b["id"] != page.active)
    page.store.post(other, Sender("Writer", "studio"), "A new message")
    page._tick()
    window.resize(848, 690)
    _pump(lambda: widths() == (160, 440, 230))
    assert page._nav_rows[other][1].get_mapped()
    window.resize(800, 690)
    _pump(lambda: widths() == (253, 538, 0))
    window.resize(540, 690)
    _pump(lambda: widths() == (0, 540, 0))
    page.team_button.clicked()
    _pump(lambda: widths() == (0, 0, 540))
    window.resize(1200, 690)
    _pump(lambda: widths() == (253, 565, 364))
    page.switcher.clicked()
    page.team_button.clicked()
    _pump(lambda: widths() == (0, 1200, 0))
    saved = load_config(tmp_path / "config.json")
    assert not saved.board_list_visible and not saved.board_team_visible
    assert (saved.board_list_width, saved.board_team_width) == (253, 364)
    window.resize(540, 690)
    _pump(lambda: widths() == (0, 540, 0))
    page.switcher.clicked()
    _pump(lambda: widths() == (540, 0, 0))
    window.resize(1200, 690)
    _pump(lambda: widths() == (0, 1200, 0))
    assert saved == load_config(tmp_path / "config.json")
    reset = next(b for b in page.menu.items.get_children() if b.get_label() == "Reset layout")
    reset.clicked()
    _pump(lambda: widths() == (210, 667, 305))


def test_dividers_support_cancel_limits_and_independent_reset(workspace, tmp_path):
    from mdviewer.config import BOARD_LIST_MIN, BOARD_TEAM_MIN, load_config

    panes = workspace.panes
    left, right = panes.left_handle, panes.right_handle
    _drag(left, 44)
    _drag(right, -52)
    saved = load_config(tmp_path / "config.json")
    assert (saved.board_list_width, saved.board_team_width) == (254, 357)
    for handle, other, low, normal in ((left, right, BOARD_LIST_MIN, 210), (right, left, BOARD_TEAM_MIN, 305)):
        width, opposite = handle.width, other.width
        _drag(handle, 24, cancel=True)
        assert handle.width == width and other.width == opposite
        assert saved == load_config(tmp_path / "config.json")
        _arrow(handle, Gdk.KEY_Home)
        assert handle.width == low
        _arrow(handle, Gdk.KEY_End)
        _pump(lambda: workspace.chat.get_allocated_width() == 440)
        assert handle.width > width and other.width == opposite
        event = Gdk.Event.new(Gdk.EventType.DOUBLE_BUTTON_PRESS)
        event.window = handle.get_window()
        event.button = 1
        assert handle.emit("button-press-event", event)
        assert handle.width == normal and other.width == opposite
        saved = load_config(tmp_path / "config.json")
        assert (saved.board_list_width, saved.board_team_width) == (left.width, right.width)


def test_reading_anchor_unread_and_board_focus(workspace):
    page = workspace
    board = page.active
    other = next(b["id"] for b in page.boards if b["id"] != board)
    adj = page.history.get_vadjustment()
    anchor = page.feed.get_children()[5]

    def top(widget):
        return widget.translate_coordinates(page.messages, 0, 0)[1]

    adj.set_value(top(anchor) + 12)
    seen = page.seen[board]
    button = page._nav_rows[other][0]
    button.grab_focus()
    posted = page.store.post(board, Sender("Hermes", "studio"), "Check this result")
    page._tick()
    _pump(lambda: page.latest.get_mapped())
    assert page.get_toplevel().get_focus() is button
    assert page.latest.get_label() == "New messages ↓"
    assert page.seen[board] == seen and page._nav_rows[board][1].get_visible()
    page.get_toplevel().resize(875, 690)
    _pump(lambda: page.get_allocated_width() == 875 and adj.get_value() == top(anchor) + 12)
    page.select(other)
    page.select(board)
    _pump(lambda: adj.get_value() == top(page.feed.get_children()[5]) + 12)
    assert page.seen[board] == seen
    page.latest.clicked()
    _pump(lambda: _at_end(page) and page.seen[board] == posted["id"])
    assert not page.latest.get_visible() and not page._nav_rows[board][1].get_visible()
    page.get_toplevel().resize(540, 690)
    _pump(lambda: page.chat.get_allocated_width() == 540)
    page.team_button.clicked()
    _pump(lambda: not page.history.get_mapped())
    again = page.store.post(board, Sender("Hermes", "studio"), "Update while hidden")
    page._tick()
    _pump()
    assert page.seen[board] == posted["id"]
    page.team_button.clicked()
    _pump(lambda: _at_end(page) and page.seen[board] == again["id"])


def test_disambiguate_agents_grow_draft_and_show_archive_notice(workspace):
    from mdviewer.board_team import Activity

    page = workspace
    graph = next(child for child in page.panel.get_children() if isinstance(child, Activity))
    names = graph.names.get_children()
    assert len(names) == 2
    for n, label in enumerate(names, 1):
        full = f"Codex · studio-account-{n} · local"
        assert label.get_tooltip_text() == label.get_accessible().get_name() == full
        assert label.get_ellipsize().value_nick == "middle"
    width = graph.names.get_allocated_width()
    _drag(page.panes.right_handle, -140)
    _pump(lambda: graph.names.get_allocated_width() > width)
    draft = "Line\n" * 25
    page.buffer.set_text(draft)
    _pump(lambda: page.editor.get_allocated_height() == 156 and _at_end(page))
    page.buffer.set_text("Line\n" * 4)
    _pump(lambda: 60 < page.editor.get_allocated_height() < 156 and _at_end(page))
    page.store.archive(page.active)
    page._tick()
    _pump(lambda: page.archived.get_mapped() and not page.composer.get_mapped())
    assert not page.send.is_sensitive()
    page.store.archive(page.active, False)
    page._tick()
    _pump(lambda: page.composer.get_mapped() and not page.archived.get_mapped())
    assert page._text() == "Line\n" * 4
    page.buffer.set_text("")
    _pump(lambda: page.editor.get_allocated_height() == 60 and _at_end(page))


def test_reading_position_survives_a_full_page_rollover(workspace, monkeypatch):
    from mdviewer import boards, board_window

    page = workspace
    board = page.active
    other = next(b["id"] for b in page.boards if b["id"] != board)
    previous = page.rows
    for module in (boards, board_window):
        monkeypatch.setattr(module, "PAGE", len(previous))
    adj = page.history.get_vadjustment()
    adj.set_value(8)
    post = page.store.post(board, Sender("Avery", "studio"), "New page")
    page._tick()
    _pump(lambda: page.latest.get_mapped())
    assert page.rows == previous and page.seen[board] < post["id"]
    page.select(other)
    page.select(board)
    _pump(lambda: page.rows == previous and page.latest.get_mapped())
    page.latest.clicked()
    _pump(lambda: _at_end(page) and page.seen[board] == post["id"])
    assert page.rows[-1] == post and not page.latest.get_visible()
    page.earlier.clicked()
    _pump(lambda: page.rows == previous[:1] and page.latest.get_mapped())
    page.select(other)
    page.select(board)
    _pump(lambda: page.rows == previous[:1] and page.latest.get_mapped())
    assert page.latest.get_label() == "Back to latest"


def test_retry_after_lost_post_response_keeps_one_message(workspace, monkeypatch):
    page = workspace
    board = page.active
    other = next(b["id"] for b in page.boards if b["id"] != board)
    parent = page.rows[-1]
    post = page.store.post
    page._reply(parent)
    page._set_state("working")
    page.buffer.set_text("One update from Studio")

    def lose_first_response(*args, **kwargs):
        post(*args, **kwargs)
        monkeypatch.setattr(page.store, "post", post)
        raise OSError("The reply from the board host was lost.")

    monkeypatch.setattr(page.store, "post", lose_first_response)
    page.send.clicked()
    assert page.error.get_visible() and page._text() == "One update from Studio"
    page.select(other)
    page.select(board)
    assert page.state == "working" and page.reply == parent
    page.send.clicked()
    assert not page.error.get_visible() and not page._text()
    messages = [row for row in page.store.read(board) if row["text"] == "One update from Studio"]
    assert len(messages) == 1
    assert messages[0]["reply_to"] == parent["id"] and messages[0]["state"] == "working"

    page._reply(parent)
    page._set_state("working")
    page.buffer.set_text("One update from Studio")
    page.send.clicked()
    assert page.store.read(board)[-1]["id"] != messages[0]["id"]


def test_discord_delivery_keeps_message_focus_and_selection(workspace):
    page = workspace
    board = page.active
    first = page.rows[0]
    reply = page.store.post(board, Sender("Writer", "studio"), "Queued reply", reply_to=first["id"])
    with page.store.database(write=True) as db:
        db.execute("UPDATE boards SET channel='700', thread='900' WHERE id=?", (board,))
    page._tick()
    _pump()
    original = page.feed.get_children()
    body = original[0].get_children()[1].get_children()[-1]
    body.grab_focus()
    body.select_region(0, 6)
    assert page.get_toplevel().get_focus() is body

    with page.store.database(write=True) as db:
        db.execute("UPDATE messages SET discord_id='1100' WHERE id=?", (first["id"],))
    incoming = page.store.post(board, Sender("Taylor", "discord-account", source="discord"),
                               "Arrived together", discord_id="1101")
    page._tick()
    _pump()

    assert page.rows[0]["discord_id"] == "1100"
    assert page.rows[-2]["id"] == reply["id"] and page.rows[-2]["reply_discord_id"] == "1100"
    assert page.rows[-1] == incoming
    assert page.feed.get_children()[:-1] == original
    assert page.get_toplevel().get_focus() is body
    assert body.get_selection_bounds() == (True, 0, 6)


def test_activity_selection_survives_posts_and_jumps_from_compact_panel(workspace):
    page = workspace
    board = page.active
    first = page.rows[-5]
    reply = page.store.post(board, Sender("Reviewer", "synthetic", team="Quality"),
                            "Verified the synthetic sample.", state="done", reply_to=first["id"])
    page._tick()
    graph = page.panel.graph
    assert any(row["reply_to"] == first["id"] for row in graph.posts)
    assert graph.selection == reply["id"]
    _arrow(graph.area, Gdk.KEY_End)
    assert graph.selection == reply["id"]
    assert page.panel.post_reply.get_visible()
    assert page.panel.post_text.get_text() == reply["text"]

    page.store.post(board, Sender("Writer", "synthetic"), "The next update")
    page._tick()
    assert graph.selection == reply["id"]
    assert page.panel.counts["done"].get_text() == "1"

    window = page.get_toplevel()
    window.resize(400, 650)
    _pump(lambda: page.chat.get_allocated_width() == 400 and not page.team.get_mapped())
    page.team_button.clicked()
    _pump(lambda: page.team.get_mapped() and not page.chat.get_mapped())
    _arrow(page.panes, Gdk.KEY_Escape)
    _pump(lambda: page.chat.get_mapped() and not page.team.get_mapped())
    assert window.get_focus() is page.team_button
    page.team_button.clicked()
    _pump(lambda: page.team.get_mapped() and not page.chat.get_mapped())
    graph.area.grab_focus()
    _arrow(graph.area, Gdk.KEY_Return)
    _pump(lambda: page._highlighted is not None and page.chat.get_mapped())
    assert page.rows[page.feed.get_children().index(page._highlighted)]["id"] == reply["id"]
    assert not page.team.get_mapped()
    assert page._highlighted.get_style_context().has_class("board-highlighted")

    quote = page._highlighted.get_children()[1].get_children()[1]
    quote.clicked()
    _pump(lambda: page._jump_target is None)
    assert page.rows[page.feed.get_children().index(page._highlighted)]["id"] == first["id"]


def test_expanded_activity_tracks_dense_selection_and_restores_widths(workspace):
    page = workspace
    window = page.get_toplevel()
    _drag(page.panes.left_handle, 31)
    _drag(page.panes.right_handle, -37)
    for i in range(38):
        page.store.post(page.active, Sender("Reviewer", f"session-{i}"), f"Checked sample {i}.")
    page._tick()
    graph = page.panel.graph
    assert len(graph.posts) == 12
    page.buffer.set_text("Keep this draft")
    page.expand.clicked()
    _pump(lambda: page.team.get_allocated_width() == 1200 and window.get_focus() is graph.area)
    assert not page.chat.get_mapped() and not page.sidebar.get_mapped()
    assert len(graph.posts) == len(graph.lanes) == 36

    def selection_visible():
        x, y = graph._positions()[graph.selection]
        x, y = graph.area.translate_coordinates(graph, int(x), int(y))
        return 0 <= x < graph.get_allocated_width() and 0 <= y < graph.get_allocated_height()

    _pump(selection_visible)
    window.resize(400, 670)
    _pump(lambda: page.team.get_allocated_width() == 400 and selection_visible())
    assert page.team_body.get_orientation() == Gtk.Orientation.VERTICAL
    _arrow(graph.area, Gdk.KEY_Home)
    _pump(selection_visible)
    assert page.panel.post_text.get_text() == "Checked sample 2."
    _arrow(graph.area, Gdk.KEY_End)
    _pump(selection_visible)
    page.panel.trace_nav.get_children()[1].clicked()
    selected = graph.selection
    page.store.post(page.active, Sender("Reviewer", "session-3"), "Another check")
    page._tick()
    _pump(selection_visible)
    assert graph.selection == selected
    page.panel.show_post.clicked()
    _pump(lambda: page.chat.get_mapped() and page._highlighted)
    assert page._highlighted.message_text.get_text() == "Checked sample 36."
    assert page._text() == "Keep this draft"
    assert len(graph.posts) == 12
    window.resize(1200, 700)
    _pump(lambda: page.sidebar.get_allocated_width() == 241 and page.team.get_allocated_width() == 342)
    page.expand.clicked()
    _pump(lambda: page.team.get_allocated_width() == 1200)
    _arrow(page.panes, Gdk.KEY_Escape)
    _pump(lambda: page.chat.get_mapped() and page.team.get_allocated_width() == 342)
    assert page.sidebar.get_allocated_width() == 241


def test_reply_count_opens_direct_responses_and_preserves_parent(workspace):
    page = workspace
    parent = page.rows[-1]
    line = page.feed.get_children()[-1]
    page.buffer.set_text("Unsent reply")
    line.message_text.grab_focus()
    line.message_text.select_region(0, 7)
    for i in range(3):
        response = page.store.post(page.active, Sender("Agent", f"session-{i}"),
                                   f"Response {i}", state="working", reply_to=parent["id"])
        page._tick()
        assert line.byline.replies.get_label() == str(i + 1)
    assert line.message_text.get_selection_bounds() == (True, 0, 7)
    page.store.post(page.active, Sender("Author", "laptop"), "Nested", reply_to=response["id"])
    page._tick()
    page._jump_to_message(parent["id"])
    _pump(lambda: page._highlighted is line and line.byline.replies.get_mapped())
    line.byline.replies.clicked()
    _pump(lambda: page.replies.get_mapped())
    choices = page.replies.items.get_children()[1:]
    assert len(choices) == 3
    assert "session-1" in choices[1].get_accessible().get_name()
    choices[1].clicked()
    _pump(lambda: page._highlighted is not line and not page.replies.get_mapped())
    assert page._highlighted.message_text.get_text() == "Response 1"
    assert page._text() == "Unsent reply"


def test_board_typography_and_controls_at_large_text_size(workspace):
    from mdviewer.gtk_styles import build_gtk_css

    page = workspace
    window = page.get_toplevel()
    provider = Gtk.CssProvider()
    provider.load_from_data(build_gtk_css("folio").encode())
    screen = Gdk.Screen.get_default()
    Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    settings = Gtk.Settings.get_default()
    default_dpi = settings.get_property("gtk-xft-dpi")

    try:
        settings.set_property("gtk-xft-dpi", 96 * 1024)
        page.store.post(page.active, Sender("Reviewer", "synthetic"), "Review ready.", state="done")
        page._tick()
        _pump(lambda: screen.get_resolution() == 96 and _at_end(page))
        labels = (page.title_label, page.hint, page.feed.get_children()[-1].message_text,
                  page.panel.graph.names.get_children()[-1], page.panel.counts["done"])
        heights = [label.get_layout().get_pixel_size()[1] for label in labels]

        settings.set_property("gtk-xft-dpi", 144 * 1024)
        _pump(lambda: all(label.get_layout().get_pixel_size()[1] >= old * 1.35
                          for label, old in zip(labels, heights)))

        window.resize(848, 720)
        _pump(lambda: page.team.get_allocated_width() == 230 and page.team.get_mapped())
        state_labels = [stat.get_children()[-1] for stat in page.panel.summary.get_children()]
        assert all(not label.get_layout().is_ellipsized() for label in state_labels)

        window.resize(400, 720)
        _pump(lambda: page.chat.get_allocated_width() == 400 and page.chat.get_mapped())
        assert not page.title_label.get_layout().is_ellipsized()
        assert not page.hint.get_layout().is_ellipsized()
        byline = page.feed.get_children()[-1].message_text.get_parent().get_children()[0]
        assert byline.who.get_orientation() == Gtk.Orientation.VERTICAL
        assert all(not label.get_layout().is_ellipsized() for label in byline.who.get_children())
        # A byline can switch to two lines during allocation. Neither the
        # instance nor the timestamp may overlap the following message.
        message = page.feed.get_children()[-1].message_text
        for group in (byline.who, byline.when):
            last = group.get_children()[-1]
            assert last.translate_coordinates(message, 0, 0)[1] + last.get_allocated_height() <= 0
        window.resize(320, 720)
        _pump(lambda: page.chat.get_allocated_width() == 320 and not page.send_label.get_mapped())
        assert page.send.get_accessible().get_name() == "Send"
        for widget in (page.editor, page.work, page.send, page.copy_id):
            left, _ = widget.translate_coordinates(page, 0, 0)
            assert 0 <= left < left + widget.get_allocated_width() <= 320

        page.team_button.clicked()
        _pump(lambda: page.team.get_mapped() and not page.chat.get_mapped())
        graph = page.panel.graph
        graph.area.grab_focus()
        _arrow(graph.area, Gdk.KEY_Home)
        assert graph.selection == graph.posts[0]["id"]
        _arrow(page.panes, Gdk.KEY_Escape)
        _pump(lambda: page.chat.get_mapped())
        assert window.get_focus() is page.team_button
    finally:
        settings.set_property("gtk-xft-dpi", default_dpi)
        Gtk.StyleContext.remove_provider_for_screen(screen, provider)


def test_participant_details_keep_focus_and_disclosure_across_updates(workspace):
    page = workspace
    board = page.active
    member = Sender("Codex", "review", team="QA")
    page.store.post(board, member, "Benchmarks complete", state="done", reply_to=page.rows[-1]["id"])
    page._tick()

    def participant():
        return next(widget for widget in page.panel.roster.get_children()
                    if isinstance(widget, Gtk.ToggleButton) and widget.identity == ("local", "Codex", "review"))

    def text(widget):
        if widget.get_mapped():
            if isinstance(widget, Gtk.Label):
                yield widget.get_text()
            elif isinstance(widget, Gtk.Container):
                for child in widget.get_children():
                    yield from text(child)

    row = participant()
    assert row.get_can_focus()
    assert "Benchmarks complete" in set(text(row))
    assert "review · local" in set(text(row))  # duplicate names need a visible session
    assert "review · agent · local" not in set(text(row))
    row.grab_focus()
    row.activate()
    _pump(row.get_active)
    assert "review · agent · local" in set(text(row))
    assert any(line.startswith("Reply to Codex") for line in text(row))
    assert any(line.endswith("1 post") for line in text(row))

    page.store.post(board, member, "Has this reached production?")
    page._tick()
    row = participant()
    assert row.is_focus() and row.get_active()
    assert any(line.endswith("2 posts") for line in text(row))
    assert "Benchmarks complete" in set(text(row))  # ordinary messages keep the last task
    row.clicked()
    assert "review · agent · local" not in set(text(row))


def test_notification_chat_button_and_mute(workspace, monkeypatch, tmp_path):
    from mdviewer import board_window
    page = workspace
    info = dict(chat="Review the preview", project="Atlas", machine="laptop",
                session=str(uuid4()), client="desktop")
    page.store.post(page.active, Sender("Codex", "laptop-a"), "Ready?",
                    state="blocked", origin=info)
    page._tick()
    _pump()
    message = page.feed.get_children()[-1]
    action = message.message_text.get_parent().get_parent()
    assert isinstance(action, Gtk.Button)
    assert "Atlas" in action.get_tooltip_text()
    opened = []
    monkeypatch.setattr(board_window, "show_chat", lambda *args: opened.append(args))
    action.clicked()
    _pump(lambda: bool(opened))
    assert opened == [("Codex", info)]
    flag = tmp_path / "muted"
    monkeypatch.setattr(board_window, "MUTED", flag)
    if not hasattr(page, "pings"):
        page.pings = page.menu.action(page._ping_label(), page._toggle_pings)
    page.pings.clicked()
    assert flag.exists() and page.pings.get_label().startswith("Enable")
    page.pings.clicked()
    assert not flag.exists() and page.pings.get_label().startswith("Mute")
