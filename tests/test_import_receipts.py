"""Sublime import receipts track each selected version across retries."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import sqlite3

import pytest

from mdviewer.notes_store import NoteStore


@dataclass(frozen=True)
class EmbeddedBuffer:
    identity: str
    body: str
    title: str = "Draft"
    path: str | None = None

    @property
    def digest(self) -> str:
        return sha256(self.body.encode("utf-8")).hexdigest()


def test_receipts_track_source_buffers_and_versions(tmp_path):
    store = NoteStore(tmp_path / "db")
    draft = EmbeddedBuffer("draft", " # heading\r\n\tvalue \n", "scratch")
    named = EmbeddedBuffer("named", draft.body, "saved.txt", "/path/to/saved.txt")
    changed = EmbeddedBuffer("draft", "updated\n", draft.title)
    assert store.import_buffers("workspace", []) == (0, 0)
    assert store.import_buffers("workspace", [draft, named]) == (2, 0)
    assert store.import_history("workspace") == {
        draft.identity: {draft.digest},
        named.identity: {named.digest},
    }
    assert store.import_buffers("workspace", [draft, named]) == (0, 2)
    assert store.import_buffers("workspace", [draft, changed, changed]) == (1, 2)
    assert store.import_buffers("other workspace", [draft]) == (1, 0)
    assert store.import_history("workspace")[draft.identity] == {draft.digest, changed.digest}
    assert store.import_history("other workspace") == {draft.identity: {draft.digest}}

    notes = store.list_recent()
    assert all(note.project_id is None and note.revision == 1 for note in notes)
    assert sorted((store.import_source(note.id), note.body, note.title) for note in notes) == sorted([
        (draft.title, draft.body, "heading"),
        (named.path, named.body, "heading"),
        (changed.title, changed.body, "updated"),
        (draft.title, draft.body, "heading"),
    ])


@pytest.mark.parametrize("body", ["", " \t\r\n"])
def test_import_preserves_blank_embedded_text(tmp_path, body):
    store = NoteStore(tmp_path / "db")
    assert store.import_buffers("workspace", [EmbeddedBuffer("blank", body)]) == (1, 0)
    saved, = store.list_recent()
    assert saved.body == body


def test_deleted_notes_keep_their_import_receipt(tmp_path):
    store = NoteStore(tmp_path / "db")
    draft = EmbeddedBuffer("draft", "some text")
    assert store.import_buffers("workspace", [draft]) == (1, 0)
    note, = store.list_recent()
    store.delete(note.id, note.revision)
    assert store.get(note.id) is None
    assert store.import_source(note.id) is None
    assert store.import_history("workspace") == {draft.identity: {draft.digest}}
    assert store.import_buffers("workspace", [draft]) == (0, 1)


def test_import_rolls_back_the_batch_when_a_later_receipt_fails(tmp_path):
    store = NoteStore(tmp_path / "db")
    store.list_recent()
    first = EmbeddedBuffer("first", "FIRST")
    broken = EmbeddedBuffer("broken", "second note")
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("""
            CREATE TRIGGER reject_receipt BEFORE INSERT ON import_receipts
            WHEN NEW.buffer_identity = 'broken'
            BEGIN
                SELECT RAISE(ABORT, 'second receipt failed');
            END
        """)
    with pytest.raises(OSError, match="second receipt failed"):
        store.import_buffers("workspace", [first, broken])
    assert store.list_recent() == []
    assert store.import_history("workspace") == {}
    assert store.import_buffers("workspace", iter([first])) == (1, 0)


def test_concurrent_retries_create_one_note(tmp_path):
    path = tmp_path / "db"
    draft = EmbeddedBuffer("draft", "once")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: NoteStore(path).import_buffers("workspace", [draft]), range(8)))
    assert sorted(results) == [(0, 1)] * 7 + [(1, 0)]
    assert len(NoteStore(path).list_recent()) == 1


def test_upgrade_v4_preserves_existing_notes(tmp_path):
    store = NoteStore(tmp_path / "db")
    existing = store.create("earlier", "before importing")
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("DROP INDEX notes_by_trash_date")
        db.execute("ALTER TABLE notes DROP COLUMN trashed_utc")
        db.execute("DROP INDEX excerpts_by_source")
        db.execute("ALTER TABLE note_excerpts DROP COLUMN source_key")
        db.execute("DROP TABLE IF EXISTS import_receipts")
        db.execute("PRAGMA user_version = 4")

    assert store.import_history("workspace") == {}
    assert store.import_source(existing.id) is None
    assert store.get(existing.id) == existing
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (6,)
