// GNOME can leave unlock-dialog before the screen shield finishes unlocking.
// Keep capture blocked until both have cleared, whichever changes last.
export function isLocked({sessionMode, screenShield}) {
    return sessionMode.isLocked || sessionMode.isGreeter || screenShield?.locked === true;
}

export function watchLock({sessionMode, screenShield}, changed) {
    const mode = sessionMode.connect('updated', changed);
    const shield = screenShield?.connect('locked-changed', changed);
    return () => {
        sessionMode.disconnect(mode);
        if (shield)
            screenShield.disconnect(shield);
    };
}
