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
from mdviewer.themes import THEMES  # noqa: E402


COLOR_SCHEME = "gtk-application-prefer-dark-theme"
MODE = "matchMedia('(prefers-color-scheme: dark)').matches"


@pytest.mark.skipif(not Gtk.init_check()[0], reason="GTK display required")
def test_relay_join_activity_and_reply(tmp_path, monkeypatch):
    # GTK_THEME can pin the WebKit media query regardless of prefer-dark.
    # Let this test exercise both real variants even on a forced-dark desktop.
    monkeypatch.delenv("GTK_THEME", raising=False)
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
            settings = Gtk.Settings.get_default()
            prefer_dark = settings.get_property(COLOR_SCHEME)
            theme_name = settings.get_property("gtk-theme-name")
            settings.set_property("gtk-theme-name", "Adwaita")
            settings.set_property(COLOR_SCHEME, False)
            view.load_uri(str(server.make_url("/")))
            try:
                await _wait(lambda: not view.is_loading() and view.get_uri())
                await _check(view, f"!{MODE} && document.querySelector('#theme').value === 'auto'")
                await _assert_palette(view, "folio")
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
                await _verify_threads_and_activity(window, view)
                await _verify_resize_and_roster(window, view)
                await _verify_editions(view)
                await _set_edition(view, "auto")
                settings.set_property(COLOR_SCHEME, True)
                await _check(view, MODE)
                await _assert_palette(view, "tokyo-night", chart=True)
                await _set_edition(view, "rose-pine")
                settings.set_property(COLOR_SCHEME, False)
                await _check(view, f"!{MODE}")
                await _assert_palette(view, "rose-pine", chart=True)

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
                await _check(view, """!document.querySelector('#join-view').hidden &&
                    document.querySelector('#board').hidden && document.querySelector('#theme').value === 'rose-pine'""")
                await _assert_palette(view, "rose-pine")
            finally:
                settings.set_property(COLOR_SCHEME, prefer_dark)
                settings.set_property("gtk-theme-name", theme_name)
                window.destroy()

    asyncio.run(scenario())


async def _verify_threads_and_activity(window, view):
    await _eval(view, """
        document.querySelector('#text').value = 'Draft for this board';
        document.querySelector('article .reply-count').click();
    """)
    await _check(view, """document.querySelector('#replies').open &&
        document.querySelector('#responses .excerpt').textContent === 'The sample passed.'""")
    await _eval(view, "document.querySelector('#responses button').click()")
    await _check(view, """!document.querySelector('#replies').open &&
        document.activeElement.matches('article.highlighted') &&
        document.activeElement.querySelector('strong').textContent === 'Tester'""")
    await _eval(view, "document.querySelector('#expand-activity').click()")
    await _check(view, """document.querySelector('#conversation').hidden &&
        document.querySelector('#divider').hidden && document.activeElement.id === 'graph' &&
        document.querySelectorAll('#lanes .avatar').length === 2 &&
        document.querySelector('#post-index').textContent === 'Post 2 of 2'""")
    window.resize(320, 620)
    await _check(view, """innerWidth === 320 && document.documentElement.scrollWidth === 320 &&
        document.querySelector('#activity').offsetWidth <= 320""")
    await _eval(view, "document.querySelector('#previous-post').click()")
    await _check(view, """document.querySelector('#detail-text').textContent === 'Check <b>literal formatting</b>.' &&
        !document.querySelector('#detail-text b')""")
    await _eval(view, "document.querySelector('#show-post').click()")
    await _check(view, """document.querySelector('#activity').hidden &&
        document.querySelector('#text').value === 'Draft for this board' &&
        document.activeElement.querySelector('strong')?.textContent === 'Reviewer'""")
    window.resize(1060, 700)
    await _check(view, "innerWidth === 1060 && !document.querySelector('#divider').hidden")
    await _eval(view, """
        document.querySelector('#expand-activity').click();
        document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}));
    """)
    await _check(view, """!document.querySelector('#conversation').hidden &&
        document.activeElement.id === 'activity-toggle'""")


async def _verify_resize_and_roster(window, view):
    await _check(view, "document.querySelector('#divider').offsetWidth > 0")
    await _check(view, "document.querySelector('.member summary .avatar i') !== null")
    await _eval(view, """
        document.querySelector('.member summary').click();
        const handle = document.querySelector('#divider');
        handle.focus();
        handle.dispatchEvent(new KeyboardEvent('keydown', {key: 'End'}));
    """)
    await _check(view, "document.querySelector('#activity').offsetWidth === 520")
    await _eval(view, """
        document.querySelector('#divider').dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight'}))
    """)
    await _check(view, """document.querySelector('#activity').offsetWidth === 508 &&
        document.querySelector('#divider').getAttribute('aria-valuenow') === '508'""")
    window.resize(750, 700)
    await _check(view, """innerWidth === 750 && document.querySelector('#conversation').offsetWidth >= 400 &&
        document.querySelector('#activity').offsetWidth < 400""")
    window.resize(320, 610)
    await _check(view, """innerWidth === 320 && document.querySelector('#divider').hidden &&
        document.documentElement.scrollWidth === innerWidth""")
    window.resize(1060, 700)
    await _check(view, """document.querySelector('#activity').offsetWidth === 508 &&
        document.querySelector('.member').open""")
    await _eval(view, "document.querySelector('#divider').dispatchEvent(new MouseEvent('dblclick'))")
    await _check(view, "document.querySelector('#activity').offsetWidth < 400")


async def _verify_editions(view):
    expected = [["auto", "Automatic"], *[[key, theme.name] for key, theme in THEMES.items()]]
    actual = await _eval(view, "JSON.stringify([...document.querySelector('#theme').options].map(o => [o.value, o.text]))")
    assert json.loads(actual) == expected
    for key in THEMES:
        await _set_edition(view, key)
        await _assert_palette(view, key, chart=True)


async def _set_edition(view, theme_id):
    await _eval(view, f"""(() => {{
        const select = document.querySelector('#theme');
        select.value = {json.dumps(theme_id)};
        select.dispatchEvent(new Event('change'));
    }})()""")


async def _assert_palette(view, theme_id, *, chart=False):
    theme = THEMES[theme_id]
    style = await _eval(view, """
        JSON.stringify((() => {
            const style = getComputedStyle(document.documentElement);
            return [style.getPropertyValue('--canvas').trim(), style.getPropertyValue('--accent').trim(), style.colorScheme];
        })())
    """)
    assert json.loads(style) == [theme.bg, theme.accent, "dark" if theme.is_dark else "light"]
    if chart:
        expected = [*bytes.fromhex(theme.note_fg[1:]), 255]
        await _check(view, f"""(() => {{
            const canvas = document.querySelector('#graph');
            const pixel = canvas.getContext('2d').getImageData(9 * devicePixelRatio, 12.5 * devicePixelRatio, 1, 1);
            return JSON.stringify([...pixel.data]) === '{json.dumps(expected, separators=(',', ':'))}';
        }})()""")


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
