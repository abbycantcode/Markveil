"""Native Notes, Trash, workspace import and parking surfaces."""

from mdviewer.themes import ThemeSpec


def build_library_css(t: ThemeSpec) -> str:
    return f"""
.library-window label.library-heading,
.library-popover label.library-heading {{
    color: {t.heading};
    font-size: 11.25pt;
    font-weight: 600;
}}
.library-window label.library-label,
.library-popover label.library-label {{
    color: {t.heading};
    font-size: 9pt;
    font-weight: 600;
}}
.library-window label.library-meta,
.library-popover label.library-meta {{
    color: {t.muted};
    font-size: 9pt;
}}
.library-window label.library-error {{
    color: {t.caution_fg};
    font-size: 9.75pt;
}}
.library-window .library-search {{
    background-color: {t.surface};
    border-radius: 6px;
    min-height: 28px;
    padding: 4px 8px;
}}
.library-window .library-footer {{
    border-top: 1px solid {t.border};
    padding-top: 9px;
}}
.library-window .library-table-frame,
.library-window .library-text-frame {{
    background-color: {t.surface};
    border: 1px solid {t.border};
    border-radius: 7px;
    padding: 3px;
}}
.library-window treeview.library-table.view,
.library-window textview.library-text,
.library-window textview.library-text text {{
    background-color: {t.surface};
    color: {t.text};
    font-size: 9.75pt;
}}
.library-window textview.library-text text {{
    font-size: 10.5pt;
}}
.library-window treeview.library-table.view:hover {{
    background-color: {t.surface_alt};
}}
.library-window treeview.library-table.view:selected {{
    background-color: {t.accent_soft};
    color: {t.accent};
}}
.library-window treeview.library-table.view:focus {{
    outline-color: {t.accent};
    outline-width: 1px;
}}
.library-window .library-fields {{
    padding: 9px;
    border: 1px solid {t.border};
    border-radius: 7px;
    background-color: {t.surface};
}}
.library-window .library-field-row {{
    padding: 4px 2px;
}}
.library-window .library-field-row + .library-field-row {{
    border-top: 1px solid {t.border};
}}
.library-window paned > separator.wide {{
    background: transparent;
    min-width: 9px;
    min-height: 9px;
}}
.library-window paned > separator.wide:hover {{
    background: {t.surface_alt};
}}
"""
