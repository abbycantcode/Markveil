"""Private, revision-checked storage for notes explicitly saved to the Inbox."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from typing import TYPE_CHECKING
from uuid import uuid4

from mdviewer.note_excerpts import Excerpt, preview_text, surviving_excerpts
from mdviewer.note_similarity import fingerprint, score

if TYPE_CHECKING:
    from mdviewer.sublime_import import Buffer


class NoteConflict(OSError):
    """Another writer changed or deleted this note."""


@dataclass(frozen=True)
class Note:
    id: str
    body: str
    created_utc: str
    updated_utc: str
    revision: int
    project_id: str | None = None

    @property
    def title(self) -> str:
        return note_title(self.body)


@dataclass(frozen=True)
class Backlink:
    note_id: str
    title: str
    count: int
    changed: bool


@dataclass(frozen=True)
class Project:
    id: str
    name: str


def note_title(body: str) -> str:
    for line in body.splitlines():
        if line.strip():
            title = re.sub(r"^#{1,6}(?:\s+|$)", "", line.strip())
            return title[:80] or "Untitled note"
    return "Untitled note"


_COLUMNS = "id, body, created_utc, updated_utc, revision, project_id"
_INSERT_EXCERPT = (
    "INSERT INTO note_excerpts (operation_id, destination_id, excerpt, source_key) VALUES (?, ?, ?, ?)"
)


def _excerpt_row(operation_id: str, note_id: str, item: Excerpt):
    return operation_id, note_id, json.dumps(asdict(item)), item.source_note_id or item.source_path


def _private_directory(path: Path) -> None:
    if not path.is_dir():
        _private_directory(path.parent)
        path.mkdir(mode=0o700, exist_ok=True)


def _schema(db: sqlite3.Connection) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 6:
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1, 2, 3, 4, 5, 6):
            raise OSError(f"Unsupported Inbox database version {version}")
        if version == 0:
            db.execute("""
                CREATE TABLE notes (
                    id TEXT PRIMARY KEY NOT NULL, body TEXT NOT NULL,
                    created_utc TEXT NOT NULL, updated_utc TEXT NOT NULL,
                    revision INTEGER NOT NULL, initial_digest BLOB NOT NULL
                )
            """)
            db.execute("CREATE TABLE search_roots (path TEXT PRIMARY KEY NOT NULL)")
        if version < 2:
            db.execute("CREATE TABLE projects (id TEXT PRIMARY KEY NOT NULL, name TEXT UNIQUE NOT NULL)")
            db.execute("ALTER TABLE notes ADD COLUMN project_id TEXT REFERENCES projects(id)")
            db.execute("CREATE INDEX notes_project_created ON notes(project_id, created_utc)")
            db.execute("""
                CREATE TABLE observations (
                    source_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    target_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    body TEXT NOT NULL, created_utc TEXT NOT NULL,
                    PRIMARY KEY (source_id, target_id), UNIQUE (source_id)
                )
            """)
            db.execute("CREATE INDEX observations_by_target ON observations(target_id)")
        if version < 3:
            db.execute("""
                CREATE TABLE parked_groups (
                    id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, next_step TEXT NOT NULL,
                    parked_utc TEXT NOT NULL, member_count INTEGER NOT NULL,
                    active_index INTEGER NOT NULL, snapshot TEXT NOT NULL
                )
            """)
        if version < 4:
            db.execute("""
                CREATE TABLE note_excerpts (
                    operation_id TEXT PRIMARY KEY NOT NULL,
                    destination_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    excerpt TEXT NOT NULL
                )
            """)
            db.execute("CREATE INDEX note_excerpts_by_destination ON note_excerpts(destination_id)")
        if version < 5:
            db.execute("""
                CREATE TABLE import_receipts (
                    workspace_identity TEXT NOT NULL,
                    buffer_identity TEXT NOT NULL,
                    digest TEXT NOT NULL,
                    note_id TEXT UNIQUE REFERENCES notes(id) ON DELETE SET NULL,
                    source_title TEXT NOT NULL,
                    source_path TEXT,
                    PRIMARY KEY (workspace_identity, buffer_identity, digest)
                )
            """)
        if version < 6:
            db.execute("ALTER TABLE notes ADD COLUMN trashed_utc TEXT")
            db.execute("CREATE INDEX notes_by_trash_date ON notes(trashed_utc)")
            db.execute("ALTER TABLE note_excerpts ADD COLUMN source_key TEXT")
            for op_id, metadata in db.execute("SELECT operation_id, excerpt FROM note_excerpts").fetchall():
                record = json.loads(metadata)
                key = record.get("source_note_id") or record.get("source_path")
                db.execute("UPDATE note_excerpts SET source_key=? WHERE operation_id=?", (key, op_id))
            db.execute("CREATE INDEX excerpts_by_source ON note_excerpts(source_key)")
            db.execute("PRAGMA user_version = 6")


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
                db.execute("PRAGMA foreign_keys = ON")
                _schema(db)
                with db:
                    yield db
        except sqlite3.Error as exc:
            raise OSError(str(exc)) from exc

    def create(self, note_id: str, body: str, project_id: str | None = None) -> Note:
        if not body.strip():
            raise ValueError("Write something before keeping a note in the Inbox")
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        digest = sha256(body.encode("utf-8")).digest()
        with self._database() as db:
            db.execute(
                "INSERT INTO notes(id, body, created_utc, updated_utc, revision, initial_digest, project_id) "
                "VALUES (?, ?, ?, ?, 1, ?, ?) ON CONFLICT(id) DO NOTHING",
                (note_id, body, now, now, digest, project_id),
            )
            row = db.execute(f"SELECT {_COLUMNS}, initial_digest FROM notes WHERE id=? AND trashed_utc IS NULL",
                             (note_id,)).fetchone()
            if row is None or row[-1] != digest:
                raise NoteConflict("A different note already has this ID")
            return Note(*row[:-1])

    def get(self, note_id: str) -> Note | None:
        with self._database() as db:
            row = db.execute(f"SELECT {_COLUMNS} FROM notes WHERE id=? AND trashed_utc IS NULL", (note_id,)).fetchone()
            return Note(*row) if row is not None else None

    def import_buffers(self, workspace_identity: str, buffers: Iterable[Buffer]) -> tuple[int, int]:
        """Save the selected versions as Inbox notes and return imported and skipped counts."""
        selected = tuple(buffers)
        if not selected:
            return 0, 0
        imported = skipped = 0
        with self._database() as db:
            db.execute("BEGIN IMMEDIATE")
            for buffer in selected:
                body, digest = buffer.body, buffer.digest
                if body is None or digest is None:
                    raise ValueError("Select a buffer with embedded text")
                key = (workspace_identity, buffer.identity, digest)
                if db.execute(
                    "SELECT 1 FROM import_receipts WHERE workspace_identity=? AND buffer_identity=? AND digest=?",
                    key,
                ).fetchone() is not None:
                    skipped += 1
                    continue
                note_id = str(uuid4())
                now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
                db.execute(
                    "INSERT INTO notes(id, body, created_utc, updated_utc, revision, initial_digest) "
                    "VALUES (?, ?, ?, ?, 1, ?)",
                    (note_id, body, now, now, bytes.fromhex(digest)),
                )
                db.execute(
                    "INSERT INTO import_receipts(workspace_identity, buffer_identity, digest, "
                    "note_id, source_title, source_path) VALUES (?, ?, ?, ?, ?, ?)",
                    (*key, note_id, buffer.title, buffer.path),
                )
                imported += 1
        return imported, skipped

    def import_history(self, workspace_identity: str) -> dict[str, set[str]]:
        """Return previously imported digests for each buffer in the workspace."""
        history: dict[str, set[str]] = {}
        with self._database() as db:
            for identity, digest in db.execute(
                "SELECT buffer_identity, digest FROM import_receipts WHERE workspace_identity=?",
                (workspace_identity,),
            ):
                history.setdefault(identity, set()).add(digest)
        return history

    def import_source(self, note_id: str) -> str | None:
        with self._database() as db:
            row = db.execute(
                "SELECT COALESCE(source_path, source_title) FROM import_receipts "
                "JOIN notes ON id=note_id WHERE note_id=? AND trashed_utc IS NULL", (note_id,)
            ).fetchone()
            return row[0] if row is not None else None

    def update(self, note_id: str, expected_revision: int, body: str) -> Note:
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._database() as db:
            row = db.execute(
                "UPDATE notes SET body=?, updated_utc=?, revision=revision+1 "
                f"WHERE id=? AND revision=? AND trashed_utc IS NULL RETURNING {_COLUMNS}",
                (body, now, note_id, expected_revision),
            ).fetchone()
            if row is None:
                raise NoteConflict("This note changed or was deleted in another window")
            return Note(*row)

    def delete(self, note_id: str, expected_revision: int) -> int:
        """Move to Trash and return the revision required to undo this exact move."""
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._database() as db:
            row = db.execute(
                "UPDATE notes SET trashed_utc=?, revision=revision+1 "
                "WHERE id=? AND revision=? AND trashed_utc IS NULL RETURNING revision",
                (now, note_id, expected_revision),
            ).fetchone()
            if row is None:
                raise NoteConflict("This note changed or was deleted in another window")
            return row[0]

    def list_trash(self) -> list[Note]:
        with self._database() as db:
            rows = db.execute(f"SELECT {_COLUMNS} FROM notes WHERE trashed_utc IS NOT NULL "
                              "ORDER BY trashed_utc DESC, id")
            return [Note(*row) for row in rows]

    def restore(self, note_id: str, expected_revision: int) -> Note:
        with self._database() as db:
            row = db.execute(
                "UPDATE notes SET trashed_utc=NULL, revision=revision+1 "
                f"WHERE id=? AND revision=? AND trashed_utc IS NOT NULL RETURNING {_COLUMNS}",
                (note_id, expected_revision),
            ).fetchone()
            if row is None:
                raise NoteConflict("This note is no longer in Trash or has changed")
            return Note(*row)

    def purge(self, note_id: str, expected_revision: int) -> None:
        with self._database() as db:
            cursor = db.execute(
                "DELETE FROM notes WHERE id=? AND revision=? AND trashed_utc IS NOT NULL",
                (note_id, expected_revision),
            )
            if not cursor.rowcount:
                raise NoteConflict("This note is no longer in Trash or has changed")

    def list_recent(self) -> list[Note]:
        with self._database() as db:
            rows = db.execute(f"SELECT {_COLUMNS} FROM notes WHERE trashed_utc IS NULL ORDER BY updated_utc DESC, id")
            return [Note(*row) for row in rows]

    def list_projects(self) -> list[Project]:
        with self._database() as db:
            return [Project(*row) for row in db.execute(
                "SELECT id, name FROM projects ORDER BY name COLLATE NOCASE, id"
            )]

    def create_project(self, name: str) -> Project:
        name = name.strip()
        if not name:
            raise ValueError("Enter a project name")
        with self._database() as db:
            db.execute("INSERT INTO projects VALUES (?, ?) ON CONFLICT(name) DO NOTHING",
                       (str(uuid4()), name))
            return Project(*db.execute("SELECT id, name FROM projects WHERE name=?", (name,)).fetchone())

    def move_to_project(self, note_id: str, expected_revision: int, project_id: str | None) -> Note:
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._database() as db:
            row = db.execute(
                "UPDATE notes SET project_id=?, updated_utc=?, revision=revision+1 "
                f"WHERE id=? AND revision=? AND trashed_utc IS NULL RETURNING {_COLUMNS}",
                (project_id, now, note_id, expected_revision),
            ).fetchone()
            if row is None:
                raise NoteConflict("This note changed or was deleted in another window")
            return Note(*row)

    def suggestions(self, note_id: str) -> list[Note]:
        """Find earlier observations against a consistent project snapshot."""
        with self._database() as db:
            db.execute("BEGIN")
            source = db.execute(
                "SELECT body, project_id, created_utc, rowid FROM notes WHERE id=? AND trashed_utc IS NULL AND "
                "NOT EXISTS (SELECT 1 FROM observations WHERE source_id=notes.id)", (note_id,),
            ).fetchone()
            if source is None:
                return []
            body, project, created, rowid = source
            candidates = db.execute(
                f"SELECT {_COLUMNS} FROM notes WHERE trashed_utc IS NULL AND project_id IS ? AND (created_utc,rowid) < (?,?) "
                "AND NOT EXISTS (SELECT 1 FROM observations WHERE source_id=notes.id) "
                "ORDER BY created_utc DESC, rowid DESC", (project, created, rowid),
            ).fetchall()
            contributions = db.execute(
                "SELECT o.target_id, o.body FROM observations o JOIN notes t ON t.id=o.target_id "
                "JOIN notes s ON s.id=o.source_id WHERE t.trashed_utc IS NULL AND s.trashed_utc IS NULL "
                "AND t.project_id IS ? AND (t.created_utc,t.rowid) < (?,?)", (project, created, rowid),
            ).fetchall()

        # Rank outside the read transaction so a long comparison doesn't block saves.
        query = fingerprint(body)
        scores = {}
        for target, observed in contributions:
            scores[target] = max(scores.get(target, 0), score(query, fingerprint(observed)))
        ranked = []
        for row in candidates:
            candidate = Note(*row)
            rank = max(scores.get(candidate.id, 0), score(query, fingerprint(candidate.body)))
            if rank:
                ranked.append((rank, candidate))
        ranked.sort(key=lambda pair: pair[0], reverse=True)
        return [candidate for _, candidate in ranked[:3]]

    def append_observation(self, source_id: str, target_id: str, expected_source_revision: int) -> Note:
        """Append the exact observation once, against the current target revision."""
        with self._database() as db:
            db.execute("BEGIN IMMEDIATE")
            link = db.execute("SELECT target_id FROM observations WHERE source_id=?", (source_id,)).fetchone()
            if link is not None:
                if link[0] != target_id:
                    raise NoteConflict("This observation was already appended to another note")
                row = db.execute(f"SELECT {_COLUMNS} FROM notes WHERE id=? AND trashed_utc IS NULL "
                                 "AND EXISTS (SELECT 1 FROM notes WHERE id=? AND trashed_utc IS NULL)",
                                 (target_id, source_id)).fetchone()
                if row is None:
                    raise NoteConflict("The source or destination is in Trash")
                return Note(*row)
            source = db.execute(
                "SELECT body, created_utc, project_id, rowid FROM notes WHERE id=? AND revision=? AND trashed_utc IS NULL",
                (source_id, expected_source_revision),
            ).fetchone()
            if source is None:
                raise NoteConflict("The source observation changed or was deleted")
            body, created, project, rowid = source
            block = f"\n\n### Observation · {created}\n\n{body}"
            now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            target = db.execute(
                "UPDATE notes SET body=body || ?, updated_utc=?, revision=revision+1 "
                "WHERE id=? AND trashed_utc IS NULL AND project_id IS ? AND (created_utc,rowid) < (?,?) "
                f"RETURNING {_COLUMNS}", (block, now, target_id, project, created, rowid),
            ).fetchone()
            if target is None:
                raise NoteConflict("Choose an earlier note from this project")
            db.execute("INSERT INTO observations(source_id,target_id,body,created_utc) VALUES(?,?,?,?)",
                       (source_id, target_id, body, created))
            return Note(*target)

    def append_excerpt(
        self, op_id: str, destination_id: str, expected_revision: int | None, excerpt: Excerpt
    ) -> Note:
        """Save the excerpt and its metadata once, creating the note if requested."""
        if not excerpt.quote:
            raise ValueError("Select text to quote")
        receipt = _excerpt_row(op_id, destination_id, excerpt)
        body = excerpt.markdown(new_note=expected_revision is None)
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self._database() as db:
            db.execute("BEGIN IMMEDIATE")
            saved = db.execute(
                "SELECT destination_id, excerpt FROM note_excerpts WHERE operation_id=?", (op_id,)
            ).fetchone()
            if saved is not None:
                if saved != receipt[1:3]:
                    raise NoteConflict("This excerpt operation was already saved")
                row = db.execute(f"SELECT {_COLUMNS} FROM notes WHERE id=? AND trashed_utc IS NULL",
                                 (destination_id,)).fetchone()
                if row is None:
                    raise NoteConflict("The destination is in Trash")
                return Note(*row)

            if expected_revision is None:
                row = db.execute(
                    "INSERT INTO notes(id, body, created_utc, updated_utc, revision, initial_digest) "
                    "VALUES (?, ?, ?, ?, 1, ?) ON CONFLICT(id) DO NOTHING "
                    f"RETURNING {_COLUMNS}",
                    (destination_id, body, now, now, sha256(body.encode("utf-8")).digest()),
                ).fetchone()
            else:
                row = db.execute(
                    "UPDATE notes SET body=body || ?, updated_utc=?, revision=revision+1 "
                    f"WHERE id=? AND revision=? AND trashed_utc IS NULL RETURNING {_COLUMNS}",
                    ("\n\n" + body, now, destination_id, expected_revision),
                ).fetchone()
            if row is None:
                raise NoteConflict("This note changed or was deleted in another window")
            db.execute(_INSERT_EXCERPT, receipt)
            return Note(*row)

    def create_excerpts(self, excerpts: Iterable[Excerpt]) -> Note:
        """Commit all the selected passages and their source records together."""
        passages = list(excerpts)
        if not passages or any(not item.quote for item in passages):
            raise ValueError("Choose at least one nonempty passage")
        body = "\n\n".join(item.markdown(new_note=i == 0) for i, item in enumerate(passages))
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        note_id = str(uuid4())
        with self._database() as db:
            row = db.execute(
                "INSERT INTO notes(id, body, created_utc, updated_utc, revision, initial_digest) "
                f"VALUES (?, ?, ?, ?, 1, ?) RETURNING {_COLUMNS}",
                (note_id, body, now, now, sha256(body.encode()).digest()),
            ).fetchone()
            db.executemany(
                _INSERT_EXCERPT, (_excerpt_row(str(uuid4()), note_id, item) for item in passages),
            )
            return Note(*row)

    def backlinks(self, source: str, text: str) -> list[Backlink]:
        """Look up saved excerpt citations by source identity, never by filename."""
        if not self.path.exists():
            return []
        with self._database() as db:
            # Read each potentially large note body once in the same snapshot as its receipts.
            db.execute("BEGIN")
            notes = db.execute(
                "SELECT id, body FROM notes WHERE trashed_utc IS NULL AND id!=? AND id IN "
                "(SELECT destination_id FROM note_excerpts WHERE source_key=?) ORDER BY updated_utc DESC, id",
                (source, source),
            ).fetchall()
            receipts = db.execute(
                "SELECT destination_id, excerpt FROM note_excerpts WHERE source_key=?", (source,),
            ).fetchall()

        by_note: dict[str, list[str]] = {}
        for note_id, metadata in receipts:
            by_note.setdefault(note_id, []).append(metadata)
        rendered = None
        links = []
        for note_id, body in notes:
            excerpts = (Excerpt(**json.loads(item)) for item in by_note[note_id])
            count, changed = 0, False
            for item in surviving_excerpts(body, excerpts):
                count += 1
                if changed or item.quote in text:
                    continue
                if item.start_line is None:  # Preview selections omit Markdown delimiters.
                    if rendered is None:
                        rendered = preview_text(text, source)
                    changed = " ".join(item.quote.split()) not in rendered
                else:
                    changed = True
            if count:
                links.append(Backlink(note_id, note_title(body), count, changed))
        return links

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
