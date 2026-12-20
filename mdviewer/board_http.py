"""Opt-in loopback relay. Each bearer identifies both a board and a participant."""

import asyncio
import json
import re
from pathlib import Path

from aiohttp import web


def application(store):
    app = web.Application(client_max_size=32 * 1024, handler_args={"auto_decompress": False})

    assets = Path(__file__).resolve().parent.parent / "assets"
    pages = {"/": assets / "boards/index.html", "/board.js": assets / "boards/board.js",
             "/board.css": assets / "boards/board.css", "/markveil.svg": assets / "icons/markveil.svg"}

    pages["/Geist.woff2"] = assets / "vendor/geist/Geist.woff2"

    async def page(request):
        return web.FileResponse(pages[request.path], headers={
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                                       "font-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
                                       "base-uri 'none'; form-action 'none'",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        })

    for url in pages:
        app.router.add_get(url, page)

    async def handle(request):
        auth = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", request.headers.get("Authorization", ""))
        if not auth:
            raise web.HTTPUnauthorized()
        fields = {}
        if request.method == "POST":
            if request.content_type != "application/json" or "Content-Encoding" in request.headers:
                raise web.HTTPUnsupportedMediaType()
            try:
                fields = json.loads((await request.read()).decode("utf-8"))
            except (ValueError, RecursionError):
                raise web.HTTPBadRequest(text="Expected JSON")
            if (not isinstance(fields, dict) or "text" not in fields
                    or fields.keys() - {"text", "state", "reply_to", "key"}):
                raise web.HTTPBadRequest(text="Send text and optional state, reply_to or key")
            operation = "post"
        elif request.path == "/v1/team":
            operation = "team"
        else:
            operation = "read"
            after = request.query.get("after")
            if after is not None and not re.fullmatch("[0-9]{1,19}", after):
                raise web.HTTPBadRequest(text="Invalid cursor")
            fields["after"] = int(after) if after is not None else None
        try:
            result = await asyncio.to_thread(store.remote, auth[1], operation, **fields)
        except PermissionError:
            raise web.HTTPUnauthorized()
        except UnicodeError:
            raise web.HTTPBadRequest(text="Invalid Unicode")
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc))
        except OSError:
            raise web.HTTPServiceUnavailable(text="Board storage unavailable")
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    app.router.add_get("/v1/messages", handle)
    app.router.add_post("/v1/messages", handle)
    app.router.add_get("/v1/team", handle)
    return app


def serve(store, port):
    if not 1 <= port <= 65535:
        raise ValueError("Choose a port from 1 to 65535")
    web.run_app(application(store), host="127.0.0.1", port=port, access_log=None)
