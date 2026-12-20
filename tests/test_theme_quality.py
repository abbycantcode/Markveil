"""Accessibility and coverage checks for the curated theme collection."""

from __future__ import annotations

import re

import pytest

from mdviewer import themes

EXPECTED_THEMES = {
    "Folio", "Tokyo Night", "Catppuccin", "Monokai", "Nord", "Kanagawa", "Rosé Pine",
}


def _rgba(value: str) -> tuple[float, float, float, float]:
    """Parse the CSS color forms used by semantic theme tokens."""
    if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)) + (1.0,)
    match = re.fullmatch(r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([\d.]+)\s*\)", value)
    if match:
        red, green, blue, alpha = match.groups()
        return (int(red) / 255, int(green) / 255, int(blue) / 255, float(alpha))
    raise ValueError(f"Unsupported theme color: {value}")


def _composite(foreground: str, background: tuple[float, float, float]) -> tuple[float, float, float]:
    red, green, blue, alpha = _rgba(foreground)
    return tuple(alpha * fg + (1 - alpha) * bg for fg, bg in zip((red, green, blue), background))


def _contrast(foreground: str, background: str, underlying: str | None = None) -> float:
    # Alpha colors are composited on the actual underlying surface before the
    # WCAG relative-luminance calculation; treating rgba as opaque overstates contrast.
    base = _composite(underlying or background, (0, 0, 0))
    bg = _composite(background, base)
    fg = _composite(foreground, bg)

    def luminance(rgb: tuple[float, float, float]) -> float:
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return sum(c * weight for c, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

    light, dark = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_curated_themes_are_available_and_named() -> None:
    assert len(themes.THEME_ORDER) == len(EXPECTED_THEMES)
    assert len(set(themes.THEME_ORDER)) == len(EXPECTED_THEMES)
    assert {themes.THEMES[theme_id].name for theme_id in themes.THEME_ORDER} == EXPECTED_THEMES
    for theme_id in themes.THEME_ORDER:
        assert themes.resolve_theme_id(theme_id) == theme_id
        assert themes.THEMES[theme_id].id == theme_id


@pytest.mark.parametrize("theme_id", themes.THEME_ORDER)
def test_reading_surface_contrast(theme_id: str) -> None:
    theme = themes.THEMES[theme_id]
    # Body, headings and secondary text occur on the page and chrome surfaces.
    for foreground in ("text", "heading", "muted"):
        for background in ("bg", "surface", "surface_alt"):
            ratio = _contrast(getattr(theme, foreground), getattr(theme, background))
            assert ratio >= 4.5, f"{theme_id}: {foreground} on {background}: {ratio:.2f}:1"
    for foreground, background in (
        ("accent", "bg"), ("accent", "surface"), ("accent_contrast", "accent"),
        ("mark_text", "mark_bg"), ("json_key", "bg"), ("json_string", "bg"),
        ("json_number", "bg"), ("json_bool", "bg"), ("json_null", "bg"),
    ):
        ratio = _contrast(getattr(theme, foreground), getattr(theme, background))
        assert ratio >= 4.5, f"{theme_id}: {foreground} on {background}: {ratio:.2f}:1"
    for surface in ("bg", "surface", "surface_alt"):
        ratio = _contrast(theme.selection_text, theme.selection_bg, getattr(theme, surface))
        assert ratio >= 4.5, f"{theme_id}: selected text on {surface}: {ratio:.2f}:1"
    # Clipboard metadata and divider grips are composited over the local
    # surface. Include selected and hovered rows in the caption calculation.
    caption = ",".join(map(str, bytes.fromhex(theme.heading[1:])))
    for background in (theme.bg, theme.surface, theme.surface_alt, theme.accent_soft):
        assert _contrast(f"rgba({caption},.76)", background) >= 4.5
    handle = ",".join(map(str, bytes.fromhex(theme.muted[1:])))
    for background in (theme.bg, theme.surface):
        assert _contrast(f"rgba({handle},.76)", background) >= 3


def test_editor_syntax_and_state_contrast() -> None:
    """Check resolved GtkSource styles, including syntax on the current line."""
    from pathlib import Path
    from xml.etree import ElementTree

    gi = pytest.importorskip("gi")
    gi.require_version("Gtk", "3.0")
    for version in ("300", "3.0", "4"):
        try:
            gi.require_version("GtkSource", version)
            break
        except ValueError:
            continue
    else:
        pytest.skip("GtkSource unavailable")
    from gi.repository import Gtk, GtkSource

    if not Gtk.init_check([])[0]:
        pytest.skip("GTK display unavailable")
    from mdviewer.gtk_styles import get_gtksource_scheme_candidates

    styles_dir = Path(__file__).resolve().parents[1] / "assets" / "styles"
    manager = GtkSource.StyleSchemeManager.new()
    manager.append_search_path(str(styles_dir))
    manager.force_rescan()

    def colors(scheme, name):
        style = scheme.get_style(name)
        assert style is not None, f"{scheme.get_id()}: missing {name}"
        tag = Gtk.TextTag()
        style.apply(tag)
        fg = tag.props.foreground_rgba if tag.props.foreground_set else None
        bg = tag.props.background_rgba if tag.props.background_set else None
        return fg, bg

    def rgb(color):
        assert color is not None
        assert color.alpha == pytest.approx(1), "editor colors must be opaque"
        return f"#{round(color.red * 255):02x}{round(color.green * 255):02x}{round(color.blue * 255):02x}"

    language = GtkSource.LanguageManager.get_default().get_language("markdown")
    assert language is not None
    for theme_id in themes.THEME_ORDER:
        scheme_id = f"markveil-{theme_id}"
        assert get_gtksource_scheme_candidates(theme_id)[0] == scheme_id
        scheme = manager.get_scheme(scheme_id)
        assert scheme is not None, f"missing scheme {scheme_id}"
        ink, background = colors(scheme, "text")
        _, current_line = colors(scheme, "current-line")
        backgrounds = (rgb(background), rgb(current_line))
        # Keep the line perceptible but close to the page, including on a
        # dark desktop using Folio. A white band must not silently return.
        line_ratio = _contrast(*backgrounds)
        assert 1.06 <= line_ratio <= 1.35, f"{theme_id}: current line contrast {line_ratio:.2f}"
        assert min(_contrast(rgb(ink), bg) for bg in backgrounds) >= 7.0
        syntax_names = {
            node.attrib["name"]
            for node in ElementTree.parse(styles_dir / f"{theme_id}.xml").getroot().iter("style")
            if node.attrib["name"].startswith(("def:", "markdown:"))
        }
        assert syntax_names, f"{theme_id}: no explicit syntax styles"
        for name in sorted(syntax_names | {"text"}):
            fg, explicit_bg = colors(scheme, name)
            fg = fg or ink
            for bg in ((rgb(explicit_bg),) if explicit_bg else backgrounds):
                ratio = _contrast(rgb(fg), bg)
                assert ratio >= 4.5, f"{theme_id}: {name} on {bg}: {ratio:.2f}:1"
        # GtkSource maps language-specific styles to def:* fallback styles when
        # they are not in the scheme; inherited styles can otherwise escape review.
        for name in language.get_style_ids():
            resolved = name
            style = scheme.get_style(resolved)
            if style is None:
                resolved = language.get_style_fallback(name)
                style = scheme.get_style(resolved) if resolved else None
            if style is None:
                continue  # Unstyled markup inherits the normal text ink.
            fg, explicit_bg = colors(scheme, resolved)
            for bg in ((rgb(explicit_bg),) if explicit_bg else backgrounds):
                ratio = _contrast(rgb(fg or ink), bg)
                assert ratio >= 4.5, f"{theme_id}: {name} ({resolved}) on {bg}: {ratio:.2f}:1"
        for name in ("selection", "selection-unfocused", "line-numbers", "current-line-number", "search-match"):
            fg, bg = colors(scheme, name)
            ratio = _contrast(rgb(fg), rgb(bg))
            assert ratio >= 4.5, f"{theme_id}: {name}: {ratio:.2f}:1"


@pytest.mark.parametrize("theme_id", themes.THEME_ORDER)
def test_preview_syntax_contrast(theme_id: str) -> None:
    """Check generated Pygments rules as used by WebKit code blocks."""
    from mdviewer.markdown_engine import _get_pygments_css, get_pygments_style

    theme = themes.THEMES[theme_id]
    css = _get_pygments_css(get_pygments_style(theme_id))
    rules = re.findall(r"\.highlight\s+([^{}]+)\s*\{([^{}]+)\}", css)
    assert rules, f"{theme_id}: no preview syntax rules"
    for selector, declarations in rules:
        fg = re.search(r"(?:^|;)\s*color:\s*(#[0-9a-fA-F]{6})\b", declarations)
        if not fg:
            continue
        bg = re.search(r"(?:^|;)\s*background(?:-color)?:\s*(#[0-9a-fA-F]{6})\b", declarations)
        ratio = _contrast(fg.group(1), bg.group(1) if bg else theme.code_bg)
        assert ratio >= 4.5, f"{theme_id}: preview {selector.strip()}: {ratio:.2f}:1"


def test_editor_renders_under_hostile_user_css(tmp_path, monkeypatch) -> None:
    """A user-priority textview rule must not hide editor text or repaint its canvas."""
    import time

    gi = pytest.importorskip("gi")
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    for version in ("300", "3.0", "4"):
        try:
            gi.require_version("GtkSource", version)
            break
        except ValueError:
            continue
    else:
        pytest.skip("GtkSource unavailable")
    from gi.repository import Gdk, GLib, Gtk

    if not Gtk.init_check([])[0]:
        pytest.skip("GTK display unavailable")
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    doc = tmp_path / "sample.md"
    doc.write_text("Plain text must remain readable.\nAnother line of ordinary text.\n", encoding="utf-8")
    app = MarkdownViewerApp(LaunchOptions(files=[str(doc)]))
    provider = Gtk.CssProvider()
    provider.load_from_data(b"textview.view text { background-color: #ff00ff; color: #ff00ff; }")
    failures = []

    def pump():
        ctx = GLib.MainContext.default()
        end = time.monotonic() + 0.15
        while time.monotonic() < end:
            while ctx.pending():
                ctx.iteration(False)
            time.sleep(0.01)

    def scenario():
        try:
            pump()
            tab = app.get_active_tab()
            tab.set_view_mode("edit")
            tab.source_buffer.place_cursor(tab.source_buffer.get_iter_at_line(0))
            tab.source_view.grab_focus()
            Gtk.StyleContext.add_provider_for_screen(
                Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_USER
            )
            for theme_id in themes.THEME_ORDER:
                app.set_theme(theme_id)
                pump()
                view_window = tab.source_view.get_window(Gtk.TextWindowType.TEXT)
                width, height = view_window.get_width(), view_window.get_height()
                pixbuf = Gdk.pixbuf_get_from_window(view_window, 0, 0, width, height)
                assert pixbuf is not None
                pixels = pixbuf.get_pixels()
                stride, channels = pixbuf.get_rowstride(), pixbuf.get_n_channels()
                # Pixel checks prove the rendered editor remains visible, not merely
                # that its scheme definition has the expected values.
                spec = themes.THEMES[theme_id]
                expected = {
                    name: tuple(int(getattr(spec, name)[i:i + 2], 16) for i in (1, 3, 5))
                    for name in ("editor_bg", "current_line", "text")
                }
                counts = {name: 0 for name in expected}
                magenta = 0
                for y in range(height):
                    for x in range(width):
                        offset = y * stride + x * channels
                        pixel = pixels[offset:offset + 3]
                        if pixel[0] > 230 and pixel[1] < 20 and pixel[2] > 230:
                            magenta += 1
                        for name, color in expected.items():
                            if all(abs(pixel[i] - color[i]) <= 3 for i in range(3)):
                                counts[name] += 1
                assert magenta == 0, f"{theme_id}: hostile CSS colored {magenta} editor pixels"
                assert counts["editor_bg"] > 100, f"{theme_id}: editor canvas missing: {counts}"
                assert counts["current_line"] > 100, f"{theme_id}: current line missing: {counts}"
                assert counts["text"] > 3, f"{theme_id}: rendered text ink missing: {counts}"
                gutter = tab.source_view.get_window(Gtk.TextWindowType.LEFT)
                numbers = Gdk.pixbuf_get_from_window(gutter, 0, 0, gutter.get_width(), 110)
                ink = bytes.fromhex(spec.muted[1:])
                data = numbers.get_pixels()
                stride, channels = numbers.get_rowstride(), numbers.get_n_channels()
                assert any(
                    all(abs(data[y * stride + x * channels + c] - ink[c]) <= 6 for c in range(3))
                    for y in range(numbers.get_height()) for x in range(numbers.get_width())
                ), f"{theme_id}: line numbers did not use the muted foreground"
        except BaseException as exc:  # noqa: BLE001
            failures.append(exc)
        finally:
            Gtk.StyleContext.remove_provider_for_screen(Gdk.Screen.get_default(), provider)
            for tab in list(app.get_all_tabs()):
                tab.cleanup()
            app.window.destroy()
            app.quit()
        return False

    app.connect_after("activate", lambda _: GLib.idle_add(scenario))
    app.run(["md-viewer"])
    if failures:
        raise failures[0]


def test_board_native_label_contrast_all_themes(tmp_path, monkeypatch) -> None:
    """Measure enabled, visible board labels against their GTK surfaces."""
    import time

    gi = pytest.importorskip("gi")
    gi.require_version("Gtk", "3.0")
    for version in ("300", "3.0", "4"):
        try:
            gi.require_version("GtkSource", version)
            break
        except ValueError:
            continue
    else:
        pytest.skip("GtkSource unavailable")
    from gi.repository import GLib, Gtk

    if not Gtk.init_check([])[0]:
        pytest.skip("GTK display unavailable")
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.boards import Sender
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    doc = tmp_path / "board-audit.md"
    doc.write_text("# Synthetic\n", encoding="utf-8")
    app = MarkdownViewerApp(LaunchOptions(files=[str(doc)]))
    errors = []

    def pump(duration=0.2):
        context = GLib.MainContext.default()
        until = time.monotonic() + duration
        while time.monotonic() < until:
            while context.pending():
                context.iteration(False)
            time.sleep(0.01)

    def descendants(widget):
        if isinstance(widget, Gtk.Label) and widget.get_mapped() and widget.is_sensitive() and widget.get_text().strip():
            yield widget
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                yield from descendants(child)

    def mix(rgba, bg):
        return tuple(value * rgba.alpha + base * (1 - rgba.alpha)
                     for value, base in zip((rgba.red, rgba.green, rgba.blue), bg))

    def hex_color(rgb):
        return "#" + "".join(f"{round(c * 255):02x}" for c in rgb)

    def check_labels(page, theme, phase):
        labels = list(descendants(page))
        assert any("Synthetic message" in label.get_text() for label in labels)
        for label in labels:
            chain = []
            widget = label
            while widget:
                chain.append(widget)
                widget = widget.get_parent()
            bg = (1.0, 1.0, 1.0)
            # Board text uses solid CSS backgrounds. Composite the visible
            # ancestor colors so labels on selected/raised surfaces are checked.
            for widget in reversed(chain):
                context = widget.get_style_context()
                background = context.get_property("background-color", widget.get_state_flags())
                bg = mix(background, bg)
            fg = label.get_style_context().get_color(label.get_state_flags())
            ratio = _contrast(hex_color(mix(fg, bg)), hex_color(bg))
            assert ratio >= 4.5, f"{theme} {phase}: {label.get_text()!r}: {ratio:.2f}:1"

    def scenario():
        try:
            pump()
            app._show_workspace("boards")
            pump()
            page = app._tools["boards"]
            board = page.store.create("Audit project", "Synthetic board")
            page.store.post(board, Sender("Test", "Synthetic"), "Synthetic message")
            page.select(board)
            pump()
            for theme in (*themes.THEME_ORDER, "folio"):
                app.set_theme(theme)
                # Sample early frames as well as the settled colors. A button
                # that retains its previous ink can vanish on the new surface.
                pump(0.025)
                check_labels(page, theme, "during switch")
                pump()
                check_labels(page, theme, "settled")
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            for tab in list(app.get_all_tabs()):
                tab.cleanup()
            app.window.destroy()
            app.quit()
        return False

    app.connect_after("activate", lambda _: GLib.idle_add(scenario))
    app.run(["md-viewer"])
    if errors:
        raise errors[0]
