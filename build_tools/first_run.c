// SPDX-FileCopyrightText: 2026 herimonster
// SPDX-License-Identifier: MIT

/* One-time Windows setup. Only the checked Python ZIP is unpacked before
   control passes to the standard-library installer. No admin privileges. */
#define UNICODE 1
#define _UNICODE 1
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <commctrl.h>
#include <bcrypt.h>
#include <wchar.h>
#include <stdio.h>
#include "seed.h"

#define PATHLEN 32768
#define TEXT2(en, de) (german ? (de) : (en))
static BOOL german, cancelled;
static HWND window, title, detail, bar;
static WCHAR stage[PATHLEN], seed[PATHLEN], archive[PATHLEN], tool[PATHLEN];
static WCHAR args[PATHLEN], message[2048], last[190];
static HBRUSH white;

static LRESULT CALLBACK procedure(HWND h, UINT m, WPARAM w, LPARAM l) {
    if (m == WM_CLOSE || (m == WM_COMMAND && LOWORD(w) == IDCANCEL)) {
        cancelled = TRUE;
        return 0;
    }
    if (m == WM_CTLCOLORSTATIC) {
        SetBkColor((HDC)w,RGB(255,255,255));
        SetTextColor((HDC)w,RGB(31,48,58));
        return (LRESULT)white;
    }
    return DefWindowProcW(h,m,w,l);
}

static HWND child(const WCHAR *cls, const WCHAR *txt, int style, int x,int y,int width,int height,int id) {
    HWND h = CreateWindowW(cls,txt,WS_CHILD|WS_VISIBLE|style,x,y,width,height,window,
                          (HMENU)(INT_PTR)id,GetModuleHandleW(NULL),NULL);
    SendMessageW(h,WM_SETFONT,(WPARAM)GetStockObject(DEFAULT_GUI_FONT),TRUE);
    return h;
}

static BOOL progress_window(void) {
    HINSTANCE inst=GetModuleHandleW(NULL);
    INITCOMMONCONTROLSEX init={sizeof(init),ICC_PROGRESS_CLASS};
    InitCommonControlsEx(&init);
    white=(HBRUSH)GetStockObject(WHITE_BRUSH);
    WNDCLASSW cls={0};
    cls.hIcon=LoadIconW(inst,MAKEINTRESOURCEW(1));
    cls.hCursor=LoadCursorW(NULL,IDC_ARROW);
    cls.hbrBackground=white;
    cls.lpszClassName=L"Piley2Setup";
    cls.hInstance=inst;
    cls.lpfnWndProc=procedure;
    if (!RegisterClassW(&cls)) return FALSE;
    DWORD style=WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX;
    RECT rect={0,0,456,175};
    AdjustWindowRect(&rect,style,FALSE);
    window=CreateWindowW(cls.lpszClassName,TEXT2(L"Piley2  |  First setup",L"Piley2  |  Einrichtung"),
                         style,(GetSystemMetrics(SM_CXSCREEN)-456)/2,(GetSystemMetrics(SM_CYSCREEN)-190)/2,
                         rect.right-rect.left,rect.bottom-rect.top,NULL,NULL,inst,NULL);
    if (!window) return FALSE;
    HWND icon=child(L"STATIC",L"",SS_ICON,21,21,32,32,0);
    SendMessageW(icon,STM_SETICON,(WPARAM)cls.hIcon,0);
    title=child(L"STATIC",TEXT2(L"Preparing Piley2",L"Piley2 wird eingerichtet"),SS_LEFT,68,17,370,26,0);
    static HFONT header;
    header=CreateFontW(-19,0,0,0,FW_SEMIBOLD,FALSE,FALSE,FALSE,DEFAULT_CHARSET,0,0,0,0,L"Segoe UI");
    if (header) SendMessageW(title,WM_SETFONT,(WPARAM)header,TRUE);
    detail=child(L"STATIC",L"Python 3.13",SS_LEFT|SS_NOPREFIX,68,48,361,22,0);
    bar=child(PROGRESS_CLASSW,L"",PBS_SMOOTH,22,79,412,16,0);
    SendMessageW(bar,PBM_SETBARCOLOR,0,RGB(8,123,113));
    child(L"STATIC",TEXT2(L"After setup, the app works offline.",L"Danach funktioniert die App offline."),SS_LEFT,22,123,281,24,0);
    child(L"BUTTON",TEXT2(L"Cancel",L"Abbrechen"),BS_PUSHBUTTON|WS_TABSTOP,321,112,113,36,IDCANCEL);
    ShowWindow(window,SW_SHOW);
    UpdateWindow(window);
    return TRUE;
}

static void update(int pct,const WCHAR *label) {
    WCHAR text[340];
    wcsncpy(last,label,188);
    swprintf(text,340,L"%d%%    %ls",pct,last);
    SetWindowTextW(detail,text);
    SendMessageW(bar,PBM_SETPOS,pct,0);
}

static void poll(int phase) {
    if (phase==0) {
        WIN32_FILE_ATTRIBUTE_DATA a;
        if(GetFileAttributesExW(archive,GetFileExInfoStandard,&a))
            update((int)(7.0*a.nFileSizeLow/SEED_BYTES),L"Python 3.13");
    } else if (phase==2) {
        FILE *f=_wfopen(L"progress",L"rb");
        if (!f) return;
        int n;
        char s[120]={0};
        int ok=fscanf(f,"%d %118s",&n,s);
        fclose(f);
        if (ok!=2) return;
        if (n>=93) { update(n,TEXT2(L"Unpacking and checking components",L"Komponenten entpacken und prüfen")); return; }
        const WCHAR *what=L"Python 3.13";
        if (!strncmp(s,"im.",3)) what=L"ImageMagick";
        else if (!strncmp(s,"tess",4)) what=L"Tesseract OCR";
        else if (!strncmp(s,"7z",2)) what=L"7-Zip";
        else if (strstr(s,"traineddata")) what=TEXT2(L"OCR languages",L"OCR-Sprachen");
        else if (!strncmp(s,"pyside",6)) what=L"Qt / PySide6";
        else if (!strncmp(s,"shiboken",8)) what=L"Shiboken";
        else if (!strncmp(s,"pypdf",5)) what=L"PDFium / pypdf";
        update(n,what);
    }
}

/* All child commands use explicit executable paths. User document paths are
   never part of these commands. A job bounds cancellation to this setup. */
static BOOL run_setup(const WCHAR *exe,int phase) {
    HANDLE job=CreateJobObjectW(NULL,NULL);
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION lim={0};
    lim.BasicLimitInformation.LimitFlags=JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if(!job || !SetInformationJobObject(job,JobObjectExtendedLimitInformation,&lim,sizeof(lim))) {
        if (job) CloseHandle(job);
        return FALSE;
    }
    STARTUPINFOW si={0}; si.cb=sizeof(si);
    PROCESS_INFORMATION pi={0};
    if (!CreateProcessW(exe,args,NULL,NULL,FALSE,CREATE_NO_WINDOW|CREATE_SUSPENDED,
                        NULL,stage,&si,&pi)) { CloseHandle(job); return FALSE; }
    if (!AssignProcessToJobObject(job,pi.hProcess) || ResumeThread(pi.hThread)==(DWORD)-1) {
        TerminateProcess(pi.hProcess,1);
    }
    CloseHandle(pi.hThread);
    for (;;) {
        DWORD result=MsgWaitForMultipleObjects(1,&pi.hProcess,FALSE,150,QS_ALLINPUT);
        if (result==WAIT_OBJECT_0) break;
        MSG msg;
        while (PeekMessageW(&msg,NULL,0,0,PM_REMOVE)) {
            if (msg.message==WM_KEYDOWN && msg.wParam==VK_ESCAPE) cancelled=TRUE;
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        if (cancelled || result==WAIT_FAILED) {
            TerminateJobObject(job,2);
            WaitForSingleObject(pi.hProcess,5000);
            break;
        }
        poll(phase);
    }
    DWORD code=1;
    GetExitCodeProcess(pi.hProcess,&code);
    CloseHandle(pi.hProcess);CloseHandle(job);
    return code==0 && !cancelled;
}

static BOOL python_verified(void) {
    BCRYPT_ALG_HANDLE alg=NULL;
    BCRYPT_HASH_HANDLE hash=NULL;
    BYTE block[65536], result[32], expected[32]=SEED_HASH;
    DWORD count,total=0;
    BOOL ok=FALSE;
    HANDLE h=CreateFileW(archive,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,0,NULL);
    if (h==INVALID_HANDLE_VALUE) return FALSE;
    if (BCryptOpenAlgorithmProvider(&alg,BCRYPT_SHA256_ALGORITHM,NULL,0)!=0 ||
        BCryptCreateHash(alg,&hash,NULL,0,NULL,0,0)!=0) goto cleanup;
    for (;;) {
        if(!ReadFile(h,block,sizeof(block),&count,NULL)) goto cleanup;
        if(!count) break;
        total+=count;
        if (total>SEED_BYTES || BCryptHashData(hash,block,count,0)!=0) goto cleanup;
    }
    ok=(total==SEED_BYTES && BCryptFinishHash(hash,result,32,0)==0 && !memcmp(result,expected,32));
cleanup:
    if(hash) BCryptDestroyHash(hash);
    if(alg) BCryptCloseAlgorithmProvider(alg,0);
    CloseHandle(h);
    return ok;
}

/* Only called on our newly created temporary tree. Never follow junctions. */
static void discard(const WCHAR *path) {
    WCHAR name[1024];
    if (wcslen(path)>730) return;
    swprintf(name,1024,L"%ls\\*",path);
    WIN32_FIND_DATAW data;
    HANDLE handle=FindFirstFileW(name,&data);
    if(handle!=INVALID_HANDLE_VALUE) {
        do {
            if (!wcscmp(data.cFileName,L".") || !wcscmp(data.cFileName,L"..")) continue;
            swprintf(name,1024,L"%ls\\%ls",path,data.cFileName);
            DWORD flags=data.dwFileAttributes;
            if(flags&FILE_ATTRIBUTE_REPARSE_POINT) continue;
            if(flags&FILE_ATTRIBUTE_READONLY) SetFileAttributesW(name,flags&~FILE_ATTRIBUTE_READONLY);
            if(flags&FILE_ATTRIBUTE_DIRECTORY) discard(name);
            else DeleteFileW(name);
        } while(FindNextFileW(handle,&data));
        FindClose(handle);
    }
    RemoveDirectoryW(path);
}

static BOOL system_tool(const WCHAR *name) {
    UINT n=GetSystemDirectoryW(tool,PATHLEN);
    if(!n || n>=PATHLEN-30) return FALSE;
    wcscat(tool,L"\\");wcscat(tool,name);
    return GetFileAttributesW(tool)!=INVALID_FILE_ATTRIBUTES;
}

int first_run(const WCHAR *folder) {
    german=PRIMARYLANGID(GetUserDefaultUILanguage())==LANG_GERMAN;
    WCHAR override[24];
    DWORD k=GetEnvironmentVariableW(L"PILEY2_UI_LANGUAGE",override,24);
    if (k && k<24) german=!_wcsnicmp(override,L"de",2);
    if (wcslen(folder)>PATHLEN/3) return 1;
    swprintf(stage,PATHLEN,L"%ls\\app\\runtime\\ready.txt",folder);
    if (GetFileAttributesW(stage)!=INVALID_FILE_ATTRIBUTES) return 0;
    swprintf(stage,PATHLEN,L"%ls\\app\\setup_runtime.py",folder);
    if(GetFileAttributesW(stage)==INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(NULL,TEXT2(L"Extract the complete ZIP first.",L"Bitte zuerst die gesamte ZIP-Datei entpacken."),L"Piley2",MB_ICONERROR);
        return 1;
    }
    if (MessageBoxW(NULL,TEXT2(
        L"Set up Piley2 for this computer?\n\nDownload Python, Qt, PDF tools, ImageMagick, Tesseract and 7-Zip directly from their publishers (about 132 MB). The app stays in this folder and works offline afterwards. No documents are uploaded.\n\nThe code is MIT licensed (LICENSE.txt). See ARTWORK.txt for the hedgehog and the notices folder for third-party licenses.\n\nContinue?",
        L"Piley2 für diesen Computer einrichten?\n\nPython, Qt, PDF-Werkzeuge, ImageMagick, Tesseract und 7-Zip direkt von den Anbietern laden (ca. 132 MB). Die App bleibt in diesem Ordner und funktioniert danach offline. Dokumente werden nicht hochgeladen.\n\nDer Code steht unter der MIT-Lizenz (LICENSE.txt). Für den Igel gilt ARTWORK.txt. Lizenzen Dritter stehen im Ordner notices.\n\nFortfahren?"),
        L"Piley2", MB_OKCANCEL|MB_ICONINFORMATION)!=IDOK) return 2;
    if(wcslen(folder)>125) {
        MessageBoxW(NULL,TEXT2(L"Extract to a shorter path, e.g. C:\\Piley2.",L"In einen kürzeren Pfad entpacken, z. B. C:\\Piley2."),L"Piley2",MB_ICONERROR);
        return 1;
    }
    swprintf(stage,PATHLEN,L"%ls\\app\\setup.lock",folder);
    HANDLE lock=CreateFileW(stage,GENERIC_WRITE,0,NULL,OPEN_ALWAYS,FILE_FLAG_DELETE_ON_CLOSE,NULL);
    if(lock==INVALID_HANDLE_VALUE) {
        MessageBoxW(NULL,TEXT2(L"Setup is running or this folder is read-only. Use a writable folder.",L"Einrichtung läuft bereits oder der Ordner ist schreibgeschützt."),L"Piley2",MB_ICONERROR);
        return 1;
    }
    swprintf(stage,PATHLEN,L"%ls\\app\\.tmp-%lu",folder,(unsigned long)GetCurrentProcessId());
    BOOL ok=FALSE,created=CreateDirectoryW(stage,NULL);
    wcscpy(last,L"Setup");
    if (!created || !SetCurrentDirectoryW(stage) || !progress_window()) goto done;
    swprintf(archive,PATHLEN,L"%ls\\python16.zip",stage);
    swprintf(seed,PATHLEN,L"%ls\\seed",stage);
    update(0,L"Python 3.13");
    if (!system_tool(L"curl.exe")) goto done;
    swprintf(args,PATHLEN,L"\"%ls\" -q -fsSL --proto =https --connect-timeout 25 --max-time 300 --retry 1 --max-filesize %u -o python16.zip %ls",tool,SEED_BYTES,SEED_URL);
    if (!run_setup(tool,0) || !python_verified()) goto done;
    update(7,L"Python 3.13");
    if (!CreateDirectoryW(seed,NULL) || !system_tool(L"tar.exe")) goto done;
    swprintf(args,PATHLEN,L"\"%ls\" -xf python16.zip -C seed",tool);
    if (!run_setup(tool,1)) goto done;
    wcscat(seed,L"\\python.exe");
    swprintf(args,PATHLEN,L"\"%ls\" -I -B \"%ls\\app\\setup_runtime.py\" --bootstrap \"%ls\"",seed,folder,stage);
    ok=run_setup(seed,2);
    if(!ok && !cancelled) {
        FILE *err=_wfopen(L"error",L"rb");
        if(err) {
            char info[1500]={0};
            fread(info,1,sizeof(info)-1,err);fclose(err);
            MultiByteToWideChar(CP_UTF8,0,info,-1,message,1500);
        }
    }
done:
    SetCurrentDirectoryW(folder);
    if(window) DestroyWindow(window);
    if(created) discard(stage);
    CloseHandle(lock);
    if(!ok && !cancelled) {
        swprintf(args,PATHLEN,L"%ls (%ls)\n\n%ls\n%ls",TEXT2(L"Setup could not finish",L"Einrichtung fehlgeschlagen"),last,message,
                 TEXT2(L"Check the connection and free space. Extract the complete ZIP into a new local folder and try again.",
                       L"Verbindung und freien Speicher prüfen. Das vollständige ZIP in einen neuen lokalen Ordner entpacken und erneut versuchen."));
        MessageBoxW(NULL,args,L"Piley2",MB_ICONERROR);
    }
    return ok?0:(cancelled?2:1);
}
