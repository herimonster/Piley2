# SPDX-FileCopyrightText: 2026 herimonster
# SPDX-License-Identifier: MIT

"""Validate a locally prepared Windows folder without executing it."""

import json
import sys
from pathlib import Path

import pefile


def imports(executable):
    pe = pefile.PE(str(executable), fast_load=True)
    try:
        if pe.FILE_HEADER.Machine != 0x8664:
            raise RuntimeError(f"Expected x64 binary: {executable}")
        pe.parse_data_directories(
            directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]]
        )
        return {entry.dll.decode().lower() for entry in getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])}
    finally:
        pe.close()


# Keep this list conservative for both Windows and Wine. In particular, Wine 8
# and 10 do not include the Windows ICU libraries pulled in by Qt 6.10.
SYSTEM = {
    "advapi32",
    "authz",
    "bcrypt",
    "cabinet",
    "cfgmgr32",
    "comctl32",
    "comdlg32",
    "crypt32",
    "cryptbase",
    "cryptui",
    "d3d9",
    "d3d11",
    "d3d12",
    "dcomp",
    "dnsapi",
    "dwmapi",
    "dwrite",
    "dxgi",
    "gdi32",
    "gdiplus",
    "hid",
    "imm32",
    "iphlpapi",
    "kernel32",
    "kernelbase",
    "mpr",
    "msimg32",
    "msvcrt",
    "ncrypt",
    "netapi32",
    "normaliz",
    "ntdll",
    "ole32",
    "oleacc",
    "oleaut32",
    "powrprof",
    "propsys",
    "psapi",
    "rpcrt4",
    "secur32",
    "setupapi",
    "shell32",
    "shcore",
    "shlwapi",
    "user32",
    "userenv",
    "uxtheme",
    "version",
    "winhttp",
    "wininet",
    "winmm",
    "winspool",
    "wintrust",
    "wldap32",
    "ws2_32",
    "wtsapi32",
    "xmllite",
    "urlmon",
    "uiautomationcore",
    "pathcch",
    "ucrtbase",
    "dbghelp",
    "bcryptprimitives",
    "pdh",
    "netutils",
    "shfolder",
    "msvcp_win",
}


def check_files(root):
    app = root / "app"
    for filename in (
        "main.py",
        "runtime/pythonw.exe",
        "runtime/python313.zip",
        "runtime/pypdf/__init__.py",
        "runtime/pypdfium2/__init__.py",
        "runtime/pypdfium2/version.json",
        "runtime/pypdfium2_cfg/__init__.py",
        "runtime/pypdfium2-5.16.1.dist-info/licenses/BUILD_LICENSES/pdfium.txt",
        "runtime/pypdfium2-5.16.1.dist-info/licenses/LICENSES/BSD-3-Clause.txt",
        "runtime/pypdfium2_raw/pdfium.dll",
        "runtime/pypdfium2_raw/bindings.py",
        "runtime/pypdfium2_raw/version.json",
        "piley2/pdfpages.py",
        "runtime/PySide6/QtWidgets.pyd",
        "runtime/PySide6/QtCore.pyd",
        "runtime/PySide6/Qt6Core.dll",
        "runtime/PySide6/pyside6.abi3.dll",
        "runtime/shiboken6/shiboken6.abi3.dll",
        "runtime/shiboken6/Shiboken.pyd",
        "piley2/startup.py",
        "runtime/PySide6/plugins/platforms/qwindows.dll",
        "runtime/PySide6/plugins/platforms/qoffscreen.dll",
        "runtime/PySide6/translations/qtbase_de.qm",
        "piley2/i18n.py",
        "piley2/de.json",
        "piley2/assets/mark.png",
        "piley2/assets/piley2.ico",
        "runtime/PySide6/plugins/imageformats/qgif.dll",
        "piley2/assets/busy.gif",
        "runtime/tools/magick/magick.exe",
        "runtime/tools/magick/LICENSE.txt",
        "runtime/tools/magick/NOTICE.txt",
        "runtime/tools/tesseract/tesseract.exe",
        "runtime/tools/tesseract/tessdata/eng.traineddata",
        "runtime/tools/tesseract/tessdata/deu.traineddata",
        "runtime/tools/tesseract/tessdata/pdf.ttf",
    ):
        if not (app / filename).is_file():
            raise RuntimeError(f"Missing {filename}")
    rt = app / "runtime"
    count = 0
    missing = set()
    qt_files = []
    system_users = {}
    for path in root.rglob("*"):
        if path.suffix.lower() not in {".pyd", ".exe", ".dll"}:
            continue
        dirs = [path.parent]
        if path.is_relative_to(rt):
            dirs.extend([rt, rt / "PySide6", rt / "shiboken6"])
        available = {p.name.lower() for folder in dirs for p in folder.iterdir()}
        qt_component = path.is_relative_to(rt / "PySide6") or path.is_relative_to(rt / "shiboken6")
        if qt_component:
            qt_files.append(path.relative_to(rt).as_posix())
        for name in imports(path):
            if name in {"icuuc.dll", "icuin.dll", "icu.dll"} and name not in available:
                raise RuntimeError(f"{path.name} requires {name}, unavailable in older Wine builds")
            if qt_component and name not in available and Path(name).stem in SYSTEM:
                system_users.setdefault(name, set()).add(path.name)
            if (
                name in available
                or name.startswith(("api-ms-", "ext-ms-"))
                or Path(name).stem in SYSTEM
            ):
                continue
            missing.add((path.name, name))
        count += 1
    if missing:
        raise RuntimeError(f"Unresolved DLL dependencies: {sorted(missing)}")
    index = {
        "bundled": sorted(qt_files),
        "system": {dll: sorted(users) for dll, users in sorted(system_users.items())},
    }
    if json.loads((rt / "qt-dependencies.json").read_text(encoding="utf-8")) != index:
        raise RuntimeError("Qt dependency inventory differs from the reviewed build")
    print(f"Checked imports and x64 architecture of {count} binaries.", flush=True)


if __name__ == "__main__":
    check_files(Path(sys.argv[1]).resolve())
