"""App-private type for GTK and for WebKit's separate rendering processes."""

from __future__ import annotations

from base64 import b64encode
from functools import lru_cache
from pathlib import Path


_FONTS = Path(__file__).resolve().parents[1] / "assets" / "vendor" / "geist"
_FAMILIES = ("Geist", "Geist Mono")


@lru_cache(maxsize=1)
def register_fonts() -> None:
    """Make our two faces visible to Pango without installing fonts on the desktop."""
    import ctypes
    import os
    import gi

    gi.require_version("PangoCairo", "1.0")
    from gi.repository import PangoCairo

    # Pango shipped with GTK 3 on LTS distributions predates add_font_file.
    # The Fontconfig typelib only exposes the opaque FcConfig type.
    try:
        register = ctypes.CDLL("libfontconfig.so.1").FcConfigAppFontAddFile
    except (OSError, AttributeError):
        return  # Keep the user's local fallback fonts on other backends.
    register.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    register.restype = ctypes.c_int
    for family in _FAMILIES:
        register(None, os.fsencode(_FONTS / (family.replace(" ", "") + ".ttf")))
    PangoCairo.FontMap.get_default().changed()


@lru_cache(maxsize=1)
def preview_fonts():
    """Share one offline stylesheet between views, outside the HTML render loop.

    A preview can have an opaque origin (clipboard or unsaved draft). Data URLs
    work there without changing file access, navigation policy, or the CSP.
    """
    from gi.repository import WebKit2

    rules = []
    for family in _FAMILIES:
        path = _FONTS / (family.replace(" ", "") + ".woff2")
        if path.is_file():
            source = b64encode(path.read_bytes()).decode("ascii")
            rules.append(
                f'@font-face {{ font-family: "{family}"; font-weight: 100 900; '
                f'src: url("data:font/woff2;base64,{source}") format("woff2"); }}'
            )
    return WebKit2.UserStyleSheet.new(
        "\n".join(rules), WebKit2.UserContentInjectedFrames.TOP_FRAME, WebKit2.UserStyleLevel.AUTHOR
    )
