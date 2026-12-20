"""All consumers and older stored preferences must agree on the seven palettes."""

from io import StringIO

import pytest

from mdviewer.cli import THEME_CHOICES, parse_args
from mdviewer.config import AppConfig, load_config, save_config
from mdviewer.themes import THEMES, THEME_ORDER, resolve_theme_id
from scripts.generate_schemes import STYLES, scheme_xml


def test_canonical_choices_and_schemes():
    assert THEME_ORDER == (
        "folio", "tokyo-night", "catppuccin", "monokai", "nord", "kanagawa", "rose-pine"
    )
    assert THEME_CHOICES == ("auto", *THEME_ORDER)
    assert resolve_theme_id("auto") == "folio"
    assert resolve_theme_id("auto", system_dark=True) == "tokyo-night"
    assert {p.stem for p in STYLES.glob("*.xml")} == set(THEMES)
    for key, theme in THEMES.items():
        assert (STYLES / f"{key}.xml").read_text(encoding="utf-8") == scheme_xml(theme)


@pytest.mark.parametrize("value,expected", [
    ("obsidian", "tokyo-night"), ("sepia", "folio"), ("nordic", "nord"),
    ("paper", "folio"), ("Rosé Pine", "rose-pine"), ("Tokyo Night", "tokyo-night"),
    ("auto", "auto"), *((name, name) for name in THEMES),
])
def test_preference_cli_and_config_roundtrip(value, expected, tmp_path):
    path = tmp_path / "preferences.json"
    save_config(AppConfig(theme=value), path)
    assert load_config(path).theme == expected
    assert parse_args(["--theme", value], stdin_stream=StringIO()).theme == expected
