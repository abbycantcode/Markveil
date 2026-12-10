"""Private, revision-checked storage for notes explicitly saved to the Inbox."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import re
import sqlite3
import stat


class NoteConflict(OSError):
    """Another writer changed or deleted this note."""


@dataclass(frozen=True)
class Note:
    id: str
    body: str
    created_utc: str
    updated_utc: str
    revision: int

    @property
    def title(self) -> str:
        return note_title(self.body)


def note_title(body: str) -> str:
    for line in body.splitlines():
        if line.strip():
            title = re.sub(r"^#{1,6}(?:\s+|$)", "", line.strip())
            return title[:80] or "Untitled note"
    return "Untitled note"


_COLUMNS = "id, body, created_utc, updated_utc, revision"


def _private_directory(path: Path) -> None:
    if not path.is_dir():
        _private_directory(path.parent)
        path.mkdir(mode=0o700, exist_ok=True)


def _schema(db: sqlite3.Connection) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        with db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                db.execute("""
                    CREATE TABLE notes (
                        id TEXT PRIMARY KEY NOT NULL, body TEXT NOT NULL,
                        created_utc TEXT NOT NULL, updated_utc TEXT NOT NULL,
                        revision INTEGER NOT NULL, initial_digest BLOB NOT NULL
                    )
                """)
                db.execute("CREATE TABLE search_roots (path TEXT PRIMARY KEY NOT NULL)")
                db.execute("PRAGMA user_version = 1")
                return
    if version != 1:
        raise OSError(f"Unsupported Inbox database version {version}")


class NoteStore:
    def __init__(self, path: str | Path | None = None) -> None:
        if path is None:
            base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
            path = base / "markveil" / "notes.sqlite3"
        self.path = Path(path)

    @contextmanager
    def _database(self) -> Iterator[sqlite3.Connection]:
        _private_directory(self.path.parent)
        # Create the regular file without opening a descriptor. Closing a raw
        # descriptor can drop locks already held by another SQLite connection
        # in this process, even when that connection opened just after creation.
        try:
            os.mknod(self.path, stat.S_IFREG | 0o600)
        except FileExistsError:
            pass
        try:
            with closing(sqlite3.connect(self.path, timeout=0.75)) as db:
                db.execute("PRAGMA synchronous = EXTRA")
                _schema(db)
                with db:
                    yield db
        except sqlite3.Error as exc:
            raise OSError(str(exc)) from exc

    def create(self, note_id: str, body: str) -> Note:
        if not body.strip():
            raise ValueError("Write something before keeping a note in the Inbox")
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        digest = sha256(body.encode("utf-8")).digest()
        with self._database() as db:
            db.execute(
                "INSERT INTO notes(id, body, created_utc, updated_utc, revision, initial_digest) "
                "VALUES (?, ?, ?, ?, 1, ?) ON CONFLICT(id) DO NOTHING",
                (note_id, body, now, now, digest),
            )
            row = db.execute(f"SELECT {_COLUMNS}, initial_digest FROM notes WHERE id=?",
                             (note_id,)).fetchone()
            if row[-1] != digest:
                raise NoteConflict("A different note already has this ID")
            return Note(*row[:-1])

    def get(self, note_id: str) -> Note | None:
        with self._database() as db:
            row = db.execute(f"SELECT {_COLUMNS} FROM notes WHERE id=?", (note_id,)).fetchone()
            return Note(*row) if row is not None else None

    def update(self, note_id: str, expected_revision: int, body: str) -> Note:
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._database() as db:
            row = db.execute(
                "UPDATE notes SET body=?, updated_utc=?, revision=revision+1 "
                f"WHERE id=? AND revision=? RETURNING {_COLUMNS}",
                (body, now, note_id, expected_revision),
            ).fetchone()
            if row is None:
                raise NoteConflict("This note changed or was deleted in another window")
            return Note(*row)

    def delete(self, note_id: str, expected_revision: int) -> None:
        with self._database() as db:
            cursor = db.execute("DELETE FROM notes WHERE id=? AND revision=?",
                                (note_id, expected_revision))
            if not cursor.rowcount:
                raise NoteConflict("This note changed or was deleted in another window")

    def list_recent(self) -> list[Note]:
        with self._database() as db:
            rows = db.execute(f"SELECT {_COLUMNS} FROM notes ORDER BY updated_utc DESC, id")
            return [Note(*row) for row in rows]

    def add_root(self, path: str | Path) -> None:
        root = Path(path).expanduser()
        if root.is_symlink() or not root.is_dir():
            raise OSError("Choose a directory to search")
        with self._database() as db:
            db.execute("INSERT OR IGNORE INTO search_roots VALUES (?)", (str(root.resolve()),))

    def list_roots(self) -> list[str]:
        with self._database() as db:
            return [row[0] for row in db.execute("SELECT path FROM search_roots ORDER BY path")]

    def remove_root(self, path: str | Path) -> None:
        with self._database() as db:
            db.execute("DELETE FROM search_roots WHERE path=?", (os.path.abspath(path),))
