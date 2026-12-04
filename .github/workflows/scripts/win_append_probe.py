#!/usr/bin/env python3
# Throwaway probe: can a child process write to a stdout handle opened the way
# the starter's open_stdFile_win32() now opens it (FILE_APPEND_DATA only)?
#
# For each access mask, open a file with CreateFileW (inheritable, CREATE_ALWAYS,
# same share mode as the starter), hand it to a child as stdout, and report the
# child's exit code, what landed in the file, and what the child said on stderr.

import ctypes
import msvcrt
import os
import shutil
import subprocess
import sys
from ctypes import wintypes

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
CreateFileW = k32.CreateFileW
CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
CreateFileW.restype = wintypes.HANDLE
WriteFile = k32.WriteFile
WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                      ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
CloseHandle = k32.CloseHandle

class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL)]

INVALID = wintypes.HANDLE(-1).value
GENERIC_WRITE = 0x40000000
FILE_WRITE_DATA = 0x0002
FILE_APPEND_DATA = 0x0004
FILE_READ_ATTRIBUTES = 0x0080
SYNCHRONIZE = 0x00100000
FILE_GENERIC_WRITE = 0x00120116
SHARE_ALL = 0x7
CREATE_ALWAYS = 2
FILE_ATTRIBUTE_NORMAL = 0x80

MODES = [
    ("FILE_APPEND_DATA (new starter code)", FILE_APPEND_DATA),
    ("FILE_APPEND_DATA|SYNCHRONIZE|FILE_READ_ATTRIBUTES", FILE_APPEND_DATA | SYNCHRONIZE | FILE_READ_ATTRIBUTES),
    ("FILE_GENERIC_WRITE & ~FILE_WRITE_DATA (fix A)", FILE_GENERIC_WRITE & ~FILE_WRITE_DATA),
    ("GENERIC_WRITE (old CRT open)", GENERIC_WRITE),
]

perl = shutil.which("perl")
here = os.path.dirname(os.path.abspath(__file__))
x_print_args = os.path.normpath(os.path.join(here, "..", "..", "..", "src", "condor_tests", "x_print-args.pl"))
CHILDREN = [
    ("perl print", [perl, "-e", "print qq{hello\\n}"]),
    ("perl x_print-args.pl", [perl, x_print_args, "Chicken"]),
    ("cmd /c echo", ["cmd", "/c", "echo hello"]),
    ("cmd /c dir", ["cmd", "/c", "dir", "/b", here]),
    ("python print", [sys.executable, "-c", "print('hello')"]),
]

workdir = os.path.join(os.environ.get("RUNNER_TEMP", os.getcwd()), "append_probe")
os.makedirs(workdir, exist_ok=True)

def open_handle(path, access):
    sa = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), None, True)
    h = CreateFileW(path, access, SHARE_ALL, ctypes.byref(sa), CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, None)
    if h == INVALID or h is None:
        raise OSError(ctypes.get_last_error(), "CreateFileW failed")
    return h

rows = []
for mname, access in MODES:
    # in-process WriteFile, to separate kernel behaviour from child CRT behaviour
    path = os.path.join(workdir, "direct.out")
    h = open_handle(path, access)
    written = wintypes.DWORD(0)
    buf = b"direct\n"
    ok = WriteFile(h, buf, len(buf), ctypes.byref(written), None)
    err = ctypes.get_last_error()
    CloseHandle(h)
    rows.append((mname, "in-process WriteFile", "ok" if ok else f"FAIL err={err}",
                 repr(open(path, "rb").read()[:60]), ""))

    for cname, argv in CHILDREN:
        path = os.path.join(workdir, "child.out")
        h = open_handle(path, access)
        fd = msvcrt.open_osfhandle(h, 0)  # Popen dups the handle with DUPLICATE_SAME_ACCESS
        try:
            p = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=fd, stderr=subprocess.PIPE, timeout=60)
            rc, serr = p.returncode, p.stderr.decode(errors="replace").strip()
        except Exception as e:  # noqa: BLE001
            rc, serr = "EXC", repr(e)
        finally:
            os.close(fd)
        rows.append((mname, cname, rc, repr(open(path, "rb").read()[:60]), serr[:200]))

hdr = "| access | writer | exit/result | file contents | child stderr |\n|---|---|---|---|---|\n"
table = hdr + "".join("| " + " | ".join(str(c).replace("|", "\\|") for c in r) + " |\n" for r in rows)
print(table)
summary = os.environ.get("GITHUB_STEP_SUMMARY")
if summary:
    with open(summary, "a") as f:
        f.write("## Append-only stdout handle probe\n\n" + table)
