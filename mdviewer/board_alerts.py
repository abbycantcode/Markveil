"""Human desktop agent. Only polls notification headers, never message text."""
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import threading
import time

from mdviewer.board_host import open_store
from mdviewer.board_notice import PORT, destination, origin, subject

ROOT = Path.home() / ".local/share/markveil/notifications"
MUTED = ROOT / "muted"


def open_chat(agent, info):
    if not destination(agent, info):
        raise ValueError("This client did not provide a conversation link.")
    uid = info["session"]
    remote = info["machine"] != socket.gethostname()
    if remote or agent == "Hermes" or info["client"] == "cli":
        command = ["codex", "resume", uid] if agent == "Codex" else ["agy", "--conversation", uid]
        if remote:
            config = json.loads((ROOT / "config.json").read_text())
            if config.get("remote") != info["machine"] or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", info["machine"]):
                raise ValueError("Open this chat on " + info["machine"])
            command = ["ssh", "-t", info["machine"], "python3", "-I",
                       ".local/share/markveil/notifications/resume.py", agent, uid]
        elif agent == "Hermes":
            command = ["/usr/bin/python3", "-I", str(ROOT / "resume.py"), agent, uid]
        else:
            import shutil
            name = command[0]
            binary = shutil.which(name) or str(Path.home() / ".local/bin" / name)
            if not Path(binary).is_file():
                candidates = sorted((Path.home() / ".nvm/versions/node").glob("*/bin/" + name))
                if not candidates:
                    raise ValueError("Unable to find " + name)
                binary = str(candidates[-1])
            command = ["env", "PATH=" + str(Path(binary).parent) + ":" + os.environ["PATH"], binary, *command[1:]]
        subprocess.Popen(["gnome-terminal", "--title", f'{agent} · {info["machine"]} · {uid[-8:]}',
                          "--", *command])
    elif agent == "Codex":
        subprocess.run(["xdg-open", "codex://threads/" + uid], timeout=10, check=True)
    else:
        path = Path(os.environ["XDG_RUNTIME_DIR"]) / "markveil-antigravity.sock"
        launched = False
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            try:
                with socket.socket(socket.AF_UNIX) as conn:
                    conn.settimeout(6)
                    conn.connect(str(path))
                    conn.sendall(uid.encode("ascii"))
                    if conn.recv(16) == b"ok":
                        return
            except (FileNotFoundError, ConnectionRefusedError):
                if not launched:
                    subprocess.run(["systemd-run", "--user", "--collect", "--quiet",
                                    str(Path.home() / ".local/bin/antigravity")], check=True, timeout=5)
                    launched = True
            time.sleep(.5)
        raise OSError("Reopen Antigravity from its desktop launcher and try again.")


def show_chat(agent, info):
    try:
        open_chat(agent, info)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        subprocess.run(["notify-send", "-a", "Markveil", "Unable to open chat", html.escape(str(exc))])


def popup(row):
    info = origin(row)
    title = subject(row["state"]) + " · " + row["name"]
    body = row["instance"]
    args = ["notify-send", "-a", "Markveil", "-i", "dev.abby.markveil", "-h", "boolean:suppress-sound:true"]
    if info:
        body = f'{info["machine"]}  /  {info["project"]}\n{info["chat"]}'
    if destination(row["name"], info):
        args += ["--action=default=Open conversation"]
    try:
        result = subprocess.run([*args, "--", title, html.escape(body)], stdout=subprocess.PIPE,
                                text=True, timeout=120)
        if result.stdout.strip() == "default":
            show_chat(row["name"], info)
    except (OSError, subprocess.TimeoutExpired):
        pass


def ping():
    try:
        subprocess.run(["pw-play", "--volume=.45", "/usr/share/sounds/freedesktop/stereo/message.oga"],
                       timeout=4, check=True)
    except (OSError, subprocess.SubprocessError):
        subprocess.run(["canberra-gtk-play", "-i", "message"], timeout=4)


class Links(BaseHTTPRequestHandler):
    """An opaque link selects a known chat. No board or arbitrary command API."""
    def log_message(self, *_):
        pass

    def do_GET(self):
        match = re.fullmatch(r"/chat/([a-f0-9]{64})", self.path)
        if self.headers.get("Host") != f"127.0.0.1:{PORT}" or not match:
            return self.send_error(404)
        target = self.server.chats.get(match[1])
        if not target:
            return self.send_error(404, "Conversation unavailable on this desktop")
        if self.headers.get("Sec-Fetch-User") == "?1" and self.headers.get("Sec-Fetch-Mode") == "navigate":
            threading.Thread(target=show_chat, args=target, daemon=True).start()
            self.send_response(204)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b'<title>Markveil</title><a href="">Open conversation in the desktop app</a>')


def poll(store, board, chats):
    cursor = 0
    baseline = None
    while True:
        try:
            if baseline is None:
                baseline = next(b["latest"] for b in store.boards() if b["id"] == board)
            rows = store.alerts(board, cursor)
            latest = None
            for row in rows:
                info = origin(row)
                key = destination(row["name"], info)
                if key:
                    chats[key] = (row["name"], info)
                if row["id"] > baseline:
                    latest = row
                cursor = row["id"]
            if latest and not MUTED.exists():
                threading.Thread(target=popup, args=(latest,), daemon=True).start()
                threading.Thread(target=ping, daemon=True).start()
        except (OSError, ValueError, StopIteration):
            time.sleep(4)
        time.sleep(2)


def main():
    board = json.loads((ROOT / "config.json").read_text())["board"]
    with ThreadingHTTPServer(("127.0.0.1", PORT), Links) as server:
        server.chats = {}
        threading.Thread(target=poll, args=(open_store(), board, server.chats), daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    main()
