"""Research sources, batch saves and recoverable Inbox notes."""

from contextlib import closing
import sqlite3
from uuid import uuid4

import pytest

from mdviewer.note_excerpts import Excerpt
from mdviewer.notes_store import NoteConflict, NoteStore


def test_trash_hides_note_and_refuses_stale_writes_or_permanent_delete(tmp_path):
    store = NoteStore(tmp_path / "notes")
    project = store.create_project("Rollout")
    note = store.create("id", "Keep me", project.id)
    with pytest.raises(NoteConflict):
        store.purge(note.id, note.revision)
    store.delete(note.id, note.revision)
    store = NoteStore(store.path)
    assert store.list_recent() == [] and store.get(note.id) is None
    trashed, = store.list_trash()
    assert trashed.body == note.body and trashed.revision > note.revision
    for operation in (
        lambda: store.create(note.id, note.body),
        lambda: store.update(note.id, trashed.revision, "write"),
        lambda: store.move_to_project(note.id, trashed.revision, None),
        lambda: store.append_excerpt("append", note.id, trashed.revision, Excerpt("q", "src")),
        lambda: store.restore(note.id, note.revision),
        lambda: store.purge(note.id, note.revision),
    ):
        with pytest.raises(NoteConflict):
            operation()
    restored = store.restore(note.id, trashed.revision)
    assert restored.id == note.id and restored.project_id == project.id
    assert restored.body == note.body and restored.revision > trashed.revision
    assert store.list_trash() == [] and store.list_recent() == [restored]
    with pytest.raises(NoteConflict):
        store.update(note.id, note.revision, "stale")
    store.delete(note.id, restored.revision)
    with pytest.raises(NoteConflict):
        store.purge(note.id, trashed.revision)
    store.purge(note.id, store.list_trash()[0].revision)
    assert not store.list_trash() and store.get(note.id) is None


def test_batch_backlinks_preserve_sources_and_track_edits_and_trash(tmp_path):
    store = NoteStore(tmp_path / "notes")
    source = store.create(str(uuid4()), "one\ntwo\nthree")
    name = str(tmp_path / "plan #1.md")
    passages = [
        Excerpt("one", "note", source_note_id=source.id, start_line=1),
        Excerpt("three", "note", source_note_id=source.id, start_line=3),
        Excerpt("from file", "plan", source_path=name, start_line=12),
    ]
    saved = store.create_excerpts(iter(passages))
    assert saved.revision == 1
    assert saved.body.index("one\n") < saved.body.index("three\n") < saved.body.index("from file\n")
    link, = store.backlinks(source.id, source.body)
    assert link.note_id == saved.id and link.count == 2 and not link.changed
    assert store.backlinks(source.id, "one\ntwo")[0].changed
    assert not store.backlinks(name, "moved\nfrom file")[0].changed
    assert not store.backlinks(str(tmp_path / "other.md"), "from file")
    store.delete(saved.id, saved.revision)
    assert not store.backlinks(name, "from file")
    restored = store.restore(saved.id, store.list_trash()[0].revision)
    assert store.backlinks(name, "from file")[0].note_id == restored.id
    store.update(saved.id, restored.revision, "removed the citations")
    assert not store.backlinks(name, "from file")


def test_search_excerpts_save_as_one_transaction(tmp_path):
    store = NoteStore(tmp_path / "notes")
    with pytest.raises(ValueError):
        store.create_excerpts([])
    with pytest.raises(ValueError):
        store.create_excerpts([Excerpt("a", "A"), Excerpt("", "B")])
    assert not store.list_recent()
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("""CREATE TRIGGER reject_second BEFORE INSERT ON note_excerpts
                      WHEN (SELECT count(*) FROM note_excerpts)>0 BEGIN
                      SELECT RAISE(ABORT, 'no space'); END""")
    with pytest.raises(OSError, match="no space"):
        store.create_excerpts([Excerpt("a", "A"), Excerpt("b", "B")])
    assert not store.list_recent()


def test_observations_cannot_enter_or_escape_trash(tmp_path):
    store = NoteStore(tmp_path / "notes")
    older = store.create("first", "earlier")
    newer = store.create("latest", "later")
    store.delete(older.id, 1)
    with pytest.raises(NoteConflict):
        store.append_observation(newer.id, older.id, 1)
    store.restore(older.id, store.list_trash()[0].revision)
    combined = store.append_observation(newer.id, older.id, 1)
    store.delete(newer.id, 1)
    with pytest.raises(NoteConflict):
        store.append_observation(newer.id, older.id, 1)
    assert store.get(older.id) == combined
