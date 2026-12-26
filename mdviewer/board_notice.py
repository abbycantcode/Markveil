"""Small, validated conversation descriptors. Links never carry commands or paths."""
import json
import re
from hashlib import sha256

UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
PORT = 18769


def encode_origin(value):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"machine", "project", "chat", "session", "client"}:
        raise ValueError("Invalid notification origin")
    for key, limit in dict(machine=63, project=64, chat=108, session=128, client=12).items():
        text = value[key]
        if not isinstance(text, str) or len(text) > limit or not text.isprintable():
            raise ValueError("Invalid notification field")
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def origin(row):
    if row["source"] != "local" or "origin" not in row.keys() or not row["origin"]:
        return None
    return json.loads(row["origin"])


def destination(agent, info):
    if info and agent == "Hermes":
        if info["client"] not in ("", "gateway") or not re.fullmatch(r"local-[0-9a-f]{64}", info["session"]):
            return None
    elif (not info or agent not in ("Codex", "Antigravity")
            or info["client"] not in ("desktop", "cli") or not UUID.fullmatch(info["session"])):
        return None
    return sha256(json.dumps([agent, info["machine"], info["client"], info["session"]]).encode()).hexdigest()


def link(agent, info):
    token = destination(agent, info)
    return f"http://127.0.0.1:{PORT}/chat/{token}" if token else None


def subject(state):
    return {"blocked": "Question", "done": "Work summary"}.get(state, "Update")
