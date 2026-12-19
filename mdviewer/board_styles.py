"""GTK styles for the Studio conversation and team activity surfaces."""

from __future__ import annotations

from mdviewer.themes import ThemeSpec


def build_board_css(t: ThemeSpec) -> str:
    paper = (t.important_fg, t.caution_fg, t.warning_fg, t.tip_fg, t.accent, t.note_fg)
    avatars = "".join(
        f".boards .board-avatar.paper-{i} {{ color: {ink}; background-color: alpha({ink}, .14); }}\n"
        for i, ink in enumerate(paper)
    )
    return avatars + f"""
.boards, .boards .board-side, .boards .board-side viewport {{
    background-color: {t.surface};
    color: {t.text};
}}
.boards .board-conversation {{
    background-color: {t.bg};
    border-radius: 12px;
    margin-bottom: 8px;
    box-shadow: 0 0 0 1px alpha({t.text}, .055);
}}
.boards .board-feed, .boards .board-conversation viewport {{
    background-color: {t.bg};
    color: {t.text};
}}
.boards .board-panel-header {{
    min-height: 27px;
    padding: 15px 14px 10px;
}}
.boards .board-panel-title {{
    color: {t.heading};
    font-size: 12pt;
    font-weight: 600;
    letter-spacing: -.35px;
}}
.boards .board-count {{
    background-color: alpha({t.muted}, .10);
    border-radius: 7px;
    font-weight: 600;
    padding: 2px 6px;
    min-width: 9px;
}}
.boards .board-feed {{
    padding: 7px 0;
}}
.boards .board-intro {{
    margin: 0 22px;
    padding: 10px 0 14px;
    border-bottom: 1px solid alpha({t.muted}, .16);
}}
.boards .board-compact .board-intro {{
    margin: 0 14px;
}}
.boards .board-heading, .boards .board-empty-title {{
    color: {t.heading};
    font-size: 18pt;
    letter-spacing: -.7px;
    font-weight: 600;
}}
.boards .board-compact .board-heading {{
    font-size: 15pt;
}}
.boards .board-section {{
    color: {t.heading};
    font-size: 10pt;
    font-weight: 600;
}}
.boards .board-nav-section {{
    color: {t.muted};
    padding: 0 8px 4px;
    font-size: 9.25pt;
}}
.boards .board-meta, .boards .board-placeholder, .boards .board-type {{
    color: {t.muted};
    font-size: 9.25pt;
    font-weight: 400;
}}
.boards .board-type {{
    font-size: 9pt;
    font-weight: 500;
}}
.boards .board-placeholder {{
    font-size: 10.75pt;
}}
.boards .board-topic-icon {{
    color: {t.muted};
}}
.boards .board-author {{
    color: {t.heading};
    font-size: 10.5pt;
    font-weight: 600;
}}
.boards .board-message {{
    padding: 11px 13px 11px 20px;
    border-left: 2px solid transparent;
}}
.boards .board-compact .board-message {{
    padding: 11px 6px 11px 11px;
}}
.boards .board-message.board-highlighted {{
    background-color: {t.accent_soft};
    border-left-color: {t.accent};
}}
.boards .board-message-text, .boards .board-composer textview {{
    font-size: 10.75pt;
    color: {t.text};
}}
.boards .board-avatar {{
    border-radius: 10px;
}}
.boards .board-avatar.human {{
    border-radius: 50%;
}}
.boards .board-quote {{
    border: none;
    background: transparent;
    border-radius: 6px;
    padding: 1px 0;
    min-height: 0;
    color: {t.muted};
    font-size: 9.25pt;
    font-weight: 400;
    box-shadow: none;
}}
.boards .board-quote:hover, .boards .board-quote:focus {{
    color: {t.accent};
    background-color: {t.accent_soft};
}}
.boards .board-empty {{
    padding: 24px;
}}
.boards .board-empty .board-art {{
    color: {t.accent};
    margin-bottom: 8px;
}}
.boards .board-empty .board-meta {{
    font-size: 10.5pt;
}}
.boards .board-archive {{
    border-top: 1px solid {t.border};
    padding: 12px 21px;
    color: {t.muted};
    font-size: 9.5pt;
    font-weight: 600;
}}
.boards .board-composer {{
    border: 1px solid alpha({t.muted}, .32);
    border-radius: 13px;
    background-color: mix({t.bg}, {t.heading}, .03);
    box-shadow: 0 2px 6px alpha(black, .05);
}}
.boards .board-composer.board-composer-focused {{
    border-color: {t.accent_border};
    box-shadow: 0 0 0 2px alpha({t.accent}, .1);
}}
.boards .board-composer textview, .boards .board-composer textview.view text {{
    background: transparent;
}}
.boards .board-reply-bar {{
    margin: 8px 8px 0;
    padding: 1px 3px 1px 7px;
    border-left: 2px solid {t.accent};
    background-color: {t.accent_soft};
    border-radius: 0 6px 6px 0;
}}
.boards .board-compose-footer {{
    padding: 0 8px 8px;
}}
.boards .board-shortcut {{
    margin-right: 5px;
    font-size: 8.75pt;
}}
.boards button.board-send {{
    min-width: 22px;
    min-height: 26px;
    padding: 3px 11px;
    border-radius: 8px;
    font-weight: 600;
}}
.boards button.board-send:disabled {{
    background-color: {t.accent_soft};
    color: {t.accent};
}}
.boards button.board-quiet, .board-tools > button {{
    border: 1px solid transparent;
    background: transparent;
    color: {t.muted};
    box-shadow: none;
    border-radius: 8px;
    padding: 3px 7px;
    min-width: 0;
    min-height: 24px;
    font-size: 9.5pt;
}}
.boards button.board-quiet:hover, .board-tools > button:hover {{
    background-color: {t.surface_alt};
    color: {t.text};
}}
.boards button.board-quiet:focus, .board-tools > button:focus {{
    border-color: {t.accent};
}}
.boards button.board-icon, .board-tools > button.board-icon {{
    min-width: 22px;
    padding: 2px 3px;
}}
.boards button.board-message-options {{
    min-height: 19px;
    padding: 0 3px;
}}
.board-tools > button:checked, .boards button.selected-board {{
    background-color: {t.accent_soft};
    color: {t.accent};
}}
.boards button.board-link {{
    padding: 5px 8px;
    color: {t.text};
    font-size: 10.25pt;
    font-weight: 400;
}}
.boards button.selected-board label, .boards button.selected-board image, .boards .board-unread {{
    color: {t.accent};
    font-weight: 600;
}}
.boards .board-unread {{
    font-size: 8.25pt;
}}
.boards button.board-latest {{
    background-color: {t.accent_soft};
    color: {t.accent};
    margin: 3px 0;
}}
.boards .board-empty button.suggested-action {{
    background-color: {t.accent};
    color: {t.accent_contrast};
    margin-top: 10px;
    padding: 6px 14px;
    font-weight: 600;
}}
.boards .board-empty button.suggested-action:hover {{
    background-color: {t.accent_hover};
}}
.boards .board-team-summary {{
    padding: 0 0 14px;
    margin-bottom: 5px;
    border-bottom: 1px solid alpha({t.muted}, .16);
}}
.boards .board-stat-count {{
    color: {t.heading};
    font-size: 15pt;
    font-weight: 600;
}}
.boards .board-stat-label {{
    color: {t.muted};
    font-size: 8.75pt;
}}
.boards .board-status-symbol.working, .boards .work-state.working, .boards .board-state-menu.working {{
    color: {t.note_fg};
}}
.boards .board-status-symbol.blocked, .boards .work-state.blocked, .boards .board-state-menu.blocked {{
    color: {t.caution_fg};
}}
.boards .board-status-symbol.done, .boards .work-state.done, .boards .board-state-menu.done {{
    color: {t.tip_fg};
}}
.boards .board-trace-detail {{
    padding: 6px 10px 11px;
    border-radius: 10px;
    background-color: {t.bg};
}}
.boards .board-trace-text {{
    font-size: 9.75pt;
    font-weight: 400;
    color: {t.text};
}}
.boards .board-team-name {{
    margin: 9px 0 3px;
    padding: 0 3px 5px;
    border-bottom: 1px solid alpha({t.muted}, .14);
}}
.boards .board-current-lane {{
    color: {t.accent};
    font-weight: 600;
}}
.boards button.board-member {{
    padding: 8px 3px;
    background: transparent;
    border: none;
    border-radius: 8px;
    color: {t.text};
}}
.boards .compact-activity .board-team-summary {{
    margin-bottom: 2px;
    padding-bottom: 9px;
}}
.boards .compact-activity .board-trace-detail {{ padding: 4px 10px 8px; }}
.boards .compact-activity .board-team-name {{ margin: 6px 0 1px; }}
.boards .compact-activity button.board-member {{ padding: 5px 3px; }}
.boards button.board-member:checked, .boards button.board-member:hover {{
    background-color: {t.bg};
}}
.boards button.board-member:checked .board-author {{
    color: {t.heading};
}}
.boards button.board-member:checked .board-meta, .boards button.board-member:checked .board-topic-icon {{
    color: {t.muted};
}}
.boards .work-state {{
    color: {t.muted};
    font-size: 8.75pt;
    font-weight: 500;
}}
.boards .board-warning {{
    margin: 0;
    padding: 8px 16px;
    border-top: 1px solid {t.border};
    background-color: {t.caution_bg};
    color: {t.caution_fg};
}}
"""
