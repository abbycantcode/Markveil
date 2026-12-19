"""Exercise the token-scoped relay in the WebKitGTK engine."""

import asyncio
import json
import time

import gi
import pytest

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import GLib, Gtk, WebKit2  # noqa: E402

from aiohttp.test_utils import TestServer  # noqa: E402

from mdviewer.board_http import application  # noqa: E402
from mdviewer.boards import BoardStore, Sender  # noqa: E402


@pytest.mark.skipif(not Gtk.init_check()[0], reason="GTK display required")
def test_relay_join_activity_and_reply(tmp_path):
    store = BoardStore(tmp_path / "boards.sqlite3")
    board = store.create("Atlas", "Synthetic rollout")
    agent = Sender("Reviewer", "test-a", team="Quality")
    bot = Sender("Tester", "test-b", kind="bot", team="Quality")
    first = store.post(board, agent, "Check <b>literal formatting</b>.", state="working")
    store.post(board, bot, "The sample passed.", state="done", reply_to=first["id"])
    grant = store.invite(board, Sender("Browser", "guest", kind="human", team="Release"))

    async def scenario():
        async with TestServer(application(store), host="127.0.0.1") as server:
            window = Gtk.Window()
            window.set_default_size(1060, 700)
            view = WebKit2.WebView()
            window.add(view)
            window.show_all()
            view.load_uri(str(server.make_url("/")))
            try:
                await _wait(lambda: not view.is_loading() and view.get_uri())
                await _eval(view, """
                    document.querySelector('#token').value = 'x'.repeat(43);
                    document.querySelector('#join').requestSubmit();
                """)
                await _check(view, "document.querySelector('#join-error').textContent.includes('invalid')")
                await _eval(view, f"""
                    document.querySelector('#token').value = {json.dumps(grant["token"])};
                    document.querySelector('#join').requestSubmit();
                """)
                await _check(view, "document.querySelector('#participant-count').textContent === '2'")
                assert await _eval(view, """!document.querySelector('#activity').hidden &&
                    document.querySelectorAll('article').length === 2 &&
                    !document.querySelector('article b') &&
                    document.querySelector('article p').textContent.includes('<b>literal formatting</b>')""") == "true"

                window.resize(390, 700)
                await _check(view, "innerWidth === 390 && document.querySelector('#activity').hidden")
                await _eval(view, "document.querySelector('#activity-toggle').click()")
                assert await _eval(view, "document.querySelector('#conversation').hidden") == "true"
                await _eval(view, """
                    document.querySelector('#graph').dispatchEvent(new KeyboardEvent('keydown', {key: 'Home'}));
                    document.querySelector('#show-post').click();
                """)
                assert await _eval(view, """!document.querySelector('#conversation').hidden &&
                    document.activeElement.matches('article.highlighted') &&
                    document.activeElement.querySelector('strong').textContent === 'Reviewer'""") == "true"

                await _eval(view, """
                    document.querySelector('article summary').click();
                    document.querySelector('article details button').click();
                    const draft = document.querySelector('#text');
                    draft.value = 'Confirmed in the browser.';
                    draft.dispatchEvent(new Event('input'));
                    document.querySelector('#state').value = 'done';
                    draft.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', ctrlKey: true}));
                """)
                await _check(view, "document.querySelectorAll('article').length === 3")
                result = store.read(board)[-1]
                assert result["text"] == "Confirmed in the browser." and result["state"] == "done"
                assert result["source"] == "http" and result["reply_to"] == first["id"]

                assert await _eval(view, "document.documentElement.scrollWidth === innerWidth") == "true"
                await _eval(view, "document.querySelector('#leave').click()")
                await _check(view, "!document.querySelector('#join-view').hidden && document.querySelector('#board').hidden")
            finally:
                window.destroy()

    asyncio.run(scenario())


async def _wait(condition):
    deadline = time.monotonic() + 8
    context = GLib.MainContext.default()
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        if condition():
            return
        await asyncio.sleep(.015)
    raise AssertionError("Timed out waiting for GTK or WebKit")


async def _eval(view, script):
    result = asyncio.get_running_loop().create_future()

    def complete(webview, task, _data):
        try:
            result.set_result(webview.evaluate_javascript_finish(task).to_string())
        except GLib.Error as exc:
            result.set_exception(exc)

    view.evaluate_javascript(script, -1, None, None, None, complete, None)
    await _wait(result.done)
    return result.result()


async def _check(view, expression):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        try:
            if await _eval(view, expression) == "true":
                return
        except GLib.Error:
            if not view.is_loading():
                raise
        await asyncio.sleep(.035)
    raise AssertionError(expression)
