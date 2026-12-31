# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""ImageMagick and Tesseract adapters. No Qt imports or global working directory."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from uuid import uuid4

from .i18n import tr

ROOT = Path(__file__).resolve().parents[1]
ASSETS = Path(__file__).resolve().parent / "assets"
TOOLS = (ROOT / "runtime" if (ROOT / "portable.flag").is_file() else ROOT) / "tools"
TESSDATA = TOOLS / "tesseract" / "tessdata"
CODERS = {
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".jpe": "jpeg",
    ".jfif": "jpeg",
    ".png": "png",
    ".bmp": "bmp",
    ".tif": "tiff",
    ".tiff": "tiff",
    ".gif": "gif",
    ".webp": "webp",
    ".heic": "heic",
    ".heif": "heic",
    ".avif": "avif",
}
PRESETS = {"Small": (120, 74), "Balanced": (200, 84), "High quality": (300, 91)}
A4 = (210 * 72 / 25.4, 297 * 72 / 25.4)


class Cancelled(Exception):
    """The user stopped this job."""


class ProcessingError(Exception):
    """An error that can be shown to the user."""


def checkpoint(cancel: Event) -> None:
    if cancel.is_set():
        raise Cancelled()


def find_tool(name: str) -> Path | None:
    suffix = ".exe" if os.name == "nt" else ""
    bundled = TOOLS / name / (name + suffix)
    if bundled.is_file():
        return bundled
    if (ROOT / "portable.flag").exists():
        return None  # Never silently substitute unrelated installs for bundled tools.
    override = os.environ.get("PILEY2_" + name.upper())
    if override and Path(override).is_file():
        return Path(override).resolve()
    found = shutil.which(name)
    if found:
        return Path(found).resolve()
    if os.name == "nt":
        program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        pattern = "ImageMagick-7*/magick.exe" if name == "magick" else "Tesseract-OCR/tesseract.exe"
        return next(iter(sorted(program_files.glob(pattern), reverse=True)), None)
    return None


def languages() -> list[str]:
    """Offer the shipped models and any extras known to the selected engine."""
    tool = find_tool("tesseract")
    if not tool:
        return []
    codes = {p.stem for p in TESSDATA.glob("*.traineddata") if p.is_file()}
    local = tool.parent / "tessdata"
    if local.is_dir():
        codes.update(p.stem for p in local.glob("*.traineddata") if p.is_file())
    else:
        try:
            listing = run(tool, ["--list-langs"], ROOT, Event(), timeout=6)
            codes.update(line.strip() for line in listing.decode("utf-8", "replace").splitlines())
        except (OSError, ProcessingError, UnicodeError):
            # A bad system TESSDATA_PREFIX need not hide the models we ship.
            pass
    return sorted(
        {c for c in codes if c not in {"osd", "equ"} and re.fullmatch(r"[a-zA-Z0-9_]+", c)}
    )


def run(
    tool: Path,
    args: list[str],
    work: Path,
    cancel: Event,
    source: Path | None = None,
    timeout: int = 240,
) -> bytes:
    """Drain both pipes while polling for cancellation. Use no shell or console window."""
    checkpoint(cancel)
    env = os.environ.copy()
    env["OMP_THREAD_LIMIT"] = "2"
    env["MAGICK_THREAD_LIMIT"] = "3"
    env["MAGICK_TEMPORARY_PATH"] = str(work)
    if tool.name.lower().startswith("magick") and (tool.parent / "configure.xml").exists():
        env["MAGICK_CONFIGURE_PATH"] = str(tool.parent)
        env["MAGICK_HOME"] = str(tool.parent)
    if tool.name.lower().startswith("tesseract") and (tool.parent / "tessdata").is_dir():
        env["TESSDATA_PREFIX"] = str(tool.parent / "tessdata")
    with (
        open(source or os.devnull, "rb") as stream,
        subprocess.Popen(
            [str(tool), *args],
            cwd=work,
            stdin=stream,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as process,
    ):
        deadline = time.monotonic() + timeout
        try:
            while True:
                checkpoint(cancel)
                if time.monotonic() > deadline:
                    raise ProcessingError(
                        tr("{tool} took too long. Try a smaller image.", tool=tool.stem)
                    )
                try:
                    out, err = process.communicate(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            process.kill()
            process.communicate()
            raise
        checkpoint(cancel)
        if process.returncode:
            message = err.decode("utf-8", "replace").strip()
            raise ProcessingError(
                message[:550]
                or tr("{tool} exited with code {code}.", tool=tool.stem, code=process.returncode)
            )
        return out


@dataclass(frozen=True)
class Page:
    path: Path
    # Pixels for images, visible points (including existing rotation) for PDFs.
    width: int | float
    height: int | float
    stamp: tuple[int, int]
    uid: str = field(default_factory=lambda: uuid4().hex)
    rotation: int = 0
    brightness: int = 0
    contrast: int = 0
    pdf_index: int | None = None
    pdf_total: int = 0

    @property
    def is_pdf(self) -> bool:
        return self.pdf_index is not None

    @property
    def source_page(self) -> str:
        if self.pdf_index is None:
            return ""
        return tr("PDF page {number} of {total}", number=self.pdf_index + 1, total=self.pdf_total)

    @property
    def size(self) -> tuple[float, float]:
        return (self.height, self.width) if self.rotation % 180 else (self.width, self.height)

    def verify(self) -> None:
        if fingerprint(self.path) != self.stamp:
            raise ProcessingError(
                tr("The source changed after import. Remove it and add it again.")
            )


@dataclass(frozen=True)
class Options:
    orientation: str = "Portrait"
    fill: bool = False
    compression: str | None = None
    language: str | None = None
    keep_pdf_size: bool = False

    def paper(self, page: Page) -> tuple[float, float]:
        if page.is_pdf and self.keep_pdf_size:
            return page.size
        landscape = self.orientation == "Landscape" or (
            self.orientation == "Auto" and page.size[0] > page.size[1]
        )
        return A4[::-1] if landscape else A4

    def crop(self, page: Page) -> tuple[int, int]:
        width, height = page.size
        if not self.fill:
            return width, height
        pw, ph = self.paper(page)
        scale = min(width / pw, height / ph)
        return max(1, round(pw * scale)), max(1, round(ph * scale))

    def placement(self, page: Page) -> tuple[float, float, float, float]:
        """Left, bottom, width, height in PDF points."""
        pw, ph = self.paper(page)
        if self.fill and not page.is_pdf:
            # ImageMagick has already cropped the image.
            return 0.0, 0.0, pw, ph
        w, h = page.size
        scale = (max if self.fill else min)(pw / w, ph / h)
        return (pw - w * scale) / 2, (ph - h * scale) / 2, w * scale, h * scale


def fingerprint(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_size, info.st_mtime_ns


def magick(source: Path, work: Path, args: list[str], cancel: Event) -> bytes:
    tool = find_tool("magick")
    if not tool:
        raise ProcessingError(
            tr("ImageMagick 7 is missing. Re-extract the full bundle or install ImageMagick 7.")
        )
    coder = CODERS.get(source.suffix.lower())
    if not coder:
        raise ProcessingError(tr("Unsupported file type. Choose an image or PDF."))
    # Pass a stream to a specific decoder. ImageMagick never interprets the user's
    # filename as a scene selector, option, URL, command, or output pattern.
    return run(
        tool,
        [
            "-limit",
            "memory",
            "512MiB",
            "-limit",
            "map",
            "1GiB",
            "-limit",
            "disk",
            "4GiB",
            "-limit",
            "width",
            "50000",
            "-limit",
            "height",
            "50000",
            f"{coder}:-[0]",
            "-auto-orient",
            "-colorspace",
            "sRGB",
            "-background",
            "white",
            "-alpha",
            "remove",
            "-alpha",
            "off",
            "+repage",
            *args,
        ],
        work,
        cancel,
        source,
    )


def load_page(path: Path, work: Path, cancel: Event) -> tuple[Page, bytes]:
    path = path.absolute()
    stamp = fingerprint(path)
    dims = magick(
        path,
        work,
        [
            "-print",
            "%w %h\\n",
            "-thumbnail",
            "164x164>",
            "-strip",
            "-depth",
            "8",
            "ppm:thumb.ppm",
        ],
        cancel,
    )
    try:
        w, h = map(int, dims.split())
        if min(w, h) <= 0:
            raise ValueError()
    except ValueError as exc:
        raise ProcessingError(tr("Could not read the image dimensions.")) from exc
    page = Page(path, w, h, stamp)
    page.verify()
    return page, (work / "thumb.ppm").read_bytes()


def adjustments(page: Page) -> list[str]:
    result = []
    if page.rotation:
        result += ["-rotate", str(page.rotation)]
    if page.brightness or page.contrast:
        result += ["-brightness-contrast", f"{page.brightness}x{page.contrast}"]
    return result


class Preview:
    """One bounded, orientation-corrected cache. Use from one worker only."""

    def __init__(self) -> None:
        self.folder = tempfile.TemporaryDirectory(prefix="piley2-preview-")
        self.work = Path(self.folder.name)
        self.key = None

    def render(self, page: Page, cancel: Event) -> bytes:
        page.verify()
        if page.is_pdf:
            from .pdfpages import preview_pdf

            return preview_pdf(page, cancel)
        key = (page.path, page.stamp)
        if key != self.key:
            self.key = None
            magick(
                page.path,
                self.work,
                ["-resize", "1600x1600>", "-strip", "-depth", "8", "ppm:base.ppm"],
                cancel,
            )
            self.key = key
        args = adjustments(page)
        if not args:
            return (self.work / "base.ppm").read_bytes()
        tool = find_tool("magick")
        if not tool:
            raise ProcessingError(tr("ImageMagick is unavailable."))
        return run(tool, ["ppm:base.ppm", *args, "-depth", "8", "ppm:-"], self.work, cancel)

    def close(self) -> None:
        self.folder.cleanup()


def render_page(
    page: Page, options: Options, work: Path, cancel: Event, *, text_only: bool = False
) -> tuple[Path, int, int]:
    """Render the visible pixels once. OCR reads a lossless, pre-compression copy."""
    if page.is_pdf:
        raise ProcessingError(tr("PDF pages cannot be processed as images."))
    page.verify()
    args = adjustments(page)
    if options.fill:
        w, h = options.crop(page)
        args += ["-gravity", "center", "-crop", f"{w}x{h}+0+0", "+repage"]
    args += ["-strip", "-depth", "8", "-type", "TrueColor", "-interlace", "none"]
    if options.compression and not text_only:
        if options.language:
            args += ["-write", "png24:page.png"]
        dpi, quality = PRESETS[options.compression]
        pw, ph = options.paper(page)
        args += [
            "-resize",
            f"{round(pw * dpi / 72)}x{round(ph * dpi / 72)}>",
            "-write",
            "png24:compact.png",
            "-sampling-factor",
            "4:4:4",
            "-quality",
            str(quality),
        ]
        target, fmt = "page.jpg", "jpeg"
    else:
        target, fmt = "page.png", "png24"
    dims = magick(page.path, work, [*args, "-print", "%w %h\\n", f"{fmt}:{target}"], cancel)
    page.verify()
    w, h = map(int, dims.split())
    result = work / target
    if fmt == "jpeg":
        # A simple line drawing can be smaller and sharper in PNG than JPEG.
        # Both candidates have identical dimensions. OCR always uses page.png.
        result = min(result, work / "compact.png", key=lambda p: p.stat().st_size)
    return result, w, h


def ocr(work: Path, language: str, cancel: Event, *, pdf: bool = False) -> bytes:
    tool = find_tool("tesseract")
    if not tool:
        raise ProcessingError(tr("Tesseract is missing. Re-extract the bundle or disable OCR."))
    if not re.fullmatch(r"[a-zA-Z0-9_]+(?:\+[a-zA-Z0-9_]+)*", language):
        raise ProcessingError(tr("Choose an installed OCR language."))
    # File output avoids newline translation in binary stdout on Windows.
    output = work / ("words.pdf" if pdf else "words.txt")
    output.unlink(missing_ok=True)
    args = ["page.png", "words", "-l", language, "--dpi", "300"]
    # Tesseract needs every model for a combined request in one directory.
    # In a source run on Linux, this can be separate from the system install.
    # Let the system discover its own models for other languages.
    if tool.parent / "tessdata" != TESSDATA and all(
        (TESSDATA / f"{code}.traineddata").is_file() for code in language.split("+")
    ):
        args += ["--tessdata-dir", str(TESSDATA)]
    if pdf:
        args += ["-c", "textonly_pdf=1", "-c", "tessedit_create_pdf=1"]
    run(tool, args, work, cancel, timeout=600)
    if not output.is_file():
        raise ProcessingError(tr("Tesseract did not produce the requested output."))
    return output.read_bytes()


def read_text(page: Page, options: Options, language: str, cancel: Event) -> str:
    with tempfile.TemporaryDirectory(prefix="piley2-ocr-") as directory:
        work = Path(directory)
        render_page(page, options, work, cancel, text_only=True)
        return ocr(work, language, cancel).decode("utf-8", "replace").strip()
