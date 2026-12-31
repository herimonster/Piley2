# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Desktop entry point, also used by the portable Windows launcher."""

import os
import sys
import traceback
from pathlib import Path


def main():
    from piley2 import startup

    self_test = sys.argv[1:] == ["--self-test"]
    portable = os.name == "nt" and (Path(__file__).parent / "portable.flag").is_file()
    runtime = Path(sys.executable).resolve().parent
    if self_test:
        print(startup.runtime_summary(), flush=True)
    try:
        if portable:
            startup.configure(runtime)
        from piley2.window import Window, setup_app
        from PySide6.QtCore import QTimer, qVersion
        from PySide6.QtWidgets import QApplication
    except (ImportError, OSError) as exc:
        if not portable:
            raise
        raise RuntimeError(startup.startup_failure(runtime, exc)) from exc

    wine_compat = startup.prepare_qt(QApplication)
    if self_test:
        print(f"Qt {qVersion()} loaded.", flush=True)
        if wine_compat:
            print(
                "Wine compatibility enabled. Skipping Windows theme colors and fonts.", flush=True
            )
        print("Initializing Qt platform...", flush=True)
    app = QApplication([sys.argv[0]])
    if self_test:
        print(f"Qt platform: {app.platformName()}", flush=True)
    setup_app(app)
    if self_test:
        from piley2.selftest import check

        return check(app)
    window = Window()
    screen = app.primaryScreen().availableGeometry()
    window.resize(min(1180, screen.width() - 24), min(798, screen.height() - 60))
    if screen.width() < 980 or screen.height() < 700:
        window.showMaximized()
    else:
        window.show()
    if sys.argv[1:]:
        QTimer.singleShot(0, lambda: window.add_paths([Path(p) for p in sys.argv[1:]]))
    return app.exec()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        if os.name == "nt" and sys.stderr is None:
            import ctypes

            from piley2.i18n import tr

            ctypes.windll.user32.MessageBoxW(
                None, traceback.format_exc()[-2000:], tr("Piley2 could not start"), 0x10
            )
            sys.exit(1)
        raise
