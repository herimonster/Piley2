# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""One display language per process. OCR data and document settings use stable IDs."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def select_language(tag: str | None) -> str:
    """Accept BCP 47 and POSIX locale names, including de-AT and de_CH.UTF-8."""
    base = (tag or "").strip().lower().split(":", 1)[0].split(".", 1)[0].split("@", 1)[0]
    return "de" if base.replace("_", "-").split("-")[0] == "de" else "en"


def _early_language() -> str:
    """Translate startup errors even if Qt could not load."""
    if override := os.environ.get("PILEY2_UI_LANGUAGE"):
        return select_language(override)
    if sys.platform == "win32":
        try:
            import ctypes

            primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
            return "de" if primary == 0x07 else "en"
        except (AttributeError, ImportError, OSError):
            return "en"
    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        if value := os.environ.get(name):
            return select_language(value)
    return "en"


_language = _early_language()
try:
    _catalog = json.loads(Path(__file__).with_name("de.json").read_text(encoding="utf-8"))
except (OSError, ValueError):
    # Startup diagnostics must remain usable even after an incomplete extraction.
    _catalog = {}
    _language = "en"


def language() -> str:
    return _language


def tr(message: str, **values) -> str:
    """Format after translation, keeping filenames and user content verbatim."""
    template = _catalog.get(message, message) if _language == "de" else message
    return template.format(**values) if values else template


def configure(app) -> None:
    """Use the OS display language. Qt supplies its own standard dialog labels."""
    import PySide6
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator

    global _language
    system = QLocale.system()
    preferences = system.uiLanguages()
    tag = preferences[0] if preferences else system.name()
    _language = select_language(os.environ.get("PILEY2_UI_LANGUAGE") or tag) if _catalog else "en"
    previous = getattr(app, "_piley2_translator", None)
    if previous is not None:
        app.removeTranslator(previous)
        previous.deleteLater()
        app._piley2_translator = None
    if _language == "de":
        translator = QTranslator(app)
        roots = (
            Path(PySide6.__file__).parent / "translations",
            Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)),
        )
        for root in roots:
            if translator.load(str(root / "qtbase_de.qm")):
                app.installTranslator(translator)
                app._piley2_translator = translator
                break
