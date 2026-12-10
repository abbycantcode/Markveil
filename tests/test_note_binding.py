from threading import Event
from time import monotonic, sleep

from gi.repository import GLib


def spin_until(condition):
    context = GLib.MainContext.default()
    deadline = monotonic() + 5
    while not condition() and monotonic() < deadline:
        context.iteration(False)
        sleep(.002)
    assert condition()


def test_old_generation_never_acknowledged_as_saved(tmp_path, monkeypatch):
    from mdviewer.note_binding import NoteBinding
    from mdviewer.notes_store import NoteStore

    store = NoteStore(tmp_path / "db")
    started, release = Event(), Event()
    create = store.create

    def slow_create(*args):
        started.set()
        assert release.wait(5)
        return create(*args)

    monkeypatch.setattr(store, "create", slow_create)
    reports = []
    binding = NoteBinding(store, on_status=lambda b, s: reports.append((s, b.note)))
    binding.edit("first")
    spin_until(started.is_set)
    binding.edit("intermediate")
    binding.edit("\tlatest\n\n")
    release.set()
    spin_until(lambda: any(s == "Saved" for s, _ in reports))
    assert [(n.revision, n.body) for s, n in reports if s == "Saved"] == [(2, "\tlatest\n\n")]
    assert binding.close()


def test_flush_conflicting_windows_preserves_buffer(tmp_path):
    from mdviewer.note_binding import NoteBinding
    from mdviewer.notes_store import NoteConflict, NoteStore

    store = NoteStore(tmp_path / "db")
    initial = store.create("id", "initial")
    first, second = NoteBinding(store, initial), NoteBinding(store, initial)
    first.edit("new")
    assert first.flush()
    second.edit("my text")
    assert not second.flush()
    assert isinstance(second.error, NoteConflict)
    assert second.body == "my text"
    assert not second.delete()
    assert store.get("id").body == "new"
    assert first.delete()
    assert not second.flush()
    assert store.get("id") is None


def test_dismissal_before_timer_and_retry(tmp_path, monkeypatch):
    from mdviewer.note_binding import NoteBinding
    from mdviewer.notes_store import NoteStore

    store = NoteStore(tmp_path / "db")
    reports = []
    capture = NoteBinding(store, on_status=lambda b, s: reports.append(s))
    capture.edit("  ")
    assert capture.flush()
    assert store.list_recent() == []
    capture.edit("\n  remember\n\n")
    with monkeypatch.context() as patch:
        def fail(*args):
            raise OSError("disk full")
        patch.setattr(store, "create", fail)
        assert not capture.close()
    assert "Saved" not in reports and capture.body == "\n  remember\n\n"
    assert capture.close()
    assert store.get(capture.note_id).body == capture.body
    assert reports[-1] == "Saved"


def test_other_process_commits_before_stale_close(tmp_path):
    import subprocess
    import sys
    from mdviewer.note_binding import NoteBinding
    from mdviewer.notes_store import NoteStore

    path = tmp_path / "db"
    store = NoteStore(path)
    tab = NoteBinding(store, store.create("stable", "initial"))
    tab.edit("stale unsaved draft")
    subprocess.run([sys.executable, "-c", """
import sys
from mdviewer.note_binding import NoteBinding
from mdviewer.notes_store import NoteStore
store = NoteStore(sys.argv[1])
tab = NoteBinding(store, store.get("stable"))
tab.edit("saved in another process")
assert tab.close()
""", str(path)], check=True, timeout=8)
    assert not tab.close()
    assert tab.body == "stale unsaved draft"
    assert store.get("stable").body == "saved in another process"


def test_retried_create_never_overwrites_intervening_writer(tmp_path, monkeypatch):
    from mdviewer.note_binding import NoteBinding
    from mdviewer.notes_store import NoteConflict, NoteStore

    store = NoteStore(tmp_path / "db")
    capture = NoteBinding(store)
    store.create(capture.note_id, "initial")
    external = store.update(capture.note_id, 1, "another writer's revision")
    started, release = Event(), Event()
    create = store.create

    def slow_retry(*args):
        started.set()
        assert release.wait(5)
        return create(*args)

    monkeypatch.setattr(store, "create", slow_retry)
    capture.edit("initial")
    spin_until(started.is_set)
    capture.edit("new local text")
    release.set()
    assert not capture.flush()
    assert isinstance(capture.error, NoteConflict)
    assert capture.body == "new local text"
    assert store.get(capture.note_id) == external


def test_project_choice_serializes_with_a_pending_edit(tmp_path):
    from mdviewer.note_binding import NoteBinding
    from mdviewer.notes_store import NoteStore

    store = NoteStore(tmp_path / "db")
    capture = NoteBinding(store)
    assert capture.project_id is None
    project = store.create_project("Field notes")
    assert capture.set_project(project.id)
    assert store.list_recent() == []
    capture.edit("one")
    assert capture.flush()
    assert store.get(capture.note_id).project_id == project.id
    capture.edit("two")
    assert capture.set_project(None)
    capture.edit("three")
    assert capture.close()
    note = store.get(capture.note_id)
    assert (note.body, note.project_id) == ("three", None)


def test_failed_project_move_preserves_current_membership_and_typed_body(tmp_path):
    from mdviewer.note_binding import NoteBinding
    from mdviewer.notes_store import NoteConflict, NoteStore

    store = NoteStore(tmp_path / "db")
    first = store.create_project("One")
    second = store.create_project("Two")
    note = store.create("note", "initial", first.id)
    binding = NoteBinding(store, note)
    external = store.update(note.id, note.revision, "external")
    binding.edit("pending local text")
    assert not binding.set_project(second.id)
    assert isinstance(binding.error, NoteConflict)
    assert binding.body == "pending local text" and binding.project_id == first.id
    assert store.get(note.id) == external
