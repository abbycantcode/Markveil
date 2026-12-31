"""Local hot-exit snapshots for Markveil's independent windows."""

from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import stat
import sys
import threading
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from mdviewer.review_comments import ReviewComment

_writers = ThreadPoolExecutor(max_workers=1, thread_name_prefix="session-writer")


@dataclass
class TabSnapshot:
    display_name: str
    file_path: str | None = None
    view_mode: str = "preview"
    readonly: bool = False
    watch_enabled: bool = False
    clipboard_mode: bool = False
    clipboard_was_html: bool = False
    text: str | None = None
    dirty: bool = False
    disk_digest: str | None = None
    comments: list[ReviewComment] | None = None
    comments_dirty: bool = False
    clipboard_project: bool = False
    note_id: str | None = None
    member_id: str | None = None
    cursor_line: int = 1
    cursor_column: int = 0
    resumed_members: dict[str, str] | None = None
    recovery_notice: str = ""
    next_step: str = ""


@dataclass
class SessionSnapshot:
    tabs: list[TabSnapshot]
    active_tab: int

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, payload: str) -> SessionSnapshot:
        data = json.loads(payload)
        active_tab = data["active_tab"]
        if not isinstance(active_tab, int) or not isinstance(data["tabs"], list):
            raise TypeError("Invalid session snapshot")

        tabs = []
        for entry in data["tabs"]:
            tab = TabSnapshot(**entry)
            if not isinstance(tab.display_name, str) or not isinstance(tab.view_mode, str):
                raise TypeError("Invalid session tab")
            if tab.file_path is not None and (
                not isinstance(tab.file_path, str)
                or not os.path.isabs(tab.file_path)
                or "\x00" in tab.file_path
            ):
                raise ValueError("Invalid session file path")
            if tab.text is not None and not isinstance(tab.text, str):
                raise ValueError("Invalid session text")
            if tab.note_id is not None and not isinstance(tab.note_id, str):
                raise ValueError("Invalid Inbox note ID")
            if tab.member_id is not None and not isinstance(tab.member_id, str):
                raise ValueError("Invalid document member ID")
            if not isinstance(tab.recovery_notice, str) or not isinstance(tab.next_step, str):
                raise ValueError("Invalid restored document message")
            if (type(tab.cursor_line) is not int or tab.cursor_line < 1
                    or type(tab.cursor_column) is not int or tab.cursor_column < 0):
                raise ValueError("Invalid document cursor")
            if tab.resumed_members is not None and (
                not isinstance(tab.resumed_members, dict) or
                not all(isinstance(k, str) and isinstance(v, str) for k, v in tab.resumed_members.items())
            ):
                raise ValueError("Invalid parked group member IDs")
            if tab.comments is not None:
                comments = [ReviewComment(**comment) for comment in entry["comments"]]
                for comment in comments:
                    fields = (
                        comment.id, comment.heading, comment.quote, comment.feedback,
                        comment.created_at,
                    )
                    if not isinstance(comment.resolved, bool) or not all(isinstance(value, str) for value in fields) or (
                        comment.line is not None and not isinstance(comment.line, int)
                    ):
                        raise ValueError("Invalid session review comment")
                tab.comments = comments
            tabs.append(tab)
        return cls(tabs, active_tab)


class SessionStore:
    """Keep one snapshot per live or closed window until a restored window replaces it."""

    def __init__(self) -> None:
        xdg = os.environ.get("XDG_STATE_HOME", "").strip()
        base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
        self._path = base / "markveil" / "sessions.sqlite3"
        self._restore_lock: int | None = None
        self._restored_ids: list[int] = []
        self._owned_id: int | None = None
        self._io_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending_snapshot: SessionSnapshot | None = None
        self._worker_future: Future[None] | None = None
        self._closed = False

    @contextmanager
    def _database(self) -> Iterator[sqlite3.Connection]:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Create the regular file without opening/closing a descriptor, which
        # would drop POSIX fcntl locks held by another in-process SQLite connection.
        try:
            os.mknod(self._path, stat.S_IFREG | 0o600)
        except FileExistsError:
            pass
        try:
            with closing(sqlite3.connect(self._path, timeout=5.0)) as db:
                db.execute("PRAGMA synchronous = EXTRA")
                db.execute("PRAGMA secure_delete = ON")
                with db:
                    db.execute(
                        "CREATE TABLE IF NOT EXISTS sessions ("
                        "id INTEGER PRIMARY KEY, snapshot TEXT NOT NULL)"
                    )
                with db:
                    yield db
        except sqlite3.Error as exc:
            raise OSError(str(exc)) from exc

    def _release_restore_lock(self) -> None:
        if self._restore_lock is not None:
            os.close(self._restore_lock)
            self._restore_lock = None

    def restore(self) -> list[SessionSnapshot]:
        if not self._path.is_file():
            return []

        # Only one live window restores pending sessions. Other windows can still
        # store their own snapshots, and a process exit releases the lock.
        fd = os.open(self._path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return []
        except OSError:
            os.close(fd)
            raise
        self._restore_lock = fd

        snapshots = []
        restored_ids = []
        try:
            with self._io_lock, self._database() as db:
                for snapshot_id, payload in db.execute(
                    "SELECT id, snapshot FROM sessions ORDER BY id"
                ):
                    try:
                        snapshots.append(SessionSnapshot.from_json(payload))
                    except (KeyError, TypeError, ValueError) as exc:
                        print(f"[markveil] Invalid session snapshot: {exc}", file=sys.stderr)
                        continue
                    restored_ids.append(snapshot_id)
        except OSError:
            self._release_restore_lock()
            raise
        if not snapshots:
            self._release_restore_lock()
        self._restored_ids = restored_ids
        return snapshots

    def _write(self, snapshot: SessionSnapshot) -> None:
        if not snapshot.tabs and self._owned_id is None and not self._restored_ids:
            return

        payload = snapshot.to_json() if snapshot.tabs else ""
        # Replacing restored sessions in the same transaction preserves the previous
        # drafts if a write fails and leaves other windows' snapshots alone.
        with self._database() as db:
            db.execute("BEGIN IMMEDIATE")
            if snapshot.tabs:
                if self._owned_id is not None:
                    cursor = db.execute(
                        "UPDATE sessions SET snapshot = ? WHERE id = ?",
                        (payload, self._owned_id),
                    )
                    if cursor.rowcount == 0:
                        cursor = db.execute(
                            "INSERT INTO sessions (snapshot) VALUES (?)",
                            (payload,),
                        )
                        new_owned_id = cursor.lastrowid
                    else:
                        new_owned_id = self._owned_id
                else:
                    cursor = db.execute(
                        "INSERT INTO sessions (snapshot) VALUES (?)",
                        (payload,),
                    )
                    new_owned_id = cursor.lastrowid
                if self._restored_ids:
                    db.executemany(
                        "DELETE FROM sessions WHERE id = ?",
                        ((i,) for i in self._restored_ids),
                    )
            else:
                ids = list(self._restored_ids)
                if self._owned_id is not None:
                    ids.append(self._owned_id)
                db.executemany("DELETE FROM sessions WHERE id = ?", ((i,) for i in ids))
                new_owned_id = None
        self._owned_id = new_owned_id
        self._restored_ids.clear()

    def save(self, snapshot: SessionSnapshot) -> None:
        with self._pending_lock:
            self._pending_snapshot = None
        with self._io_lock:
            self._write(snapshot)

    def checkpoint(self, snapshot: SessionSnapshot) -> None:
        """Persist a live snapshot asynchronously without blocking the GTK loop."""
        with self._pending_lock:
            if self._closed:
                return
            self._pending_snapshot = snapshot
            if self._worker_future is None or self._worker_future.done():
                self._worker_future = _writers.submit(self._drain_checkpoints)

    def _drain_checkpoints(self) -> None:
        while True:
            with self._pending_lock:
                snap = self._pending_snapshot
                self._pending_snapshot = None
            if snap is None:
                return
            try:
                with self._io_lock:
                    self._write(snap)
            except OSError as exc:
                print(f"[markveil] Failed to checkpoint session: {exc}", file=sys.stderr)

    def flush(self) -> None:
        """Wait for any queued background checkpoint writes to finish."""
        while True:
            with self._pending_lock:
                future = self._worker_future
                if future is None:
                    return
            future.result()
            with self._pending_lock:
                if self._worker_future is future:
                    if self._pending_snapshot is not None:
                        self._worker_future = _writers.submit(self._drain_checkpoints)
                    else:
                        self._worker_future = None
                        return

    def close(self) -> None:
        with self._pending_lock:
            self._closed = True
        self.flush()
        self._release_restore_lock()
