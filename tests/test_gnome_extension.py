"""Exercise GNOME Shell signal handlers without a live desktop or real clipboard."""

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="requires Node.js")
def test_clipboard_owner_exit_does_not_repeat_a_copy():
    module = Path(__file__).resolve().parents[1] / "extensions/clipboard-history@markveil/clipboardOwner.js"
    subprocess.run(
        ["node", "--input-type=module"],
        input=module.read_text(encoding="utf-8") + """
import assert from 'node:assert/strict';

const clipboard = 1;
class Memory {}
const meta = {SelectionType: {SELECTION_CLIPBOARD: clipboard}, SelectionSourceMemory: Memory};
const before = new Set();
const after = new Set();
const selection = {
    connect(name, fn) { before.add(fn); return fn; },
    connect_after(name, fn) { after.add(fn); return fn; },
    disconnect(fn) { before.delete(fn); after.delete(fn); },
};
function emit(type, source, saved = false) {
    for (const fn of before) fn(selection, type, source);
    // Mutter's earlier after-handler replaces a departing owner synchronously.
    if (saved) emit(type, new Memory());
    for (const fn of after) fn(selection, type, source);
}
const changes = [];
const stop = watchClipboard(selection, meta, source => changes.push(source));
const first = {text: 'repeat'};
const second = {text: 'repeat'};
emit(0, first);
emit(clipboard, first);
emit(clipboard, null, true);
assert.deepEqual(changes, [first]);
emit(clipboard, second);
emit(clipboard, null, true);
assert.deepEqual(changes, [first, second]);
// A real clear and an independent Shell copy must still reach the observer.
emit(clipboard, null);
const direct = new Memory();
emit(clipboard, direct);
assert.deepEqual(changes, [first, second, null, direct]);
stop();
assert.equal(before.size + after.size, 0);
""",
        text=True, check=True, timeout=10,
    )


@pytest.mark.skipif(not shutil.which("node"), reason="requires Node.js")
def test_unlock_waits_for_both_shell_signals():
    module = Path(__file__).resolve().parents[1] / "extensions/clipboard-history@markveil/sessionLock.js"
    subprocess.run(
        ["node", "--input-type=module"],
        input=module.read_text(encoding="utf-8") + """
import assert from 'node:assert/strict';
import {EventEmitter} from 'node:events';

class Signals extends EventEmitter {
    connect(name, fn) { this.on(name, fn); return {name, fn}; }
    disconnect({name, fn}) { this.off(name, fn); }
}
const sessionMode = new Signals();
const screenShield = new Signals();
const shell = {sessionMode, screenShield};
const mode = locked => { sessionMode.isLocked = locked; sessionMode.emit('updated'); };
const shield = locked => { screenShield.locked = locked; screenShield.emit('locked-changed'); };

for (const [first, last] of [[mode, shield], [shield, mode]]) {
    const states = [];
    const stop = watchLock(shell, () => states.push(isLocked(shell)));
    mode(true);
    shield(true);
    first(false);
    last(false);
    assert.deepEqual(states, [true, true, true, false]);
    stop();
    assert.equal(screenShield.listenerCount('locked-changed'), 0);
    assert.equal(sessionMode.listenerCount('updated'), 0);
}

const stop = watchLock({sessionMode}, () => {});
sessionMode.isGreeter = true;
assert.equal(isLocked({sessionMode}), true);
stop();
""",
        text=True, check=True, timeout=10,
    )
