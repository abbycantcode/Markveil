"""The excerpt dialog keeps the selected passage exact and commits only on acceptance."""

import os
from types import SimpleNamespace
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("MARKVEIL_TEST_X11") != "1",
                                reason="requires an isolated GTK display")


def test_excerpt_review_retry_preserves_observation_and_current_destination(tmp_path, monkeypatch):
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.excerpt_dialog import ExcerptDialog
    from mdviewer.note_excerpts import Excerpt
    from mdviewer.notes_store import NoteStore

    store = NoteStore(tmp_path / "db")
    dest = store.create(str(uuid4()), "Earlier draft")
    refreshed = []
    host = SimpleNamespace(window=None, note_store=store, _find_note_tab=lambda _: None,
                           sidebar=SimpleNamespace(refresh_backlinks=lambda: refreshed.append(True)),
                           show_status_toast=lambda _: None)
    sample = Excerpt(quote="\tquoted line\n\n", source_label="Untitled.md")
    revision = []
    def accept(dialog):
        if not revision:
            dialog.destination.set_active_id(dest.id)
            dialog.observation.get_buffer().set_text("Compare estimates.")
            revision.append(store.update(dest.id, 1, "Concurrent update"))
        else:
            assert dialog.message.get_text()
            assert "Concurrent update" in dialog.destination_text.get_buffer().props.text
            assert dialog.observation.get_buffer().props.text == "Compare estimates."
        return Gtk.ResponseType.ACCEPT
    monkeypatch.setattr(ExcerptDialog, "run", accept)
    MarkdownViewerApp._review_excerpt(host, sample)
    saved = store.get(dest.id)
    assert saved.revision == 3
    assert saved.body.startswith("Concurrent update")
    assert sample.quote in saved.body and "Compare estimates." in saved.body
    monkeypatch.setattr(ExcerptDialog, "run", lambda _: Gtk.ResponseType.CANCEL)
    MarkdownViewerApp._review_excerpt(host, sample)
    assert store.list_recent() == [saved]
    assert refreshed == [True]
