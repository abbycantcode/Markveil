"""GTK surfaces shared by the clipboard picker, Studio, and Quick Note."""

from __future__ import annotations

from mdviewer.themes import ThemeSpec


def build_capture_css(t: ThemeSpec) -> str:
    return f"""
@define-color mv_clip_title {t.heading};
@define-color mv_clip_marker {t.accent};
@define-color mv_clip_keyword {t.syntax_keyword};
@define-color mv_clip_match {t.accent_soft};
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
window.markveil-window.clipboard-picker,
window.markveil-window.quick-note,
window.markveil-window.clip-batch,
.clipboard-picker.clipboard-workspace,
.clipboard-picker .clipboard-layout {{
    background-color: {t.surface};
    color: {t.text};
}}
.clipboard-picker label.clipboard-pane-title {{
    color: {t.heading};
    font-size: 16pt;
    font-weight: 600;
    letter-spacing: -0.6px;
}}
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
    font-size: 10pt;
}}
.clipboard-picker .clipboard-search,
.clip-batch .clipboard-search {{
    background-color: {t.bg};
    padding: 5px 12px;
    border-radius: 10px;
    min-height: 28px;
    font-size: 10.5pt;
}}
.clipboard-picker .clipboard-projects,
.clip-batch .capture-list-frame,
.clip-batch .capture-preview-frame,
.capture-dialog .capture-preview-frame {{
    background-color: {t.bg};
    border: 1px solid {t.border};
    border-radius: 10px;
    padding: 4px;
}}
.clip-types image,
.clip-filter image,
.clipboard-picker treeview.clipboard-results.view,
.clip-batch treeview.capture-table.view,
.clipboard-picker image.clip-kind {{
    -gtk-icon-palette: success {t.note_fg}, warning {t.important_fg}, error {t.tip_fg};
}}
.markveil-window button.clip-filter {{
    min-width: 38px;
    padding: 0;
    background-color: {t.bg};
    border: 1px solid {t.border};
    border-radius: 10px;
    color: {t.muted};
}}
.markveil-window button.clip-filter:hover, .clip-types button:hover {{
    background-color: {t.surface_alt};
    color: {t.heading};
}}
.markveil-window button.clip-filter:checked, .markveil-window button.clip-filter.current,
.clip-types button.current {{
    border-color: {t.accent_border};
    background-color: {t.accent_soft};
    color: {t.accent};
}}
.clip-types button {{ padding: 6px 9px; border-radius: 8px; }}
.clip-types viewport {{ background-color: {t.bg}; }}
.clip-types button label:last-child {{ color: {t.muted}; font-size: 9pt; }}
.clipboard-picker button.clip-clear {{
    min-height: 16px;
    min-width: 16px;
    color: {t.accent};
    padding: 1px;
}}
.clipboard-picker treeview.clipboard-results.view,
.clip-batch treeview.capture-table.view {{
    background: transparent;
    color: {t.heading};
    font-size: 10.25pt;
    font-weight: 400;
    outline-color: {t.accent};
}}
.clipboard-picker treeview.clipboard-results.view:hover,
.clip-batch treeview.capture-table.view:hover {{
    background-color: {t.surface_alt};
    border-radius: 10px;
}}
.clipboard-picker treeview.clipboard-results.view:selected,
.clipboard-picker treeview.clipboard-results.view:selected:backdrop,
.clip-batch treeview.capture-table.view:selected {{
    background-color: {t.accent_soft};
    border-radius: 10px;
    color: {t.heading};
    box-shadow: inset 0 0 0 1px alpha({t.accent}, .15);
}}
.clipboard-picker label.clipboard-count,
.clip-batch label.capture-status,
.quick-note label.capture-status {{
    color: {t.muted};
    font-size: 9pt;
    font-weight: 500;
}}
.clipboard-picker button.clipboard-shortcut {{
    color: {t.muted};
    padding: 3px 5px;
    font-size: 9.5pt;
}}
.markveil-window label.capture-key {{
    color: {t.text};
    background-color: {t.bg};
    border: 1px solid {t.border};
    border-radius: 5px;
    box-shadow: 0 1px 0 {t.border};
    padding: 1px 5px;
    font-size: 8.5pt;
    font-weight: 500;
}}
.clipboard-picker .clipboard-footer {{
    border-top: 1px solid {t.border};
    padding-top: 7px;
}}
.clipboard-picker label.clipboard-live {{
    color: {t.tip_fg};
    font-size: 9pt;
    font-weight: 500;
}}
.clipboard-picker .clipboard-status {{
    padding: 7px 10px;
    border-radius: 8px;
    background-color: {t.note_bg};
    color: {t.note_fg};
}}
.clipboard-picker .clipboard-status-paused {{
    background-color: {t.warning_bg};
}}
.clipboard-picker .clipboard-status-error {{
    background-color: {t.caution_bg};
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
.clipboard-picker paned > separator.wide {{ min-width: 12px; }}
.clip-batch paned.horizontal > separator.wide {{ min-width: 10px; }}
.clip-batch paned.vertical > separator.wide {{ min-height: 10px; }}
.clip-batch paned.horizontal > box:last-child {{
    margin-left: 12px;
}}
.clip-batch paned.vertical > box:last-child {{
    margin-top: 3px;
}}
.clipboard-picker .clipboard-reading {{
    border-radius: 12px;
    border: 1px solid {t.border};
    background-color: {t.bg};
    padding: 0 6px;
}}
.clipboard-picker .clip-heading {{
    padding: 13px 10px;
    border-bottom: 1px solid {t.border_subtle};
}}
.clipboard-picker .clip-heading.compact {{
    padding: 9px 4px;
}}
.clipboard-picker .clip-heading.compact label.clipboard-pane-title {{
    font-size: 11.5pt;
    letter-spacing: 0;
}}
.clipboard-picker .clip-heading.compact button {{
    padding: 4px;
}}
.clipboard-picker .clip-metadata {{
    color: {t.muted};
    font-size: 9.5pt;
    border-top: 1px solid {t.border_subtle};
    padding: 5px 12px;
    min-height: 32px;
}}
.clipboard-picker textview.clipboard-preview.monospace,
.clipboard-picker textview.clipboard-preview.monospace text,
.clip-batch textview.clipboard-preview,
.clip-batch textview.clipboard-preview text {{
    font-family: "Geist Mono", monospace;
}}
.clipboard-picker textview.clipboard-preview,
.clipboard-picker textview.clipboard-preview text,
.clip-batch textview.clipboard-preview,
.clip-batch textview.clipboard-preview text,
.capture-dialog textview.capture-note-preview,
.capture-dialog textview.capture-note-preview text {{
    background-color: {t.bg};
    color: {t.text};
    font-size: 10.75pt;
}}
.clipboard-picker textview.clipboard-preview text selection,
.clip-batch textview.clipboard-preview text selection,
.quick-note textview.capture-editor text selection {{
    background-color: {t.selection_bg};
    color: {t.selection_text};
}}
.quick-note .quick-note-title {{
    color: {t.heading};
    font-weight: 600;
    font-size: 11pt;
}}
.quick-note .quick-note-title image,
.quick-note image.capture-state {{
    color: {t.accent};
}}
.quick-note .quick-destination {{
    padding-left: 8px;
    color: {t.muted};
}}
.quick-note .quick-destination combobox button.combo {{
    background: transparent;
    box-shadow: none;
    border: none;
    padding: 2px 5px;
}}
.quick-note .quick-destination combobox button.combo:hover {{
    background-color: {t.surface_alt};
}}
.quick-note .capture-composer {{
    border: 1px solid {t.border};
    border-radius: 12px;
    background-color: {t.bg};
    padding: 6px;
}}
.quick-note .capture-composer.capture-composer-focused {{
    border-color: {t.accent_border};
    box-shadow: 0 0 0 2px alpha({t.accent}, .06);
}}
window.quick-note textview.capture-editor,
window.quick-note textview.capture-editor text {{
    background-color: {t.bg};
    color: {t.text};
    font-size: 11pt;
}}
.quick-note label.capture-placeholder {{
    color: {t.muted};
    font-size: 16pt;
    font-weight: 600;
    letter-spacing: -0.5px;
}}
.quick-note .capture-footer {{
    padding: 0 2px 0 6px;
}}
.quick-note .capture-footer button.suggested-action {{
    padding: 4px 16px;
}}
.clip-batch .capture-footer {{
    padding-top: 9px;
    border-top: 1px solid {t.border};
}}
.clip-batch .capture-fields {{
    background-color: {t.surface};
    border-radius: 6px;
    padding: 9px;
}}
messagedialog.capture-dialog .dialog-vbox > box:first-child > box > label:first-child {{
    font-size: 9.5pt;
    font-weight: 600;
    letter-spacing: -0.4px;
}}
.capture-dialog label.capture-dialog-help {{
    color: {t.muted};
    font-size: 9.75pt;
}}
.capture-dialog label.capture-dialog-error {{
    color: {t.caution_fg};
}}
"""
