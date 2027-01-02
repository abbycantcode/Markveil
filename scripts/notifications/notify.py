"""Queue final replies and questions locally. Only the timer contacts Markveil."""

from contextlib import closing
from urllib.parse import unquote, urlsplit
import sqlite3
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import uuid


ROOT = Path.home() / ".local/share/markveil/notifications"


SENSITIVE = re.compile(r"(?i)BEGIN .*PRIVATE KEY|bearer\s+|(?:password|api[_-]?key|token|secret)\s*[:=]|(?:sk-|ghp_|github_pat_|xoxb-)\S{10,}")


def clean(value, limit):
    return " ".join("".join(c if c.isprintable() else " " for c in str(value or "")).split())[:limit]


def source_info(agent, session, event):
    project = Path(event.get("cwd") or "").name
    title = event.get("chat_title", "")
    client = ""
    home = Path.home()
    if agent == "Hermes" and re.fullmatch(r"local-[0-9a-f]{64}", session):
        client = "gateway"
        project = ""
        try:
            with closing(sqlite3.connect((home / ".hermes/state.db").as_uri() + "?mode=ro",
                                         uri=True, timeout=.3)) as db:
                row = db.execute("SELECT cwd FROM sessions WHERE id=?", (session,)).fetchone()
                if row and row[0]:
                    project = Path(row[0]).name
        except sqlite3.Error:
            pass
    if session and agent in ("Codex", "Antigravity"):
        client = "cli"
        if agent == "Codex":
            try:
                with (home / ".codex/session_index.jsonl").open() as stream:
                    for line in stream:
                        if session in line:
                            record = json.loads(line)
                            if record.get("id") == session:
                                title = record.get("thread_name")
            except (OSError, ValueError):
                pass
            try:
                with closing(sqlite3.connect((home / ".codex/state_5.sqlite").as_uri() + "?mode=ro",
                                             uri=True, timeout=.3)) as db:
                    row = db.execute("SELECT cwd, originator FROM threads WHERE id=?", (session,)).fetchone()
                    if row:
                        cwd, originator = row
                        project = "No project" if "/Documents/Codex/" in cwd else Path(cwd).name
                        if originator == "Codex Desktop":
                            client = "desktop"
            except sqlite3.Error:
                pass
        else:
            for folder in ("antigravity", "antigravity-cli"):
                db_path = home / ".gemini" / folder / "conversation_summaries.db"
                try:
                    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=.3)) as db:
                        row = db.execute("SELECT title,workspace_uris FROM conversation_summaries "
                                         "WHERE conversation_id=?", (session,)).fetchone()
                    if row:
                        client = "desktop" if folder == "antigravity" else "cli"
                        title = row[0]
                        paths = json.loads(row[1] or "[]")
                        if paths:
                            project = Path(unquote(urlsplit(paths[0]).path)).name
                        elif folder == "antigravity":
                            project = "No project"
                        break
                except (sqlite3.Error, ValueError, TypeError):
                    continue
    title = clean(title, 108)
    if not title or SENSITIVE.search(title) or title.startswith(("<", "{", "[")):
        title = "Chat " + (session[-8:] or "unavailable")
    project = clean(project, 64)
    return dict(machine=clean(socket.gethostname(), 63), session=clean(session, 128),
                project=project if project and not SENSITIVE.search(project) else "No project",
                chat=title, client=client)


def notice(agent, event):
    kind = event.get("hook_event_name") or event.get("type")
    if agent == "Claude" and "DEVIN_PROJECT_DIR" in os.environ:
        agent = "Devin"
        event = dict(event, cwd=os.environ["DEVIN_PROJECT_DIR"], turn_id=event.get("prompt_id"))
    # Grok loads Claude settings and supplies both naming conventions.
    if agent == "Claude" and "hookEventName" in event and "hook_event_name" in event:
        agent = "Grok"
        if kind == "Stop" and event.get("reason") != "end_turn":
            return
    if agent == "Cursor":
        if kind != "afterAgentResponse":
            return
        event = dict(last_assistant_message=event.get("text"), session_id=event.get("conversation_id"),
                     turn_id=event.get("generation_id"))
        kind = "answer"
    if kind in ("Stop", "agent-turn-complete", "answer"):
        text = event.get("last_assistant_message") or event.get("last-assistant-message")
    elif kind == "PreToolUse" and event.get("tool_name") == "AskUserQuestion":
        text = "\n".join(q["question"] for q in event["tool_input"]["questions"])
    elif kind == "question":
        text = event["question"]
    elif kind == "Notification" and event.get("notification_type") == "permission_prompt":
        text = "Approval requested. Open the session to review."
    else:
        return
    if not isinstance(text, str) or not text.strip():
        return
    text = text.replace("\0", "").strip()
    if SENSITIVE.search(text):
        text = "Potential sensitive content withheld. Open the session."
    session = event.get("session_id") or event.get("thread-id") or ""
    turn = event.get("turn_id") or event.get("turn-id") or event.get("tool_use_id")
    blocked = kind in ("PreToolUse", "question", "Notification") or text.endswith("?")
    if len(text) > 600:
        text = text[:450] + " … " + text[-145:]
    identity = ["origin-v1", agent, session, turn or uuid.uuid4().hex, kind, text]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    short_id = re.sub(r"[^a-zA-Z0-9_-]", "", session)[:8]
    instance = socket.gethostname()[:32] + ("-" + short_id if short_id else "")
    return dict(name=agent, instance=instance, state="blocked" if blocked else "done",
                text=text, key=key, origin=source_info(agent, session, event))


def enqueue(root, item):
    if not item or (root / "paused").exists():
        return
    queue = root / "queue"
    queue.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w", dir=queue, delete=False) as out:
        json.dump(item, out)
    os.replace(out.name, queue / f"{time.time_ns()}-{item['key']}.json")


def flush(root):
    if (root / "paused").exists():
        return
    config = json.loads((root / "config.json").read_text())
    for path in sorted((root / "queue").glob("*.json")):
        item = json.loads(path.read_text())
        command = [*config["command"], "post", config["board"], "-"]
        for field in ("name", "instance", "state", "key"):
            command.extend(["--" + field, item[field]])
        body = item["text"]
        if item.get("origin"):
            command.append("--notification")
            body = json.dumps(dict(text=body, origin=item["origin"]), ensure_ascii=False)
        result = subprocess.run(command, input=body, text=True, timeout=15,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if result.returncode:
            raise SystemExit("Notification delivery failed. Retained for retry.")
        # Record delivery IDs only, never the returned message body.
        if result.stdout:
            print("Posted", item["name"], item["state"], json.loads(result.stdout)["id"])
        path.unlink()


def _pending_tasks(lines):
    # A background command leaves a RUNNING record even after it finishes.
    # Its result arrives later as a system message from that task ID.
    completed = set()
    for line in reversed(lines):
        try:
            step = json.loads(line)
        except ValueError:
            continue  # The bounded read can start in the middle of a record.
        if not isinstance(step, dict):
            continue
        kind = step.get("type")
        if kind == "USER_INPUT":
            break
        content = step.get("content")
        header = content[:512] if isinstance(content, str) else ""
        if kind == "SYSTEM_MESSAGE":
            sender = re.search(r"\bsender=(\S+)", header)
            if sender:
                completed.add(sender[1])
        elif kind == "GENERIC" and step.get("status") == "DONE":
            cancelled = re.search(r'(?m)^Task "(\S+)" cancelled\.', header)
            if cancelled:
                completed.add(cancelled[1])
        elif kind == "GENERIC" and step.get("status") == "RUNNING":
            task = re.search(r"\btask id: (\S+)", header)
            if not task or task[1] not in completed:
                return True
    return False


def _subagent_work(app, session):
    # Only the parent reports completion, after its workers have stopped.
    path = app / "conversation_summaries.db"
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=.3)) as db:
            # Some clients record parentage without the worker status columns.
            if db.execute("SELECT 1 FROM conversation_summaries WHERE conversation_id=? "
                          "AND coalesce(parent_conversation_id,'')!=''", (session,)).fetchone():
                return True
            return db.execute("""
                SELECT 1 FROM conversation_summaries
                WHERE parent_conversation_id=? AND killed=0
                  AND (not_fully_idle=1 OR status NOT IN ('', 'CASCADE_RUN_STATUS_IDLE'))
                LIMIT 1
            """, (session,)).fetchone() is not None
    except sqlite3.Error:
        return False  # Older clients may only provide the transcript.


def antigravity_answer(event):
    """Only accept a completed final response in the current conversation."""
    if event.get("terminationReason") != "NO_TOOL_CALL":
        return
    session = event.get("conversationId", "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", session):
        return
    path = Path(event["transcriptPath"]).expanduser().resolve()
    if path.name not in ("transcript.jsonl", "transcript_full.jsonl"):
        return
    for folder in ("antigravity", "antigravity-cli"):
        app = Path.home() / ".gemini" / folder
        if path.parent == app / "brain" / session / ".system_generated/logs":
            break
    else:
        return
    # Read only a bounded tail. Never fall back to a previous turn.
    with path.open("rb") as stream:
        stream.seek(max(0, stream.seek(0, 2) - 262144))
        lines = stream.read().splitlines()
    if not lines:
        return
    try:
        last = json.loads(lines[-1])
    except (ValueError, UnicodeError):
        return
    if (last.get("type") == "PLANNER_RESPONSE" and last.get("status") == "DONE"
            and not last.get("tool_calls") and not _pending_tasks(lines[:-1])
            and not _subagent_work(app, session)):
        return notice("Antigravity", dict(type="answer", last_assistant_message=last.get("content"),
                      session_id=session, turn_id=str(last["step_index"]), cwd=event.get("cwd")))


def handle(root, agent, event):
    if (root / "paused").exists():
        return
    if agent == "Codex" and event.get("type") == "question" and not event.get("session_id"):
        event = dict(event, session_id=os.environ.get("CODEX_THREAD_ID"), cwd=os.getcwd())
    if agent in ("Antigravity", "Codex"):
        uid = event.get("conversationId") or event.get("thread-id") or event.get("session_id") or ""
        cwd = event.get("cwd")
        if (isinstance(cwd, str) and Path(cwd).is_absolute()
                and re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", uid)):
            projects = root / "projects"
            projects.mkdir(mode=0o700, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", dir=projects, delete=False) as out:
                out.write(cwd)
            os.replace(out.name, projects / uid)
            if agent == "Codex" and os.environ.get("TMUX_PANE"):
                # Pin the actual ancestor, never a pane supplied by the event.
                pid = os.getppid()
                try:
                    while pid > 1:
                        proc = Path("/proc", str(pid))
                        fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
                        if (proc / "comm").read_text().strip() == "codex":
                            with tempfile.NamedTemporaryFile(mode="w", dir=projects, delete=False) as out:
                                json.dump([pid, fields[19]], out)
                            os.replace(out.name, projects / (uid + ".pid"))
                            break
                        pid = int(fields[1])
                except OSError:
                    pass
    if agent == "Antigravity" and event.get("hookEventName") == "Stop":
        enqueue(root, antigravity_answer(event))
        print('{"decision":"stop"}')
        return
    if agent != "Cursor":
        enqueue(root, notice(agent, event))
        return
    # Cursor can emit multiple visible responses before a turn ends.
    generation = event.get("generation_id")
    if not generation:
        return
    key = hashlib.sha256(generation.encode()).hexdigest()
    path = root / ("cursor-" + key)
    kind = event.get("hook_event_name")
    if kind == "afterAgentResponse":
        item = notice(agent, event)
        if item:
            with tempfile.NamedTemporaryFile(mode="w", dir=root, delete=False) as out:
                json.dump(item, out)
            os.replace(out.name, path)
    elif kind == "stop" and path.exists():
        if event.get("status") == "completed":
            enqueue(root, json.loads(path.read_text()))
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    if sys.argv[1] == "--flush":
        flush(ROOT)
    elif not (ROOT / "paused").exists():
        event = json.loads(sys.argv[2]) if len(sys.argv) > 2 else json.load(sys.stdin)
        handle(ROOT, sys.argv[1], event)
