# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Portable smoke test. All sample images and PDFs live in a temporary directory."""

import os
import tempfile
import time
from pathlib import Path
from threading import Event

from pypdf import PdfReader
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QImage, QPainter

from .engine import A4, Options, find_tool, languages, read_text
from .i18n import language
from .window import Window


def require(condition, explanation):
    if not condition:
        raise RuntimeError(explanation)


def fixture(path, message):
    image = QImage(1500, 960, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    font = QFont("Arial" if os.name == "nt" else "DejaVu Sans")
    font.setPixelSize(88)
    painter.setFont(font)
    painter.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, message)
    painter.end()
    require(image.save(str(path)), "Could not write a test image.")


def check(app):
    print("Piley2 self-test", flush=True)
    for name in ("magick", "tesseract"):
        tool = find_tool(name)
        require(tool, f"{name} missing")
        print(name, tool, flush=True)
    codes = languages()
    print("OCR languages", codes, flush=True)
    require("eng" in codes, "English OCR data missing")
    require("deu" in codes, "German OCR data missing")
    window = Window()
    require(window.ocr_switch.isChecked(), "Searchable PDF should be on at startup")
    require(window.language.findData("eng+deu") >= 0, "Bilingual OCR missing")
    print("Interface", language(), "/ default OCR", window.options().language, flush=True)
    errors = []
    window.alert = lambda title, text: errors.append(f"{title} - {text}")

    def wait_for(condition, seconds=100):
        end = time.monotonic() + seconds
        while not condition():
            app.processEvents()
            if errors:
                raise RuntimeError(errors[0])
            require(time.monotonic() < end, f"Operation timed out. {window.message.text()}")
            time.sleep(0.015)
        app.processEvents()
        if errors:
            raise RuntimeError(errors[0])

    try:
        with tempfile.TemporaryDirectory(prefix="piley2-check-") as directory:
            work = Path(directory)
            one = work / "test [1] ü.png"
            two = work / "test 2.jpg"
            fixture(one, "Dokument Nummer 7352")
            fixture(two, "Document number 8241")
            window.add_paths([one, two])
            require(window.busy.spinner.animation.isValid(), "Busy GIF could not be opened")
            wait_for(lambda: window.busy is None and not window.canvas.image.isNull())
            require(window.pages.count() == 2, "Two test pages expected")
            window.rotate(90)
            wait_for(lambda: not window.canvas.image.isNull())
            require(window.canvas.image.height() > window.canvas.image.width(), "Rotation failed")
            window.undo()
            window.move_selected(1)
            require(window.current().path == one and window.pages.currentRow() == 1, "Move failed")
            window.sliders["contrast"][0].setValue(12)
            wait_for(lambda: not window.delay.isActive() and window.rendering is None)
            print("Page editing and preview passed.", flush=True)
            window.ocr_switch.setChecked(False)
            plain = work / "lossless.pdf"
            window.export_to(plain)
            wait_for(lambda: window.busy is None)
            reader = PdfReader(plain)
            require(len(reader.pages) == 2, "Lossless export failed")
            for page in reader.pages:
                require(not page.extract_text().strip(), "Unexpected OCR text while disabled")
                require(abs(float(page.mediabox.height) - A4[1]) < 0.02, "Wrong page height")
                require(abs(float(page.mediabox.width) - A4[0]) < 0.02, "Wrong page width")
            print("Full-resolution A4 PDF passed.", flush=True)
            text = read_text(window.current(), Options(), "deu", Event())
            require("7352" in text, "German recognition failed")
            window.ocr_switch.setChecked(True)
            window.language.setCurrentIndex(window.language.findData("eng+deu"))
            window.compress.setChecked(True)
            output = work / "searchable.pdf"
            window.export_to(output)
            wait_for(lambda: window.busy is None)
            layers = PdfReader(output).pages
            require(len(layers) == 2, "Searchable export failed")
            require(
                "8241" in layers[0].extract_text() and "7352" in layers[1].extract_text(),
                "Text recognition or page order failed",
            )
            print("Compression, OCR and reading order passed.", flush=True)
            window.add_paths([output])
            wait_for(lambda: window.busy is None and not window.canvas.image.isNull())
            require(window.pages.count() == 4, "Expected two images and two PDF pages")
            require(window.current().pdf_index == 0, "Wrong PDF page selected")
            window.rotate(90)
            wait_for(lambda: not window.canvas.image.isNull())
            require(
                window.canvas.image.width() > window.canvas.image.height(), "PDF rotation failed"
            )
            window.move_selected(-1)
            window.keep_pdf.setChecked(True)
            window.ocr_switch.setChecked(False)
            mixed = work / "mixed.pdf"
            window.export_to(mixed)
            wait_for(lambda: window.busy is None)
            combined = PdfReader(mixed).pages
            require(len(combined) == 4 and combined[1].rotation == 90, "Mixed layout failed")
            for i, number in enumerate(("8241", "7352")):
                plain, copied = combined[i * 2], combined[i * 2 + 1]
                require(not plain.extract_text().strip(), "Unexpected new OCR layer")
                require(number in copied.extract_text(), "Lost original PDF text")
                require(
                    layers[i]["/Resources"]["/XObject"]["/Photo"]._data
                    == copied["/Resources"]["/XObject"]["/Photo"]._data,
                    "Embedded PDF image changed",
                )
            print(
                "PDF import, rotation, mixed export and original text and images passed.",
                flush=True,
            )
    finally:
        window.saved_state = window.state()
        if window.busy:
            window.jobs.stop_job.set()
            window.jobs.shutdown()
        else:
            window.close()
    if app.platformName() == "offscreen":
        print("PASS - Offscreen checks passed. Desktop startup was not tested.", flush=True)
    else:
        print("PASS - Piley2 is ready.", flush=True)
    return 0
