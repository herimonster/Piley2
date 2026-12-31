# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Generate real PDF sources with selectable text and vector graphics for every run."""

import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from piley2.engine import A4, Cancelled, Options, Preview, ProcessingError, find_tool
from piley2.pdf import export_pdf
from piley2.pdfpages import load_pdf, open_reader, pdf_text, visible_size
from piley2.window import import_files
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Link
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    RectangleObject,
)
from PySide6.QtGui import QColor, QImage


def sample_pdf(path, *, annotated=False):
    writer = PdfWriter()
    writer.pdf_header = "%PDF-1.7"
    font = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
    )
    for i, title in enumerate(("Alpha", "Beta")):
        page = writer.add_blank_page(360, 230)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        page.cropbox = RectangleObject((40, 35, 320, 195))
        if i:
            page.rotate(90)
            page[NameObject("/UserUnit")] = NumberObject(2)
        shapes = DecodedStreamObject()
        # The black frame outside the crop must never leak onto the A4 sheet.
        shapes.set_data(
            b"0 g 0 0 360 230 re f\n"
            b"1 0 0 rg 40 115 140 80 re f\n"
            b"0 1 0 rg 180 115 140 80 re f\n"
            b"0 0 1 rg 180 35 140 80 re f\n"
            b"1 1 0 rg 40 35 140 80 re f\n"
        )
        words = DecodedStreamObject()
        words.set_data(f"0 g BT /F1 14 Tf 150 100 Td ({title}) Tj ET\n".encode("ascii"))
        page[NameObject("/Contents")] = ArrayObject(
            [writer._add_object(shapes.flate_encode()), writer._add_object(words.flate_encode())]
        )
        if annotated:
            writer.add_annotation(i, Link(rect=(150, 100, 200, 120), url="https://example.org/"))
    writer.write(path)


class PdfImport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.source = self.work / "Prüfung [2].PDF"
        self.out = self.work / "assembled.pdf"
        sample_pdf(self.source)
        self.original = self.source.read_bytes()
        self.cancel = Event()

    def load(self, path=None):
        return load_pdf(path or self.source, self.cancel, lambda *_: None)

    def test_import_metadata_and_display_only_rendering(self):
        (first, thumb1), (second, thumb2) = self.load()
        self.assertEqual((first.pdf_index, second.pdf_index), (0, 1))
        self.assertEqual(first.pdf_total, 2)
        self.assertNotEqual(first.uid, second.uid)
        self.assertEqual(first.size, (280, 160))
        self.assertEqual(second.size, (320, 560))
        for page, data in [(first, thumb1), (second, thumb2)]:
            thumb = QImage.fromData(data, "PPM")
            self.assertEqual(max(thumb.width(), thumb.height()), 164)
            self.assertEqual(thumb.width() > thumb.height(), page.size[0] > page.size[1])
        self.assertEqual(pdf_text(first, self.cancel), "Alpha")
        self.assertEqual(pdf_text(second, self.cancel), "Beta")
        preview = Preview()
        self.addCleanup(preview.close)
        with patch("piley2.engine.magick", side_effect=AssertionError):
            data = preview.render(replace(second, rotation=270), self.cancel)
        image = QImage.fromData(data)
        self.assertEqual(image.width(), 1600)
        self.assertEqual(image.pixelColor(50, 50), QColor("red"))

    def test_duplicate_pages_independent_rotations_and_no_ocr(self):
        (one, _), (two, _) = self.load()
        pages = [two, replace(one, rotation=270), one, replace(two, rotation=90)]
        options = Options(fill=True, language="deu", compression="Small", keep_pdf_size=True)
        with (
            patch("piley2.pdf.ocr", side_effect=AssertionError),
            patch("piley2.pdf.render_page", side_effect=AssertionError),
            patch("piley2.pdfpages.display_document", side_effect=AssertionError),
            patch("piley2.pdf.open_reader", wraps=open_reader) as read,
        ):
            export_pdf(pages, options, self.out, self.cancel)
            read.assert_called_once_with(self.source)
        sheets = PdfReader(self.out).pages
        self.assertEqual(
            [p.extract_text().strip() for p in sheets], ["Beta", "Alpha", "Alpha", "Beta"]
        )
        self.assertEqual([p.rotation for p in sheets], [90, 270, 0, 180])
        self.assertEqual([visible_size(p) for p in sheets], [p.size for p in pages])
        for page in sheets:
            self.assertEqual(tuple(page.cropbox), (40, 35, 320, 195))
            self.assertIn("/F1", page["/Resources"]["/Font"])
            self.assertNotIn("/XObject", page["/Resources"])
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_a4_fit_and_fill_all_rotations_preserve_native_content(self):
        (_, _), (page, _) = self.load()
        pages = [replace(page, rotation=r) for r in (0, 90, 180, 270)]
        source = PdfReader(self.source).pages[1]
        encoded = [s.get_object()._data for s in source["/Contents"]]
        for options in (Options(), Options("Auto"), Options("Landscape", fill=True)):
            with self.subTest(settings=options):
                export_pdf(pages, options, self.out, self.cancel)
                rendered = self.load(self.out)
                for sheet, item, (_, data) in zip(
                    PdfReader(self.out).pages, pages, rendered, strict=True
                ):
                    self.assertEqual(sheet.rotation, 0)
                    self.assertEqual(sheet.user_unit, 1)
                    self.assertEqual(sheet.extract_text().strip(), "Beta")
                    self.assertNotIn("/XObject", sheet["/Resources"])
                    self.assertEqual(
                        [s.get_object()._data for s in sheet["/Contents"][1:-1]], encoded
                    )
                    pw, ph = options.paper(item)
                    self.assertAlmostEqual(float(sheet.mediabox.width), pw, places=4)
                    self.assertAlmostEqual(float(sheet.mediabox.height), ph, places=4)
                    image = QImage.fromData(data)
                    x, y, w, h = options.placement(item)
                    # Inspect actual output pixels at four points inside the visible area.
                    colors = ["#ff0000", "#00ff00", "#0000ff", "#ffff00"]
                    turn = (1 + item.rotation // 90) % 4
                    dx, dy = min(pw, w) / pw / 4, min(ph, h) / ph / 4
                    for i, (sx, sy) in enumerate([(-1, -1), (1, -1), (1, 1), (-1, 1)]):
                        pixel = image.pixelColor(
                            round((0.5 + sx * dx) * image.width()),
                            round((0.5 + sy * dy) * image.height()),
                        )
                        self.assertEqual(pixel.name(), colors[(i - turn) % 4])
                    if max(x, y) > 10:
                        self.assertEqual(image.pixelColor(1, 1), QColor("white"))
                    if options.fill:
                        self.assertNotEqual(image.pixelColor(5, 5), QColor("white"))

    def test_annotation_and_text_in_scaled_pdf(self):
        sample_pdf(self.source, annotated=True)
        (one, _), (two, _) = self.load()
        export_pdf([two, one], Options(), self.out, self.cancel)
        for sheet in PdfReader(self.out).pages:
            self.assertTrue(sheet.extract_text().strip())
            link = sheet["/Annots"][0].get_object()
            self.assertEqual(link["/A"]["/URI"], "https://example.org/")
            x1, y1, x2, y2 = link["/Rect"]
            self.assertTrue(0 <= x1 < x2 <= A4[0])
            self.assertTrue(0 <= y1 < y2 <= A4[1])

    @unittest.skipUnless(find_tool("magick"), "ImageMagick 7 required")
    def test_mixed_import_and_original_embedded_photo(self):
        image = QImage(720, 480, QImage.Format.Format_RGB32)
        image.fill(QColor("#09aa31"))
        png = self.work / "photo.png"
        self.assertTrue(image.save(str(png)))
        other = self.work / "second.pdf"
        added, errors = import_files([self.source, png], self.cancel, lambda *_: None)
        self.assertFalse(errors)
        a, b, photo = [item[0] for item in added]
        self.assertEqual([a.pdf_index, b.pdf_index, photo.pdf_index], [0, 1, None])
        export_pdf([photo], Options(), other, self.cancel)
        ((scan, _),) = self.load(other)
        self.assertEqual(pdf_text(scan, self.cancel), "")
        original = PdfReader(other).pages[0]["/Resources"]["/XObject"]["/Photo"]
        for keep in (False, True):
            export_pdf(
                [b, photo, replace(scan, rotation=90), a],
                Options(compression="Small", keep_pdf_size=keep),
                self.out,
                self.cancel,
            )
            sheets = PdfReader(self.out).pages
            self.assertEqual([p.extract_text().strip() for p in sheets], ["Beta", "", "", "Alpha"])
            self.assertAlmostEqual(float(sheets[1].mediabox.width), A4[0], places=4)
            self.assertAlmostEqual(visible_size(sheets[0])[0], b.width if keep else A4[0], places=4)
            copy = sheets[2]["/Resources"]["/XObject"]["/Photo"]
            self.assertEqual((copy["/Width"], copy["/Height"]), (720, 480))
            self.assertEqual(copy._data, original._data)

    def test_bad_empty_encrypted_and_good_files_together(self):
        damaged = self.work / "broken.pdf"
        damaged.write_bytes(b"%PDF-1.7\ntruncated")
        empty = self.work / "empty.pdf"
        PdfWriter().write(empty)
        encrypted = self.work / "locked.pdf"
        writer = PdfWriter()
        writer.add_blank_page(300, 400)
        writer.encrypt("sample")
        writer.write(encrypted)
        result, errors = import_files(
            [damaged, self.source, empty, encrypted], self.cancel, lambda *_: None
        )
        self.assertEqual([page.pdf_index for page, _ in result], [0, 1])
        self.assertEqual(
            [item.splitlines()[0] for item in errors], [damaged.name, empty.name, encrypted.name]
        )

    def test_changed_source_and_overwrite_guard(self):
        (one, _), (two, _) = self.load()
        with self.assertRaises(ProcessingError):
            export_pdf([two], Options(), self.source, self.cancel)
        self.assertEqual(self.source.read_bytes(), self.original)
        self.out.write_bytes(b"existing")
        self.source.write_bytes(b"replaced")
        with self.assertRaises(ProcessingError):
            export_pdf([one], Options(), self.out, self.cancel)
        with self.assertRaises(ProcessingError):
            pdf_text(one, self.cancel)
        self.assertEqual(self.out.read_bytes(), b"existing")

    def test_cancel_during_import_and_export(self):
        (one, _), (two, _) = self.load()

        def cancel(i, *_):
            if i == 1:
                self.cancel.set()

        with self.assertRaises(Cancelled):
            load_pdf(self.source, self.cancel, cancel)
        self.cancel.clear()
        with self.assertRaises(Cancelled):
            export_pdf([one, two], Options(), self.out, self.cancel, cancel)
        self.assertFalse(self.out.exists())
