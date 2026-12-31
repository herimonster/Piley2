# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""A serial queue for previews and a separate queue for modal jobs."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Event

from PySide6.QtCore import QObject, Signal

from .engine import Cancelled, Page, Preview


class Jobs(QObject):
    thumbnailReady = Signal(int, object, object)
    progress = Signal(int, int, str)
    finished = Signal(object, object)

    def __init__(self, parent):
        super().__init__(parent)
        self.preview = Preview()
        self.fast = ThreadPoolExecutor(max_workers=1, thread_name_prefix="Preview")
        self.slow = ThreadPoolExecutor(max_workers=1, thread_name_prefix="Batch")
        self.stop_preview = Event()
        self.stop_job = Event()
        self.serial = 0

    def invalidate(self):
        self.serial += 1
        self.stop_preview.set()

    def request_preview(self, page: Page):
        self.invalidate()
        self.stop_preview = Event()
        self.fast.submit(self._preview, self.serial, page, self.stop_preview)

    def _preview(self, serial, page, cancel):
        try:
            image = self.preview.render(page, cancel)
            if not cancel.is_set():
                self.thumbnailReady.emit(serial, image, None)
        except Cancelled:
            pass
        except Exception as exc:  # noqa: BLE001 - send all worker failures to the UI
            if not cancel.is_set():
                self.thumbnailReady.emit(serial, None, exc)

    def start(self, function) -> Event:
        self.stop_job = Event()
        self.slow.submit(self._work, function, self.stop_job)
        return self.stop_job

    def _work(self, function, cancel):
        try:
            result = function(cancel, self.progress.emit)
        except Exception as exc:  # noqa: BLE001 - send all worker failures to the UI
            self.finished.emit(None, exc)
        else:
            self.finished.emit(result, None)

    def shutdown(self):
        self.invalidate()
        self.stop_job.set()
        self.fast.shutdown(wait=True, cancel_futures=True)
        self.slow.shutdown(wait=True, cancel_futures=True)
        self.preview.close()
