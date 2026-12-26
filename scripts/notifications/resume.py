"""Terminal launcher for validated conversation IDs."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


def live_terminal(uid):
    """Match the exact live Antigravity conversation lock to its terminal."""
    lock = Path.home() / ".gemini/antigravity-cli/presence" / (uid + ".lock")
    records = subprocess.check_output(["lslocks", "--noheadings", "--notruncate",
                                       "--output", "PID,PATH"], text=True)
    for record in records.splitlines():
        parts = record.split(maxsplit=1)
        if len(parts) == 2 and parts[1] == str(lock) and parts[0].isdigit():
            return Path("/proc", parts[0], "fd/0").readlink().as_posix()
    return None


def codex_terminal(path, uid):
    try:
        pid, started = json.loads(path.with_suffix(".pid").read_text())
        proc = Path("/proc", str(int(pid)))
        if (proc / "stat").read_text().rsplit(")", 1)[1].split()[19] == started:
            return os.readlink(proc / "fd/0")
    except (OSError, ValueError, TypeError):
        pass
    # A native question can precede the first notify hook.
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if proc.stat().st_uid != os.getuid() or (proc / "comm").read_text().strip() != "codex":
                continue
            for fd in (proc / "fd").iterdir():
                try:
                    target = os.readlink(fd)
                except OSError:
                    continue
                if "/rollout-" in target and target.endswith("-" + uid + ".jsonl"):
                    return os.readlink(proc / "fd/0")
        except OSError:
            continue


def attach_existing(tmux, tty, tool="agy"):
    for server in ("markveil", "default"):
        cmd = [tmux, "-L", server]
        panes = subprocess.run([*cmd, "list-panes", "-a", "-F",
                                "#{pane_id} #{pane_tty} #{pane_current_command}"],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        for line in panes.stdout.splitlines():
            fields = line.split()
            if len(fields) == 3 and fields[1] == tty and fields[2] == tool:
                os.execv(tmux, [*cmd, "attach-session", "-t", fields[0]])
    raise ValueError("This conversation is already running outside a reachable tmux pane. "
                     "Answer in the original terminal or close it and reopen this link.")


def main(agent, uid):
    if agent == "Hermes":
        if not re.fullmatch(r"local-[0-9a-f]{64}", uid):
            raise ValueError("Invalid Hermes session ID")
    elif agent not in ("Antigravity", "Codex") or not re.fullmatch(
            r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", uid):
        raise ValueError("Invalid agent or session ID")
    root = Path.home() / ".local/share/markveil/notifications"
    path = root / "projects" / uid
    cwd = Path(path.read_text()) if path.is_file() else Path.home()
    if agent == "Codex" and not path.is_file():
        sessions = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
        for rollout in sessions.glob("*/*/*/rollout-*-" + uid + ".jsonl"):
            with rollout.open() as stream:
                meta = json.loads(stream.readline()).get("payload", {})
            if meta.get("id") == uid and meta.get("cwd"):
                cwd = Path(meta["cwd"])
                break
    if not cwd.is_absolute() or not cwd.is_dir():
        raise ValueError("Original project directory is unavailable")
    tool = "codex" if agent == "Codex" else "agy"
    if agent == "Hermes":
        tool = "hermes"
    binary = shutil.which(tool)
    if not binary and tool == "hermes":
        candidate = Path.home() / ".local/bin/hermes"
        if candidate.is_file():
            binary = str(candidate)
    if not binary:
        raise ValueError(f"{tool} is unavailable on this host")
    tmux = shutil.which("tmux")
    if not tmux:
        raise ValueError("Install tmux to reconnect to a remote terminal")
    if agent == "Antigravity":
        tty = live_terminal(uid)
        if tty:
            attach_existing(tmux, tty)
    elif agent == "Codex":
        tty = codex_terminal(path, uid)
        if tty and tty.startswith("/dev/pts/"):
            attach_existing(tmux, tty, tool)
    session = f"mv-{agent.lower()}-{uid}"
    command = [tmux, "-L", "markveil"]
    if subprocess.run([*command, "has-session", "-t", "=" + session],
                      stderr=subprocess.DEVNULL).returncode:
        # Multiple arguments make tmux exec directly without shell interpolation.
        args = [binary, "--conversation", uid]
        if tool == "codex":
            args = [binary, "-c", "check_for_update_on_startup=false", "resume", uid]
        if tool == "hermes":
            args = [binary, "--tui", "--resume", uid]
        subprocess.run([*command, "new-session", "-d", "-s", session, "-c", str(cwd),
                        *args], check=True)
    os.execv(tmux, [*command, "attach-session", "-t", "=" + session])


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (ValueError, TypeError, OSError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        if sys.stdin.isatty():
            input("Press Enter to close.")
        sys.exit(1)
