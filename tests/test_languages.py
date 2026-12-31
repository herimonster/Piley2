# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Language selection, localized controls and offline text recognition."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from string import Formatter
from threading import Event
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from piley2 import engine, i18n
from piley2.engine import TESSDATA, Options, load_page, read_text
from piley2.pdf import export_pdf
from piley2.selftest import fixture
from piley2.window import Window, setup_app
from pypdf import PdfReader
from PySide6.QtWidgets import QApplication, QDialogButtonBox

APP = QApplication.instance() or QApplication([])


class InterfaceTests(unittest.TestCase):
    def test_primary_language_and_fallback(self):
        for tag in ("de", "de_LU", "de-DE", "DE_at.UTF-8", "de-Latn-CH", "de_DE:en"):
            self.assertEqual(i18n.select_language(tag), "de")
        for tag in ("en", "en_US", "fr-FR", "fr-DE", "C", "POSIX", None, "", "default"):
            self.assertEqual(i18n.select_language(tag), "en")

    def test_catalog_fields(self):
        def fields(text):
            return sorted(key for _, key, _, _ in Formatter().parse(text) if key)

        catalog = json.loads(Path(i18n.__file__).with_name("de.json").read_text(encoding="utf-8"))
        self.assertTrue(catalog)
        for key, translation in catalog.items():
            self.assertTrue(translation.strip(), key)
            self.assertEqual(fields(key), fields(translation), key)

    def test_localized_controls_keep_stable_export_values(self):
        self.addCleanup(setup_app, APP)
        for tag, add, cancel, code in (
            ("de-AT", "Dateien hinzufügen", "Abbrechen", "deu"),
            ("en-US", "Add files", "Cancel", "eng"),
            ("ja-JP", "Add files", "Cancel", "eng"),
        ):
            with (
                self.subTest(tag=tag),
                patch.dict(os.environ, {"PILEY2_UI_LANGUAGE": tag}),
                patch("piley2.window.languages", return_value=["eng", "deu"]),
            ):
                setup_app(APP)
                window = Window()
                try:
                    self.assertEqual(window.add.text().strip(), add)
                    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
                    self.assertEqual(
                        buttons.button(QDialogButtonBox.StandardButton.Cancel)
                        .text()
                        .replace("&", ""),
                        cancel,
                    )
                    self.assertTrue(window.ocr_switch.isChecked())
                    self.assertEqual(window.options().language, code)
                    window.orient.setCurrentIndex(1)
                    self.assertEqual(window.options().orientation, "Landscape")
                    window.orient.setCurrentIndex(2)
                    self.assertEqual(window.options().orientation, "Auto")
                    window.compress.setChecked(True)
                    self.assertEqual(window.options().compression, "Balanced")
                    window.language.setCurrentIndex(window.language.findData("eng+deu"))
                    self.assertEqual(window.options().language, "eng+deu")
                    self.assertEqual(window.add.text().strip(), add)
                    window.ocr_switch.setChecked(False)
                    self.assertIsNone(window.options().language)
                    self.assertTrue(window.language.isEnabled())
                    if code == "deu":
                        self.assertEqual(window.ocr_switch.text(), "Durchsuchbare PDF")
                        self.assertEqual(window.language.currentText(), "Englisch + Deutsch")
                        self.assertEqual(window.orient.currentText(), "Automatisch")
                        self.assertEqual(
                            window.sliders["brightness"][0].accessibleName(), "Helligkeit"
                        )
                finally:
                    window.close()

    def test_missing_engine_still_allows_plain_pdf(self):
        with patch("piley2.engine.find_tool", return_value=None):
            window = Window()
            try:
                self.assertFalse(window.ocr_switch.isChecked())
                self.assertFalse(window.ocr_switch.isEnabled())
                self.assertFalse(window.language.isEnabled())
                self.assertIsNone(window.options().language)
            finally:
                window.close()


class LanguageDataTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="Piley2 OCR ü ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_models_plus_extra_local_languages(self):
        with (
            patch("piley2.engine.find_tool", return_value=self.root / "tesseract"),
            patch("piley2.engine.run", return_value=b"System models (4):\neng\nfra\nosd\nequ\n"),
        ):
            self.assertEqual(engine.languages(), ["deu", "eng", "fra"])

    def test_system_data_lookup_failure_keeps_shipped_models(self):
        with (
            patch("piley2.engine.find_tool", return_value=self.root / "tesseract"),
            patch("piley2.engine.run", side_effect=engine.ProcessingError("list failed")),
        ):
            self.assertEqual(engine.languages(), ["deu", "eng"])

    def test_extra_language_uses_system_directory(self):
        with (
            patch("piley2.engine.find_tool", return_value=self.root / "tesseract"),
            patch("piley2.engine.run") as run,
        ):
            run.side_effect = lambda *a, **k: (self.root / "words.txt").write_bytes(b"Merci")
            self.assertEqual(engine.ocr(self.root, "fra", Event()), b"Merci")
            self.assertNotIn("--tessdata-dir", run.call_args.args[1])

    @unittest.skipUnless(
        engine.find_tool("tesseract") and engine.find_tool("magick"), "Native tools required"
    )
    def test_german_and_combined_ocr_with_english_only_system(self):
        local = self.root / "system"
        local.mkdir()
        shutil.copyfile(TESSDATA / "eng.traineddata", local / "eng.traineddata")
        cancel = Event()
        source = self.root / "Beispiel.png"
        fixture(source, "Grüße aus München 7249")
        page, _ = load_page(source, self.root, cancel)
        with patch.dict(os.environ, {"TESSDATA_PREFIX": str(local)}):
            self.assertTrue({"eng", "deu"}.issubset(engine.languages()))
            text = read_text(page, Options(), "deu", cancel)
            self.assertIn("München", text)
            target = self.root / "Suche.pdf"
            export_pdf([page], Options(language="eng+deu"), target, cancel)
            self.assertIn("7249", PdfReader(target).pages[0].extract_text())
            self.assertEqual(os.environ["TESSDATA_PREFIX"], str(local))
