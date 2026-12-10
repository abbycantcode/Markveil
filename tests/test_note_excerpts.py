"""Quotes, source details and observations survive a single atomic Inbox save."""

from contextlib import closing
import json
import sqlite3
from uuid import uuid4

import pytest


def test_literal_quote_and_encoded_local_source(tmp_path):
    from mdviewer.note_excerpts import Excerpt
    from mdviewer.notes_store import NoteStore

    source = tmp_path / "draft #1 (α).md"
    source.write_text("source")
    source.rename(tmp_path / "moved.md")
    quote = "\t  hello  \n\n`````\n<script>κόσμος</script>  \n\n"
    excerpt = Excerpt(quote, "draft [#1]", str(source), start_line=2, end_line=4,
                      heading="## [Title]", observation="My **observation**.")
    store = NoteStore(tmp_path / "inbox.sqlite3")
    original = store.create("destination", "Original  \n ")
    saved = store.append_excerpt("save", original.id, original.revision, excerpt)
    assert saved.body.startswith(original.body + "\n\n")
    assert f"\n``````\n{quote}``````\n" in saved.body
    assert f"({source.as_uri()}#L2-L4)" in saved.body
    assert r"draft \[#1\]" in saved.body
    assert r"\[Title\]" in saved.body
    assert "My **observation**." in saved.body
    assert saved.revision == 2
    with closing(sqlite3.connect(store.path)) as db:
        row = db.execute("SELECT excerpt FROM note_excerpts WHERE operation_id='save'").fetchone()
        recorded = json.loads(row[0])
    assert recorded["quote"] == quote
    assert recorded["observation"] == excerpt.observation
    assert recorded["source_path"] == str(source)


def test_unsaved_source_and_managed_note_reference(tmp_path):
    from mdviewer.note_excerpts import Excerpt
    from mdviewer.notes_store import NoteStore

    store = NoteStore(tmp_path / "inbox.sqlite3")
    unsaved = store.append_excerpt("one", "created", None, Excerpt("selected", "Untitled"))
    assert unsaved.title == "Excerpt from Untitled"
    assert "Untitled" in unsaved.body
    assert "file:" not in unsaved.body
    source_id = str(uuid4())
    managed = store.append_excerpt("two", "created", unsaved.revision,
                                   Excerpt("selected", "My note", source_note_id=source_id))
    assert f"[My note](#markveil-note-{source_id})" in managed.body
    assert f"`{source_id}`" in managed.body


def test_retries_revisions_and_operation_id_reuse(tmp_path):
    from mdviewer.note_excerpts import Excerpt
    from mdviewer.notes_store import NoteConflict, NoteStore

    store = NoteStore(tmp_path / "inbox.sqlite3")
    excerpt = Excerpt("selected", "Untitled")
    created = store.append_excerpt("create", "note", None, excerpt)
    assert store.append_excerpt("create", "note", None, excerpt) == created
    with pytest.raises(NoteConflict):
        store.append_excerpt("create", "different", None, excerpt)
    with pytest.raises(NoteConflict):
        store.append_excerpt("create", "note", None, Excerpt("different", "Untitled"))
    with pytest.raises(NoteConflict):
        store.append_excerpt("stale", "note", None, excerpt)
    edited = store.update("note", 1, "changed")
    with pytest.raises(NoteConflict):
        store.append_excerpt("append", "note", created.revision, excerpt)
    result = store.append_excerpt("append", "note", edited.revision, excerpt)
    assert result.revision == 3
    assert store.append_excerpt("append", "note", edited.revision, excerpt) == result
    assert result.body.count("selected") == 1


def test_commit_failure_rolls_back_body_and_receipt(tmp_path):
    from mdviewer.note_excerpts import Excerpt
    from mdviewer.notes_store import NoteStore

    path = tmp_path / "inbox.sqlite3"
    store = NoteStore(path)
    original = store.create("note", "original")
    excerpt = Excerpt("quote", "source", observation="observation")
    with closing(sqlite3.connect(path)) as db:
        db.execute("BEGIN")
        db.execute("SELECT * FROM notes").fetchall()
        with pytest.raises(OSError, match="locked"):
            store.append_excerpt("save", "note", original.revision, excerpt)
    assert store.get("note") == original
    saved = store.append_excerpt("save", "note", original.revision, excerpt)
    assert saved.revision == 2
    assert "observation" in saved.body
