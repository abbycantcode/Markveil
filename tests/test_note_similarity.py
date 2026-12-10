"""Repeated observations compare local text while preserving technical tokens."""

import pytest


@pytest.mark.parametrize(("a", "b", "matches"), [
    ("  A blue light\nblinked twice", "a blue LIGHT blinked twice ", True),
    ("X-Request-ID", "x-request-id", True),
    ("X-Request-ID", "X Request ID", False),
    ("a_b", "a-b", False),
    ("100%", "100%", True),
    ("# Meeting notes", "# Meeting notes", False),
    ("Todo", " TODO ", False),
    ("# Status\nThe printer is offline", "# Status\nFlowers came up today", False),
    ("A single blue light blinked twice after turning the monitor off while the "
     "screen reader was speaking and the window manager continued to respond normally",
     "A single amber light blinked twice after turning the monitor off while the "
     "screen reader was speaking and the window manager continued to respond normally", True),
    ("door opens at five", "door opens at six", False),
])
def test_similarity(a, b, matches):
    from mdviewer.note_similarity import similarity
    assert bool(similarity(a, b)) == matches


def test_suggestions_limit_project_and_chronology(tmp_path):
    from mdviewer.notes_store import NoteStore

    store = NoteStore(tmp_path / "db")
    first = store.create_project("First")
    second = store.create_project("Second")
    for n in range(5):
        store.create(str(n), "Why does the window blink twice?", first.id)
    store.create("other", "Why does the window blink twice?", second.id)
    source = store.create("source", "why does the window blink twice?", first.id)
    store.create("later", source.body, first.id)
    assert [n.id for n in store.suggestions(source.id)] == ["4", "3", "2"]
    store.move_to_project(source.id, source.revision, None)
    assert store.suggestions(source.id) == []
    a = store.create("orphan1", "100%")
    b = store.create("orphan2", "100%")
    assert store.suggestions(b.id) == [a]
