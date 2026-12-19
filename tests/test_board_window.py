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


@pytest.mark.parametrize("theme", ["folio", "obsidian"])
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
    reply, copy = menu.items.get_children()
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
    store.archive(first, False)
    win._tick()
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
