"""Local hot-exit snapshots for Markveil's independent windows."""

from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from mdviewer.review_comments import ReviewComment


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
    """Keep one snapshot per closed window until a restored window replaces it."""

    def __init__(self) -> None:
        xdg = os.environ.get("XDG_STATE_HOME", "").strip()
        base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
        self._path = base / "markveil" / "sessions.sqlite3"
        self._restore_lock: int | None = None
        self._restored_ids: list[int] = []

    @contextmanager
    def _database(self) -> Iterator[sqlite3.Connection]:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(os.open(self._path, os.O_CREAT | os.O_RDWR, 0o600))
        try:
            with closing(sqlite3.connect(self._path)) as db, db:
                db.execute("PRAGMA secure_delete = ON")
                db.execute(
                    "CREATE TABLE IF NOT EXISTS sessions ("
                    "id INTEGER PRIMARY KEY, snapshot TEXT NOT NULL)"
                )
                yield db
        except sqlite3.Error as exc:
            raise OSError(str(exc)) from exc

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
            with self._database() as db:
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
            self.close()
            raise
        if not snapshots:
            self.close()
        self._restored_ids = restored_ids
        return snapshots

    def save(self, snapshot: SessionSnapshot) -> None:
        if not snapshot.tabs and not self._restored_ids:
            return

        # Replacing restored sessions in the same transaction preserves the previous
        # drafts if a write fails and leaves other windows' snapshots alone.
        with self._database() as db:
            if snapshot.tabs:
                db.execute(
                    "INSERT INTO sessions (snapshot) VALUES (?)",
                    (snapshot.to_json(),),
                )
            db.executemany("DELETE FROM sessions WHERE id = ?", ((i,) for i in self._restored_ids))
        self._restored_ids.clear()

    def close(self) -> None:
        if self._restore_lock is not None:
            os.close(self._restore_lock)
            self._restore_lock = None
