"""Scoped studio chrome, editor schemes, and WebKit background colors."""

from __future__ import annotations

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

    # Fallback: measure actual GTK theme background luminance (catches themes like Obsidian-Glass, Dracula, Nord)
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
    candidates: dict[str, tuple[str, ...]] = {
        "folio": ("markveil-folio", "classic"),
        "paper": ("markveil-paper", "Yaru", "Adwaita", "kate", "tango", "classic", "solarized-light"),
        "sepia": ("solarized-light", "Yaru", "tango", "classic", "kate"),
        "obsidian": ("markveil-obsidian", "Yaru-dark", "Adwaita-dark", "oblivion", "solarized-dark", "classic-dark"),
        "nordic": ("oblivion", "Yaru-dark", "solarized-dark", "Adwaita-dark", "cobalt"),
    }
    return candidates[resolved]


def build_gtk_css(theme_id: str, zoom_level: float = 1.0) -> str:
    """Build application-scoped GTK3 chrome immune to hostile dark user themes.

    Registered at Gtk.STYLE_PROVIDER_PRIORITY_USER (800) with explicit state rules
    (enabled, :hover, :checked, :disabled) using strictly THEMES[theme_id] tokens.
    """
    t = THEMES[resolve_theme_id(theme_id)]
    clamped_zoom = max(0.5, min(3.0, float(zoom_level)))
    editor_pt = max(8, min(28, int(round(11 * clamped_zoom))))

    if t.id == "folio":
        bar_bg, bar_fg, bar_hover = "#263D33", "#F0F4E9", "#395347"
        mode_bg, mode_fg = "#DDE9CA", "#22382B"
    else:
        bar_bg, bar_fg, bar_hover = t.surface, t.heading, t.surface_alt
        mode_bg, mode_fg = t.accent, t.accent_contrast

    return f"""
@define-color placeholder_text_color {t.muted};

window.markveil-window,
window.markveil-window.background,
dialog.markveil-window,
dialog.markveil-window.background,
messagedialog.markveil-window,
messagedialog.markveil-window.background,
.markveil-window .main-root,
dialog.markveil-window .dialog-vbox,
messagedialog.markveil-window .dialog-vbox {{
    background-image: none;
    background-color: {t.bg};
    color: {t.text};
    font-family: "IBM Plex Sans", "Inter", "Cantarell", "Noto Sans", sans-serif;
    text-shadow: none;
}}

.markveil-window label,
dialog.markveil-window label,
messagedialog.markveil-window label,
.markveil-popover label {{
    color: {t.text};
    text-shadow: none;
}}

.markveil-window .muted-label,
dialog.markveil-window .muted-label,
.markveil-window .search-match-label,
.markveil-popover .muted-label {{
    color: {t.muted};
}}

.markveil-window .sidebar-section-title,
dialog.markveil-window .sidebar-section-title,
.markveil-popover .sidebar-section-title {{
    font-weight: bold;
    font-size: 0.92em;
    color: {t.heading};
}}

/* General buttons inside windows and dialogs (explicit states beat user gtk.css) */
window.markveil-window button,
dialog.markveil-window button,
messagedialog.markveil-window button {{
    background-image: none;
    background-color: {t.surface};
    color: {t.text};
    border: 1px solid {t.border_strong};
    border-radius: 8px;
    box-shadow: none;
    text-shadow: none;
    opacity: 1.0;
}}
window.markveil-window button label,
window.markveil-window button image,
dialog.markveil-window button label,
dialog.markveil-window button image,
messagedialog.markveil-window button label,
messagedialog.markveil-window button image {{
    color: {t.text};
    text-shadow: none;
    opacity: 1.0;
}}
window.markveil-window button:hover,
dialog.markveil-window button:hover,
messagedialog.markveil-window button:hover {{
    background-image: none;
    background-color: {t.surface_alt};
    color: {t.heading};
    border-color: {t.accent};
}}
window.markveil-window button:hover label,
dialog.markveil-window button:hover label,
messagedialog.markveil-window button:hover label {{
    color: {t.heading};
}}
window.markveil-window button:checked,
window.markveil-window button:active,
dialog.markveil-window button:checked,
dialog.markveil-window button:active {{
    background-image: none;
    background-color: {t.selection_bg};
    color: {t.selection_text};
    border-color: {t.accent};
}}
window.markveil-window button:checked label,
window.markveil-window button:checked image,
dialog.markveil-window button:checked label {{
    color: {t.selection_text};
}}
window.markveil-window button:disabled,
dialog.markveil-window button:disabled,
messagedialog.markveil-window button:disabled {{
    background-image: none;
    background-color: {t.surface};
    color: {t.muted};
    border-color: {t.border};
    box-shadow: none;
    text-shadow: none;
    opacity: 1.0;
}}
window.markveil-window button:disabled label,
window.markveil-window button:disabled image,
dialog.markveil-window button:disabled label,
dialog.markveil-window button:disabled image,
messagedialog.markveil-window button:disabled label,
messagedialog.markveil-window button:disabled image {{
    color: {t.muted};
    text-shadow: none;
    opacity: 1.0;
}}

/* Suggested / primary action buttons */
window.markveil-window button.suggested-action,
dialog.markveil-window button.suggested-action,
messagedialog.markveil-window button.suggested-action {{
    background-image: none;
    background-color: {t.accent};
    color: {t.accent_contrast};
    border: 1px solid {t.accent};
    box-shadow: none;
    text-shadow: none;
}}
window.markveil-window button.suggested-action label,
window.markveil-window button.suggested-action image,
dialog.markveil-window button.suggested-action label,
messagedialog.markveil-window button.suggested-action label {{
    color: {t.accent_contrast};
    text-shadow: none;
}}
window.markveil-window button.suggested-action:hover,
dialog.markveil-window button.suggested-action:hover,
messagedialog.markveil-window button.suggested-action:hover {{
    background-image: none;
    background-color: {t.accent_hover};
    border-color: {t.accent_hover};
    color: {t.accent_contrast};
}}
window.markveil-window button.suggested-action:disabled,
dialog.markveil-window button.suggested-action:disabled,
messagedialog.markveil-window button.suggested-action:disabled {{
    background-image: none;
    background-color: {t.surface_alt};
    color: {t.muted};
    border-color: {t.border};
    opacity: 1.0;
}}
window.markveil-window button.suggested-action:disabled label,
dialog.markveil-window button.suggested-action:disabled label {{
    color: {t.muted};
    opacity: 1.0;
}}

/* Entries, TextViews, Switches */
window.markveil-window entry,
dialog.markveil-window entry,
window.markveil-window textview:not(.editor-source),
window.markveil-window textview:not(.editor-source) text,
dialog.markveil-window textview:not(.editor-source),
dialog.markveil-window textview:not(.editor-source) text {{
    background-image: none;
    background-color: {t.bg};
    color: {t.text};
    caret-color: {t.text};
}}
window.markveil-window entry,
dialog.markveil-window entry {{
    border: 1px solid {t.border_strong};
    border-radius: 8px;
    box-shadow: none;
}}
window.markveil-window entry placeholder,
dialog.markveil-window entry placeholder {{
    color: {t.muted};
}}
window.markveil-window entry:focus,
dialog.markveil-window entry:focus {{
    border-color: {t.accent};
    box-shadow: 0 0 0 2px alpha({t.accent}, 0.15);
}}
window.markveil-window entry:disabled,
dialog.markveil-window entry:disabled {{
    background-color: {t.surface};
    color: {t.muted};
    border-color: {t.border};
}}
window.markveil-window switch,
dialog.markveil-window switch {{
    background-image: none;
    background-color: {t.border_strong};
    border: 1px solid {t.border_strong};
    border-radius: 12px;
    box-shadow: none;
}}
window.markveil-window switch:checked,
dialog.markveil-window switch:checked {{
    background-image: none;
    background-color: {t.accent};
    border-color: {t.accent};
}}
window.markveil-window switch slider,
dialog.markveil-window switch slider {{
    background-image: none;
    background-color: {t.bg};
    border: 1px solid {t.border_strong};
}}

/* ComboBox, CheckButton, RadioButton, Menus */
window.markveil-window combobox button.combo,
dialog.markveil-window combobox button.combo {{
    background-image: none;
    background-color: {t.bg};
    color: {t.text};
    border: 1px solid {t.border_strong};
    border-radius: 8px;
    box-shadow: none;
    padding: 3px 8px;
}}
window.markveil-window combobox button.combo cellview,
window.markveil-window combobox button.combo label,
window.markveil-window combobox button.combo arrow,
dialog.markveil-window combobox button.combo cellview,
dialog.markveil-window combobox button.combo label,
dialog.markveil-window combobox button.combo arrow {{
    color: {t.text};
}}
window.markveil-window combobox button.combo:hover,
dialog.markveil-window combobox button.combo:hover {{
    background-color: {t.surface_alt};
    border-color: {t.accent};
}}
window.markveil-window combobox button.combo:disabled,
dialog.markveil-window combobox button.combo:disabled {{
    background-color: {t.surface};
    color: {t.muted};
    border-color: {t.border};
    opacity: 1.0;
}}
window.markveil-window combobox button.combo:disabled cellview,
window.markveil-window combobox button.combo:disabled label,
dialog.markveil-window combobox button.combo:disabled cellview,
dialog.markveil-window combobox button.combo:disabled label {{
    color: {t.muted};
}}

window.markveil-window menu,
dialog.markveil-window menu {{
    background-image: none;
    background-color: {t.bg};
    color: {t.text};
    border: 1px solid {t.border_strong};
}}
window.markveil-window menu menuitem,
dialog.markveil-window menu menuitem {{
    background-image: none;
    background-color: transparent;
    color: {t.text};
}}
window.markveil-window menu menuitem:hover,
dialog.markveil-window menu menuitem:hover {{
    background-image: none;
    background-color: {t.selection_bg};
    color: {t.selection_text};
}}

window.markveil-window checkbutton,
dialog.markveil-window checkbutton,
.markveil-popover checkbutton,
window.markveil-window radiobutton,
dialog.markveil-window radiobutton {{
    background-image: none;
    background-color: transparent;
    color: {t.text};
}}
window.markveil-window checkbutton label,
dialog.markveil-window checkbutton label,
.markveil-popover checkbutton label,
window.markveil-window radiobutton label,
dialog.markveil-window radiobutton label {{
    color: {t.text};
}}
window.markveil-window checkbutton:disabled label,
dialog.markveil-window checkbutton:disabled label,
window.markveil-window radiobutton:disabled label,
dialog.markveil-window radiobutton:disabled label {{
    color: {t.muted};
}}
window.markveil-window checkbutton check,
dialog.markveil-window checkbutton check,
.markveil-popover checkbutton check,
window.markveil-window radiobutton radio,
dialog.markveil-window radiobutton radio {{
    background-image: none;
    background-color: {t.bg};
    border: 1px solid {t.muted};
    color: {t.accent_contrast};
    box-shadow: none;
}}
window.markveil-window checkbutton check:checked,
dialog.markveil-window checkbutton check:checked,
.markveil-popover checkbutton check:checked,
window.markveil-window radiobutton radio:checked,
dialog.markveil-window radiobutton radio:checked {{
    background-image: none;
    background-color: {t.accent};
    border-color: {t.accent};
    color: {t.accent_contrast};
}}

/* InfoBars */
window.markveil-window infobar,
window.markveil-window infobar > revealer > box {{
    background-image: none;
    background-color: {t.note_bg};
    color: {t.text};
    border-bottom: 1px solid {t.border};
    box-shadow: none;
}}
window.markveil-window infobar.warning,
window.markveil-window infobar.warning > revealer > box {{
    background-color: {t.warning_bg};
    color: {t.warning_fg};
}}
window.markveil-window infobar.error,
window.markveil-window infobar.error > revealer > box {{
    background-color: {t.caution_bg};
    color: {t.caution_fg};
}}
window.markveil-window infobar label {{
    color: {t.text};
}}
window.markveil-window infobar.warning label {{
    color: {t.warning_fg};
}}
window.markveil-window infobar.error label {{
    color: {t.caution_fg};
}}
window.markveil-window infobar button {{
    background-image: none;
    background-color: transparent;
    color: {t.text};
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 3px 9px;
}}
window.markveil-window infobar button label {{
    color: {t.text};
}}
window.markveil-window infobar button:hover {{
    background-color: {t.surface_alt};
    border-color: {t.accent};
}}

/* Popovers */
popover.markveil-popover,
popover.markveil-popover.background {{
    background-image: none;
    background-color: {t.bg};
    color: {t.text};
    border: 1px solid {t.border_strong};
    box-shadow: none;
}}
popover.markveil-popover button,
popover.markveil-popover modelbutton,
window.markveil-window headerbar.main-headerbar popover.markveil-popover button,
window.markveil-window headerbar.main-headerbar popover.markveil-popover modelbutton {{
    background-image: none;
    background-color: transparent;
    color: {t.text};
    border: none;
    box-shadow: none;
    text-shadow: none;
}}
popover.markveil-popover button label,
popover.markveil-popover modelbutton label,
window.markveil-window headerbar.main-headerbar popover.markveil-popover button label,
window.markveil-window headerbar.main-headerbar popover.markveil-popover modelbutton label {{
    color: {t.text};
    text-shadow: none;
}}
popover.markveil-popover button:hover,
popover.markveil-popover modelbutton:hover,
window.markveil-window headerbar.main-headerbar popover.markveil-popover button:hover,
window.markveil-window headerbar.main-headerbar popover.markveil-popover modelbutton:hover {{
    background-image: none;
    background-color: {t.surface_alt};
    color: {t.heading};
}}
popover.markveil-popover button:disabled,
popover.markveil-popover modelbutton:disabled,
popover.markveil-popover modelbutton:disabled label {{
    color: {t.muted};
    opacity: 1.0;
}}

/* A compact title bar and directly selectable reading modes. */
dialog.markveil-window headerbar.main-headerbar,
window.markveil-window headerbar.main-headerbar {{
    background-image: none;
    background-color: {bar_bg};
    color: {bar_fg};
    border: none;
    border-bottom: 1px solid {t.border};
    box-shadow: none;
    padding: 2px 10px;
    min-height: 40px;
}}
dialog.markveil-window headerbar.main-headerbar .title,
window.markveil-window headerbar.main-headerbar .title,
window.markveil-window headerbar.main-headerbar .location {{
    color: {bar_fg};
    font-weight: 600;
}}
dialog.markveil-window headerbar.main-headerbar button,
window.markveil-window headerbar.main-headerbar button {{
    background-image: none;
    background-color: transparent;
    color: {bar_fg};
    border: 1px solid transparent;
    border-radius: 8px;
    margin: 0;
    box-shadow: none;
    min-height: 26px;
    min-width: 20px;
    padding: 3px 6px;
}}
dialog.markveil-window headerbar.main-headerbar > button image,
window.markveil-window headerbar.main-headerbar > button image,
dialog.markveil-window headerbar.main-headerbar > button label,
window.markveil-window headerbar.main-headerbar > button label,
dialog.markveil-window headerbar.main-headerbar button.titlebutton image,
window.markveil-window headerbar.main-headerbar button.titlebutton image,
window.markveil-window headerbar.main-headerbar .mode-selector button image,
window.markveil-window headerbar.main-headerbar .mode-selector button label {{
    color: {bar_fg};
}}
dialog.markveil-window headerbar.main-headerbar button:hover,
window.markveil-window headerbar.main-headerbar button:hover,
dialog.markveil-window headerbar.main-headerbar > button:checked,
window.markveil-window headerbar.main-headerbar > button:checked {{
    background-color: {bar_hover};
}}
dialog.markveil-window headerbar.main-headerbar > button:checked,
window.markveil-window headerbar.main-headerbar > button:checked {{
    background-color: alpha({bar_fg}, 0.14);
}}
dialog.markveil-window headerbar.main-headerbar > button:active,
window.markveil-window headerbar.main-headerbar > button:active {{
    background-color: alpha({bar_fg}, 0.22);
}}
window.markveil-window headerbar.main-headerbar .workspace-tabs {{
    margin: 6px 6px 6px 0;
}}
window.markveil-window headerbar.main-headerbar .tool-actions button:checked {{
    background-color: alpha({bar_fg}, 0.14);
}}
window.markveil-window headerbar.main-headerbar .tool-actions button label,
window.markveil-window headerbar.main-headerbar .tool-actions button image {{
    color: {bar_fg};
}}
window.markveil-window headerbar.main-headerbar .workspace-tabs button {{
    padding: 3px 8px;
    min-height: 26px;
    font-size: 0.94em;
    font-weight: 500;
}}
window.markveil-window headerbar.main-headerbar .workspace-tabs button:checked {{
    background-color: alpha({bar_fg}, 0.12);
}}
window.markveil-window headerbar.main-headerbar .workspace-tabs button:focus {{
    border-color: {t.accent};
}}
window.markveil-window headerbar.main-headerbar .workspace-tabs button label,
window.markveil-window headerbar.main-headerbar .workspace-tabs button image {{
    color: {bar_fg};
}}
window.markveil-window headerbar.main-headerbar .mode-selector {{
    background-color: alpha({bar_fg}, 0.09);
    border-radius: 11px;
    padding: 3px;
    margin: 6px 0;
}}
window.markveil-window headerbar.main-headerbar .mode-selector button {{
    font-size: 0.94em;
    font-weight: 500;
    min-height: 24px;
    padding: 2px 9px;
}}
window.markveil-window headerbar.main-headerbar.compact button,
window.markveil-window headerbar.main-headerbar.compact .workspace-tabs button,
window.markveil-window headerbar.main-headerbar.compact .mode-selector button {{
    min-width: 18px;
    padding-left: 3px;
    padding-right: 3px;
}}
window.markveil-window headerbar.main-headerbar .mode-selector button:checked,
dialog.markveil-window headerbar.main-headerbar button.suggested-action,
window.markveil-window headerbar.main-headerbar button.suggested-action {{
    background-color: {mode_bg};
    color: {mode_fg};
    box-shadow: 0 1px 2px rgba(0,0,0,0.13);
}}
window.markveil-window headerbar.main-headerbar .mode-selector button:checked image,
window.markveil-window headerbar.main-headerbar .mode-selector button:checked label,
dialog.markveil-window headerbar.main-headerbar button.suggested-action label,
window.markveil-window.clip-batch headerbar.main-headerbar button.suggested-action label,
dialog.markveil-window headerbar.main-headerbar button.suggested-action image,
window.markveil-window headerbar.main-headerbar button.suggested-action image {{
    color: {mode_fg};
}}
window.markveil-window.clip-batch headerbar.main-headerbar button.suggested-action:disabled {{
    background-color: transparent;
    border-color: transparent;
    box-shadow: none;
}}
window.markveil-window.clip-batch headerbar.main-headerbar button.suggested-action:disabled label {{
    color: alpha({bar_fg}, 0.65);
}}
dialog.markveil-window headerbar.main-headerbar > button:focus,
window.markveil-window headerbar.main-headerbar > button:focus,
window.markveil-window headerbar.main-headerbar .mode-selector button:focus {{
    outline-color: {bar_fg};
}}
window.markveil-window headerbar.main-headerbar .mode-selector button:checked:focus,
dialog.markveil-window headerbar.main-headerbar button.suggested-action:focus,
window.markveil-window headerbar.main-headerbar button.suggested-action:focus {{
    outline-color: {mode_fg};
}}

/* Document launch commands and the local library. */
window.markveil-window .welcome-title {{
    color: {t.heading};
    font-family: "Bitstream Charter", Georgia, serif;
    font-size: 38px;
    font-weight: normal;
}}
window.markveil-window .welcome-actions {{
    margin-bottom: 28px;
}}
window.markveil-window .welcome-actions button {{
    padding: 5px 12px;
    min-height: 30px;
    border-radius: 9px;
    font-weight: 500;
}}
window.markveil-window .welcome-actions .launch-primary {{
    margin-bottom: 8px;
    min-height: 40px;
    font-weight: 600;
}}
window.markveil-window .welcome-actions .launch-primary:not(.suggested-action) {{
    border-color: {t.border};
}}
window.markveil-window .welcome-actions button.launch-history {{
    padding: 5px 7px;
    min-width: 16px;
}}
window.markveil-window .launch-clipboard button:first-child {{
    padding-right: 1px;
}}
window.markveil-window .welcome-actions .launch-command,
window.markveil-window .library-tabs button {{
    background-color: transparent;
    border: 1px solid transparent;
    box-shadow: none;
}}
window.markveil-window .welcome-actions button:not(.suggested-action) image {{
    color: {t.accent};
}}
window.markveil-window .welcome-actions button label.shortcut-hint,
dialog.markveil-window label.shortcut-key {{
    font-size: 0.86em;
    font-weight: 500;
    color: {t.muted};
    padding: 2px 6px;
    background-color: alpha({t.heading}, 0.055);
    border-radius: 5px;
}}
window.markveil-window .welcome-actions button.suggested-action label.shortcut-hint {{
    color: {t.accent_contrast};
    background-color: alpha({t.accent_contrast}, 0.13);
}}
window.markveil-window .welcome-actions button:not(.suggested-action):hover,
window.markveil-window .library-tabs button:hover {{
    background-color: {t.surface_alt};
}}
window.markveil-window .welcome-actions button:not(.suggested-action):active {{
    background-color: {t.selection_bg};
}}
window.markveil-window .library-tabs {{
    border-bottom: 1px solid {t.border};
    margin-bottom: 12px;
}}
window.markveil-window .library-tabs button {{
    border-radius: 6px 6px 0 0;
    padding: 8px 12px;
    min-height: 22px;
    font-weight: 600;
}}
window.markveil-window .library-tabs button label {{
    color: {t.muted};
}}
window.markveil-window .library-tabs button:checked {{
    box-shadow: inset 0 -2px {t.accent};
}}
window.markveil-window .library-tabs button:checked label {{
    color: {t.accent};
}}

/* Sidebar, StatusBar, Search/Tool Bars */
window.markveil-window .mdv-sidebar,
window.markveil-window .search-bar {{
    background-image: none;
    background-color: {t.surface};
    color: {t.text};
}}
window.markveil-window .mdv-sidebar list,
window.markveil-window .mdv-sidebar viewport,
window.markveil-window .preview-scrolled viewport {{
    background-image: none;
    background-color: transparent;
    color: {t.text};
}}
window.markveil-window .mdv-sidebar list {{
    padding: 0 10px;
}}
window.markveil-window .mdv-sidebar list row {{
    background-image: none;
    background-color: transparent;
    padding: 3px 8px;
    border-radius: 7px;
    color: {t.muted};
    min-height: 24px;
    transition: background-color 110ms ease-out;
}}
window.markveil-window .mdv-sidebar list row label {{
    color: {t.text};
}}
window.markveil-window .mdv-sidebar list row .muted-label {{
    color: {t.muted};
}}
window.markveil-window .mdv-sidebar list row:hover {{
    background-image: none;
    background-color: {t.surface_alt};
}}
window.markveil-window .mdv-sidebar treeview.document-outline {{
    color: {t.text};
    background-color: {t.surface};
    font-size: 0.96em;
}}
window.markveil-window .mdv-sidebar treeview.document-outline:hover {{
    background-color: {t.surface_alt};
}}
window.markveil-window .mdv-sidebar treeview.document-outline:selected {{
    background-color: {t.accent_soft};
    color: {t.accent};
}}
window.markveil-window .mdv-sidebar list row:selected {{
    background-image: none;
    background-color: {t.selection_bg};
    color: {t.selection_text};
}}
window.markveil-window .mdv-sidebar list row:selected label,
window.markveil-window .mdv-sidebar list row:selected image {{
    color: {t.selection_text};
}}
window.markveil-window .mdv-sidebar .open-documents row {{
    min-height: 28px;
    padding: 4px 6px 4px 10px;
    font-weight: 500;
}}
window.markveil-window .mdv-sidebar .open-documents row:selected {{
    font-weight: 600;
}}
window.markveil-window .mdv-sidebar .open-documents row:not(:selected) image {{
    color: {t.muted};
}}

/* Sidebar & Bar Flat Buttons (with explicit enabled/hover/checked/disabled states) */
window.markveil-window .clip-order button,
window.markveil-window .mdv-sidebar button,
window.markveil-window .mdv-statusbar button,
window.markveil-window .search-bar button,
window.markveil-window .mdv-sidebar .document-close,
window.markveil-window .document-close {{
    background-image: none;
    background-color: transparent;
    color: {t.text};
    border: 1px solid transparent;
    box-shadow: none;
    text-shadow: none;
    border-radius: 8px;
    min-height: 24px;
    min-width: 18px;
    padding: 3px 6px;
    opacity: 1.0;
}}
window.markveil-window .mdv-sidebar button label,
window.markveil-window .mdv-sidebar button image,
window.markveil-window .mdv-statusbar button label,
window.markveil-window .mdv-statusbar button image,
window.markveil-window .search-bar button label,
window.markveil-window .search-bar button image {{
    color: {t.text};
    text-shadow: none;
    opacity: 1.0;
}}
window.markveil-window .clip-order button:hover,
window.markveil-window .mdv-sidebar button:hover,
window.markveil-window .mdv-statusbar button:hover,
window.markveil-window .search-bar button:hover {{
    background-image: none;
    background-color: {t.surface_alt};
    color: {t.heading};
}}
window.markveil-window .mdv-sidebar button:checked,
window.markveil-window .search-bar button:checked {{
    background-image: none;
    background-color: {t.selection_bg};
    color: {t.selection_text};
    border-color: {t.border_strong};
}}
window.markveil-window .mdv-sidebar button:checked label,
window.markveil-window .mdv-sidebar button:checked image,
window.markveil-window .search-bar button:checked label {{
    color: {t.selection_text};
}}
window.markveil-window .clip-order button:disabled,
window.markveil-window .mdv-sidebar button:disabled,
window.markveil-window .mdv-statusbar button:disabled,
window.markveil-window .search-bar button:disabled {{
    background-image: none;
    background-color: transparent;
    color: {t.muted};
    border-color: transparent;
    opacity: 1.0;
}}
window.markveil-window .clip-order button:disabled image {{
    opacity: 0.5;
}}
window.markveil-window .mdv-sidebar button:disabled label,
window.markveil-window .mdv-sidebar button:disabled image,
window.markveil-window .mdv-statusbar button:disabled label,
window.markveil-window .mdv-statusbar button:disabled image,
window.markveil-window .search-bar button:disabled label,
window.markveil-window .search-bar button:disabled image {{
    color: {t.muted};
    opacity: 1.0;
}}

/* A quiet inset separates quotations from the reviewer's own words. */
window.markveil-window .mdv-sidebar .review-quote {{
    border-left: 2px solid {t.border_strong};
    padding-left: 9px;
    color: {t.muted};
    font-size: 0.94em;
}}

/* Sidebar tabs, current section, and row actions */
window.markveil-window .sidebar-tabs {{
    margin: 14px 10px 8px;
    border-bottom: 1px solid {t.border};
}}
window.markveil-window .mdv-sidebar .sidebar-tabs button {{
    min-width: 0;
    min-height: 26px;
    padding: 7px 2px 9px;
    border: none;
    border-radius: 7px 7px 0 0;
    font-size: 0.87em;
    font-weight: 500;
}}
window.markveil-window .mdv-sidebar .sidebar-tabs button image,
window.markveil-window .mdv-sidebar .sidebar-tabs button label {{
    color: {t.muted};
    padding: 0;
}}
window.markveil-window .mdv-sidebar .sidebar-tabs button:hover {{
    background-color: {t.surface_alt};
}}
window.markveil-window .mdv-sidebar .sidebar-tabs button:checked {{
    background-color: transparent;
    box-shadow: inset 0 -2px {t.accent};
}}
window.markveil-window .mdv-sidebar .sidebar-tabs button:checked image,
window.markveil-window .mdv-sidebar .sidebar-tabs button:checked label {{
    color: {t.accent};
}}
window.markveil-window .document-close {{
    padding: 0 3px;
    min-width: 16px;
    min-height: 22px;
    border-radius: 6px;
}}
window.markveil-window .mdv-sidebar .document-close:hover,
window.markveil-window .document-close:hover {{
    background-color: alpha({t.heading}, 0.10);
}}
window.markveil-window .rail-heading {{
    padding: 10px 12px 4px 20px;
}}
window.markveil-window .rail-title {{
    font-weight: 600;
    color: {t.heading};
}}

window.markveil-window .env-browser {{
    padding: 10px 12px 6px;
}}
window.markveil-window .mdv-sidebar .env-browser {{
    padding: 8px 12px 6px;
}}
window.markveil-window .mdv-sidebar .env-browser entry,
window.markveil-window .mdv-sidebar .env-browser combobox button.combo {{
    min-height: 22px;
    padding: 4px 8px;
    border-radius: 7px;
}}
window.markveil-window .mdv-sidebar .env-browser .sidebar-section-title {{
    font-size: 0.96em;
    font-weight: 600;
}}
window.markveil-window .env-browser .env-results {{
    background-color: transparent;
    padding: 2px 0;
}}
window.markveil-window .env-browser entry image {{
    color: {t.muted};
    opacity: 1;
}}
window.markveil-window .env-browser .env-empty,
window.markveil-window .env-browser .env-meta,
window.markveil-window .env-browser .env-count,
window.markveil-window .env-browser .env-results row .env-meta,
window.markveil-window .env-browser .env-results row .env-count {{
    color: {t.muted};
}}
window.markveil-window .env-browser .env-empty {{
    padding: 12px 6px;
}}
window.markveil-window .env-browser .env-meta,
window.markveil-window .env-browser .env-count {{
    font-size: 0.9em;
}}
window.markveil-window .env-browser .env-results row,
window.markveil-window .welcome-recent row {{
    background-image: none;
    background-color: transparent;
    padding: 4px 6px;
    min-height: 24px;
}}
window.markveil-window .env-browser .env-name {{
    font-weight: 500;
}}
window.markveil-window .mdv-sidebar .env-browser .env-results row {{
    padding: 5px 8px;
}}
window.markveil-window .env-browser .env-results row.env-more label {{
    color: {t.accent};
}}
window.markveil-window .env-browser .env-results row:hover,
window.markveil-window .welcome-recent row:hover {{
    background-color: {t.surface_alt};
}}
window.markveil-window list.welcome-recent {{
    background-color: transparent;
}}
window.markveil-window .empty-library image,
window.markveil-window .empty-library label {{
    color: {t.muted};
}}
window.markveil-window .empty-library {{
    border: 1px dashed {t.border_strong};
    border-radius: 8px;
    padding: 36px 12px;
}}
window.markveil-window .env-browser.welcome-env {{
    padding: 10px 2px 0;
    border-top: 1px solid {t.border};
}}
window.markveil-window .env-browser.welcome-env .env-results row,
window.markveil-window list.welcome-recent row {{
    padding: 11px 12px;
    border-radius: 8px;
}}
window.markveil-window list.welcome-recent row image {{
    color: {t.accent};
}}
window.markveil-window list.welcome-recent .recent-name {{
    font-weight: 600;
}}
window.markveil-window list.welcome-recent .muted-label {{
    font-size: 0.92em;
}}

/* Tool bars, notebook, and editor */
window.markveil-window .review-comment-card {{
    padding: 2px 0 10px;
    border-bottom: 1px solid {t.border};
}}
window.markveil-window .context-metric-card {{
    padding: 8px 6px;
    margin: 1px 10px;
    border-bottom: 1px solid {t.border};
}}
window.markveil-window .search-bar {{
    padding: 7px 10px;
    border-bottom: 1px solid {t.border};
}}
window.markveil-window .search-bar button {{
    padding: 2px 4px;
}}
window.markveil-window .search-bar .watch-indicator {{
    color: {t.accent};
}}
window.markveil-window .search-match-label {{
    padding: 0 4px;
    font-weight: 600;
}}
window.markveil-window .search-bar.review-bar {{
    padding: 2px 8px;
}}
window.markveil-window .search-bar.review-bar button,
window.markveil-window .mdv-sidebar .review-comment-card button {{
    min-height: 24px;
    padding: 1px 5px;
}}
window.markveil-window .search-bar.review-bar label {{
    font-size: 0.94em;
}}
window.markveil-window .search-bar.review-bar button.review-action label {{
    color: {t.heading};
    font-weight: 600;
}}
window.markveil-window .mdv-statusbar {{
    background-image: none;
    background-color: {t.bg};
    border-top: 1px solid {t.border};
    padding: 3px 12px;
    font-size: 0.9em;
    color: {t.muted};
}}
window.markveil-window .mdv-statusbar label {{
    color: {t.muted};
}}
window.markveil-window .mdv-statusbar button {{
    min-height: 22px;
    min-width: 18px;
    padding: 1px 5px;
    border-radius: 6px;
}}
dialog.markveil-window entry selection,
dialog.markveil-window textview text selection,
window.markveil-window entry selection,
window.markveil-window textview:not(.editor-source) text selection {{
    background-color: {t.selection_bg};
    color: {t.selection_text};
}}
dialog.markveil-window button:focus,
dialog.markveil-window switch:focus {{
    outline-color: {t.accent};
}}
dialog.markveil-window button.suggested-action:focus {{
    outline-color: {t.accent_contrast};
}}
window.markveil-window paned > separator {{
    background-image: none;
    min-width: 1px;
    background-color: {t.border};
}}
window.markveil-window notebook > header {{
    background-image: none;
    background-color: {t.surface};
    border: 0;
}}
window.markveil-window notebook > header tab {{
    background-image: none;
    background-color: transparent;
    color: {t.muted};
}}
window.markveil-window notebook > header tab label {{
    color: {t.muted};
}}
window.markveil-window notebook > header tab:checked {{
    color: {t.heading};
    box-shadow: inset 0 -2px {t.accent};
}}
window.markveil-window notebook > header tab:checked label {{
    color: {t.heading};
}}
window.markveil-window .preview-scrolled {{
    background-color: {t.bg};
}}
window.markveil-window textview.editor-source,
window.markveil-window textview.editor-source text {{
    font-family: "IBM Plex Mono", "Ubuntu Mono", monospace;
    font-size: {editor_pt}pt;
}}
window.markveil-window progressbar trough {{
    background-color: {t.surface_alt};
    min-height: 4px;
    border: 0;
}}
window.markveil-window progressbar progress {{
    background-color: {t.accent};
    min-height: 4px;
    border: 0;
}}
/* Application menu rows, annotations and submenu headers */
popover.markveil-popover.app-menu {{
    background-color: {t.surface};
    border-radius: 12px;
    box-shadow: 0 3px 9px rgba(0, 0, 0, 0.16);
    font-family: "IBM Plex Sans", "Inter", "Cantarell", "Noto Sans", sans-serif;
}}
popover.markveil-popover.app-menu viewport {{
    background-image: none;
    background-color: transparent;
}}
popover.markveil-popover.app-menu .menu-page button,
popover.markveil-popover.app-menu .menu-page modelbutton,
popover.markveil-popover.app-menu .menu-page checkbutton {{
    background-image: none;
    background-color: transparent;
    color: {t.text};
    border: none;
    border-radius: 7px;
    box-shadow: none;
    text-shadow: none;
    font-size: 1.03em;
    font-weight: 500;
    min-height: 22px;
    padding: 5px 11px;
    transition: background-color 110ms ease-out;
}}
popover.markveil-popover.app-menu .menu-page .menu-back {{
    font-weight: 600;
}}
popover.markveil-popover.app-menu modelbutton arrow {{
    color: {t.muted};
}}
popover.markveil-popover.app-menu separator {{
    background-color: {t.border};
    margin: 0 8px;
}}
popover.markveil-popover.app-menu .menu-page label.menu-secondary {{
    color: {t.muted};
    font-size: 0.9em;
    font-weight: 400;
}}
popover.markveil-popover.app-menu .menu-page .menu-action:disabled label {{
    color: {t.muted};
    opacity: 0.82;
}}
popover.markveil-popover.app-menu .menu-page button:hover:not(:disabled),
popover.markveil-popover.app-menu .menu-page modelbutton:hover,
popover.markveil-popover.app-menu .menu-page checkbutton:hover {{
    background-color: {t.surface_alt};
}}
popover.markveil-popover.app-menu .menu-page button:focus,
popover.markveil-popover.app-menu .menu-page modelbutton:focus,
popover.markveil-popover.app-menu .menu-page checkbutton:focus {{
    outline: 1px solid alpha({t.accent}, 0.8);
    outline-offset: -2px;
}}

/* Notes, import results and secondary dialogs */
dialog.markveil-window .shortcut-title {{
    color: {t.heading};
    font-size: 1.1em;
    font-weight: 600;
}}
window.markveil-window .results-frame,
dialog.markveil-window .results-frame,
dialog.markveil-window scrolledwindow.frame {{
    border: 1px solid {t.border};
    border-radius: 4px;
    background-color: {t.bg};
}}
window.markveil-window separator {{
    background-color: {t.border};
}}
.markveil-window .results-frame treeview header button {{
    background-color: {t.surface};
    border: none;
    border-bottom: 1px solid {t.border};
    border-radius: 0;
    padding: 6px 9px;
}}
.markveil-window .results-frame treeview header button label {{
    color: {t.muted};
    font-weight: 600;
    font-size: 0.92em;
}}
/* Project conversations and activity panel */
.boards .board-list, .boards .board-team,
.boards .board-list viewport, .boards .board-team viewport {{
    background-color: {t.surface};
}}
.boards .board-divider {{
    background-image: linear-gradient(to right, transparent 4px, {t.border_strong} 4px,
                                      {t.border_strong} 5px, transparent 5px);
}}
.boards .board-divider:hover, .boards .board-divider:focus {{
    background-image: linear-gradient(to right, transparent 3px, {t.accent} 3px,
                                      {t.accent} 6px, transparent 6px);
}}
.boards .board-heading {{ font-size: 1.15em; font-weight: 700; color: {t.heading}; }}
.boards .board-section {{ font-weight: 600; color: {t.muted}; font-size: 0.94em; }}
.boards .board-author {{ font-weight: 700; color: {t.heading}; }}
.boards .board-intro {{ padding: 16px 20px; border-bottom: 1px solid {t.border}; }}
.boards .board-message {{ padding: 13px 14px 13px 18px; }}
.boards .board-meta, .boards button .board-meta {{ font-size: 0.9em; color: {t.muted}; }}
.boards .board-quote {{
    border-left: 2px solid {t.accent_border};
    color: {t.muted};
    padding-left: 8px;
    font-size: 0.95em;
}}
.boards .board-avatar {{
    border-radius: 50%;
    min-height: 32px;
    min-width: 32px;
    font-weight: 700;
    color: {t.important_fg};
    background-color: {t.important_bg};
}}
.boards .board-avatar.human {{ background-color: {t.note_bg}; color: {t.note_fg}; }}
.boards .board-avatar.bot {{ background-color: {t.warning_bg}; color: {t.warning_fg}; }}
.boards .member {{ padding: 7px 0 10px; border-bottom: 1px solid {t.border}; }}
.boards .work-state {{
    background-color: {t.surface_alt};
    color: {t.muted};
    font-size: 0.86em;
    font-weight: 600;
    border-radius: 5px;
    padding: 2px 6px;
}}
.boards .work-state.working {{ color: {t.note_fg}; background-color: {t.note_bg}; }}
.boards .work-state.blocked {{ color: {t.caution_fg}; background-color: {t.caution_bg}; }}
.boards .work-state.done {{ color: {t.tip_fg}; background-color: {t.tip_bg}; }}
.boards .board-warning {{ color: {t.caution_fg}; }}
.boards button.board-quiet {{
    background-color: transparent;
    border: 1px solid transparent;
    box-shadow: none;
    min-height: 22px;
    min-width: 18px;
    padding: 3px 5px;
}}
.boards button.board-link {{ padding: 5px 9px; }}
.boards button.board-quiet:hover {{ background-color: {t.surface_alt}; }}
.boards button.board-quiet:focus {{ border-color: {t.accent}; }}
.boards button.selected-board {{ background-color: {t.selection_bg}; }}
.boards button.selected-board label {{ color: {t.selection_text}; font-weight: 600; }}
.boards .board-input {{ border: 1px solid {t.border_strong}; border-radius: 8px; padding: 2px; }}

window.quick-note textview text {{
    font-size: 1.1em;
}}
window.quick-note .note-footer {{
    border-top: 1px solid {t.border};
    padding: 10px 12px;
    background-color: {t.surface};
}}
window.quick-note .note-footer .muted-label {{
    font-size: 0.92em;
}}
.markveil-window .results-frame treeview.view,
.clipboard-picker treeview.view,
.clipboard-picker textview.clipboard-preview,
.clipboard-picker textview.clipboard-preview text {{
    background-color: {t.bg};
    color: {t.text};
}}
.markveil-window .results-frame treeview.view:hover,
.clipboard-picker treeview.view:hover {{
    background-color: {t.surface_alt};
}}
.markveil-window .results-frame treeview.view:selected,
.clipboard-picker treeview.view:selected {{
    background-color: {t.selection_bg};
    color: {t.selection_text};
}}
.markveil-window .results-frame treeview.view:focus,
.clipboard-picker treeview.view:focus {{
    outline-color: {t.accent};
}}
.clipboard-picker .clip-detail {{
    border-left: 1px solid {t.border};
    padding-left: 12px;
}}
window.markveil-window .clipboard-picker button.flat {{
    background: transparent;
    border-color: transparent;
    box-shadow: none;
    color: {t.accent};
}}
window.markveil-window .clipboard-picker button.flat:hover,
window.markveil-window .clipboard-picker button.flat:focus {{
    background-color: {t.surface_alt};
}}
.clipboard-picker .clipboard-footer {{
    border-top: 1px solid {t.border};
    padding-top: 7px;
    font-size: 0.92em;
}}
.clipboard-picker .clipboard-copy-hint {{
    color: {t.text};
    font-weight: 500;
}}
.clipboard-picker .clipboard-project-row button {{
    min-width: 26px;
    min-height: 24px;
    padding: 0 2px;
}}
.clipboard-picker .clipboard-project-row .project-recording {{
    color: {t.text};
    font-weight: 600;
}}
.clipboard-picker .clipboard-project-row button.recording-stop {{
    background-image: none;
    background-color: #c22137;
    border-color: #a81c30;
    color: white;
}}
.clipboard-picker .clipboard-project-row button.recording-stop:hover {{
    background-color: #a81c30;
}}
.clipboard-picker .clipboard-project-row button.recording-stop image {{
    color: white;
}}
.clipboard-picker headerbar.main-headerbar .new-clipboard-project:disabled image {{
    opacity: 0.4;
}}
popover.markveil-popover.clipboard-actions checkbutton check {{
    min-width: 14px;
    min-height: 14px;
    margin-right: 9px;
    padding: 0;
    border-radius: 3px;
}}

window.markveil-window button:focus,
window.markveil-window row:focus,
window.markveil-window checkbutton:focus,
window.markveil-window radiobutton:focus {{
    outline-style: solid;
    outline-width: 1px;
    outline-offset: -2px;
    outline-color: {t.accent};
}}
window.markveil-window button.suggested-action:focus {{
    outline-color: {t.accent_contrast};
}}
"""
