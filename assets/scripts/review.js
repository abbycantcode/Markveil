// Inline in the document bridge. All controls are outside the editable markup.
// A marker refers to a unique passage. Feedback stays in the GTK inspector.
function reviewLayer(root, open) {
    const layer = document.createElement("aside");
    layer.className = "mdv-review-layer";
    layer.setAttribute("aria-label", "Review comments");
    document.body.appendChild(layer);
    const marks = new Map();
    const highlights = window.CSS?.highlights;
    let pending = 0;
    let active = null;

    function focus(id) {
        highlights?.delete("mdv-review-focus");
        marks.get(active)?.button.classList.remove("active");
        active = id;
        const mark = marks.get(id);
        if (!mark) return;
        mark.button.classList.add("active");
        if (highlights && window.Highlight) {
            highlights.set("mdv-review-focus", new Highlight(mark.range));
        }
    }

    function position() {
        pending = 0;
        const width = document.documentElement.clientWidth;
        const edge = root.getBoundingClientRect().right - parseFloat(getComputedStyle(root).paddingRight);
        const size = Math.min(23, Math.floor(width - edge - 2));
        const x = Math.min(width - size - 1, Math.ceil(edge + 8));
        const pageHeight = document.documentElement.scrollHeight;
        const positions = [];
        for (const {button, range} of marks.values()) {
            const rect = range.getClientRects()[0];
            if (!rect || !rect.height || size < 16) {
                button.hidden = true;
                continue;
            }
            positions.push({button, y: rect.top + window.scrollY + (rect.height - size) / 2});
        }
        let bottom = 2;
        for (const {button, y} of positions.sort((a, b) => a.y - b.y)) {
            const top = Math.max(bottom, Math.round(y));
            button.hidden = top + size > pageHeight;
            button.style.cssText = "width:" + size + "px;height:" + size + "px;left:" + x + "px;top:" + top + "px";
            bottom = top + size + 3;
        }
    }

    function reflow() {
        if (!pending && marks.size) pending = requestAnimationFrame(position);
    }
    if (window.ResizeObserver) new ResizeObserver(reflow).observe(root);
    window.addEventListener("resize", reflow);
    root.addEventListener("toggle", reflow, true);
    root.addEventListener("load", reflow, true);

    function update(anchors) {
        layer.replaceChildren();
        marks.clear();
        focus(null);
        if (!anchors.length) return;
        const nodes = [];
        const text = [];
        let offset = 0;
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        while (walker.nextNode()) {
            const node = walker.currentNode;
            if (node.parentElement.closest("button, .code-header, .mermaid-header, .katex-mathml")) continue;
            text.push(node.data);
            nodes.push({node, offset});
            offset += node.length;
        }
        const body = text.join("");
        for (const [id, number, quote] of anchors) {
            const i = body.indexOf(quote);
            if (i < 0 || body.indexOf(quote, i + 1) !== -1) continue;
            const start = nodes.find(n => n.offset + n.node.length > i);
            const end = nodes.find(n => n.offset + n.node.length >= i + quote.length);
            const range = document.createRange();
            range.setStart(start.node, i - start.offset);
            range.setEnd(end.node, i + quote.length - end.offset);
            const button = document.createElement("button");
            button.className = "mdv-review-marker";
            button.type = "button";
            button.hidden = true;
            button.dataset.number = String(number);
            button.title = "Open review comment " + number;
            button.setAttribute("aria-label", button.title);
            button.addEventListener("click", () => {
                focus(id);
                open(id);
            });
            button.addEventListener("focus", () => focus(id));
            button.addEventListener("pointerenter", () => focus(id));
            button.addEventListener("pointerleave", () => {
                if (active === id && document.activeElement !== button) focus(null);
            });
            button.addEventListener("blur", () => {
                if (active === id) focus(null);
            });
            layer.appendChild(button);
            marks.set(id, {button, range});
        }
        reflow();
    }

    function reveal(id) {
        const mark = marks.get(id);
        const rect = mark?.range.getClientRects()[0];
        if (!rect?.height) return false;
        focus(id);
        window.scrollBy({top: rect.top - window.innerHeight * .4, behavior: scrollBehavior()});
        return true;
    }
    return {update, reveal};
}
