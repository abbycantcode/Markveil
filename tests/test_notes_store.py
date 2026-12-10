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


def test_upgrade_existing_v1_notes_and_roots_under_concurrent_open(tmp_path):
    from hashlib import sha256
    from mdviewer.notes_search import Source, find_matches
    from mdviewer.notes_store import NoteStore

    path = tmp_path / "v1.db"
    stamp = "2026-01-02T03:04:05+00:00"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE notes(id TEXT PRIMARY KEY, body TEXT, created_utc TEXT, "
                   "updated_utc TEXT, revision INTEGER, initial_digest BLOB)")
        db.execute("CREATE TABLE search_roots(path TEXT PRIMARY KEY)")
        db.execute("INSERT INTO search_roots VALUES (?)", (str(tmp_path),))
        for i in range(5):
            body = f"\tv1 observation {i}\n"
            db.execute("INSERT INTO notes VALUES(?,?,?,?,?,?)",
                       (str(i), body, stamp, stamp, 1, sha256(body.encode()).digest()))
        db.execute("PRAGMA user_version=1")
    with ThreadPoolExecutor(max_workers=5) as pool:
        projects = list(pool.map(lambda _: NoteStore(path).list_projects(), range(5)))
    assert projects == [[]] * 5
    store = NoteStore(path)
    sources = [Source(("inbox", n.id), n.title, n.body, "Inbox") for n in store.list_recent()]
    assert len(find_matches(sources, "v1 observation")) == 5
    assert all(n.project_id is None and n.created_utc == stamp for n in store.list_recent())
    assert store.list_roots() == [str(tmp_path)]
    assert store.create("0", "\tv1 observation 0\n") == store.get("0")


def test_projects_restart_and_revision_checked_move(tmp_path):
    from mdviewer.notes_store import NoteConflict, NoteStore

    store = NoteStore(tmp_path / "db")
    project = store.create_project("  Desktop  ")
    assert project.name == "Desktop" and project.id
    assert NoteStore(store.path).list_projects() == [project]
    with pytest.raises(ValueError):
        store.create_project(" \t ")
    first = store.create("one", "  text\n", project.id)
    assert first.project_id == project.id
    second = store.move_to_project(first.id, first.revision, None)
    assert second.revision == 2 and second.project_id is None and second.body == first.body
    with pytest.raises(NoteConflict):
        store.move_to_project(first.id, first.revision, project.id)
    with pytest.raises((ValueError, OSError)):
        store.move_to_project(first.id, second.revision, "missing")
    assert store.get(first.id) == second


def test_atomic_append_retry_and_three_distinct_observations(tmp_path):
    from mdviewer.notes_store import NoteConflict, NoteStore

    store = NoteStore(tmp_path / "db")
    target = store.create("first", "  X-Request-ID\n")
    source = store.create("second", "\tX-Request-ID\n\n")
    assert store.suggestions(source.id) == [target]
    edited = store.update(target.id, target.revision, "earlier body\n\nmanual edit")
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: store.append_observation(source.id, target.id, 1), range(3)))
    assert len(set(results)) == 1
    appended = results[0]
    assert appended.body.startswith(edited.body)
    assert appended.body.endswith(source.body)
    assert source.created_utc[:10] in appended.body and appended.revision == edited.revision + 1
    assert store.get(source.id) == source and not store.suggestions(source.id)
    third = store.create("third", "x-request-id")
    assert appended in store.suggestions(third.id)
    final = store.append_observation(third.id, target.id, third.revision)
    assert final.body.startswith(appended.body) and final.body.endswith(third.body)
    assert store.get(third.id) == third
    with closing(sqlite3.connect(store.path)) as db:
        links = db.execute("SELECT source_id, target_id, body, created_utc FROM observations "
                           "ORDER BY created_utc").fetchall()
    assert links == [(source.id, target.id, source.body, source.created_utc),
                     (third.id, target.id, third.body, third.created_utc)]
    stale = store.create("stale", "an observation")
    store.update(stale.id, 1, "new observation")
    with pytest.raises(NoteConflict):
        store.append_observation(stale.id, target.id, 1)
    assert store.get(target.id) == final


def test_append_rollback_and_project_scope(tmp_path):
    from mdviewer.notes_store import NoteConflict, NoteStore

    store = NoteStore(tmp_path / "db")
    p = store.create_project("P")
    target = store.create("older", "shared body", p.id)
    source = store.create("newer", "SHARED BODY")
    with pytest.raises(NoteConflict):
        store.append_observation(source.id, target.id, 1)
    source = store.move_to_project(source.id, 1, p.id)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("CREATE TRIGGER fail_link BEFORE INSERT ON observations "
                   "BEGIN SELECT RAISE(ABORT,'link failed'); END")
    with pytest.raises(OSError, match="link failed"):
        store.append_observation(source.id, target.id, source.revision)
    assert store.get(target.id) == target
    assert store.get(source.id) == source
    assert store.suggestions(source.id) == [target]


def test_distinct_repeat_pairs_keep_exact_sources_and_link_snapshots(tmp_path):
    from mdviewer.notes_store import NoteStore

    store = NoteStore(tmp_path / "db")
    project = store.create_project("Field log")
    a = store.create("a", "reader code 0xFF", project.id)
    b = store.create("b", "lit 100%", project.id)
    a_repeat = store.create("aa", " Reader CODE 0xFF\r\n", project.id)
    b_repeat = store.create("bb", "\tLIT   100%\n", project.id)
    assert store.suggestions(a_repeat.id) == [a]
    assert store.suggestions(b_repeat.id) == [b]
    for original, repeated in [(a, a_repeat), (b, b_repeat)]:
        merged = store.append_observation(repeated.id, original.id, repeated.revision)
        store.update(repeated.id, repeated.revision, "a later edit")
        assert store.append_observation(repeated.id, original.id, repeated.revision) == merged
        assert merged.body.startswith(original.body) and merged.body.endswith(repeated.body)
        with closing(sqlite3.connect(store.path)) as db:
            assert db.execute(
                "SELECT body,created_utc FROM observations WHERE source_id=? AND target_id=?",
                (repeated.id, original.id),
            ).fetchone() == (repeated.body, repeated.created_utc)
