"""Parked groups are independent durable snapshots with crash-recoverable leases."""

from contextlib import closing
import json
import os
import select
import sqlite3
import subprocess
import sys

import pytest

from mdviewer.notes_store import NoteStore
from mdviewer.review_comments import ReviewComment
from mdviewer.session import SessionSnapshot, SessionStore, TabSnapshot


def test_round_trip_all_members_and_session_independence(tmp_path, monkeypatch):
    from mdviewer.parked_work import ParkedWork

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    sessions = SessionStore()
    ordinary = SessionSnapshot([TabSnapshot("Unrelated.md", text="unrelated")], 0)
    sessions.save(ordinary)
    comment = ReviewComment("c", "Review", "quote", "still unsure", "2026-01-01", 3)
    members = [
        TabSnapshot("File.md", file_path=str(tmp_path / "File.md"), view_mode="split",
                    readonly=True, text="\tchanges\r\n", dirty=True, disk_digest="original",
                    comments=[comment], comments_dirty=True, member_id="file", cursor_line=3, cursor_column=7),
        TabSnapshot("Inbox note", note_id="n", text="do not persist obsolete body", member_id="inbox"),
        TabSnapshot("Untitled.md", text="  draft\n", dirty=True, member_id="draft", cursor_line=8),
    ]
    store = NoteStore(tmp_path / "data" / "db")
    parked = ParkedWork(store)
    group = parked.park(" Friday ", "correct the last paragraph", members, 2)
    assert group.name == "Friday" and group.next_step == "correct the last paragraph"
    assert group.members[0] == members[0] and group.members[2] == members[2]
    assert group.members[1].note_id == "n" and group.members[1].text is None
    assert group.member_count == 3 and group.active_index == 2 and group.parked_utc
    try:
        assert sessions.restore() == [ordinary]
        with ParkedWork(NoteStore(store.path)).claim(group.id) as restored:
            assert restored == group
        summary, = parked.list_groups()
        assert (summary.id, summary.name, summary.parked_utc) == (group.id, group.name, group.parked_utc)
        assert SessionStore().restore() == []
    finally:
        sessions.close()
    normal_restart = SessionStore()
    try:
        assert normal_restart.restore() == [ordinary]
    finally:
        normal_restart.close()


def test_parking_failure_publishes_no_partial_members(tmp_path):
    from mdviewer.parked_work import ParkedWork

    store = NoteStore(tmp_path / "db")
    parked = ParkedWork(store)
    original = parked.park("Original", "", [TabSnapshot("A", text="first")], 0)
    with closing(sqlite3.connect(store.path)) as connection, connection:
        connection.execute("CREATE TRIGGER fail_park BEFORE INSERT ON parked_groups "
                           "BEGIN SELECT RAISE(ABORT,'disk failed'); END")
    with pytest.raises(OSError, match="disk failed"):
        parked.park("Failed", "", [TabSnapshot("X"), TabSnapshot("Y")], 1)
    assert [row.id for row in parked.list_groups()] == [original.id]
    with parked.claim(original.id) as recovered:
        assert recovered.members[0].text == "first" and recovered.members[0].member_id


def test_invalid_group_keeps_existing_state(tmp_path):
    from mdviewer.parked_work import ParkedWork

    parked = ParkedWork(NoteStore(tmp_path / "db"))
    for name, next_step, docs, active in [
        ("", "", [TabSnapshot("a")], 0), ("empty", "", [], 0),
        ("bad", "", [TabSnapshot("clip", clipboard_mode=True)], 0),
        ("bad", "", [TabSnapshot("project", clipboard_project=True)], 0),
        ("bad", "step\nmore", [TabSnapshot("draft")], 0),
        ("bad", "", [TabSnapshot("a", member_id="same"), TabSnapshot("b", member_id="same")], 0),
        ("bad", "", [TabSnapshot("a")], 1),
    ]:
        with pytest.raises(ValueError):
            parked.park(name, next_step, docs, active)
    assert not parked.list_groups()


def test_failure_mid_restore_releases_lease_without_consuming_group(tmp_path):
    from mdviewer.parked_work import ParkedWork

    parked = ParkedWork(NoteStore(tmp_path / "db"))
    group = parked.park("Two drafts", "", [TabSnapshot("a", text="A"), TabSnapshot("b", text="B")], 1)
    opened = []
    with pytest.raises(RuntimeError):
        with parked.claim(group.id) as snapshot:
            opened.append(snapshot.members[0].member_id)
            raise RuntimeError("second tab failed")
    claim = parked.claim(group.id)
    assert opened[0] == claim.group.members[0].member_id
    assert [m.text for m in claim.group.members] == ["A", "B"]
    with pytest.raises(BlockingIOError):
        parked.claim(group.id)
    claim.finish()
    assert not parked.list_groups()
    with pytest.raises(FileNotFoundError):
        parked.claim(group.id)


def test_competing_process_and_crash_before_all_tabs_close(tmp_path):
    from mdviewer.parked_work import ParkedWork

    path = tmp_path / "db"
    script = """
import json, sys
from mdviewer.parked_work import ParkedWork
from mdviewer.notes_store import NoteStore
from mdviewer.session import TabSnapshot
parked = ParkedWork(NoteStore(sys.argv[1]))
group = parked.park('Interrupted', 'finish the review', [
    TabSnapshot('one', text='exact\\r\\n', member_id='first'),
    TabSnapshot('two', text='second', member_id='next'),
], 1)
claim = parked.claim(group.id)
print(json.dumps([group.id, claim.group.members[0].member_id]), flush=True)
sys.stdin.readline()
"""
    process = subprocess.Popen([sys.executable, "-c", script, str(path)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    parked = ParkedWork(NoteStore(path))
    try:
        assert select.select([process.stdout], [], [], 5)[0]
        ident, first = json.loads(process.stdout.readline())
        assert first == "first" and [g.id for g in parked.list_groups()] == [ident]
        with pytest.raises(BlockingIOError):
            parked.claim(ident)
    finally:
        process.kill()
        process.wait(timeout=5)
        process.stdin.close()
        process.stdout.close()
    with parked.claim(ident) as snapshot:
        assert [m.text for m in snapshot.members] == ["exact\r\n", "second"]


def test_schema_upgrade_from_v2_keeps_existing_project_notes(tmp_path):
    from mdviewer.parked_work import ParkedWork

    store = NoteStore(tmp_path / "db")
    project = store.create_project("Existing")
    note = store.create("one", "earlier note", project.id)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("DROP INDEX notes_by_trash_date")
        db.execute("ALTER TABLE notes DROP COLUMN trashed_utc")
        db.execute("DROP TABLE import_receipts")
        db.execute("DROP TABLE note_excerpts")
        db.execute("DROP TABLE parked_groups")
        db.execute("PRAGMA user_version=2")
    group = ParkedWork(NoteStore(store.path)).park("Group", "", [TabSnapshot("One", note_id=note.id)], 0)
    assert store.get(note.id) == note and store.list_projects() == [project]
    assert ParkedWork(store).list_groups()[0].id == group.id
    assert os.stat(store.path).st_mode & 0o777 == 0o600


def test_saved_detached_project_round_trips_its_line_endings(tmp_path):
    from mdviewer.parked_work import ParkedWork

    parked = ParkedWork(NoteStore(tmp_path / "db"))
    snapshot = TabSnapshot("old.md", file_path=str(tmp_path / "old.md"), clipboard_project=True,
                           dirty=True, text="line one\r\nline two\r")
    group = parked.park("Review", "", [snapshot], 0)
    with parked.claim(group.id) as restored:
        saved, = restored.members
        assert saved.clipboard_project and saved.text == snapshot.text
