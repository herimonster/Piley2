// SPDX-FileCopyrightText: 2026 herimonster
// SPDX-License-Identifier: MIT

/* A Unicode, console-free launcher for the isolated CPython distribution.
   The original argument tail lets Explorer pass dropped filenames verbatim. */
#define UNICODE 1
#define _UNICODE 1
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>

#define CAP 32768
static WCHAR folder[CAP], python[CAP], command[CAP];

int first_run(const WCHAR *folder);

static int failed(const WCHAR *english, const WCHAR *german) {
    BOOL de = PRIMARYLANGID(GetUserDefaultUILanguage()) == LANG_GERMAN;
    MessageBoxW(NULL, de ? german : english, L"Piley2", MB_OK | MB_ICONERROR);
    return 1;
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR args, int show) {
    (void)instance; (void)previous; (void)show;
    DWORD count = GetModuleFileNameW(NULL, folder, CAP);
    if (!count || count >= CAP) return failed(L"Cannot get the Piley2 folder.",
                      L"Der Piley2-Ordner konnte nicht ermittelt werden.");
    WCHAR *end = wcsrchr(folder, L'\\');
    if (!end) return failed(L"Cannot find the Piley2 folder.",
                      L"Der Piley2-Ordner wurde nicht gefunden.");
    *end = L'\0';
    if (wcslen(folder) * 2 + wcslen(args) + 100 >= CAP)
        return failed(L"Too many filenames. Open Piley2 and add the files in groups.",
                      L"Zu viele Dateien. Öffnen Sie Piley2 und fügen Sie die Dateien in Gruppen hinzu.");
    int status = first_run(folder);
    if (status || !wcscmp(args, L"--prepare-only")) return status;
    wcscpy(python, folder);
    wcscat(python, L"\\app\\runtime\\pythonw.exe");
    wcscpy(command, L"\"");
    wcscat(command, python);
    wcscat(command, L"\" -B \"");
    wcscat(command, folder);
    wcscat(command, L"\\app\\main.py\" ");
    wcscat(command, args);
    STARTUPINFOW startup = {0};
    PROCESS_INFORMATION process = {0};
    startup.cb = sizeof(startup);
    if (!CreateProcessW(python, command, NULL, NULL, FALSE, 0, NULL, NULL, &startup, &process))
        return failed(L"Cannot start the embedded Python runtime. Extract the entire ZIP into one folder.",
                      L"Python konnte nicht gestartet werden. Entpacken Sie die gesamte ZIP-Datei in einen Ordner.");
    CloseHandle(process.hThread);
    WaitForSingleObject(process.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(process.hProcess, &code);
    CloseHandle(process.hProcess);
    return (int)code;
}
