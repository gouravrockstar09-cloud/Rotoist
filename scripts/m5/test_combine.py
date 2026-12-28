#!/usr/bin/env python3
"""M5 CLI combine-mattes test: pixel-wise max union of two EXR matte sequences + error paths.

Run: tools\\refenv\\Scripts\\python.exe scripts\\m5\\test_combine.py
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent.parent
M5 = ROOT / "cache" / "Rotoist" / "m5"
OUT = M5 / "test_combine"
LOG = M5 / "test_combine.log"
RES = M5 / "test_combine.result.txt"
CLI = ROOT / "build" / "core" / "bin" / "Release" / "rotoist_cli.exe"
OIIO = ROOT / "third_party" / "vcpkg_installed" / "x64-windows" / "tools" / "openimageio" / "oiiotool.exe"
OIIO_BIN = ROOT / "third_party" / "vcpkg_installed" / "x64-windows" / "bin"
SEQ_A = ROOT / "cache" / "Rotoist" / "m2" / "out" / "a_exr_box"       # matte.0000/0001.exr (8-frame job, frames 0-1 exist too)
SEQ_B = ROOT / "cache" / "Rotoist" / "m2" / "out" / "f_noinput"      # matte.0000/0001.exr
checks, lines = [], []


def log(s):
    lines.append(str(s))
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


def env():
    e = dict(os.environ)
    e["PATH"] = os.pathsep.join([r"C:\Program Files\Nuke17.1v2", str(OIIO_BIN), e.get("PATH", "")])
    return e


def read_gray(exr, png):
    r = subprocess.run([str(OIIO), str(exr), "--ch", "A", "-d", "uint16", "-o", str(png)], capture_output=True, env=env())
    if r.returncode != 0:
        raise RuntimeError("oiiotool read failed: " + (r.stderr or b"").decode("utf-8", "replace")[-300:])
    return np.asarray(Image.open(png), dtype=np.float32) / 65535.0


def main():
    if OUT.exists():
        shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True, exist_ok=True)
    out_dir = OUT / "out"
    out_pat = out_dir / "combined.####.exr"
    r = subprocess.run([str(CLI), "combine-mattes", "--output", str(out_pat), "--first", "0", "--last", "1", str(SEQ_A), str(SEQ_B)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env())
    check("C1 combine-mattes runs on two 2-frame matte sequences", r.returncode == 0 and "combine-mattes: 2 frame" in r.stdout,
          "rc=%d | %s" % (r.returncode, (r.stdout + r.stderr).strip()[-160:]))
    ok_px = True
    detail = []
    for f in (0, 1):
        a = read_gray(SEQ_A / ("matte.%04d.exr" % f), OUT / ("a%d.png" % f))
        b = read_gray(SEQ_B / ("matte.%04d.exr" % f), OUT / ("b%d.png" % f))
        o = read_gray(out_dir / ("combined.%04d.exr" % f), OUT / ("o%d.png" % f))
        want = np.maximum(a, b)
        diff = float(np.abs(o - want).max())
        detail.append("f%d maxdiff %.5f shape %s" % (f, diff, o.shape))
        if diff > 2.0 / 65535.0 + 1e-5:
            ok_px = False
    check("C2 combined EXR is pixel-wise max of inputs (half EXR tolerance)", ok_px, " · ".join(detail))
    # error: explicit pattern with a frame outside the available range -> missing frame error
    pat_a = str(SEQ_A / "matte.####.exr"); pat_b = str(SEQ_B / "matte.####.exr")
    r = subprocess.run([str(CLI), "combine-mattes", "--output", str(OUT / "bad.####.exr"), "--first", "0", "--last", "2", pat_a, pat_b],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env())
    check("C3 missing frame -> non-zero exit + clear error", r.returncode != 0 and "missing" in (r.stdout + r.stderr).lower(),
          "rc=%d %s" % (r.returncode, (r.stdout + r.stderr).strip()[-120:]))
    r = subprocess.run([str(CLI), "combine-mattes", "--first", "0", "--last", "0", str(SEQ_A)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env())
    check("C4 --output required", r.returncode != 0 and "output" in (r.stdout + r.stderr).lower(), (r.stdout + r.stderr).strip()[-100:])
    fails = [c for c in checks if not c[1]]
    RES.write_text(("PASS" if not fails else "FAIL") + "\n" + "\n".join(
        ("PASS " if ok else "FAIL ") + n + " - " + d for n, ok, d in checks) + "\n", encoding="utf-8")
    log("== M5 combine-mattes tests: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    print(LOG.read_text(encoding="utf-8"))
    return 0 if not fails else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
