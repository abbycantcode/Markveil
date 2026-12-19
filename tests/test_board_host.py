"""A board host is the only writer, even when the laptop loses its tunnel."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import pytest

from mdviewer.board_host import OwnerClient, open_store
from mdviewer.boards import BoardStore, Sender
from mdviewer.board_cli import main


def test_forwarded_owner(monkeypatch):
    # Linux limits Unix socket names to 107 bytes, independent of pytest's tmp_path.
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        monkeypatch.setenv("XDG_DATA_HOME", folder)
        local = open_store()
        assert isinstance(local, BoardStore)
        local.create("Example", "Laptop")
        directory = local.path.parent / "board-client"
        directory.mkdir(mode=0o700)
        with pytest.raises(OSError, match="remote board host"):
            local.create("Example", "Already open")
        remote = open_store()
        assert isinstance(remote, OwnerClient)
        with pytest.raises(OSError, match="SSH"):
            remote.create("Example", "Lost")
        assert main(["serve"]) == 1
        assert main(["discord", "--channel", "123", "--project", "Test"]) == 1
        assert main(["owner"]) == 1

        # A symlink stands in for the forwarding hop. The endpoint runs the actual CLI.
        host = root / "host"
        db = host / "markveil" / "boards.sqlite3"
        remote.path.symlink_to(db.parent / "owner.sock")
        cmd = [sys.executable, "md_viewer.py", "--board", "owner"]
        with subprocess.Popen(cmd, env=dict(os.environ, XDG_DATA_HOME=str(host))) as proc:
            try:
                for _ in range(200):
                    if remote.path.exists():
                        break
                    assert proc.poll() is None
                    time.sleep(.01)
                assert remote.path.is_socket()
                assert not remote.path.stat().st_mode & 0o077
                assert remote.boards() == []
                board = remote.create("Example", "VPS", 1)
                sender = Sender("Reviewer", "laptop")
                one = remote.post(board, sender, "Hello", key="1")
                assert remote.post(board, sender, "Hello", key="1") == one
                two = remote.post(board, sender, "Ready", reply_to=one["id"], state="done")
                assert remote.read(board, one["id"]) == [two]
                assert remote.read(board, before=two["id"]) == [one]
                assert remote.team(board) == BoardStore(db).team(board)
                grant = remote.invite(board, sender)
                assert remote.grants(board)[0]["id"] == grant["id"]
                remote.revoke(board, grant["id"])
                assert not remote.grants(board)
                with pytest.raises(ValueError):
                    remote._request("database")
                with pytest.raises(ValueError):
                    remote._request("create", project="p", name="n", thread="11")
                with pytest.raises(ValueError):
                    remote.post(board, sender, "Bogus", discord_id="1")
                remote.archive(board)
                with pytest.raises(ValueError, match="archived"):
                    remote.post(board, sender, "No")
                remote.archive(board, False)
                assert remote.read(board) == [one, two]
            finally:
                proc.terminate()
        with pytest.raises(OSError, match="SSH"):
            open_store().post(board, sender, "Disconnected")
        assert len(BoardStore(local.path).boards()) == 1
        assert len(BoardStore(db).read(board)) == 2


def test_unsafe_or_unavailable_socket(tmp_path):
    path = tmp_path / "owner.sock"
    tmp_path.chmod(0o755)
    with pytest.raises(OSError, match="owner-only"):
        OwnerClient(path).boards()
    tmp_path.chmod(0o700)
    with socket.socket(socket.AF_UNIX) as stale:
        stale.bind(str(path))
    with pytest.raises(OSError, match="SSH"):
        OwnerClient(path).boards()
