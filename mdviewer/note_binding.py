"""Serialize debounced Inbox edits and deliver acknowledgements on the GTK loop."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from uuid import uuid4

from gi.repository import GLib

from mdviewer.notes_store import Note, NoteConflict, NoteStore


_writers = ThreadPoolExecutor(max_workers=4, thread_name_prefix="inbox-writer")


class NoteBinding:
    def __init__(
        self, store: NoteStore, note: Note | None = None,
        on_status: Callable[[NoteBinding, str], None] | None = None,
        *, preserve_cleared: bool = False,
    ) -> None:
        self.store = store
        self.note = note
        self.project_id = note.project_id if note else None
        self.note_id = note.id if note else str(uuid4())
        self.body = note.body if note else ""
        self.error: Exception | None = None
        self.trash_revision: int | None = None
        self.generation = 0
        self._on_status = on_status
        self._preserve_cleared = preserve_cleared
        self._timer = 0
        self._pending: Future[Note] | None = None
        self._writing_generation = 0
        self._writing_body = self.body
        self._closed = False

    @property
    def revision(self) -> int:
        return self.note.revision if self.note else 0

    def _status(self, message: str) -> None:
        if self._on_status is not None and not self._closed:
            self._on_status(self, message)

    def set_project(self, project_id: str | None) -> bool:
        if self._closed:
            return False
        if self.project_id == project_id:
            return True
        if self.note is None and self._pending is None:
            self.project_id = project_id
            return True
        if not self.flush():
            return False
        try:
            self.note = self.store.move_to_project(self.note_id, self.revision, project_id)
        except (OSError, ValueError) as exc:
            self.error = exc
            self._status(f"Could not change project: {exc}")
            return False
        self.project_id = project_id
        self._status("Saved")
        return True

    def _cancel_timer(self) -> None:
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def edit(self, body: str) -> None:
        if self._closed or body == self.body:
            return
        self.body = body
        self.generation += 1
        self._cancel_timer()
        self._timer = GLib.timeout_add(350, self._debounced)
        self._status("Unsaved")

    def _debounced(self) -> bool:
        self._timer = 0
        if self._pending is None:
            self._start()
        return GLib.SOURCE_REMOVE

    def _start(self) -> None:
        self.error = None
        if self.note is None and not self.body.strip():
            self._status("")
            return
        if self.note is not None and self.note.body == self.body:
            self._status("Saved")
            return
        if self._preserve_cleared and self.note and not self.body.strip():
            self._status("Restore or delete the saved note")
            return
        self._writing_generation = self.generation
        self._writing_body = self.body
        if self.note is None:
            future = _writers.submit(self.store.create, self.note_id, self.body, self.project_id)
        else:
            future = _writers.submit(self.store.update, self.note_id, self.revision, self.body)
        self._pending = future
        future.add_done_callback(lambda completed: GLib.idle_add(self._completed, completed))

    def _consume(self, future: Future[Note]) -> bool:
        self._pending = None
        try:
            note = future.result()
            if note.body != self._writing_body or note.project_id != self.project_id:
                raise NoteConflict("This note changed in another window")
            self.note = note
        except (OSError, ValueError) as exc:
            self.error = exc
            self._status(f"Could not save: {exc}")
            return False
        if self.generation == self._writing_generation:
            self._status("Saved")
        return True

    def _completed(self, future: Future[Note]) -> bool:
        if self._pending is future and self._consume(future):
            if self.generation != self._writing_generation:
                self._cancel_timer()
                self._start()
        return GLib.SOURCE_REMOVE

    def flush(self) -> bool:
        """Commit the latest text before permitting a save, close, or snapshot."""
        if self._closed:
            return True
        self._cancel_timer()
        if self._pending is not None:
            if not self._consume(self._pending):
                return False
            if self._writing_generation == self.generation:
                return True
        self._start()
        if self._pending is not None:
            return self._consume(self._pending)
        return not (self._preserve_cleared and self.note and self.note.body != self.body)

    def close(self) -> bool:
        if not self.flush():
            return False
        self._closed = True
        return True

    def discard(self) -> None:
        """Detach after the user chooses reload or saves an independent copy."""
        self._cancel_timer()
        self._closed = True
        if self._pending is not None:
            self._consume(self._pending)

    def delete(self) -> bool:
        self._cancel_timer()
        if self._pending is not None and not self._consume(self._pending):
            return False
        if self.note is not None:
            try:
                self.trash_revision = self.store.delete(self.note_id, self.revision)
            except OSError as exc:
                self.error = exc
                self._status(f"Could not delete: {exc}")
                return False
        self.note = None
        self.error = None
        self._closed = True
        return True
