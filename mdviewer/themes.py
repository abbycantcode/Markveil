"""Reading palettes and document CSS for Markveil."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

if TYPE_CHECKING:
    from pygments.style import Style


@dataclass(frozen=True)
class ThemeSpec:
    """Complete semantic color and rendering token specification for a theme."""

    id: str
    name: str
    is_dark: bool

    # Core surfaces & typography
    bg: str
    surface: str
    surface_alt: str
    text: str
    heading: str
    muted: str
    border: str
    border_subtle: str
    border_strong: str

    # Primary accent & selection
    accent: str
    accent_hover: str
    accent_soft: str
    accent_border: str
    accent_contrast: str
    selection_bg: str
    selection_text: str

    # Code, blockquote, kbd
    code_inline_bg: str
    code_bg: str
    kbd_bg: str
    kbd_border: str
    mark_bg: str
    mark_text: str

    # Watch mode changed-block highlight
    watch_bg_rest: str

    # Admonition semantic ink colors (WCAG AA >= 4.5:1 on bg & alert bg)
    note_fg: str
    note_bg: str
    tip_fg: str
    tip_bg: str
    important_fg: str
    important_bg: str
    warning_fg: str
    warning_bg: str
    caution_fg: str
    caution_bg: str

    # Diff view semantic colors
    diff_add_bg: str
    diff_add_word_bg: str
    diff_add_fg: str
    diff_add_gutter: str
    diff_del_bg: str
    diff_del_word_bg: str
    diff_del_fg: str
    diff_del_gutter: str
    diff_hunk_bg: str
    diff_hunk_fg: str

    # Technical validation badges
    valid_fg: str
    valid_bg: str
    valid_border: str
    invalid_fg: str
    invalid_bg: str
    invalid_border: str

    # JSON tree syntax ink
    json_key: str
    json_string: str
    json_number: str
    json_bool: str
    json_null: str

    # Scrollbars
    scrollbar_thumb: str
    scrollbar_thumb_hover: str

    # Editor and syntax inks. Shared by GtkSourceView, Pygments and the
    # structured viewer so switching mode doesn't change the meaning of color.
    editor_bg: str
    current_line: str
    syntax_keyword: str
    syntax_string: str
    syntax_number: str
    syntax_function: str
    syntax_type: str
    syntax_comment: str


def _mix(base: str, ink: str, coverage: float) -> str:
    """Precompose a tint once. GTK, source XML and WebKit get identical opaque RGB."""
    src, dest = bytes.fromhex(base[1:]), bytes.fromhex(ink[1:])
    return "#" + bytes(round(a + (b - a) * coverage) for a, b in zip(src, dest)).hex().upper()


def _palette(
    key: str, name: str, *, dark: bool = True,
    canvas: str, panel: str, hover: str, ink: str, title: str, muted: str,
    accent: str, line: str, selection: str, blue: str, green: str, violet: str,
    amber: str, red: str, cyan: str, keyword: str | None = None,
    string: str | None = None, number: str | None = None, function: str | None = None,
) -> ThemeSpec:
    """Translate the characteristic colors of an edition into component roles."""
    def tint(ink: str, amount: float = 0.09) -> str:
        return _mix(canvas, ink, amount)

    border = tint(ink, 0.16 if dark else 0.14)
    strong = tint(ink, 0.33)
    add, remove = tint(green), tint(red)
    active = tint(accent, 0.14 if dark else 0.115)
    return ThemeSpec(
        id=key, name=name, is_dark=dark, bg=canvas, surface=panel, surface_alt=hover,
        text=ink, heading=title, muted=muted, border=border,
        border_subtle=tint(ink, 0.09), border_strong=strong,
        accent=accent, accent_hover=_mix(accent, title, 0.2), accent_soft=active,
        accent_border=tint(accent, 0.46), accent_contrast=panel if dark else canvas,
        selection_bg=selection, selection_text=title,
        code_inline_bg=hover, code_bg=panel, kbd_bg=canvas, kbd_border=strong,
        mark_bg=tint(amber, 0.28) if dark else "#FBE5A7", mark_text=title,
        watch_bg_rest=tint(accent, 0.075),
        note_fg=blue, note_bg=tint(blue), tip_fg=green, tip_bg=add,
        important_fg=violet, important_bg=tint(violet),
        warning_fg=amber, warning_bg=tint(amber), caution_fg=red, caution_bg=remove,
        diff_add_bg=add, diff_add_word_bg=tint(green, 0.22), diff_add_fg=_mix(green, title, 0.32),
        diff_add_gutter=tint(green, 0.14), diff_del_bg=remove, diff_del_word_bg=tint(red, 0.22),
        diff_del_fg=_mix(red, title, 0.32), diff_del_gutter=tint(red, 0.14),
        diff_hunk_bg=tint(blue), diff_hunk_fg=blue,
        valid_fg=green, valid_bg=add, valid_border=tint(green, 0.37),
        invalid_fg=red, invalid_bg=remove, invalid_border=tint(red, 0.37),
        json_key=blue, json_string=string or green, json_number=number or amber,
        json_bool=keyword or violet, json_null=muted,
        scrollbar_thumb=tint(muted, 0.45), scrollbar_thumb_hover=tint(muted, 0.75),
        editor_bg=canvas, current_line=line, syntax_keyword=keyword or violet,
        syntax_string=string or green, syntax_number=number or amber,
        syntax_function=function or blue, syntax_type=cyan, syntax_comment=muted,
    )


# The anchors are deliberately hand-tuned. Several original palette colors
# (especially comments and red) need extra contrast on a highlighted line.
_PALETTES = (
    _palette(
        "folio", "Folio", dark=False,
        canvas="#FBFAF6", panel="#F2F1EC", hover="#E8E8E2",
        ink="#303836", title="#192825", muted="#596761",
        accent="#08695E", line="#E5EFEB", selection="#BBDCD4",
        blue="#255988", green="#3B642F", violet="#76428C", amber="#874714",
        red="#A23342", cyan="#126558",
    ),
    _palette(
        "tokyo-night", "Tokyo Night",
        canvas="#1A1B26", panel="#16161E", hover="#292E42",
        ink="#C0CAF5", title="#E1E7FF", muted="#A0ACD2",
        accent="#82ABFF", line="#24283B", selection="#344B78",
        blue="#82ABFF", green="#9ECE6A", violet="#BB9AF7", amber="#E0AF68",
        red="#FF839B", cyan="#7DCFFF", number="#FF9E64",
    ),
    _palette(
        "catppuccin", "Catppuccin",
        canvas="#1E1E2E", panel="#181825", hover="#313244",
        ink="#CDD6F4", title="#E6E9FF", muted="#A6ADC8",
        accent="#CBA6F7", line="#2A2A3E", selection="#494665",
        blue="#89B4FA", green="#A6E3A1", violet="#CBA6F7", amber="#F9E2AF",
        red="#F38BA8", cyan="#94E2D5", number="#FAB387",
    ),
    _palette(
        "monokai", "Monokai",
        canvas="#272822", panel="#1F201C", hover="#383933",
        ink="#F8F8F2", title="#FFFFFB", muted="#B6B6A4",
        accent="#A6E22E", line="#35362F", selection="#535447",
        blue="#66D9EF", green="#A6E22E", violet="#C4A0FF", amber="#FFB454",
        red="#FF779F", cyan="#66D9EF", keyword="#FF779F", string="#E6DB74",
        number="#C4A0FF", function="#A6E22E",
    ),
    _palette(
        "nord", "Nord",
        canvas="#2E3440", panel="#272D38", hover="#3B4252",
        ink="#D8DEE9", title="#ECEFF4", muted="#B1BFD4",
        accent="#88C4D6", line="#394152", selection="#465975",
        blue="#96BEE5", green="#AED298", violet="#D9AED3", amber="#EBCB8B",
        red="#FF9CA5", cyan="#94CECC", keyword="#96BEE5", number="#D9AED3",
        function="#88C4D6",
    ),
    _palette(
        "kanagawa", "Kanagawa",
        canvas="#1F1F28", panel="#191920", hover="#323240",
        ink="#DCD7BA", title="#F0EBD3", muted="#B2AFA4",
        accent="#E6C384", line="#2A2A37", selection="#2D4F67",
        blue="#91B1ED", green="#A5C778", violet="#C1A1E8", amber="#E6C384",
        red="#F68B97", cyan="#8BC5BA", number="#FFA066",
    ),
    _palette(
        "rose-pine", "Rosé Pine",
        canvas="#191724", panel="#15131E", hover="#2D293D",
        ink="#E0DEF4", title="#F4EFFD", muted="#ADA7C5",
        accent="#EBBCBA", line="#262335", selection="#494260",
        blue="#9CCFD8", green="#92D5C0", violet="#C4A7E7", amber="#F6C177",
        red="#EB82A6", cyan="#9CCFD8", string="#F6C177", number="#EBBCBA",
        function="#EBBCBA",
    ),
)

THEMES = {theme.id: theme for theme in _PALETTES}
THEME_ORDER = tuple(THEMES)

# Accept earlier settings and command lines without advertising retired themes.
_ALIASES = {
    "paper": "folio", "sepia": "folio", "light": "folio",
    "nordic": "nord", "obsidian": "tokyo-night", "dark": "tokyo-night",
    "tokyonight": "tokyo-night", "rosepine": "rose-pine", "system": "auto",
}

_FONT_SANS = '"Geist", "Inter", "Noto Sans", "Cantarell", "Segoe UI", sans-serif'
_FONT_MONO = '"Geist Mono", "JetBrains Mono", "Cascadia Mono", "DejaVu Sans Mono", monospace'


def theme_preference(value: str) -> str:
    """Normalize a CLI or stored preference while retaining the system choice."""
    key = value.strip().casefold().replace("é", "e").replace(" ", "-").replace("_", "-")
    return _ALIASES.get(key, key)


def resolve_theme_id(theme_id: str | None, system_dark: bool = False) -> str:
    """Resolve auto and unknown values only after the desktop preference is known."""
    key = theme_preference(theme_id or "auto")
    if key in THEMES:
        return key
    return "tokyo-night" if system_dark else "folio"


def is_dark_theme(theme_id: str) -> bool:
    """Return True if the resolved theme uses a dark palette."""
    return THEMES[resolve_theme_id(theme_id)].is_dark


@lru_cache(maxsize=8)
def get_pygments_style(theme_id: str) -> type[Style]:
    """Use one syntax palette in fenced blocks, source previews and GtkSourceView."""
    from pygments.style import Style
    from pygments.token import Comment, Error, Generic, Keyword, Name, Number, Operator, String

    t = THEMES[resolve_theme_id(theme_id)]

    class DocumentStyle(Style):
        background_color = t.code_bg
        highlight_color = t.current_line
        styles = {
            Comment: f"italic {t.syntax_comment}",
            Comment.Preproc: t.syntax_keyword,
            Keyword: f"bold {t.syntax_keyword}",
            Keyword.Type: t.syntax_type,
            Name.Builtin: t.syntax_type,
            Name.Class: f"bold {t.syntax_type}",
            Name.Function: t.syntax_function,
            Name.Attribute: t.syntax_function,
            Name.Decorator: t.syntax_number,
            Name.Constant: t.syntax_number,
            Name.Tag: t.syntax_keyword,
            Operator.Word: t.syntax_keyword,
            String: t.syntax_string,
            String.Escape: t.syntax_number,
            Number: t.syntax_number,
            Generic.Heading: f"bold {t.heading}",
            Generic.Strong: "bold",
            Generic.Emph: "italic",
            Generic.Deleted: t.caution_fg,
            Generic.Inserted: t.tip_fg,
            Error: f"underline {t.caution_fg}",
        }

    return DocumentStyle


def get_bg_hex(theme_id: str) -> str:
    """Return the primary page background hex color for the resolved theme."""
    return THEMES[resolve_theme_id(theme_id)].bg


def get_mermaid_theme_vars(theme_id: str) -> dict[str, object]:
    """Return Mermaid themeVariables matched tightly to the resolved theme."""
    t = THEMES[resolve_theme_id(theme_id)]
    return {
        "darkMode": t.is_dark,
        "fontFamily": _FONT_SANS,
        "fontSize": "14px",
        "background": t.bg,
        "mainBkg": t.surface,
        "primaryColor": t.surface,
        "primaryTextColor": t.text,
        "primaryBorderColor": t.border_strong,
        "secondaryColor": t.surface_alt,
        "secondaryTextColor": t.text,
        "secondaryBorderColor": t.border,
        "tertiaryColor": t.bg,
        "tertiaryTextColor": t.text,
        "tertiaryBorderColor": t.border,
        "lineColor": t.muted,
        "textColor": t.text,
        "nodeBkg": t.surface,
        "nodeBorder": t.border_strong,
        "nodeTextColor": t.text,
        "clusterBkg": t.bg,
        "clusterBorder": t.border_strong,
        "titleColor": t.heading,
        "edgeLabelBackground": t.bg,
        "actorBkg": t.surface,
        "actorBorder": t.border_strong,
        "actorTextColor": t.text,
        "actorLineColor": t.border_strong,
        "signalColor": t.muted,
        "signalTextColor": t.text,
        "labelBoxBkgColor": t.surface,
        "labelBoxBorderColor": t.border,
        "labelTextColor": t.text,
        "noteBkgColor": t.surface_alt,
        "noteBorderColor": t.accent,
        "noteTextColor": t.text,
        "activationBkgColor": t.surface_alt,
        "activationBorderColor": t.accent,
        "sectionBkgColor": t.surface,
        "altSectionBkgColor": t.bg,
        "gridColor": t.border,
    }


def _svg_icon_uri(svg_inner: str, stroke_hex: str) -> str:
    """Encode a crisp inline SVG data URI for admonition headings."""
    svg = (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' "
        f"stroke='{stroke_hex}' stroke-width='2' stroke-linecap='round' "
        f"stroke-linejoin='round'>{svg_inner}</svg>"
    )
    return f"data:image/svg+xml,{quote(svg, safe='')}"


def _document_palette(t: ThemeSpec) -> str:
    """CSS custom properties shared by all WebKit surfaces and user styles."""
    scheme = "dark" if t.is_dark else "light"

    check = _svg_icon_uri("<path d='m4 12 5 5L20 6' stroke-width='3.3'/>", t.accent_contrast)
    note_icon = _svg_icon_uri(
        "<circle cx='12' cy='12' r='10'/><path d='M12 16v-4'/><path d='M12 8h.01'/>",
        t.note_fg,
    )
    tip_icon = _svg_icon_uri(
        "<path d='M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5'/>"
        "<path d='M9 18h6'/><path d='M10 22h4'/>",
        t.tip_fg,
    )
    warning_icon = _svg_icon_uri(
        "<path d='m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z'/>"
        "<path d='M12 9v4'/><path d='M12 17h.01'/>",
        t.warning_fg,
    )
    caution_icon = _svg_icon_uri(
        "<polygon points='7.86 2 16.14 2 22 7.86 22 16.14 16.14 22 7.86 22 2 16.14 2 7.86 7.86 2'/>"
        "<path d='m15 9-6 6'/><path d='m9 9 6 6'/>",
        t.caution_fg,
    )
    important_icon = _svg_icon_uri(
        "<circle cx='12' cy='12' r='10'/><path d='M12 8v4'/><path d='M12 16h.01'/>",
        t.important_fg,
    )

    return f"""\
    color-scheme: {scheme};
    --bg-color: {t.bg};
    --surface-bg: {t.surface};
    --surface-alt: {t.surface_alt};
    --text-color: {t.text};
    --heading-color: {t.heading};
    --muted-color: {t.muted};
    --border-color: {t.border};
    --border-subtle: {t.border_subtle};
    --border-strong: {t.border_strong};
    --accent-color: {t.accent};
    --accent-hover: {t.accent_hover};
    --accent-soft: {t.accent_soft};
    --accent-border: {t.accent_border};
    --accent-contrast: {t.accent_contrast};
    --selection-bg: {t.selection_bg};
    --selection-text: {t.selection_text};
    --inline-code-bg: {t.code_inline_bg};
    --pre-bg: {t.code_bg};
    --kbd-bg: {t.kbd_bg};
    --kbd-border: {t.kbd_border};
    --mark-bg: {t.mark_bg};
    --mark-text: {t.mark_text};
    --watch-bg-rest: {t.watch_bg_rest};
    --current-line: {t.current_line};
    --note-fg: {t.note_fg};
    --note-bg: {t.note_bg};
    --tip-fg: {t.tip_fg};
    --tip-bg: {t.tip_bg};
    --important-fg: {t.important_fg};
    --important-bg: {t.important_bg};
    --warning-fg: {t.warning_fg};
    --warning-bg: {t.warning_bg};
    --caution-fg: {t.caution_fg};
    --caution-bg: {t.caution_bg};
    --diff-add-bg: {t.diff_add_bg};
    --diff-add-word-bg: {t.diff_add_word_bg};
    --diff-add-fg: {t.diff_add_fg};
    --diff-add-gutter: {t.diff_add_gutter};
    --diff-del-bg: {t.diff_del_bg};
    --diff-del-word-bg: {t.diff_del_word_bg};
    --diff-del-fg: {t.diff_del_fg};
    --diff-del-gutter: {t.diff_del_gutter};
    --diff-hunk-bg: {t.diff_hunk_bg};
    --diff-hunk-fg: {t.diff_hunk_fg};
    --valid-fg: {t.valid_fg};
    --valid-bg: {t.valid_bg};
    --valid-border: {t.valid_border};
    --invalid-fg: {t.invalid_fg};
    --invalid-bg: {t.invalid_bg};
    --invalid-border: {t.invalid_border};
    --json-key: {t.json_key};
    --json-string: {t.json_string};
    --json-number: {t.json_number};
    --json-bool: {t.json_bool};
    --json-null: {t.json_null};
    --scrollbar-thumb: {t.scrollbar_thumb};
    --scrollbar-thumb-hover: {t.scrollbar_thumb_hover};
    --check-icon: url("{check}");
    --note-icon: url("{note_icon}");
    --tip-icon: url("{tip_icon}");
    --important-icon: url("{important_icon}");
    --warning-icon: url("{warning_icon}");
    --caution-icon: url("{caution_icon}");
    --font-serif: "Source Serif 4", "Noto Serif", Georgia, serif;
    --font-sans: {_FONT_SANS};
    --font-mono: {_FONT_MONO};
"""


@lru_cache(maxsize=1)
def _document_rules() -> str:
    path = Path(__file__).resolve().parents[1] / "assets" / "styles" / "document.css"
    return path.read_text(encoding="utf-8")


@lru_cache(maxsize=len(THEMES))
def _generate_base_document_css(resolved_theme_id: str) -> str:
    colors = _document_palette(THEMES[resolved_theme_id])
    paper = _document_palette(THEMES["folio"])
    return (
        ":root {\n" + colors + "}\n"
        "@media print { :root {\n" + paper + "} }\n"
        + _document_rules()
    )


def get_document_css(theme_id: str, custom_css: str = "") -> str:
    """Generate the complete editorial document stylesheet for the given theme."""
    css = _generate_base_document_css(resolve_theme_id(theme_id))
    if custom_css and custom_css.strip():
        return f"{css}\n/* User Custom CSS */\n{custom_css.strip()}\n"
    return css
