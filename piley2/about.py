# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Offline user guide, credits and local third-party license viewer."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QPlainTextEdit,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import __author__, __version__
from .engine import ASSETS, ROOT
from .i18n import language, tr
from .widgets import button, label, row

HOME = ROOT.parent if (ROOT / "portable.flag").is_file() else ROOT
NOTICES = HOME / "notices"


def documents() -> list[tuple[str, Path]]:
    overview = "HINWEISE.txt" if language() == "de" else "THIRD-PARTY.txt"
    files = [
        (tr("Piley2 code · MIT"), HOME / "LICENSE.txt"),
        (tr("Hedgehog artwork"), HOME / "ARTWORK.txt"),
        (tr("Third-party components"), NOTICES / overview),
        (tr("Qt and PySide source code"), NOTICES / "Qt-SOURCE.txt"),
        (tr("Qt component notices"), NOTICES / "Qt-6.9.3.txt"),
        ("Qt · Robert Penner", NOTICES / "Qt-Easing.txt"),
        ("Qt · Intel TinyCBOR", NOTICES / "Qt-TinyCBOR.txt"),
        ("GNU LGPL 3", NOTICES / "LGPL-3"),
        ("GNU GPL 3", NOTICES / "GPL-3"),
        ("GNU LGPL 2.1", NOTICES / "LGPL-2.1"),
        ("Tesseract / Apache 2.0", NOTICES / "Tesseract-LICENSE.txt"),
        ("pypdf", NOTICES / "pypdf.txt"),
        ("pypdfium2 · BSD", NOTICES / "pypdfium2-BSD-3-Clause.txt"),
        ("PDFium", NOTICES / "PDFium.txt"),
        ("ImageMagick", NOTICES / "ImageMagick.txt"),
        ("ImageMagick · NOTICE", NOTICES / "ImageMagick-NOTICE.txt"),
        ("7-Zip", NOTICES / "7-Zip.txt"),
        ("Zig", NOTICES / "Zig-LICENSE.txt"),
    ]
    if (ROOT / "portable.flag").exists():
        for name, path in [
            ("Python", "LICENSE.txt"),
            ("Tesseract · AUTHORS", "tools/tesseract/doc/AUTHORS"),
        ]:
            files.append((name, ROOT / "runtime" / path))
    return files


def page():
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(2, 16, 10, 8)
    layout.setSpacing(10)
    return box, layout


def paragraph(content, style=""):
    widget = label(content, style)
    widget.setWordWrap(True)
    return widget


def scroll(widget):
    panel = QScrollArea()
    panel.setWidgetResizable(True)
    panel.setWidget(widget)
    return panel


class About(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("About Piley2"))
        self.resize(648, min(616, self.screen().availableGeometry().height() - 48))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(14)
        logo = label()
        logo.setPixmap(QIcon(str(ASSETS / "mark.png")).pixmap(58, 58))
        version = label(__version__, "count")
        version.setFixedHeight(24)
        layout.addLayout(
            row(
                logo,
                label("Piley2", "brand"),
                version,
                None,
                label(tr("Release candidate"), "muted"),
                gap=12,
            )
        )
        self.tabs = QTabWidget()
        self.tabs.addTab(self.guide(), tr("Getting started"))
        self.tabs.addTab(self.credits(), tr("About"))
        self.tabs.addTab(self.licenses(), tr("Licenses"))
        layout.addWidget(self.tabs)
        done = button(tr("Done"), kind="primary")
        done.setFixedWidth(110)
        done.setDefault(True)
        done.clicked.connect(self.accept)
        layout.addLayout(
            row(
                paragraph(tr("Uses Qt, PySide6 and Shiboken under the GNU LGPL v3."), "small"), done
            )
        )

    def guide(self):
        widget, body = page()
        body.addWidget(label(tr("Images and PDFs"), "section"))
        for tip in (
            tr(
                "Drop images or PDFs into the window. Each PDF page can be moved, rotated or removed separately."
            ),
            tr(
                "Fit keeps the whole page. Fill crops the edges. Keep PDF page sizes leaves imported PDF pages at their original size."
            ),
            tr(
                "Image edits and OCR apply only to images. Imported PDFs keep their text and graphics. Forms, links, bookmarks and digital signatures may not carry over."
            ),
            tr("Zoom with the mouse wheel, drag to pan and double-click to reset the zoom."),
        ):
            body.addWidget(paragraph(tip))
        body.addSpacing(2)
        body.addWidget(label(tr("Keyboard shortcuts"), "section"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(5)
        for i, line in enumerate(
            (
                tr("Ctrl+O    Add files"),
                tr("Ctrl+S    Export PDF"),
                tr("Ctrl+R    Rotate right"),
                tr("Ctrl+Shift+R    Rotate left"),
                tr("Ctrl+Up / Down    Move page"),
                tr("Delete    Remove page"),
                tr("Ctrl+Z / Y    Undo / redo page edits"),
                tr("Ctrl+0    Fit preview"),
            )
        ):
            key, action = line.split("    ", 1)
            col = (i // 4) * 2
            grid.addWidget(label(key, "accent"), i % 4, col)
            grid.addWidget(paragraph(action), i % 4, col + 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        body.addLayout(grid)
        body.addStretch()
        return scroll(widget)

    def credits(self):
        widget, body = page()
        body.addWidget(label(tr("Piley2 by {author}", author=__author__), "heading"))
        body.addWidget(
            paragraph(
                tr("MIT-licensed code · Separate terms for the hedgehog artwork"),
                "accent",
            )
        )
        body.addWidget(
            paragraph(
                tr(
                    "Based on the original Piley and its hedgehog. ChatGPT (OpenAI) helped write the code, test the app and adapt the artwork."
                )
            )
        )
        body.addWidget(
            paragraph(
                tr(
                    "Your files stay on this computer. PDF processing and text recognition work offline."
                ),
                "muted",
            )
        )
        body.addSpacing(4)
        body.addWidget(label(tr("Tools behind Piley2"), "section"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(32)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        for i, (name, description) in enumerate(
            (
                ("Python · Qt · PySide6", tr("Application and interface")),
                ("ImageMagick", tr("Image adjustments and compression")),
                ("Tesseract OCR", tr("Text recognition")),
                ("pypdf · PDFium", tr("PDF assembly and previews")),
            )
        ):
            grid.addWidget(label(name, "accent"), i, 0)
            grid.addWidget(paragraph(description), i, 1)
        body.addLayout(grid)
        body.addSpacing(3)
        body.addWidget(
            paragraph(
                tr(
                    "Qt, PySide6 and Shiboken © The Qt Company Ltd and contributors. You may replace the LGPL libraries with compatible versions and reverse engineer the app to debug those changes."
                ),
                "small",
            )
        )
        show = button(tr("View licenses"), kind="outline")
        show.setAutoDefault(False)
        show.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        body.addLayout(row(show, None))
        body.addStretch()
        return scroll(widget)

    def licenses(self):
        widget, body = page()
        self.selector = QComboBox()
        self.selector.setAccessibleName(tr("License document"))
        for name, path in documents():
            self.selector.addItem(name, str(path))
        directory = button(tr("Open notices folder"), "open", kind="outline")
        directory.setAutoDefault(False)
        directory.clicked.connect(self.open_folder)
        tools = QHBoxLayout()
        tools.addWidget(self.selector, 1)
        tools.addWidget(directory)
        body.addLayout(tools)
        self.viewer = QPlainTextEdit()
        self.viewer.setAccessibleName(tr("License text"))
        self.viewer.setReadOnly(True)
        body.addWidget(self.viewer)
        self.selector.currentIndexChanged.connect(self.display)
        self.display()
        return widget

    def open_folder(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(NOTICES))):
            self.viewer.setPlainText(str(NOTICES))

    def display(self):
        path = Path(self.selector.currentData())
        try:
            content = path.read_text(encoding="utf-8-sig", errors="replace")
            # Keep both language versions in the same file and show the local one first.
            if path.name == "ARTWORK.txt" and language() == "de":
                start = content.find("Piley2-Igelgrafiken")
                if start > 0:
                    content = content[start:].rstrip() + "\n\n\n" + content[:start].rstrip() + "\n"
        except OSError:
            content = (
                tr("This document is missing. Extract the complete package again.")
                + "\n"
                + str(path)
            )
        self.viewer.setPlainText(content)
        self.viewer.verticalScrollBar().setValue(0)
