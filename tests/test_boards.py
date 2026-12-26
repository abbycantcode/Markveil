"""Board isolation, concurrent sessions, bounded reads and both network adapters."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
from threading import Event
from unittest.mock import AsyncMock

from aiohttp.test_utils import TestClient, TestServer
import pytest

from mdviewer.boards import BoardStore, Sender, PAGE
from mdviewer.board_discord import DiscordError, sync
from mdviewer.board_http import application
from mdviewer.cli import main


@pytest.fixture
def store(tmp_path):
    return BoardStore(tmp_path / "boards.sqlite3")


def test_relay_palette_asset_is_current():
    from scripts.generate_board_themes import END_MARKER, STYLESHEET, render_palettes

    generated, marker, _ = STYLESHEET.read_text().partition(END_MARKER)
    assert marker and generated + marker == render_palettes()


def test_local_cli_headless(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))

    def run(*args):
        assert main(["mdv", "--board", *args]) == 0
        return capsys.readouterr().out.strip()

    board = run("create", "Launch", "--project", "A")
    assert json.loads(run("list"))[0]["id"] == board
    sent = json.loads(run("post", board, "Checking", "--state", "working", "--name", "Codex", "--instance", "1"))
    assert json.loads(run("read", board)) == [sent]
    assert json.loads(run("team", board))[0]["task"] == "Checking"
    run("archive", board)
    assert json.loads(run("list")) == []
    run("reopen", board)
    assert json.loads(run("read", board, "--after", str(sent["id"]))) == []


def test_concurrent_writers_and_cursors(store):
    board = store.create("A", "Search")
    other = store.create("B", "Search")

    def post(i):
        return store.post(board, Sender("Codex", str(i % 4)), f"Run {i}", key=str(i))

    with ThreadPoolExecutor(max_workers=6) as pool:
        events = list(pool.map(post, range(PAGE + 7)))
        repeated = list(pool.map(post, [3] * 10))
    assert all(row == events[3] for row in repeated)
    assert store.path.stat().st_mode & 0o777 == 0o600
    first = store.read(board, 0)
    assert len(first) == PAGE
    assert first + store.read(board, first[-1]["id"]) == sorted(events, key=lambda row: row["id"])
    assert store.read(board, before=store.read(board)[0]["id"]) == first[:7]
    assert len(store.team(board)) == 4
    assert not store.read(other)
    with pytest.raises(ValueError):
        store.post(other, Sender("Codex", "1"), "Leak", reply_to=first[0]["id"])
    with pytest.raises(ValueError):
        store.post(board, Sender("Codex", "3"), "Conflict", key="3")


def test_local_writers_queue_while_readers_keep_the_last_commit(store, monkeypatch):
    board = store.create("A", "Queue")
    sender = Sender("Writer", "1")
    started = Event()
    connect = sqlite3.connect

    # Make contention deterministic without depending on a slow filesystem.
    def immediate(path, **options):
        options["timeout"] = 0
        return connect(path, **options)

    def post():
        started.set()
        return store.post(board, sender, "Second")

    monkeypatch.setattr(sqlite3, "connect", immediate)
    with ThreadPoolExecutor(max_workers=2) as pool:
        with store.database(write=True) as db:
            store._post(db, board, sender, "First")
            pending = pool.submit(post)
            assert started.wait(timeout=2)
            assert pool.submit(store.read, board).result(timeout=2) == []
        second = pending.result(timeout=2)
    first, last = store.read(board)
    assert first["text"] == "First" and last == second


def test_work_state_and_expiry(store, monkeypatch):
    monkeypatch.setattr("mdviewer.boards.time.time", lambda: 100)
    board = store.create("A", "Sprint", hours=1)
    worker = Sender("Devin", "work-2", team="Search")
    first = store.post(board, worker, "Fix indexing", state="working")
    store.post(board, worker, "How many shards?", reply_to=first["id"])
    member, = store.team(board)
    assert (member["state"], member["task"], member["total"]) == ("working", "Fix indexing", 2)
    grant = store.invite(board, worker)
    monkeypatch.setattr("mdviewer.boards.time.time", lambda: 3700)
    assert store.boards()[0]["closed"]
    for operation in (lambda: store.post(board, worker, "done"), lambda: store.remote(grant["token"], "team")):
        with pytest.raises(ValueError, match="archived"):
            operation()
    store.archive(board, False)
    assert len(store.read(board)) == 2


def test_http_scope_lifetime_and_validation(store):
    board = store.create("A", "Launch")
    other = store.create("B", "Hidden")
    sender = Sender("Hermes", "west", team="Docs")
    private = store.post(other, sender, "unrelated")
    grant = store.invite(board, sender)
    assert grant["token"].encode() not in store.path.read_bytes()
    assert "token" not in store.grants(board)[0]
    headers = {"Authorization": f'Bearer {grant["token"]}'}

    async def scenario():
        async with TestClient(TestServer(application(store))) as client:
            route = "/v1/messages"
            landing = await client.get("/")
            assert landing.status == 200 and "frame-ancestors 'none'" in landing.headers["Content-Security-Policy"]
            assert "Hidden" not in await landing.text()
            for url in ("/board.css", "/board.js", "/markveil.svg", "/Geist.woff2"):
                assert (await client.get(url)).status == 200
            assert (await client.get("/boards.sqlite3")).status == 404
            assert (await client.get(route)).status == 401
            assert (await client.get(route, headers={"Authorization": "Bearer " + "a" * 43})).status == 401
            for fields in ({"name": "human"}, {"board": other}, {"state": "fake"}, {"reply_to": private["id"]},
                           {"text": "x" * 1601}, {"text": " "}, {"text": "\ud800"}, {"key": {}},
                           {"reply_to": True}, {"reply_to": 2**65}):
                reply = await client.post(route, headers=headers, json={"text": "ok", **fields})
                assert reply.status == 400, fields
            assert (await client.post(route, headers=headers, json={"text": "z" * 33000})).status == 413
            local = store.post(board, Sender("Reader", "desk"), "Question")
            fields = {"text": "Check schema", "state": "blocked", "reply_to": local["id"], "key": "r1"}
            for _ in range(2):
                reply = await client.post(route, headers=headers, json=fields)
                assert reply.status == 200
            data = await (await client.get(route + f'?after={local["id"]}', headers=headers)).json()
            message, = data["messages"]
            assert message["reply_text"] == "Question"
            assert message["source"] == "http" and message["instance"] == "west"
            assert data["board"] == board
            team = await (await client.get("/v1/team", headers=headers)).json()
            assert len(team) == 2 and all(m["text"] != "unrelated" for m in team)
            store.revoke(board, grant["id"])
            assert (await client.get(route, headers=headers)).status == 401
    asyncio.run(scenario())


PARENT = {"id": "10", "guild_id": "90"}
THREADS = {"threads": [
    {"id": "20", "parent_id": "10", "name": "Sprint", "type": 11},
    {"id": "21", "parent_id": "10", "name": "Private", "type": 12},
    {"id": "22", "parent_id": "12", "name": "Other channel", "type": 11},
]}


def _discord_message(message_id, author, content):
    return {"id": str(message_id), "author": {"id": str(author), "username": "Muse", "bot": True},
            "content": content, "timestamp": "2026-01-01T12:00:00+00:00", "type": 0}


def test_discord_discovery_echo_replies_and_retry(store):
    local = store.create("A", "Sprint")
    store.post(local, Sender("You", "desk"), "Local only")
    incoming = [_discord_message(31, 8, "our echo"), _discord_message(30, 3, "[working] Review")]
    api = AsyncMock()
    api.request.side_effect = [THREADS, incoming]
    asyncio.run(sync(store, api, PARENT, "A", "8"))
    assert len(store.boards()) == 2
    board, = [b for b in store.boards() if b["thread"]]
    assert board["thread"] == "20" and board["cursor"] == "31"
    msg, = store.read(board["id"])
    assert msg["state"] == "working" and msg["kind"] == "bot"
    store.post(board["id"], Sender("You", "UI", "human"), "@everyone", reply_to=msg["id"])
    api.request.side_effect = [THREADS, incoming, DiscordError(429, 5)]
    with pytest.raises(DiscordError):
        asyncio.run(sync(store, api, PARENT, "A", "8"))
    assert next(b for b in store.boards() if b["thread"])["pending"] == 1
    sent = api.request.call_args.args
    assert sent[0] == "/channels/20/messages"
    assert sent[1]["message_reference"]["message_id"] == "30"
    assert sent[1]["allowed_mentions"]["parse"] == []
    api.request.side_effect = [THREADS, [], {"id": "32"}]
    asyncio.run(sync(store, api, PARENT, "A", "8"))
    assert api.request.call_args.args == sent
    reply = {**_discord_message(33, 3, "Reply"), "message_reference": {"message_id": "32"}}
    api.request.side_effect = [THREADS, [reply, _discord_message(32, 8, "own post")]]
    asyncio.run(sync(store, api, PARENT, "A", "8"))
    first, second, third = store.read(board["id"])
    assert third["reply_to"] == second["id"]
    store.archive(board["id"])
    api.request.side_effect = [THREADS]
    asyncio.run(sync(store, api, PARENT, "A", "8"))
    assert store.read(board["id"]) == [first, second, third]


@pytest.mark.parametrize("parent_type", [0, 15])
def test_discord_rest_creation_and_restart(store, monkeypatch, parent_type):
    from aiohttp import web
    from mdviewer import board_discord

    sent = []
    received = []

    async def discord(request):
        assert request.headers["Authorization"] == "Bot fake-token"
        if request.path == "/users/@me":
            return web.json_response({"id": "8", "bot": True})
        if request.path == "/channels/10":
            return web.json_response({**PARENT, "type": parent_type})
        if request.path == "/channels/10/threads":
            body = await request.json()
            assert body["name"] == "Sprint"
            if parent_type == 0:
                assert body["type"] == 11
            else:
                assert body["message"]["allowed_mentions"]["parse"] == []
            return web.json_response({"id": "20"}, status=201)
        if request.path == "/guilds/90/threads/active":
            return web.json_response(THREADS)
        assert request.path == "/channels/20/messages"
        if request.method == "GET":
            received.append(request.query["after"])
            return web.json_response([_discord_message(27, 9, "hello")])
        sent.append(await request.json())
        return web.json_response({"id": "28"})

    async def scenario():
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", discord)
        async with TestServer(app) as server:
            monkeypatch.setattr(board_discord, "API", str(server.make_url("/")).rstrip("/"))
            await board_discord._bridge(store, "10", "Atlas", "Sprint", True, "fake-token")
            board, = store.boards()
            store.post(board["id"], Sender("Grok", "test"), "sent")
            await board_discord._bridge(store, "10", "Atlas", None, True, "fake-token")
            assert received == ["19", "27"]
            assert len(sent) == 1 and sent[0]["content"].endswith("\nsent")
            assert store.boards()[0]["pending"] == 0
    asyncio.run(scenario())


def test_notification_board_can_resume_after_discord_inactivity(store, monkeypatch):
    board = store.create("Discord", "Alerts", channel="10", thread="20")
    store.post(board, Sender("Agent", "desk"), "Finished")
    api = AsyncMock()
    api.request.side_effect = [{"threads": []}]
    asyncio.run(sync(store, api, PARENT, "A", "8"))
    assert store.boards()[0]["pending"] == 1
    monkeypatch.setenv("MARKVEIL_NOTIFICATION_BOARD", board)
    api.request.side_effect = [{"threads": []}, [], {"id": "33"}]
    asyncio.run(sync(store, api, PARENT, "A", "8"))
    assert store.boards()[0]["pending"] == 0
    assert api.request.call_args.args[0] == "/channels/20/messages"


def test_conversation_metadata_alert_and_discord_embed(store):
    from mdviewer.board_discord import _outgoing
    from mdviewer.board_notice import link, origin
    board = store.create("Discord", "Alerts", channel="10", thread="20")
    info = dict(machine="desk", project="Atlas", chat="Color test", client="desktop",
                session="01234567-abcd-abcd-abcd-123456789abc")
    sender = Sender("Antigravity", "desk-1")
    post = store.post(board, sender, "Pick a color?", state="blocked", origin=info)
    alert, = store.alerts(board, 0)
    assert "text" not in alert and origin(alert) == info
    assert store.alerts(board, alert["id"]) == []
    row, = store.read(board)
    assert row == post
    payload = _outgoing(dict(row, reply_discord_id=None))
    embed, = payload["embeds"]
    assert embed["title"].startswith("Question") and embed["description"] == "Pick a color?"
    assert "Atlas" in embed["author"]["name"] and "Color test" in embed["footer"]["text"]
    assert embed["url"] == link(sender.name, info) and info["session"] not in embed["url"]
    assert payload["allowed_mentions"]["parse"] == []
    assert not link(sender.name, dict(info, session="../../bad"))
    assert not link("Other", info)
    with pytest.raises(ValueError):
        store.post(board, Sender("Codex", "remote", source="http"), "Test", origin=info)


def test_origin_migration_keeps_existing_posts(store):
    board = store.create("Test", "Legacy")
    store.post(board, Sender("User", "desk"), "Before upgrade")
    with store.database(write=True) as db:
        db.execute("ALTER TABLE messages DROP COLUMN origin")
    row, = store.read(board)
    assert row["text"] == "Before upgrade" and row["origin"] is None
