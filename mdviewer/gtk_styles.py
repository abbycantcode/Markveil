"""Scoped studio chrome, editor schemes, and WebKit background colors."""

from __future__ import annotations

from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from string import Template

from mdviewer.board_styles import build_board_css
from mdviewer.capture_styles import build_capture_css
from mdviewer.library_styles import build_library_css
from mdviewer.typography import register_fonts
from mdviewer.themes import THEMES, resolve_theme_id


def install_note_header(window):
    from gi.repository import Gtk

    header = Gtk.HeaderBar(title=window.get_title(), has_subtitle=False,
                           show_close_button=True, decoration_layout=":close")
    header.get_style_context().add_class("main-headerbar")
    window.set_titlebar(header)
    return header


def detect_system_dark() -> bool:
    """Detect dark desktop preference via GNOME color-scheme, GTK settings, or theme luminance."""
    from gi.repository import Gio, Gtk

    try:
        schema_source = Gio.SettingsSchemaSource.get_default()
        schema = (
            schema_source.lookup("org.gnome.desktop.interface", True)
            if schema_source is not None
            else None
        )
        if schema is not None and schema.has_key("color-scheme"):
            iface = Gio.Settings.new("org.gnome.desktop.interface")
            scheme = str(iface.get_string("color-scheme") or "").lower()
            if "dark" in scheme:
                return True
            if "light" in scheme:
                return False
    except Exception:
        pass

    settings = Gtk.Settings.get_default()
    if settings is not None:
        try:
            if settings.get_property("gtk-application-prefer-dark-theme"):
                return True
            theme_name = str(settings.get_property("gtk-theme-name") or "").lower()
            if "dark" in theme_name:
                return True
        except Exception:
            pass

    # Fallback: measure actual GTK theme background luminance
    probe: Gtk.Window | None = None
    try:
        probe = Gtk.Window()
        ok, rgba = probe.get_style_context().lookup_color("theme_bg_color")
        if ok:
            luminance = 0.2126 * rgba.red + 0.7152 * rgba.green + 0.0722 * rgba.blue
            return luminance < 0.5
    except Exception:
        pass
    finally:
        if probe is not None:
            probe.destroy()
    return False


def _hex_to_rgb_floats(hex_color: str) -> tuple[float, float, float]:
    """Convert a #RRGGBB hex string into normalized (r, g, b) floats in [0.0, 1.0]."""
    cleaned = hex_color.lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Expected #RRGGBB color, got {hex_color!r}")
    r = int(cleaned[0:2], 16) / 255.0
    g = int(cleaned[2:4], 16) / 255.0
    b = int(cleaned[4:6], 16) / 255.0
    return (r, g, b)


def get_webview_bg_rgba(theme_id: str) -> tuple[float, float, float, float]:
    """Return an opaque (r, g, b, a) tuple matching THEMES[theme_id].bg for WebKit2."""
    spec = THEMES[resolve_theme_id(theme_id)]
    r, g, b = _hex_to_rgb_floats(spec.bg)
    return (r, g, b, 1.0)


def get_gtksource_scheme_candidates(theme_id: str) -> tuple[str, ...]:
    """Return ordered GtkSourceView style scheme IDs best matching the theme."""
    resolved = resolve_theme_id(theme_id)
    return (f"markveil-{resolved}", "oblivion" if THEMES[resolved].is_dark else "classic")


@lru_cache(maxsize=1)
def _studio_stylesheet() -> Template:
    path = Path(__file__).resolve().parents[1] / "assets" / "styles" / "studio.css"
    return Template(path.read_text(encoding="utf-8"))


def build_gtk_css(theme_id: str, zoom_level: float = 1.0) -> str:
    """Build the native surfaces from the same colors as the document and its source."""
    theme = THEMES[resolve_theme_id(theme_id)]
    editor_pt = min(33, max(7, 11 * zoom_level))
    base = _studio_stylesheet().substitute(asdict(theme), editor_pt=editor_pt)
    return base + build_board_css(theme) + build_capture_css(theme) + build_library_css(theme)


def watch_desktop_appearance(window, callback) -> None:
    """Follow both the freedesktop color preference and the current GTK theme."""
    from gi.repository import Gio, Gtk

    connections = []
    settings = Gtk.Settings.get_default()
    if settings:
        for name in ("gtk-theme-name", "gtk-application-prefer-dark-theme"):
            connections.append((settings, settings.connect("notify::" + name, callback)))
    source = Gio.SettingsSchemaSource.get_default()
    schema = source.lookup("org.gnome.desktop.interface", True) if source else None
    if schema and schema.has_key("color-scheme"):
        interface = Gio.Settings.new_full(schema, None, None)
        connections.append((interface, interface.connect("changed::color-scheme", callback)))

    def disconnect(_window):
        for obj, handler in connections:
            obj.disconnect(handler)
        connections.clear()

    window.connect("destroy", disconnect)


class CaptureAppearance:
    """Keep separate capture processes on the last saved Studio theme."""

    def __init__(self, window):
        from gi.repository import Gtk

        register_fonts()
        self.theme_id = None
        self._pending = 0
        self._css = Gtk.CssProvider()
        self._screen = window.get_screen()
        self._monitor = None
        self._watch_config()
        self.refresh()
        Gtk.StyleContext.add_provider_for_screen(
            self._screen, self._css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1
        )
        watch_desktop_appearance(window, self._schedule)
        window.connect("map", self.refresh)
        window.connect("destroy", self._dispose)

    def _watch_config(self):
        from gi.repository import Gio, GLib
        from mdviewer.config import get_config_path

        # Quick Note can start before Studio has ever saved a preference.
        # Watch the first missing directory until a file watch is possible.
        target = get_config_path()
        while not target.parent.exists() and target != target.parent:
            target = target.parent
        file = Gio.File.new_for_path(str(target))
        if self._monitor:
            if self._watched.equal(file):
                return
            self._monitor.cancel()
            self._monitor = None
        try:
            self._watched = file
            self._monitor = file.monitor_file(Gio.FileMonitorFlags.NONE, None)
            self._monitor.connect("changed", self._schedule)
        except GLib.Error:
            # A desktop without file notifications can still refresh on map.
            pass

    def _schedule(self, *_args):
        from gi.repository import GLib

        if not self._pending:
            self._pending = GLib.timeout_add(75, self._flush)

    def _flush(self):
        self._pending = 0
        self._watch_config()
        self.refresh()
        return False

    def refresh(self, *_args):
        from mdviewer.config import load_config

        preference = load_config().theme
        resolved = resolve_theme_id(preference, preference == "auto" and detect_system_dark())
        if resolved != self.theme_id:
            self._css.load_from_data(build_gtk_css(resolved).encode())
            self.theme_id = resolved

    def _dispose(self, _window):
        from gi.repository import GLib, Gtk

        if self._monitor is not None:
            self._monitor.cancel()
            self._monitor = None
        if self._pending:
            GLib.source_remove(self._pending)
            self._pending = 0
        Gtk.StyleContext.remove_provider_for_screen(self._screen, self._css)
