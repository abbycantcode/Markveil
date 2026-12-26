"""Board owner access over a private Unix socket, optionally forwarded by SSH."""

from __future__ import annotations

from dataclasses import asdict
import json
import os
from pathlib import Path
import socket
import socketserver
import stat

from mdviewer.boards import BoardStore, Sender


def open_store():
    local = BoardStore()
    client = local.path.parent / "board-client"
    # A dropped tunnel must never turn this machine back into a writer.
    return OwnerClient(client / "owner.sock") if os.path.lexists(client) else local


def _private(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise OSError("Board owner sockets require a private, owner-only directory")


def _dispatch(store, request):
    verb, args = request
    if not isinstance(args, dict):
        raise ValueError("Expected board arguments")
    operations = {
        "alerts": store.alerts, "boards": store.boards, "create": store.create, "read": store.read,
        "team": store.team, "post": store.post, "archive": store.archive,
        "invite": store.invite, "grants": store.grants, "revoke": store.revoke,
    }
    if verb not in operations or args.keys() & {"thread", "channel", "discord_id", "sent"}:
        raise ValueError("Invalid board owner request")
    if verb in ("post", "invite"):
        sender = Sender(**args["sender"])
        if sender.source != "local":
            raise ValueError("Invalid participant source")
        args["sender"] = sender
    return operations[verb](**args)


def _encode(value):
    return json.dumps(value, ensure_ascii=False).encode() + b"\n"


class _Handler(socketserver.StreamRequestHandler):
    timeout = 5

    def handle(self):
        try:
            line = self.rfile.readline(65536)
            if not line.endswith(b"\n"):
                return
            result = _dispatch(self.server.store, json.loads(line))
            reply = _encode({"result": result})
        except (ValueError, KeyError, TypeError, RecursionError) as exc:
            reply = _encode({"error": str(exc) if isinstance(exc, ValueError) else "Invalid board request"})
        except OSError as exc:
            reply = _encode({"failure": str(exc)})
        self.wfile.write(reply)


def serve_owner(store):
    # Keep full owner privileges off the TCP relay, including on loopback.
    path = store.path.parent / "owner.sock"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _private(path.parent)
    if os.path.lexists(path):
        if not stat.S_ISSOCK(path.lstat().st_mode):
            raise OSError("Board owner socket path is occupied")
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.connect(str(path))
            except ConnectionRefusedError:
                path.unlink()
            else:
                raise OSError("Board owner service is already running")
    with socketserver.ThreadingUnixStreamServer(str(path), _Handler) as server:
        server.store = store
        path.chmod(0o600)
        try:
            server.serve_forever()
        finally:
            path.unlink(missing_ok=True)


class OwnerClient:
    def __init__(self, path: Path):
        self.path = path

    def _request(self, verb, **args):
        _private(self.path.parent)
        try:
            with socket.socket(socket.AF_UNIX) as conn:
                conn.settimeout(3)
                conn.connect(str(self.path))
                conn.sendall(_encode([verb, args]))
                with conn.makefile("rb") as stream:
                    reply = json.loads(stream.readline())
        except (OSError, ValueError) as exc:
            raise OSError("Cannot reach the board host. Check the SSH connection.") from exc
        if "error" in reply:
            raise ValueError(reply["error"])
        if "failure" in reply:
            raise OSError(reply["failure"])
        return reply["result"]

    def alerts(self, board, after):
        return self._request("alerts", board=board, after=after)

    def boards(self):
        return self._request("boards")

    def create(self, project, name, hours=None):
        return self._request("create", project=project, name=name, hours=hours)

    def read(self, board, after=None, *, before=None):
        return self._request("read", board=board, after=after, before=before)

    def team(self, board):
        return self._request("team", board=board)

    def post(self, board, sender, text, **fields):
        return self._request("post", board=board, sender=asdict(sender), text=text, **fields)

    def archive(self, board, closed=True):
        self._request("archive", board=board, closed=closed)

    def invite(self, board, sender):
        return self._request("invite", board=board, sender=asdict(sender))

    def grants(self, board):
        return self._request("grants", board=board)

    def revoke(self, board, grant):
        self._request("revoke", board=board, grant=grant)
