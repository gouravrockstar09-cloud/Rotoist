#!/usr/bin/env python3
"""Pure-Python polish tests: quality labels, planner estimates, auto-tune config, progress snapshots (dummy nuke).

Run: tools\\refenv\\Scripts\\python.exe scripts\\m5\\test_progress.py
"""
import json
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "nuke"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import rotoist_plan as P

# rotoist_simple imports nuke; the pure helpers under test never call nuke APIs at import time.
if "nuke" not in sys.modules:
    _nk = types.ModuleType("nuke")
    _nk.GUI = False
    sys.modules["nuke"] = _nk
import rotoist_simple as S

M5 = os.path.join(ROOT, "cache", "Rotoist", "m5")
os.makedirs(M5, exist_ok=True)
checks = []


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


def sel(objs, combined=True, separate=False, gs=False):
    return {"outputs": {"combined": combined, "separate": separate},
            "green_screen": {"enabled": gs, "key": "green" if gs else None}, "objects": objs}


def obj(label, cat, cplx=1.2, grad=0.08, tex=0.02, oid=1, metrics=None):
    m = {"area_frac": 0.2, "complexity": cplx, "border_touch": 0.0, "edge_grad": grad, "edge_texture": tex, "size": [2048, 1080]}
    if metrics:
        m.update(metrics)
    return {"id": oid, "label": label, "category": cat, "confidence": 0.9, "source": "auto",
            "mask_rel": "analysis/selection/obj%02d_%s.png" % (oid, label), "metrics": m}


def main():
    # ---- quality labels / normalization
    check("Q1 quality labels Rough / Standard / Best", P.QUALITY_LABELS == {"draft": "Rough", "standard": "Standard", "hero": "Best"})
    check("Q2 aliases normalize (rough/best + legacy draft/hero)", P.normalize_quality("Rough") == "draft" and P.normalize_quality("draft") == "draft"
          and P.normalize_quality("Best") == "hero" and P.normalize_quality("hero") == "hero" and P.normalize_quality("Standard") == "standard"
          and P.normalize_quality("ultra") is None)
    p = P.plan(sel([obj("ball", "ball")]), "Best", True, 4)
    check("Q3 plan label Best + frame_count included", p["ok"] and p["quality_label"] == "Best" and p["quality"] == "hero" and p["frame_count"] == 4)

    # ---- friendly labels helper in analysis module
    import rotoist_analysis as A
    check("Q4 prop labels detected (hoopskirt/gown); minibus not a prop",
          A._is_prop_label("hoopskirt") and A._is_prop_label("academic gown") and not A._is_prop_label("minibus")
          and A.category_for_label("hoopskirt") == "character")

    # ---- chroma-key (green/blue screen) detection
    import numpy as np
    rng = np.random.default_rng(1)

    def _mk(color, h=180, w=320):
        a = np.zeros((h, w, 3), dtype=np.float32); a[:] = color; return a

    def _grad(a, amp=0.14):
        h, w, _ = a.shape
        yy, xx = np.mgrid[0:h, 0:w]
        v = 1.0 - amp * ((xx / w - 0.5) ** 2 + (yy / h - 0.5) ** 2) * 2
        return np.clip(a * v[..., None] + rng.normal(0, 0.006, a.shape), 0, 1)

    def _u8(a):
        return np.clip(a * 255, 0, 255).astype(np.uint8)

    g_info = A._detect_green_screen(_u8(_mk([0.08, 0.55, 0.12])))
    b_info = A._detect_green_screen(_u8(_mk([0.06, 0.20, 0.65])))
    check("CH1 solid green and blue screens detected with legacy fields",
          g_info.get("green_screen") and g_info.get("detected") and g_info.get("key") == "green" and g_info.get("fraction", 0) > 0.9
          and b_info.get("green_screen") and b_info.get("detected") and b_info.get("key") == "blue",
          "green key=%s frac=%.2f conf=%.2f | blue key=%s frac=%.2f" % (g_info.get("key"), g_info.get("fraction", 0), g_info.get("confidence", 0),
                                                                      b_info.get("key"), b_info.get("fraction", 0)))
    g = _grad(_mk([0.10, 0.48, 0.16]), 0.18); g[:, :30] = [0.45, 0.35, 0.25]; g[:18, 100:200] = [0.8, 0.1, 0.1]
    b = _grad(_mk([0.08, 0.22, 0.62]), 0.16); b[:, 215:] = [0.5, 0.38, 0.25]
    lb = _mk([0, 0, 0]); lb[30:150, :] = _grad(_mk([0.08, 0.5, 0.14], h=120, w=320), 0.12)
    gi = A._detect_green_screen(_u8(g)); bi = A._detect_green_screen(_u8(b)); li = A._detect_green_screen(_u8(lb))
    check("CH2 gradient/vignette + props, partial blue screen + wall, letterboxed green screen detected",
          gi.get("detected") and gi.get("key") == "green" and bi.get("detected") and bi.get("key") == "blue"
          and li.get("detected") and li.get("key") == "green",
          "grad=%s %.2f | partial=%s %.2f | letterbox=%s %.2f" % (gi.get("key"), gi.get("fraction", 0), bi.get("key"), bi.get("fraction", 0), li.get("key"), li.get("fraction", 0)))
    wi = A._detect_green_screen(_u8(_mk([0.42, 0.52, 0.64])))   # washed / log-like blue
    ti = A._detect_green_screen(_u8(_mk([0.22, 0.5, 0.14])))    # tungsten-shifted green
    check("CH3 low-saturation (washed) blue and tungsten-shifted green detected", wi.get("detected") and wi.get("key") == "blue"
          and ti.get("detected") and ti.get("key") == "green", "washed=%s | tungsten=%s" % (wi.get("key"), ti.get("key")))
    neu = _grad(_mk([0.47, 0.46, 0.45]), 0.1)
    warm = _grad(_mk([0.55, 0.38, 0.25]), 0.1)
    cloth = _grad(_mk([0.42, 0.42, 0.43]), 0.08); cloth[50:130, 125:195] = [0.1, 0.2, 0.55]
    ni = A._detect_green_screen(_u8(neu)); wri = A._detect_green_screen(_u8(warm)); ci = A._detect_green_screen(_u8(cloth))
    check("CH4 negatives (neutral grey, warm wood, small blue clothing region) not detected",
          not ni.get("green_screen") and not ni.get("detected") and not wri.get("detected") and not ci.get("detected"),
          "neutral=%s wood=%s clothing=%s" % (ni.get("detected"), wri.get("detected"), ci.get("detected")))
    # partial pale sky-blue backdrop (film/log plate: screen visible through an opening / behind the actor) must fire
    # the question down to ~7% coverage, while a dark saturated blue object must not
    sky = _grad(_mk([0.50, 0.47, 0.45]), 0.10)
    sky[0:42, 110:230] = [0.58, 0.69, 0.77]          # ~8.5% pale blue patch on the top border
    dk = _grad(_mk([0.55, 0.53, 0.50]), 0.10)
    dk[90:160, 190:320] = [0.11, 0.18, 0.24]          # dark saturated blue object touching the right border
    si = A._detect_green_screen(_u8(sky)); di = A._detect_green_screen(_u8(dk))
    check("CH5 partial pale-blue backdrop (~8.5% at frame edge) detected; dark saturated blue object not detected",
          si.get("detected") and si.get("key") == "blue" and si.get("fraction", 0) > 0.06 and si.get("border_fraction", 0) > 0.09
          and not di.get("detected"),
          "pale=%s frac=%.2f border=%.2f conf=%.2f | dark=%s key=%s" % (si.get("key"), si.get("fraction", 0), si.get("border_fraction", 0), si.get("confidence", 0),
                                                                    di.get("detected"), di.get("candidate_key")))
    # pale-backdrop profile: small/tiny edge-touching slivers must be detected; grey-blue hat-like object and
    # a pale patch not touching the frame edge must not (this is the 6-43 frame-range fix)
    small = _grad(_mk([0.50, 0.47, 0.45]), 0.08)
    small[0:26, 150:162] = [0.58, 0.69, 0.77]        # ~0.54% pale-blue sliver on the top border
    tiny = _grad(_mk([0.50, 0.47, 0.45]), 0.08)
    tiny[0:16, 200:210] = [0.58, 0.69, 0.77]         # ~0.28% tiny pale-blue sliver on the top border
    mid = _grad(_mk([0.50, 0.47, 0.45]), 0.08)
    mid[40:80, 140:180] = [0.58, 0.69, 0.77]         # ~2.8% pale-blue patch not touching any frame edge
    hat = _grad(_mk([0.50, 0.47, 0.45]), 0.08)
    hat[0:30, 80:170] = [0.42, 0.44, 0.47]           # ~5.2% grey-blue beanie-like object at the top border
    sm = A._detect_green_screen(_u8(small)); ti = A._detect_green_screen(_u8(tiny))
    mi = A._detect_green_screen(_u8(mid)); hi = A._detect_green_screen(_u8(hat))
    check("CH6 pale-backdrop profile: small/tiny edge slivers detect; centred pale patch and grey-blue hat-like object do not",
          sm.get("detected") and sm.get("key") == "blue" and ti.get("detected") and ti.get("key") == "blue"
          and not mi.get("detected") and not hi.get("detected"),
          "small=%s %.4f | tiny=%s %.4f | mid=%s | hat=%s key=%s cand=%s" % (
              sm.get("detected"), sm.get("fraction", 0), ti.get("detected"), ti.get("fraction", 0),
              mi.get("detected"), hi.get("detected"), hi.get("key"), hi.get("candidate_key")))
    # CH7: native C++ scan-chroma parity + auto-chroma hint mask (pale sliver = screen/0, grey-blue hat = foreground/1)
    import shutil
    import subprocess
    from PIL import Image
    seqdir = os.path.join(M5, "chroma_cli_seq")
    hintdir = os.path.join(M5, "chroma_cli_hint")
    for d in (seqdir, hintdir):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d, exist_ok=True)
    rng2 = np.random.default_rng(7)
    py_det = []
    for f in range(14):
        a = _grad(_mk([0.50, 0.47, 0.45], h=360, w=640), 0.10)
        a[300:, :] = [0.44, 0.41, 0.38]
        yy2, xx2 = np.mgrid[0:360, 0:640]
        body = ((xx2 - 300) / 100.0) ** 2 + ((yy2 - 260) / 150.0) ** 2 <= 1
        a[body] = [0.62, 0.42, 0.28]
        a[0:46, 210:380] = [0.42, 0.44, 0.47]          # grey-blue knit hat touching the top border
        a[0:46, 210:380] += rng2.normal(0, 0.004, (46, 170, 3))
        if 2 <= f <= 11:                                # pale-blue backdrop sliver: tiny -> large -> tiny
            k = min(f - 2, 11 - f)
            u = min(1.0, k / 2.0)
            pw = int(round(14 + 36 * u))
            ph = int(round(56 + 84 * u))
            a[0:ph, 450:450 + pw] = [0.58, 0.69, 0.77]
        rgb = _u8(a)
        Image.fromarray(rgb).save(os.path.join(seqdir, "f.%04d.png" % f))
        if A._detect_green_screen(rgb).get("detected"):
            py_det.append(f)
    cli = os.path.join(ROOT, "build", "core", "bin", "Release", "rotoist_cli.exe")
    if not os.path.isfile(cli):
        cli = os.path.join(ROOT, "dist", "ofx", "Rotoist.ofx.bundle", "Contents", "Win64", "rotoist_cli.exe")
    data = {}
    rc = -1
    try:
        rr = subprocess.run([cli, "scan-chroma", "--sequence", os.path.join(seqdir, "f.%04d.png"),
                             "--first", "0", "--last", "13", "--hint-out", os.path.join(hintdir, "hint.####.png")],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        rc = rr.returncode
        rlines = [ln for ln in (rr.stdout or "").splitlines() if ln.strip()]
        data = json.loads(rlines[-1]) if rlines else {}
    except Exception as exc:
        data = {"error": str(exc)}
    def _hint(f):
        im = Image.open(os.path.join(hintdir, "hint.%04d.png" % f))
        arr = np.asarray(im).astype(np.float32)
        return arr / (65535.0 if arr.max() > 255 else 255.0)
    try:
        h0 = _hint(0)
        h7 = _hint(7)
        hint_ok = (float(h0.mean()) > 0.999 and float(h7[8:38, 225:365].mean()) > 0.95
                   and float(h7[10:130, 456:494].mean()) < 0.05)
        hint_detail = "f0=%.3f hat=%.3f backdrop=%.3f" % (float(h0.mean()), float(h7[8:38, 225:365].mean()),
                                                         float(h7[10:130, 456:494].mean()))
    except Exception as exc:
        hint_ok = False
        hint_detail = "hint read error: %s" % exc
    det_c = [int(x) for x in (data.get("detected_frames") or [])]
    kr_c = data.get("keying_range") or {}
    check("CH7 C++ scan-chroma + hint mask: pale sliver frames 2-11 detected (Python via image data), grey-blue hat kept foreground",
          rc == 0 and det_c == list(range(2, 12)) and py_det == det_c
          and int(kr_c.get("first", -1)) == 2 and int(kr_c.get("last", -1)) == 11
          and data.get("key") == "blue" and hint_ok,
          "rc=%s cpp=%s py=%s range=%s..%s key=%s | %s" % (rc, det_c, py_det, kr_c.get("first"), kr_c.get("last"),
                                                          data.get("key"), hint_detail))
    # CH8: native C++ per-frame FULL-FOREGROUND hint: chroma base + tracked reflection-protection mask;
    # protected reflection on the door stays foreground, unverified screen-coloured patch / backdrop stays background;
    # no-screen frame is all foreground.
    fgseq = os.path.join(M5, "fg_cli_seq")
    fghint = os.path.join(M5, "fg_cli_hint")
    fgprot = os.path.join(M5, "fg_cli_protect")
    for d in (fgseq, fghint, fgprot):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d, exist_ok=True)
    for f in range(3):
        a = np.zeros((360, 640, 3), dtype=np.float32)
        if f == 0:
            a[:] = [0.47, 0.43, 0.40]                    # no screen -> all foreground
        else:
            a[:] = [25 / 255.0, 90 / 255.0, 220 / 255.0] # blue screen backdrop
            a[:, 0:260] = [120 / 255.0, 82 / 255.0, 50 / 255.0]      # foreground door
            a[100:221, 0:101] = [25 / 255.0, 90 / 255.0, 220 / 255.0] # blue-screen reflection on the door (protected)
            a[300:360, 180:240] = [25 / 255.0, 90 / 255.0, 220 / 255.0] # unverified border-touching screen patch (stays screen)
            yy3, xx3 = np.mgrid[0:360, 0:640]
            body3 = ((xx3 - 420) / 100.0) ** 2 + ((yy3 - 210) / 130.0) ** 2 <= 1
            a[body3] = [180 / 255.0, 140 / 255.0, 110 / 255.0]       # foreground character
        Image.fromarray(_u8(a)).save(os.path.join(fgseq, "f.%04d.png" % f))
        pm = np.zeros((360, 640), dtype=np.uint8)
        if f > 0:
            pm[100:221, 0:101] = 255                  # tracked reflection-protection mask (object-verified)
        Image.fromarray(pm).save(os.path.join(fgprot, "prot.%04d.png" % f))
    rr8 = subprocess.run([cli, "scan-chroma", "--sequence", os.path.join(fgseq, "f.%04d.png"),
                          "--first", "0", "--last", "2", "--foreground-hint-out", os.path.join(fghint, "fg.####.png"),
                          "--foreground-protect-mask", os.path.join(fgprot, "prot.####.png")],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    def _fg_hint(f):
        im = Image.open(os.path.join(fghint, "fg.%04d.png" % f))
        arr = np.asarray(im).astype(np.float32)
        return arr / (65535.0 if arr.max() > 255 else 255.0)
    try:
        fh0 = _fg_hint(0); fh1 = _fg_hint(1); fh2 = _fg_hint(2)
        fg_ok = (float(fh0.mean()) > 0.999 and float(fh1[5:20, 600:635].mean()) < 0.05
                 and float(fh1[150:170, 30:80].mean()) > 0.95     # protected reflection stays foreground
                 and float(fh1[330:350, 190:230].mean()) < 0.05   # unverified screen-coloured patch stays screen
                 and float(fh1[150:170, 180:240].mean()) > 0.95   # door foreground
                 and float(fh2[195:225, 405:435].mean()) > 0.95)  # character foreground
        fg_detail = "f0=%.3f screen=%.3f refl=%.3f unverified=%.3f door=%.3f char=%.3f" % (
            float(fh0.mean()), float(fh1[5:20, 600:635].mean()), float(fh1[150:170, 30:80].mean()),
            float(fh1[330:350, 190:230].mean()),
            float(fh1[150:170, 180:240].mean()), float(fh2[195:225, 405:435].mean()))
    except Exception as exc:
        fg_ok = False
        fg_detail = "foreground hint read error: %s" % exc
    check("CH8 C++ per-frame full-foreground hint: no-screen all foreground; protected reflection stays foreground; unverified screen patch/backdrop stay screen",
          rr8.returncode == 0 and fg_ok, "rc=%s | %s" % (rr8.returncode, fg_detail))
    # CH9: new CorridorKey hole-patch approach:
    #  (a) detect selection-vs-CK alpha holes inside the hint foreground (large partial-alpha hole with an
    #      embedded low-alpha core + near-opaque rim), rejecting confident-background gaps (real screen gaps);
    #  (b) patch through a supplied object matte with coverage confirmation + gated union, and skip when the
    #      object matte does not confirm the hole.
    rpdir = os.path.join(M5, "hole_patch_cli")
    shutil.rmtree(rpdir, ignore_errors=True)
    os.makedirs(rpdir, exist_ok=True)
    H9, W9 = 240, 320
    hint9 = np.zeros((H9, W9), dtype=np.float32)
    hint9[20:220, 20:220] = 1.0
    alpha9 = np.zeros((H9, W9), dtype=np.float32)
    alpha9[20:220, 20:220] = 1.0
    alpha9[60:160, 80:140] = 0.6       # large partial-alpha CK hole (6000 px) -> detected
    alpha9[100:120, 100:120] = 0.05    # embedded low-alpha core -> part of the same hole
    alpha9[20:60, 125:135] = 0.94      # near-opaque 0.94 bridge to the hint boundary
    alpha9[40:50, 40:50] = 0.6         # small patch (100 px < min area) -> ignored
    alpha9[150:200, 160:200] = 0.05    # confident background gap inside hint -> rejected (not a CK hole)
    alpha9[20:22, 60:110] = 0.6        # unconnected boundary rim -> ignored
    for name9, arr9 in (("hint", hint9), ("alpha", alpha9)):
        Image.fromarray(_u8(arr9)).save(os.path.join(rpdir, name9 + ".png"))

    def _cli_json(r, prefix):
        for ln in reversed((r.stdout or "").splitlines()):
            if ln.startswith(prefix):
                try:
                    return json.loads(ln[len(prefix):].strip())
                except Exception:
                    return None
        return None

    rr9a = subprocess.run([cli, "detect-ck-holes", "--hint", os.path.join(rpdir, "hint.png"),
                           "--alpha", os.path.join(rpdir, "alpha.png"), "--output", os.path.join(rpdir, "holes.png")],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    _det9 = _cli_json(rr9a, "detect-ck-holes:")
    _c9 = (_det9 or {}).get("components") or []
    # Confident-background-only gap: selection says foreground, CK alpha ~0.05 (real screen gap like f20) -> 0 holes.
    gapdir = os.path.join(M5, "hole_patch_gap_cli")
    shutil.rmtree(gapdir, ignore_errors=True)
    os.makedirs(gapdir, exist_ok=True)
    hintg = np.ones((H9, W9), dtype=np.float32)
    alphag = np.ones((H9, W9), dtype=np.float32)
    alphag[60:160, 80:140] = 0.05
    Image.fromarray(_u8(hintg)).save(os.path.join(gapdir, "hint.png"))
    Image.fromarray(_u8(alphag)).save(os.path.join(gapdir, "alpha.png"))
    rr9g = subprocess.run([cli, "detect-ck-holes", "--hint", os.path.join(gapdir, "hint.png"),
                           "--alpha", os.path.join(gapdir, "alpha.png")],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    _detg = _cli_json(rr9g, "detect-ck-holes:")
    ch9a_ok = (rr9a.returncode == 0 and _det9 is not None and len(_c9) == 1
               and int(_c9[0].get("area", 0)) > 6000 and float(_c9[0].get("partial_frac", 0)) > 0.8
               and int((_det9 or {}).get("hole_pixels", 0)) > 6000
               and rr9g.returncode == 0 and _detg is not None and len(_detg.get("components") or []) == 0)
    check("CH9a C++ detect-ck-holes: selection-vs-CK partial-alpha hole (with low-alpha core + 0.94 bridge) detected; confident-background screen gap rejected",
          ch9a_ok, "det=%s | gap_det=%s" % (_det9, _detg))

    matte9 = np.zeros((H9, W9), dtype=np.float32)
    matte9[20:220, 20:220] = 1.0
    matte_zero = np.zeros((H9, W9), dtype=np.float32)
    for name9, arr9 in (("matte", matte9), ("matte_zero", matte_zero)):
        Image.fromarray(_u8(arr9)).save(os.path.join(rpdir, name9 + ".png"))
    rpout = os.path.join(rpdir, "patched.png")
    rr9 = subprocess.run([cli, "patch-ck-holes", "--hint", os.path.join(rpdir, "hint.png"),
                          "--alpha", os.path.join(rpdir, "alpha.png"),
                          "--object-matte", os.path.join(rpdir, "matte.png"), "--output", rpout],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    _sum9 = _cli_json(rr9, "patch-ck-holes:")
    try:
        _arr9 = np.asarray(Image.open(rpout))
        _a9 = _arr9.astype(np.float32) / (65535.0 if _arr9.dtype == np.uint16 else 255.0)
        rp_ok = (float(_a9[80:140, 90:130].mean()) > 0.98        # hole interior patched to object matte 1.0
                 and float(_a9[105:115, 105:115].mean()) > 0.98   # embedded low-alpha core patched
                 and float(_a9[20:22, 127:133].mean()) > 0.98     # connected boundary rim patched through gate
                 and float(_a9[42:48, 42:48].mean()) < 0.7        # small patch ignored
                 and float(_a9[160:190, 165:195].mean()) < 0.1    # confident background gap untouched
                 and float(_a9[20:22, 70:110].mean()) < 0.7       # unconnected boundary rim untouched
                 and float(_a9[100:130, 30:60].mean()) > 0.98     # foreground stays 1
                 and float(_a9[0:10, 0:10].mean()) < 0.01)        # outside stays 0
        rp_detail = "hole=%.3f core=%.3f bridge_rim=%.3f small=%.3f gap=%.3f edge_rim=%.3f fg=%.3f" % (
            float(_a9[80:140, 90:130].mean()), float(_a9[105:115, 105:115].mean()),
            float(_a9[20:22, 127:133].mean()),
            float(_a9[42:48, 42:48].mean()),
            float(_a9[160:190, 165:195].mean()), float(_a9[20:22, 70:110].mean()),
            float(_a9[100:130, 30:60].mean()))
    except Exception as exc:
        rp_ok = False
        rp_detail = "patch output read error: %s" % exc
    rpout0 = os.path.join(rpdir, "patched_zero.png")
    rr9b = subprocess.run([cli, "patch-ck-holes", "--hint", os.path.join(rpdir, "hint.png"),
                           "--alpha", os.path.join(rpdir, "alpha.png"),
                           "--object-matte", os.path.join(rpdir, "matte_zero.png"), "--output", rpout0],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    _sum9b = _cli_json(rr9b, "patch-ck-holes:")
    try:
        _arr0 = np.asarray(Image.open(rpout0))
        _a0 = _arr0.astype(np.float32) / (65535.0 if _arr0.dtype == np.uint16 else 255.0)
        reject_ok = (float(_a0[80:140, 90:130].mean()) < 0.7 and float(_a0[105:115, 105:115].mean()) < 0.7)
        reject_detail = "hole=%.3f core=%.3f" % (float(_a0[80:140, 90:130].mean()), float(_a0[105:115, 105:115].mean()))
    except Exception as exc:
        reject_ok = False
        reject_detail = "reject output read error: %s" % exc
    check("CH9b C++ patch-ck-holes: confirmed object matte patches hole/core/gated rim through union; unconfirmed object matte is skipped and leaves CK alpha unchanged",
          rr9.returncode == 0 and rp_ok and _sum9 is not None and int(_sum9.get("confirmed", 0)) == 1
          and int(_sum9.get("patched_pixels", 0)) > 5000
          and rr9b.returncode == 0 and reject_ok and _sum9b is not None
          and int(_sum9b.get("confirmed", 0)) == 0 and int(_sum9b.get("skipped", 0)) == 1
          and int(_sum9b.get("patched_pixels", -1)) == 0,
          "rc=%s | %s | reject(%s)" % (rr9.returncode, rp_detail, reject_detail))

    # ---- auto-tune configuration
    ch = obj("character", "character", 2.9, 0.04, 0.03)
    ball = obj("ball", "ball", 1.1, 0.09)
    pr = P.plan(sel([ball]), "Rough", True, 8)["objects"][0]
    check("AT1 Rough disables auto-probe", not pr["auto_tune"]["enabled"] and not pr["auto_tune"]["candidates"])
    ps = P.plan(sel([ball]), "Standard", True, 8)["objects"][0]
    check("AT2 Standard simple ball skips probe", not ps["auto_tune"]["enabled"])
    pcs = P.plan(sel([ch]), "Standard", True, 8)["objects"][0]
    ats = pcs["auto_tune"]
    check("AT3 Standard character enables targeted probe", ats["enabled"] and len(ats["candidates"]) == 2 and ats["method"] == "probe",
          "%d candidates" % len(ats["candidates"]))
    pcb = P.plan(sel([ch]), "Best", True, 8)["objects"][0]
    atb = pcb["auto_tune"]
    notes = atb.get("candidate_notes") or []
    check("AT4 Best character probe has >2 candidates incl. temporal variant",
          atb["enabled"] and len(atb["candidates"]) >= 3 and any("temporal" in n for n in notes),
          "candidates=%d notes=%s" % (len(atb["candidates"]), notes[:4]))
    # candidate sanitized: no helper keys
    check("AT5 candidate pipelines contain no _note helper key", all("_note" not in c for c in atb["candidates"]))
    # auto polish from analysis metrics
    dirty = obj("dirty", "object", 3.0, 0.05, 0.04, metrics={"speck_count": 3, "hole_count": 2, "hole_frac": 0.001})
    pd = P.plan(sel([dirty]), "Standard", True, 4)["objects"][0]["pipeline"]
    check("AT6 auto cleanup thresholds chosen from mask analysis (speckles + holes)",
          pd["sprinkles"] >= 16 and pd["fill_holes"] >= 64, "sprinkles=%s fill_holes=%s" % (pd["sprinkles"], pd["fill_holes"]))

    # ---- estimate
    plan = P.plan(sel([ball, ch]), "Best", True, 10)
    est0 = P.estimate_plan_seconds(plan, [])
    hist = [{"refiner": "vitmatte_ck", "frames": 10, "seconds": 100.0}, {"refiner": "vitmatte", "frames": 10, "seconds": 20.0}]
    est1 = P.estimate_plan_seconds(plan, hist)
    check("E1 estimate heuristic vs history (uses previous bakes, scales by frames)",
          est0 and est1 and est1["from_history"] and abs(est1["seconds"] - 200.0) < 0.5 and est0["seconds"] > 0,
          "heuristic=%.0fs history=%.0fs" % (est0["seconds"], est1["seconds"]))
    check("E2 estimate text readable", "min" in P.format_estimate(est1) and "previous bakes" in P.format_estimate(est1))

    # ---- progress helpers
    stage, detail = S._parse_engine_status("Refining: frame 1042 (18/48)  (37%)")
    check("P1 engine status parsing strips trailing percent", stage == "Refining" and detail == "Refining: frame 1042 (18/48)", detail)
    check("P2 engine stage labels", S._engine_stage_label("CorridorKey: 2/4 frames") == "CorridorKey"
          and S._engine_stage_label("Writing matte: frame 9") == "Writing mattes"
          and S._engine_stage_label("SAM 3.1 track: frame 4") == "Tracking / masks")
    check("P3 mm:ss + bar helpers", S._fmt_mmss(65) == "01:05" and len(S._bar_text(0.5)) == 12 and S._bar_text(0.5).count("\u2588") == 6)

    base_job = {
        "node_name": "Rotoist1", "cache": "X:/cache", "plan": plan, "selection": {}, "quality": "hero",
        "first": 1, "last": 10, "ref_frame": 1, "phase": "plate", "obj_index": 0, "cancelled": False,
        "started": time.time() - 12.0, "state": "running", "plate_done": 5, "plate_total": 10, "plate_pct": 0.5,
        "need_autotune": True, "skip_probe": False, "autotune_done": False, "need_combine": True,
        "probe": {"tasks": [1, 2], "index": 1, "results": {}, "frames": [1, 2], "engine_pct": 0.5, "total": 2,
                  "cur": {"obj_index": 0, "cand_index": 1, "cand_total": 2, "note": "test preset"}},
        "obj_states": ["queued", "queued"], "obj_pcts": [0.0, 0.0], "engine_pct": 0.0,
        "engine_detail": "", "engine_stage_label": "", "combine_frac": 0.0, "combine_total": 10,
        "preview_note": "",
    }
    s_plate = S._progress_snapshot(base_job)
    check("P4 plate snapshot: phase/pct/active row", s_plate["phase_kind"] == "plate" and 0.0 < s_plate["pct"] < 0.05
          and s_plate["phase_text"] == "Caching plate" and s_plate["rows"][0]["state"] == "active" and "Baking" in s_plate["panel_text"]
          and s_plate["eta"] is not None, "pct=%.3f eta=%s" % (s_plate["pct"], s_plate["eta"]))
    j = dict(base_job); j.update({"phase": "autotune", "need_combine": True})
    s_tune = S._progress_snapshot(j)
    check("P5 autotune snapshot", s_tune["phase_kind"] == "autotune" and "Auto-selecting preset" in s_tune["phase_text"]
          and "candidate 2 of 2" in s_tune["pipeline"] and any(r.get("kind") == "tune" and r["state"] == "active" for r in s_tune["rows"]),
          s_tune["phase_text"] + " | " + s_tune["pipeline"])
    j = dict(base_job); j.update({"phase": "engine", "autotune_done": True, "obj_index": 1, "engine_pct": 0.4,
                                  "engine_detail": "Refining: frame 5 (2/4)", "engine_stage_label": "Refining matte",
                                  "obj_states": ["done", "active"], "obj_pcts": [1.0, 0.4]})
    s_eng = S._progress_snapshot(j)
    check("P6 engine snapshot: per-object rows + overall pct between phases",
          s_eng["phase_kind"] == "engine" and "Object 2 of 2" in s_eng["phase_text"] and 0.4 < s_eng["pct"] < 0.95
          and s_eng["rows"][1]["kind"] == "tune" and s_eng["rows"][1]["state"] == "done"
          and s_eng["rows"][3]["state"] == "active" and "Refining: frame 5" in s_eng["detail"],
          "pct=%.3f | %s | %s" % (s_eng["pct"], s_eng["phase_text"], s_eng["detail"]))
    j = dict(base_job); j.update({"phase": "combine", "autotune_done": True, "combine_frac": 0.5, "obj_states": ["done", "done"],
                                  "obj_pcts": [1.0, 1.0]})
    s_comb = S._progress_snapshot(j)
    check("P7 combine snapshot", s_comb["phase_kind"] == "combine" and "Combining" in s_comb["phase_text"]
          and s_comb["pct"] > 0.95 and "5/10" in s_comb["detail"], s_comb["detail"])
    j = dict(base_job); j.update({"phase": "done", "state": "done", "done_msg": "done: 2 objects", "autotune_done": True,
                                  "obj_states": ["done", "done"], "obj_pcts": [1.0, 1.0], "combine_frac": 1.0, "need_combine": True})
    s_done = S._progress_snapshot(j)
    check("P8 done snapshot: 100%, all rows done, no ETA", s_done["state"] == "done" and s_done["pct"] == 1.0
          and s_done["eta"] is None and all(r["state"] == "done" for r in s_done["rows"]), str([r["state"] for r in s_done["rows"]]))
    j = dict(base_job); j.update({"phase": "error", "state": "error", "message": "error: boom", "error_detail": "error: boom\nlog tail"})
    s_err = S._progress_snapshot(j)
    check("P9 error snapshot carries message + detail", s_err["state"] == "error" and "boom" in s_err["detail"] and "log tail" in s_err["error"])

    # ---- auto choices apply / cache
    plan2 = P.plan(sel([ch]), "Best", True, 8)
    o = plan2["objects"][0]
    alt = dict(o["auto_tune"]["candidates"][1])
    o["pipeline"] = alt; o["pipeline_label"] = P.pipeline_label(alt); o["uses_ck"] = alt["refiner"] == "vitmatte_ck"
    o["auto_tune"]["method"] = "probe"; o["auto_tune"]["result"] = {"score": 0.9}
    ch_choices = S._extract_auto_choices(plan2)
    plan3 = P.plan(sel([ch]), "Best", True, 8)
    ok_apply = S._apply_auto_choices(plan3, ch_choices)
    o3 = plan3["objects"][0]
    check("C1 auto choices saved/applied for resume (probe skipped on second run)",
          ok_apply and o3["pipeline"] == alt and o3["auto_tune"]["method"] == "probe-cached" and not S._plan_needs_probe(plan3),
          o3["pipeline_label"])
    check("C2 fresh probe plan needs probe", S._plan_needs_probe(P.plan(sel([ch]), "Best", True, 8)))
    check("C3 rough plan never needs probe", not S._plan_needs_probe(P.plan(sel([ch]), "Rough", True, 8)))

    # JSON serializable snapshot
    try:
        json.dumps(s_eng); ser = True
    except Exception:
        ser = False
    check("P10 snapshots are JSON serializable", ser)

    fails = [c for c in checks if not c[1]]
    LOG = os.path.join(M5, "test_progress.log")
    RES = os.path.join(M5, "test_progress.result.txt")
    with open(LOG, "w", encoding="utf-8") as f:
        f.write("\n".join(("PASS " if ok else "FAIL ") + n + (" - " + d if d else "") for n, ok, d in checks) + "\n")
        f.write("== polish unit tests: %s (%d/%d) ==\n" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    with open(RES, "w", encoding="utf-8") as f:
        f.write(("PASS" if not fails else "FAIL") + "\n" + "\n".join(("PASS " if ok else "FAIL ") + n + " - " + d for n, ok, d in checks) + "\n")
    print("== polish unit tests: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    return 0 if not fails else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
