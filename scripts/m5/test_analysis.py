#!/usr/bin/env python3
"""M5 analysis helper tests (SAM 3.1 proposals/click/box, MobileNetV3 classifier, metrics, green-screen, fallback).

Run: tools\\refenv\\Scripts\\python.exe scripts\\m5\\test_analysis.py
Needs CUDA runtime DLLs reachable (Nuke dir + refenv torch/lib prepended to PATH by the test).
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent.parent
M5 = ROOT / "cache" / "Rotoist" / "m5"
OUT = M5 / "test_analysis"
LOG = M5 / "test_analysis.log"
RES = M5 / "test_analysis.result.txt"
HELPER = ROOT / "engine" / "rotoist_analysis.py"
MODELS = ROOT / "models"
PLATE = ROOT / "cache" / "Rotoist" / "m2" / "inputs" / "plate_2k_png" / "plate.000000.png"
BUS = ROOT / "cache" / "Rotoist" / "m1" / "text_test" / "bus_move" / "bus.000000.png"

checks = []
lines = []


def log(s):
    lines.append(str(s))
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


class Helper:
    def __init__(self, log_path):
        env = dict(os.environ)
        for var in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE"):
            env.pop(var, None)
        paths = [r"C:\Program Files\Nuke17.1v2", str(ROOT / "tools" / "refenv" / "Lib" / "site-packages" / "torch" / "lib")]
        env["PATH"] = os.pathsep.join(paths + [env.get("PATH", "")])
        env["PYTHONUNBUFFERED"] = "1"; env["PYTHONIOENCODING"] = "utf-8"; env["PYTHONNOUSERSITE"] = "1"
        self.err = open(log_path, "ab")
        self.p = subprocess.Popen([sys.executable, "-u", str(HELPER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=self.err, text=True, encoding="utf-8", errors="replace",
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env=env, cwd=str(ROOT / "engine"))

    def call(self, req, timeout=240):
        t0 = time.time()
        self.p.stdin.write(json.dumps(req) + "\n"); self.p.stdin.flush()
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("helper died rc=%s" % self.p.poll())
        r = json.loads(line)
        r["_elapsed"] = time.time() - t0
        return r

    def close(self):
        try:
            self.call({"cmd": "shutdown"}, timeout=10)
        except Exception:
            pass
        try:
            self.p.wait(timeout=5)
        except Exception:
            self.p.kill()
        try:
            self.err.close()
        except Exception:
            pass


def main():
    if OUT.exists():
        shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True, exist_ok=True)
    helper_log = M5 / "test_analysis_stderr.log"
    if helper_log.exists():
        helper_log.unlink()
    h = Helper(helper_log)
    try:
        # ---------------- plate: synthetic green-screen ellipse ----------------
        o = OUT / "plate"; o.mkdir()
        r = h.call({"cmd": "init", "image": str(PLATE), "models_dir": str(MODELS), "out_dir": str(o), "use_cuda": True})
        init = r
        check("A1 init plate: 2048x1080, CUDA provider, classifier loaded, fast", r.get("ok") and r.get("width") == 2048
              and r.get("height") == 1080 and "CUDAExecutionProvider" in (r.get("providers") or []) and r.get("classifier")
              and r.get("encoder_ms", 1e9) < 8000 and r["_elapsed"] < 12,
              "elapsed %.2fs load %.0fms enc %.0fms providers=%s" % (r["_elapsed"], r.get("load_ms", 0), r.get("encoder_ms", 0), r.get("providers")))
        gs = r.get("green_screen") or {}
        check("A2 green-screen detection on synthetic green plate", gs.get("green_screen") and gs.get("key") == "green" and gs.get("fraction", 0) > 0.9, str(gs))
        r = h.call({"cmd": "segment", "box": [0.35, 0.3, 0.65, 0.8]})
        m = r.get("metrics") or {}
        check("A3 box prompt returns ellipse mask with metrics", r.get("ok") and os.path.isfile(r.get("mask_file", ""))
              and 0.08 < m.get("area_frac", 0) < 0.16 and 1.4 < m.get("complexity", 0) < 3.5
              and abs(m.get("bbox", [0, 0, 0, 0])[0] - 0.338) < 0.02 and r["_elapsed"] < 2.0,
              "area %.4f cplx %.2f bbox %s %.2fs" % (m.get("area_frac", -1), m.get("complexity", -1), m.get("bbox"), r["_elapsed"]))
        check("A4 box prompt classification low-confidence synthetic falls back to object category",
              r.get("ok") and r.get("category") in ("object", "ball", "vehicle") and 0.0 <= r.get("confidence", 1) <= 1.0,
              "%s / %s %.2f" % (r.get("label"), r.get("category"), r.get("confidence", 0)))
        r = h.call({"cmd": "foreground_hint", "grid": 3, "max": 6})
        fm = r.get("metrics") or {}
        fg0 = float(fm.get("area_frac", 0.0))
        fg_file = r.get("mask_file", "")
        check("A4b foreground_hint builds rough full-foreground keying hint (all non-screen foreground, screen removed, reflections metric)",
              r.get("ok") and r.get("label") == "foreground" and r.get("category") == "foreground"
              and r.get("source") == "foreground_hint" and os.path.isfile(fg_file)
              and 0.05 < fg0 < 0.45 and 0.55 < float(fm.get("screen_frac", 0.0)) < 0.95
              and fm.get("reflection_fixed_frac") is not None and r["_elapsed"] < 25.0,
              "area %.3f screen %.3f chroma_fg %.3f refl_fixed %.4f %.2fs" % (
                  fg0, fm.get("screen_frac", -1), fm.get("chroma_foreground_frac", -1),
                  fm.get("reflection_fixed_frac", -1), r["_elapsed"]))
        # reflection on a foreground door: blue screen colour inside foreground must stay foreground (no chroma hole)
        refl_img = OUT / "reflection.png"
        im = Image.new("RGB", (640, 360), (25, 90, 220))
        dr = ImageDraw.Draw(im)
        dr.rectangle((0, 0, 260, 359), fill=(120, 82, 50))         # door (foreground, touches frame edge)
        dr.rectangle((0, 100, 100, 220), fill=(25, 90, 220))      # blue-screen reflection on the door (touches border)
        dr.ellipse((320, 80, 520, 340), fill=(180, 140, 110))      # character (foreground)
        im.save(str(refl_img))
        o2 = OUT / "refl"; o2.mkdir()
        r = h.call({"cmd": "init", "image": str(refl_img), "models_dir": str(MODELS), "out_dir": str(o2), "use_cuda": True})
        r = h.call({"cmd": "foreground_hint", "grid": 2, "max": 2})
        fm2 = r.get("metrics") or {}
        mask_arr = np.asarray(Image.open(r.get("mask_file", "")).convert("L")) if os.path.isfile(r.get("mask_file", "")) else None
        base_ok = bool(r.get("ok") and mask_arr is not None and mask_arr[160, 50] < 128 and mask_arr[10, 620] < 128
                       and 0.4 < float(fm2.get("area_frac", 0.0)) < 0.7)
        # object-aware reflection protection: reflection on foreground door is protected by a foreground-object
        # proposal; the main backdrop is never protected; a real screen gap with no foreground-object evidence stays
        # background. Call the internal mask builder directly with explicit SAM masks (deterministic, no SAM run).
        sys.path.insert(0, str(ROOT / "engine"))
        import rotoist_analysis as RA
        gap_rgb = np.zeros((360, 640, 3), np.uint8)
        gap_rgb[:, :] = (25, 90, 220)                              # blue screen backdrop
        gap_rgb[:, :260] = (120, 82, 50)                           # foreground door
        gap_rgb[100:220, :100] = (25, 90, 220)                     # blue-screen reflection on the door
        gap_rgb[280:300, 260:] = (120, 82, 50)                     # foreground bar across the screen
        door_mask = np.zeros((360, 640), dtype=bool)
        door_mask[:, :261] = True
        screen_prop = np.zeros((360, 640), dtype=bool)
        screen_prop[:300, :] = True                                # mixed proposal covering backdrop+door (must not protect backdrop)
        fg3, protect3, meta3 = RA._foreground_hint_mask(gap_rgb, [door_mask, screen_prop])
        refl_fg = bool(fg3[160, 50])                               # reflection on door stays foreground
        backdrop_bg = bool(not fg3[10, 620])                       # main backdrop stays screen
        gap_bg = bool(not fg3[330, 400])                           # real screen gap below bar stays screen
        check("A4d foreground_hint protects object-verified reflections, never the main backdrop or unverified screen gaps",
              base_ok and refl_fg and backdrop_bg and gap_bg and 0.005 < float(meta3.get("reflection_fixed_frac", 0.0)) < 0.2
              and 0.40 < float(fg3.mean()) < 0.65 and bool(protect3.any()),
              "base_ok=%s refl_fg=%s backdrop_bg=%s gap_bg=%s area=%.3f refl_fixed=%.4f protect=%.3f" % (
                  base_ok, refl_fg, backdrop_bg, gap_bg, float(fg3.mean()),
                  float(meta3.get("reflection_fixed_frac", 0.0)), float(protect3.mean())))
        # f32-like close shot: reflection component is 60% of the largest (main) backdrop area -> must still be
        # protected when a foreground-object proposal covers it; main backdrop covered by a mixed proposal stays screen.
        f32_rgb = np.zeros((360, 640, 3), np.uint8)
        f32_rgb[:, :] = (120, 82, 50)                              # foreground wall/door
        f32_rgb[0:200, 400:640] = (25, 90, 220)                    # main blue backdrop (largest, 0.208)
        f32_rgb[60:300, 0:120] = (25, 90, 220)                     # reflection on door (0.125 = 60% of largest)
        f32_door = np.zeros((360, 640), dtype=bool)
        f32_door[:, :301] = True
        f32_scr = np.zeros((360, 640), dtype=bool)
        f32_scr[:, 400:640] = True                                 # mixed proposal covering backdrop+wall
        fg4, prot4, meta4 = RA._foreground_hint_mask(f32_rgb, [f32_door, f32_scr])
        check("A4e foreground_hint protects a reflection larger than half the main backdrop (f32-like close shot), main stays screen",
              bool(fg4[180, 60]) and bool(not fg4[100, 500]) and int(meta4.get("protected_components", 0)) == 1
              and 0.10 < float(meta4.get("reflection_fixed_frac", 0.0)) < 0.15 and bool(prot4.any())
              and 0.75 < float(fg4.mean()) < 0.83,
              "refl_fg=%s main_bg=%s comps=%s area=%.3f refl_fixed=%.4f protect=%.3f" % (
                  bool(fg4[180, 60]), bool(not fg4[100, 500]), meta4.get("protected_components"),
                  float(fg4.mean()), float(meta4.get("reflection_fixed_frac", 0.0)), float(prot4.mean())))
        fg_base = float(fm2.get("area_frac", 0.0))
        r = h.call({"cmd": "foreground_edit", "base_mask_file": r.get("mask_file"), "box": [0.49, 0.2, 0.82, 0.96], "mode": "remove", "tag": "fg_test"})
        fg_rem = float((r.get("metrics") or {}).get("area_frac", fg_base))
        r2 = h.call({"cmd": "foreground_edit", "base_mask_file": r.get("mask_file"), "box": [0.49, 0.2, 0.82, 0.96], "mode": "add", "tag": "fg_test"})
        fg_add = float((r2.get("metrics") or {}).get("area_frac", 0.0))
        check("A4c foreground_edit removes/adds a foreground object region (manual correction on the rough foreground hint)",
              r.get("ok") and r.get("source") == "foreground_manual" and r.get("edited") is True
              and os.path.isfile(r.get("mask_file", "")) and fg_rem < fg_base - 0.02
              and r2.get("ok") and fg_add > fg_rem + 0.02 and abs(fg_add - fg_base) < 0.08,
              "base %.3f -> remove %.3f -> add %.3f" % (fg_base, fg_rem, fg_add))
        # manual Add must union added foreground pixels into the tracked reflection-protection mask for the bake
        old_prot = OUT / "old_protect.png"
        pim = Image.new("L", (640, 360), 0)
        ImageDraw.Draw(pim).rectangle((560, 10, 620, 50), fill=255)
        pim.save(str(old_prot))
        empty_base = OUT / "empty_base.png"
        Image.new("L", (640, 360), 0).save(str(empty_base))
        r3 = h.call({"cmd": "foreground_edit", "base_mask_file": str(empty_base), "box": [0.10, 0.15, 0.25, 0.30],
                     "mode": "add", "tag": "fg_prot", "protect_mask_file": str(old_prot)})
        pf3 = r3.get("protect_mask_file", "")
        parr = np.asarray(Image.open(pf3).convert("L")) if os.path.isfile(pf3) else None
        check("A4f foreground_edit unions manually added foreground pixels into the tracked protection mask",
              r3.get("ok") and r3.get("protect_mask_rel") == "foreground_protect.png" and os.path.isfile(pf3)
              and int(r3.get("protection_version", 0)) >= 2 and parr is not None
              and bool(parr[30, 590] > 127) and bool(parr[int(0.22 * 360), int(0.17 * 640)] > 127)
              and float(r3.get("add_mask_frac", 0.0)) > 0.001 and float((parr > 127).mean()) > 0.012,
              "ok=%s protect=%s add_frac=%s protect_frac=%.4f" % (
                  r3.get("ok"), r3.get("protect_mask_rel"), r3.get("add_mask_frac"),
                  float((parr > 127).mean()) if parr is not None else -1))

        # ---------------- bus: real-ish image, proposals + click + classifier ----------------
        o = OUT / "bus"; o.mkdir()
        r = h.call({"cmd": "init", "image": str(BUS), "models_dir": str(MODELS), "out_dir": str(o), "use_cuda": True})
        check("A5 init bus: 810x1080, not green screen", r.get("ok") and r.get("width") == 810 and r.get("height") == 1080
              and not (r.get("green_screen") or {}).get("green_screen"), str(r.get("green_screen")))
        r = h.call({"cmd": "segment", "point": [0.45, 0.5]})
        m = r.get("metrics") or {}
        check("A6 click on bus -> vehicle class, mask area plausible", r.get("ok") and 0.2 < m.get("area_frac", 0) < 0.4
              and r.get("category") == "vehicle" and r.get("confidence", 0) > 0.4 and os.path.isfile(r.get("mask_file", "")) and r["_elapsed"] < 2.0,
              "%s / %s conf %.2f area %.3f %.2fs" % (r.get("label"), r.get("category"), r.get("confidence", 0), m.get("area_frac", -1), r["_elapsed"]))
        r = h.call({"cmd": "propose", "grid": 5, "max": 8})
        cands = r.get("candidates") or []
        veh = [c for c in cands if c.get("category") == "vehicle" and 0.15 < (c.get("metrics") or {}).get("area_frac", 0) < 0.5]
        check("A7 auto proposals: >=3 candidates, a vehicle candidate with mask file + metrics", r.get("ok") and len(cands) >= 3 and len(veh) >= 1
              and all(os.path.isfile(c.get("mask_file", "")) for c in cands) and r["_elapsed"] < 8.0,
              "%d candidates (%d vehicle) %.2fs: %s" % (len(cands), len(veh), r["_elapsed"], [(c.get("id"), c.get("label"), c.get("category"), round(c.get("confidence", 0), 2)) for c in cands[:4]]))
        r = h.call({"cmd": "segment", "point": [0.45, 0.5]})
        m = r.get("metrics") or {}
        alts = r.get("alternatives") or []
        alt_areas = [float((a.get("metrics") or {}).get("area_frac", 0)) for a in alts]
        check("A8b click segment returns alternative mask levels (distinct files + metrics, linked by prompt)",
              r.get("ok") and len(alts) >= 1 and all(os.path.isfile(a.get("mask_file", "")) for a in alts)
              and all(os.path.normcase(a.get("mask_file", "")) != os.path.normcase(r.get("mask_file", "")) for a in alts)
              and all(a.get("source") == "click" for a in alts)
              and all(abs(ar - float(m.get("area_frac", 0))) > 0.002 for ar in alt_areas),
              "main area %.3f; alts %s" % (m.get("area_frac", -1), [(a.get("id"), round(ar, 3), a.get("category")) for a, ar in zip(alts, alt_areas)]))
        r = h.call({"cmd": "segment", "points": [[0.45, 0.5, 1], [0.08, 0.08, 0]], "tag": "refine"})
        m = r.get("metrics") or {}
        mkeys = ("size", "thin_score", "edge_align", "soft_edge", "hole_count", "hole_frac", "speck_count")
        check("A8c labelled multi-point segment (add/subtract refine) + richer planner metrics",
              r.get("ok") and "refine_" in os.path.basename(r.get("mask_file", "")) and os.path.isfile(r.get("mask_file", ""))
              and all(k in m for k in mkeys) and m.get("size") == [810, 1080],
              "area %.3f keys=%s" % (m.get("area_frac", -1), [k for k in mkeys if k in m]))
        r = h.call({"cmd": "segment", "points": [[0.5, 0.5, 1], [1.5, 0.2, 0]]})
        check("A8d invalid refine point rejected clearly", r.get("ok") is False and "normalized" in str(r.get("error", "")).lower(), str(r.get("error"))[:90])
        # segment box
        r = h.call({"cmd": "segment", "box": [0.25, 0.3, 0.78, 0.72]})
        check("A8 box segment on bus returns mask", r.get("ok") and (r.get("metrics") or {}).get("area_frac", 0) > 0.03 and os.path.isfile(r.get("mask_file", "")),
              "area %.3f %s / %s" % ((r.get("metrics") or {}).get("area_frac", -1), r.get("label"), r.get("category")))
        # error path: empty point / invalid box
        r = h.call({"cmd": "segment", "box": [0.8, 0.2, 0.1, 0.3]})
        check("A9 invalid box rejected cleanly", r.get("ok") is False and "box" in str(r.get("error", "")).lower(), str(r.get("error"))[:100])

        # ---------------- classifier missing fallback (models dir junction without classifier) ----------------
        tmodels = OUT / "models_no_cls"; tmodels.mkdir()
        try:
            subprocess.run(["cmd", "/c", "mklink", "/J", str(tmodels / "sam31"), str(MODELS / "sam31")], check=True, capture_output=True)
            o = OUT / "noclass"; o.mkdir()
            r = h.call({"cmd": "init", "image": str(BUS), "models_dir": str(tmodels), "out_dir": str(o), "use_cuda": True})
            check("A10 classifier missing -> classifier False, helper still works", r.get("ok") and r.get("classifier") is False, "classifier=%s" % r.get("classifier"))
            r = h.call({"cmd": "segment", "point": [0.45, 0.5]})
            check("A11 classifier missing fallback label=object, category=object, confidence 0",
                  r.get("ok") and r.get("label") == "object" and r.get("category") == "object" and r.get("confidence") == 0.0,
                  "%s / %s %.1f" % (r.get("label"), r.get("category"), r.get("confidence", -1)))
        finally:
            try:
                os.rmdir(str(tmodels / "sam31"))
            except Exception:
                pass
    except Exception:
        import traceback
        log(traceback.format_exc())
        check("analysis test exception", False, traceback.format_exc().splitlines()[-1][:160])
    finally:
        h.close()
    fails = [c for c in checks if not c[1]]
    RES.write_text(("PASS" if not fails else "FAIL") + "\n" + "\n".join(
        ("PASS " if ok else "FAIL ") + n + " - " + d for n, ok, d in checks) + "\n", encoding="utf-8")
    log("== M5 analysis helper tests: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    print(LOG.read_text(encoding="utf-8"))
    return 0 if not fails else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
