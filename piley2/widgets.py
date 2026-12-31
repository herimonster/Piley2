# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Small reusable Qt widgets for the page strip, canvas and progress dialog."""

from __future__ import annotations

from pathlib import Path
from threading import Event

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QImage,
    QMovie,
    QPainter,
    QPen,
    QPixmap,
    QTransform,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QProgressBar,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from .engine import ASSETS, Options, Page
from .i18n import tr

INK = "#1F303A"
TEAL = "#087B71"
MUTED = "#63747F"
CENTER = Qt.AlignmentFlag.AlignCenter
LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
ROLE = Qt.ItemDataRole.UserRole
ICONS = {
    "add": "M12 5v14M5 12h14",
    "minus": "M5 12h14",
    "undo": "M9 5 4 10l5 5M4 10h10a6 6 0 0 1 6 6v2",
    "redo": "M15 5l5 5-5 5M20 10H10a6 6 0 0 0-6 6v2",
    "download": "M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4",
    "up": "M6 14l6-6 6 6",
    "down": "M6 10l6 6 6-6",
    "left": "m14 6-6 6 6 6",
    "right": "m10 6 6 6-6 6",
    "ccw": "M3 4v6h6M3.3 10a9 9 0 1 1 2.2 8",
    "cw": "M21 4v6h-6M20.7 10a9 9 0 1 0-2.2 8",
    "trash": "M4 6h16M9 6V3h6v3m-9 0 1 14h10l1-14m-8 4v6m4-6v6",
    "sort": "M4 6h11M4 12h8M4 18h5m8-9v11m-4-4 4 4 4-4",
    "fit": "M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5M9 8h6v8H9Z",
    "ocr": "M3 8V4h4m10 0h4v4m0 8v4h-4M7 20H3v-4M8 10V8h8v2m-4-2v8m-2 0h4",
    "help": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M9 9a3 3 0 1 1 4.2 2.8c-1 .4-1.2 1-1.2 2.2m0 3v.2",
    "sun": "M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5",
    "contrast": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 3v18m3-16v14m3-12v10",
    "page": "M6 3h8l5 5v13H6V3Zm8 0v5h5",
    "check": "m4 12 5 5L20 6",
    "lock": "M7 10V7a5 5 0 0 1 10 0v3M5 10h14v11H5ZM12 14v3",
    "copy": "M9 9h11v12H9zM5 16H4V3h11v2",
    "open": "M14 4h6v6M20 4l-9 9m-1-8H4v15h15v-6",
    "reset": "M4 4v6h6M4 10a8.5 8.5 0 1 1 1.8 8",
    "file": "M3 6h7l2 2h9v12H3Z",
}


def icon(name: str, color: str = "#465C66") -> QIcon:
    data = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path d="{ICONS[name]}" stroke="{color}" stroke-width="1.85" '
        'stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>'
    )
    img = QPixmap(72, 72)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    QSvgRenderer(data.encode()).render(painter)
    painter.end()
    return QIcon(img)


def button(text="", symbol=None, tip="", kind="quiet", color=None) -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(kind)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if symbol:
        b.setIcon(icon(symbol, color or ("#FFFFFF" if kind == "primary" else "#435864")))
        b.setIconSize(QSize(18, 18))
    b.setToolTip(tip)
    b.setAccessibleName(text or tip)
    if not text:
        b.setFixedSize(32, 32)
    return b


def label(text="", name="", centered=False) -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(name)
    if centered:
        widget.setAlignment(CENTER)
    return widget


def divider(vertical=False) -> QFrame:
    line = QFrame()
    line.setObjectName("line")
    if vertical:
        line.setFixedSize(1, 23)
    else:
        line.setFixedHeight(1)
    return line


def row(*items, gap=8) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setSpacing(gap)
    layout.setContentsMargins(0, 0, 0, 0)
    for it in items:
        if it is None:
            layout.addStretch(1)
        elif isinstance(it, int):
            layout.addSpacing(it)
        else:
            layout.addWidget(it)
    return layout


class Switch(QCheckBox):
    """Checkable switch with the regular Qt keyboard and accessibility behavior."""

    def __init__(self, text):
        super().__init__(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(28)
        self.setAccessibleName(text)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.48)
        p.setPen(QColor(INK))
        p.drawText(self.rect(), LEFT, self.text())
        p.setPen(Qt.PenStyle.NoPen)
        x = self.width() - 38
        p.setBrush(QColor(TEAL if self.isChecked() else "#B3C0C6"))
        p.drawRoundedRect(QRect(x, 4, 36, 20), 10, 10)
        p.setBrush(QColor("white"))
        p.drawEllipse(x + (19 if self.isChecked() else 3), 7, 14, 14)
        if self.hasFocus() and self.window().focusWidget() is self:
            p.setPen(QPen(QColor("#78B9AC"), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRect(x - 2, 2, 40, 24), 12, 12)


class PageDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(205, 86)

    def paint(self, painter, opt, index):
        page: Page = index.data(ROLE)
        if not page:
            return
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        p = painter
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        area = opt.rect.adjusted(1, 3, -1, -3)
        p.setPen(QPen(QColor("#6DBCAF"), 1.2) if selected else Qt.PenStyle.NoPen)
        p.setBrush(QColor("#E8F6F1" if selected else "#F2F6F7" if hover else "#FFFFFF"))
        p.drawRoundedRect(area, 9, 9)
        mid = area.center().y()
        x = area.x()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#9CAFB6"))
        for dx in (10, 14):
            for dy in (-5, 0, 5):
                p.drawEllipse(QPointF(x + dx, mid + dy), 1.15, 1.15)
        p.setBrush(QColor("#D1DFE0"))
        p.drawRoundedRect(x + 25, mid - 30, 45, 63, 2, 2)
        p.setBrush(QColor("white"))
        p.setPen(QPen(QColor("#D6E1E3")))
        p.drawRoundedRect(x + 24, mid - 31, 45, 63, 2, 2)
        thumb = index.data(ROLE + 1)
        if thumb is not None:
            angle = (page.rotation - (index.data(ROLE + 2) or 0)) % 360
            if angle:
                thumb = thumb.transformed(QTransform().rotate(angle))
            size = thumb.size().scaled(43, 61, Qt.AspectRatioMode.KeepAspectRatio)
            p.drawPixmap(
                QRect(
                    x + 25 + (43 - size.width()) // 2,
                    mid - 30 + (61 - size.height()) // 2,
                    size.width(),
                    size.height(),
                ),
                thumb,
            )
        font = QFont(opt.font)
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor(TEAL if selected else INK))
        p.drawText(
            QRect(x + 81, mid - 30, area.width() - 90, 19),
            LEFT,
            tr("Page {number}", number=index.row() + 1),
        )
        font.setWeight(QFont.Weight.Normal)
        font.setPixelSize(12)
        p.setFont(font)
        p.setPen(QColor(INK))
        name = p.fontMetrics().elidedText(
            page.path.name, Qt.TextElideMode.ElideMiddle, area.width() - 90
        )
        p.drawText(QRect(x + 81, mid - 9, area.width() - 90, 19), LEFT, name)
        p.setPen(QColor(MUTED))
        w, h = page.size
        if page.is_pdf:
            p.setPen(QColor(TEAL))
            detail = "PDF  ·  " + tr(
                "{number} of {total}", number=page.pdf_index + 1, total=page.pdf_total
            )
        else:
            detail = f"{w} × {h}"
        p.drawText(QRect(x + 81, mid + 11, area.width() - 90, 19), LEFT, detail)
        p.restore()


def dropped_files(event) -> list[Path]:
    return [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]


def accept_files(event):
    event.setDropAction(Qt.DropAction.CopyAction)
    event.accept()


class PageList(QListWidget):
    filesDropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setItemDelegate(PageDelegate(self))
        self.setMouseTracking(True)
        self.setAccessibleName(tr("Pages, drag to reorder"))
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        # File drops come from the OS. Internal moves use the model directly,
        # so dragging pages never serializes Python objects to the clipboard.
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.setAcceptDrops(True)
        self._pressed = None
        self._slot = None
        self._scroll = QTimer(self)
        self._scroll.setInterval(32)
        self._scroll.timeout.connect(self._scroll_at_edge)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setUniformItemSizes(True)

    def mousePressEvent(self, event):
        self._stop_drag()
        super().mousePressEvent(event)
        point = event.position().toPoint()
        index = self.indexAt(point)
        if self.count() > 1 and index.isValid() and event.button() == Qt.MouseButton.LeftButton:
            self._pressed = (point, index.row())

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.MouseButton.LeftButton) or self._pressed is None:
            return super().mouseMoveEvent(event)
        point = event.position().toPoint()
        if (
            self._slot is None
            and (point - self._pressed[0]).manhattanLength() < QApplication.startDragDistance()
        ):
            return
        self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        self._locate(point)
        self._scroll.start()
        event.accept()

    def _locate(self, point):
        self._point = point
        y = max(0, min(self.viewport().height() - 1, point.y()))
        idx = self.indexAt(QPoint(self.viewport().width() // 2, y))
        self._slot = (
            idx.row() + int(y > self.visualRect(idx).center().y())
            if idx.isValid()
            else self.count()
        )
        self.viewport().update()

    def _scroll_at_edge(self):
        bar = self.verticalScrollBar()
        y = self._point.y()
        step = -14 if y < 24 else 14 if y > self.viewport().height() - 24 else 0
        if step:
            bar.setValue(bar.value() + step)
            self._locate(self._point)

    def _stop_drag(self):
        self._scroll.stop()
        self._pressed = self._slot = None
        self.viewport().unsetCursor()
        self.viewport().update()

    def mouseReleaseEvent(self, event):
        if self._pressed is None or self._slot is None:
            self._stop_drag()
            return super().mouseReleaseEvent(event)
        origin = self._pressed[1]
        point = event.position().toPoint()
        self._locate(point)
        dest = self._slot
        self._stop_drag()
        valid_drop = (
            self.viewport().rect().adjusted(-10, -20, 10, 20).contains(point)
            and dest not in (origin, origin + 1)
            and origin < self.count()
        )
        if valid_drop and self.model().moveRow(self.rootIndex(), origin, self.rootIndex(), dest):
            self.setCurrentRow(dest - int(dest > origin))
            self.scrollToItem(self.currentItem())
        event.accept()

    def keyPressEvent(self, event):
        if self._pressed is not None and event.key() == Qt.Key.Key_Escape:
            self._stop_drag()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._slot is None or not self.count():
            return
        if self._slot < self.count():
            y = self.visualItemRect(self.item(self._slot)).top()
        else:
            y = self.visualItemRect(self.item(self.count() - 1)).bottom()
        y = min(self.viewport().height() - 2, max(2, y))
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(TEAL), 2))
        p.drawLine(4, y, self.viewport().width() - 4, y)
        p.setBrush(QColor(TEAL))
        p.drawEllipse(QPoint(4, y), 2, 2)

    def dragEnterEvent(self, event):
        if dropped_files(event):
            accept_files(event)
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if dropped_files(event):
            accept_files(event)
        else:
            event.ignore()

    def dropEvent(self, event):
        files = dropped_files(event)
        if files:
            accept_files(event)
            self.filesDropped.emit(files)
        else:
            event.ignore()


class Canvas(QWidget):
    """WYSIWYG page geometry, with click-and-drag panning when zoomed."""

    zoomChanged = Signal(float)

    def __init__(self):
        super().__init__()
        self.page = None
        self.options = Options()
        self.image = QImage()
        self.zoom = 1.0
        self.offset = QPointF()
        self.anchor = None
        self.setMinimumSize(160, 180)

    def set_zoom(self, value):
        self.zoom = min(5.0, max(0.5, value))
        self.offset = QPointF()
        self.setCursor(
            Qt.CursorShape.OpenHandCursor if self.zoom > 1 else Qt.CursorShape.ArrowCursor
        )
        self.zoomChanged.emit(self.zoom)
        self.update()

    def wheelEvent(self, event):
        if event.angleDelta().y():
            self.set_zoom(self.zoom * (1.2 if event.angleDelta().y() > 0 else 1 / 1.2))
            event.accept()

    def mousePressEvent(self, event):
        if self.zoom > 1 and event.button() == Qt.MouseButton.LeftButton:
            self.anchor = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.anchor is not None:
            self.offset += event.position() - self.anchor
            self.anchor = event.position()
            self.update()

    def mouseReleaseEvent(self, event):
        self.anchor = None
        if self.zoom > 1:
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, event):
        self.set_zoom(1 if self.zoom != 1 else 2)

    def paintEvent(self, event):
        if self.page is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        pw, ph = self.options.paper(self.page)
        scale = min((self.width() - 52) / pw, (self.height() - 30) / ph) * self.zoom
        w, h = pw * scale, ph * scale
        dx = max(0.0, (w - self.width()) / 2 + 20)
        dy = max(0.0, (h - self.height()) / 2 + 20)
        self.offset.setX(max(-dx, min(dx, self.offset.x())))
        self.offset.setY(max(-dy, min(dy, self.offset.y())))
        paper = QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h).translated(
            self.offset
        )
        for radius in range(10, 0, -1):
            p.fillRect(
                paper.adjusted(-radius, 3 - radius, radius, 3 + radius),
                QColor(33, 54, 68, 2 if radius > 4 else 6),
            )
        p.fillRect(paper, QColor("white"))
        p.setClipRect(paper)
        if not self.image.isNull():
            if self.options.fill and not self.page.is_pdf:
                iw, ih = self.image.width(), self.image.height()
                ratio = max(w / iw, h / ih)
                rect = QRectF(0, 0, iw * ratio, ih * ratio)
                rect.moveCenter(paper.center())
            else:
                x, y, iw, ih = self.options.placement(self.page)
                rect = QRectF(
                    paper.left() + x * scale, paper.top() + y * scale, iw * scale, ih * scale
                )
            p.drawImage(rect, self.image)


class Spinner(QLabel):
    def __init__(self, parent, size=112):
        super().__init__(parent)
        self.setAlignment(CENTER)
        self.setFixedSize(size + 12, size + 12)
        self.setObjectName("spinner")
        self.animation = QMovie(str(ASSETS / "busy.gif"))
        if self.animation.isValid():
            self.animation.jumpToFrame(0)
            bounds = (
                self.animation.currentImage()
                .size()
                .scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio)
            )
            self.animation.setScaledSize(bounds)
            self.setMovie(self.animation)
            self.animation.finished.connect(self.animation.start)
        else:
            self.setText("…")

    def showEvent(self, event):
        self.animation.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self.animation.stop()
        super().hideEvent(event)


class BusyDialog(QDialog):
    def __init__(self, parent, title: str, cancel: Event):
        super().__init__(parent)
        self.cancel = cancel
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setFixedWidth(360)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(14)
        self.spinner = Spinner(self)
        layout.addWidget(self.spinner, 0, CENTER)
        self.status = label(title, "section", True)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        self.bar.setFixedHeight(5)
        layout.addWidget(self.bar)
        self.stop = button(tr("Cancel"), kind="outline")
        self.stop.clicked.connect(self.reject)
        layout.addWidget(self.stop, 0, CENTER)

    def progress(self, step: int, total: int, message: str):
        if not self.cancel.is_set():
            self.bar.setRange(0, total)
            self.bar.setValue(step)
            self.status.setText(message)

    def reject(self):
        self.cancel.set()
        self.status.setText(tr("Cancelling…"))
        self.stop.setDisabled(True)

    def closeEvent(self, event):
        self.reject()
        event.ignore()
