# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Install pinned vendor downloads into a private directory on the recipient's machine.

Uses only the Python standard library. Run by the launcher after it has verified
the initial interpreter. A native Python can also prepare an extracted folder.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ITEMS = json.loads((HERE / "components.json").read_text(encoding="utf-8"))
TOTAL = sum(item["bytes"] for item in ITEMS.values())
WHEELS = [name for name in ITEMS if name.endswith(".whl")]
SEED = "python16.zip"


def required_member(name):
    if (
        name.startswith(("pypdf/", "pypdfium2/", "pypdfium2_raw/", "pypdfium2_cfg/"))
        or ".dist-info/" in name
    ):
        return True
    if name.startswith(("PySide6/", "shiboken6/")) and name.endswith(".py"):
        return name.count("/") == 1 or "/support/" in name
    if (
        name.startswith("shiboken6/")
        and name.endswith((".dll", ".pyd"))
        and not name.endswith(("vcamp140.dll", "vccorlib140.dll", "vcomp140.dll"))
    ):
        return True
    if not name.startswith("PySide6/"):
        return False
    return name[8:] in {
        "QtCore.pyd",
        "QtGui.pyd",
        "QtWidgets.pyd",
        "QtSvg.pyd",
        "Qt6Core.dll",
        "Qt6Gui.dll",
        "Qt6Widgets.dll",
        "Qt6Svg.dll",
        "pyside6.abi3.dll",
        "vcruntime140.dll",
        "vcruntime140_1.dll",
        "msvcp140.dll",
        "msvcp140_1.dll",
        "msvcp140_2.dll",
        "msvcp140_codecvt_ids.dll",
        "concrt140.dll",
        "vcomp140.dll",
        "plugins/platforms/qwindows.dll",
        "plugins/platforms/qoffscreen.dll",
        "translations/qtbase_de.qm",
        "plugins/iconengines/qsvgicon.dll",
        "plugins/imageformats/qgif.dll",
        "plugins/imageformats/qico.dll",
        "plugins/imageformats/qjpeg.dll",
        "plugins/imageformats/qsvg.dll",
    }


def runtime(cache, destination):
    with zipfile.ZipFile(cache / "python16.zip") as archive:
        archive.extractall(destination)
    (destination / "python313._pth").write_text("python313.zip\n.\n..\n", encoding="ascii")
    for filename in WHEELS:
        with zipfile.ZipFile(cache / filename) as wheel:
            for name in wheel.namelist():
                if required_member(name):
                    wheel.extract(name, destination)


def verified(path: Path, item: dict) -> bool:
    if not path.is_file() or path.stat().st_size != item["bytes"]:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == item["sha256"]


def download(name: str, cache: Path, report, *, offline=False):
    """Fail closed for a size or digest mismatch. Never execute installers."""
    item = ITEMS[name]
    target = cache / name
    if target.exists() or offline:
        if not verified(target, item):
            raise ValueError(f"{name} (SHA-256)")
        report(item["bytes"])
        return
    request = urllib.request.Request(item["url"], headers={"User-Agent": "Piley2-Setup/1.2.1-rc.2"})
    tmp = target.with_suffix(target.suffix + ".part")
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=60) as response, tmp.open("xb") as out:
                if not response.url.startswith("https://"):
                    raise ValueError("HTTPS required")
                count = 0
                while data := response.read(256 * 1024):
                    count += len(data)
                    if count > item["bytes"]:
                        raise ValueError(name)
                    out.write(data)
                    report(count)
            if not verified(tmp, item):
                raise ValueError(f"{name} (SHA-256)")
            tmp.replace(target)
            return
        except OSError:
            if attempt:
                raise
            time.sleep(1)
        finally:
            tmp.unlink(missing_ok=True)


def extract(tool: Path, archive: Path, dest: Path, names: list[str], kind: str):
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            str(tool),
            "x",
            "-y",
            "-bso0",
            "-t" + kind,
            "-o" + str(dest),
            str(archive),
            *(name.replace("/", os.sep) for name in names),
        ],
        cwd=dest,
        check=True,
        stdout=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    for name in names:
        if not (dest / name).is_file():
            raise FileNotFoundError(name)


def build_runtime(cache, dst, seven=None):
    if seven is None:
        # The reduced extractor can read the 7z payload inside the vendor's
        # installer. The full extractor is needed for the NSIS archive.
        seven_dir = dst.parent / "seven"
        extract(
            cache / "7zr.exe",
            cache / "7z2607-x64.exe",
            seven_dir,
            ["7z.exe", "7z.dll", "License.txt"],
            "7z",
        )
        seven = seven_dir / "7z.exe"
    runtime(cache, dst)
    magick = dst / "tools/magick"
    tess = dst / "tools/tesseract"
    extract(seven, cache / "im.7z", magick, ITEMS["im.7z"]["files"], "7z")
    extract(seven, cache / "tess.exe", tess, ITEMS["tess.exe"]["files"], "nsis")
    shutil.copyfile(dst / "PySide6/vcomp140.dll", magick / "vcomp140.dll")
    for lang in ("eng", "deu"):
        name = f"{lang}.traineddata"
        shutil.copyfile(cache / name, tess / "tessdata" / name)
    shutil.copyfile(HERE / "qt-dependencies.json", dst / "qt-dependencies.json")
    for rel in [
        "python.exe",
        "pythonw.exe",
        "python313.zip",
        "LICENSE.txt",
        "PySide6/Qt6Core.dll",
        "PySide6/QtCore.pyd",
        "PySide6/plugins/platforms/qwindows.dll",
        "PySide6/translations/qtbase_de.qm",
        "shiboken6/Shiboken.pyd",
        "pypdf/__init__.py",
        "pypdf-6.21.4.dist-info/licenses/LICENSE",
        "pypdfium2/__init__.py",
        "pypdfium2_raw/pdfium.dll",
        "pypdfium2-5.16.1.dist-info/licenses/BUILD_LICENSES/pdfium.txt",
        "tools/tesseract/doc/LICENSE",
        "tools/magick/NOTICE.txt",
    ]:
        if not (dst / rel).is_file():
            raise FileNotFoundError(rel)
    if os.name == "nt":
        code = (
            "import os,sys,pathlib; p=pathlib.Path(sys.executable).parent;"
            "handles=[os.add_dll_directory(str(d)) for d in (p,p/'shiboken6',p/'PySide6')];"
            "import pypdf,pypdfium2;from PySide6 import QtCore,QtWidgets,QtGui,QtSvg"
        )
        for args in (
            [dst / "python.exe", "-I", "-B", "-c", code],
            [magick / "magick.exe", "-version"],
            [tess / "tesseract.exe", "--version"],
        ):
            subprocess.run(
                args,
                cwd=dst,
                check=True,
                stdout=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=60,
            )


def install(app: Path, stage: Path, status, *, offline=None, seven=None):
    """Build outside the active runtime. Commit a complete directory in one rename."""
    destination = app / "runtime"
    if not (app / "portable.flag").is_file() or not (app / "main.py").is_file():
        raise ValueError("Invalid Piley2 folder")
    if destination.exists():
        raise FileExistsError(destination)
    if os.name != "nt" and seven is None:
        raise ValueError("Supply the path to 7z with --seven-zip")
    cache = offline or stage
    done = 0
    for name, item in ITEMS.items():

        def tick(size, name=name, offset=done):
            status(92 * (offset + size) // TOTAL, name)

        tick(0)
        if not (seven and name in {"7zr.exe", "7z2607-x64.exe"}):
            download(name, cache, tick, offline=offline is not None)
        done += item["bytes"]
    status(93, "unpack")
    private = stage / "runtime"
    build_runtime(cache, private, seven)
    status(99, "finish")
    (private / "ready.txt").write_text("Piley2 1.2.1-rc.2\n", encoding="ascii")
    private.rename(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--bootstrap", type=Path, help=argparse.SUPPRESS)
    modes.add_argument("--prepare", type=Path, help="Extracted Windows Piley2 directory")
    parser.add_argument(
        "--offline", type=Path, help="Use only verified files from this local cache"
    )
    parser.add_argument("--seven-zip", type=Path, help="Full path to a local 7z executable")
    args = parser.parse_args()
    if args.bootstrap:
        stage = args.bootstrap.resolve()

        def status(percent, step):
            if (stage / "cancel").exists():
                raise SystemExit(2)
            try:
                (stage / "progress").write_text(f"{percent} {step}", encoding="ascii")
            except PermissionError:
                pass  # The launcher may briefly be reading the last update.

        try:
            install(HERE, stage, status)
        except Exception as error:  # noqa: BLE001 - display any setup failure in the launcher
            (stage / "error").write_text(str(error)[:450], encoding="utf-8")
            return 1
        return 0
    app = args.prepare.resolve() / "app"
    with tempfile.TemporaryDirectory(prefix=".prepare-", dir=app) as folder:
        last = ""

        def show(percent, step):
            nonlocal last
            if last != step:
                print(f"{percent:3}%  {step}", flush=True)
                last = step

        install(
            app,
            Path(folder),
            show,
            offline=args.offline.resolve() if args.offline else None,
            seven=args.seven_zip.resolve() if args.seven_zip else None,
        )
    print("100%  Runtime ready. Use the original setup ZIP when sharing Piley2.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
