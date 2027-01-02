import json
import subprocess

import pytest

from scripts.notifications.notify import enqueue, flush, notice


def test_only_final_response_and_project_are_queued(tmp_path):
    event = {"type": "agent-turn-complete", "thread-id": "thread", "turn-id": "turn",
             "cwd": "/private/project", "input-messages": ["not for Discord"],
             "last-assistant-message": "Finished"}
    item = notice("Codex", event)
    assert item["text"] == "Finished" and item["origin"]["project"] == "project"
    assert item["key"] == notice("Codex", event)["key"]
    enqueue(tmp_path, item)
    path, = (tmp_path / "queue").iterdir()
    assert path.stat().st_mode & 0o077 == 0
    assert "not for Discord" not in path.read_text()
    assert notice("Codex", {"type": "tool_result"}) is None


def test_question_and_filter():
    item = notice("Claude", {"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion",
                              "tool_input": {"questions": [{"question": "Ship?"}]}})
    assert item["state"] == "blocked" and item["text"] == "Ship?"
    assert "sensitive" in notice("Hermes", {"type": "answer",
        "last_assistant_message": "token=sample"})["text"]
    text = "😀" * 900 + " Are you ready?"
    result = notice("Cursor", {"hook_event_name": "afterAgentResponse", "text": text})
    assert result["text"].endswith("Are you ready?") and result["state"] == "blocked"
    assert len(result["text"].encode("utf-16-le")) <= 3200


def test_offline_retry_is_idempotent(tmp_path, monkeypatch):
    (tmp_path / "config.json").write_text(json.dumps({"command": ["mdv", "--board"], "board": "id"}))
    item = notice("OpenCode", {"type": "question", "question": "Deploy?"})
    enqueue(tmp_path, item)
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs["input"]))
        return subprocess.CompletedProcess(command, int(len(calls) == 1))

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SystemExit):
        flush(tmp_path)
    flush(tmp_path)
    assert calls[0] == calls[1]
    assert calls[0][0][:5] == ["mdv", "--board", "post", "id", "-"]
    assert item["key"] in calls[0][0]
    assert not list((tmp_path / "queue").iterdir())


def test_grok_compatibility_and_pause(tmp_path):
    event = dict(hook_event_name="Stop", hookEventName="stop", reason="end_turn",
                 last_assistant_message="Finished")
    item = notice("Claude", event)
    assert item["name"] == "Grok"
    assert notice("Cursor", event) is None
    assert notice("Claude", dict(event, reason="shutdown")) is None
    (tmp_path / "paused").touch()
    enqueue(tmp_path, item)
    flush(tmp_path)
    assert not (tmp_path / "queue").exists()


def test_cursor_only_sends_last_completed_response(tmp_path):
    from scripts.notifications.notify import handle
    for text in ["Still working", "Finished"]:
        handle(tmp_path, "Cursor", dict(hook_event_name="afterAgentResponse",
                                        generation_id="one", text=text))
    assert not (tmp_path / "queue").exists()
    handle(tmp_path, "Cursor", dict(hook_event_name="stop", generation_id="one", status="completed"))
    file, = (tmp_path / "queue").iterdir()
    assert json.loads(file.read_text())["text"] == "Finished"


def test_devin_uses_claude_compatible_hook(monkeypatch):
    monkeypatch.setenv("DEVIN_PROJECT_DIR", "/private/demo")
    event = dict(hook_event_name="Stop", last_assistant_message="Ready?", prompt_id="123")
    item = notice("Claude", event)
    assert item["name"] == "Devin" and item["text"] == "Ready?" and item["origin"]["project"] == "demo"
    assert item["key"] == notice("Claude", event)["key"]


def test_antigravity_only_completed_visible_final_text(tmp_path, monkeypatch):
    from scripts.notifications.notify import antigravity_answer
    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / ".gemini/antigravity-cli/brain/test/.system_generated/logs/transcript_full.jsonl"
    path.parent.mkdir(parents=True)
    event = dict(terminationReason="NO_TOOL_CALL", conversationId="test", transcriptPath=str(path))
    step = dict(type="PLANNER_RESPONSE", status="DONE", content="Choose blue?", step_index=2,
                thinking="private")
    path.write_text(json.dumps(step) + "\n")
    item = antigravity_answer(event)
    assert item["text"] == "Choose blue?" and item["state"] == "blocked"
    assert antigravity_answer(dict(event, conversationId="other")) is None
    assert antigravity_answer(dict(event, terminationReason="ERROR")) is None
    for other in [dict(type="USER_INPUT"), dict(status="PENDING"), dict(tool_calls=["test"])]:
        path.write_text(json.dumps(step) + "\n" + json.dumps(dict(step, **other)))
        assert antigravity_answer(event) is None


@pytest.mark.parametrize("app,filename", [("antigravity", "transcript.jsonl"),
                                         ("antigravity-cli", "transcript_full.jsonl")])
def test_antigravity_background_stops_queue_only_final_reply(tmp_path, monkeypatch, app, filename):
    from scripts.notifications.notify import handle
    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / ".gemini" / app / "brain/test/.system_generated/logs" / filename
    path.parent.mkdir(parents=True)
    event = dict(hookEventName="Stop", terminationReason="NO_TOOL_CALL", conversationId="test",
                 transcriptPath=str(path))
    root = tmp_path / "notifications"

    def append(index, kind, content, status="DONE"):
        with path.open("a") as stream:
            stream.write(json.dumps(dict(step_index=index, type=kind, status=status, content=content)) + "\n")
        if kind == "PLANNER_RESPONSE":
            handle(root, "Antigravity", event)

    append(0, "USER_INPUT", "Run the checks")
    for index in (1, 2):
        append(index, "GENERIC", f"Tool is running as a background task with task id: test/{index}", "RUNNING")
    append(3, "PLANNER_RESPONSE", "Waiting for both")
    append(4, "SYSTEM_MESSAGE", "[Message] sender=test/2 priority=normal")
    append(5, "PLANNER_RESPONSE", "One left")
    append(6, "SYSTEM_MESSAGE", "[Message] sender=test/1 priority=normal")
    append(7, "PLANNER_RESPONSE", "All done\nBoth passed")
    queued, = (root / "queue").iterdir()
    assert json.loads(queued.read_text())["text"] == "All done\nBoth passed"


def test_antigravity_cancelled_and_previous_tasks_do_not_hide_reply(tmp_path, monkeypatch):
    from scripts.notifications.notify import antigravity_answer
    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / ".gemini/antigravity/brain/test/.system_generated/logs/transcript.jsonl"
    path.parent.mkdir(parents=True)
    steps = [
        dict(type="GENERIC", status="RUNNING", content="task id: test/1"),
        dict(type="USER_INPUT"),
        dict(type="GENERIC", status="RUNNING", content="task id: test/2"),
        dict(type="GENERIC", status="DONE", content='Task "test/2" cancelled.'),
        dict(type="PLANNER_RESPONSE", status="DONE", step_index=4, content="Stopped"),
    ]
    path.write_text("\n".join(map(json.dumps, steps)))
    event = dict(terminationReason="NO_TOOL_CALL", conversationId="test", transcriptPath=str(path))
    assert antigravity_answer(event)["text"] == "Stopped"


@pytest.mark.parametrize("worker_status", [True, False])
def test_antigravity_child_work_does_not_send_summaries(tmp_path, monkeypatch, worker_status):
    import sqlite3
    from scripts.notifications.notify import antigravity_answer
    monkeypatch.setenv("HOME", str(tmp_path))
    app = tmp_path / ".gemini/antigravity"

    def answer(session):
        path = app / "brain" / session / ".system_generated/logs/transcript.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(step_index=3, type="PLANNER_RESPONSE", status="DONE", content="Ready")))
        return antigravity_answer(dict(terminationReason="NO_TOOL_CALL", conversationId=session,
                                       transcriptPath=str(path)))

    app.mkdir(parents=True)
    with sqlite3.connect(app / "conversation_summaries.db") as db:
        if worker_status:
            db.execute("CREATE TABLE conversation_summaries(conversation_id, parent_conversation_id, "
                       "status, not_fully_idle, killed)")
            db.execute("INSERT INTO conversation_summaries VALUES "
                       "('worker', 'main', 'CASCADE_RUN_STATUS_RUNNING', 1, 0)")
            db.commit()
            assert answer("main") is None
            db.execute("UPDATE conversation_summaries SET status='CASCADE_RUN_STATUS_IDLE', not_fully_idle=0")
        else:
            db.execute("CREATE TABLE conversation_summaries(conversation_id, parent_conversation_id)")
            db.execute("INSERT INTO conversation_summaries VALUES ('worker', 'main')")
        db.commit()
        assert answer("worker") is None
        assert answer("main")["text"] == "Ready"


def test_desktop_observes_only_new_question_calls(tmp_path):
    from scripts.notifications.desktop import scan
    root = tmp_path / "notify"
    log = tmp_path / ".codex/sessions/2026/12/26/rollout-test.jsonl"
    log.parent.mkdir(parents=True)
    header = dict(payload=dict(originator="Codex Desktop", id="test"))
    call = dict(type="response_item", payload=dict(
        type="function_call", name="request_user_input_async", call_id="one",
        arguments=json.dumps(dict(questions=[dict(title="Size?", options=["Small", "Large"])]))))
    log.write_text(json.dumps(header) + "\n" + json.dumps(call) + "\n")
    offsets = scan(tmp_path, root, {}, initial=True)
    with log.open("a") as stream:
        stream.write(json.dumps(dict(type="message", payload=call["payload"])) + "\n")
        stream.write(json.dumps(call))
    offsets = scan(tmp_path, root, offsets)
    assert not (root / "queue").exists()
    with log.open("a") as stream:
        stream.write("\n")
    offsets = scan(tmp_path, root, offsets)
    scan(tmp_path, root, offsets)
    path, = (root / "queue").iterdir()
    item = json.loads(path.read_text())
    assert (item["name"], item["text"], item["state"]) == ("Codex", "Size?\nSmall / Large", "blocked")


def test_antigravity_desktop_question_without_private_fields(tmp_path):
    from scripts.notifications.desktop import scan
    root = tmp_path / "notify"
    path = tmp_path / ".gemini/antigravity/brain/demo/.system_generated/logs/transcript.jsonl"
    path.parent.mkdir(parents=True)
    args = dict(questions=json.dumps([dict(question="Pick one", options=["Red", "Blue"])]))
    event = dict(type="PLANNER_RESPONSE", step_index=3, thinking="private",
                 tool_calls=[dict(name="ask_question", args=args)])
    path.write_text(json.dumps(event) + "\n")
    scan(tmp_path, root, {})
    file, = (root / "queue").iterdir()
    item = json.loads(file.read_text())
    assert item["text"] == "Pick one\nRed / Blue" and item["name"] == "Antigravity"
    assert item["instance"].endswith("-demo")


def test_desktop_origin_uses_named_chat_not_prompt(tmp_path, monkeypatch):
    import sqlite3
    from scripts.notifications.notify import source_info
    monkeypatch.setenv("HOME", str(tmp_path))
    home = tmp_path / ".codex"
    home.mkdir()
    (home / "session_index.jsonl").write_text(json.dumps(dict(id="abc", thread_name="Blue preview")))
    with sqlite3.connect(home / "state_5.sqlite") as db:
        db.execute("CREATE TABLE threads(id, cwd, originator, title)")
        db.execute("INSERT INTO threads VALUES ('abc', '/private/Atlas', 'Codex Desktop', 'prompt')")
    info = source_info("Codex", "abc", {})
    assert info["chat"] == "Blue preview" and info["project"] == "Atlas"
    assert info["client"] == "desktop" and "prompt" not in str(info)


def test_remote_question_attaches_only_matching_agent_tty(monkeypatch):
    from scripts.notifications import resume
    panes = "%0 /dev/pts/1 agy\n%2 /dev/pts/3 bash\n%4 /dev/pts/3 agy\n"
    monkeypatch.setattr(resume.subprocess, "run", lambda *a, **kw:
                        subprocess.CompletedProcess([], 0, stdout=panes))
    def attach(binary, args):
        assert args == [binary, "-L", "markveil", "attach-session", "-t", "%4"]
        raise SystemExit
    monkeypatch.setattr(resume.os, "execv", attach)
    with pytest.raises(SystemExit):
        resume.attach_existing("tmux", "/dev/pts/3")
    with pytest.raises(ValueError, match="original terminal"):
        resume.attach_existing("tmux", "/dev/pts/7")


def test_remote_project_saved_privately(tmp_path):
    from scripts.notifications.notify import handle
    uid = "12345678-1234-1234-1234-123456789abc"
    handle(tmp_path, "Codex", {"thread-id": uid, "cwd": "/private/project",
                              "type": "agent-turn-complete", "last-assistant-message": "Done"})
    path = tmp_path / "projects" / uid
    assert path.read_text() == "/private/project"
    assert path.stat().st_mode & 0o077 == 0
    assert "/private/project" not in next((tmp_path / "queue").iterdir()).read_text()


def test_hermes_clarify_only(monkeypatch):
    from scripts.notifications import hermes
    events = []
    monkeypatch.setattr(hermes, "send", lambda **event: events.append(event))
    args = {"questions": [{"question": "Choose?", "choices": ["A", "B"]}]}
    hermes.clarify("terminal", args)
    hermes.clarify("clarify", args, "session", "call", user_message="private")
    assert events == [dict(type="question", question="Choose?\nA / B",
                           session_id="session", turn_id="call")]


def test_live_codex_uses_matching_pane(monkeypatch):
    from scripts.notifications import resume
    panes = "%1 /dev/pts/2 agy\n%3 /dev/pts/2 codex\n"
    monkeypatch.setattr(resume.subprocess, "run", lambda *a, **kw:
                        subprocess.CompletedProcess([], 0, stdout=panes))
    def attach(binary, args):
        assert args[-1] == "%3"
        raise SystemExit
    monkeypatch.setattr(resume.os, "execv", attach)
    with pytest.raises(SystemExit):
        resume.attach_existing("tmux", "/dev/pts/2", "codex")


def test_hermes_gateway_links_and_legacy_headers():
    from mdviewer.board_notice import link
    from mdviewer.board_discord import _outgoing
    from scripts.notifications.resume import main
    uid = "local-" + "a" * 64
    info = dict(client="gateway", machine="jackal", session=uid, project="test", chat="Test")
    url = link("Hermes", info)
    assert url and uid not in url and link("Hermes", dict(info, client=""))
    assert link("Hermes", dict(info, machine="laptop")) != url
    payload = _outgoing(dict(name="Hermes", instance="jackal", state="blocked", source="local",
                             origin=json.dumps(info), text="Question?", board="test", id=1,
                             reply_discord_id=None))
    assert payload["embeds"][0]["url"] == url
    for bad in ("latest", "../session", uid + ";", "local-" + "a" * 63):
        assert link("Hermes", dict(info, session=bad)) is None
        with pytest.raises(ValueError):
            main("Hermes", bad)
