"""Exercise the Shell lock watcher without a live desktop or real clipboard."""

import shutil
import subprocess
from pathlib import Path

import pytest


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
