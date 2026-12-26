"""Forward only explicit clarification requests and final replies."""
import json
import os
from pathlib import Path
import subprocess


def send(**event):
    script = Path.home() / ".local/share/markveil/notifications/notify.py"
    try:
        subprocess.run(["/usr/bin/python3", "-I", str(script), "Hermes"],
                       input=json.dumps(dict(event, cwd=os.getcwd())), text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass  # Notification failures must never block a tool call.


def publish(assistant_response=None, session_id=None, turn_id=None, **kwargs):
    if isinstance(assistant_response, str) and assistant_response.strip():
        send(type="answer", last_assistant_message=assistant_response,
             session_id=session_id, turn_id=turn_id)


def clarify(tool_name=None, args=None, session_id=None, tool_call_id=None, **kwargs):
    if tool_name != "clarify" or not isinstance(args, dict):
        return
    lines = []
    for item in args.get("questions") or [args]:
        if isinstance(item, dict) and isinstance(item.get("question"), str):
            lines.append(item["question"])
            choices = item.get("choices")
            if isinstance(choices, list):
                lines.append(" / ".join(c for c in choices if isinstance(c, str)))
    if lines:
        send(type="question", question="\n".join(lines), session_id=session_id,
             turn_id=tool_call_id)


def register(ctx):
    ctx.register_hook("post_llm_call", publish)
    ctx.register_hook("pre_tool_call", clarify)
