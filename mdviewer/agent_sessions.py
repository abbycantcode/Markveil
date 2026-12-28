"""On-demand, read-only adapters for local agent histories. Never scan a project."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from contextlib import closing, suppress
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

NAMES = {
    "agy": "Antigravity CLI",
    "antigravity": "Antigravity",
    "chatgpt": "ChatGPT",
    "claude": "Claude Code",
    "cline": "Cline",
    "codex": "Codex",
    "cursor": "Cursor",
    "devin": "Devin",
    "gemini": "Gemini",
    "grok": "Grok",
    "hermes": "Hermes",
    "kimi": "Kimi Code",
    "opencode": "OpenCode",
    "t3code": "T3 Code",
}
DAY = 86400
UUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
IDENTIFIER = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9._:%-]{0,511}")
_READ_LIMIT = 2 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class Session:
    id: str
    updated: float
    title: str = ""
    preview: str = ""
    cwd: str = ""
    desktop: bool = False

    def matches(self, query: str) -> bool:
        return query.casefold() in " ".join((self.id, self.title, self.preview, self.cwd)).casefold()


def locations() -> dict[str, Path]:
    home = Path.home()
    data = Path(os.getenv("XDG_DATA_HOME") or home / ".local/share")
    return {
        "agy": home / ".gemini/antigravity-cli",
        "antigravity": home / ".gemini/antigravity",
        "claude": Path(os.getenv("CLAUDE_CONFIG_DIR") or home / ".claude") / "projects",
        "cline": home / ".cline/data/db/sessions.db",
        "codex": Path(os.getenv("CODEX_HOME") or home / ".codex"),
        "cursor": home / ".cursor",
        "devin": data / "devin/cli/sessions.db",
        "gemini": home / ".gemini/tmp",
        "grok": home / ".grok/sessions",
        "hermes": Path(os.getenv("HERMES_HOME") or home / ".hermes") / "state.db",
        "kimi": home / ".kimi-code/sessions",
        "opencode": data / "opencode/opencode.db",
        "t3code": home / ".t3/userdata",
    }


def _text(value) -> str:
    if isinstance(value, list):
        value = " ".join(
            item.get("text", "") for item in value if isinstance(item, dict) and isinstance(item.get("text"), str)
        )
    if not isinstance(value, str):
        return ""
    return " ".join(value[:2048].replace("\x00", "").split())[:320].encode(errors="replace").decode()


def _time(value) -> float:
    try:
        if isinstance(value, str) and not value.isnumeric():
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        n = float(value)
        return n / 1000 if n > 10**11 else n
    except (ValueError, OverflowError, OSError, TypeError):
        return 0


def _json(raw):
    try:
        return json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        return None


def _files(root: Path, pattern: str):
    # Walk only fixed-depth provider layouts, without following links.
    part, _, rest = pattern.partition("/")
    for item in root.glob(part):
        if item.is_symlink():
            continue
        if rest and item.is_dir():
            yield from _files(item, rest)
        elif not rest and item.is_file():
            yield item


def _read(path: Path, size=_READ_LIMIT) -> bytes:
    if path.is_symlink() or not path.is_file():
        return b""
    with path.open("rb") as stream:
        return stream.read(size)


def _records(path: Path):
    if path.suffix == ".json":
        obj = _json(_read(path))
        if isinstance(obj, dict):
            yield obj
        return
    # Stop at the first useful prompt, even for multi-gigabyte rollouts.
    with path.open("rb") as stream:
        remaining = _READ_LIMIT
        while remaining > 0:
            line = stream.readline(remaining)
            if not line:
                break
            remaining -= len(line)
            obj = _json(line)
            if isinstance(obj, dict):
                yield obj


def _last_event(path: Path) -> float:
    """Prefer recorded activity to copy time for JSONL transcripts."""
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 65536))
        for line in reversed(stream.read(65536).splitlines()):
            obj = _json(line)
            if not isinstance(obj, dict):
                continue
            update = obj.get("$set", obj)
            if isinstance(update, dict):
                stamp = _time(update.get("lastUpdated") or update.get("timestamp") or update.get("created_at"))
                if stamp:
                    return stamp
    return 0


def _log(source, path, modified):
    uid, title, prompt, cwd = path.stem, "", "", ""
    if source in ("kimi", "grok", "opencode"):
        uid = ""
    elif source == "codex":
        uid = uid[-36:]
    elif source == "gemini":
        uid = ""
        cwd = _read(path.parents[1] / ".project_root", 4096).decode(errors="replace").strip()
    elif source in ("antigravity", "agy"):
        uid = path.parents[2].name
    if source == "cursor" and path.suffix == ".txt":
        if not UUID.fullmatch(uid):
            return
        raw = _read(path, 16384).decode(errors="replace")
        user = re.search(r"(?im)^user:\s*(?:<user_query>\s*)?(.+?)(?:</user_query>|$)", raw)
        return Session(uid, modified, preview=_text(user[1]) if user else "", desktop=True)
    for obj in _records(path):
        kind = obj.get("type")
        if source == "codex":
            payload = obj.get("payload")
            if not isinstance(payload, dict):
                continue
            if kind == "session_meta":
                uid, cwd = payload.get("id", uid), payload.get("cwd")
                if "subagent" in str(payload.get("source", "")):
                    return
            elif kind == "event_msg" and payload.get("type") == "user_message":
                prompt = _text(payload.get("message"))
            elif payload.get("role") == "user":
                prompt = _text(payload.get("content"))
        elif source in ("claude", "cursor"):
            msg = obj.get("message")
            cwd = obj.get("cwd") or cwd
            if obj.get("isSidechain"):
                return
            if (
                isinstance(msg, dict)
                and not obj.get("isMeta")
                and (kind == "user" or obj.get("role") == "user" or msg.get("role") == "user")
            ):
                prompt = (
                    _text(msg.get("content")).removeprefix("<user_query>").removesuffix("</user_query>").strip()
                )
        elif source == "gemini":
            uid = obj.get("sessionId", uid)
            if path.suffix == ".json":
                modified = _time(obj.get("lastUpdated")) or modified
            update = obj.get("$set", obj)
            if isinstance(update, dict):
                messages = update.get("messages", [update])
                if isinstance(messages, list):
                    for msg in messages:
                        if isinstance(msg, dict) and msg.get("type") == "user":
                            prompt = _text(msg.get("content"))
                            break
        elif source in ("agy", "antigravity") and kind == "USER_INPUT":
            prompt = _text(obj.get("content")).removeprefix("<USER_REQUEST>").split("</USER_REQUEST>")[0].strip()
        elif source == "opencode":
            activity = obj.get("time")
            if not isinstance(activity, dict) or activity.get("archived") or obj.get("parentID"):
                return
            uid, title, cwd = obj.get("id"), obj.get("title"), obj.get("directory")
            modified = _time(activity.get("updated")) or modified
        elif source == "grok":
            info = obj.get("info")
            if isinstance(info, dict):
                uid, cwd = info.get("id"), info.get("cwd")
                title = obj.get("generated_title")
                modified = _time(obj.get("updated_at")) or modified
        elif source == "kimi":
            if obj.get("archived"):
                return
            uid, cwd, title = obj.get("id"), obj.get("cwd"), obj.get("title")
            prompt = _text(obj.get("lastPrompt"))
            modified = _time(obj.get("updatedAt")) or modified
        if prompt.startswith(
            (
                "# AGENTS.md instructions",
                "<environment_context>",
                "<system-reminder>",
                "<permissions instructions>",
                "<local-command",
            )
        ):
            prompt = ""
        if prompt:
            break
    if source in ("codex", "claude", "cursor", "agy", "antigravity") and not UUID.fullmatch(str(uid)):
        return
    if path.suffix == ".jsonl":
        modified = _last_event(path) or modified
    if uid:
        return Session(uid, modified, title, prompt, cwd, source == "cursor")


def _column(db, table, name, default="NULL"):
    if any(row[1] == name for row in db.execute(f"PRAGMA table_info({table})")):
        return name
    return default


def _rows(db, source, since, excluded):
    # Each query returns ID, activity, title, preview, directory and optionally desktop.
    if source == "codex":
        prompt = _column(db, "threads", "first_user_message")
        preview = _column(db, "threads", "preview")
        origin = _column(db, "threads", "originator")
        agent = _column(db, "threads", "source", "''")
        archived = _column(db, "threads", "archived", "0")
        excluded.update(
            row[0] for row in db.execute(f"SELECT id FROM threads WHERE {archived} OR {agent} LIKE '%subagent%'")
        )
        yield from db.execute(
            f"""SELECT id, updated_at, title,
            substr(coalesce(nullif({prompt},''),{preview}),1,1024), cwd, {origin}='Codex Desktop'
            FROM threads WHERE NOT {archived} AND {agent} NOT LIKE '%subagent%' AND updated_at >= ?""",
            (since,),
        )
    elif source == "hermes":
        activity = _column(db, "sessions", "last_activity_at")
        cwd = _column(db, "sessions", "cwd")
        hidden = _column(db, "sessions", "hidden", "0")
        archived = _column(db, "sessions", "archived", "0")
        yield from db.execute(
            f"""SELECT id, coalesce({activity},ended_at,started_at), title,
            (SELECT substr(content,1,512) FROM messages WHERE session_id=sessions.id
             AND role='user' ORDER BY timestamp LIMIT 1), {cwd}
            FROM sessions WHERE NOT {hidden} AND NOT {archived}
            AND coalesce({activity},ended_at,started_at) >= ?""",
            (since,),
        )
    elif source == "opencode":
        yield from db.execute(
            """SELECT id,time_updated,title,
            (SELECT substr(json_extract(part.data,'$.text'),1,512) FROM part
             JOIN message ON message.id=part.message_id WHERE part.session_id=session.id
             AND json_valid(message.data) AND json_extract(message.data,'$.role')='user'
             AND json_valid(part.data) AND json_extract(part.data,'$.type')='text'
             ORDER BY part.time_created LIMIT 1),directory
            FROM session WHERE time_archived IS NULL AND parent_id IS NULL AND time_updated>=?""",
            (since * 1000,),
        )
    elif source == "cline":
        yield from db.execute("""SELECT session_id,updated_at,'',substr(prompt,1,512),cwd
            FROM sessions WHERE NOT is_subagent""")
    elif source == "devin":
        yield from db.execute(
            """SELECT id,last_activity_at,title,
            (SELECT substr(content,1,512) FROM prompt_history WHERE session_id=sessions.id
             AND NOT is_shell ORDER BY timestamp LIMIT 1),working_directory
            FROM sessions WHERE NOT hidden AND last_activity_at>=?""",
            (since,),
        )
    elif source in ("antigravity", "agy"):
        parent = _column(db, "conversation_summaries", "parent_conversation_id")
        origin = _column(db, "conversation_summaries", "source", "''")
        excluded.update(
            row[0]
            for row in db.execute(
                f"SELECT conversation_id FROM conversation_summaries WHERE coalesce({parent},'')!=''"
            )
        )
        for uid, stamp, title, body, uris, client in db.execute(f"""SELECT conversation_id,
                last_modified_time,title,preview,workspace_uris,{origin} FROM conversation_summaries
                WHERE coalesce({parent},'')=''"""):
            if source == "antigravity" and client == "CORTEX_TRAJECTORY_SOURCE_CLI":
                excluded.add(uid)
                continue
            paths = _json(uris or "[]")
            cwd = (
                unquote(paths[0][7:])
                if isinstance(paths, list) and paths and str(paths[0]).startswith("file:///")
                else ""
            )
            yield uid, stamp, title, _text(body).removeprefix("<USER_REQUEST>").split("</USER_REQUEST>")[0], cwd
    elif source == "t3code":
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for prefix, messages, body, cwd in (
            (
                "orchestration_v2_projection_",
                "messages",
                "json_extract(m.payload_json,'$.text')",
                "json_extract(t.payload_json,'$.worktreePath')",
            ),
            ("projection_", "thread_messages", "m.text", "t.worktree_path"),
        ):
            if prefix + "threads" in tables:
                yield from db.execute(
                    f"""SELECT t.thread_id,t.updated_at,t.title,
                    (SELECT substr({body},1,512) FROM {prefix}{messages} m
                     WHERE m.thread_id=t.thread_id AND m.role='user' ORDER BY m.created_at LIMIT 1),{cwd}
                    FROM {prefix}threads t WHERE t.deleted_at IS NULL AND t.archived_at IS NULL
                    AND t.updated_at>=?""",
                    (datetime.fromtimestamp(since, tz=timezone.utc).isoformat(),),
                )
    elif source == "cursor":
        raw = db.execute("SELECT value FROM meta WHERE key='0'").fetchone()
        if raw:
            meta = _json(bytes.fromhex(raw[0]))
            if isinstance(meta, dict):
                yield meta.get("agentId"), meta.get("createdAt"), meta.get("name"), "", ""


_LOGS = {
    "codex": "sessions/*/*/*/*.jsonl",
    "claude": "*/*.jsonl",
    "gemini": "*/chats/session-*.json*",
    "cursor": "projects/*/agent-transcripts/*/*.jsonl",
    "opencode": "storage/session/*/*.json",
    "grok": "*/*/summary.json",
    "kimi": "*/*/state.json",
    "agy": "brain/*/.system_generated/logs/transcript.jsonl",
    "antigravity": "brain/*/.system_generated/logs/transcript.jsonl",
}
_DATABASES = {
    "codex": "state_[0-9]*.sqlite",
    "cursor": "chats/*/*/store.db",
    "t3code": "state*.sqlite",
    "antigravity": "conversation_summaries.db",
    "agy": "conversation_summaries.db",
}


def _logs(source, root):
    if source == "cursor":
        for suffix in ("*.jsonl", "*.txt"):
            yield from _files(root, f"projects/*/agent-transcripts/{suffix}")
    if source == "opencode":
        if root.is_file():  # Migration leaves old copies behind.
            return
        root = root.parent
    yield from _files(root, _LOGS[source])


def _chatgpt(path, since):
    if path.stat().st_size > 128 * 1024 * 1024:
        raise ValueError("Export exceeds 128 MiB")
    records = _json(_read(path, 128 * 1024 * 1024))
    if not isinstance(records, list):
        raise ValueError("Choose a conversations JSON export")
    for item in records:
        if not isinstance(item, dict):
            continue
        updated = _time(item.get("update_time") or item.get("create_time"))
        if updated < since or item.get("is_archived"):
            continue
        prompt = ""
        mapping = item.get("mapping")
        if isinstance(mapping, dict):
            for node in mapping.values():
                msg = node.get("message") if isinstance(node, dict) else None
                if not isinstance(msg, dict):
                    continue
                author, content = msg.get("author"), msg.get("content")
                if isinstance(author, dict) and author.get("role") == "user" and isinstance(content, dict):
                    parts = content.get("parts")
                    if isinstance(parts, list):
                        prompt = next((_text(p) for p in parts if isinstance(p, str)), "")
                        if prompt:
                            break
        yield Session(item.get("conversation_id") or item.get("id"), updated, item.get("title"), prompt)


def recent_sessions(source: str, *, export: Path | None = None, now: float | None = None) -> list[Session]:
    """Merge indexes and bounded transcript previews, newest activity first."""
    now = time.time() if now is None else now
    since = now - 30 * DAY
    found: dict[str, Session] = {}

    def add(entry):
        if not entry or not isinstance(entry.id, str) or not IDENTIFIER.fullmatch(entry.id):
            return
        if not since <= entry.updated <= now:
            return
        cwd = (
            entry.cwd
            if isinstance(entry.cwd, str) and entry.cwd.startswith("/") and entry.cwd.isprintable()
            else ""
        )
        old = found.get(entry.id)
        title = (old and old.title) or _text(entry.title)
        body = (old and old.preview) or _text(entry.preview)
        updated = max(entry.updated, old.updated) if old else entry.updated
        found[entry.id] = Session(
            entry.id,
            updated,
            title,
            body if body != title else "",
            (old and old.cwd) or cwd,
            old.desktop if old else bool(entry.desktop),
        )

    if source == "chatgpt":
        if export:
            for entry in _chatgpt(export, since):
                add(entry)
    else:
        root = locations()[source]
        if not root.is_absolute() or root.is_symlink():
            return []
        databases = (
            _files(root, _DATABASES[source])
            if source in _DATABASES
            else ([root] if source in ("hermes", "devin", "cline", "opencode") else [])
        )
        error = None
        excluded = set()
        for path in databases:
            if not path.is_file():
                continue
            try:
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.25)) as db:
                    db.execute("PRAGMA trusted_schema=OFF")
                    for uid, stamp, title, body, cwd, *desktop in _rows(db, source, since, excluded):
                        updated = path.stat().st_mtime if source == "cursor" else _time(stamp)
                        add(Session(uid, updated, title, body, cwd, bool(desktop and desktop[0])))
            except (sqlite3.Error, OSError, ValueError, TypeError) as exc:
                error = exc
        if source in _LOGS:
            for path in _logs(source, root):
                try:
                    modified = path.stat().st_mtime
                    if modified < since:
                        continue
                    if source in ("agy", "antigravity"):
                        uid = path.parents[2].name
                        if uid in excluded or (uid in found and found[uid].preview):
                            continue
                    if source == "codex":
                        uid = path.stem[-36:]
                        if uid in excluded:
                            continue
                    entry = _log(source, path, modified)
                    if entry and entry.id not in excluded:
                        add(entry)
                except (OSError, ValueError, TypeError):
                    continue
        # Renames are append-only. An index row alone may refer to a deleted chat.
        if source == "codex" and found:
            with suppress(OSError):
                for index in _files(root, "session_index.jsonl"):
                    for record in _records(index):
                        uid = record.get("id")
                        title = _text(record.get("thread_name"))
                        if isinstance(uid, str) and uid in found and title:
                            found[uid] = replace(found[uid], title=title)
        if error and not found:
            raise error
    return sorted(found.values(), key=lambda row: (-row.updated, row.id))
