#!/usr/bin/env python3
# Throwaway: turn STDDIAG output from the windows ctests into ::notice:: annotations
# (readable through the public API without downloading logs or artifacts).
import glob
import os
import re
import shutil

BUILD = os.path.abspath("__build")
TESTS = ["job_foreach_submit-queueitemin-run", "job_foreach_submit-queueitemfrom-1Line-run",
         "job_foreach_submit-initialdir-run", "job_foreach_submit-filepartmacros-run"]

def clean(s):
    s = s.replace(BUILD, "<B>").replace(BUILD.replace("\\", "/"), "<B>")
    s = re.sub(r"<B>[\\/]src[\\/]condor_tests[\\/][^\\/ ]+_ctest[\\/][^\\/ ]+\.saveme[\\/]pdir\d+condor", "<P>", s)
    return s.replace("%", "%25").replace("\r", "").replace("\n", " ; ")

def notice(title, msg):
    msg = clean(msg)[:6000]
    print(f"::notice title={title}::{msg}")

# job-side files
os.makedirs(os.path.join(BUILD, "stddiag"), exist_ok=True)
for kind in ("py", "pl"):
    parts = []
    for f in sorted(glob.glob(rf"C:\stddiag\{kind}-*.txt"))[:4]:
        shutil.copy(f, os.path.join(BUILD, "stddiag"))
        parts.append(os.path.basename(f) + " => " + open(f, errors="replace").read().strip().replace("\n", " | "))
    notice(f"stddiag job {kind}", " ;; ".join(parts) if parts else "no files")

# starter / daemoncore side
for t in TESTS:
    logs = sorted(glob.glob(os.path.join(BUILD, "src", "condor_tests", t + "_ctest", "*.saveme", "pdir*", "log", "StarterLog.slot1_1")))
    lines = []
    for lg in logs[:1]:
        for line in open(lg, errors="replace"):
            if "STDDIAG" in line or "Create_Process succeeded" in line or "Process exited" in line:
                lines.append(re.sub(r"^.*?\(D_ALWAYS\) ", "", line.strip()))
    notice(f"stddiag starter {t.replace('job_foreach_submit-', '')}", " ;; ".join(lines) if lines else f"no StarterLog.slot1_1 ({len(logs)})")

# which tests failed
failed = os.path.join(BUILD, "Testing", "Temporary", "LastTestsFailed.log")
notice("stddiag ctest failures", open(failed).read().strip().replace("\n", " ") if os.path.exists(failed) else "none (no LastTestsFailed.log)")
