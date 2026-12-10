"""The Inbox is durable user data, separate from sessions and clipboard history."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from uuid import uuid4

import pytest

from mdviewer.history import History
from mdviewer.session import SessionSnapshot, SessionStore, TabSnapshot


def test_exact_text_identity_titles_and_revisions(tmp_path):
    from mdviewer.notes_store import NoteConflict, NoteStore

    path = tmp_path / "private" / "notes.sqlite3"
    first, second = NoteStore(path), NoteStore(path)
    key = str(uuid4())
    initial = first.create(key, "\tobserved\n")
    assert first.get(key).body == second.get(key).body == "\tobserved\n"
    assert initial.title == "observed" and initial.revision == 1
    assert second.create(key, initial.body) == initial
    with pytest.raises(NoteConflict):
        second.create(key, "different")
    edited = second.update(key, 1, "\n \t### " + "x" * 100 + "\n\n")
    assert edited.title == "x" * 80
    assert edited.created_utc == initial.created_utc
    assert edited.updated_utc >= initial.updated_utc
    assert edited.revision == 2 and first.list_recent() == [edited]
    assert first.create(key, initial.body) == edited
    with pytest.raises(NoteConflict):
        first.update(key, 1, "stale")
    with pytest.raises(NoteConflict):
        first.delete(key, 1)
    assert first.get(key) == edited
    second.delete(key, 2)
    assert first.get(key) is None
    with pytest.raises(NoteConflict):
        first.update(key, 2, "deleted")
    with pytest.raises(ValueError):
        first.create(str(uuid4()), "\t\n  ")
    assert first.list_recent() == []
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700


def test_simultaneous_startup_and_creation(tmp_path):
    from mdviewer.notes_store import NoteStore

    path = tmp_path / "private" / "notes.sqlite3"
    key = str(uuid4())
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(lambda _: NoteStore(path).create(key, "same"), range(24)))
    assert len(set(rows)) == 1
    assert NoteStore(path).list_recent() == rows[:1]


def test_failed_commit_and_future_schema(tmp_path, monkeypatch):
    from mdviewer.notes_store import NoteStore

    path = tmp_path / "store.db"
    store = NoteStore(path)
    store.list_recent()
    with closing(sqlite3.connect(path)) as reader:
        # A read lock permits the pending INSERT, then blocks the writer's COMMIT.
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM notes").fetchall()
        with pytest.raises(OSError, match="locked"):
            store.create("new", "must roll back")
    assert store.list_recent() == []
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version=999")
    with pytest.raises(OSError, match="version"):
        NoteStore(path).create("other", "newer database")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (999,)
        assert db.execute("SELECT count(*) FROM notes").fetchone() == (0,)


def test_selected_roots_are_persistent_and_do_not_touch_files(tmp_path):
    from mdviewer.notes_store import NoteStore

    root = tmp_path / "folder"
    root.mkdir()
    external = root / "existing.md"
    external.write_text("old")
    store = NoteStore(tmp_path / "store.db")
    store.add_root(root)
    store.add_root(root / ".")
    assert store.list_roots() == [str(root)]
    NoteStore(tmp_path / "store.db").remove_root(str(root))
    assert store.list_roots() == []
    assert external.read_text() == "old"


def test_old_session_and_cleared_history_leave_inbox_intact(tmp_path, monkeypatch):
    from mdviewer.notes_store import NoteStore

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    sessions = SessionStore()
    snapshot = SessionSnapshot([TabSnapshot("Yesterday", text="other")], 0)
    sessions.save(snapshot)
    history = History()
    history.add("ephemeral")
    initial = NoteStore().create("keep", "deliberate")
    history.clear()
    try:
        assert sessions.restore() == [snapshot]
        assert NoteStore().list_recent() == [initial]
    finally:
        sessions.close()
    assert Path(tmp_path, "data", "markveil", "notes.sqlite3").is_file()


def test_first_open_keeps_other_connections_exclusive_lock(tmp_path, monkeypatch):
    import os
    import subprocess
    import sys
    import threading
    from mdviewer.notes_store import NoteStore

    path = tmp_path / "db"
    created, release = threading.Event(), threading.Event()
    real_open, real_mknod = os.open, os.mknod

    def delayed_open(filename, flags, mode=0o777, **kwargs):
        fd = real_open(filename, flags, mode, **kwargs)
        if filename == path and flags & os.O_EXCL:
            created.set()
            assert release.wait(5)
        return fd

    def delayed_mknod(filename, mode):
        real_mknod(filename, mode)
        created.set()
        assert release.wait(5)

    monkeypatch.setattr(os, "open", delayed_open)
    monkeypatch.setattr(os, "mknod", delayed_mknod)
    store = NoteStore(path)
    with ThreadPoolExecutor(max_workers=1) as pool:
        startup = pool.submit(store.list_recent)
        assert created.wait(5)
        try:
            with closing(sqlite3.connect(path)) as reader:
                reader.execute("BEGIN EXCLUSIVE")
                release.set()
                # Reader remains active while the creating connection finishes.
                try:
                    startup.result(timeout=5)
                except OSError as exc:
                    assert "locked" in str(exc)
                child = subprocess.run([sys.executable, "-c", """
import sqlite3, sys
try:
    sqlite3.connect(sys.argv[1], timeout=.05).execute('BEGIN IMMEDIATE')
except sqlite3.OperationalError as exc:
    if 'locked' in str(exc):
        sys.exit(0)
sys.exit(1)
""", str(path)], timeout=5)
                assert child.returncode == 0, "First open released another connection's lock"
        finally:
            release.set()
