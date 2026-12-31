# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Portable startup behavior, without loading Windows binaries on the test host."""

import ctypes
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, call, patch

import main
from piley2 import i18n, startup


class WineStartupTests(unittest.TestCase):
    def setUp(self):
        variables = patch.dict(os.environ)
        variables.start()
        self.addCleanup(variables.stop)
        os.environ.pop("PILEY2_WINE_COMPAT", None)

    def test_detects_wine_through_ntdll(self):
        dll = Mock()
        dll.wine_get_version.return_value = b"6.0.3"
        with (
            patch.object(sys, "platform", "win32"),
            patch.object(ctypes, "WinDLL", create=True, return_value=dll) as loader,
        ):
            self.assertEqual(startup.wine_version(), "6.0.3")
            loader.assert_called_once_with("ntdll.dll")
            self.assertIn("Wine 6.0.3", startup.runtime_summary())

    def test_native_windows_keeps_desktop_settings(self):
        application = Mock()
        with (
            patch.object(sys, "platform", "win32"),
            patch.object(ctypes, "WinDLL", create=True, return_value=object()),
        ):
            self.assertFalse(startup.prepare_qt(application))
            self.assertIn("/ Windows", startup.runtime_summary())
        application.setDesktopSettingsAware.assert_not_called()

    def test_manual_override_for_unidentified_runners(self):
        application = Mock()
        with patch.object(startup, "wine_version", return_value=None):
            self.assertFalse(startup.prepare_qt(application))
            os.environ["PILEY2_WINE_COMPAT"] = "1"
            self.assertTrue(startup.prepare_qt(application))
        application.setDesktopSettingsAware.assert_called_once_with(False)

    def test_both_entry_points_disable_theme_before_application_construction(self):
        for args in ([], ["--self-test"]):
            with (
                self.subTest(args=args),
                patch.object(sys, "argv", ["main.py", *args]),
                patch.object(startup, "wine_version", return_value="6.0.3"),
                patch("piley2.window.Window") as window,
                patch("piley2.window.setup_app"),
                patch("piley2.selftest.check", return_value=0) as check,
                patch("PySide6.QtWidgets.QApplication") as application,
                redirect_stdout(io.StringIO()) as output,
            ):
                app = application.return_value
                screen = app.primaryScreen.return_value.availableGeometry.return_value
                screen.width.return_value = 1200
                screen.height.return_value = 900
                app.exec.return_value = 0
                app.platformName.return_value = "windows"
                self.assertEqual(main.main(), 0)
                self.assertEqual(
                    application.mock_calls[:2],
                    [call.setDesktopSettingsAware(False), call(["main.py"])],
                )
                if args:
                    check.assert_called_once_with(app)
                    self.assertIn("Wine compatibility enabled", output.getvalue())
                    self.assertIn("Qt platform: windows", output.getvalue())
                else:
                    window.return_value.show.assert_called_once()
                    check.assert_not_called()


class StartupTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        (self.root / "PySide6").mkdir()
        (self.root / "shiboken6").mkdir()
        (self.root / "PySide6" / "QtCore.pyd").touch()
        self.index = self.root / "qt-dependencies.json"
        self.index.write_text(
            json.dumps(
                {
                    "bundled": ["PySide6/QtCore.pyd"],
                    "system": {"icuuc.dll": ["Qt6Core.dll"], "kernel32.dll": ["Qt6Core.dll"]},
                }
            )
        )

    def test_explicit_dll_directories_persist(self):
        with (
            patch.object(startup, "_DLL_DIRS", []),
            patch.dict(os.environ, {"QT_PLUGIN_PATH": "other"}),
            patch.object(os, "add_dll_directory", create=True) as register,
        ):
            startup.configure(self.root)
            self.assertEqual(len(startup._DLL_DIRS), 3)
            self.assertEqual(
                [c.args[0] for c in register.call_args_list],
                [str(self.root / d) for d in (".", "shiboken6", "PySide6")],
            )
            self.assertEqual(Path(os.environ["QT_PLUGIN_PATH"]), self.root / "PySide6/plugins")

    def test_system_error_identifies_dll_and_importer(self):
        def probe(name):
            if name == "icuuc.dll":
                raise OSError("Modul nicht gefunden")

        messages = startup.dependency_issues(self.root, probe)
        self.assertEqual(len(messages), 1)
        self.assertIn("icuuc.dll", messages[0])
        self.assertIn("Qt6Core.dll", messages[0])

    def test_incomplete_extraction(self):
        (self.root / "PySide6" / "QtCore.pyd").unlink()
        messages = startup.dependency_issues(self.root, lambda _: None)
        label = "Fehlende Programmdatei" if i18n.language() == "de" else "Missing bundled file"
        self.assertEqual(messages, [f"{label}: PySide6/QtCore.pyd"])

    def test_clean_install(self):
        self.assertEqual(startup.dependency_issues(self.root, lambda _: None), [])

    def test_missing_index_keeps_original_exception(self):
        self.index.unlink()
        summary = startup.startup_failure(self.root, ImportError("QtCore import failed"))
        self.assertIn("QtCore import failed", summary)
        self.assertIn(
            "fehlt oder ist beschädigt" if i18n.language() == "de" else "missing or damaged",
            summary,
        )
