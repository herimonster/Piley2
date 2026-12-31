# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""PDFium supplies display pixels only. Export always uses the source PDF."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from copy import copy
from pathlib import Path
from threading import Event, Lock

from pypdf import PageObject, PdfReader, PdfWriter, Transformation
from pypdf.errors import DependencyError, FileNotDecryptedError, WrongPasswordError
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    NameObject,
    NullObject,
    RectangleObject,
)

from .engine import Cancelled, Options, Page, ProcessingError, checkpoint, fingerprint
from .i18n import tr

# The import and preview workers can overlap. PDFium calls, including native
# object destruction, must never overlap even if the documents are different.
_PDFIUM_LOCK = Lock()


def locked_pdf() -> ProcessingError:
    return ProcessingError(tr("This PDF is encrypted. Open an unlocked copy instead."))


@contextmanager
def open_reader(path: Path) -> Iterator[PdfReader]:
    with path.open("rb") as stream:
        try:
            reader = PdfReader(stream)
            if reader.is_encrypted:
                raise locked_pdf()
        except (DependencyError, FileNotDecryptedError, WrongPasswordError) as exc:
            raise locked_pdf() from exc
        with closing(reader):
            yield reader


def visible_box(source: PageObject) -> RectangleObject:
    """Honor non-zero origins and the intersection of CropBox and MediaBox."""
    media, crop = source.mediabox, source.cropbox
    box = RectangleObject(
        (
            max(media.left, crop.left),
            max(media.bottom, crop.bottom),
            min(media.right, crop.right),
            min(media.top, crop.top),
        )
    )
    if (
        not all(math.isfinite(float(n)) for n in (*box, source.user_unit))
        or min(box.width, box.height, source.user_unit) <= 0
        or source.rotation % 90
    ):
        raise ProcessingError(tr("Invalid PDF page size or rotation."))
    return box


def visible_size(source: PageObject) -> tuple[float, float]:
    box = visible_box(source)
    w, h = float(box.width) * source.user_unit, float(box.height) * source.user_unit
    return (h, w) if source.rotation % 180 else (w, h)


@contextmanager
def display_document(path: Path, cancel: Event):
    with _PDFIUM_LOCK:
        checkpoint(cancel)
        try:
            import pypdfium2 as pdfium
        except (ImportError, OSError) as exc:
            raise ProcessingError(
                tr("PDFium is missing. Reinstall the dependencies or extract the full bundle.")
            ) from exc

        # A Python stream also works for Windows paths containing non-ASCII text.
        with path.open("rb") as stream, pdfium.PdfDocument(stream) as document:
            document.init_forms()
            yield document


def display_pixels(document, page: Page, limit: int, cancel: Event) -> bytes:
    """Render bounded, packed RGB, using the same PPM interface as image previews."""
    checkpoint(cancel)
    with closing(document[page.pdf_index]) as source:
        w, h = source.get_size()
        if min(w, h) <= 0 or not math.isfinite(w + h):
            raise ProcessingError(tr("Invalid PDF page size or rotation."))
        with closing(
            source.render(scale=limit / max(w, h), rotation=page.rotation, rev_byteorder=True)
        ) as bitmap:
            checkpoint(cancel)
            if bitmap.mode != "RGB":
                raise ProcessingError(tr("Could not decode the preview."))
            data = bytes(bitmap.buffer)
            row = bitmap.width * 3
            if row != bitmap.stride:
                data = b"".join(data[i : i + row] for i in range(0, len(data), bitmap.stride))
            return f"P6\n{bitmap.width} {bitmap.height}\n255\n".encode("ascii") + data


def load_pdf(
    path: Path, cancel: Event, report: Callable[[int, int], None]
) -> list[tuple[Page, bytes]]:
    """Commit a complete PDF to the import result only after every page is readable."""
    path = path.absolute()
    stamp = fingerprint(path)
    items = []
    checkpoint(cancel)
    try:
        with open_reader(path) as reader:
            count = len(reader.pages)
            if not count:
                raise ProcessingError(tr("This PDF contains no pages."))
            with display_document(path, cancel) as document:
                if len(document) != count:
                    raise ProcessingError(tr("The PDF page count could not be verified."))
                for i, original in enumerate(reader.pages):
                    checkpoint(cancel)
                    report(i, count)
                    page = Page(path, *visible_size(original), stamp, pdf_index=i, pdf_total=count)
                    items.append((page, display_pixels(document, page, 164, cancel)))
        items[-1][0].verify()
        return items
    except (Cancelled, ProcessingError, OSError):
        raise
    except Exception as exc:
        # Keep unrelated inputs in the batch even if one of the PDF parsers fails.
        raise ProcessingError(
            tr("Could not read the PDF. It may be damaged or unsupported.")
        ) from exc


def preview_pdf(page: Page, cancel: Event) -> bytes:
    with display_document(page.path, cancel) as document:
        result = display_pixels(document, page, 1600, cancel)
    page.verify()
    return result


def pdf_text(page: Page, cancel: Event) -> str:
    """Read existing text, including an OCR layer, without invoking Tesseract."""
    checkpoint(cancel)
    page.verify()
    with open_reader(page.path) as reader:
        text = reader.pages[page.pdf_index].extract_text().strip()
    checkpoint(cancel)
    page.verify()
    return text


def frame_contents(
    writer: PdfWriter, sheet: PageObject, transform: Transformation, box: RectangleObject
) -> None:
    """Keep the original encoded streams intact, including inline images and fonts."""
    contents = sheet.get("/Contents")
    if contents is None:
        return
    data = contents.get_object()
    if isinstance(data, NullObject):
        return
    # A new array avoids modifying a shared stream list when the same page
    # occurs several times. PDF concatenates these streams when drawing.
    streams = data if isinstance(data, ArrayObject) else [contents]
    matrix = " ".join(f"{n:.12f}" for n in transform.ctm)
    clip = " ".join(f"{n:.12f}" for n in (box.left, box.bottom, box.width, box.height))
    start, end = DecodedStreamObject(), DecodedStreamObject()
    start.set_data(f"q\n{matrix} cm\n{clip} re W n\n".encode("ascii"))
    end.set_data(b"\nQ\n")
    sheet[NameObject("/Contents")] = ArrayObject(
        [writer._add_object(start), *streams, writer._add_object(end)]
    )


def copy_pdf_page(writer: PdfWriter, reader: PdfReader, page: Page, options: Options) -> None:
    """Copy the original page or place its visible content on A4, with no raster step."""
    original = reader.pages[page.pdf_index]
    pw, ph = options.paper(page)
    w, h = page.size
    if options.keep_pdf_size or (
        abs(w - pw) < 0.01 and abs(h - ph) < 0.01 and original.mediabox == original.cropbox
    ):
        # Rotate the new page dictionary, never the reader's original. Duplicate
        # input pages can therefore have independent rotation and placement.
        output = writer.add_page(original, excluded_keys=["/AA", "/B"])
        if page.rotation:
            output.rotate(page.rotation)
        return

    # Page merging does not apply /Rotate. A single affine transform maps the
    # source crop to the preview's placement and also moves annotation rectangles.
    box = visible_box(original)
    angle = (original.rotation + page.rotation) % 360
    # Exact quarter turns in PDF coordinates (origin at the lower left).
    rotation = {
        0: (1, 0, 0, 1, 0, 0),
        90: (0, -1, 1, 0, 0, float(box.width)),
        180: (-1, 0, 0, -1, float(box.width), float(box.height)),
        270: (0, 1, -1, 0, float(box.height), 0),
    }[angle]
    x, y, width, _ = options.placement(page)
    scale = width / w * original.user_unit
    transform = (
        Transformation()
        .translate(-float(box.left), -float(box.bottom))
        .transform(Transformation(rotation))
        .scale(scale, scale)
        .translate(x, y)
    )
    if original.get("/Annots"):
        # pypdf also maps annotation rectangles and appearance streams.
        source = copy(original)
        source.cropbox = box
        writer.pdf_header = max(writer.pdf_header, reader.pdf_header)
        sheet = writer.add_blank_page(pw, ph)
        sheet.merge_transformed_page(source, transform, expand=False)
    else:
        sheet = writer.add_page(original, excluded_keys=["/AA", "/B", "/Thumb"])
        # The placement above has already accounted for these page attributes.
        for key in ("/Rotate", "/UserUnit", "/CropBox", "/BleedBox", "/TrimBox", "/ArtBox"):
            sheet.pop(key, None)
        sheet.mediabox = RectangleObject((0, 0, pw, ph))
        frame_contents(writer, sheet, transform, box)
