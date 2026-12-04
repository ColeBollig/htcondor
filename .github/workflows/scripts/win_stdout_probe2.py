#!/usr/bin/env python3
# Throwaway probe v2: why can't a job write to the stdout handle that
# open_stdFile_win32() creates, on GitHub runners only?
#
# Varies one thing at a time:
#   - access mask the stdout file is opened with
#   - share mode (with / without FILE_SHARE_DELETE)
#   - how the child is launched: like DaemonCore::Create_Process (raw CreateProcessW,
#     handles not duplicated, CREATE_NEW_CONSOLE etc.) or plain (no new console)
#   - the child: perl, cmd, python (CRT), python+ctypes (raw WriteFile, no CRT)
# stderr of every child goes to a separate GENERIC_WRITE file so its diagnostics survive.
#
# Usage: win_stdout_probe2.py <directory to create files in> <label>
# Results: a markdown table (step summary + file) and compact ::notice:: annotations.

import ctypes
import os
import shutil
import subprocess
import sys
import time
from ctypes import wintypes

k32 = ctypes.WinDLL("kernel32", use_last_error=True)

class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL)]

class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE),
                ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]

class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]

k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
k32.CreateFileW.restype = wintypes.HANDLE
k32.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
                               wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
                               ctypes.POINTER(STARTUPINFOW), ctypes.POINTER(PROCESS_INFORMATION)]
k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
k32.ResumeThread.argtypes = [wintypes.HANDLE]
k32.CloseHandle.argtypes = [wintypes.HANDLE]
k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]

INVALID = wintypes.HANDLE(-1).value
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_WRITE_DATA = 0x0002
FILE_APPEND_DATA = 0x0004
FILE_GENERIC_WRITE = 0x00120116
SHARE_RW = 0x3
SHARE_ALL = 0x7
OPEN_EXISTING = 3
CREATE_ALWAYS = 2
FILE_ATTRIBUTE_NORMAL = 0x80
STARTF_USESHOWWINDOW = 0x1
STARTF_USESTDHANDLES = 0x100
SW_SHOWNOACTIVATE = 4
CREATE_SUSPENDED = 0x4
CREATE_NEW_CONSOLE = 0x10
CREATE_NEW_PROCESS_GROUP = 0x200
IDLE_PRIORITY_CLASS = 0x40
CREATE_UNICODE_ENVIRONMENT = 0x400

MASKS = [
    ("APPEND", FILE_APPEND_DATA),                       # current open_stdFile_win32
    ("FIXA", FILE_GENERIC_WRITE & ~FILE_WRITE_DATA),    # PR #2, failed in condor
    ("APPEND+WRITE_DATA", FILE_APPEND_DATA | FILE_WRITE_DATA),
    ("GENERIC_WRITE", GENERIC_WRITE),                   # what the old CRT open asks for
]

def sa_inherit():
    return SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), None, True)

def create_file(path, access, share, disp):
    sa = sa_inherit()
    h = k32.CreateFileW(path, access, share, ctypes.byref(sa), disp, FILE_ATTRIBUTE_NORMAL, None)
    if h in (None, INVALID):
        raise OSError(ctypes.get_last_error(), f"CreateFileW({path})")
    return h

def quote(a):
    return a if a and not any(c in a for c in ' \t"') else '"' + a.replace('"', '\\"') + '"'

def launch_dc(argv, hin, hout, herr):
    """Mimic DaemonCore::Create_Process for a PRIV_USER_FINAL job on a host that can't switch ids."""
    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(STARTUPINFOW)
    si.dwFlags = STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW
    si.wShowWindow = SW_SHOWNOACTIVATE
    si.hStdInput, si.hStdOutput, si.hStdError = hin, hout, herr
    pi = PROCESS_INFORMATION()
    flags = CREATE_SUSPENDED | CREATE_NEW_CONSOLE | CREATE_NEW_PROCESS_GROUP | IDLE_PRIORITY_CLASS
    cmdline = ctypes.create_unicode_buffer(" ".join(quote(a) for a in argv))
    ok = k32.CreateProcessW(argv[0], cmdline, None, None, True, flags, None, None,
                            ctypes.byref(si), ctypes.byref(pi))
    if not ok:
        return f"CreateProcess err={ctypes.get_last_error()}"
    k32.ResumeThread(pi.hThread)
    if k32.WaitForSingleObject(pi.hProcess, 60000) != 0:
        k32.TerminateProcess(pi.hProcess, 99)
    code = wintypes.DWORD(0)
    k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    k32.CloseHandle(pi.hThread)
    k32.CloseHandle(pi.hProcess)
    return code.value

def launch_plain(argv, hin, hout, herr):
    """Plain CreateProcess, no new console, no suspend: the least DaemonCore-like launch."""
    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(STARTUPINFOW)
    si.dwFlags = STARTF_USESTDHANDLES
    si.hStdInput, si.hStdOutput, si.hStdError = hin, hout, herr
    pi = PROCESS_INFORMATION()
    cmdline = ctypes.create_unicode_buffer(" ".join(quote(a) for a in argv))
    ok = k32.CreateProcessW(argv[0], cmdline, None, None, True, 0, None, None,
                            ctypes.byref(si), ctypes.byref(pi))
    if not ok:
        return f"CreateProcess err={ctypes.get_last_error()}"
    if k32.WaitForSingleObject(pi.hProcess, 60000) != 0:
        k32.TerminateProcess(pi.hProcess, 99)
    code = wintypes.DWORD(0)
    k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    k32.CloseHandle(pi.hThread)
    k32.CloseHandle(pi.hProcess)
    return code.value

perl = shutil.which("perl")
cmd = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "cmd.exe")
PERL_SNIPPET = (r'my $r = syswrite(STDOUT, qq{hi\n}); '
                r'print STDERR qq{sw=}, (defined $r ? $r : qq{undef errno=[$!] winerr=[$^E]}), '
                r'qq{ fileno=}, (defined fileno(STDOUT) ? fileno(STDOUT) : q{undef}), qq{\n};')
PY_CRT = ("import os,sys\n"
          "try:\n os.write(1,b'hi\\n'); sys.stderr.write('crt-write ok\\n')\n"
          "except OSError as e: sys.stderr.write('crt-write fail errno=%s winerror=%s\\n'%(e.errno,getattr(e,'winerror',None)))\n")
PY_RAW = ("import ctypes,sys\nfrom ctypes import wintypes\nk=ctypes.WinDLL('kernel32',use_last_error=True)\n"
          "k.GetStdHandle.restype=wintypes.HANDLE\nh=k.GetStdHandle(-11)\n"
          "t=k.GetFileType(wintypes.HANDLE(h)); e1=ctypes.get_last_error()\n"
          "n=wintypes.DWORD(0); b=b'hi\\n'\n"
          "ok=k.WriteFile(wintypes.HANDLE(h),b,len(b),ctypes.byref(n),None); e2=ctypes.get_last_error()\n"
          "sys.stderr.write('raw h=%s type=%s(err %s) WriteFile=%s n=%s err=%s\\n'%(h,t,e1,ok,n.value,e2))\n")
CHILDREN = [
    ("perl", [perl, "-e", PERL_SNIPPET]),
    ("cmd-echo", [cmd, "/c", "echo hi"]),
    ("py-crt", [sys.executable, "-c", PY_CRT]),
    ("py-raw", [sys.executable, "-c", PY_RAW]),
]

def main():
    base, label = sys.argv[1], sys.argv[2]
    os.makedirs(base, exist_ok=True)
    hin = create_file("NUL", GENERIC_READ, SHARE_ALL, OPEN_EXISTING)
    rows, notes = [], []
    for launcher_name, launcher in (("dc", launch_dc), ("plain", launch_plain)):
        for share_name, share in (("shareALL", SHARE_ALL), ("shareRW", SHARE_RW)):
            if launcher_name == "plain" and share_name == "shareRW":
                continue  # keep the matrix small: share mode only matters if dc+shareALL fails
            for mname, mask in MASKS:
                cells = []
                for cname, argv in CHILDREN:
                    out = os.path.join(base, "out.txt")
                    err = os.path.join(base, "err.txt")
                    hout = create_file(out, mask, share, CREATE_ALWAYS)
                    herr = create_file(err, GENERIC_WRITE, SHARE_ALL, CREATE_ALWAYS)
                    rc = launcher(argv, hin, hout, herr)
                    k32.CloseHandle(hout)
                    k32.CloseHandle(herr)
                    time.sleep(0.05)
                    o = open(out, "rb").read()
                    e = open(err, "rb").read().decode(errors="replace").strip().replace("\r", "").replace("\n", " / ")
                    good = (o.strip() == b"hi")
                    rows.append((label, launcher_name, share_name, mname, cname, rc, repr(o[:40]), e[:240]))
                    cells.append(f"{cname}:{'OK' if good else 'FAIL'} rc={rc}" + ("" if good else f" [{e[:120]}]"))
                notes.append(f"{label} {launcher_name} {share_name} {mname} :: " + " ; ".join(cells))

    hdr = "| where | launch | share | stdout mask | child | rc | stdout | child stderr |\n|---|---|---|---|---|---|---|---|\n"
    table = hdr + "".join("| " + " | ".join(str(c).replace("|", "\\|") for c in r) + " |\n" for r in rows)
    print(table)
    with open(os.path.join(base, f"probe2-{label}.md"), "w") as f:
        f.write(table)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write(f"## stdout probe v2: {label} ({base})\n\n" + table + "\n")
    # GitHub keeps only 10 notice annotations per step; pack the 12 lines into 6.
    for i in range(0, len(notes), 2):
        msg = " || ".join(notes[i:i + 2]).replace("%", "%25").replace("\r", "").replace("\n", " ")
        print(f"::notice title=probe2 {label} #{i // 2}::{msg}")

if __name__ == "__main__":
    main()
