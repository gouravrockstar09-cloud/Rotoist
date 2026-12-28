#!/usr/bin/env python3
"""Rotoist M3 — verify multi-object / cutout / despill / post / OCIO outputs from the Nuke suite.

Run with tools\\refenv\\Scripts\\python.exe after scripts\\m3\\nuke_m3_tests.py.
"""
import glob
import json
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
EXE = os.path.join(ROOT, "build", "core", "bin", "Release", "rotoist_cli.exe")
OIIOTOOL = os.path.join(ROOT, "third_party", "vcpkg_installed", "x64-windows", "tools", "openimageio", "oiiotool.exe")
OIIO_BIN = os.path.join(ROOT, "third_party", "vcpkg_installed", "x64-windows", "bin")
M0 = os.path.join(ROOT, "cache", "Rotoist", "m0", "ck_test")
M3 = os.path.join(ROOT, "cache", "Rotoist", "m3")
OUT = os.path.join(M3, "out")
TMP = os.path.join(M3, "verify_tmp")
OCIO_CFG = os.path.join(ROOT, "config", "ocio", "studio-config-v4.0.0_aces-v2.0_ocio-v2.5.ocio")
os.makedirs(TMP, exist_ok=True)
ENV = dict(os.environ)
ENV["PATH"] = OIIO_BIN + os.pathsep + ENV.get("PATH", "")

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (" — " + detail if detail else ""), flush=True)


def oiiotool(src, dst, ch=None):
    cmd = [OIIOTOOL, src]
    if ch:
        cmd += ["--ch", ch]
    cmd += ["-d", "uint16", "-o", dst]
    p = subprocess.run(cmd, capture_output=True, text=True, env=ENV)
    if p.returncode != 0 or not os.path.exists(dst):
        raise RuntimeError("oiiotool failed for %s: %s" % (src, (p.stderr or p.stdout)[-300:]))


def to_float(src, ch, tag):
    png = os.path.join(TMP, tag + ".png")
    oiiotool(src, png, ch)
    return np.asarray(Image.open(png), dtype=np.float32) / 65535.0


def to_rgba(src, tag):
    # NOTE: PIL loads RGBA PNGs as 8-bit (0..255) even when the file is 16-bit
    png = os.path.join(TMP, tag + ".png")
    oiiotool(src, png, None)
    im = Image.open(png)
    if im.mode != "RGBA":
        im = im.convert("RGBA")
    arr = np.asarray(im)
    scale = 255.0 if arr.dtype == np.uint8 else 65535.0
    return arr.astype(np.float32) / scale


def iou(a, b):
    x = a > 0.5
    y = b > 0.5
    return float((x & y).sum() / max(1, (x | y).sum()))


def gt_dual(w, h, n, i):
    """Analytic GT alpha of the dual-subject fixture (see tools/m3/make_dual_fixture.py)."""
    t = i / max(1, n - 1)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx1 = w * (0.26 + 0.04 * t); cy1 = h * (0.45 + 0.04 * np.sin(t * 3.1)); rx1 = w * 0.07; ry1 = h * 0.20
    d1 = np.sqrt(((xx - cx1) / rx1) ** 2 + ((yy - cy1) / ry1) ** 2)
    a1 = np.clip((1.0 - d1) * 6.0 + 0.5, 0.0, 1.0)
    cx2 = w * (0.72 - 0.03 * t); cy2 = h * (0.58 - 0.03 * np.sin(t * 2.3 + 0.5)); rx2 = w * 0.06; ry2 = h * 0.17
    d2 = np.sqrt(((xx - cx2) / rx2) ** 2 + ((yy - cy2) / ry2) ** 2)
    a2 = np.clip((1.0 - d2) * 6.0 + 0.5, 0.0, 1.0)
    return np.maximum(a1, a2).astype(np.float32)


def manifests():
    out = []
    for mp in glob.glob(os.path.join(ROOT, "cache", "Rotoist", "jobs", "*", "manifest.json")):
        try:
            with open(mp, "r", encoding="utf-8") as f:
                j = json.load(f)
            j["_dir"] = os.path.dirname(mp)
            out.append(j)
        except Exception:
            pass
    return out


def main():
    print("== Rotoist M3 verification ==")

    # 1. multi-object (Refiner None, Keep intermediates)
    fr = sorted(glob.glob(os.path.join(OUT, "multi_dual", "matte.*.exr")))
    ious = []
    for i, f in enumerate(fr):
        a = to_float(f, "A", "m3_multi_%d" % i)
        ious.append(iou(a, gt_dual(2048, 1080, 4, i)))
    check("M3-1 multi-object 2-box union matte vs GT (4 frames)", len(fr) == 4 and min(ious) > 0.85,
          "IoU %s mean %.4f" % (", ".join("%.4f" % v for v in ious), np.mean(ious) if ious else 0))
    mj = [j for j in manifests() if j.get("prompt", {}).get("type") == "objects" and j.get("output", {}).get("pattern", "").endswith("multi_dual/matte.####.exr")]
    obj_ok = False
    detail = "manifest not found"
    if mj:
        j = mj[0]
        od = j["_dir"]
        objs = j.get("prompt", {}).get("object_list", [])
        has_files = all(os.path.exists(os.path.join(od, "masks", "mask.%06d.obj%d.exr" % (fr_i, k))) for fr_i in (0, 3) for k in (0, 1))
        obj_ok = len(objs) == 2 and j.get("result", {}).get("objects") == 2 and has_files
        detail = "objects=%d result.objects=%s obj mask files=%s" % (len(objs), j.get("result", {}).get("objects"), has_files)
    check("M3-1b manifest object list + per-object mask cache (Keep intermediates)", obj_ok, detail)

    # 2. CK multi-object + cutout + despill
    fr = sorted(glob.glob(os.path.join(OUT, "ck_cutout_dual", "dual.*.exr")))
    a_ious, color_stats = [], []
    for i, f in enumerate(fr):
        rgba = to_rgba(f, "m3_ckcut_%d" % i)
        if rgba.shape[2] != 4:
            raise RuntimeError("cutout EXR is not 4-channel: " + f)
        gt = gt_dual(2048, 1080, 4, i)
        a_ious.append(iou(rgba[..., 3], gt))
        if i in (0, 3):
            core = gt > 0.97
            left = core.copy(); left[:, 1024:] = False
            right = core.copy(); right[:, :1024] = False
            H = rgba.shape[0]
            ml = rgba[left][:, :3].mean(axis=0)      # linear RGB (despilled CK foreground)
            mr = rgba[right][:, :3].mean(axis=0)
            el = np.abs(ml - np.array([0.80, 0.36, 0.18])).mean()
            er = np.abs(mr - np.array([0.65, 0.55, 0.20])).mean()
            color_stats.append((i, ml, mr, float(el), float(er)))
    check("M3-2a CK multi-object cutout alpha vs GT (4 frames)", len(fr) == 4 and min(a_ious) > 0.95,
          "IoU %s mean %.4f" % (", ".join("%.4f" % v for v in a_ious), np.mean(a_ious) if a_ious else 0))
    cs_ok = len(color_stats) == 2 and all(max(el, er) < 0.20 and ml[0] > ml[2] and mr[0] > mr[2] for (_, ml, mr, el, er) in color_stats)
    cs_txt = " | ".join("f%d left RGB (%.2f,%.2f,%.2f) err %.3f · right RGB (%.2f,%.2f,%.2f) err %.3f" % (i, ml[0], ml[1], ml[2], el, mr[0], mr[1], mr[2], er) for (i, ml, mr, el, er) in color_stats)
    check("M3-2b CK cutout foreground RGB ≈ despilled subject colours (linear, correct channel order)", cs_ok, cs_txt)
    ckj = [j for j in manifests() if j.get("output", {}).get("pattern", "").endswith("ck_cutout_dual/dual.####.exr")]
    ck_ok = False; ck_det = "manifest not found"
    if ckj:
        j = ckj[0]
        ck = j.get("corridorkey", {})
        ck_ok = (j.get("output", {}).get("mode") == "cutout" and ck.get("cutout") is True and abs(float(ck.get("despill", 0)) - 0.5) < 1e-6
                 and ck.get("hint_from") == "sam-mask" and j.get("prompt", {}).get("type") == "objects")
        ck_det = "mode=%s ck.cutout=%s despill=%s hint_from=%s elapsed=%.2fs peak_alloc=%.0fMB" % (
            j.get("output", {}).get("mode"), ck.get("cutout"), ck.get("despill"), ck.get("hint_from"), float(ck.get("elapsed_s", 0)), float(ck.get("peak_alloc_mb", 0)))
    check("M3-2c CK manifest: cutout output + despill 0.5 + SAM-union hint", ck_ok, ck_det)

    # 3. cutout PNG (plate + alpha)
    fr = sorted(glob.glob(os.path.join(OUT, "cutout_png", "matte.*.png")))
    a_ious, rgb_errs = [], []
    for i, f in enumerate(fr):
        # read the exported PNG directly (an oiiotool round-trip applies associated-alpha handling and zeroes RGB under A=0)
        rgba = np.asarray(Image.open(f).convert("RGBA"), dtype=np.float32) / 255.0
        hgt = to_float(os.path.join(M0, "hint_2k", "hint.%06d.exr" % i), "Y", "m3_hint_%d" % i)
        a_ious.append(iou(rgba[..., 3], hgt))
        src_png = os.path.join(TMP, "m3_src_%d.png" % i)
        subprocess.run([OIIOTOOL, os.path.join(M0, "plate_2k", "plate.%06d.exr" % i), "-d", "uint16", "-o", src_png], check=True, capture_output=True, env=ENV)
        # oiiotool without an OCIO config writes the linear EXR values unchanged into the PNG; the Rotoist cutout
        # PNG is display-referred sRGB (standard PNG encoding), so compare against linear->sRGB of those values.
        src_arr = np.asarray(Image.open(src_png).convert("RGB"))
        src_lin = src_arr.astype(np.float32) / (255.0 if src_arr.dtype == np.uint8 else 65535.0)
        src_srgb = np.where(src_lin <= 0.0031308, 12.92 * src_lin, 1.055 * np.power(np.maximum(src_lin, 0.0), 1.0 / 2.4) - 0.055)
        rgb_errs.append(float(np.abs(rgba[..., :3] - src_srgb).mean()))
    check("M3-3 RGBA cutout PNG: alpha vs hint + RGB = plate display values", len(fr) == 2 and min(a_ious) > 0.96 and max(rgb_errs) < 0.03,
          "alpha IoU %s · RGB mean abs diff vs source %s" % (", ".join("%.4f" % v for v in a_ious), ", ".join("%.4f" % v for v in rgb_errs)))

    # 4. clip mode cutout: RGB = source plate (linear), A = matte
    fr = sorted(glob.glob(os.path.join(OUT, "clip_cutout", "clip.*.exr")))
    a_ious, r_errs, r_vs_a = [], [], []
    for i, f in enumerate(fr):
        a_ch = to_float(f, "A", "m3_clipcut_A_%d" % i)
        r_ch = to_float(f, "R", "m3_clipcut_R_%d" % i)
        src_r = to_float(os.path.join(M0, "plate_2k", "plate.%06d.exr" % i), "R", "m3_clipcut_srcR_%d" % i)
        hgt = to_float(os.path.join(M0, "hint_2k", "hint.%06d.exr" % i), "Y", "m3_hint_%d" % i)
        a_ious.append(iou(a_ch, hgt))
        r_errs.append(float(np.abs(r_ch - src_r).mean()))
        r_vs_a.append(float(np.abs(r_ch - a_ch).mean()))
    check("M3-4 clip mode RGBA cutout: A = matte, R = source plate linear", len(fr) == 2 and min(a_ious) > 0.95 and max(r_errs) < 0.005 and min(r_vs_a) > 0.03,
          "A IoU %s · R vs source mean abs diff %s · R vs A %s" % (", ".join("%.4f" % v for v in a_ious), ", ".join("%.5f" % v for v in r_errs), ", ".join("%.4f" % v for v in r_vs_a)))

    # 5. post ops
    clean_ref = (np.asarray(Image.open(os.path.join(M3, "post", "mask_clean.png")).convert("L")) > 127)
    a = to_float(os.path.join(OUT, "post_clean", "matte.0000.exr"), "A", "m3_post_clean") > 0.5
    diff = int((a != clean_ref).sum())
    check("M3-5a node sprinkles(30)+fill-holes(60) restores clean mask exactly", diff == 0, "diff px %d" % diff)
    h0 = to_float(os.path.join(M0, "hint_2k", "hint.000000.exr"), "Y", "m3_hint_0")
    g = to_float(os.path.join(OUT, "post_guided", "matte.0000.exr"), "A", "m3_post_guided")
    ig = iou(g, h0)
    check("M3-5b node guided filter (r=8, eps=0.01) matte vs hint", ig > 0.975, "IoU %.4f (plain ViTMatte 0.9732)" % ig)
    t0 = to_float(os.path.join(OUT, "post_temporal", "matte.0000.exr"), "A", "m3_temporal_0")
    t1 = to_float(os.path.join(OUT, "post_temporal", "matte.0001.exr"), "A", "m3_temporal_1")
    p0 = to_float(os.path.join(OUT, "post_plain", "matte.0000.exr"), "A", "m3_plain_0")
    p1 = to_float(os.path.join(OUT, "post_plain", "matte.0001.exr"), "A", "m3_plain_1")
    d0 = float(np.abs(t0 - p0).max()); d1 = float(np.abs(t1 - p1).mean())
    check("M3-5c node temporal smooth (0.5): frame 0 untouched, frame 1 edge-blended", d0 < 1e-6 and d1 > 1e-4 and float(t1.min()) >= 0 and float(t1.max()) <= 1,
          "f0 max diff %.2e · f1 mean diff %.5f · range [%.3f, %.3f]" % (d0, d1, float(t1.min()), float(t1.max())))

    # 6. OCIO
    oc = to_float(os.path.join(OUT, "ocio_cct", "matte.0000.exr"), "A", "m3_ocio_cct")
    i_oc = iou(oc, h0)
    check("M3-6 node Input OCIO space = ACEScct (encoded plate -> SAM box mask) vs hint", i_oc > 0.90, "IoU %.4f" % i_oc)
    lin = os.path.join(M3, "ocio", "lin", "plate.000000.exr")
    cct = os.path.join(TMP, "rt_cct.exr")
    back = os.path.join(TMP, "rt_back.exr")
    r1 = subprocess.run([EXE, "ocio", "convert", lin, cct, "--from", "scene_linear", "--to", "ACEScct", "--config", OCIO_CFG, "--bits", "32"], capture_output=True, text=True)
    r2 = subprocess.run([EXE, "ocio", "convert", cct, back, "--from", "ACEScct", "--to", "scene_linear", "--config", OCIO_CFG, "--bits", "32"], capture_output=True, text=True)
    if r1.returncode == 0 and r2.returncode == 0:
        x = to_float(lin, "R", "m3_ocio_orig")
        y = to_float(back, "R", "m3_ocio_back")
        md = float(np.abs(x - y).mean()); mx = float(np.abs(x - y).max())
        check("M3-6b CLI OCIO roundtrip scene_linear -> ACEScct -> scene_linear", md < 1e-4 and mx < 2e-3, "R mean abs diff %.2e, max %.2e" % (md, mx))
    else:
        check("M3-6b CLI OCIO roundtrip", False, (r1.stderr + r2.stderr)[-200:])

    fails = [r for r in results if not r[1]]
    print("== M3 verification: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(results) - len(fails), len(results)))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
