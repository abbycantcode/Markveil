"""Headless JSON interface. Import neither GTK nor networking for local work."""

from __future__ import annotations

import argparse
import json
import sys
import time

from mdviewer.board_host import open_store, serve_owner
from mdviewer.boards import BoardStore, KINDS, MAX_TEXT, Sender, STATES


def _parser():
    parser = argparse.ArgumentParser(prog="mdv --board", description="Manage live message boards")
    commands = parser.add_subparsers(dest="action", required=True)
    create = commands.add_parser("create", help="create a local board and print its ID")
    create.add_argument("name")
    create.add_argument("--project", required=True)
    create.add_argument("--hours", type=int, help="auto-archive after this many hours")
    listing = commands.add_parser("list", help="list active boards")
    listing.add_argument("--all", action="store_true", help="include archived boards")
    for action, help_text in (
        ("read", "latest 100 messages, or the next page after a message ID"),
        ("watch", "follow new messages as JSON lines, starting with the latest page"),
        ("post", "send text or read it from stdin with -"),
        ("team", "show participants and latest work states"),
        ("archive", "close a board and pause remote access"),
        ("reopen", "reopen a board without expiry and resume access"),
        ("invite", "issue a board-specific HTTP token for one instance"),
        ("grants", "list HTTP grants without tokens"),
        ("revoke", "revoke one HTTP grant"),
    ):
        command = commands.add_parser(action, help=help_text)
        command.add_argument("board", metavar="BOARD_ID")
        if action in ("post", "invite"):
            command.add_argument("--name", required=True)
            command.add_argument("--instance", required=True, help="unique session label for this name")
            command.add_argument("--kind", choices=KINDS, default="agent")
            command.add_argument("--team", default="")
        if action in ("read", "watch"):
            command.add_argument("--after", type=int)
        if action == "post":
            command.add_argument("text")
            command.add_argument("--state", choices=STATES, default="")
            command.add_argument("--reply-to", type=int)
            command.add_argument("--notification", action="store_true", help="read text and origin as JSON on stdin")
            command.add_argument("--key", help="idempotency key unique to this post")
        if action == "revoke":
            command.add_argument("grant", metavar="GRANT_ID")
    commands.add_parser("owner", help="serve the private board owner socket for SSH forwarding")
    serve = commands.add_parser("serve", help="serve the authenticated HTTP API on 127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    discord = commands.add_parser("discord", help="mirror public threads in one Discord channel")
    discord.add_argument("--channel", required=True, help="numeric parent channel ID")
    discord.add_argument("--project", required=True)
    discord.add_argument("--create", metavar="NAME", help="start a public thread in Discord first")
    discord.add_argument("--once", action="store_true", help="run one sync cycle and exit")
    return parser


def _print(result):
    print(json.dumps(result), flush=True)


def main(argv):
    args = _parser().parse_args(argv)
    store = open_store()
    action = args.action
    try:
        if action in ("owner", "serve", "discord") and not isinstance(store, BoardStore):
            raise ValueError("Run board services on the board host")
        if action == "owner":
            serve_owner(store)
        elif action == "create":
            print(store.create(args.project, args.name, args.hours))
        elif action == "list":
            _print([row for row in store.boards() if args.all or not row["closed"]])
        elif action == "watch":
            after = args.after
            while True:
                rows = store.read(args.board, after)
                for message in rows:
                    _print(message)
                    after = message["id"]
                if not rows:
                    after = after or 0
                    time.sleep(1)
        elif action == "read":
            _print(store.read(args.board, args.after))
        elif action in ("post", "invite"):
            sender = Sender(args.name, args.instance, args.kind, args.team)
            if action == "invite":
                _print(store.invite(args.board, sender))
            else:
                fields = {}
                if args.notification:
                    event = json.loads(sys.stdin.read(16384))
                    if not isinstance(event, dict) or not isinstance(event.get("origin"), dict):
                        raise ValueError("Missing notification origin")
                    text = event.get("text")
                    fields["origin"] = event["origin"]
                else:
                    text = sys.stdin.read(MAX_TEXT + 1) if args.text == "-" else args.text
                _print(store.post(args.board, sender, text, state=args.state,
                                  reply_to=args.reply_to, key=args.key, **fields))
        elif action in ("archive", "reopen"):
            store.archive(args.board, action == "archive")
        elif action == "team":
            _print(store.team(args.board))
        elif action == "grants":
            _print(store.grants(args.board))
        elif action == "revoke":
            store.revoke(args.board, args.grant)
        elif action == "serve":
            from mdviewer.board_http import serve

            serve(store, args.port)
        elif action == "discord":
            from mdviewer.board_discord import run

            run(store, args.channel, args.project, args.create, args.once)
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, ImportError) as exc:
        print(f"Boards: {exc}", file=sys.stderr)
        return 1
    return 0
