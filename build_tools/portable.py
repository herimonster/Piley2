# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Build only shareable archives. Vendor executables stay on the recipient's computer."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pefile

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
OUTPUT = PROJECT / "dist"
sys.path.insert(0, str(PROJECT))
from piley2 import __author__, __version__

# Keep asset names stable for the README's GitHub releases/latest/download links.
STEM = "Piley2"
WINDOWS = STEM + "-Windows-x64.zip"
SOURCE = STEM + "-Source.zip"
GUIDES = ("START-HERE.txt", "ERSTE-SCHRITTE.txt")
PUBLIC_FILES = ("LICENSE.txt", "ARTWORK.txt", *GUIDES)
COPYRIGHT = f"Copyright (c) 2026 {__author__}"
SETUP = ("components.json", "qt-dependencies.json", "setup_runtime.py")
REQUIRED_NOTICES = {
    "THIRD-PARTY.txt": "Qt, Qt for Python",
    "HINWEISE.txt": "GNU LGPL",
    "Qt-Easing.txt": "Robert Penner",
    "Qt-TinyCBOR.txt": "2017 Intel Corporation",
    "Qt-6.9.3.txt": "TinyCBOR",
    "Qt-SOURCE.txt": "pyside-setup-everywhere-src-6.9.3",
    "Tesseract-LICENSE.txt": "Apache License",
    "ImageMagick-NOTICE.txt": "libheif",
    "PDFium.txt": "PDFium",
    "pypdf.txt": "Mathieu Fenniak",
    "7-Zip.txt": "Igor Pavlov",
    "MinGW-w64.txt": "mingw-w64",
    "Zig-LICENSE.txt": "Zig contributors",
    "LGPL-3": "LESSER GENERAL PUBLIC LICENSE",
    "GPL-3": "GENERAL PUBLIC LICENSE",
}


def run(*args):
    subprocess.run([str(s) for s in args], cwd=PROJECT, check=True)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def launcher(scratch, dest):
    zig = [sys.executable, "-m", "ziglang"]
    python = json.loads((HERE / "components.json").read_text(encoding="utf-8"))["python16.zip"]
    header = (
        '#define SEED_URL L"'
        + python["url"]
        + '"\n'
        + "#define SEED_BYTES "
        + str(python["bytes"])
        + "u\n"
        + "#define SEED_HASH {"
        + ",".join(map(str, bytes.fromhex(python["sha256"])))
        + "}\n"
    )
    (scratch / "seed.h").write_text(header, encoding="ascii")
    res = scratch / "launcher.res"
    run(*zig, "rc", "/:no-preprocess", "/fo", res, "build_tools/launcher.rc")
    run(
        *zig,
        "cc",
        "-target",
        "x86_64-windows-gnu",
        "-O2",
        "-s",
        "-municode",
        "-Wl,--subsystem,windows",
        "-Wall",
        "-Wextra",
        "-I",
        scratch,
        "build_tools/launcher.c",
        "build_tools/first_run.c",
        "-lbcrypt",
        "-lgdi32",
        "-luser32",
        "-lcomctl32",
        res,
        "-o",
        dest,
    )
    with pefile.PE(str(dest), fast_load=True) as pe:
        if pe.OPTIONAL_HEADER.Subsystem != 2:
            raise RuntimeError("The launcher must use the Windows GUI subsystem")


def package_contents(scratch, win, source):
    """Use allowlists so a populated installation or local cache cannot leak into a build."""
    for dest in (win, source):
        for name in PUBLIC_FILES:
            shutil.copyfile(PROJECT / name, dest / name)
        shutil.copytree(PROJECT / "notices", dest / "notices")
        app = dest / "app" if dest == win else dest
        app.mkdir(exist_ok=True)
        for folder in ("piley2", "piley2/assets"):
            (app / folder).mkdir()
            for item in sorted((PROJECT / folder).iterdir()):
                if item.suffix.lower() in {".py", ".json", ".svg", ".png", ".gif", ".ico", ".qss"}:
                    shutil.copyfile(item, app / folder / item.name)
        shutil.copyfile(PROJECT / "main.py", app / "main.py")
    launcher(scratch, win / "Piley2.exe")
    (win / "app" / "portable.flag").touch()
    for name in SETUP:
        shutil.copyfile(HERE / name, win / "app" / name)
    shutil.copyfile(HERE / "Check-Piley2.cmd", win / "Check-Piley2.cmd")
    for name in (
        "README.md",
        "requirements.txt",
        "build-windows.cmd",
        "preview.png",
        "preview-de.png",
        ".gitignore",
        ".gitattributes",
    ):
        shutil.copyfile(PROJECT / name, source / name)
    (source / "build_tools").mkdir()
    for name in (
        *SETUP,
        "portable.py",
        "verify_runtime.py",
        "requirements.txt",
        "launcher.c",
        "launcher.rc",
        "first_run.c",
        "Check-Piley2.cmd",
    ):
        shutil.copyfile(HERE / name, source / "build_tools" / name)
    (source / "tests").mkdir()
    for test in (PROJECT / "tests").glob("test_*.py"):
        shutil.copyfile(test, source / "tests" / test.name)
    data = "tools/tesseract/tessdata"
    (source / data).mkdir(parents=True)
    records = json.loads((HERE / "components.json").read_text(encoding="utf-8"))
    for name in ("pdf.ttf", "eng.traineddata", "deu.traineddata"):
        src = PROJECT / data / name
        if name.endswith(".traineddata") and digest(src) != records[name]["sha256"]:
            raise ValueError(f"OCR model mismatch: {name}")
        shutil.copyfile(src, source / data / name)


def verify(path, *, windows):
    with zipfile.ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise ValueError("ZIP integrity failure")
        for name in archive.namelist():
            if not name.startswith("Piley2/") or ".." in name.split("/") or "/runtime/" in name:
                raise ValueError(name)
            if name == "Piley2/Piley2.exe" and windows:
                continue
            if Path(name).suffix.lower() in {
                ".dll",
                ".pyd",
                ".exe",
                ".so",
                ".whl",
                ".7z",
                ".zip",
                ".msi",
            } or (windows and Path(name).suffix in {".ttf", ".traineddata"}):
                raise ValueError(name)
            with archive.open(name) as f:
                if f.read(2) == b"MZ":
                    raise ValueError(name)
        for name, part in REQUIRED_NOTICES.items():
            if part.encode() not in archive.read("Piley2/notices/" + name):
                raise ValueError(f"Missing credit in {name}")
        for name in GUIDES:
            if __version__.encode() not in archive.read("Piley2/" + name):
                raise ValueError(name)
        license_text = archive.read("Piley2/LICENSE.txt").decode("utf-8").replace("\r\n", "\n")
        if not license_text.startswith(
            f"MIT License\n\n{COPYRIGHT}\n\nPermission is hereby granted"
        ):
            raise ValueError("Missing Piley2 MIT license or copyright")
        artwork = archive.read("Piley2/ARTWORK.txt").decode("utf-8")
        if COPYRIGHT not in artwork:
            raise ValueError("Missing artwork copyright")
        app = "Piley2/app/" if windows else "Piley2/"
        for name in ("mark.png", "piley2.ico", "busy.gif"):
            archive.getinfo(app + "piley2/assets/" + name)
            if name not in artwork:
                raise ValueError(f"Missing artwork notice for {name}")
        if windows:
            with pefile.PE(data=archive.read("Piley2/Piley2.exe")) as pe:
                if pe.FILE_HEADER.Machine != 0x8664 or pe.OPTIONAL_HEADER.Subsystem != 2:
                    raise ValueError("Invalid GUI launcher")
                metadata = pe.FileInfo[0][0].StringTable[0].entries
                if metadata[b"ProductVersion"] != __version__.encode():
                    raise ValueError("Version mismatch")
                if metadata[b"LegalCopyright"] != COPYRIGHT.encode():
                    raise ValueError("Launcher copyright mismatch")
                allowed = {
                    "kernel32.dll",
                    "msvcrt.dll",
                    "advapi32.dll",
                    "user32.dll",
                    "gdi32.dll",
                    "comctl32.dll",
                    "bcrypt.dll",
                }
                # Windows 10 and 11 supply these Universal CRT API sets.
                allowed.update(
                    f"api-ms-win-crt-{name}-l1-1-0.dll"
                    for name in (
                        "environment",
                        "heap",
                        "math",
                        "private",
                        "runtime",
                        "stdio",
                        "string",
                    )
                )
                unexpected = {i.dll.decode().lower() for i in pe.DIRECTORY_ENTRY_IMPORT} - allowed
                if unexpected:
                    raise ValueError(f"Unexpected launcher imports {unexpected}")
            for name in (
                *SETUP,
                "main.py",
                "portable.flag",
                "piley2/about.py",
            ):
                archive.getinfo("Piley2/app/" + name)
        else:
            for name in (
                "README.md",
                "main.py",
                "piley2/about.py",
                "build_tools/portable.py",
                "tests/test_release.py",
            ):
                archive.getinfo("Piley2/" + name)


def write_zip(root, target):
    # Fixed timestamps and file permissions keep the archive free of local metadata.
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                info = zipfile.ZipInfo(
                    path.relative_to(root.parent).as_posix(), (2027, 1, 1, 0, 0, 0)
                )
                info.create_system = 3
                mode = 0o755 if path.suffix == ".exe" else 0o644
                info.external_attr = (stat.S_IFREG | mode) << 16
                z.writestr(
                    info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
                )


def main():
    OUTPUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT) as folder:
        scratch = Path(folder)
        win, src = scratch / "windows/Piley2", scratch / "source/Piley2"
        win.mkdir(parents=True)
        src.mkdir(parents=True)
        package_contents(scratch, win, src)
        for root, filename in [(win, WINDOWS), (src, SOURCE)]:
            archive = scratch / filename
            write_zip(root, archive)
            verify(archive, windows=root == win)
        lines = []
        for filename in (WINDOWS, SOURCE):
            path = scratch / filename
            lines.append(f"{digest(path)}  {filename}")
            os.replace(path, OUTPUT / filename)
        (OUTPUT / (STEM + "-SHA256.txt")).write_text("\n".join(lines) + "\n", encoding="ascii")
        print("\n".join(lines))


if __name__ == "__main__":
    main()
