# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Integration tests use only generated fixtures, in new temporary folders."""

import os
import random
import subprocess
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from threading import Event, Timer
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from piley2.engine import (
    A4,
    Cancelled,
    Options,
    Page,
    Preview,
    ProcessingError,
    find_tool,
    languages,
    load_page,
    read_text,
    render_page,
    run,
)
from piley2.pdf import export_pdf
from piley2.selftest import fixture
from piley2.window import Window, import_files, setup_app
from pypdf import PdfReader, PdfWriter
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])
setup_app(APP)


def sample(path, w=600, h=400, color="#fe2244"):
    im = QImage(w, h, QImage.Format.Format_ARGB32)
    im.fill(QColor(color))
    if not im.save(str(path)):
        raise RuntimeError(f"Unable to create {path}")


class Geometry(unittest.TestCase):
    page = Page(Path("image.png"), 1600, 1000, (0, 0))

    def test_fit(self):
        for rotation in (0, 90, 180, 270):
            for orientation in ("Portrait", "Landscape", "Auto"):
                opt = Options(orientation)
                page = replace(self.page, rotation=rotation)
                pw, ph = opt.paper(page)
                x, y, w, h = opt.placement(page)
                self.assertAlmostEqual(w / h, page.size[0] / page.size[1])
                self.assertAlmostEqual(2 * x + w, pw)
                self.assertAlmostEqual(2 * y + h, ph)
                self.assertAlmostEqual(min(x, y), 0)
                self.assertGreaterEqual(min(x, y), -0.0001)

    def test_fill(self):
        self.assertEqual(Options(fill=True).crop(self.page), (707, 1000))
        self.assertEqual(Options("Auto", fill=True).crop(self.page), (1414, 1000))
        self.assertEqual(Options(fill=True).placement(self.page), (0, 0, *A4))

    def test_orientation(self):
        self.assertEqual(Options("Auto").paper(self.page), A4[::-1])
        self.assertEqual(Options("Auto").paper(replace(self.page, rotation=90)), A4)


@unittest.skipUnless(find_tool("magick"), "ImageMagick 7 required")
class Workflow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.first = self.work / "1 [98] ü 50% & test.png"
        self.other = self.work / "page 2.jpg"
        self.target = self.work / "example.pdf"
        sample(self.first)
        sample(self.other, 220, 320, "blue")
        self.cancel = Event()

    def load(self, path=None):
        return load_page(path or self.first, self.work, self.cancel)[0]

    def test_order_and_dimensions(self):
        one, two = self.load(), self.load(self.other)
        export_pdf([two, one], Options("Auto"), self.target, self.cancel)
        a, b = PdfReader(self.target).pages
        self.assertAlmostEqual(float(a.mediabox.width), A4[0], places=4)
        self.assertAlmostEqual(float(b.mediabox.width), A4[1], places=4)
        for sheet, page in [(a, two), (b, one)]:
            obj = sheet["/Resources"]["/XObject"]["/Photo"]
            self.assertEqual(obj["/Filter"], "/FlateDecode")
            self.assertEqual((obj["/Width"], obj["/Height"]), page.size)
            self.assertEqual(len(obj.get_data()), 3 * page.size[0] * page.size[1])

    def test_rotation_and_colours(self):
        im = QImage(400, 200, QImage.Format.Format_ARGB32)
        im.fill(QColor(0, 0, 0, 0))
        for x in range(50):
            for y in range(200):
                im.setPixelColor(x, y, QColor("red"))
        im.save(str(self.first))
        page = replace(self.load(), rotation=90)
        rendered, w, h = render_page(page, Options(), self.work, self.cancel)
        self.assertEqual((w, h), (200, 400))
        image = QImage(str(rendered))
        self.assertEqual(image.pixelColor(10, 4), QColor("red"))
        self.assertEqual(image.pixelColor(10, 390), QColor("white"))
        self.assertEqual(QImage(str(self.first)).pixelColor(300, 10).alpha(), 0)

    def test_preview_matches_export(self):
        sample(self.first, color="#657980")
        page = replace(self.load(), contrast=-18, brightness=24, rotation=270)
        preview = Preview()
        self.addCleanup(preview.close)
        image = QImage.fromData(preview.render(page, self.cancel))
        rendered, w, h = render_page(page, Options(), self.work, self.cancel)
        actual = QImage(str(rendered))
        self.assertEqual((w, h), (image.width(), image.height()))
        self.assertEqual(actual.pixelColor(20, 20), image.pixelColor(20, 20))
        self.assertNotEqual(image.pixelColor(20, 20), QColor("#657980"))

    def test_exif_orientation_precedes_manual_rotation(self):
        # A tiny EXIF APP1 header with a little-endian Orientation tag set to 6.
        jpeg = self.other.read_bytes()
        header = bytes.fromhex(
            "ffe1002245786966000049492a0008000000010012010300010000000600000000000000"
        )
        self.other.write_bytes(jpeg[:2] + header + jpeg[2:])
        page = self.load(self.other)
        self.assertEqual(page.size, (320, 220))
        _, w, h = render_page(replace(page, rotation=90), Options(), self.work, self.cancel)
        self.assertEqual((w, h), (220, 320))

    def test_fill_crops_pixel_data(self):
        path, w, h = render_page(self.load(), Options(fill=True), self.work, self.cancel)
        self.assertEqual((w, h), (283, 400))
        self.assertEqual(QImage(str(path)).width(), w)

    def test_compression_bounds(self):
        sample(self.first, 2400, 1200, "#677789")
        export_pdf(
            [self.load(), self.load(self.other)],
            Options(compression="Small"),
            self.target,
            self.cancel,
        )
        a, b = PdfReader(self.target).pages
        for sheet, expected in [(a, (992, 496)), (b, (220, 320))]:
            photo = sheet["/Resources"]["/XObject"]["/Photo"]
            self.assertIn(photo["/Filter"], {"/DCTDecode", "/FlateDecode"})
            self.assertEqual((photo["/Width"], photo["/Height"]), expected)

    def test_compression_selects_smaller_encoding(self):
        opts = Options(compression="Balanced")
        path, _, _ = render_page(self.load(), opts, self.work, self.cancel)
        self.assertEqual(path.suffix, ".png")
        data = random.Random(72).randbytes(720 * 480 * 3)
        image = QImage(data, 720, 480, 720 * 3, QImage.Format.Format_RGB888)
        image.save(str(self.first))
        page = self.load()
        path, _, _ = render_page(page, opts, self.work, self.cancel)
        self.assertEqual(path.suffix, ".jpg")
        self.assertLess(path.stat().st_size, (self.work / "compact.png").stat().st_size)
        export_pdf([page], opts, self.target, self.cancel)
        photo = PdfReader(self.target).pages[0]["/Resources"]["/XObject"]["/Photo"]
        self.assertEqual(photo["/Filter"], "/DCTDecode")

    def test_duplicate_inputs_have_independent_edits(self):
        one, two = self.load(), self.load()
        self.assertNotEqual(one.uid, two.uid)
        one = replace(one, rotation=90)
        self.assertNotEqual(one.size, two.size)

    def test_single_frame_raster_formats(self):
        for fmt in ("gif", "webp", "bmp", "tiff"):
            path = self.work / ("test." + fmt)
            subprocess.run([find_tool("magick"), str(self.other), str(path)], check=True)
            self.assertEqual(self.load(path).size, (220, 320))

    def test_partial_import_and_bad_files(self):
        bad = self.work / "broken.jpg"
        bad.write_bytes(b"not an image")
        inputs = [self.first, bad, self.work / "no.png", self.work / "cmd.exe"]
        added, errors = import_files(inputs, self.cancel, lambda *_: None)
        self.assertEqual(len(added), 1)
        self.assertEqual(len(errors), 3)
        self.assertEqual(added[0][0].path, self.first)

    def test_modified_input_and_atomic_save(self):
        page = self.load()
        self.target.write_bytes(b"previous")
        self.first.write_bytes(b"changed")
        with self.assertRaises(ProcessingError):
            export_pdf([page], Options(), self.target, self.cancel)
        self.assertEqual(self.target.read_bytes(), b"previous")
        with self.assertRaises(ProcessingError):
            export_pdf([], Options(), self.target, self.cancel)

    def test_write_failure_preserves_pdf(self):
        self.target.write_bytes(b"previous")
        with (
            patch("piley2.pdf.os.replace", side_effect=PermissionError("in use")),
            self.assertRaises(PermissionError),
        ):
            export_pdf([self.load()], Options(), self.target, self.cancel)
        self.assertEqual(self.target.read_bytes(), b"previous")
        self.assertEqual(list(self.work.glob(".piley2-*")), [])

    def test_cancel_before_final_rename(self):
        self.target.write_bytes(b"previous")
        with self.assertRaises(Cancelled):
            export_pdf(
                [self.load()],
                Options(),
                self.target,
                self.cancel,
                lambda i, n, _: self.cancel.set() if i == n else None,
            )
        self.assertEqual(self.target.read_bytes(), b"previous")

    def test_cancel_kills_active_process(self):
        t = Timer(0.16, self.cancel.set)
        t.start()
        self.addCleanup(t.cancel)
        start = time.monotonic()
        with self.assertRaises(Cancelled):
            run(Path(sys.executable), ["-c", "import time; time.sleep(12)"], self.work, self.cancel)
        self.assertLess(time.monotonic() - start, 4)

    @unittest.skipUnless("eng" in languages(), "English OCR required")
    def test_searchable_pdf(self):
        fixture(self.first, "Invoice number 7249")
        page = self.load()
        self.assertIn("7249", read_text(page, Options(), "eng", self.cancel))
        export_pdf([page], Options(language="eng", compression="Small"), self.target, self.cancel)
        output = PdfReader(self.target).pages[0]
        self.assertIn("7249", output.extract_text())
        self.assertIn(b"3 Tr", output.get_contents().get_data())
        self.assertEqual(len(output["/Resources"]["/XObject"]), 1)


@unittest.skipUnless(find_tool("magick"), "ImageMagick 7 required")
class Desktop(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.paths = [self.work / name for name in ("item10.png", "item2.png", "item1.png")]
        for path, color in zip(self.paths, ("#923212", "#224499", "#00aa11"), strict=True):
            sample(path, 300, 400, color)
        self.w = Window()
        self.addCleanup(self.close_window)
        self.errors = []
        self.w.alert = lambda title, text: self.errors.append(text)
        self.w.show()
        APP.processEvents()
        self.w.add_paths(self.paths)
        self.wait(lambda: self.w.busy is None and not self.w.canvas.image.isNull())

    def wait(self, test):
        end = time.monotonic() + 15
        while not test():
            APP.processEvents()
            self.assertFalse(self.errors, str(self.errors))
            self.assertLess(time.monotonic(), end)
            time.sleep(0.01)
        APP.processEvents()

    def close_window(self):
        self.w.saved_state = self.w.state()
        self.w.close()

    def order(self):
        return [page.path for page in self.w.sequence()]

    def drag(self, start, end):
        pages = self.w.pages
        a = pages.visualItemRect(pages.item(start)).center()
        rect = pages.visualItemRect(pages.item(end))
        b = rect.center()
        b.setY(rect.bottom() - 3 if start < end else rect.top() + 3)
        v = pages.viewport()
        QTest.mousePress(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
        QTest.mouseMove(v, b, 25)
        APP.processEvents()
        QTest.mouseRelease(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)
        APP.processEvents()

    def test_drag_both_directions_and_undo(self):
        self.w.rotate(90)
        self.drag(0, 2)
        self.assertEqual(self.order(), self.paths[1:] + self.paths[:1])
        self.assertEqual(self.w.sequence()[2].rotation, 90)
        self.drag(2, 0)
        self.assertEqual(self.order(), self.paths)
        self.w.undo()
        self.assertEqual(self.order()[2], self.paths[0])
        self.w.redo()
        self.assertEqual(self.order(), self.paths)

    def drop_file(self, path):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        v = self.w.pages.viewport()
        flags = (
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        event = QDragEnterEvent(QPoint(45, 80), *flags)
        APP.sendEvent(v, event)
        self.assertTrue(event.isAccepted())
        drop = QDropEvent(QPointF(45, 80), *flags)
        APP.sendEvent(v, drop)
        self.assertTrue(drop.isAccepted())
        self.wait(lambda: self.w.busy is None)

    def test_external_drop(self):
        self.drop_file(self.paths[2])
        self.assertEqual(self.order(), self.paths + self.paths[-1:])

    def test_mixed_drop_reorder_rotate_and_history(self):
        path = self.work / "two pages.pdf"
        writer = PdfWriter()
        writer.add_blank_page(200, 350)
        writer.add_blank_page(400, 200)
        writer.write(path)
        self.assertFalse(self.w.keep_pdf.isVisible())
        self.drop_file(path)
        self.wait(lambda: not self.w.canvas.image.isNull())
        self.assertEqual(self.order(), self.paths + [path, path])
        self.assertEqual(self.w.current().pdf_index, 0)
        self.assertTrue(self.w.keep_pdf.isVisible())
        self.assertFalse(self.w.keep_pdf.isChecked())
        self.assertTrue(self.w.read.isEnabled())
        self.assertFalse(self.w.tones.isVisible())
        self.assertFalse(self.w.ocr_switch.isVisible())
        self.assertFalse(self.w.compress.isVisible())
        self.w.adjust("brightness", 25)
        self.assertEqual(self.w.current().brightness, 0)
        self.w.keep_pdf.setChecked(True)
        self.assertFalse(self.w.orient.isEnabled())
        self.w.rotate(90)
        self.wait(lambda: not self.w.canvas.image.isNull())
        self.assertGreater(self.w.canvas.image.width(), self.w.canvas.image.height())
        self.drag(3, 0)
        self.assertEqual(self.w.sequence()[0].rotation, 90)
        self.assertEqual(self.w.sequence()[-1].rotation, 0)
        self.w.pages.setCurrentRow(0)
        self.w.remove_selected()
        self.assertEqual(self.w.sequence()[-1].pdf_index, 1)
        self.assertTrue(self.w.tones.isVisible())
        self.assertTrue(self.w.ocr_switch.isVisible())
        self.assertTrue(self.w.orient.isEnabled())
        self.w.undo()
        self.assertEqual(self.w.sequence()[0].pdf_index, 0)
        self.w.redo()
        self.assertEqual(self.order(), self.paths + [path])
        self.w.undo()
        with patch("piley2.window.QFileDialog.getSaveFileName", return_value=("", "")) as dialog:
            self.w.save_as()
            self.assertNotEqual(Path(dialog.call_args.args[2]), path)
        self.w.ocr_switch.setChecked(False)
        out = self.work / "batch.pdf"
        self.w.export_to(out)
        self.wait(lambda: self.w.busy is None)
        sheets = PdfReader(out).pages
        self.assertEqual(len(sheets), 5)
        self.assertEqual(sheets[0].rotation, 90)
        self.assertAlmostEqual(float(sheets[1].mediabox.width), A4[0], places=4)
        self.assertEqual(float(sheets[4].mediabox.width), 400)

    def test_sort_remove_restore(self):
        self.w.sort_pages(False)
        self.assertEqual(self.order(), self.paths[::-1])
        self.w.remove_selected()
        self.assertEqual(len(self.order()), 2)
        self.w.undo()
        self.w.clear()
        self.assertFalse(self.w.save.isEnabled())
        self.w.undo()
        self.assertEqual(len(self.order()), 3)

    def test_live_preview_and_stale_results(self):
        self.w.sliders["contrast"][0].setValue(20)
        self.w.sliders["brightness"][0].setValue(19)
        self.wait(lambda: not self.w.delay.isActive() and self.w.rendering is None)
        self.assertNotEqual(self.w.canvas.image.pixelColor(10, 10), QColor("#923212"))
        self.w.rotate(90)
        self.w.pages.setCurrentRow(1)
        self.wait(lambda: not self.w.canvas.image.isNull())
        self.assertEqual(self.w.canvas.image.pixelColor(10, 10), QColor("#224499"))
        self.assertEqual(self.w.current().brightness, 0)
        self.w.pages.setCurrentRow(0)
        self.assertEqual(self.w.current().rotation, 90)
        self.w.reset_page()
        self.assertEqual(self.w.current().brightness, 0)
        self.assertEqual(self.w.current().rotation, 0)

    def test_saving_from_window(self):
        target = self.work / "batch.pdf"
        self.w.compress.setChecked(True)
        self.w.fill.setChecked(True)
        self.w.export_to(target)
        self.assertTrue(self.w.busy.spinner.animation.isValid())
        self.wait(lambda: self.w.busy is None)
        self.assertEqual(len(PdfReader(target).pages), 3)
        self.assertEqual(self.w.state(), self.w.saved_state)
        self.assertTrue(self.w.open_file.isVisible())
