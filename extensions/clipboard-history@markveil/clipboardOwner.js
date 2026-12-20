// Mutter keeps a copy when a Wayland clipboard owner exits. Its after-handler
// emits a nested memory owner while the outer "no owner" signal is still
// running. That handoff preserves the current offer, including its exclusions.
export function watchClipboard(selection, Meta, changed) {
    const clipboard = Meta.SelectionType.SELECTION_CLIPBOARD;
    let clearing = false;
    const before = selection.connect('owner-changed', (_selection, type, source) => {
        if (type !== clipboard)
            return;
        if (!source) {
            clearing = true;
            return;
        }
        const takeover = clearing && source instanceof Meta.SelectionSourceMemory;
        clearing = false;
        if (!takeover)
            changed(source);
    });
    const after = selection.connect_after('owner-changed', (_selection, type, source) => {
        if (type === clipboard && !source && clearing) {
            clearing = false;
            changed(null);
        }
    });
    return () => {
        selection.disconnect(before);
        selection.disconnect(after);
    };
}
