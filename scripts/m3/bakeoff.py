#!/usr/bin/env python3
"""Rotoist M3 — quality bake-off on the synthetic 2K plate (8 frames, box prompt) vs analytic GT + hint masks.

Variants run through rotoist_cli (ViTMatte options, post ops) and against the M2.5 CorridorKey outputs
(cache/Rotoist/m25/out/ck_2k = SAM hint, ck_gs = green screen, ck_vitck / m2 a_exr_box = ViTMatte refs).
Prints a table (IoU vs GT, SAD vs GT, IoU vs hint, soft px, time) and writes cache/Rotoist/m3/bakeoff.txt.
"""
import glob
import os
import re
import subprocess
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXE = os.path.join(ROOT, "build", "core", "bin", "Release", "rotoist_cli.exe")
OIIOTOOL = os.path.join(ROOT, "third_party", "vcpkg_installed", "x64-windows", "tools", "openimageio", "oiiotool.exe")
OIIO_BIN = os.path.join(ROOT, "third_party", "vcpkg_installed", "x64-windows", "bin")
M0 = os.path.join(ROOT, "cache", "Rotoist", "m0", "ck_test")
M25 = os.path.join(ROOT, "cache", "Rotoist", "m25", "out")
M2 = os.path.join(ROOT, "cache", "Rotoist", "m2", "out")
OUT = os.path.join(ROOT, "cache", "Rotoist", "m3", "bakeoff")
TMP = os.path.join(OUT, "tmp")
os.makedirs(TMP, exist_ok=True)
ENV = dict(os.environ)
ENV["PATH"] = r"C:\Program Files\Nuke17.1v2" + os.pathsep + OIIO_BIN + os.pathsep + ENV.get("PATH", "")


def to_float(src, ch, tag):
    png = os.path.join(TMP, tag + ".png")
    subprocess.run([OIIOTOOL, src, "--ch", ch, "-d", "uint16", "-o", png], check=True, capture_output=True, env=ENV)
    return np.asarray(Image.open(png), dtype=np.float32) / 65535.0


def gt_alpha(w, h, n, i):
    t = i / max(1, n - 1)
    cx = int(w * (0.30 + 0.40 * t)); cy = int(h * (0.55 - 0.08 * np.sin(t * 3.1)))
    rx = w * 0.085; ry = h * 0.22
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)
    return np.clip((1.0 - d) * 6.0 + 0.5, 0.0, 1.0).astype(np.float32)


def iou(a, b):
    x = a > 0.5; y = b > 0.5
    return float((x & y).sum() / max(1, (x | y).sum()))


def metrics(pattern, ch, tag):
    files = sorted(glob.glob(pattern))
    ious, sads, ihints, softs = [], [], [], []
    for i, f in enumerate(files):
        a = to_float(f, ch, "%s_%d" % (tag, i))
        g = gt_alpha(2048, 1080, 8, i)
        h = to_float(os.path.join(M0, "hint_2k", "hint.%06d.exr" % i), "Y", "hint_%d" % i)
        ious.append(iou(a, g)); sads.append(float(np.abs(a - g).mean())); ihints.append(iou(a, h))
        softs.append(int(((a > 0.02) & (a < 0.98)).sum()))
    return len(files), float(np.mean(ious)), float(np.mean(sads)), float(np.mean(ihints)), int(np.mean(softs)) if softs else 0


def run_variant(slug, args):
    out = os.path.join(OUT, slug)
    r = subprocess.run([EXE, "run", "--input", os.path.join(M0, "plate_2k"), "--output", out,
                        "--box", "435", "350", "793", "838", "--device", "cuda", "--threads", "8"] + args,
                       capture_output=True, text=True, env=ENV)
    if r.returncode != 0:
        raise RuntimeError("CLI failed for %s: %s" % (slug, (r.stderr or r.stdout)[-300:]))
    m = re.search(r"done: \d+ frames in ([\d.]+) s", r.stdout)
    t = float(m.group(1)) if m else 0.0
    return metrics(os.path.join(out, "plate_matte.*.exr"), "A", "v_" + slug) + (t,)


def main():
    rows = []
    for label, slug, args in (
        ("SAM mask (refiner none)", "sam_mask", ["--refiner", "none"]),
        ("ViTMatte-S (hair off)", "vit_nohair", ["--refiner", "vitmatte", "--vitmatte-model", "small"]),
        ("ViTMatte-S + hair pass", "vit_hair", ["--refiner", "vitmatte", "--vitmatte-model", "small", "--hair-pass"]),
        ("ViTMatte-S + BiRefNet guide", "vit_guide", ["--refiner", "vitmatte", "--vitmatte-model", "small", "--guide"]),
        ("ViTMatte-S + guided filter r8", "vit_guided", ["--refiner", "vitmatte", "--vitmatte-model", "small", "--guided-radius", "8", "--guided-eps", "0.01"]),
    ):
        n, gi, gs, hi, soft, t = run_variant(slug, args)
        rows.append((label, n, gi, gs, hi, soft, t))

    ck_files = [
        ("CorridorKey + SAM hint (M2.5 K1)", os.path.join(M25, "ck_2k", "matte.*.exr"), "A", "ck2k"),
        ("CorridorKey green screen, no hint (M2.5 K4)", os.path.join(M25, "ck_gs", "matte.*.exr"), "A", "ckgs"),
    ]
    for label, pat, ch, tag in ck_files:
        if glob.glob(pat):
            n, gi, gs, hi, soft = metrics(pat, ch, tag)
            rows.append((label, n, gi, gs, hi, soft, float("nan")))
        else:
            rows.append((label, 0, 0, 0, 0, 0, float("nan")))

    lines = []
    lines.append("Rotoist M3 quality bake-off — plate_2k (2048x1080, 8 frames, box prompt), synthetic GT alpha")
    lines.append("%-44s %5s %8s %9s %9s %9s %8s" % ("variant", "n", "IoU/GT", "SAD/GT", "IoU/hint", "softpx", "time s"))
    for label, n, gi, gs, hi, soft, t in rows:
        ts = ("%8.2f" % t) if t == t else "     (CK)"
        lines.append("%-44s %5d %8.4f %9.4f %9.4f %9d %s" % (label, n, gi, gs, hi, soft, ts))
    lines.append("")
    lines.append("Note: SAM mask / ViTMatte variants run through rotoist_cli (loads models per run, so 'time s' includes ~6-8 s session load);")
    lines.append("CorridorKey numbers are the M2.5 node runs (2K CK 8.88 s, green screen 7.65 s, worker loaded). softpx = edge band 0.02..0.98.")
    text = "\n".join(lines)
    print(text)
    with open(os.path.join(ROOT, "cache", "Rotoist", "m3", "bakeoff.txt"), "w", encoding="utf-8") as f:
        f.write(text + "\n")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
