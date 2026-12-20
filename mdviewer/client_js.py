"""Client-side JavaScript generator for the WebKit2 document view in Markveil.

Provides offline KaTeX math rendering, strict-security Mermaid rendering with zoom/SVG
copy controls, code-block copy headers, heading anchor links, interactive task
checkboxes, throttled scroll/heading sync, selection review-comment pill, Vim
navigation, and deterministic scroll/section/watch-follow restoration.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from mdviewer.themes import get_mermaid_theme_vars, is_dark_theme, resolve_theme_id


def _js_json(value: object) -> str:
    """Serialize a Python value as script-safe JSON (escaping </ sequences)."""
    return json.dumps(value, ensure_ascii=True).replace("</", "<\\/")


@lru_cache(maxsize=1)
def _review_script() -> str:
    path = Path(__file__).resolve().parents[1] / "assets" / "scripts" / "review.js"
    return path.read_text(encoding="utf-8")


def get_client_js(
    vim_enabled: bool = True,
    initial_scroll_ratio: float = 0.0,
    initial_section: str | None = None,
    follow_changed: bool = False,
    theme_id: str = "folio",
    custom_layout: bool = False,
) -> str:
    """Return the inline client-side JS bundle configured for the active view."""
    resolved_theme = resolve_theme_id(theme_id)
    clamped_ratio = max(0.0, min(1.0, float(initial_scroll_ratio or 0.0)))
    mermaid_vars = get_mermaid_theme_vars(resolved_theme)
    dark_flag = is_dark_theme(resolved_theme)

    config_json = _js_json(
        {
            "vimEnabled": bool(vim_enabled),
            "initialScrollRatio": clamped_ratio,
            "initialSection": initial_section or "",
            "followChanged": bool(follow_changed),
            "customLayout": custom_layout,
            "themeId": resolved_theme,
            "isDark": dark_flag,
            "mermaidThemeVariables": mermaid_vars,
        }
    )

    return f"""\
(function() {{
    "use strict";

    var CONFIG = {config_json};
    var userScrolled = false;
    var restoredInitialView = false;
    var documentHeadings = null;
    var topLevelHeadings = true;
    var previewToken = document.currentScript.nonce;
    var paragraphRevision = 0;

    function postToGtk(payload) {{
        try {{
            if (
                window.webkit &&
                window.webkit.messageHandlers &&
                window.webkit.messageHandlers.mdv &&
                typeof window.webkit.messageHandlers.mdv.postMessage === "function"
            ) {{
                window.webkit.messageHandlers.mdv.postMessage(JSON.stringify(payload));
                return true;
            }}
        }} catch (err) {{
            console.error("mdv bridge error:", err);
        }}
        return false;
    }}

    function escapeHtml(str) {{
        return String(str)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }}

    function prefersReducedMotion() {{
        return Boolean(
            window.matchMedia &&
            window.matchMedia("(prefers-reduced-motion: reduce)").matches
        );
    }}

    function scrollBehavior() {{
        return prefersReducedMotion() ? "auto" : "smooth";
    }}

    function fallbackCopy(text) {{
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "readonly");
        ta.style.position = "fixed";
        ta.style.left = "-9999px";
        ta.style.top = "0";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        try {{
            document.execCommand("copy");
        }} catch (_e) {{}}
        document.body.removeChild(ta);
    }}

    function copyText(text, onDone) {{
        if (postToGtk({{ type: "copy-text", text: text }})) {{
            if (onDone) onDone();
            return;
        }}
        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {{
            navigator.clipboard.writeText(text).then(
                function() {{
                    if (onDone) onDone();
                }},
                function() {{
                    fallbackCopy(text);
                    if (onDone) onDone();
                }}
            );
        }} else {{
            fallbackCopy(text);
            if (onDone) onDone();
        }}
    }}

    function cleanHeadingText(headingEl) {{
        if (!headingEl) return "";
        var clone = headingEl.cloneNode(true);
        clone.querySelectorAll(".heading-anchor").forEach(function(btn) {{
            btn.remove();
        }});
        return (clone.textContent || "").replace(/\\s+/g, " ").trim();
    }}

    function slugifyText(text) {{
        return String(text || "")
            .toLowerCase()
            .trim()
            .replace(/[^a-z0-9\\s_-]/g, "")
            .replace(/\\s+/g, "-");
    }}

    function getDocumentHeadings() {{
        if (documentHeadings) return documentHeadings;
        var root = document.querySelector(".markdown-container") || document.body;
        var list = root.querySelectorAll("h1, h2, h3, h4, h5, h6");
        var out = [];
        topLevelHeadings = true;
        list.forEach(function(el) {{
            if (el.closest(".front-matter-card, .mermaid-error, .diff-container")) {{
                return;
            }}
            if (el.parentElement !== root) topLevelHeadings = false;
            out.push(el);
        }});
        documentHeadings = out;
        return documentHeadings;
    }}

    /* ---------------------------------------------------------------------
     * 1. KaTeX Rendering
     * ------------------------------------------------------------------- */
    function renderMath() {{
        if (window.katex && typeof window.katex.render === "function") {{
            document.querySelectorAll(".katex-display-math:not(.rendered)").forEach(function(el) {{
                var tex = el.getAttribute("data-math") || el.textContent || "";
                tex = tex.replace(/^\\$\\$|\\$\\$$/g, "").trim();
                try {{
                    window.katex.render(tex, el, {{ displayMode: true, throwOnError: false }});
                    el.classList.add("rendered");
                }} catch (_e) {{}}
            }});
            document.querySelectorAll(".katex-inline-math:not(.rendered)").forEach(function(el) {{
                var tex = el.getAttribute("data-math") || el.textContent || "";
                tex = tex.replace(/^\\$|\\$$/g, "").trim();
                try {{
                    window.katex.render(tex, el, {{ displayMode: false, throwOnError: false }});
                    el.classList.add("rendered");
                }} catch (_e) {{}}
            }});
        }}
        if (typeof window.renderMathInElement === "function") {{
            try {{
                window.renderMathInElement(document.body, {{
                    delimiters: [
                        {{ left: "$$", right: "$$", display: true }},
                        {{ left: "\\\\[", right: "\\\\]", display: true }},
                        {{ left: "$", right: "$", display: false }},
                        {{ left: "\\\\(", right: "\\\\)", display: false }}
                    ],
                    throwOnError: false,
                    ignoredTags: ["script", "noscript", "style", "textarea", "pre", "code"],
                    ignoredClasses: [
                        "katex",
                        "katex-block",
                        "katex-display-math",
                        "katex-inline-math",
                        "mermaid",
                        "mermaid-container",
                        "diff-container",
                        "json-tree"
                    ]
                }});
            }} catch (err) {{
                console.error("KaTeX auto-render error:", err);
            }}
        }}
    }}

    /* ---------------------------------------------------------------------
     * 2. Mermaid Rendering (securityLevel: "strict") + Hover Zoom Toolbar
     * ------------------------------------------------------------------- */
    function renderMermaidError(el, code, err) {{
        el.classList.add("has-error");
        var msg = (err && err.message) ? err.message : String(err);
        document.querySelectorAll('svg[id^="dmermaid"], [id^="dmermaid"]').forEach(function(r) {{
            r.remove();
        }});
        el.innerHTML =
            '<div class="mermaid-error">' +
            '<div class="mermaid-error-header">Diagram Syntax Error</div>' +
            '<div class="mermaid-error-msg">' + escapeHtml(msg) + '</div>' +
            '<details class="mermaid-error-details"><summary>Diagram Source</summary>' +
            '<pre class="mermaid-error-code">' + escapeHtml(code) + '</pre></details>' +
            '</div>';
    }}

    function attachMermaidToolbar(el) {{
        var container = el.closest(".mermaid-container");
        if (!container || container.querySelector(".mermaid-toolbar")) return;

        var header = container.querySelector(".mermaid-header");
        if (!header) {{
            header = document.createElement("div");
            header.className = "mermaid-header";
            var label = document.createElement("span");
            label.textContent = "Mermaid diagram";
            header.appendChild(label);
            container.insertBefore(header, container.firstChild);
        }}

        var toolbar = document.createElement("div");
        toolbar.className = "mermaid-toolbar";
        toolbar.setAttribute("role", "toolbar");
        toolbar.setAttribute("aria-label", "Diagram controls");

        var svg = el.querySelector("svg");
        if (!svg) return;
        var viewport = el.closest(".mermaid-viewport");
        var nativeWidth = svg.viewBox.baseVal.width || svg.getBoundingClientRect().width || 600;
        var originalWidth = svg.style.width;
        var originalMax = svg.style.maxWidth;
        var scale = null;  // Fit the viewport until the user explicitly zooms.

        function updateZoom() {{
            var actual = svg.getBoundingClientRect().width / nativeWidth;
            if (!actual) return;
            var percent = Math.round(100 * actual);
            resetBtn.textContent = percent + "%";
            resetBtn.setAttribute("aria-label", "Reset diagram zoom, currently " + percent + "%");
            zoomOutBtn.disabled = percent <= 50 && (scale === null || actual <= el.clientWidth / nativeWidth);
            zoomInBtn.disabled = percent >= 250;
            if (viewport) viewport.tabIndex = viewport.scrollWidth > viewport.clientWidth ? 0 : -1;
        }}

        function applyScale(step) {{
            if (step === 0) {{
                scale = null;
                svg.style.width = originalWidth;
                svg.style.maxWidth = originalMax;
                if (viewport) viewport.scrollLeft = 0;
            }} else {{
                // A long flowchart may initially fit at less than 10%. Always
                // let the reader reach 100% of the original drawing or higher.
                var fit = Math.min(1, el.clientWidth / nativeWidth);
                var current = scale === null ? svg.getBoundingClientRect().width / nativeWidth : scale;
                var target = Math.round((current + step) * 100) / 100;
                scale = Math.max(Math.min(fit, 0.5), Math.min(2.5, target));
                svg.style.maxWidth = "none";
                svg.style.width = (nativeWidth * scale) + "px";
            }}
            updateZoom();
        }}

        var zoomOutBtn = document.createElement("button");
        zoomOutBtn.type = "button";
        zoomOutBtn.className = "mermaid-toolbar-btn";
        zoomOutBtn.textContent = "−";
        zoomOutBtn.title = "Zoom out diagram";
        zoomOutBtn.setAttribute("aria-label", "Zoom out diagram");
        zoomOutBtn.addEventListener("click", function() {{ applyScale(-0.15); }});

        var resetBtn = document.createElement("button");
        resetBtn.type = "button";
        resetBtn.className = "mermaid-toolbar-btn";
        resetBtn.textContent = "100%";
        resetBtn.title = "Reset zoom to fit the diagram";
        resetBtn.setAttribute("aria-label", "Reset diagram zoom");
        resetBtn.addEventListener("click", function() {{ applyScale(0); }});

        var zoomInBtn = document.createElement("button");
        zoomInBtn.type = "button";
        zoomInBtn.className = "mermaid-toolbar-btn";
        zoomInBtn.textContent = "+";
        zoomInBtn.title = "Zoom in diagram";
        zoomInBtn.setAttribute("aria-label", "Zoom in diagram");
        zoomInBtn.addEventListener("click", function() {{ applyScale(0.15); }});

        var copySvgBtn = document.createElement("button");
        copySvgBtn.type = "button";
        copySvgBtn.className = "mermaid-toolbar-btn";
        copySvgBtn.textContent = "Copy SVG";
        copySvgBtn.title = "Copy diagram SVG markup";
        copySvgBtn.setAttribute("aria-label", "Copy diagram SVG markup");
        copySvgBtn.addEventListener("click", function() {{
            var serializer = new XMLSerializer();
            var copy = svg.cloneNode(true);
            copy.style.width = originalWidth;
            copy.style.maxWidth = originalMax;
            var svgMarkup = serializer.serializeToString(copy);
            copyText(svgMarkup, function() {{
                copySvgBtn.classList.add("copied");
                copySvgBtn.textContent = "Copied";
                setTimeout(function() {{
                    copySvgBtn.classList.remove("copied");
                    copySvgBtn.textContent = "Copy SVG";
                }}, 1500);
            }});
        }});

        toolbar.appendChild(zoomOutBtn);
        toolbar.appendChild(resetBtn);
        toolbar.appendChild(zoomInBtn);
        toolbar.appendChild(copySvgBtn);
        header.appendChild(toolbar);
        updateZoom();
        window.addEventListener("resize", updateZoom, {{ passive: true }});
    }}

    function renderMermaidDiagrams() {{
        if (!window.mermaid || typeof window.mermaid.initialize !== "function") {{
            return Promise.resolve();
        }}
        window.mermaid.initialize({{
            startOnLoad: false,
            theme: "base",
            securityLevel: "strict",
            fontFamily: CONFIG.mermaidThemeVariables.fontFamily,
            themeVariables: CONFIG.mermaidThemeVariables
        }});

        var items = document.querySelectorAll(".mermaid:not(.rendered)");
        var tasks = [];
        items.forEach(function(el, idx) {{
            var rawCode = el.getAttribute("data-source") || el.textContent.trim();
            var id = "mermaid-chart-" + Date.now() + "-" + idx;
            try {{
                var p = Promise.resolve(window.mermaid.render(id, rawCode))
                    .then(function(res) {{
                        el.innerHTML = res.svg;
                        el.classList.add("rendered");
                        attachMermaidToolbar(el);
                    }})
                    .catch(function(err) {{
                        console.error("Mermaid render error:", err);
                        renderMermaidError(el, rawCode, err);
                    }});
                tasks.push(p);
            }} catch (syncErr) {{
                console.error("Mermaid sync error:", syncErr);
                renderMermaidError(el, rawCode, syncErr);
            }}
        }});
        return Promise.all(tasks);
    }}

    /* ---------------------------------------------------------------------
     * 3. Code Block Headers & Copy Button
     * ------------------------------------------------------------------- */
    function formatLangName(lang) {{
        if (!lang || lang === "code" || lang === "text" || lang === "plain") return "CODE";
        var map = {{
            "js": "JavaScript", "javascript": "JavaScript",
            "ts": "TypeScript", "typescript": "TypeScript",
            "tsx": "TSX", "jsx": "JSX",
            "py": "Python", "python": "Python",
            "rb": "Ruby", "ruby": "Ruby",
            "sh": "Bash", "bash": "Bash", "zsh": "Zsh", "shell": "Shell",
            "cpp": "C++", "c++": "C++", "c": "C",
            "cs": "C#", "csharp": "C#",
            "rs": "Rust", "rust": "Rust",
            "go": "Go", "golang": "Go",
            "html": "HTML", "css": "CSS", "scss": "SCSS",
            "json": "JSON", "jsonc": "JSONC",
            "yaml": "YAML", "yml": "YAML", "toml": "TOML",
            "md": "Markdown", "markdown": "Markdown",
            "sql": "SQL", "xml": "XML", "diff": "Diff", "patch": "Patch",
            "dockerfile": "Dockerfile", "docker": "Docker"
        }};
        var lower = lang.toLowerCase();
        return map[lower] || lang.toUpperCase();
    }}

    function extractCodeText(pre) {{
        if (!pre) return "";
        var lineEls = pre.querySelectorAll(".mdv-code-line");
        if (lineEls.length) {{
            return Array.prototype.map.call(lineEls, function(el) {{
                return (el.textContent || "").replace(/[\\r\\n]+$/, "");
            }}).join("\\n");
        }}
        var target = pre.querySelector("code") || pre;
        var clone = target.cloneNode(true);
        clone.querySelectorAll(".code-copy-btn").forEach(function(btn) {{
            btn.remove();
        }});
        return (clone.textContent || "").replace(/\\r?\\n$/, "");
    }}
    window.__markveilExtractCodeText = extractCodeText;

    function setupCodeBlocks() {{
        document.querySelectorAll("div.highlight").forEach(function(block) {{
            if (block.querySelector(".code-header")) return;
            var pre = block.querySelector("pre");
            if (!pre) return;

            var code = pre.querySelector("code");
            var lang = block.getAttribute("data-lang") || "";
            if (!lang && code && code.className) {{
                var m = code.className.match(/(?:language-|lang-)([\\w+-]+)/);
                if (m) lang = m[1];
            }}
            if (!lang) {{
                var m2 = block.className.match(/(?:language-|highlight-)([\\w+-]+)/);
                if (m2) lang = m2[1];
            }}

            var header = document.createElement("div");
            header.className = "code-header";

            var badge = document.createElement("span");
            badge.className = "code-lang";
            badge.textContent = formatLangName(lang);
            header.appendChild(badge);

            var btn = document.createElement("button");
            btn.type = "button";
            btn.className = "code-copy-btn";
            btn.title = "Copy code to clipboard";
            btn.setAttribute("aria-label", "Copy code to clipboard");
            btn.textContent = "Copy";

            btn.addEventListener("click", function(e) {{
                e.preventDefault();
                var text = extractCodeText(pre);
                copyText(text, function() {{
                    btn.classList.add("copied");
                    btn.textContent = "Copied";
                    setTimeout(function() {{
                        btn.classList.remove("copied");
                        btn.textContent = "Copy";
                    }}, 1500);
                }});
            }});

            header.appendChild(btn);
            block.insertBefore(header, pre);
        }});
    }}

    /* ---------------------------------------------------------------------
     * 4. Heading # Anchor Copy Buttons
     * ------------------------------------------------------------------- */
    function copyHeading(e) {{
        e.preventDefault();
        e.stopPropagation();
        var btn = e.currentTarget;
        var heading = btn.parentElement;
        var slug = heading.id;
        if (!postToGtk({{ type: "copy-heading", slug: slug, text: cleanHeadingText(heading) }})) {{
            copyText("#" + slug);
        }}
        btn.classList.add("copied");
        setTimeout(function() {{ btn.classList.remove("copied"); }}, 1200);
    }}

    function setupHeadingAnchors() {{
        getDocumentHeadings().forEach(function(heading) {{
            if (heading.querySelector(".heading-anchor")) return;
            var text = (heading.textContent || "").replace(/\\s+/g, " ").trim();
            var slug = heading.id || slugifyText(text);
            if (!heading.id && slug) {{
                heading.id = slug;
            }}

            var btn = document.createElement("button");
            btn.type = "button";
            btn.className = "heading-anchor";
            btn.title = "Copy heading reference";
            btn.setAttribute("aria-label", "Copy heading reference for " + text);
            btn.textContent = "#";

            btn.addEventListener("click", copyHeading);

            heading.appendChild(btn);
        }});
    }}

    /* ---------------------------------------------------------------------
     * 5. Interactive Task Checkboxes
     * ------------------------------------------------------------------- */
    function setupTaskCheckboxes() {{
        document.querySelectorAll(".task-checkbox").forEach(function(cb, fallbackIdx) {{
            if (cb.dataset.mdvBound === "1") return;
            cb.dataset.mdvBound = "1";
            cb.addEventListener("click", function() {{
                if (cb.disabled) return;
                var rawIndex = cb.getAttribute("data-task-index");
                var rawLine = cb.getAttribute("data-source-line");
                var parsedIndex = rawIndex !== null ? parseInt(rawIndex, 10) : fallbackIdx;
                var parsedLine = rawLine !== null ? parseInt(rawLine, 10) : null;
                postToGtk({{
                    type: "checkbox-toggle",
                    index: isNaN(parsedIndex) ? fallbackIdx : parsedIndex,
                    line: (parsedLine !== null && !isNaN(parsedLine)) ? parsedLine : null,
                    checked: Boolean(cb.checked)
                }});
            }});
        }});
    }}

    /* ---------------------------------------------------------------------
     * 6. Throttled Scroll & Active-Heading Tracker (~120ms)
     * ------------------------------------------------------------------- */
    function getActiveHeading() {{
        var headings = getDocumentHeadings();
        // Only plain document flow guarantees vertical order. Headings inside
        // tables or collapsed details still need the original DOM-order scan.
        if (!CONFIG.customLayout && topLevelHeadings && headings.length > 16) {{
            var lo = 0, hi = headings.length;
            while (lo < hi) {{
                var mid = Math.floor((lo + hi) / 2);
                if (headings[mid].getBoundingClientRect().top <= 96) lo = mid + 1;
                else hi = mid;
            }}
            return headings[Math.max(0, lo - 1)];
        }}
        var active = headings[0];
        for (var i = 0; i < headings.length; i++) {{
            if (headings[i].getBoundingClientRect().top > 96) break;
            active = headings[i];
        }}
        return active;
    }}

    function emitScrollUpdate() {{
        var scrollY = Math.round(window.scrollY || document.documentElement.scrollTop || 0);
        var maxScroll = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
        var ratio = maxScroll > 0 ? Math.max(0, Math.min(1, scrollY / maxScroll)) : 0;
        var active = getActiveHeading();
        postToGtk({{
            type: "scroll-update",
            ratio: Math.round(ratio * 10000) / 10000,
            scrollY: scrollY,
            activeSlug: active ? active.id || slugifyText(cleanHeadingText(active)) : ""
        }});
    }}

    function setupScrollTracker() {{
        var lastSent = 0;
        var pendingTimer = null;
        var THROTTLE_MS = 120;

        function schedule() {{
            var now = Date.now();
            var remaining = THROTTLE_MS - (now - lastSent);
            if (remaining <= 0) {{
                if (pendingTimer) {{
                    clearTimeout(pendingTimer);
                    pendingTimer = null;
                }}
                lastSent = now;
                emitScrollUpdate();
            }} else if (!pendingTimer) {{
                pendingTimer = setTimeout(function() {{
                    pendingTimer = null;
                    lastSent = Date.now();
                    emitScrollUpdate();
                }}, remaining);
            }}
        }}

        window.addEventListener("scroll", function() {{
            if (restoredInitialView) {{
                userScrolled = true;
            }}
            schedule();
        }}, {{ passive: true }});
    }}

    /* ---------------------------------------------------------------------
     * 7. Selection Review Comment Pill
     * ------------------------------------------------------------------- */
    function findNearestHeadingForNode(node) {{
        var headings = getDocumentHeadings();
        if (!headings.length || !node) return null;
        var target = node.nodeType === 3 ? node.parentElement : node;
        if (!target) return null;
        // Headings are in DOM order, even inside tables or collapsed details.
        var lo = 0, hi = headings.length;
        while (lo < hi) {{
            var mid = Math.floor((lo + hi) / 2);
            var h = headings[mid];
            if (h === target || (h.compareDocumentPosition(target) & Node.DOCUMENT_POSITION_FOLLOWING)) {{
                lo = mid + 1;
            }} else {{
                hi = mid;
            }}
        }}
        return lo ? headings[lo - 1] : null;
    }}

    function setupSelectionCommentPill() {{
        var container = document.querySelector(".markdown-container");
        if (!container) return;

        var pill = document.createElement("button");
        pill.type = "button";
        pill.className = "mdv-comment-pill";
        pill.textContent = "Add comment";
        pill.setAttribute("aria-label", "Add review comment for selected text");
        document.body.appendChild(pill);

        var currentQuote = "";
        var currentHeading = "";

        function hidePill() {{
            pill.style.display = "none";
            currentQuote = "";
            currentHeading = "";
        }}

        function updatePill() {{
            var sel = window.getSelection();
            if (!sel || sel.isCollapsed || sel.rangeCount === 0) {{
                hidePill();
                return;
            }}
            var quote = sel.toString().trim();
            if (!quote) {{
                hidePill();
                return;
            }}
            var range = sel.getRangeAt(0);
            var ancestor = range.commonAncestorContainer;
            var ancestorEl = ancestor.nodeType === 3 ? ancestor.parentElement : ancestor;
            if (!ancestorEl || !container.contains(ancestorEl)) {{
                hidePill();
                return;
            }}

            var rect = range.getBoundingClientRect();
            if (!rect || (rect.width === 0 && rect.height === 0)) {{
                hidePill();
                return;
            }}

            currentQuote = quote;
            currentHeading = cleanHeadingText(findNearestHeadingForNode(range.startContainer));

            pill.style.display = "inline-flex";
            var pillRect = pill.getBoundingClientRect();
            var top = rect.top - pillRect.height - 8;
            if (top < 8) {{
                top = rect.bottom + 8;
            }}
            var left = rect.left + (rect.width / 2) - (pillRect.width / 2);
            left = Math.max(8, Math.min(window.innerWidth - pillRect.width - 8, left));
            pill.style.top = Math.round(top) + "px";
            pill.style.left = Math.round(left) + "px";
        }}

        pill.addEventListener("mousedown", function(e) {{
            e.preventDefault();
            e.stopPropagation();
        }});

        pill.addEventListener("click", function(e) {{
            e.preventDefault();
            e.stopPropagation();
            if (!currentQuote) {{
                hidePill();
                return;
            }}
            postToGtk({{
                type: "add-comment",
                heading: currentHeading,
                quote: currentQuote
            }});
            var sel = window.getSelection();
            if (sel) sel.removeAllRanges();
            hidePill();
        }});

        document.addEventListener("selectionchange", function() {{
            hidePill();
            if (getDocumentSelection(container)) postToGtk({{ type: "preview-selection" }});
        }});
        document.addEventListener("mouseup", function(e) {{
            if (e.button === 0 && container.contains(e.target)) {{
                setTimeout(updatePill, 10);
            }}
        }});
        document.addEventListener("keyup", function(e) {{
            var selectsText = e.shiftKey && /^(Arrow|Home|End|Page)/.test(e.key);
            var selectsAll = (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a";
            if (selectsText || selectsAll) setTimeout(updatePill, 10);
        }});
        window.addEventListener("scroll", hidePill, {{ passive: true }});
        window.addEventListener("resize", hidePill, {{ passive: true }});
        document.addEventListener("keydown", function(e) {{
            if (e.key === "Escape") hidePill();
        }});
    }}

    /* ---------------------------------------------------------------------
     * 8. Vim Navigation (j/k, d/u, gg/G, /, [/])
     * ------------------------------------------------------------------- */
    function isEditableTarget(el) {{
        if (!el) return false;
        var tag = (el.tagName || "").toUpperCase();
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
        return Boolean(el.isContentEditable);
    }}

    function jumpHeading(direction) {{
        var headings = getDocumentHeadings();
        if (!headings.length) return;
        var i;
        if (direction > 0) {{
            for (i = 0; i < headings.length; i++) {{
                if (headings[i].getBoundingClientRect().top > 24) {{
                    headings[i].scrollIntoView({{ behavior: scrollBehavior(), block: "start" }});
                    return;
                }}
            }}
        }} else {{
            for (i = headings.length - 1; i >= 0; i--) {{
                if (headings[i].getBoundingClientRect().top < -12) {{
                    headings[i].scrollIntoView({{ behavior: scrollBehavior(), block: "start" }});
                    return;
                }}
            }}
            window.scrollTo({{ top: 0, behavior: scrollBehavior() }});
        }}
    }}

    function setupVimNavigation() {{
        if (!CONFIG.vimEnabled) return;
        var pendingG = false;
        var gTimer = null;

        function clearG() {{
            pendingG = false;
            if (gTimer) {{
                clearTimeout(gTimer);
                gTimer = null;
            }}
        }}

        document.addEventListener("keydown", function(e) {{
            if (e.ctrlKey || e.altKey || e.metaKey) {{
                clearG();
                return;
            }}
            if (isEditableTarget(e.target) || isEditableTarget(document.activeElement)) {{
                clearG();
                return;
            }}

            var key = e.key;
            if (key === "g") {{
                if (pendingG) {{
                    e.preventDefault();
                    clearG();
                    window.scrollTo({{ top: 0, behavior: scrollBehavior() }});
                }} else {{
                    pendingG = true;
                    gTimer = setTimeout(clearG, 550);
                }}
                return;
            }}

            clearG();

            if (key === "j") {{
                e.preventDefault();
                window.scrollBy({{ top: 88, behavior: "auto" }});
            }} else if (key === "k") {{
                e.preventDefault();
                window.scrollBy({{ top: -88, behavior: "auto" }});
            }} else if (key === "d") {{
                e.preventDefault();
                window.scrollBy({{ top: Math.round(window.innerHeight * 0.5), behavior: scrollBehavior() }});
            }} else if (key === "u") {{
                e.preventDefault();
                window.scrollBy({{ top: -Math.round(window.innerHeight * 0.5), behavior: scrollBehavior() }});
            }} else if (key === "G") {{
                e.preventDefault();
                window.scrollTo({{ top: document.documentElement.scrollHeight, behavior: scrollBehavior() }});
            }} else if (key === "/") {{
                e.preventDefault();
                postToGtk({{ type: "open-search" }});
            }} else if (key === "]") {{
                e.preventDefault();
                jumpHeading(1);
            }} else if (key === "[") {{
                e.preventDefault();
                jumpHeading(-1);
            }}
        }});
    }}

    /* ---------------------------------------------------------------------
     * 9. Scroll / Section / Watch-Follow Restoration & Host Helpers
     * ------------------------------------------------------------------- */
    function parseLineAnchor(raw) {{
        var text = String(raw || "").trim();
        var m = text.match(/^#?L(\\d+)(?:-L?(\\d+))?$/i);
        if (!m) return null;
        var start = parseInt(m[1], 10);
        var end = m[2] ? parseInt(m[2], 10) : start;
        if (isNaN(start) || start < 1) return null;
        if (isNaN(end) || end < start) end = start;
        return {{ start: start, end: end }};
    }}

    function findSectionHeading(query) {{
        if (!query) return null;
        var raw = String(query).trim().replace(/^#/, "");
        if (!raw) return null;
        var exact = document.getElementById(raw);
        if (exact) return exact;

        var needle = raw.toLowerCase();
        var needleSlug = slugifyText(needle);
        var headings = getDocumentHeadings();
        var partial = null;
        for (var i = 0; i < headings.length; i++) {{
            var h = headings[i];
            var hId = (h.id || "").toLowerCase();
            var hText = cleanHeadingText(h).toLowerCase();
            if (hId === needle || (needleSlug && hId === needleSlug) || hText === needle) {{
                return h;
            }}
            if (
                !partial &&
                (hText.indexOf(needle) !== -1 || (needleSlug && hId.indexOf(needleSlug) !== -1))
            ) {{
                partial = h;
            }}
        }}
        return partial;
    }}

    function scrollToLineRange(startLine, endLine, behavior) {{
        var start = parseInt(startLine, 10);
        if (isNaN(start) || start < 1) return false;
        var end = (endLine !== undefined && endLine !== null) ? parseInt(endLine, 10) : start;
        if (isNaN(end) || end < start) end = start;

        document.querySelectorAll(".mdv-line-highlight").forEach(function(el) {{
            el.classList.remove("mdv-line-highlight");
        }});

        var maxEnd = Math.min(end, start + 500);
        var firstEl = null;
        for (var ln = start; ln <= maxEnd; ln++) {{
            var el =
                document.getElementById("L" + ln) ||
                document.querySelector('[data-line="' + ln + '"]') ||
                document.querySelector('[data-source-line="' + ln + '"]');
            if (el) {{
                if (!firstEl) firstEl = el;
                el.classList.add("mdv-line-highlight");
            }}
        }}
        if (firstEl) {{
            firstEl.scrollIntoView({{ behavior: behavior || scrollBehavior(), block: "center" }});
            return true;
        }}
        return false;
    }}

    window.__markveilScrollToLine = function(startLine, endLine) {{
        if (scrollToLineRange(startLine, endLine, scrollBehavior())) return true;
        postToGtk({{ type: "unmapped-line", start: startLine, end: endLine || startLine }});
        return false;
    }};

    window.__markveilScrollToHeading = function(slugOrTitle) {{
        var raw = String(slugOrTitle === undefined || slugOrTitle === null ? "" : slugOrTitle).trim();
        if (!raw || raw.toLowerCase() === "(preamble)" || raw.toLowerCase() === "preamble") {{
            window.scrollTo({{ top: 0, behavior: scrollBehavior() }});
            return true;
        }}
        var el = findSectionHeading(raw);
        if (el) {{
            el.scrollIntoView({{ behavior: scrollBehavior(), block: "start" }});
            return true;
        }}
        var lineAnchor = parseLineAnchor(raw);
        if (lineAnchor) {{
            return scrollToLineRange(lineAnchor.start, lineAnchor.end, scrollBehavior());
        }}
        return false;
    }};

    function getDocumentSelection(container) {{
        var sel = window.getSelection();
        if (!container || !sel || sel.isCollapsed || sel.rangeCount === 0) return null;
        var range = sel.getRangeAt(0);
        return container.contains(range.commonAncestorContainer) ? sel : null;
    }}

    window.__markveilGetSelectionPayload = function() {{
        var sel = getDocumentSelection(document.querySelector(".markdown-container"));
        var quote = sel ? sel.toString() : "";
        var startHeading = null;
        var excerptHeading = "";
        if (quote) {{
            var range = sel.getRangeAt(0);
            startHeading = findNearestHeadingForNode(range.startContainer);
            if (startHeading === findNearestHeadingForNode(range.endContainer)) {{
                excerptHeading = cleanHeadingText(startHeading);
            }}
        }}
        var heading = cleanHeadingText(startHeading || getActiveHeading());
        return JSON.stringify({{ quote: quote, heading: heading, excerptHeading: excerptHeading }});
    }};

    function restoreInitialPosition() {{
        if (userScrolled) return;

        if (CONFIG.followChanged) {{
            var changed = document.querySelector('[data-changed="true"]');
            if (changed) {{
                changed.scrollIntoView({{ behavior: "auto", block: "center" }});
                return;
            }}
        }}

        if (CONFIG.initialSection) {{
            var lineAnchor = parseLineAnchor(CONFIG.initialSection);
            if (lineAnchor) {{
                if (!scrollToLineRange(lineAnchor.start, lineAnchor.end, "auto")) {{
                    postToGtk({{ type: "unmapped-line", start: lineAnchor.start, end: lineAnchor.end }});
                }}
                return;
            }}
            var target = findSectionHeading(CONFIG.initialSection);
            if (target) {{
                target.scrollIntoView({{ behavior: "auto", block: "start" }});
                return;
            }}
        }}

        if (CONFIG.initialScrollRatio > 0) {{
            var maxScroll = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
            if (maxScroll > 0) {{
                window.scrollTo({{
                    top: Math.round(CONFIG.initialScrollRatio * maxScroll),
                    behavior: "auto"
                }});
            }}
        }}
    }}

    {_review_script()}
    let reviews = null;
    window.__mdv = {{
        reviewMarks: function(token, anchors) {{
            if (token !== previewToken) return false;
            if (!reviews && !anchors.length) return true;
            if (!reviews) {{
                reviews = reviewLayer(document.querySelector(".markdown-container"), function(id) {{
                    postToGtk({{ type: "open-comment", token: previewToken, id: id }});
                }});
            }}
            reviews.update(anchors);
            return true;
        }},
        revealReview: function(token, id) {{
            return token === previewToken && Boolean(reviews?.reveal(id));
        }},
        setTheme: function(token, id, dark, background, css) {{
            const sheet = document.head.querySelector("style#markveil-theme");
            if (!sheet || token !== previewToken) return false;
            // Leave the reader's selection, expanded sections and scroll anchors in place.
            const root = document.documentElement;
            root.style.backgroundColor = background;
            root.style.colorScheme = dark ? "dark" : "light";
            root.dataset.theme = id;
            document.body.classList.toggle("dark", dark);
            sheet.textContent = css;
            return true;
        }},
        replaceBody: function(previous, next, markup, ratio) {{
            if (previous !== previewToken) return false;
            var root = document.querySelector(".markdown-container");
            root.innerHTML = markup;
            documentHeadings = null;
            renderMath();
            setupCodeBlocks();
            setupHeadingAnchors();
            setupTaskCheckboxes();
            previewToken = next;
            paragraphRevision = 0;
            window.__mdv.scrollToRatio(ratio);
            emitScrollUpdate();
            return true;
        }},
        editParagraphs: function(previous, current, revision, size, start, removed, markup) {{
            var root = document.querySelector(".markdown-container");
            if (previous !== previewToken || revision !== paragraphRevision || root.children.length !== size)
                return false;
            var end = start + removed;
            if (start < 0 || end > size) return false;
            for (var i = start; i < end; i++) {{
                if (root.children[i].tagName !== "P") return false;
            }}
            var template = document.createElement("template");
            template.innerHTML = markup;
            if (Array.from(template.content.children).some(el => el.tagName !== "P")) return false;
            var next = root.children[end] || null;
            for (var n = 0; n < removed; n++) {{
                var node = root.children[start];
                var gap = node.nextSibling;
                if (gap && gap.nodeType === Node.TEXT_NODE && !gap.textContent.trim()) gap.remove();
                node.remove();
            }}
            if (markup) {{
                template.content.appendChild(document.createTextNode("\\n"));
                root.insertBefore(template.content, next);
            }}
            previewToken = current;
            paragraphRevision++;
            return true;
        }},
        scrollToSlug: function(slug) {{
            return window.__markveilScrollToHeading(slug);
        }},
        scrollToLine: function(startLine, endLine) {{
            return window.__markveilScrollToLine(startLine, endLine);
        }},
        scrollToRatio: function(ratio) {{
            var clamped = Math.max(0, Math.min(1, Number(ratio) || 0));
            var maxScroll = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
            window.scrollTo({{ top: Math.round(clamped * maxScroll), behavior: "auto" }});
        }},
        scrollToChanged: function() {{
            var el = document.querySelector('[data-changed="true"]');
            if (el) {{
                el.scrollIntoView({{ behavior: scrollBehavior(), block: "center" }});
                return true;
            }}
            return false;
        }}
    }};

    function init() {{
        renderMath();
        setupCodeBlocks();
        setupHeadingAnchors();
        setupTaskCheckboxes();
        setupSelectionCommentPill();
        // WebKit blocks file navigation from about:blank before its policy signal.
        if (document.baseURI === "about:blank") {{
            document.addEventListener("click", function(e) {{
                var link = e.target.closest && e.target.closest("a[href]");
                if (link && link.protocol === "file:") {{
                    e.preventDefault();
                    postToGtk({{ type: "note-file-link", uri: link.href }});
                }}
            }});
        }}
        setupVimNavigation();
        setupScrollTracker();

        var mermaidDone = renderMermaidDiagrams();
        requestAnimationFrame(function() {{
            restoreInitialPosition();
            mermaidDone.then(function() {{
                if (window.mermaid) documentHeadings = null;
                requestAnimationFrame(function() {{
                    restoreInitialPosition();
                    restoredInitialView = true;
                    emitScrollUpdate();
                }});
            }});
        }});
    }}

    if (document.readyState === "loading") {{
        document.addEventListener("DOMContentLoaded", init);
    }} else {{
        init();
    }}
}})();
"""
