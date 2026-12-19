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
    background-color: {t.bg};
    border-radius: 9px;
    min-height: 28px;
    padding: 5px 10px;
    font-size: 10.5pt;
}}
.library-window .search-scopes flowboxchild {{
    margin: 0;
    padding: 0;
    background: none;
}}
.library-window .search-scopes checkbutton {{
    font-weight: 500;
    font-size: 9.75pt;
    padding: 6px;
    color: {t.muted};
}}
.library-window .search-scopes checkbutton:checked {{
    color: {t.text};
}}
.library-window .search-scopes checkbutton:hover {{
    background-color: {t.surface_alt};
}}
.library-window .search-scopes checkbutton:focus {{
    outline: 1px solid {t.accent};
    outline-offset: -1px;
}}
.library-window .library-footer {{
    border-top: 1px solid {t.border};
    padding-top: 9px;
}}
.library-window .library-table-frame,
.library-window .library-text-frame {{
    background-color: {t.bg};
    border: 1px solid {t.border};
    border-radius: 10px;
    padding: 4px;
}}
.library-window treeview.library-table.view,
.library-window textview.library-text,
.library-window textview.library-text text {{
    background-color: {t.bg};
    color: {t.text};
    font-size: 9.75pt;
}}
.library-window textview.library-text text {{
    font-size: 10.5pt;
}}
.library-window treeview.library-table.view:hover {{
    background-color: {t.surface_alt};
}}
.library-window treeview.library-table.view header button {{
    padding: 6px 8px;
    font-size: 9.25pt;
    background: {t.bg};
    color: {t.muted};
    border-bottom: 1px solid {t.border_subtle};
}}
.library-window treeview.library-table.view:selected,
.library-window treeview.library-table.view:selected:backdrop {{
    background-color: mix({t.bg}, {t.accent}, .095);
    color: {t.heading};
    box-shadow: none;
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
"""
