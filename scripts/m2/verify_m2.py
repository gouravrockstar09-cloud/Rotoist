#!/usr/bin/env python3
"""Rotoist M2 — verify Nuke-produced mattes against the synthetic hint masks and the bus reference mask.

Uses oiiotool to convert mattes (EXR/PNG/DPX/TIFF) to 16-bit PNG, then numpy IoU checks.
Run with tools\\refenv\\Scripts\\python.exe after scripts\\m2\\nuke_m2_tests.py + nuke_m2_resume.py.
"""
import glob
import os
import subprocess
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OIIOTOOL = os.path.join(ROOT, "third_party", "vcpkg_installed", "x64-windows", "tools", "openimageio", "oiiotool.exe")
OIIO_BIN = os.path.join(ROOT, "third_party", "vcpkg_installed", "x64-windows", "bin")
M0 = os.path.join(ROOT, "cache", "Rotoist", "m0", "ck_test")
TEXT = os.path.join(ROOT, "cache", "Rotoist", "m1", "text_test")
OUT = os.path.join(ROOT, "cache", "Rotoist", "m2", "out")
TMP = os.path.join(ROOT, "cache", "Rotoist", "m2", "verify_tmp")
os.makedirs(TMP, exist_ok=True)

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (" — " + detail if detail else ""), flush=True)


def to_float(path, ch, tag):
    png = os.path.join(TMP, tag + ".png")
    env = dict(os.environ)
    env["PATH"] = OIIO_BIN + os.pathsep + env.get("PATH", "")
    cmd = [OIIOTOOL, path]
    if ch:
        cmd += ["--ch", ch]
    cmd += ["-d", "uint16", "-o", png]
    p = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if p.returncode != 0 or not os.path.exists(png):
        raise RuntimeError("oiiotool failed for %s: %s" % (path, (p.stderr or p.stdout)[-300:]))
    return np.asarray(Image.open(png), dtype=np.float32) / 65535.0


def iou(a, b, thr=0.5):
    a = a > thr
    b = b > thr
    u = int((a | b).sum())
    return float((a & b).sum() / u) if u else 0.0


def hint(i, base="hint_2k"):
    return to_float(os.path.join(M0, base, "hint.%06d.exr" % i), "Y", "hint_%s_%d" % (base, i))


def series(pattern, ch, tag):
    files = sorted(glob.glob(pattern))
    return [(f, to_float(f, ch, "%s_%02d" % (tag, i))) for i, f in enumerate(files)]


def main():
    print("== Rotoist M2 output verification ==")

    # 1. sequence EXR box (exported matte + Nuke Write render)
    for sub, pat, ch, label in (("a_exr_box", "matte.*.exr", "A", "exported matte EXR"),
                                ("a_exr_box", "render.*.exr", "A", "Nuke Write render EXR")):
        fr = series(os.path.join(OUT, sub, pat), ch, sub + "_" + pat.split(".")[0])
        ious = [iou(a, hint(i)) for i, (f, a) in enumerate(fr)]
        soft = int(((fr[0][1] > 0.02) & (fr[0][1] < 0.98)).sum())
        check("A %s: 8 frames vs hint" % label, len(fr) == 8 and np.mean(ious) > 0.96 and min(ious) > 0.95,
              "mean IoU %.4f (min %.4f, max %.4f), soft px f0 %d" % (np.mean(ious), min(ious), max(ious), soft))

    # 2. text bus (sequence mode). bus_move frame 2 == bus.jpg (the reference mask frame); the other frames are
    #    warped motion frames, so they are compared by area stability + against the reference for reference.
    fr = series(os.path.join(OUT, "b_text_bus", "matte.*.exr"), "A", "b_text")
    ref = np.asarray(Image.open(os.path.join(TEXT, "ref_bus_mask.png")).convert("L"), dtype=np.float32) / 255.0
    areas = [float((a > 0.5).mean()) for _, a in fr]
    iou2 = iou(fr[2][1], ref)
    ious_ref = [iou(a, ref) for _, a in fr]
    soft = [int(((a > 0.02) & (a < 0.98)).sum()) for _, a in fr]
    check("B1 text 'bus' frame 2 (== bus.jpg) vs Python reference mask", len(fr) == 6 and iou2 > 0.95,
          "IoU %.4f, area %.3f (ref area %.3f)" % (iou2, areas[2], float((ref > 0.5).mean())))
    check("B2 text tracking 6 frames: tracked areas stable, soft edges present",
          max(areas) - min(areas) < 0.02 and min(soft) > 2000,
          "areas %s; soft px %s" % (", ".join("%.3f" % v for v in areas), ", ".join(str(v) for v in soft)))
    print("      B: IoU vs ref by frame: " + ", ".join("%.3f" % v for v in ious_ref))

    # 3. formats
    for fmt, pat, ch in (("png", "matte.*.png", "Y"), ("dpx", "matte.*.dpx", "R"), ("tif", "matte.*.tif", "Y")):
        fr = series(os.path.join(OUT, "c_fmt_" + fmt, pat), ch, "c_" + fmt)
        ious = [iou(a, hint(i)) for i, (f, a) in enumerate(fr)]
        check("C %s matte sequence vs hint" % fmt.upper(), len(fr) == 2 and min(ious) > 0.94,
              "IoU %s (files: %s)" % (", ".join("%.4f" % v for v in ious), ", ".join(os.path.basename(f) for f, _ in fr)))

    # 4. clip mode EXR box tracking
    fr = series(os.path.join(OUT, "d_clip_exr", "clip.*.exr"), "A", "d_clip")
    ious = [iou(a, hint(i)) for i, (f, a) in enumerate(fr)]
    check("D1 clip mode box tracking 4 frames vs hint", len(fr) == 4 and np.mean(ious) > 0.96,
          "IoU %s mean %.4f" % (", ".join("%.4f" % v for v in ious), np.mean(ious)))

    # 5. clip mode text (frames 0..2; frame 2 == bus.jpg)
    fr = series(os.path.join(OUT, "d_clip_text", "clip_text.*.exr"), "A", "d_clip_text")
    i2 = iou(fr[2][1], ref) if len(fr) == 3 else 0.0
    areas = [float((a > 0.5).mean()) for _, a in fr]
    check("D2 clip mode text 'bus' 3 frames (frame 2 vs reference mask)", len(fr) == 3 and i2 > 0.95 and (max(areas) - min(areas)) < 0.02,
          "f2 vs ref IoU %.4f; areas %s" % (i2, ", ".join("%.3f" % v for v in areas)))

    # 6. clip mode mask clip (static hint frame 0 as mask clip)
    fr = series(os.path.join(OUT, "d_clip_maskclip", "clip_maskclip.*.exr"), "A", "d_clip_maskclip")
    ious = [iou(a, hint(i)) for i, (f, a) in enumerate(fr)]
    check("D3 clip mode Mask clip 2 frames", len(fr) == 2 and ious[0] > 0.96 and ious[1] > 0.93,
          "f0 IoU %.4f, f1 IoU %.4f (static mask clip = hint frame 0)" % (ious[0], ious[1]))

    # 7. resume job (ref frame 1, forward + backward tracking)
    fr = series(os.path.join(OUT, "resume", "matte.*.exr"), "A", "resume")
    ious = [iou(a, hint(i)) for i, (f, a) in enumerate(fr)]
    check("Resume job (ref frame 1) 8 frames vs hint", len(fr) == 8 and np.mean(ious) > 0.96 and min(ious) > 0.95,
          "mean IoU %.4f (min %.4f, max %.4f)" % (np.mean(ious), min(ious), max(ious)))

    # 8. no-input sequence mode: Bake button exported mattes (Range Custom 0..1)
    fs_ = series(os.path.join(OUT, "f_noinput", "matte.*.exr"), "A", "f_noinput")
    ious = [iou(a, hint(i)) for i, (f, a) in enumerate(fs_)]
    check("F no-input node Bake matte sequence vs hint", len(fs_) == 2 and min(ious) > 0.96,
          "IoU %s" % ", ".join("%.4f" % v for v in ious))

    fails = [r for r in results if not r[1]]
    print("== M2 verification: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(results) - len(fails), len(results)))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
