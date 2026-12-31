# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Release gates for the local installer, distribution notices and bilingual UI."""

import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from build_tools import setup_runtime as setup
from piley2 import __author__, __version__
from piley2.about import About, documents
from piley2.engine import ROOT
from piley2.window import setup_app
from PySide6.QtWidgets import QApplication, QLabel

APP = QApplication.instance() or QApplication([])


class Response(io.BytesIO):
    url = "https://example.org/object"


class Downloads(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.source = b"demo"
        self.item = {
            "url": Response.url,
            "bytes": len(self.source),
            "sha256": hashlib.sha256(self.source).hexdigest(),
        }
        self.app = self.work / "app"
        self.app.mkdir()
        (self.app / "portable.flag").touch()
        (self.app / "main.py").touch()
        self.stage = self.work / "stage"
        self.stage.mkdir()

    def test_digest_and_offline(self):
        with (
            patch.dict(setup.ITEMS, {"test": self.item}),
            patch("urllib.request.urlopen", return_value=Response(self.source)) as request,
        ):
            setup.download("test", self.work, lambda _: None)
            setup.download("test", self.work, lambda _: None, offline=True)
            self.assertEqual(request.call_count, 1)
            (self.work / "test").write_bytes(b"fake")
            with self.assertRaises(ValueError):
                setup.download("test", self.work, lambda _: None, offline=True)
            self.assertEqual(request.call_count, 1)

    def test_corrupted_short_and_oversized_downloads_do_not_install(self):
        for data in (b"fake", b"de", b"demo plus extra"):
            with (
                self.subTest(data=data),
                patch.dict(setup.ITEMS, {"test": self.item}),
                patch("urllib.request.urlopen", return_value=Response(data)),
                self.assertRaises(ValueError),
            ):
                setup.download("test", self.work, lambda _: None)
            self.assertFalse((self.work / "test").exists())
            self.assertFalse((self.work / "test.part").exists())

    def test_cancel_before_commit_and_refuse_overwrite(self):
        def fake_build(cache, destination, seven):
            destination.mkdir()
            (destination / "python.exe").touch()

        def stop(n, step):
            if step == "finish":
                raise SystemExit(2)

        with (
            patch.object(setup, "download"),
            patch.object(setup, "build_runtime", side_effect=fake_build),
        ):
            with self.assertRaises(SystemExit):
                setup.install(self.app, self.stage, stop, seven=Path("7z"))
            destination = self.app / "runtime"
            self.assertFalse(destination.exists())
            second = self.work / "second"
            second.mkdir()
            setup.install(self.app, second, lambda *_: None, seven=Path("7z"))
            self.assertIn(__version__, (destination / "ready.txt").read_text())
            with self.assertRaises(FileExistsError):
                setup.install(self.app, second, lambda *_: None, seven=Path("7z"))

    def test_all_components_are_pinned_to_https_and_expected_domains(self):
        from urllib.parse import urlparse

        self.assertEqual(len(setup.ITEMS), 11)
        for name, item in setup.ITEMS.items():
            parsed = urlparse(item["url"])
            self.assertEqual(parsed.scheme, "https")
            self.assertIn(
                parsed.hostname,
                {
                    "github.com",
                    "files.pythonhosted.org",
                    "www.python.org",
                    "raw.githubusercontent.com",
                },
            )
            self.assertRegex(item["sha256"], r"^[a-f0-9]{64}$")
            self.assertGreater(item["bytes"], 0)
            for path in [name, *item.get("files", [])]:
                self.assertNotIn("..", Path(path).parts)
                self.assertFalse(Path(path).is_absolute())

    def test_windows_manifest_matches_source_models(self):
        for lang in ("eng", "deu"):
            name = lang + ".traineddata"
            self.assertTrue(
                setup.verified(ROOT / "tools/tesseract/tessdata" / name, setup.ITEMS[name])
            )


class Notices(unittest.TestCase):
    def test_dialog_in_english_and_german(self):
        self.addCleanup(setup_app, APP)
        for lang, tab in (("en", "Licenses"), ("de", "Lizenzen")):
            with patch.dict(os.environ, {"PILEY2_UI_LANGUAGE": lang}):
                setup_app(APP)
                dialog = About()
                try:
                    self.assertEqual(dialog.tabs.tabText(2), tab)
                    byline = "Piley2 von " if lang == "de" else "Piley2 by "
                    labels = [label.text() for label in dialog.findChildren(QLabel)]
                    self.assertIn(byline + __author__, labels)
                    self.assertTrue(any("ChatGPT" in text for text in labels))
                    dialog.tabs.setCurrentIndex(2)
                    self.assertIn(ROOT / "LICENSE.txt", dict(documents()).values())
                    self.assertIn(ROOT / "ARTWORK.txt", dict(documents()).values())
                    for index, (_, doc) in enumerate(documents()):
                        dialog.selector.setCurrentIndex(index)
                        self.assertTrue(doc.is_file(), doc)
                        shown = dialog.viewer.toPlainText().strip()
                        expected = doc.read_text(encoding="utf-8-sig", errors="replace").strip()
                        if doc.name == "ARTWORK.txt" and lang == "de":
                            english, german = expected.split("\n\n\n")
                            self.assertTrue(shown.startswith("Piley2-Igelgrafiken"))
                            self.assertEqual(shown, german + "\n\n\n" + english)
                        else:
                            self.assertEqual(shown[:40], expected[:40])
                    self.assertTrue(dialog.viewer.isReadOnly())
                finally:
                    dialog.close()

    def test_mit_code_and_separate_artwork_terms(self):
        license_text = (ROOT / "LICENSE.txt").read_text(encoding="utf-8")
        artwork = (ROOT / "ARTWORK.txt").read_text(encoding="utf-8")
        self.assertEqual(__author__, "herimonster")
        copyright_line = f"Copyright (c) 2026 {__author__}"
        self.assertTrue(license_text.startswith(f"MIT License\n\n{copyright_line}\n\n"))
        self.assertIn("Permission is hereby granted, free of charge", license_text)
        self.assertIn("all copies or substantial portions", license_text)
        self.assertTrue(license_text.rstrip().endswith("THE SOFTWARE."))
        self.assertNotIn("hedgehog", license_text.lower())
        self.assertNotIn("personal testing", license_text.lower())
        self.assertIn(copyright_line, artwork)
        for name in (
            "mark.png",
            "piley2.ico",
            "busy.gif",
            "Piley2.exe",
            "preview.png",
            "preview-de.png",
        ):
            self.assertIn(name, artwork)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for text in ("ChatGPT", __author__, "(LICENSE.txt)", "(ARTWORK.txt)"):
            self.assertIn(text, readme)

    def test_credits_and_sources_are_present(self):
        files = ROOT / "notices"
        self.assertIn("Robert Penner", (files / "Qt-Easing.txt").read_text(encoding="utf-8"))
        self.assertIn("Intel Corporation", (files / "Qt-TinyCBOR.txt").read_text(encoding="utf-8"))
        self.assertEqual(
            (files / "Qt-SOURCE.txt").read_text(encoding="utf-8").count("6.9.3.tar.xz"), 5
        )
        for name in ("START-HERE.txt", "ERSTE-SCHRITTE.txt"):
            data = (ROOT / name).read_text(encoding="utf-8-sig")
            self.assertIn(__version__, data)
            self.assertIn("LGPL", data)
            self.assertIn("LICENSE.txt", data)
            self.assertIn("ARTWORK.txt", data)
            self.assertIn(__author__, data)
            self.assertNotIn("wine", data.lower())

    def test_translations(self):
        import ast

        keys = set(json.loads((ROOT / "piley2/de.json").read_text(encoding="utf-8")))
        for script in (ROOT / "piley2").glob("*.py"):
            for node in ast.walk(ast.parse(script.read_text(encoding="utf-8"))):
                if (
                    isinstance(node, ast.Call)
                    and getattr(node.func, "id", "") == "tr"
                    and isinstance(node.args[0], ast.Constant)
                ):
                    self.assertIn(node.args[0].value, keys)
