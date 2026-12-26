"""Observe new native question events only. Completion stays with the app hooks."""
import json
from pathlib import Path
import time

if __package__:
    from .notify import ROOT, enqueue, notice
else:
    from notify import ROOT, enqueue, notice


def format_questions(questions):
    lines = []
    for question in questions:
        title = question.get("question") or question.get("title")
        if not isinstance(title, str) or not title.strip():
            continue
        options = [o.get("label") if isinstance(o, dict) else o
                   for o in question.get("options", [])]
        labels = [o for o in options if isinstance(o, str) and o]
        lines.append(title + ("\n" + " / ".join(labels) if labels else ""))
    return "\n".join(lines)


def question_event(agent, session, line):
    if agent == "Codex":
        if b'request_user_input' not in line:
            return
        record = json.loads(line)
        call = record["payload"]
        if (record["type"] != "response_item" or call.get("type") != "function_call"
                or call["name"] not in ("request_user_input", "request_user_input_async")):
            return
        questions = json.loads(call["arguments"])["questions"]
        event_id = call["call_id"]
    else:
        if b'ask_question' not in line:
            return
        record = json.loads(line)
        if record["type"] != "PLANNER_RESPONSE":
            return
        questions = []
        for call in record.get("tool_calls", []):
            if call.get("name") == "ask_question":
                fields = call["args"]["questions"]
                questions.extend(json.loads(fields) if isinstance(fields, str) else fields)
        event_id = str(record["step_index"])
    return notice(agent, dict(type="question", session_id=session, turn_id=event_id,
                              question=format_questions(questions)))


def files(home):
    for path in (home / ".codex/sessions").glob("*/*/*/rollout-*.jsonl"):
        yield "Codex", path
    for app in ("antigravity", "antigravity-cli"):
        for path in (home / ".gemini" / app / "brain").glob("*/.system_generated/logs/transcript.jsonl"):
            yield "Antigravity", path


def scan(home, root, offsets, initial=False):
    current = {}
    for agent, path in files(home):
        try:
            info = path.stat()
            key = (path, info.st_ino)
            offset = offsets.get(key, info.st_size if initial else 0)
            if offset > info.st_size:
                offset = info.st_size
            current[key] = offset
            if offset == info.st_size:
                continue
            with path.open("rb") as stream:
                if agent == "Codex":
                    header = json.loads(stream.readline())
                    if header["payload"].get("originator") not in ("Codex Desktop", "codex_cli_rs"):
                        current[key] = info.st_size
                        continue
                    session = header["payload"]["id"]
                else:
                    session = path.parents[2].name
                stream.seek(offset)
                for line in iter(stream.readline, b""):
                    if not line.endswith(b"\n"):
                        break
                    try:
                        item = question_event(agent, session, line)
                        if item:
                            enqueue(root, item)
                    except (ValueError, KeyError, TypeError, AttributeError):
                        pass
                    current[key] = stream.tell()
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return current


if __name__ == "__main__":
    home = Path.home()
    offsets = scan(home, ROOT, {}, initial=True)
    while True:
        time.sleep(2)
        offsets = scan(home, ROOT, offsets)
