#!/usr/bin/env python3
"""M5 verification: cache outputs geometry/pixels, combined = max(per-object), layout rules, CK + green-screen matte
quality vs analytic GT, group output vs cache matte. Run with tools\\refenv\\Scripts\\python.exe scripts\\m5\\verify_m5.py
"""
import glob
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent.parent
M5 = ROOT / "cache" / "Rotoist" / "m5"
VER = M5 / "verify"
TMP = M5 / "verify_tmp"
LOG = M5 / "verify_m5.log"
RES = M5 / "verify_m5.result.txt"
OIIO = ROOT / "third_party" / "vcpkg_installed" / "x64-windows" / "tools" / "openimageio" / "oiiotool.exe"
OIIO_BIN = ROOT / "third_party" / "vcpkg_installed" / "x64-windows" / "bin"
ENV = dict(os.environ)
ENV["PATH"] = os.pathsep.join([r"C:\Program Files\Nuke17.1v2", str(OIIO_BIN), ENV.get("PATH", "")])
checks, lines = [], []


def log(s):
    lines.append(str(s))
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


def gray(exr, ch="A", tag="x"):
    png = TMP / ("%s_%s.png" % (tag.replace("/", "_").replace("\\", "_"), ch))
    r = subprocess.run([str(OIIO), str(exr), "--ch", ch, "-d", "uint16", "-o", str(png)], capture_output=True, env=ENV)
    if r.returncode != 0:
        raise RuntimeError("oiiotool failed for %s: %s" % (exr, (r.stderr or b"").decode("utf-8", "replace")[-200:]))
    return np.asarray(Image.open(png), dtype=np.float32) / 65535.0


def gt_alpha(w, h, n, i):
    t = i / max(1, n - 1)
    cx = int(w * (0.30 + 0.40 * t)); cy = int(h * (0.55 - 0.08 * np.sin(t * 3.1)))
    rx = w * 0.085; ry = h * 0.22
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)
    return np.clip((1.0 - d) * 6.0 + 0.5, 0.0, 1.0).astype(np.float32)


def iou_sad(a, gt):
    x = a > 0.5; y = gt > 0.5
    iou = float((x & y).sum() / max(1, (x | y).sum()))
    return iou, float(np.abs(a - gt).mean())


def main():
    if TMP.exists():
        import shutil
        shutil.rmtree(TMP, ignore_errors=True)
    TMP.mkdir(parents=True, exist_ok=True)
    print("== Rotoist M5 verification ==")

    # ---------------- T1: Draft single object Both + group render ----------------
    t1 = VER / "t1_ball"
    comb = [t1 / ("out/combined/combined.%04d.exr" % f) for f in (0, 1)]
    obj = [t1 / ("out/objects/obj01_ball/obj01_ball.%04d.exr" % f) for f in (0, 1)]
    grp = VER / "t1_group" / "group_write.0000.exr"
    ok_exist = all(p.is_file() for p in comb + obj) and grp.is_file()
    check("V1 t1 Both outputs + group Write render exist", ok_exist, "files=%d" % len(list(t1.rglob("*.exr"))))
    if ok_exist:
        a0 = gray(comb[0], "A", "t1c0"); o0 = gray(obj[0], "A", "t1o0"); o1 = gray(obj[1], "A", "t1o1")
        ga = gray(grp, "A", "t1ga"); gr = gray(grp, "R", "t1gr")
        check("V2 t1 matte dimensions 2048x1080, valid alpha range", a0.shape == (1080, 2048) and 0.0 <= a0.min() and a0.max() <= 1.0001 and a0.mean() > 0.02,
              "shape %s min %.3f max %.3f mean %.4f" % (a0.shape, a0.min(), a0.max(), a0.mean()))
        check("V3 t1 single-object combined == object matte; group Output (A and R) == cached combined matte (frame 0)",
              float(np.abs(a0 - o0).max()) == 0.0 and float(np.abs(ga - a0).max()) < 2.0 / 65535.0 and float(np.abs(gr - ga).max()) < 2.0 / 65535.0,
              "comb-obj %.5f · groupA-comb %.5f · groupR-groupA %.5f" % (float(np.abs(a0 - o0).max()), float(np.abs(ga - a0).max()), float(np.abs(gr - ga).max())))
        check("V4 t1 frame 1 matte non-empty and differs from frame 0 (moving subject)", o1.mean() > 0.02 and float(np.abs(o1 - o0).mean()) > 0.0005,
              "f1 mean %.4f diff f0 %.5f" % (o1.mean(), float(np.abs(o1 - o0).mean())))
    json_ok = False
    try:
        sel = json.load(open(t1 / "analysis/selection/selection.json", encoding="utf-8"))
        pl = json.load(open(t1 / "analysis/plan.json", encoding="utf-8"))
        info = json.load(open(t1 / "rotoist_info.json", encoding="utf-8"))
        json_ok = (sel["outputs"] == {"combined": True, "separate": True} and sel["objects"][0]["label"] == "ball"
                   and sel["objects"][0]["mask_rel"] == "analysis/selection/obj01_ball.png"
                   and pl["ok"] and pl["objects"][0]["pipeline"]["refiner"] == "vitmatte"
                   and info["status"] == "done")
    except Exception as exc:
        log("metadata error: %s" % exc)
    check("V5 t1 cache metadata: selection/plan/info JSON consistent", json_ok)

    # ---------------- T4: dual layouts ----------------
    both = VER / "t4_both"; sep = VER / "t4_sep"; conly = VER / "t4_comb"
    ok4 = True
    for f in (0, 1):
        c = gray(both / ("out/combined/combined.%04d.exr" % f), "A", "t4c%d" % f)
        a = gray(both / ("out/objects/obj01_ball/obj01_ball.%04d.exr" % f), "A", "t4a%d" % f)
        b = gray(both / ("out/objects/obj02_car/obj02_car.%04d.exr" % f), "A", "t4b%d" % f)
        want = np.maximum(a, b)
        d1 = float(np.abs(c - want).max())
        # separate-only outputs should match the both-run per-object mattes (independent GPU rerun: allow tiny non-determinism)
        a2 = gray(sep / ("out/objects/obj01_ball/obj01_ball.%04d.exr" % f), "A", "t4a2_%d" % f)
        b2 = gray(sep / ("out/objects/obj02_car/obj02_car.%04d.exr" % f), "A", "t4b2_%d" % f)
        d2 = max(float(np.abs(a - a2).max()), float(np.abs(b - b2).max()))
        m2 = max(float(np.abs(a - a2).mean()), float(np.abs(b - b2).mean()))
        # combined-only outputs equal max of work per-object mattes (same run: exact)
        c3 = gray(conly / ("out/combined/combined.%04d.exr" % f), "A", "t4c3_%d" % f)
        a3 = gray(conly / ("work/objects/obj01_ball/obj01_ball.%04d.exr" % f), "A", "t4a3_%d" % f)
        b3 = gray(conly / ("work/objects/obj02_car/obj02_car.%04d.exr" % f), "A", "t4b3_%d" % f)
        d3 = float(np.abs(c3 - np.maximum(a3, b3)).max())
        d4 = max(float(np.abs(a - a3).max()), float(np.abs(b - b3).max()))
        m4 = max(float(np.abs(a - a3).mean()), float(np.abs(b - b3).mean()))
        ok4 = ok4 and d1 <= 2.0 / 65535.0 + 1e-5 and d3 <= 2.0 / 65535.0 + 1e-5 and d2 <= 0.05 and m2 <= 0.01 and d4 <= 0.05 and m4 <= 0.01
        log("  f%d: both_union_diff %.6f · both_vs_sep max %.4f mean %.5f · combonly_union_diff %.6f · cross-run max %.4f mean %.5f · areas %.3f/%.3f" % (
            f, d1, d2, m2, d3, d4, m4, float((a > 0.5).mean()), float((b > 0.5).mean())))
    check("V6 t4 dual mattes: combined == max(obj1,obj2) exact; combined-only union == work mattes exact; rerun consistency (mean<0.01)", ok4)
    sep_out = sorted(p.name for p in (sep / "out").rglob("*.exr"))
    sep_comb = glob.glob(str(sep / "out/combined/*.exr"))
    conly_out = sorted(p.name for p in (conly / "out").rglob("*.exr"))
    conly_objs = glob.glob(str(conly / "out/objects/**/*.exr"), recursive=True)
    check("V7 t4 layouts: separate-only has no combined files; combined-only has no out/objects files",
          len(sep_out) == 4 and not sep_comb and conly_out == ["combined.0000.exr", "combined.0001.exr"] and not conly_objs,
          "sep=%d sep_comb=%d conly=%s conly_objs=%d" % (len(sep_out), len(sep_comb), conly_out, len(conly_objs)))

    # ---------------- T5: Standard character CK matte + green-screen CK matte vs analytic GT ----------------
    gt_ious, gt_sads, gs_ious, gs_sads = [], [], [], []
    for f in (0, 1):
        gt = gt_alpha(2048, 1080, 8, f)
        a = gray(VER / ("t5_ck_char/out/combined/combined.%04d.exr" % f), "A", "t5ck%d" % f)
        iou, sad = iou_sad(a, gt); gt_ious.append(iou); gt_sads.append(sad)
        b = gray(VER / ("t5_green/out/keying/no_hint_standard/no_hint_standard.%04d.exr" % f), "A", "t5gs%d" % f)
        iou2, sad2 = iou_sad(b, gt); gs_ious.append(iou2); gs_sads.append(sad2)
    check("V8 Standard character ViTMatte -> CorridorKey matte vs analytic GT", len(gt_ious) == 2 and min(gt_ious) > 0.90,
          "IoU %s mean %.4f · SAD mean %.4f" % (["%.4f" % x for x in gt_ious], np.mean(gt_ious), np.mean(gt_sads)))
    check("V9 green-screen CorridorKey (no hint) matte vs analytic GT", len(gs_ious) == 2 and min(gs_ious) > 0.90,
          "IoU %s mean %.4f · SAD mean %.4f" % (["%.4f" % x for x in gs_ious], np.mean(gs_ious), np.mean(gs_sads)))
    mans = []
    for pat in (VER / "t5_ck_char/work/engine_cache/jobs/*/manifest.json", VER / "t5_green/work/engine_cache/jobs/*/manifest.json"):
        for p in glob.glob(str(pat)):
            try:
                mans.append(json.load(open(p, encoding="utf-8")))
            except Exception:
                pass
    modes = [(m.get("refiner") or {}).get("mode") for m in mans]
    prompts = [(m.get("prompt") or {}).get("type") for m in mans]
    ck_blocks = [m.get("corridorkey") or {} for m in mans if m.get("corridorkey")]
    ck_char = any((m.get("refiner") or {}).get("mode") == "vitmatte_ck" and (m.get("corridorkey") or {}).get("hint_from") == "vitmatte" for m in mans)
    ck_green = any((m.get("prompt") or {}).get("type") == "none" and (m.get("corridorkey") or {}).get("hint_frames") is False for m in mans)
    check("V10 t5 engine manifests: character job used vitmatte_ck (ViTMatte hint); green-screen job used prompt none + corridorkey (no hint)",
          "vitmatte_ck" in modes and "none" in prompts and ck_char and ck_green and len(ck_blocks) >= 2,
          "modes=%s prompts=%s ck_blocks=%d" % (modes, prompts, len(ck_blocks)))

    fails = [c for c in checks if not c[1]]
    RES.write_text(("PASS" if not fails else "FAIL") + "\n" + "\n".join(
        ("PASS " if ok else "FAIL ") + n + " - " + d for n, ok, d in checks) + "\n", encoding="utf-8")
    log("== M5 verification: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    print(LOG.read_text(encoding="utf-8"))
    return 0 if not fails else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
