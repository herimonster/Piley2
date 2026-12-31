# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Main window and non-destructive document editing."""

from __future__ import annotations

import os
import re
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Slot
from PySide6.QtGui import (
    QDesktopServices,
    QFont,
    QIcon,
    QImage,
    QKeySequence,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import __version__, i18n
from .engine import (
    ASSETS,
    CODERS,
    PRESETS,
    Cancelled,
    Options,
    Page,
    ProcessingError,
    checkpoint,
    find_tool,
    languages,
    load_page,
    read_text,
)
from .i18n import tr
from .pdf import export_pdf
from .pdfpages import load_pdf, pdf_text
from .widgets import (
    CENTER,
    ROLE,
    TEAL,
    BusyDialog,
    Canvas,
    PageList,
    Spinner,
    Switch,
    accept_files,
    button,
    divider,
    dropped_files,
    icon,
    label,
    row,
)
from .workers import Jobs


def panel(name="", margin=0, gap=0):
    w = QWidget()
    w.setObjectName(name)
    layout = QVBoxLayout(w)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(gap)
    return w, layout


def format_bytes(size):
    for unit in ["B", "KB", "MB", "GB"]:
        if size < 1024 or unit == "GB":
            number = f"{size:.1f}" if unit != "B" else str(size)
            if i18n.language() == "de":
                number = number.replace(".", ",")
            return f"{number} {unit}"
        size /= 1024


def millimeters(width: float, height: float) -> str:
    def mm(points):
        value = f"{points * 25.4 / 72:.1f}".removesuffix(".0")
        return value.replace(".", ",") if i18n.language() == "de" else value

    return f"{mm(width)} × {mm(height)} mm"


def combo(name, items):
    box = QComboBox()
    box.setAccessibleName(tr(name))
    for value in items:
        box.addItem(tr(value), value)
    box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    return box


def setup_app(app: QApplication):
    i18n.configure(app)
    app.setApplicationName("Piley2")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(ASSETS / "piley2.ico")))
    app.setStyle("Fusion")
    font = QFont("Segoe UI" if os.name == "nt" else "DejaVu Sans")
    font.setPixelSize(13)
    app.setFont(font)
    theme = (ASSETS / "theme.qss").read_text(encoding="utf-8")
    app.setStyleSheet(theme.replace("@ASSETS@", ASSETS.as_posix()))


def import_files(paths, cancel, progress):
    added, failed = [], []
    with tempfile.TemporaryDirectory(prefix="piley2-load-") as directory:
        for i, path in enumerate(paths):
            checkpoint(cancel)
            progress(
                i,
                len(paths),
                tr("Adding file {number} of {total}", number=i + 1, total=len(paths)),
            )
            try:
                if path.suffix.casefold() == ".pdf":

                    def pdf_progress(number, count):
                        progress(
                            number,
                            count,
                            tr(
                                "Adding PDF page {number} of {total}",
                                number=number + 1,
                                total=count,
                            ),
                        )

                    added.extend(load_pdf(path, cancel, pdf_progress))
                else:
                    added.append(load_page(path, Path(directory), cancel))
            except Cancelled:
                raise
            except (OSError, ProcessingError, ValueError) as exc:
                failed.append(f"{path.name}\n{str(exc)[:240]}")
    checkpoint(cancel)
    return added, failed


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Piley2")
        self.setMinimumSize(900, 590)
        self.resize(1180, 798)
        self.setAcceptDrops(True)
        self.jobs = Jobs(self)
        self.jobs.thumbnailReady.connect(self.show_preview)
        self.jobs.progress.connect(self.progress)
        self.jobs.finished.connect(self.finished)
        self.busy = None
        self.on_success = None
        self.undo_stack, self.redo_stack = [], []
        self.originals = {}
        self.edited_thumbs = {}
        self.rendering = None
        self.last_slider = None
        self.saved_state = None
        self.last_pdf = None
        self.loading = False
        self.lang_codes = languages()
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self.request_preview)
        self.spin_delay = QTimer(self)
        self.spin_delay.setSingleShot(True)
        self.spin_delay.timeout.connect(self.show_spinner)

        outer, main = panel()
        self.setCentralWidget(outer)
        main.addWidget(self.header())
        main.addWidget(divider())
        body = QHBoxLayout()
        body.setSpacing(0)
        body.setContentsMargins(0, 0, 0, 0)
        body.addWidget(self.left_panel())
        body.addWidget(self.workspace(), 1)
        body.addWidget(self.controls())
        main.addLayout(body, 1)
        main.addWidget(divider())
        main.addWidget(self.footer())
        self.shortcuts()
        self.selection_changed()
        self.settings_changed()
        if not find_tool("magick"):
            self.status(tr("ImageMagick 7 is missing. You can still add PDFs."))

    def header(self):
        box, layout = panel("header")
        box.setFixedHeight(68)
        layout.setContentsMargins(20, 0, 20, 0)
        logo = label()
        logo.setPixmap(QIcon(str(ASSETS / "mark.png")).pixmap(44, 44))
        self.add = button(tr(" Add files"), "add", tr("Add files  (Ctrl+O)"), "outline")
        self.add.clicked.connect(self.browse)
        self.undo_button = button(symbol="undo", tip=tr("Undo page edit  (Ctrl+Z)"))
        self.redo_button = button(symbol="redo", tip=tr("Redo page edit  (Ctrl+Y)"))
        self.undo_button.clicked.connect(self.undo)
        self.redo_button.clicked.connect(self.redo)
        help_button = button(symbol="help", tip=tr("Help, about and licenses  (F1)"))
        help_button.clicked.connect(self.help)
        self.save = button(tr(" Export PDF"), "download", tr("Save as PDF  (Ctrl+S)"), "primary")
        self.save.clicked.connect(self.save_as)
        layout.addLayout(
            row(
                logo,
                label("Piley2", "brand"),
                11,
                divider(True),
                9,
                self.add,
                3,
                self.undo_button,
                self.redo_button,
                None,
                help_button,
                4,
                self.save,
                gap=9,
            )
        )
        return box

    def left_panel(self):
        box, layout = panel("side")
        box.setFixedWidth(244)
        layout.setContentsMargins(12, 14, 12, 14)
        self.count = label("0", "count", True)
        self.sort = button(symbol="sort", tip=tr("Sort or clear pages"))
        menu = QMenu(self.sort)
        menu.addAction(tr("Filename A to Z"), lambda: self.sort_pages(False))
        menu.addAction(tr("Filename Z to A"), lambda: self.sort_pages(True))
        menu.addAction(tr("Reverse order"), self.reverse)
        menu.addSeparator()
        menu.addAction(tr("Clear all pages"), self.clear)
        self.sort.setMenu(menu)
        layout.addLayout(row(1, label(tr("Pages"), "heading"), self.count, None, self.sort))
        layout.addSpacing(10)
        self.pages = PageList()
        self.pages.filesDropped.connect(self.add_paths)
        self.pages.currentRowChanged.connect(self.selection_changed)
        self.pages.model().rowsAboutToBeMoved.connect(self.before_move)
        self.pages.model().rowsMoved.connect(self.after_move)
        layout.addWidget(self.pages, 1)
        layout.addSpacing(8)
        self.hint = label(tr("Drag pages to reorder"), "small", True)
        layout.addWidget(self.hint)
        layout.addSpacing(12)
        layout.addWidget(divider())
        layout.addSpacing(12)
        self.up = button(symbol="up", tip=tr("Move up  (Ctrl+Up)"))
        self.down = button(symbol="down", tip=tr("Move down  (Ctrl+Down)"))
        self.up.clicked.connect(lambda: self.move_selected(-1))
        self.down.clicked.connect(lambda: self.move_selected(1))
        self.remove = button(tr(" Remove"), "trash", tr("Remove page  (Delete)"), "danger")
        self.remove.clicked.connect(self.remove_selected)
        layout.addLayout(row(self.up, self.down, None, self.remove, gap=4))
        return box

    def workspace(self):
        bg, layout = panel("center")
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        blank, blank_layout = panel()
        blank_layout.setContentsMargins(27, 24, 27, 24)
        self.drop_box, drop = panel("drop", 12)
        self.drop_box.setMaximumSize(515, 403)
        self.drop_box.setMinimumHeight(315)
        self.drop_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        illustration = label(centered=True)
        illustration.setPixmap(QIcon(str(ASSETS / "empty.svg")).pixmap(163, 123))
        drop.addStretch()
        drop.addWidget(illustration)
        drop.addSpacing(15)
        drop.addWidget(label(tr("Drop files here"), "emptyTitle", True))
        drop.addSpacing(8)
        subtitle = label(tr("Combine images and PDF pages in any order."), "muted", True)
        subtitle.setWordWrap(True)
        drop.addWidget(subtitle)
        drop.addSpacing(21)
        choose = button(tr(" Choose files"), "add", tr("Select one or more files"), "primary")
        choose.clicked.connect(self.browse)
        drop.addWidget(choose, 0, CENTER)
        drop.addSpacing(17)
        formats = label(tr("PDF, JPG, PNG, TIFF, WebP, HEIC and more"), "small", True)
        formats.setWordWrap(True)
        drop.addWidget(formats)
        drop.addStretch()
        centered = row(None, self.drop_box, None, gap=0)
        centered.setStretch(1, 100)
        blank_layout.addLayout(centered)
        self.stack.addWidget(blank)

        view, column = panel()
        top, top_layout = panel()
        top.setFixedHeight(52)
        top_layout.setContentsMargins(16, 5, 16, 0)
        self.prev = button(symbol="left", tip=tr("Previous page"))
        self.next = button(symbol="right", tip=tr("Next page"))
        self.prev.clicked.connect(lambda: self.pages.setCurrentRow(self.pages.currentRow() - 1))
        self.next.clicked.connect(lambda: self.pages.setCurrentRow(self.pages.currentRow() + 1))
        self.position = label("", "", True)
        self.position.setMinimumWidth(75)
        self.zoom_value = label("100%", "", True)
        self.zoom_value.setMinimumWidth(46)
        minus = button(symbol="minus", tip=tr("Zoom out"))
        plus = button(symbol="add", tip=tr("Zoom in"))
        fit = button(symbol="fit", tip=tr("Fit page  (Ctrl+0)"))
        top_layout.addLayout(
            row(
                self.prev,
                self.position,
                self.next,
                None,
                minus,
                self.zoom_value,
                plus,
                divider(True),
                fit,
                gap=3,
            )
        )
        column.addWidget(top)
        self.canvas = Canvas()
        self.canvas.zoomChanged.connect(lambda value: self.zoom_value.setText(f"{value:.0%}"))
        plus.clicked.connect(lambda: self.canvas.set_zoom(self.canvas.zoom * 1.25))
        minus.clicked.connect(lambda: self.canvas.set_zoom(self.canvas.zoom / 1.25))
        fit.clicked.connect(lambda: self.canvas.set_zoom(1))
        self.preview_spinner = Spinner(self.canvas, 68)
        self.preview_spinner.hide()
        column.addWidget(self.canvas, 1)
        self.measure = label("", "small", True)
        self.measure.setFixedHeight(38)
        column.addWidget(self.measure)
        self.stack.addWidget(view)
        return bg

    def controls(self):
        scroll = QScrollArea()
        scroll.setFixedWidth(306 if i18n.language() == "de" else 286)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box, layout = panel("controls")
        layout.setContentsMargins(20, 17, 20, 18)
        scroll.setWidget(box)
        self.reset = button(tr(" Reset"), "reset", tr("Reset selected page"), "link", TEAL)
        self.reset.clicked.connect(self.reset_page)
        layout.addLayout(row(label(tr("Edit page"), "heading"), None, self.reset))
        layout.addSpacing(14)
        self.edit_box, edit = panel()
        self.edit_box.setMinimumWidth(210)
        self.ccw = button(symbol="ccw", tip=tr("Rotate left  (Ctrl+Shift+R)"), kind="outline")
        self.cw = button(symbol="cw", tip=tr("Rotate right  (Ctrl+R)"), kind="outline")
        self.ccw.setFixedSize(38, 34)
        self.cw.setFixedSize(38, 34)
        self.ccw.clicked.connect(lambda: self.rotate(-90))
        self.cw.clicked.connect(lambda: self.rotate(90))
        self.angle = label("0°", "", True)
        self.angle.setFixedWidth(44)
        edit.addLayout(row(label(tr("Rotation")), None, self.ccw, self.angle, self.cw, gap=3))
        self.tones, tones = panel()
        self.sliders = {}
        for title, symbol in [("Brightness", "sun"), ("Contrast", "contrast")]:
            key = title.lower()
            tones.addSpacing(12)
            marker = label()
            marker.setPixmap(icon(symbol).pixmap(17, 17))
            value = label("0", "number", True)
            tones.addLayout(row(marker, label(tr(title)), None, value))
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setAccessibleName(tr(title))
            slider.setRange(-100, 100 if key == "brightness" else 99)
            slider.setFixedHeight(25)
            slider.valueChanged.connect(lambda v, k=key: self.adjust(k, v))
            slider.sliderReleased.connect(self.finish_slider)
            self.sliders[key] = (slider, value)
            tones.addWidget(slider)
        edit.addWidget(self.tones)
        self.pdf_details, details = panel()
        details.addSpacing(14)
        info, content = panel("pdfInfo", 12, 6)
        self.source_label = label("", "accent")
        content.addWidget(self.source_label)
        self.source_size = label("", "small")
        self.source_size.setWordWrap(True)
        content.addWidget(self.source_size)
        details.addWidget(info)
        edit.addWidget(self.pdf_details)
        layout.addWidget(self.edit_box)
        layout.addSpacing(16)
        layout.addWidget(divider())
        layout.addSpacing(16)
        self.paper_badge = label("A4", "count")
        layout.addLayout(row(label(tr("PDF settings"), "heading"), None, self.paper_badge))
        self.keep_box, keep = panel()
        keep.addSpacing(10)
        self.keep_pdf = Switch(tr("Keep PDF page sizes"))
        self.keep_pdf.setToolTip(
            tr("Use each imported PDF page's original size. Images still use A4.")
        )
        keep.addWidget(self.keep_pdf)
        layout.addWidget(self.keep_box)
        layout.addSpacing(13)
        self.orient = combo("A4 orientation", ["Portrait", "Landscape", "Auto"])
        self.orient.setMinimumWidth(125)
        self.orient.setToolTip(tr("Auto chooses portrait or landscape for each A4 page."))
        layout.addLayout(row(label(tr("Orientation")), None, self.orient))
        layout.addSpacing(12)
        self.fit = button(
            tr("Fit"), kind="segment", tip=tr("Show the whole page, preserving proportions")
        )
        self.fill = button(tr("Fill"), kind="segment", tip=tr("Fill the page and crop the edges"))
        group = QButtonGroup(self)
        for b in (self.fit, self.fill):
            b.setCheckable(True)
            b.setMinimumWidth(60)
            group.addButton(b)
        self.fit.setChecked(True)
        layout.addLayout(row(label(tr("Scaling")), None, self.fit, self.fill, gap=5))
        self.fit_hint = label("", "small")
        self.fit_hint.setWordWrap(True)
        layout.addSpacing(6)
        layout.addWidget(self.fit_hint)
        layout.addSpacing(14)
        self.compress = Switch(tr("Compress images"))
        self.compress.setToolTip(
            tr("Limit resolution and use the smaller encoding for image files only.")
        )
        layout.addWidget(self.compress)
        self.quality = combo("Compression preset", [])
        for name, (dpi, quality) in PRESETS.items():
            self.quality.addItem(f"{tr(name)}  ·  {dpi} dpi  ·  {quality}%", name)
        self.quality.setCurrentIndex(1)
        layout.addSpacing(5)
        layout.addWidget(self.quality)
        self.lossless = label(tr("Full resolution, lossless encoding"), "small")
        layout.addWidget(self.lossless)
        layout.addSpacing(15)
        layout.addWidget(divider())
        layout.addSpacing(15)
        self.text_heading = label(tr("Text recognition"), "heading")
        layout.addWidget(self.text_heading)
        layout.addSpacing(10)
        self.pdf_note = label(
            tr(
                "PDF pages keep their existing text and graphics. Compression and OCR apply only to images."
            ),
            "small",
        )
        self.pdf_note.setWordWrap(True)
        layout.addWidget(self.pdf_note)
        self.ocr_switch = Switch(tr("Searchable PDF"))
        self.ocr_switch.setToolTip(
            tr("Add searchable text to images. Imported PDFs keep their existing text.")
        )
        layout.addWidget(self.ocr_switch)
        layout.addSpacing(9)
        self.language = combo("OCR language", [])
        names = {
            "eng": "English",
            "deu": "German",
            "fra": "French",
            "ita": "Italian",
            "spa": "Spanish",
            "por": "Portuguese",
            "nld": "Dutch",
            "pol": "Polish",
        }
        for code in sorted(self.lang_codes, key=lambda x: (x != "eng", x)):
            self.language.addItem(tr(names[code]) if code in names else code, code)
        if {"deu", "eng"}.issubset(self.lang_codes):
            self.language.addItem(tr("English + German"), "eng+deu")
        if self.lang_codes:
            preferred = "deu" if i18n.language() == "de" else "eng"
            self.language.setCurrentIndex(max(0, self.language.findData(preferred)))
            self.ocr_switch.setChecked(True)
        else:
            self.language.addItem(tr("OCR unavailable"))
            self.language.setDisabled(True)
            self.ocr_switch.setDisabled(True)
            self.ocr_switch.setToolTip(
                tr("Install Tesseract with language data to enable text recognition.")
            )
        layout.addWidget(self.language)
        layout.addSpacing(9)
        self.read = button(
            tr(" Read page text"),
            "ocr",
            tr("Recognize and copy the selected page's text"),
            "outline",
        )
        self.read.clicked.connect(self.ocr_selected)
        layout.addWidget(self.read)
        layout.addStretch()
        self.keep_pdf.toggled.connect(self.settings_changed)
        self.orient.currentIndexChanged.connect(self.settings_changed)
        self.fill.toggled.connect(self.settings_changed)
        self.compress.toggled.connect(self.settings_changed)
        self.ocr_switch.toggled.connect(self.settings_changed)
        self.quality.currentIndexChanged.connect(self.settings_changed)
        self.language.currentIndexChanged.connect(self.settings_changed)
        return scroll

    def footer(self):
        box, layout = panel("status")
        box.setFixedHeight(38)
        layout.setContentsMargins(20, 0, 20, 0)
        self.message = label(tr("Ready"), "small")
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.message.setMinimumWidth(340)
        self.open_file = button(tr(" Open PDF"), "open", tr("Open the saved PDF"), "link", TEAL)
        self.open_file.clicked.connect(self.open_saved)
        self.open_file.hide()
        lock = label()
        lock.setPixmap(icon("lock", "#71878B").pixmap(14, 14))
        line = row(
            self.message, self.open_file, None, lock, label(tr("Processed on this device"), "small")
        )
        line.setStretch(0, 1)
        layout.addLayout(line)
        return box

    def shortcuts(self):
        actions = {
            "Ctrl+O": self.browse,
            "Ctrl+S": self.save_as,
            "Ctrl+Z": self.undo,
            "Ctrl+Y": self.redo,
            "Ctrl+Shift+Z": self.redo,
            "Delete": self.remove_selected,
            "Ctrl+R": lambda: self.rotate(90),
            "Ctrl+Shift+R": lambda: self.rotate(-90),
            "Ctrl+Up": lambda: self.move_selected(-1),
            "Ctrl+Down": lambda: self.move_selected(1),
            "Ctrl+0": lambda: self.canvas.set_zoom(1),
            "F1": self.help,
        }
        for key, action in actions.items():
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(action)

    def status(self, text, open_saved=False):
        self.message.setText(text)
        self.message.setToolTip(text)
        self.open_file.setVisible(open_saved)

    def options(self):
        return Options(
            self.orient.currentData(),
            self.fill.isChecked(),
            self.quality.currentData() if self.compress.isChecked() else None,
            self.language.currentData() if self.ocr_switch.isChecked() else None,
            self.keep_pdf.isChecked(),
        )

    def current(self) -> Page | None:
        item = self.pages.currentItem()
        return item.data(ROLE) if item else None

    def sequence(self):
        return tuple(self.pages.item(i).data(ROLE) for i in range(self.pages.count()))

    def snapshot(self):
        return self.sequence(), self.pages.currentRow()

    def state(self):
        return self.sequence(), self.options()

    def remember(self):
        self.last_slider = None
        self.undo_stack.append(self.snapshot())
        self.undo_stack = self.undo_stack[-45:]
        self.redo_stack.clear()
        retained = {page for pages, _ in self.undo_stack for page in pages}
        ids = {page.uid for page in retained}
        self.originals = {uid: thumb for uid, thumb in self.originals.items() if uid in ids}
        self.edited_thumbs = {p: thumb for p, thumb in self.edited_thumbs.items() if p in retained}
        self.status(tr("Ready"))

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self.snapshot())
            self.rebuild(*self.undo_stack.pop())
            self.status(tr("Undone"))

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.snapshot())
            self.rebuild(*self.redo_stack.pop())
            self.status(tr("Redone"))

    def add_item(self, page):
        item = QListWidgetItem()
        item.setData(ROLE, page)
        item.setData(ROLE + 1, self.edited_thumbs.get(page, self.originals[page.uid]))
        item.setData(ROLE + 2, page.rotation if page in self.edited_thumbs else 0)
        detail = " • " + page.source_page if page.is_pdf else ""
        item.setData(Qt.ItemDataRole.AccessibleTextRole, page.path.name + detail)
        item.setToolTip(str(page.path) + detail)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
        self.pages.addItem(item)

    def rebuild(self, sequence, index):
        self.loading = True
        self.pages.clear()
        for page in sequence:
            self.add_item(page)
        self.pages.setCurrentRow(min(index, len(sequence) - 1))
        self.loading = False
        self.selection_changed()

    def refresh_actions(self):
        count, i = self.pages.count(), self.pages.currentRow()
        self.count.setText(str(count))
        self.hint.setVisible(count > 1)
        self.position.setText(tr("{number} of {total}", number=i + 1, total=count))
        self.sort.setEnabled(bool(count))
        self.stack.setCurrentIndex(int(i >= 0))
        for button_ in (self.up, self.prev):
            button_.setEnabled(i > 0)
        for button_ in (self.down, self.next):
            button_.setEnabled(0 <= i < count - 1)
        self.save.setEnabled(bool(count))
        self.edit_box.setEnabled(i >= 0)
        self.remove.setEnabled(i >= 0)
        self.undo_button.setEnabled(bool(self.undo_stack))
        self.redo_button.setEnabled(bool(self.redo_stack))
        page = self.current()
        self.reset.setEnabled(bool(page and (page.brightness or page.contrast or page.rotation)))
        state = self.state()
        self.keep_box.setVisible(any(p.is_pdf for p in state[0]))
        self.update_page_controls(page)
        if page:
            pw, ph = state[1].paper(page)
            self.measure.setText(f"{self.paper_badge.text()}    ·    {millimeters(pw, ph)}")
        self.setWindowTitle(
            "Piley2" + (tr("  •  Unsaved changes") if count and state != self.saved_state else "")
        )

    def update_page_controls(self, page):
        pdf = bool(page and page.is_pdf)
        original = pdf and self.keep_pdf.isChecked()
        self.pdf_details.setVisible(pdf)
        self.tones.setVisible(not pdf)
        self.tones.setEnabled(not pdf)
        if pdf:
            self.source_label.setText(page.source_page)
            self.source_label.setToolTip(str(page.path))
            self.source_size.setText(
                tr("Source size") + "    ·    " + millimeters(page.width, page.height)
            )
        self.paper_badge.setText(tr("Original") if original else "A4")
        for control in (self.orient, self.fit, self.fill):
            control.setEnabled(not original)
        if original:
            hint = tr("PDF pages retain their original size.")
        elif self.fill.isChecked():
            hint = tr("Edges may be cropped.")
        else:
            hint = tr("Entire page, no cropping.")
        self.fit_hint.setText(hint)
        self.compress.setVisible(not pdf)
        self.quality.setVisible(not pdf and self.compress.isChecked())
        self.lossless.setVisible(not pdf and not self.compress.isChecked())
        self.text_heading.setText(tr("PDF text") if pdf else tr("Text recognition"))
        self.pdf_note.setVisible(pdf)
        self.ocr_switch.setVisible(not pdf)
        self.language.setVisible(not pdf)
        self.read.setEnabled(bool(page) and (pdf or bool(self.lang_codes)))
        self.read.setText(tr(" View PDF text") if pdf else tr(" Read page text"))
        self.read.setAccessibleName(self.read.text().strip())
        self.read.setToolTip(
            tr("View and copy this page's existing text")
            if pdf
            else tr("Recognize and copy the selected page's text")
        )

    def selection_changed(self, *_):
        if self.loading:
            return
        self.last_slider = None
        page = self.current()
        self.delay.stop()
        self.spin_delay.stop()
        self.preview_spinner.hide()
        self.jobs.invalidate()
        self.rendering = None
        self.canvas.page = page
        self.canvas.image = QImage()
        self.canvas.offset.setX(0)
        self.canvas.offset.setY(0)
        self.canvas.update()
        self.update_values()
        self.refresh_actions()
        if page:
            self.request_preview()

    def update_values(self):
        page = self.current()
        self.angle.setText(f"{page.rotation if page else 0}°")
        for key, (slider, value) in self.sliders.items():
            v = getattr(page, key) if page else 0
            slider.blockSignals(True)
            slider.setValue(v)
            slider.blockSignals(False)
            value.setText(f"{v:+}" if v else "0")

    def settings_changed(self, *_):
        self.canvas.options = self.options()
        self.canvas.update()
        self.refresh_actions()

    def edit(self, page, *, slider=False):
        self.pages.currentItem().setData(ROLE, page)
        self.canvas.page = page
        self.update_values()
        self.refresh_actions()
        if slider:
            # Keep rendering while dragging. Coalesce intermediate values without
            # cancelling the active frame on every mouse-move event.
            if self.rendering is None and not self.delay.isActive():
                self.delay.start(38)
        else:
            self.jobs.invalidate()
            self.rendering = None
            self.request_preview()
        self.canvas.update()

    def rotate(self, delta):
        if page := self.current():
            self.remember()
            self.canvas.image = QImage()
            self.edit(replace(page, rotation=(page.rotation + delta) % 360))

    def reset_page(self):
        if page := self.current():
            self.remember()
            self.canvas.image = QImage()
            self.edit(replace(page, rotation=0, brightness=0, contrast=0))

    def adjust(self, key, value):
        page = self.current()
        if not page or page.is_pdf or value == getattr(page, key):
            return
        now = time.monotonic()
        if not self.last_slider or self.last_slider[0] != key or now - self.last_slider[1] > 0.75:
            self.remember()
        self.last_slider = (key, now)
        self.edit(replace(page, **{key: value}), slider=True)

    def finish_slider(self):
        self.last_slider = None
        if self.delay.isActive():
            self.request_preview()

    def before_move(self, *_):
        if not self.loading:
            self.remember()

    def after_move(self, *_):
        if not self.loading:
            self.refresh_actions()

    def move_selected(self, delta):
        i = self.pages.currentRow()
        j = i + delta
        if i >= 0 and 0 <= j < self.pages.count():
            self.pages.model().moveRow(
                self.pages.rootIndex(), i, self.pages.rootIndex(), j + (delta > 0)
            )
            self.pages.setCurrentRow(j)

    def sort_pages(self, reverse):
        def natural_name(page):
            return [
                int(s) if s.isdigit() else s.casefold() for s in re.split(r"(\d+)", page.path.name)
            ]

        self.reorder(sorted(self.sequence(), key=natural_name, reverse=reverse))

    def reverse(self):
        self.reorder(self.sequence()[::-1])

    def reorder(self, order):
        if tuple(order) != self.sequence() and self.current():
            self.remember()
            self.rebuild(order, order.index(self.current()))

    def remove_selected(self):
        if self.current():
            self.remember()
            self.pages.takeItem(self.pages.currentRow())
            self.selection_changed()

    def clear(self):
        if self.pages.count():
            self.remember()
            self.rebuild([], -1)
            self.status(tr("All pages removed. Press Ctrl+Z to undo."))

    def show_spinner(self):
        spinner = self.preview_spinner
        spinner.move(
            (self.canvas.width() - spinner.width()) // 2,
            (self.canvas.height() - spinner.height()) // 2,
        )
        spinner.show()

    def request_preview(self):
        self.delay.stop()
        if page := self.current():
            self.rendering = page
            self.spin_delay.start(220)
            self.jobs.request_preview(page)

    @Slot(int, object, object)
    def show_preview(self, serial, data, error):
        if serial != self.jobs.serial or not self.current():
            return
        rendered, self.rendering = self.rendering, None
        self.spin_delay.stop()
        self.preview_spinner.hide()
        if error is not None:
            self.status(tr("Preview failed. {error}", error=error))
            return
        image = QImage.fromData(data, "PPM")
        if image.isNull():
            self.status(tr("Could not decode the preview."))
            return
        self.canvas.image = image
        self.canvas.update()
        if self.current() != rendered:
            self.request_preview()
            return
        item = self.pages.currentItem()
        thumb = image.scaled(
            164, 164, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        pixmap = QPixmap.fromImage(thumb)
        if rendered.brightness or rendered.contrast:
            self.edited_thumbs[rendered] = pixmap
        item.setData(ROLE + 1, pixmap)
        item.setData(ROLE + 2, self.current().rotation)

    def browse(self):
        mask = " ".join("*" + ext for ext in (*CODERS, ".pdf"))
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            tr("Add files"),
            "",
            tr("Images and PDFs ({mask});;PDF files (*.pdf);;All files (*)", mask=mask),
        )
        if paths:
            self.add_paths([Path(p) for p in paths])

    def dragEnterEvent(self, event):
        if not self.busy and dropped_files(event):
            self.set_drop(True)
            accept_files(event)

    def dragLeaveEvent(self, event):
        self.set_drop(False)
        event.accept()

    def set_drop(self, active):
        self.drop_box.setProperty("active", active)
        self.drop_box.style().unpolish(self.drop_box)
        self.drop_box.style().polish(self.drop_box)
        self.drop_box.update()

    def dropEvent(self, event):
        self.set_drop(False)
        if not self.busy and (files := dropped_files(event)):
            accept_files(event)
            self.add_paths(files)

    def add_paths(self, paths):
        self.set_drop(False)
        if paths and not self.busy:
            self.start(tr("Adding files"), lambda c, p: import_files(paths, c, p), self.imported)

    def imported(self, result):
        added, errors = result
        if added:
            self.remember()
            first = self.pages.count()
            for page, data in added:
                self.originals[page.uid] = QPixmap.fromImage(QImage.fromData(data, "PPM"))
                self.add_item(page)
            self.pages.setCurrentRow(first)
            self.refresh_actions()
            size = sum({p.path: p.stamp[0] for p in self.sequence()}.values())
            count = self.pages.count()
            if count == 1:
                self.status(tr("1 page   ·   {size} of source files", size=format_bytes(size)))
            else:
                self.status(
                    tr(
                        "{count} pages   ·   {size} of source files",
                        count=count,
                        size=format_bytes(size),
                    )
                )
        if errors:
            text = "\n\n".join(errors[:4])
            if len(errors) > 4:
                text += "\n\n" + tr("And {count} more.", count=len(errors) - 4)
            self.alert(tr("Some files could not be added"), text)

    def save_as(self):
        if self.busy or not self.pages.count():
            return
        sources = self.sequence()
        first = sources[0].path
        default = self.last_pdf or first.with_suffix(".pdf")
        inputs = {path.resolve() for path in {p.path for p in sources}}
        if default.resolve() in inputs:
            default = first.with_name(first.stem + tr("-combined.pdf"))
            suffix = 2
            while default.resolve() in inputs:
                default = first.with_name(first.stem + tr("-combined-{number}.pdf", number=suffix))
                suffix += 1
        name, _ = QFileDialog.getSaveFileName(
            self, tr("Export PDF"), str(default), tr("PDF document (*.pdf)")
        )
        if not name:
            return
        target = Path(name)
        if target.suffix.lower() != ".pdf":
            target = Path(name + ".pdf")
            if (
                target.exists()
                and QMessageBox.question(
                    self,
                    tr("Replace PDF?"),
                    tr("{name} already exists. Replace it?", name=target.name),
                )
                != QMessageBox.StandardButton.Yes
            ):
                return
        self.export_to(target)

    def export_to(self, target):
        state = self.state()

        def exported(size):
            self.saved_state = state
            self.last_pdf = target
            self.refresh_actions()
            self.status(
                tr("Saved {name}   ·   {size}", name=target.name, size=format_bytes(size)), True
            )

        self.start(tr("Exporting PDF"), lambda c, p: export_pdf(*state, target, c, p), exported)

    def open_saved(self):
        if self.last_pdf and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_pdf))):
            self.alert(tr("Could not open PDF"), str(self.last_pdf))

    def ocr_selected(self):
        page = self.current()
        options = self.options()
        language = self.language.currentData()
        if page and page.is_pdf:
            self.start(tr("Reading PDF text"), lambda c, p: pdf_text(page, c), self.show_text)
        elif page and language:
            self.start(
                tr("Reading page text"),
                lambda c, p: read_text(page, options, language, c),
                self.show_text,
            )

    def show_text(self, text):
        dialog = QDialog(self)
        page = self.current()
        pdf = bool(page and page.is_pdf)
        dialog.setWindowTitle(tr("PDF text") if pdf else tr("Recognized text"))
        dialog.resize(565, 440)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(13)
        layout.addWidget(
            label(
                tr("Page {number}", number=self.pages.currentRow() + 1)
                + "  ·  "
                + (page.source_page if pdf else self.language.currentText()),
                "section",
            )
        )
        edit = QPlainTextEdit()
        edit.setPlainText(text)
        edit.setReadOnly(True)
        edit.setPlaceholderText(
            tr("No extractable text on this PDF page. Scanned PDFs are kept as supplied.")
            if pdf
            else tr("No printed text detected. Check the language, orientation and contrast.")
        )
        layout.addWidget(edit)
        copy = button(tr(" Copy all"), "copy", kind="outline")
        copy.setEnabled(bool(text))
        copy.clicked.connect(lambda: QApplication.clipboard().setText(text))
        copy.clicked.connect(lambda: copy.setText(tr(" Copied")))
        close = button(tr("Done"), kind="primary")
        close.clicked.connect(dialog.accept)
        layout.addLayout(row(copy, None, close))
        dialog.exec()

    def start(self, title, function, on_success):
        if self.busy:
            return
        self.on_success = on_success
        cancel = self.jobs.start(function)
        self.busy = BusyDialog(self, title, cancel)
        self.busy.show()

    @Slot(int, int, str)
    def progress(self, step, total, message):
        if self.busy:
            self.busy.progress(step, total, message)

    @Slot(object, object)
    def finished(self, result, error):
        if not self.busy:
            return
        self.busy.accept()
        self.busy.deleteLater()
        self.busy = None
        callback, self.on_success = self.on_success, None
        if isinstance(error, Cancelled):
            self.status(tr("Operation cancelled"))
        elif error is not None:
            self.status(tr("Operation failed"))
            self.alert(tr("Could not complete the operation"), str(error))
        else:
            callback(result)

    def alert(self, title, text):
        dialog = QMessageBox(QMessageBox.Icon.Warning, title, "", parent=self)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(text)
        dialog.exec()

    def help(self):
        from .about import About

        About(self).exec()

    def closeEvent(self, event):
        if self.busy:
            self.busy.reject()
            event.ignore()
            return
        if self.pages.count() and self.state() != self.saved_state:
            choice = QMessageBox.question(
                self,
                tr("Close Piley2?"),
                tr("Close without exporting these changes? Your original files will be kept."),
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if choice != QMessageBox.StandardButton.Discard:
                event.ignore()
                return
        self.delay.stop()
        self.spin_delay.stop()
        self.jobs.shutdown()
        event.accept()
