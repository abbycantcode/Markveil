"""GTK styles for the Studio conversation and team activity surfaces."""

from __future__ import annotations

from mdviewer.themes import ThemeSpec


def build_board_css(t: ThemeSpec) -> str:
    return f"""
.boards, .boards .board-conversation,
.boards .board-feed, .boards .board-conversation viewport {{
    background-color: {t.bg};
    color: {t.text};
}}
.boards .board-side, .boards .board-side viewport {{
    background-color: {t.surface};
    color: {t.text};
}}
.boards .board-divider {{
    background-image: linear-gradient(to right,
        transparent 4px, {t.border} 4px, {t.border} 5px, transparent 5px);
}}
.boards .board-divider:hover, .boards .board-divider:focus {{
    background-image: linear-gradient(to right,
        transparent 3px, {t.accent} 3px, {t.accent} 6px, transparent 6px);
}}
.boards .board-panel-header {{
    min-height: 25px;
    padding: 10px 13px;
    border-bottom: 1px solid {t.border};
}}
.boards .board-panel-title {{
    color: {t.heading};
    font-size: 15px;
    font-weight: 600;
}}
.boards .board-feed {{
    padding-top: 8px;
    padding-bottom: 4px;
}}
.boards .board-intro {{
    padding: 16px 21px 13px;
    border-bottom: 1px solid {t.border};
}}
.boards .board-heading {{
    color: {t.heading};
    font-size: 25px;
    font-weight: 600;
}}
.boards .board-section, .boards .board-type {{
    color: {t.muted};
    font-size: 12px;
    font-weight: 600;
}}
.boards .board-nav-section {{
    padding: 0 7px 2px;
}}
.boards .board-meta, .boards .board-placeholder {{
    color: {t.muted};
    font-size: 12px;
    font-weight: 500;
}}
.boards .board-placeholder {{
    font-size: 14px;
}}
.boards .board-topic-icon {{
    font-size: 14px;
    color: {t.muted};
}}
.boards .board-author {{
    color: {t.heading};
    font-size: 13px;
    font-weight: 600;
}}
.boards .board-message {{
    padding: 11px 19px 11px 21px;
    border-left: 2px solid transparent;
}}
.boards .board-message.board-highlighted {{
    background-color: {t.accent_soft};
    border-left-color: {t.accent};
}}
.boards .board-message-text, .boards .board-composer textview {{
    font-size: 14px;
    color: {t.text};
}}
.boards .board-avatar {{
    border-radius: 8px;
    background-color: {t.important_bg};
    color: {t.important_fg};
    font-size: 13px;
    font-weight: 600;
}}
.boards .board-avatar.human {{
    background-color: {t.accent_soft};
    color: {t.accent};
}}
.boards .board-avatar.bot {{
    background-color: {t.warning_bg};
    color: {t.warning_fg};
}}
.boards .board-quote {{
    border: 0;
    border-left: 2px solid {t.accent_border};
    background: transparent;
    border-radius: 0 4px 4px 0;
    padding: 3px 7px;
    min-height: 0;
    color: {t.muted};
    font-size: 12px;
    box-shadow: none;
}}
.boards .board-quote:hover, .boards .board-quote:focus {{
    border-left-color: {t.accent};
    color: {t.accent};
    background-color: {t.accent_soft};
}}
.boards .board-empty {{
    padding: 23px 22px;
}}
.boards .board-empty .board-quiet {{
    color: {t.accent};
    margin-top: 4px;
}}
.boards .board-archive {{
    border-top: 1px solid {t.border};
    padding: 12px 21px;
    color: {t.muted};
    font-size: 12px;
    font-weight: 600;
}}
.boards .board-composer {{
    border: 1px solid {t.border_strong};
    border-radius: 11px;
    background-color: {t.surface};
}}
.boards .board-composer.board-composer-focused {{
    border-color: {t.accent};
}}
.boards .board-composer textview, .boards .board-composer textview text {{
    background-color: transparent;
}}
.boards .board-reply-bar {{
    margin: 6px 8px 0;
    padding: 1px 3px 1px 7px;
    border-left: 2px solid {t.accent};
    background-color: {t.accent_soft};
    border-radius: 0 5px 5px 0;
}}
.boards .board-compose-footer {{
    padding: 0 6px 6px 9px;
}}
.boards .board-send {{
    min-width: 47px;
    min-height: 26px;
    padding: 2px 9px;
    border-radius: 6px;
    font-weight: 600;
}}
.boards button.board-quiet, .board-tools > button {{
    border: 1px solid transparent;
    background: transparent;
    color: {t.muted};
    box-shadow: none;
    border-radius: 6px;
    padding: 3px 8px;
    min-width: 0;
    min-height: 23px;
    font-size: 12px;
}}
.boards button.board-quiet:hover, .board-tools > button:hover {{
    background-color: {t.surface_alt};
    color: {t.text};
}}
.boards button.board-quiet:focus, .board-tools > button:focus {{
    border-color: {t.accent};
}}
.boards button.board-icon, .board-tools > button.board-icon {{
    min-width: 23px;
    padding: 2px 3px;
}}
.board-tools > button:checked, .boards button.selected-board {{
    background-color: {t.accent_soft};
    color: {t.accent};
}}
.boards button.board-link {{
    padding: 4px 7px;
    color: {t.text};
    font-size: 13px;
}}
.boards button.selected-board label, .boards .board-unread {{
    color: {t.accent};
    font-weight: 600;
}}
.boards .board-unread {{
    font-size: 11px;
}}
.boards button.board-latest {{
    background-color: {t.accent_soft};
    color: {t.accent};
    margin: 3px 0;
}}
.boards .board-activity {{
    padding: 4px 0;
}}
.boards .board-team-summary {{
    padding: 0 0 9px;
    border-bottom: 1px solid {t.border};
}}
.boards .board-team-stat {{
    padding: 0 4px;
}}
.boards .board-stat-count {{
    font-size: 18px;
    font-weight: 600;
}}
.boards .working .board-stat-count, .boards .working .board-status-symbol, .boards .work-state.working {{
    color: {t.note_fg};
}}
.boards .blocked .board-stat-count, .boards .blocked .board-status-symbol, .boards .work-state.blocked {{
    color: {t.caution_fg};
}}
.boards .done .board-stat-count, .boards .done .board-status-symbol, .boards .work-state.done {{
    color: {t.tip_fg};
}}
.boards .board-trace-detail {{
    padding: 7px 9px 9px;
    border-radius: 7px;
    background-color: {t.surface_alt};
}}
.boards .board-trace-text, .boards .board-member {{
    font-size: 13px;
    color: {t.text};
}}
.boards .board-member {{
    padding: 3px 0 7px;
}}
.boards .work-state {{
    color: {t.muted};
    font-size: 11px;
    font-weight: 600;
}}
.boards .board-warning {{
    margin: 0;
    padding: 8px 16px;
    border-top: 1px solid {t.border};
    background-color: {t.caution_bg};
    color: {t.caution_fg};
}}
"""
