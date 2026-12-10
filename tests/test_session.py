"""Regression tests for snapshots written by multiple Markveil windows."""

from mdviewer.session import SessionSnapshot, SessionStore, TabSnapshot


def test_session_replacement_preserves_snapshots_from_other_windows(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    first = SessionSnapshot([TabSnapshot("First.md", text="draft", dirty=True)], 0)
    second = SessionSnapshot([TabSnapshot("Second.md", text="another draft", dirty=True)], 0)
    updated = SessionSnapshot([TabSnapshot("First.md", text="edited draft", dirty=True)], 0)
    SessionStore().save(first)

    primary = SessionStore()
    concurrent = SessionStore()
    try:
        assert primary.restore() == [first]
        assert concurrent.restore() == []
        concurrent.save(second)
        primary.save(updated)
    finally:
        primary.close()
        concurrent.close()

    restarted = SessionStore()
    try:
        assert restarted.restore() == [second, updated]
    finally:
        restarted.close()


def test_session_accepts_old_tabs_and_inbox_identity():
    snapshot = SessionSnapshot.from_json(
        '{"active_tab":1,"tabs":[{"display_name":"Old.md","text":"draft"},'
        '{"display_name":"A note","note_id":"30d1e652-8d9d-4c4e-ac3c-c26cfe222c7c"}]}'
    )
    assert snapshot.tabs[0].note_id is None
    assert snapshot.tabs[1].note_id == "30d1e652-8d9d-4c4e-ac3c-c26cfe222c7c"


def test_clearing_history_and_restoring_an_old_session_preserves_inbox(tmp_path, monkeypatch):
    from uuid import uuid4
    from mdviewer.history import History
    from mdviewer.notes_store import NoteStore

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    previous = SessionSnapshot.from_json(
        '{"active_tab":0,"tabs":[{"display_name":"2.1.2 draft","text":"recover this"}]}'
    )
    SessionStore().save(previous)
    note = NoteStore().create(str(uuid4()), "\tkeep exactly this\n")
    history = History()
    history.add(note.body)
    history.clear()
    store = SessionStore()
    try:
        assert store.restore() == [previous]
        store.save(SessionSnapshot([], 0))
    finally:
        store.close()
    assert NoteStore().get(note.id) == note


def test_parked_member_identity_cursor_and_old_snapshot_defaults():
    before = SessionSnapshot.from_json('{"active_tab":0,"tabs":[{"display_name":"Old.md"}]}')
    old = before.tabs[0]
    assert (old.member_id, old.cursor_line, old.cursor_column) == (None, 1, 0)
    after = SessionSnapshot.from_json(
        '{"active_tab":0,"tabs":[{"display_name":"Draft","member_id":"stable-member",'
        '"cursor_line":9,"cursor_column":11}]}'
    )
    assert (after.tabs[0].member_id, after.tabs[0].cursor_line, after.tabs[0].cursor_column) == (
        "stable-member", 9, 11,
    )
