"""One explicitly started Discord bot bridge per dedicated parent channel."""

from __future__ import annotations

import asyncio
import os
import re
import sys
import time
from datetime import datetime
from hashlib import sha256

import aiohttp

from mdviewer import __version__
from mdviewer.board_notice import link, origin, subject
from mdviewer.boards import Archived, Sender, STATES, label

API = "https://discord.com/api/v10"
NO_MENTIONS = {"parse": [], "replied_user": False}


class DiscordError(OSError):
    def __init__(self, status, delay=10):
        super().__init__(f"Discord HTTP {status}. Check bot access, permissions and channel settings")
        self.status = status
        self.delay = delay


class Discord:
    def __init__(self, session):
        self.session = session
        self.next_request = 0

    async def request(self, path, payload=None):
        await asyncio.sleep(max(0, self.next_request - time.monotonic()))
        method = "GET" if payload is None else "POST"
        async with self.session.request(method, API + path, json=payload, allow_redirects=False) as response:
            # Space calls even across routes, and respect Discord's bucket and global delays.
            pause = 0.12
            if response.headers.get("X-RateLimit-Remaining") == "0":
                pause = max(pause, float(response.headers.get("X-RateLimit-Reset-After", 1)))
            self.next_request = time.monotonic() + pause
            if response.status == 429:
                delay = float(response.headers.get("Retry-After") or (await response.json())["retry_after"])
                raise DiscordError(429, max(1, delay))
            if not 200 <= response.status < 300:
                raise DiscordError(response.status)
            return await response.json()


def _clean(text, limit):
    return "".join(c for c in text if c.isprintable()).strip()[:limit]


def _receive(store, board, messages, bot_id):
    # Commit the cursor with the page. Re-reading a page after a crash is harmless.
    with store.database(write=True) as db:
        current = store._board(db, board["id"], active=True)
        last = int(current["cursor"])
        for item in sorted(messages, key=lambda m: int(m["id"])):
            if int(item["id"]) <= last:
                continue
            last = int(item["id"])
            if item["type"] not in (0, 19, 20, 23) or item["author"]["id"] == bot_id:
                continue
            text = item.get("content", "").replace("\x00", "").strip()
            if not text:
                text = ("[Attachment omitted]" if item.get("attachments") else
                        "[No text available • check the bot’s Message Content intent]")
            author = item["author"]
            name = _clean(author.get("global_name") or author["username"], 48) or "Discord"
            kind = "bot" if author.get("bot") or item.get("webhook_id") else "human"
            sender = Sender(name, author["id"], kind, "Discord", "discord")
            state = ""
            for candidate in STATES:
                prefix = f"[{candidate}] "
                if text.lower().startswith(prefix):
                    state, text = candidate, text[len(prefix):]
                    break
            parent = (item.get("message_reference") or {}).get("message_id")
            reply = db.execute("SELECT id FROM messages WHERE board=? AND discord_id=?",
                               (board["id"], parent)).fetchone()
            sent = datetime.fromisoformat(item["timestamp"].replace("Z", "+00:00"))
            store._post(db, board["id"], sender, text[:4000], discord_id=item["id"],
                        state=state, sent=int(sent.timestamp()), reply_to=reply[0] if reply else None)
        db.execute("UPDATE boards SET cursor=? WHERE id=?", (str(last), board["id"]))


def _outgoing(message):
    name = f'{message["name"]} · {message["instance"]}'
    state = f' [{message["state"]}]' if message["state"] else ""
    nonce = sha256(f'{message["board"]}/{message["id"]}'.encode()).hexdigest()[:24]
    payload = {
        "content": f'{name}{state}\n{message["text"]}',
        "allowed_mentions": NO_MENTIONS, "nonce": nonce, "enforce_nonce": True,
    }
    info = origin(message)
    if info:
        question = message["state"] == "blocked"
        title = subject(message["state"]) + "  ·  " + message["name"]
        embed = {
            "author": {"name": info["machine"] + "   /   " + info["project"]},
            "title": title,
            "description": message["text"],
            "color": 0xF0A337 if question else 0x32B68A,
            "footer": {"text": "Chat  ·  " + info["chat"]},
        }
        url = link(message["name"], info)
        if url:
            embed["url"] = url
            embed["title"] += "  ↗"
        payload.pop("content")
        payload["embeds"] = [embed]
    if message["reply_discord_id"]:
        payload["message_reference"] = {
            "message_id": message["reply_discord_id"], "fail_if_not_exists": False,
        }
    return payload


async def sync_thread(store, api, board, bot_id):
    path = f'/channels/{board["thread"]}/messages'
    after = int(board["cursor"]) or int(board["thread"]) - 1
    page = await api.request(f"{path}?after={after}&limit=100")
    if page:
        _receive(store, board, page, bot_id)
    # Never hold a database lock while waiting for Discord. Bound work per turn.
    for _ in range(10):
        with store.database() as db:
            store._board(db, board["id"], active=True)
            message = db.execute("""
                SELECT m.*, p.discord_id AS reply_discord_id FROM messages m
                LEFT JOIN messages p ON p.id=m.reply_to
                WHERE m.board=? AND m.discord_id IS NULL ORDER BY m.id LIMIT 1
            """, (board["id"],)).fetchone()
        if not message:
            return
        posted = await api.request(path, _outgoing(message))
        with store.database(write=True) as db:
            db.execute("UPDATE messages SET discord_id=? WHERE id=? AND discord_id IS NULL",
                       (posted["id"], message["id"]))


async def sync(store, api, parent, project, bot_id):
    data = await api.request(f'/guilds/{parent["guild_id"]}/threads/active')
    active = set()
    for thread in data["threads"]:
        if thread.get("parent_id") != parent["id"] or thread["type"] != 11:
            continue
        active.add(thread["id"])
        store.create(project, _clean(thread["name"], 100) or thread["id"],
                     channel=parent["id"], thread=thread["id"])
    errors = []
    for board in store.boards():
        if board["closed"] or board["channel"] != parent["id"] or not board["thread"]:
            continue
        # A new post wakes an unlocked, automatically archived Discord thread.
        if board["thread"] not in active and not (
            board["pending"] and board["id"] == os.getenv("MARKVEIL_NOTIFICATION_BOARD")
        ):
            continue
        try:
            await sync_thread(store, api, board, bot_id)
        except Archived:
            continue
        except DiscordError as exc:
            if exc.status in (401, 429):
                raise
            errors.append(f'{board["id"]}: {exc}')
    if errors:
        raise OSError("\n".join(errors))


async def _bridge(store, channel, project, create, once, token):
    headers = {"Authorization": f"Bot {token}",
               "User-Agent": f"DiscordBot (https://github.com/abbycantcode/Markveil, {__version__})"}
    async with aiohttp.ClientSession(headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as session:
        api = Discord(session)
        bot = await api.request("/users/@me")
        parent = await api.request(f"/channels/{channel}")
        if not bot.get("bot") or parent["type"] not in (0, 15):
            raise ValueError("Use a Discord bot and a dedicated text or forum channel")
        if create is not None:
            payload = {"name": label(create, "Thread name", 100)}
            if parent["type"] == 15:
                payload["message"] = {"content": "Board opened in Markveil.", "allowed_mentions": NO_MENTIONS}
            else:
                payload["type"] = 11
            created = await api.request(f"/channels/{channel}/threads", payload)
            print(store.create(project, create, channel=channel, thread=created["id"]), flush=True)
        while True:
            delay = 4
            try:
                await sync(store, api, parent, project, bot["id"])
            except (OSError, aiohttp.ClientError) as exc:
                if once or isinstance(exc, DiscordError) and exc.status == 401:
                    raise
                delay = getattr(exc, "delay", 15)
                print(f"Discord sync paused for {delay}s. {exc}", file=sys.stderr)
            if once:
                return
            await asyncio.sleep(delay)


def run(store, channel, project, create, once):
    token = os.environ.get("MARKVEIL_DISCORD_TOKEN", "").strip()
    if not token or not re.fullmatch(r"[0-9]{1,20}", channel):
        raise ValueError("Set MARKVEIL_DISCORD_TOKEN and supply a numeric parent channel ID")
    try:
        asyncio.run(_bridge(store, channel, label(project, "Project", 80), create, once, token))
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        raise OSError("Could not reach Discord. Check network access and retry") from exc
