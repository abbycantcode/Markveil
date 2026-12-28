"""Synthetic histories only. No agent or terminal is started."""

import json
import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from mdviewer.agent_sessions import DAY, NAMES, Session, locations, recent_sessions
from mdviewer import session_resume

NOW = 1800000000
UID = "01234567-1234-4567-89ab-0123456789ab"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for var in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "HERMES_HOME"):
        monkeypatch.delenv(var, raising=False)


def log(path, *rows, age=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row) for row in rows))
    stamp = NOW - age * DAY
    os.utime(path, (stamp, stamp))
    return path


def database(path, schema):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript(schema)
    db.close()
    return path


def test_empty_sources_do_not_create_files():
    assert set(locations()) == set(NAMES) - {"chatgpt"}
    for name, root in locations().items():
        assert recent_sessions(name) == []
        assert not root.exists()


def test_codex_merge_dated_and_indexed_threads(tmp_path, monkeypatch):
    root = tmp_path / "codex #1"
    monkeypatch.setenv("CODEX_HOME", str(root))
    db = database(
        root / "state_5.sqlite",
        f"""
        CREATE TABLE threads(id, updated_at, title, cwd, archived, source, first_user_message, originator);
        INSERT INTO threads VALUES ('{UID}',{NOW - 100},'Test plan','/demo',0,'cli','','Codex Desktop'),
          ('old',{NOW - 31 * DAY},'Old','',0,'cli','',''),
          ('hidden',{NOW},'Archived','',1,'cli','',''),
          ('agent',{NOW},'Nested','',0,'subagent','',''),
          ('--flag',{NOW},'Invalid','',0,'cli','','');
    """,
    )
    folder = root / "sessions/2020/01/01"
    path = log(
        folder / f"rollout-{UID}.jsonl",
        {
            "type": "response_item",
            "payload": {
                "role": "user",
                "content": [{"type": "input_text", "text": "# AGENTS.md instructions for /demo"}],
            },
        },
        {"type": "event_msg", "payload": {"type": "user_message", "message": "Fix\nthe test"}},
    )
    with path.open("a") as stream:
        stream.write("\n{partial")
    os.utime(path, (NOW, NOW))
    other = UID.replace("0123", "ffff")
    log(folder / f"rollout-{other}.jsonl", {"type": "session_meta", "payload": {"cwd": "/tmp"}}, age=2)
    (folder / f"rollout-{UID.upper()}.jsonl").symlink_to(path)
    (root / "sessions/linked").symlink_to(folder.parents[1])
    before = db.read_bytes()
    result = recent_sessions("codex", now=NOW)
    assert db.read_bytes() == before
    assert result == [
        Session(UID, NOW, "Test plan", "Fix the test", "/demo", True),
        Session(other, NOW - 2 * DAY, cwd="/tmp"),
    ]
    assert all(result[0].matches(q) for q in ("DEMO", "teST", "Fix", UID[-6:]))


@pytest.mark.parametrize(
    "source,path,content",
    [
        ("claude", f"project/{UID}.jsonl", {"type": "user", "message": {"content": [{"text": "Ask"}]}}),
        (
            "gemini",
            "demo/chats/session-1.json",
            {"sessionId": UID, "messages": [{"type": "user", "content": "Ask"}]},
        ),
        (
            "cursor",
            f"projects/demo/agent-transcripts/{UID}/{UID}.jsonl",
            {"role": "user", "message": {"content": [{"text": "<user_query>Ask</user_query>"}]}},
        ),
        (
            "agy",
            f"brain/{UID}/.system_generated/logs/transcript.jsonl",
            {"type": "USER_INPUT", "content": "<USER_REQUEST>Ask</USER_REQUEST>ignored"},
        ),
        ("kimi", "demo/s1/state.json", {"id": UID, "lastPrompt": "Ask"}),
        ("grok", "demo/s1/summary.json", {"info": {"id": UID}, "generated_title": "Ask"}),
    ],
)
def test_file_adapters(source, path, content):
    log(locations()[source] / path, content)
    (row,) = recent_sessions(source, now=NOW)
    assert row.id == UID and (row.preview or row.title) == "Ask"


def test_sqlite_adapters():
    roots = locations()
    database(
        roots["hermes"],
        f"""
        CREATE TABLE sessions(id,started_at,ended_at,title);
        CREATE TABLE messages(session_id,role,content,timestamp);
        INSERT INTO sessions VALUES ('h1',{NOW},NULL,NULL);
        INSERT INTO messages VALUES ('h1','tool','Ignore',0),('h1','user','Ask',1);
    """,
    )
    database(
        roots["cline"],
        f"""
        CREATE TABLE sessions(session_id,updated_at,prompt,cwd,is_subagent);
        INSERT INTO sessions VALUES ('c1',{NOW},'Ask','/demo',0);
    """,
    )
    database(
        roots["opencode"],
        f"""
        CREATE TABLE session(id,time_updated,title,directory,time_archived,parent_id);
        CREATE TABLE message(id,data);
        CREATE TABLE part(session_id,message_id,data,time_created);
        INSERT INTO session VALUES ('ses_1',{NOW * 1000},'Title','/demo',NULL,NULL);
        INSERT INTO message VALUES ('m1','{{"role":"user"}}');
        INSERT INTO part VALUES ('ses_1','m1','{{"type":"text","text":"Ask"}}',0);
    """,
    )
    database(
        roots["devin"],
        f"""
        CREATE TABLE sessions(id,last_activity_at,title,working_directory,hidden);
        CREATE TABLE prompt_history(session_id,content,is_shell,timestamp);
        INSERT INTO sessions VALUES ('d1',{NOW},'Title','/demo',0);
        INSERT INTO prompt_history VALUES ('d1','Ask',0,1);
    """,
    )
    database(
        roots["t3code"] / "statev2.sqlite",
        """
        CREATE TABLE orchestration_v2_projection_threads(thread_id,updated_at,title,payload_json,deleted_at,archived_at);
        CREATE TABLE orchestration_v2_projection_messages(thread_id,role,payload_json,created_at);
        INSERT INTO orchestration_v2_projection_threads VALUES ('thread:1','2027-01-15T08:00:00Z','Title','{}',NULL,NULL);
        INSERT INTO orchestration_v2_projection_messages VALUES ('thread:1','user','{"text":"Ask"}',1);
    """,
    )
    for source in ("hermes", "cline", "opencode", "devin", "t3code"):
        (entry,) = recent_sessions(source, now=NOW)
        assert entry.preview == "Ask"


def test_antigravity_excludes_child_transcripts():
    root = locations()["antigravity"]
    database(
        root / "conversation_summaries.db",
        f"""
        CREATE TABLE conversation_summaries(conversation_id,last_modified_time,title,preview,workspace_uris,parent_conversation_id);
        INSERT INTO conversation_summaries VALUES ('{UID}',{NOW},'Child','','[]','parent'),
          ('parent',{NOW},'Main','Ask','["file:///tmp/a%20b"]','');
    """,
    )
    log(root / f"brain/{UID}/.system_generated/logs/transcript.jsonl", {"type": "USER_INPUT", "content": "Nested"})
    assert recent_sessions("antigravity", now=NOW) == [Session("parent", NOW, "Main", "Ask", "/tmp/a b")]


def test_export_and_web_destinations(tmp_path, monkeypatch):
    export = log(
        tmp_path / "conversations.json",
        [
            {
                "conversation_id": UID,
                "update_time": NOW,
                "mapping": {"node": {"message": {"author": {"role": "user"}, "content": {"parts": ["Ask"]}}}},
            }
        ],
    )
    assert recent_sessions("chatgpt") == []
    (row,) = recent_sessions("chatgpt", export=export, now=NOW)
    assert row.preview == "Ask"
    opened = []
    monkeypatch.setattr(session_resume.subprocess, "run", lambda args, **kw: opened.append(args))
    session_resume.resume("chatgpt", row)
    root = locations()["t3code"]
    log(root / "server-runtime.json", {"port": 3001, "origin": "https://example.com"})
    (root / "environment-id").write_text("env-1")
    session_resume.resume("t3code", Session("thread:1", NOW))
    assert opened == [
        ["xdg-open", f"https://chatgpt.com/c/{UID}"],
        ["xdg-open", "http://127.0.0.1:3001/threads/env-1/thread%3A1"],
    ]


def test_resume_uses_argument_vector_and_validates_id(tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr(session_resume.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr(
        session_resume, "resolve_agent_backend", lambda _: SimpleNamespace(executable="/bin/codex")
    )
    monkeypatch.setattr(session_resume.subprocess, "Popen", lambda args, **kw: launched.append((args, kw)))
    cwd = tmp_path / "spaces; ignored"
    cwd.mkdir()
    session_resume.resume("codex", Session(UID, NOW, cwd=str(cwd)))
    args, kw = launched[0]
    assert args == ["/bin/gnome-terminal", "--", "/bin/codex", "resume", UID]
    assert kw["shell"] is False and kw["cwd"] == Path(cwd)
    for invalid in ("--help", "x;foo", "../bad", "a\nb"):
        with pytest.raises(ValueError):
            session_resume.resume("codex", Session(invalid, NOW))
    assert len(launched) == 1


def test_activity_metadata_overrides_copy_time_and_index_rename():
    root = locations()["codex"]
    log(
        root / f"sessions/2020/01/01/rollout-{UID}.jsonl",
        {"timestamp": NOW - 200, "type": "event_msg", "payload": {"type": "user_message", "message": "Ask"}},
        {"timestamp": NOW - 10, "type": "event_msg", "payload": {"type": "task_complete"}},
    )
    log(
        root / "session_index.jsonl",
        {"id": UID, "thread_name": "Renamed"},
        {"id": "deleted", "thread_name": "Not available"},
    )
    assert recent_sessions("codex", now=NOW) == [Session(UID, NOW - 10, "Renamed", "Ask")]


def test_gemini_incremental_and_legacy_layouts():
    paths = locations()
    log(
        paths["gemini"] / "sample/chats/session-1.jsonl",
        {"sessionId": "short-id"},
        {"$set": {"messages": [{"type": "user", "content": [{"text": "Ask"}]}]}},
    )
    log(
        paths["opencode"].parent / "storage/session/demo/ses_1.json",
        {"id": "ses_1", "title": "Ask", "time": {"updated": NOW * 1000}},
    )
    txt = log(paths["cursor"] / f"projects/demo/agent-transcripts/{UID}.txt")
    txt.write_text("user:\n<user_query>Ask</user_query>\nassistant:\nIgnore")
    os.utime(txt, (NOW, NOW))
    for source in ("opencode", "cursor", "gemini"):
        (row,) = recent_sessions(source, now=NOW)
        assert (row.title or row.preview) == "Ask"
