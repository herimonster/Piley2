# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Portable runtime setup and diagnostics. Keep this module independent of Qt."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from . import __version__
from .i18n import tr

# Keep the handles alive for subsequent imports and on-demand Qt plugin loads.
_DLL_DIRS = []


def configure(runtime: Path):
    qt = runtime / "PySide6"
    for folder in (runtime, runtime / "shiboken6", qt):
        if not folder.is_dir():
            raise FileNotFoundError(
                tr("Missing runtime folder {folder}. Extract the whole ZIP.", folder=folder)
            )
        _DLL_DIRS.append(os.add_dll_directory(str(folder)))
    plugins = qt / "plugins"
    os.environ["QT_PLUGIN_PATH"] = str(plugins)
    os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(plugins / "platforms")


def wine_version() -> str | None:
    """Wine exports this function from its ntdll even when reporting Windows 10."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        get_version = ctypes.WinDLL("ntdll.dll").wine_get_version
        get_version.restype = ctypes.c_char_p
        get_version.argtypes = []
        return (get_version() or b"unknown").decode("ascii", "replace")
    except (AttributeError, ImportError, OSError):
        return None


def prepare_qt(application_class) -> bool:
    """Run before QApplication constructs the Windows platform theme."""
    if wine_version() is None and os.environ.get("PILEY2_WINE_COMPAT") != "1":
        return False
    # Wine 6.0.3 misreads Qt's WinRT UISettings string during refreshPalettes().
    # The Qt 6.9 Windows plugin skips that call when desktop settings are off.
    # Piley2 supplies its own Fusion style, font and colors in setup_app().
    application_class.setDesktopSettingsAware(False)
    return True


def runtime_summary() -> str:
    wine = wine_version()
    platform = "Windows" if sys.platform == "win32" else sys.platform
    if wine is not None:
        platform = "Wine " + wine
    return f"Piley2 {__version__} / Python {sys.version.split()[0]} / {platform}"


def load_system(name: str):
    import ctypes

    # Restrict the probe to the OS system directory, never the current directory.
    return ctypes.WinDLL(name, winmode=0x800)


def dependency_issues(runtime: Path, probe=load_system) -> list[str]:
    """Only invoked for diagnostics, with the index made from this build's PE files."""
    try:
        index = json.loads((runtime / "qt-dependencies.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [tr("The Qt dependency list is missing or damaged. Extract the full ZIP again.")]
    issues = []
    for path in index["bundled"]:
        if not (runtime / path).is_file():
            issues.append(tr("Missing bundled file: {path}", path=path))
    for dll, users in index["system"].items():
        if not re.fullmatch(r"[a-z0-9_-]+\.dll", dll):
            continue
        try:
            probe(dll)
        except (OSError, ImportError) as error:
            users_text = ", ".join(users[:3])
            issues.append(
                tr(
                    "Cannot load {dll} for {users} ({error})",
                    dll=dll,
                    users=users_text,
                    error=error,
                )
            )
    return issues


def startup_failure(runtime: Path, error: Exception) -> str:
    details = dependency_issues(runtime)
    if not details:
        details.append(
            tr("The direct DLL checks passed. Check for an incompatible or mixed runtime.")
        )
    return "\n".join(
        [
            runtime_summary(),
            str(error),
            "",
            *details[:7],
            "",
            tr("Extract this version to a new folder. On Linux, run sh Check-Wine.sh there."),
        ]
    )
