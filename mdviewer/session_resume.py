"""Explicit local handoff. A history record never supplies the executable or flags."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
from urllib.parse import quote

from mdviewer.agent_cli import build_agent_env, get_augmented_path, resolve_agent_backend
from mdviewer.agent_sessions import IDENTIFIER, UUID, Session, locations

_COMMANDS = {
    "agy": ("agy", "--conversation"),
    "claude": ("claude", "--resume"),
    "cline": ("cline", "--id"),
    "codex": ("codex", "resume"),
    "cursor": ("cursor-agent", "--resume"),
    "devin": ("devin", "--resume"),
    "gemini": ("gemini", "--resume"),
    "grok": ("grok", "--resume"),
    "hermes": ("hermes", "--resume"),
    "kimi": ("kimi", "--session"),
    "opencode": ("opencode", "--session"),
}


def resume_command(source: str, row: Session) -> tuple[str, ...]:
    if source not in _COMMANDS or (source == "cursor" and row.desktop):
        return ()
    if not IDENTIFIER.fullmatch(row.id):
        raise ValueError("Invalid session ID")
    return (*_COMMANDS[source], row.id)


def resume(source: str, row: Session, *, desktop=False) -> None:
    if not IDENTIFIER.fullmatch(row.id):
        raise ValueError("Invalid session ID")
    if source == "t3code":
        root = locations()[source]
        try:
            env = (root / "environment-id").read_text().strip()
            port = json.loads((root / "server-runtime.json").read_text())["port"]
            if not IDENTIFIER.fullmatch(env) or type(port) is not int or not 0 < port < 65536:
                raise ValueError
        except (OSError, KeyError, TypeError, ValueError):
            raise ValueError("Start the local T3 Code server and try again.") from None
        url = f"http://127.0.0.1:{port}/threads/{quote(env, safe='')}/{quote(row.id, safe='')}"
        subprocess.run(["xdg-open", url], check=True, timeout=10)
        return
    if source in ("antigravity", "chatgpt") or (source == "codex" and desktop):
        if not UUID.fullmatch(row.id):
            raise ValueError("Invalid conversation ID")
        if source == "chatgpt":
            subprocess.run(["xdg-open", "https://chatgpt.com/c/" + row.id], check=True, timeout=10)
        else:
            if source == "antigravity" and not os.getenv("XDG_RUNTIME_DIR"):
                raise ValueError("The Antigravity desktop bridge is unavailable.")
            from mdviewer.board_alerts import open_chat

            open_chat(
                "Codex" if source == "codex" else "Antigravity",
                dict(session=row.id, machine=socket.gethostname(), client="desktop"),
            )
        return
    command = resume_command(source, row)
    if not command:
        raise ValueError("Open this conversation from Cursor’s chat history.")
    binary = command[0]
    if source in ("grok", "hermes"):
        executable = shutil.which(binary, path=get_augmented_path())
    else:
        backend = resolve_agent_backend(binary)
        executable = backend.executable if backend else None
    if not executable:
        raise ValueError(f"Couldn’t find {binary}. You can copy the resume command from the session menu.")
    directory = Path(row.cwd) if row.cwd else Path.home()
    if not directory.is_absolute() or not directory.is_dir():
        raise ValueError("The original working folder is unavailable. Copy the command to run it elsewhere.")
    for name, separator in (
        ("gnome-terminal", "--"),
        ("xdg-terminal-exec", "--"),
        ("x-terminal-emulator", "-e"),
        ("konsole", "-e"),
        ("xterm", "-e"),
    ):
        terminal = shutil.which(name)
        if terminal:
            env = build_agent_env(executable)
            subprocess.Popen(
                [terminal, separator, os.path.abspath(executable), *command[1:]],
                shell=False,
                cwd=directory,
                env=env,
            )
            return
    raise ValueError("No supported terminal found. Copy the resume command from the session menu.")
