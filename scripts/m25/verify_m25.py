#!/usr/bin/env python3
"""Rotoist M2.5 — verify CorridorKey outputs against the analytic ground-truth alpha of the synthetic green-screen
plates (same formula as tools/m0/make_ck_testdata.py) and A/B against ViTMatte / the SAM hint masks.

Run with tools\\refenv\\Scripts\\python.exe after scripts\\m25\\nuke_m25_tests.py.
"""
import glob
import os
import subprocess
import sys

import numpy as np
from PIL import Image

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OIIOTOOL = os.path.join(ROOT, "third_party", "vcpkg_installed", "x64-windows", "tools", "openimageio", "oiiotool.exe")
OIIO_BIN = os.path.join(ROOT, "third_party", "vcpkg_installed", "x64-windows", "bin")
M0 = os.path.join(ROOT, "cache", "Rotoist", "m0", "ck_test")
TEXT = os.path.join(ROOT, "cache", "Rotoist", "m1", "text_test")
OUT = os.path.join(ROOT, "cache", "Rotoist", "m25", "out")
M2OUT = os.path.join(ROOT, "cache", "Rotoist", "m2", "out")
TMP = os.path.join(ROOT, "cache", "Rotoist", "m25", "verify_tmp")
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


def series(pattern, ch="A", tag="m"):
    files = sorted(glob.glob(pattern))
    return [(f, to_float(f, ch, "%s_%02d" % (tag, i))) for i, f in enumerate(files)]


def gt_alpha(w, h, n, i):
    """Analytic ground-truth alpha of the synthetic plate (make_ck_testdata.py formula)."""
    t = i / max(1, n - 1)
    cx = int(w * (0.30 + 0.40 * t))
    cy = int(h * (0.55 - 0.08 * np.sin(t * 3.1)))
    rx = w * 0.085
    ry = h * 0.22
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)
    return np.clip((1.0 - d) * 6.0 + 0.5, 0.0, 1.0).astype(np.float32)


def metrics(a, gt):
    x = a > 0.5
    y = gt > 0.5
    iou = float((x & y).sum() / max(1, (x | y).sum()))
    sad = float(np.abs(a - gt).mean())
    return iou, sad


def eval_vs_gt(pat, w, h, n, tag, frames=None):
    fr = series(pat, "A", tag)
    idx = list(range(len(fr))) if frames is None else frames
    ious, sads = [], []
    for k, i in enumerate(idx):
        if k >= len(fr):
            break
        gt = gt_alpha(w, h, n, i)
        iou, sad = metrics(fr[k][1], gt)
        ious.append(iou); sads.append(sad)
    return len(fr), ious, sads


def main():
    print("== Rotoist M2.5 verification ==")

    # 1. CorridorKey 2K with SAM hints (K1)
    n2k, iou2k, sad2k = eval_vs_gt(os.path.join(OUT, "ck_2k", "matte.*.exr"), 2048, 1080, 8, "ck2k")
    check("K1 CK 2K box-hint matte vs analytic GT (8 frames)", n2k == 8 and min(iou2k) > 0.85,
          "IoU mean %.4f (min %.4f) · SAD mean %.4f" % (np.mean(iou2k), min(iou2k), np.mean(sad2k)))

    # 2. green-screen CK without hints (K4)
    ngs, iougs, sadgs = eval_vs_gt(os.path.join(OUT, "ck_gs", "matte.*.exr"), 2048, 1080, 8, "ckgs")
    check("K4 CK green-screen (no hint) matte vs analytic GT (8 frames)", ngs == 8 and min(iougs) > 0.85,
          "IoU mean %.4f (min %.4f) · SAD mean %.4f" % (np.mean(iougs), min(iougs), np.mean(sadgs)))

    # 3. A/B vs ViTMatte on the same 2K frames (M2 outputs: box prompt, hair pass on)
    nvt, iouvt, sadvt = eval_vs_gt(os.path.join(M2OUT, "a_exr_box", "matte.*.exr"), 2048, 1080, 8, "vit2k")
    print("      A/B 2K 8 frames vs analytic GT:  CorridorKey(hint): IoU %.4f SAD %.4f  |  ViTMatte(hair): IoU %.4f SAD %.4f"
          % (np.mean(iou2k), np.mean(sad2k), np.mean(iouvt), np.mean(sadvt)))
    check("A/B ViTMatte reference evaluated", nvt == 8 and np.mean(iouvt) > 0.85,
          "ViTMatte IoU mean %.4f SAD %.4f" % (np.mean(iouvt), np.mean(sadvt)))
    # CK should at least match ViTMatte on this smooth synthetic subject (temporal coherence + hints)
    check("A/B: CK(hint) vs ViTMatte (2K) — SAD within +25% of ViTMatte", np.mean(sad2k) <= np.mean(sadvt) * 1.25,
          "CK SAD %.4f vs ViTMatte SAD %.4f" % (np.mean(sad2k), np.mean(sadvt)))

    # 4. ViTMatte -> CorridorKey (K5, frames 0-1)
    nvc, iouvc, sadvc = eval_vs_gt(os.path.join(OUT, "ck_vitck", "matte.*.exr"), 2048, 1080, 8, "ckvc", frames=[0, 1])
    check("K5 ViTMatte→CorridorKey matte vs analytic GT (frames 0-1)", nvc == 2 and min(iouvc) > 0.85,
          "IoU %s · SAD mean %.4f" % (", ".join("%.4f" % v for v in iouvc), np.mean(sadvc)))

    # 5. text 'bus' -> SAM 3.1 track -> CorridorKey on bus_move (K6): frame 2 == bus.jpg
    fr = series(os.path.join(OUT, "ck_bus", "matte.*.exr"), "A", "ckbus")
    ref = np.asarray(Image.open(os.path.join(TEXT, "ref_bus_mask.png")).convert("L"), dtype=np.float32) / 255.0
    if len(fr) == 6:
        iou_bus, _ = metrics(fr[2][1], ref)
        areas = [float((a > 0.5).mean()) for _, a in fr]
        soft = [int(((a > 0.02) & (a < 0.98)).sum()) for _, a in fr]
        check("K6 CK on bus_move: frame 2 vs reference mask", iou_bus > 0.95,
              "IoU %.4f; areas %s; soft px %s" % (iou_bus, ", ".join("%.3f" % v for v in areas), ", ".join(str(v) for v in soft[:3])))
    else:
        check("K6 CK on bus_move: frames", False, "found %d" % len(fr))

    # 6. 4K CK (K7)
    n4k, iou4k, sad4k = eval_vs_gt(os.path.join(OUT, "ck_4k", "matte.*.exr"), 3840, 2160, 4, "ck4k")
    check("K7 CK 4K matte vs analytic GT (4 frames)", n4k == 4 and min(iou4k) > 0.85,
          "IoU mean %.4f (min %.4f) · SAD mean %.4f" % (np.mean(iou4k), min(iou4k), np.mean(sad4k)))

    # 7. reload-after-unload job (K10, PNG input frames 0-1)
    nrl, iourl, sadrl = eval_vs_gt(os.path.join(OUT, "ck_reload", "matte.*.exr"), 2048, 1080, 8, "ckrl", frames=[0, 1])
    check("K10 CK after Unload + reload (PNG plate, frames 0-1) vs GT", nrl == 2 and min(iourl) > 0.85,
          "IoU %s · SAD mean %.4f" % (", ".join("%.4f" % v for v in iourl), np.mean(sadrl)))

    # 8. hint reference (SAM masks used as CK hint in K1) — informational
    hint_iou, hint_sad = [], []
    for i in range(8):
        h = to_float(os.path.join(M0, "hint_2k", "hint.%06d.exr" % i), "Y", "hint_%d" % i)
        gt = gt_alpha(2048, 1080, 8, i)
        a, b = metrics(h, gt)
        hint_iou.append(a); hint_sad.append(b)
    print("      info: synthetic hint masks (m0) vs GT: IoU %.4f, SAD %.4f" % (np.mean(hint_iou), np.mean(hint_sad)))

    fails = [r for r in results if not r[1]]
    print("== M2.5 verification: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(results) - len(fails), len(results)))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
