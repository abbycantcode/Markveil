"""Launch the normal Electron app with a private pipe for opening existing chats."""
import json
import os
from pathlib import Path
import re
import select
import socket
import sys
import time
from urllib.parse import urlsplit


class App:
    def __init__(self, argv):
        reader, self.tx = os.pipe()
        self.rx, writer = os.pipe()
        self.pid = os.posix_spawn(argv[0], [argv[0], "--remote-debugging-pipe", *argv[1:]],
                                  os.environ, file_actions=[(os.POSIX_SPAWN_DUP2, reader, 3),
                                                            (os.POSIX_SPAWN_DUP2, writer, 4)])
        os.close(reader)
        os.close(writer)
        self.pending = b""
        self.number = 0

    def request(self, method, session=None, **params):
        self.number += 1
        packet = dict(id=self.number, method=method, params=params)
        if session:
            packet["sessionId"] = session
        os.write(self.tx, json.dumps(packet).encode() + b"\0")
        deadline = time.monotonic() + 4
        while True:
            if b"\0" not in self.pending:
                if not select.select([self.rx], [], [], max(0, deadline - time.monotonic()))[0]:
                    raise TimeoutError()
                data = os.read(self.rx, 65536)
                if not data:
                    raise EOFError()
                self.pending += data
                continue
            message, self.pending = self.pending.split(b"\0", 1)
            result = json.loads(message)
            if result.get("id") == self.number:
                return result.get("result", {})

    def open(self, uid):
        if not re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", uid):
            return False
        for target in self.request("Target.getTargets")["targetInfos"]:
            url = urlsplit(target["url"])
            if (target["type"] != "page" or target["title"] != "Antigravity"
                    or url.hostname != "127.0.0.1" or url.scheme != "http"):
                continue
            session = self.request("Target.attachToTarget", targetId=target["targetId"],
                                   flatten=True)["sessionId"]
            try:
                # Use the same route as the sidebar. No reload or prompt injection.
                script = """(async () => {
                    const path = '/c/%s';
                    if (!document.querySelector('[data-testid="conversation-row-sidebar"]')) return false;
                    if (location.pathname !== path) {
                        history.pushState(null, '', path);
                        window.dispatchEvent(new PopStateEvent('popstate'));
                    }
                    await new Promise(resolve => setTimeout(resolve, 350));
                    return location.pathname === path;
                })()""" % uid
                result = self.request("Runtime.evaluate", session, expression=script,
                                      awaitPromise=True, returnByValue=True)
                if result["result"].get("value") is True:
                    self.request("Page.bringToFront", session)
                    return True
            finally:
                self.request("Target.detachFromTarget", sessionId=session)
        return False


def main(argv):
    path = Path(os.environ["XDG_RUNTIME_DIR"]) / "markveil-antigravity.sock"
    if path.exists():
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.connect(str(path))
            except ConnectionRefusedError:
                path.unlink()
            else:
                os.execv(argv[0], argv)
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        path.chmod(0o600)
        listener.listen(4)
        listener.settimeout(1)
        app = App(argv)
        try:
            while not os.waitpid(app.pid, os.WNOHANG)[0]:
                try:
                    conn, _ = listener.accept()
                except TimeoutError:
                    continue
                with conn:
                    conn.settimeout(2)
                    try:
                        uid = conn.recv(128).decode("ascii")
                        if uid:
                            conn.sendall(b"ok" if app.open(uid) else b"retry")
                    except (OSError, ValueError, KeyError, EOFError):
                        pass
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    main(sys.argv[1:])
