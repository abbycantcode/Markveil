"""Durable, append-only project conversations shared by Studio and headless clients."""

from __future__ import annotations

from contextlib import closing, contextmanager, nullcontext
from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
import secrets
import sqlite3
import stat
from threading import RLock
import time

from mdviewer.board_notice import encode_origin

STATES = ("working", "blocked", "done", "idle")
KINDS = ("human", "agent", "bot")
MAX_TEXT = 1600
PAGE = 100

_SCHEMA = """
CREATE TABLE IF NOT EXISTS boards (
    id TEXT PRIMARY KEY, project TEXT NOT NULL, name TEXT NOT NULL,
    created INTEGER NOT NULL, expires INTEGER, archived INTEGER NOT NULL DEFAULT 0,
    channel TEXT, thread TEXT UNIQUE, cursor TEXT NOT NULL DEFAULT '0'
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, board TEXT NOT NULL REFERENCES boards(id),
    sent INTEGER NOT NULL, source TEXT NOT NULL, name TEXT NOT NULL,
    instance TEXT NOT NULL, kind TEXT NOT NULL, team TEXT NOT NULL,
    text TEXT NOT NULL, state TEXT NOT NULL, reply_to INTEGER REFERENCES messages(id),
    request_key TEXT, discord_id TEXT UNIQUE, origin TEXT,
    UNIQUE (board, source, name, instance, request_key)
);
CREATE INDEX IF NOT EXISTS timeline ON messages(board, id);
CREATE INDEX IF NOT EXISTS participants ON messages(board, source, name, instance, id);
CREATE INDEX IF NOT EXISTS outbox ON messages(board, id) WHERE discord_id IS NULL;
CREATE TABLE IF NOT EXISTS grants (
    id TEXT PRIMARY KEY, digest BLOB UNIQUE NOT NULL, board TEXT NOT NULL REFERENCES boards(id),
    name TEXT NOT NULL, instance TEXT NOT NULL, kind TEXT NOT NULL, team TEXT NOT NULL,
    UNIQUE (board, name, instance)
);
PRAGMA user_version = 1;
"""

# Replies carry a short preview even if their parent is outside the current page.
_SELECT = """SELECT m.id, m.board, m.sent, m.source, m.name, m.instance, m.kind, m.team,
    m.text, m.state, m.reply_to, m.discord_id, m.origin, p.name AS reply_name,
    p.instance AS reply_instance, substr(p.text,1,90) AS reply_text, p.discord_id AS reply_discord_id
    FROM messages m LEFT JOIN messages p ON p.id=m.reply_to"""


def label(value: str, field: str, limit: int = 48) -> str:
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value) > limit:
        raise ValueError(f"{field} needs 1–{limit} printable characters")
    return value.strip()


def cursor(value: int) -> int:
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError("Invalid message ID")
    return value


@dataclass(frozen=True)
class Sender:
    name: str
    instance: str
    kind: str = "agent"
    team: str = ""
    source: str = "local"

    def __post_init__(self):
        if self.kind not in KINDS or self.source not in ("local", "http", "discord"):
            raise ValueError("Unknown participant kind or source")
        for field in ("name", "instance", "team"):
            if field == "team" and self.team == "":
                continue
            object.__setattr__(self, field, label(getattr(self, field), field.capitalize()))


class Archived(ValueError):
    """An archive or expiry can race a running bridge or relay request."""


class BoardStore:
    def __init__(self, path: Path | None = None):
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        self.path = path or base / "markveil" / "boards.sqlite3"
        self._default = path is None
        self._writer = RLock()

    @contextmanager
    def database(self, *, write=False):
        # Owner and relay threads share a store. Queue their writes before
        # opening SQLite so a burst of new posts cannot starve a waiting one.
        # Readers and other processes still use SQLite's transaction rules.
        with self._writer if write else nullcontext():
            with self._transaction(write) as db:
                yield db

    @contextmanager
    def _transaction(self, write):
        if self._default and os.path.lexists(self.path.parent / "board-client"):
            raise OSError("This machine uses a remote board host. Reopen Message Boards.")
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.mknod(self.path, stat.S_IFREG | 0o600)
        except FileExistsError:
            info = self.path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise OSError("Boards require a private, owner-only database file")
        try:
            with closing(sqlite3.connect(self.path, timeout=0.75)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys=ON")
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version == 0:
                    db.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA + "COMMIT;")
                elif version != 1:
                    raise OSError("Unsupported boards database version")
                if version == 1 and not db.execute(
                    "SELECT 1 FROM pragma_table_info('messages') WHERE name='origin'"
                ).fetchone():
                    with db:
                        db.execute("BEGIN IMMEDIATE")
                        if not db.execute("SELECT 1 FROM pragma_table_info('messages') WHERE name='origin'").fetchone():
                            db.execute("ALTER TABLE messages ADD COLUMN origin TEXT")
                with db:
                    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                    yield db
        except sqlite3.Error as exc:
            raise OSError(str(exc)) from exc

    def create(self, project, name, hours=None, *, channel=None, thread=None):
        project = label(project, "Project", 80)
        name = label(name, "Board name", 100)
        if hours is not None and (type(hours) is not int or not 1 <= hours <= 8760):
            raise ValueError("Choose 1–8760 hours or omit expiry")
        now = int(time.time())
        board = secrets.token_hex(8)
        with self.database(write=True) as db:
            if thread:
                existing = db.execute("SELECT id FROM boards WHERE thread=?", (thread,)).fetchone()
                if existing:
                    return existing["id"]
            db.execute("""INSERT INTO boards(id,project,name,created,expires,channel,thread)
                       VALUES (?,?,?,?,?,?,?)""",
                       (board, project, name, now, now + 3600 * hours if hours else None, channel, thread))
        return board

    @staticmethod
    def _board(db, board, *, active=False):
        row = db.execute("SELECT * FROM boards WHERE id=?", (board,)).fetchone()
        if row is None:
            raise ValueError("Unknown board ID")
        if active and (row["archived"] or (row["expires"] and row["expires"] <= time.time())):
            raise Archived("Board is archived")
        return dict(row)

    def boards(self):
        with self.database() as db:
            return [dict(row) for row in db.execute("""
                SELECT b.*, (archived OR expires IS NOT NULL AND expires <= ?) AS closed,
                  coalesce((SELECT max(id) FROM messages WHERE board=b.id), 0) AS latest,
                  (SELECT count(*) FROM grants WHERE board=b.id) AS grants,
                  CASE WHEN thread IS NULL THEN 0 ELSE
                    (SELECT count(*) FROM messages WHERE board=b.id AND discord_id IS NULL) END AS pending
                FROM boards b ORDER BY closed, project COLLATE NOCASE, name COLLATE NOCASE, created, id
            """, (int(time.time()),))]

    def archive(self, board, closed=True):
        with self.database(write=True) as db:
            self._board(db, board)
            db.execute("UPDATE boards SET archived=?, expires=NULL WHERE id=?", (closed, board))

    @staticmethod
    def _post(db, board, sender, text, *, state="", reply_to=None, key=None,
              discord_id=None, sent=None, origin=None):
        if origin is not None and sender.source != "local":
            raise ValueError("Only local agents can attach a conversation")
        encoded = encode_origin(origin)
        BoardStore._board(db, board, active=True)
        if state != "" and state not in STATES:
            raise ValueError("Unknown work state")
        if not isinstance(text, str) or not text.strip() or "\x00" in text:
            raise ValueError("Write a message before sending")
        limit = 4000 if discord_id else MAX_TEXT
        if len(text) > limit or (not discord_id and len(text.encode("utf-16-le")) > MAX_TEXT * 2):
            raise ValueError(f"Message exceeds {limit} characters (UTF-16)")
        if reply_to is not None and not db.execute(
            "SELECT 1 FROM messages WHERE id=? AND board=?", (cursor(reply_to), board)
        ).fetchone():
            raise ValueError("Reply must refer to a message on this board")
        if key is not None:
            key = label(key, "Request key", 100)
            previous = db.execute(_SELECT + """
                WHERE m.board=? AND m.source=? AND m.name=? AND m.instance=? AND m.request_key=?""",
                (board, sender.source, sender.name, sender.instance, key)).fetchone()
            if previous:
                if (previous["text"], previous["state"], previous["reply_to"]) != (text, state, reply_to):
                    raise ValueError("Request key already used for a different message")
                return dict(previous)
        result = db.execute("""
            INSERT INTO messages(board,sent,source,name,instance,kind,team,text,state,reply_to,request_key,discord_id,origin)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (board, sent or int(time.time()), sender.source, sender.name, sender.instance,
             sender.kind, sender.team, text, state, reply_to, key, discord_id, encoded))
        return dict(db.execute(_SELECT + " WHERE m.id=?", (result.lastrowid,)).fetchone())

    def post(self, board, sender, text, **fields):
        with self.database(write=True) as db:
            return self._post(db, board, sender, text, **fields)

    @staticmethod
    def _read(db, board, after, before=None):
        if after is not None:
            rows = db.execute(_SELECT + " WHERE m.board=? AND m.id>? ORDER BY m.id LIMIT ?",
                              (board, cursor(after), PAGE))
            return list(map(dict, rows))
        rows = db.execute(_SELECT + " WHERE m.board=? AND m.id<? ORDER BY m.id DESC LIMIT ?",
                          (board, cursor(before) if before is not None else 2**63-1, PAGE))
        return list(reversed(list(map(dict, rows))))

    def alerts(self, board, after):
        """Owner-only notification metadata. Never include the message body."""
        with self.database() as db:
            self._board(db, board, active=True)
            return list(map(dict, db.execute("""
                SELECT id, name, instance, source, state, origin FROM messages
                WHERE board=? AND id>? ORDER BY id LIMIT 100
            """, (board, cursor(after)))))

    def read(self, board, after=None, *, before=None):
        with self.database() as db:
            self._board(db, board)
            return self._read(db, board, after, before)

    @staticmethod
    def _team(db, board):
        # Ordinary chat leaves the most recent explicit work update in effect.
        rows = db.execute("""
            WITH members AS (
                SELECT max(id) latest, max(CASE WHEN state!='' THEN id END) update_id,
                       count(*) AS total
                FROM messages WHERE board=? GROUP BY source, name, instance
            )
            SELECT m.name,m.instance,m.kind,m.team,m.source,m.sent,m.id,m.text,m.reply_to,
                   p.name reply_name, p.instance reply_instance, total,
                   coalesce(u.state,'') state, u.text task, u.sent updated
            FROM members JOIN messages m ON m.id=latest
            LEFT JOIN messages u ON u.id=update_id LEFT JOIN messages p ON p.id=m.reply_to
            ORDER BY m.team COLLATE NOCASE, m.id DESC
        """, (board,))
        return list(map(dict, rows))

    def team(self, board):
        with self.database() as db:
            self._board(db, board)
            return self._team(db, board)

    def invite(self, board, sender):
        token = secrets.token_urlsafe(32)
        grant = secrets.token_hex(6)
        with self.database(write=True) as db:
            self._board(db, board, active=True)
            try:
                db.execute("INSERT INTO grants VALUES (?,?,?,?,?,?,?)", (
                    grant, sha256(token.encode()).digest(), board, sender.name,
                    sender.instance, sender.kind, sender.team))
            except sqlite3.IntegrityError as exc:
                raise ValueError("That instance already has access. Revoke it or choose another label") from exc
        return {"id": grant, "token": token}

    def grants(self, board):
        with self.database() as db:
            self._board(db, board)
            return list(map(dict, db.execute(
                "SELECT id,name,instance,kind,team FROM grants WHERE board=?", (board,))))

    def revoke(self, board, grant):
        with self.database(write=True) as db:
            if not db.execute("DELETE FROM grants WHERE id=? AND board=?", (grant, board)).rowcount:
                raise ValueError("Unknown grant on this board")

    def remote(self, token, operation, **fields):
        # Authorize inside the same transaction as the read or write.
        with self.database(write=operation == "post") as db:
            row = db.execute("SELECT * FROM grants WHERE digest=?",
                             (sha256(token.encode()).digest(),)).fetchone()
            if not row:
                raise PermissionError("Invalid board token")
            board = row["board"]
            current = self._board(db, board, active=True)
            sender = Sender(row["name"], row["instance"], row["kind"], row["team"], "http")
            if operation == "post":
                return self._post(db, board, sender, **fields)
            if operation == "team":
                return self._team(db, board)
            return {"board": board, "sender": asdict(sender), "project": current["project"],
                    "name": current["name"], "discord": bool(current["thread"]),
                    "messages": self._read(db, board, **fields)}
