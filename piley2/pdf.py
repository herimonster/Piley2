# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Compose imported PDF pages and image sheets in the chosen order."""

from __future__ import annotations

import os
import struct
import tempfile
from collections.abc import Callable, Sequence
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from threading import Event

from pypdf import PdfReader, PdfWriter, Transformation
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    EncodedStreamObject,
)
from pypdf.generic import NameObject as Name
from pypdf.generic import NumberObject as Number

from .engine import (
    Cancelled,
    Options,
    Page,
    ProcessingError,
    checkpoint,
    ocr,
    render_page,
)
from .i18n import tr
from .pdfpages import copy_pdf_page, open_reader


def png_payload(path: Path, w: int, h: int) -> bytes:
    """Copy the zlib stream of our own non-interlaced, 8-bit RGB PNG without re-encoding."""
    parts = []
    with path.open("rb") as f:
        if f.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ProcessingError(tr("Invalid intermediate PNG."))
        while True:
            length, kind = struct.unpack(">I4s", f.read(8))
            if kind == b"IHDR":
                if f.read(length) != struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0):
                    raise ProcessingError(tr("Expected 8-bit RGB PNG from ImageMagick."))
            elif kind == b"IDAT":
                parts.append(f.read(length))
            elif kind == b"IEND":
                break
            else:
                f.seek(length, 1)
            f.seek(4, 1)  # CRC
    if not parts:
        raise ProcessingError(tr("Missing PNG pixel data."))
    return b"".join(parts)


def image_stream(path: Path, w: int, h: int) -> EncodedStreamObject:
    obj = EncodedStreamObject()
    obj.update(
        {
            Name("/Type"): Name("/XObject"),
            Name("/Subtype"): Name("/Image"),
            Name("/Width"): Number(w),
            Name("/Height"): Number(h),
            Name("/ColorSpace"): Name("/DeviceRGB"),
            Name("/BitsPerComponent"): Number(8),
        }
    )
    # EncodedStreamObject.set_data expects decoded input. Keep the existing
    # JPEG/PNG stream so a batch doesn't retain full pixel buffers in RAM.
    if path.suffix == ".jpg":
        obj[Name("/Filter")] = Name("/DCTDecode")
        obj._data = path.read_bytes()
    else:
        obj[Name("/Filter")] = Name("/FlateDecode")
        obj[Name("/DecodeParms")] = DictionaryObject(
            {
                Name("/Predictor"): Number(15),
                Name("/Colors"): Number(3),
                Name("/BitsPerComponent"): Number(8),
                Name("/Columns"): Number(w),
            }
        )
        obj._data = png_payload(path, w, h)
    return obj


def add_sheet(
    writer: PdfWriter,
    page: Page,
    options: Options,
    image: EncodedStreamObject,
    overlay: bytes | None,
) -> None:
    sheet = writer.add_blank_page(*options.paper(page))
    sheet[Name("/Resources")] = DictionaryObject(
        {Name("/XObject"): DictionaryObject({Name("/Photo"): writer._add_object(image)})}
    )
    x, y, w, h = options.placement(page)
    content = DecodedStreamObject()
    content.set_data(f"q\n{w:.7f} 0 0 {h:.7f} {x:.7f} {y:.7f} cm\n/Photo Do\nQ\n".encode("ascii"))
    sheet[Name("/Contents")] = writer._add_object(content)
    if overlay:
        reader = PdfReader(BytesIO(overlay))
        layer = reader.pages[0]
        scale = Transformation().scale(
            w / float(layer.mediabox.width), h / float(layer.mediabox.height)
        )
        sheet.merge_transformed_page(layer, scale.translate(x, y), expand=False)
        writer.reset_translation(reader)


Progress = Callable[[int, int, str], None]


def export_pdf(
    pages: Sequence[Page],
    options: Options,
    target: Path,
    cancel: Event,
    progress: Progress = lambda *_: None,
) -> int:
    if not pages:
        raise ProcessingError(tr("Add at least one file first."))
    if target.suffix.lower() != ".pdf":
        raise ProcessingError(tr("Choose a PDF filename."))
    destination = target.resolve()
    if any(path.resolve() == destination for path in {p.path for p in pages}):
        raise ProcessingError(tr("Choose a destination different from the source files."))
    writer = PdfWriter()
    writer.add_metadata({"/Title": target.stem, "/Creator": "Piley2"})
    count = len(pages)
    readers: dict[Path, PdfReader] = {}
    with ExitStack() as stack, tempfile.TemporaryDirectory(prefix="piley2-pdf-") as directory:
        work = Path(directory)
        for i, page in enumerate(pages):
            checkpoint(cancel)
            progress(i, count, tr("Preparing page {number} of {total}", number=i + 1, total=count))
            try:
                if page.is_pdf:
                    page.verify()
                    if page.path not in readers:
                        readers[page.path] = stack.enter_context(open_reader(page.path))
                    copy_pdf_page(writer, readers[page.path], page, options)
                    page.verify()
                    continue
                path, w, h = render_page(page, options, work, cancel)
                image = image_stream(path, w, h)
                overlay = None
                if options.language:
                    progress(
                        i,
                        count,
                        tr("Reading text on page {number} of {total}", number=i + 1, total=count),
                    )
                    overlay = ocr(work, options.language, cancel, pdf=True)
                    if not overlay.startswith(b"%PDF-"):
                        raise ProcessingError(tr("Tesseract returned no text layer."))
                add_sheet(writer, page, options, image, overlay)
            except Cancelled:
                raise
            except Exception as exc:
                raise ProcessingError(
                    tr("Page {number}", number=i + 1)
                    + f" • {page.path.name} {page.source_page}\n{exc}"
                ) from exc
    progress(count, count, tr("Saving PDF…"))
    checkpoint(cancel)
    # A same-directory temporary file makes the final rename atomic. Existing
    # PDFs survive any earlier error or cancellation, including disk-full errors.
    fd, filename = tempfile.mkstemp(prefix=".piley2-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            writer.write(stream)
            stream.flush()
            os.fsync(stream.fileno())
        checkpoint(cancel)
        os.replace(filename, target)
    finally:
        Path(filename).unlink(missing_ok=True)
    return target.stat().st_size
