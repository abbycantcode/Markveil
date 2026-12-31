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


def test_repeated_saves_and_checkpoints_update_in_place_without_duplicates(monkeypatch, tmp_path):
    import sqlite3
    from contextlib import closing

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    initial = SessionSnapshot([TabSnapshot("Untitled.md", text="old", dirty=True)], 0)
    cp1 = SessionSnapshot([TabSnapshot("Untitled.md", text="checkpoint 1", dirty=True)], 0)
    cp2 = SessionSnapshot([TabSnapshot("Untitled.md", text="checkpoint 2", dirty=True)], 0)
    final = SessionSnapshot([TabSnapshot("Untitled.md", text="final", dirty=True)], 0)
    SessionStore().save(initial)

    store = SessionStore()
    try:
        assert store.restore() == [initial]
        store.checkpoint(cp1)
        store.flush()
        store.checkpoint(cp2)
        store.flush()
        store.save(final)
    finally:
        store.close()

    db_path = tmp_path / "markveil" / "sessions.sqlite3"
    with closing(sqlite3.connect(db_path)) as db:
        rows = db.execute("SELECT snapshot FROM sessions").fetchall()
    assert len(rows) == 1
    assert SessionSnapshot.from_json(rows[0][0]) == final


def test_checkpoint_survives_sigkill_without_clean_close(monkeypatch, tmp_path):
    import select
    import subprocess
    import sys

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    old = SessionSnapshot([TabSnapshot("Untitled.md", text="older state", dirty=True)], 0)
    SessionStore().save(old)

    script = """
import sys
from mdviewer.session import SessionSnapshot, SessionStore, TabSnapshot
store = SessionStore()
restored = store.restore()
assert len(restored) == 1 and restored[0].tabs[0].text == "older state"
store.checkpoint(SessionSnapshot([TabSnapshot("Untitled.md", text="unsaved before reboot", dirty=True)], 0))
store.flush()
print("READY", flush=True)
sys.stdin.readline()
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert select.select([proc.stdout], [], [], 5)[0]
        assert proc.stdout.readline().strip() == "READY"
    finally:
        proc.kill()
        proc.wait(timeout=5)
        proc.stdin.close()
        proc.stdout.close()

    restarted = SessionStore()
    try:
        assert restarted.restore() == [
            SessionSnapshot([TabSnapshot("Untitled.md", text="unsaved before reboot", dirty=True)], 0)
        ]
    finally:
        restarted.close()


def test_empty_save_clears_owned_checkpoint_row(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    store = SessionStore()
    try:
        store.checkpoint(SessionSnapshot([TabSnapshot("Untitled.md", text="draft", dirty=True)], 0))
        store.flush()
        store.save(SessionSnapshot([], 0))
    finally:
        store.close()

    restarted = SessionStore()
    try:
        assert restarted.restore() == []
    finally:
        restarted.close()


def test_concurrent_windows_live_checkpoints_preserve_both_without_duplicates(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    initial = SessionSnapshot([TabSnapshot("First.md", text="v0", dirty=True)], 0)
    SessionStore().save(initial)

    primary = SessionStore()
    concurrent = SessionStore()
    try:
        assert primary.restore() == [initial]
        assert concurrent.restore() == []
        primary.checkpoint(SessionSnapshot([TabSnapshot("First.md", text="v1", dirty=True)], 0))
        concurrent.checkpoint(SessionSnapshot([TabSnapshot("Second.md", text="c1", dirty=True)], 0))
        primary.flush()
        concurrent.flush()
        primary.checkpoint(SessionSnapshot([TabSnapshot("First.md", text="v2", dirty=True)], 0))
        concurrent.save(SessionSnapshot([TabSnapshot("Second.md", text="c2", dirty=True)], 0))
        primary.flush()
    finally:
        primary.close()
        concurrent.close()

    restarted = SessionStore()
    try:
        restored = restarted.restore()
    finally:
        restarted.close()
    assert len(restored) == 2
    assert {snap.tabs[0].display_name: snap.tabs[0].text for snap in restored} == {
        "First.md": "v2",
        "Second.md": "c2",
    }


def test_restore_empty_then_checkpoint_persists(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    SessionStore().save(SessionSnapshot([], 0))
    # Ensure the DB file exists and is empty before calling restore().
    (tmp_path / "markveil").mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "markveil" / "sessions.sqlite3"
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS sessions (id INTEGER PRIMARY KEY, snapshot TEXT NOT NULL)")
        db.execute("DELETE FROM sessions")

    store = SessionStore()
    try:
        assert store.restore() == []
        draft = SessionSnapshot([TabSnapshot("Untitled.md", text="after empty restore", dirty=True)], 0)
        store.checkpoint(draft)
        store.flush()
    finally:
        store.close()

    restarted = SessionStore()
    try:
        assert restarted.restore() == [draft]
    finally:
        restarted.close()
