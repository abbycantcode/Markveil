"""GTK surfaces shared by the clipboard picker, Studio, and Quick Note."""

from __future__ import annotations

from mdviewer.themes import ThemeSpec


def build_capture_css(t: ThemeSpec) -> str:
    return f"""
window.markveil-window headerbar.main-headerbar.capture-header {{
    min-height: 42px;
    padding: 2px 8px;
    background-color: {t.surface};
    border-bottom: 1px solid {t.border};
    color: {t.heading};
}}
.clipboard-picker label.clipboard-window-title {{
    color: {t.heading};
    font-size: 10.5pt;
    font-weight: 600;
}}
.clipboard-picker .clipboard-layout {{
    background-color: {t.bg};
    color: {t.text};
}}
.clipboard-picker label.clipboard-pane-title,
.clip-batch label.capture-pane-title {{
    color: {t.heading};
    font-size: 12pt;
    font-weight: 600;
}}
.clipboard-picker label.clipboard-section-title,
.clip-batch label.capture-field-name,
.quick-note label.capture-field-name,
.capture-dialog label.capture-field-name {{
    color: {t.heading};
    font-size: 9pt;
    font-weight: 600;
}}
.clipboard-picker label.clipboard-section-title {{
    padding: 5px 7px;
}}
.clipboard-picker .clipboard-search,
.clip-batch .clipboard-search {{
    background-color: {t.surface};
    padding: 4px 8px;
    border-radius: 6px;
    min-height: 27px;
}}
.clipboard-picker .clipboard-list-frame,
.clipboard-picker .clipboard-projects,
.clipboard-picker .clipboard-preview-frame,
.clip-batch .capture-list-frame,
.clip-batch .capture-preview-frame,
.capture-dialog .capture-preview-frame {{
    background-color: {t.surface};
    border: 1px solid {t.border};
    border-radius: 7px;
}}
.clipboard-picker .clipboard-list-frame,
.clipboard-picker .clipboard-projects,
.clip-batch .capture-list-frame {{
    padding: 2px;
}}
.clipboard-picker treeview.clipboard-results.view,
.clip-batch treeview.capture-table.view {{
    background-color: {t.surface};
    color: {t.text};
    font-size: 9.75pt;
    font-weight: 500;
    outline-color: {t.accent};
}}
.clipboard-picker treeview.clipboard-results.view:hover,
.clip-batch treeview.capture-table.view:hover {{
    background-color: {t.surface_alt};
}}
.clipboard-picker treeview.clipboard-results.view:selected,
.clip-batch treeview.capture-table.view:selected {{
    background-color: {t.accent_soft};
    color: {t.accent};
}}
.clipboard-picker label.clipboard-count,
.clipboard-picker label.clipboard-shortcut,
.clip-batch label.capture-status,
.quick-note label.capture-status {{
    color: {t.muted};
    font-size: 9pt;
    font-weight: 600;
}}
.clipboard-picker label.clipboard-search-hint {{
    color: {t.muted};
    font-size: 9.75pt;
}}
.clipboard-picker label.clipboard-shortcut {{
    font-weight: 500;
}}
.clipboard-picker .clipboard-footer {{
    border-top: 1px solid {t.border};
    padding-top: 8px;
}}
.clipboard-picker .clipboard-status {{
    padding: 7px 9px;
    border-radius: 6px;
    background-color: {t.surface};
    color: {t.note_fg};
}}
.clipboard-picker .clipboard-status label {{
    color: {t.muted};
    font-size: 9.75pt;
}}
.clipboard-picker .clipboard-status-paused,
.clipboard-picker .clipboard-status-paused label {{
    color: {t.warning_fg};
}}
.clipboard-picker .clipboard-status-error,
.clipboard-picker .clipboard-status-error label {{
    color: {t.caution_fg};
}}
.clipboard-picker .clipboard-empty-icon {{
    color: {t.accent};
}}
.clipboard-picker label.clipboard-empty-text {{
    color: {t.muted};
    font-size: 10.5pt;
}}
.clipboard-picker .clipboard-project-row {{
    padding: 2px 3px;
}}
.clipboard-picker .clipboard-project-row button {{
    min-width: 27px;
    min-height: 26px;
    padding: 0 4px;
}}
.clipboard-picker label.clipboard-project-state {{
    color: {t.muted};
    font-size: 9pt;
    font-weight: 600;
}}
.clipboard-picker label.clipboard-project-state.project-recording,
.clipboard-picker .clipboard-project-row button.recording-stop,
.clipboard-picker .clipboard-project-row button.recording-stop image {{
    color: {t.caution_fg};
}}
.clipboard-picker .clipboard-project-row button.recording-stop {{
    background-color: {t.caution_bg};
    border-color: transparent;
}}
.clipboard-picker .clipboard-project-row button.recording-stop:hover {{
    background-color: {t.surface_alt};
}}
.clipboard-picker paned > separator.wide,
.clip-batch paned.horizontal > separator.wide {{
    min-width: 10px;
    background-color: transparent;
    border-right: 1px solid {t.border};
}}
.clipboard-picker paned > separator.wide:hover,
.clip-batch paned.horizontal > separator.wide:hover {{
    border-right-color: {t.accent};
}}
.clip-batch paned.vertical > separator.wide {{
    min-height: 10px;
    background-color: transparent;
}}
.clip-batch paned.vertical > separator.wide:hover {{
    border-bottom: 1px solid {t.accent};
}}
.clip-batch paned.horizontal > box:last-child {{
    margin-left: 12px;
}}
.clip-batch paned.vertical > box:last-child {{
    margin-top: 3px;
}}
.clipboard-picker textview.clipboard-preview,
.clipboard-picker textview.clipboard-preview text,
.clip-batch textview.clipboard-preview,
.clip-batch textview.clipboard-preview text,
.capture-dialog textview.capture-note-preview,
.capture-dialog textview.capture-note-preview text {{
    background-color: {t.surface};
    color: {t.text};
    font-size: 10.5pt;
}}
.clipboard-picker textview.clipboard-preview text selection,
.clip-batch textview.clipboard-preview text selection,
.quick-note textview.capture-editor text selection {{
    background-color: {t.selection_bg};
    color: {t.selection_text};
}}
.clipboard-picker .clipboard-preview-frame,
.clip-batch .capture-preview-frame,
.capture-dialog .capture-preview-frame {{
    padding: 4px;
}}
.quick-note frame.capture-composer {{
    background-color: {t.surface};
    padding: 4px;
}}
.quick-note frame.capture-composer > border {{
    border: 1px solid {t.border_strong};
    border-radius: 10px;
}}
.quick-note frame.capture-composer.capture-composer-focused > border {{
    border-color: {t.accent};
}}
window.quick-note textview.capture-editor,
window.quick-note textview.capture-editor text {{
    background-color: {t.surface};
    color: {t.text};
    font-size: 11.25pt;
}}
.quick-note label.capture-placeholder {{
    color: {t.muted};
    font-size: 11.25pt;
}}
.quick-note .capture-footer,
.clip-batch .capture-footer {{
    padding-top: 9px;
    border-top: 1px solid {t.border};
}}
.clip-batch .capture-fields {{
    background-color: {t.surface};
    border-radius: 6px;
    padding: 9px;
}}
.capture-dialog label.capture-dialog-help {{
    color: {t.muted};
    font-size: 9.75pt;
}}
.capture-dialog label.capture-dialog-error {{
    color: {t.caution_fg};
}}
"""
