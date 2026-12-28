# Rotoist M3 — headless Nuke 17.1 acceptance tests: multi-object, cutout (+CK despill), post ops, OCIO, validation.
# Run:  OFX_PROJECT=<root>  OFX_PLUGIN_PATH=<user env>  Nuke17.1.exe -t nuke_m3_tests.py
import glob
import os
import sys
import time
import traceback

import nuke

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

ROOT = (os.environ.get("ROTOIST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))).replace("\\", "/")
M0 = ROOT + "/cache/Rotoist/m0/ck_test"
INP = ROOT + "/cache/Rotoist/m2/inputs"
M3 = ROOT + "/cache/Rotoist/m3"
OUT = M3 + "/out"
LOG = M3 + "/nuke_m3_tests.log"
RESULT = M3 + "/nuke_m3_tests.result.txt"
os.makedirs(OUT, exist_ok=True)
lines = []
results = []

DUAL_BOXES = "box: 0.19,0.25,0.33,0.65\nbox: 0.66,0.41,0.78,0.75"


def log(s):
    s = str(s)
    lines.append(s)
    try:
        with open(LOG, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass
    try:
        sys.stdout.write("[m3] " + s + "\n")
        sys.stdout.flush()
    except Exception:
        pass


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" — " + detail if detail else ""))


def setv(n, name, val):
    k = n.knob(name)
    if k is None:
        raise RuntimeError("knob not found: " + name)
    k.setValue(val)


def box_params(n, x1, y1, x2, y2, w, h):
    setv(n, "Prompt", "Box")
    setv(n, "Box_x1", x1 / float(w)); setv(n, "Box_y1", y1 / float(h))
    setv(n, "Box_x2", x2 / float(w)); setv(n, "Box_y2", y2 / float(h))


def wait_done(n, timeout=300):
    t0 = time.time()
    last = ""
    while time.time() - t0 < timeout:
        st = str(n.knob("Status").value())
        if st != last:
            last = st
            if ("CorridorKey" in st) or st.startswith(("done:", "error:", "cancelled")):
                log("      %5.1fs %s" % (time.time() - t0, st))
        if st.startswith("done:") or st.startswith("error:") or st.startswith("cancelled"):
            return st, time.time() - t0
        time.sleep(0.3)
    return last, time.time() - t0


def bake(n, timeout=300):
    n.knob("Bake").execute()
    return wait_done(n, timeout)


def test_multi_dual():
    log("== M3-1. multi-object: 2 box objects on dual_2k, Refiner None, Keep intermediates ==")
    out = OUT + "/multi_dual"
    os.makedirs(out, exist_ok=True)
    n = nuke.createNode("Rotoist", inpanel=False)
    setv(n, "Sequence", M3 + "/dual/dual_2k")
    setv(n, "Objects", DUAL_BOXES)
    setv(n, "Refiner_mode", "None (SAM mask)")
    setv(n, "Keep_intermediates", True)
    setv(n, "Output_pattern", out + "/matte.####.exr")
    st, dt = bake(n, 120)
    files = sorted(glob.glob(out + "/matte.*.exr"))
    check("M3-1 multi-object 2 boxes (4 frames, SAM union)", st.startswith("done:") and len(files) == 4, "%.1f s | %d files | %s" % (dt, len(files), st))
    nuke.delete(n)
    log("== M3-1b. multi-object validation (error paths) ==")
    n = nuke.createNode("Rotoist", inpanel=False)
    setv(n, "Sequence", M3 + "/dual/dual_2k")
    setv(n, "Objects", "\n".join(["box: 0.1,0.1,0.2,0.2"] * 17))
    st, _ = bake(n, 60)
    check("M3-1b >16 objects rejected", st.startswith("error:") and "at most 16" in st, st[:140])
    setv(n, "Objects", "box: 0.1,0.2\n")
    st, _ = bake(n, 60)
    check("M3-1c malformed object line rejected", st.startswith("error:") and "box needs 4 numbers" in st, st[:140])
    nuke.delete(n)
    log("== M3-1d. clip mode + Objects rejected ==")
    os.makedirs(OUT + "/clip_objects", exist_ok=True)
    r = nuke.createNode("Read", inpanel=False)
    r["file"].setValue(M0 + "/plate_2k/plate.######.exr"); r["first"].setValue(0); r["last"].setValue(7)
    n = nuke.createNode("Rotoist", inpanel=False)
    n.setInput(0, r); setv(n, "Source", "Source clip"); setv(n, "Objects", DUAL_BOXES)
    w = nuke.createNode("Write", inpanel=False); w.setInput(0, n)
    w["file"].setValue(OUT + "/clip_objects/x.####.exr"); w["file_type"].setValue("exr"); w["channels"].setValue("rgba")
    if w.knob("views"):
        w["views"].setValue("main")
    try:
        nuke.execute(w, 0, 0, 1)
    except Exception:
        pass
    st = str(n.knob("Status").value())
    check("M3-1d clip mode rejects Objects", "Objects (multi-object) needs Source = Image sequence" in st, st[:120])
    for x in (w, n, r):
        try:
            nuke.delete(x)
        except Exception:
            pass


def test_ck_multi_cutout():
    log("== M3-2. multi-object (2 boxes) + CorridorKey + RGBA cutout + Despill 0.5 on dual_2k ==")
    out = OUT + "/ck_cutout_dual"
    os.makedirs(out, exist_ok=True)
    n = nuke.createNode("Rotoist", inpanel=False)
    setv(n, "Sequence", M3 + "/dual/dual_2k")
    setv(n, "Objects", DUAL_BOXES)
    setv(n, "Refiner_mode", "CorridorKey")
    setv(n, "Output_mode", "RGBA cutout")
    setv(n, "Despill", 0.5)
    setv(n, "Output_pattern", out + "/dual.####.exr")
    st, dt = bake(n, 300)
    files = sorted(glob.glob(out + "/dual.*.exr"))
    check("M3-2 CK multi-object + cutout job (4 frames)", st.startswith("done:") and len(files) == 4 and "cutout+despill" in st,
          "%.1f s | %d files | %s" % (dt, len(files), st))
    nuke.delete(n)


def test_cutout_png():
    log("== M3-3. RGBA cutout PNG export (plate_2k frames 0-1, box, ViTMatte, hair off) ==")
    out = OUT + "/cutout_png"
    os.makedirs(out, exist_ok=True)
    n = nuke.createNode("Rotoist", inpanel=False)
    setv(n, "Sequence", M0 + "/plate_2k")
    setv(n, "Range", "Custom"); setv(n, "First", 0); setv(n, "Last", 1)
    box_params(n, 435, 350, 793, 838, 2048, 1080)
    setv(n, "Refiner_mode", "ViTMatte"); setv(n, "Hair_pass", False)
    setv(n, "Output_mode", "RGBA cutout")
    setv(n, "Output_pattern", out + "/matte.####.png")
    st, dt = bake(n, 120)
    files = sorted(glob.glob(out + "/matte.*.png"))
    check("M3-3 RGBA cutout PNG sequence (2 frames)", st.startswith("done:") and len(files) == 2, "%.1f s | %d files | %s" % (dt, len(files), st))
    nuke.delete(n)


def test_clip_cutout():
    log("== M3-4. clip mode RGBA cutout (RGB = source plate, A = matte) via Write ==")
    out = OUT + "/clip_cutout"
    os.makedirs(out, exist_ok=True)
    r = nuke.createNode("Read", inpanel=False)
    r["file"].setValue(M0 + "/plate_2k/plate.######.exr"); r["first"].setValue(0); r["last"].setValue(7)
    n = nuke.createNode("Rotoist", inpanel=False)
    n.setInput(0, r)
    setv(n, "Source", "Source clip")
    setv(n, "Input_colour_space", "Linear")
    box_params(n, 435, 350, 793, 838, 2048, 1080)
    setv(n, "Refiner_mode", "ViTMatte"); setv(n, "Hair_pass", False)
    setv(n, "Output_mode", "RGBA cutout")
    w = nuke.createNode("Write", inpanel=False); w.setInput(0, n)
    w["file"].setValue(out + "/clip.####.exr"); w["file_type"].setValue("exr"); w["channels"].setValue("rgba")
    if w.knob("views"):
        w["views"].setValue("main")
    t0 = time.time()
    nuke.execute(w, 0, 1, 1)
    files = sorted(glob.glob(out + "/clip.*.exr"))
    check("M3-4 clip mode RGBA cutout (2 frames via Write)", len(files) == 2, "%.1f s | %d files" % (time.time() - t0, len(files)))
    for x in (w, n, r):
        try:
            nuke.delete(x)
        except Exception:
            pass


def test_post_ops():
    log("== M3-5. post ops in node: sprinkles+fill holes, guided filter, temporal smooth ==")
    # (a) component cleanup
    out = OUT + "/post_clean"
    os.makedirs(out, exist_ok=True)
    n = nuke.createNode("Rotoist", inpanel=False)
    setv(n, "Sequence", M0 + "/plate_2k")
    setv(n, "Range", "Custom"); setv(n, "First", 0); setv(n, "Last", 0)
    setv(n, "Prompt", "Mask file"); setv(n, "Mask_file", M3 + "/post/mask_dirty.png")
    setv(n, "Refiner_mode", "None (SAM mask)")
    setv(n, "Remove_sprinkles", 30); setv(n, "Fill_holes", 60)
    setv(n, "Output_pattern", out + "/matte.####.exr")
    st, dt = bake(n, 60)
    check("M3-5a mask file + sprinkles/fill-holes job", st.startswith("done:") and len(glob.glob(out + "/matte.*.exr")) == 1, "%.1f s | %s" % (dt, st))
    nuke.delete(n)
    # (b) guided filter
    out = OUT + "/post_guided"
    os.makedirs(out, exist_ok=True)
    n = nuke.createNode("Rotoist", inpanel=False)
    setv(n, "Sequence", M0 + "/plate_2k")
    setv(n, "Range", "Custom"); setv(n, "First", 0); setv(n, "Last", 0)
    box_params(n, 435, 350, 793, 838, 2048, 1080)
    setv(n, "Refiner_mode", "ViTMatte"); setv(n, "Hair_pass", False)
    setv(n, "Guided_filter_radius", 8); setv(n, "Guided_filter_eps", 0.01)
    setv(n, "Output_pattern", out + "/matte.####.exr")
    st, dt = bake(n, 120)
    check("M3-5b guided filter job", st.startswith("done:") and len(glob.glob(out + "/matte.*.exr")) == 1, "%.1f s | %s" % (dt, st))
    nuke.delete(n)
    # (c) temporal smooth vs plain (2 frames)
    for tag, temp in (("post_temporal", 0.5), ("post_plain", 0.0)):
        out = OUT + "/" + tag
        os.makedirs(out, exist_ok=True)
        n = nuke.createNode("Rotoist", inpanel=False)
        setv(n, "Sequence", M0 + "/plate_2k")
        setv(n, "Range", "Custom"); setv(n, "First", 0); setv(n, "Last", 1)
        box_params(n, 435, 350, 793, 838, 2048, 1080)
        setv(n, "Refiner_mode", "ViTMatte"); setv(n, "Hair_pass", False)
        setv(n, "Temporal_smooth", temp)
        setv(n, "Output_pattern", out + "/matte.####.exr")
        st, dt = bake(n, 120)
        check("M3-5c %s job (2 frames)" % tag, st.startswith("done:") and len(glob.glob(out + "/matte.*.exr")) == 2, "%.1f s | %s" % (dt, st))
        nuke.delete(n)


def test_ocio_node():
    log("== M3-6. Input OCIO space in node: ACEScct-encoded plate frame -> SAM mask ==")
    out = OUT + "/ocio_cct"
    os.makedirs(out, exist_ok=True)
    n = nuke.createNode("Rotoist", inpanel=False)
    setv(n, "Sequence", M3 + "/ocio/cct")
    setv(n, "Range", "Custom"); setv(n, "First", 0); setv(n, "Last", 0)
    setv(n, "Input_OCIO_space", "ACEScct")
    box_params(n, 435, 350, 793, 838, 2048, 1080)
    setv(n, "Refiner_mode", "None (SAM mask)")
    setv(n, "Output_pattern", out + "/matte.####.exr")
    st, dt = bake(n, 120)
    files = sorted(glob.glob(out + "/matte.*.exr"))
    check("M3-6 node OCIO ACEScct read job", st.startswith("done:") and len(files) == 1, "%.1f s | %s" % (dt, st))
    n.knob("Refresh_diagnostics").execute()
    oc = str(n.knob("OCIO").value())
    check("M3-6b Diagnostics OCIO knob", "scene_linear: ACEScg" in oc and "ACEScct" in oc, oc[:110].replace("\n", " | "))
    # bad space -> clear error
    setv(n, "Input_OCIO_space", "NoSuchSpace")
    st, _ = bake(n, 60)
    check("M3-6c bad OCIO space rejected", st.startswith("error:") and "unknown color space" in st, st[:140])
    nuke.delete(n)


try:
    log("nuke " + nuke.NUKE_VERSION_STRING + " | M3 tests start " + time.strftime("%H:%M:%S"))
    for fn in (test_multi_dual, test_ck_multi_cutout, test_cutout_png, test_clip_cutout, test_post_ops, test_ocio_node):
        try:
            fn()
        except Exception:
            log("TEST EXCEPTION in %s:\n%s" % (fn.__name__, traceback.format_exc()))
            check(fn.__name__ + " (exception)", False, traceback.format_exc(limit=2).replace("\n", " | ")[:260])
    fails = [r for r in results if not r[1]]
    log("== M3 Nuke tests: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(results) - len(fails), len(results)))
    with open(RESULT, "w", encoding="utf-8") as f:
        f.write(("PASS" if not fails else "FAIL") + "\n")
        for name, ok, detail in results:
            f.write(("PASS " if ok else "FAIL ") + name + " — " + detail + "\n")
except Exception:
    log("FATAL\n" + traceback.format_exc())
finally:
    try:
        nuke.scriptExit()
    except Exception:
        pass
