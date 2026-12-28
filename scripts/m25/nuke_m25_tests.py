# Rotoist M2.5 — headless Nuke 17.1 acceptance tests: CorridorKey 2.0 refiner + green-screen mode.
# Run:  OFX_PLUGIN_PATH=<user env>  Nuke17.1.exe -t nuke_m25_tests.py
import glob
import os
import re
import subprocess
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
TEXT = ROOT + "/cache/Rotoist/m1/text_test"
INP = ROOT + "/cache/Rotoist/m2/inputs"
OUT = ROOT + "/cache/Rotoist/m25/out"
LOG = ROOT + "/cache/Rotoist/m25/nuke_m25_tests.log"
RESULT = ROOT + "/cache/Rotoist/m25/nuke_m25_tests.result.txt"
os.makedirs(OUT, exist_ok=True)
lines = []
results = []


def log(s):
    s = str(s)
    lines.append(s)
    try:
        with open(LOG, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass
    try:
        sys.stdout.write("[m25] " + s + "\n")
        sys.stdout.flush()
    except Exception:
        try:
            sys.stdout.write(("[m25] " + s).encode("ascii", "replace").decode("ascii") + "\n")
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
    setv(n, "Box_x1", x1 / float(w))
    setv(n, "Box_y1", y1 / float(h))
    setv(n, "Box_x2", x2 / float(w))
    setv(n, "Box_y2", y2 / float(h))


def wait_done(n, timeout=300):
    t0 = time.time()
    last = ""
    seen = []
    while time.time() - t0 < timeout:
        st = str(n.knob("Status").value())
        if st != last:
            last = st
            if len(seen) < 60:
                seen.append(st)
            if ("CorridorKey" in st) or st.startswith(("done:", "error:", "cancelled")):
                log("      %5.1fs %s" % (time.time() - t0, st))
        if st.startswith("done:") or st.startswith("error:") or st.startswith("cancelled"):
            return st, time.time() - t0
        time.sleep(0.3)
    return last, time.time() - t0


def mk_node(seq, out_pattern, prompt_setup, refiner, extra=None):
    n = nuke.createNode("Rotoist", inpanel=False)
    setv(n, "Sequence", seq)
    setv(n, "Refiner_mode", refiner)
    prompt_setup(n)
    setv(n, "Output_pattern", out_pattern)
    for k, v in (extra or {}).items():
        setv(n, k, v)
    return n


def test_k1_ck_2k():
    log("== K1. CorridorKey refiner, 2K EXR plate_2k 8 frames, Box (SAM 3.1) hint ==")
    out = OUT + "/ck_2k"
    os.makedirs(out, exist_ok=True)
    n = mk_node(M0 + "/plate_2k", out + "/matte.####.exr",
                lambda n: box_params(n, 435, 350, 793, 838, 2048, 1080), "CorridorKey")
    n.knob("Bake").execute()
    st, dt = wait_done(n, 240)
    mattes = sorted(glob.glob(out + "/matte.*.exr"))
    ck_ok = st.startswith("done:") and "CorridorKey" in st and "8 computed" in st
    check("K1 CK 2K box-hint job (8 frames)", ck_ok and len(mattes) == 8, "%.1f s | %d mattes | %s" % (dt, len(mattes), st))
    worker = str(n.knob("Worker").value())
    check("K2 worker loaded + CK stats in status", "loaded" in worker and "hann 80/40" in st, worker)
    w = nuke.createNode("Write", inpanel=False)
    w.setInput(0, n)
    w["file"].setValue(out + "/render.####.exr")
    w["file_type"].setValue("exr")
    w["channels"].setValue("rgba")
    if w.knob("views"):
        w["views"].setValue("main")
    nuke.execute(w, 0, 0, 1)
    check("K3 Write render from CK cache (frame 0)", os.path.exists(out + "/render.0000.exr"), out + "/render.0000.exr")
    for x in (w, n):
        try:
            nuke.delete(x)
        except Exception:
            pass


def test_k4_green_screen():
    log("== K4. green-screen mode: Prompt None (CK without hints), plate_2k 8 frames ==")
    out = OUT + "/ck_gs"
    os.makedirs(out, exist_ok=True)
    n = mk_node(M0 + "/plate_2k", out + "/matte.####.exr", lambda n: setv(n, "Prompt", "None (CK green screen)"), "CorridorKey")
    n.knob("Bake").execute()
    st, dt = wait_done(n, 180)
    mattes = sorted(glob.glob(out + "/matte.*.exr"))
    ok = st.startswith("done:") and "masks 0.00 s" in st and len(mattes) == 8
    check("K4 CK green-screen no-hint job (8 frames)", ok, "%.1f s | %d mattes | %s" % (dt, len(mattes), st))
    try:
        nuke.delete(n)
    except Exception:
        pass


def test_k5_vitmatte_hint():
    log("== K5. ViTMatte -> CorridorKey (2 frames, box, hair pass off) ==")
    out = OUT + "/ck_vitck"
    os.makedirs(out, exist_ok=True)
    n = mk_node(M0 + "/plate_2k", out + "/matte.####.exr",
                lambda n: box_params(n, 435, 350, 793, 838, 2048, 1080), "ViTMatte → CorridorKey")
    setv(n, "Range", "Custom")
    setv(n, "First", 0)
    setv(n, "Last", 1)
    setv(n, "Hair_pass", False)
    n.knob("Bake").execute()
    st, dt = wait_done(n, 180)
    mattes = sorted(glob.glob(out + "/matte.*.exr"))
    ok = st.startswith("done:") and "2 computed" in st and len(mattes) == 2
    check("K5 ViTMatte→CorridorKey job (2 frames)", ok, "%.1f s | %d mattes | %s" % (dt, len(mattes), st))
    try:
        nuke.delete(n)
    except Exception:
        pass


def test_k6_bus_text_ck():
    log("== K6. text prompt 'bus' -> SAM 3.1 track -> CorridorKey (bus_move PNG 6 frames) ==")
    out = OUT + "/ck_bus"
    os.makedirs(out, exist_ok=True)
    def setup(n):
        setv(n, "Prompt", "Text")
        setv(n, "Text_prompt", "bus")
    n = mk_node(TEXT + "/bus_move", out + "/matte.####.exr", setup, "CorridorKey")
    setv(n, "Hair_pass", False)
    n.knob("Bake").execute()
    st, dt = wait_done(n, 180)
    mattes = sorted(glob.glob(out + "/matte.*.exr"))
    ok = st.startswith("done:") and "6 computed" in st and len(mattes) == 6
    check("K6 text→SAM→CorridorKey job (6 frames)", ok, "%.1f s | %d mattes | %s" % (dt, len(mattes), st))
    try:
        nuke.delete(n)
    except Exception:
        pass


def test_k7_ck_4k():
    log("== K7. 4K plate_4k 4 frames, Box hint, CorridorKey (Window Auto / Low VRAM Auto) ==")
    out = OUT + "/ck_4k"
    os.makedirs(out, exist_ok=True)
    n = mk_node(M0 + "/plate_4k", out + "/matte.####.exr",
                lambda n: box_params(n, 816, 700, 1487, 1676, 3840, 2160), "CorridorKey")
    n.knob("Bake").execute()
    st, dt = wait_done(n, 300)
    mattes = sorted(glob.glob(out + "/matte.*.exr"))
    ok = st.startswith("done:") and "4 computed" in st and len(mattes) == 4 and "CorridorKey" in st
    check("K7 CK 4K job (4 frames)", ok, "%.1f s | %d mattes | %s" % (dt, len(mattes), st))
    try:
        nuke.delete(n)
    except Exception:
        pass


def test_k8_clip_reject():
    log("== K8. clip mode + CorridorKey must be rejected with a clear status ==")
    r = nuke.createNode("Read", inpanel=False)
    r["file"].setValue(M0 + "/plate_2k/plate.######.exr")
    r["first"].setValue(0); r["last"].setValue(7)
    n = nuke.createNode("Rotoist", inpanel=False)
    n.setInput(0, r)
    setv(n, "Source", "Source clip")
    setv(n, "Refiner_mode", "CorridorKey")
    box_params(n, 435, 350, 793, 838, 2048, 1080)
    w = nuke.createNode("Write", inpanel=False)
    w.setInput(0, n)
    out = OUT + "/clip_reject"
    os.makedirs(out, exist_ok=True)
    w["file"].setValue(out + "/clip.####.exr")
    w["file_type"].setValue("exr")
    w["channels"].setValue("rgba")
    if w.knob("views"):
        w["views"].setValue("main")
    err = ""
    try:
        nuke.execute(w, 0, 0, 1)
    except Exception as e:
        err = repr(e)
    st = str(n.knob("Status").value())
    ok = "CorridorKey refiner needs Source = Image sequence" in st
    check("K8 clip mode rejects CorridorKey refiner", ok, "status=%s | nuke=%s" % (st[:110], err[:80]))
    for x in (w, n, r):
        try:
            nuke.delete(x)
        except Exception:
            pass


def test_k9_unload_and_reload():
    log("== K9. Unload CorridorKey button + reload on next CK job ==")
    n = nuke.createNode("Rotoist", inpanel=False)
    n.knob("Refresh_diagnostics").execute()   # fills Worker with the live worker state (pid)
    before = str(n.knob("Worker").value())
    m = re.search(r"pid (\d+)", before)
    pid = int(m.group(1)) if m else -1
    n.knob("Unload_CorridorKey").execute()
    time.sleep(0.6)
    after = str(n.knob("Worker").value())
    st = str(n.knob("Status").value())
    alive = False
    if pid > 0:
        try:
            r = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True, timeout=15)
            alive = str(pid) in (r.stdout or "")
        except Exception:
            alive = False
    check("K9 Unload CorridorKey stops the worker process", "not loaded" in after and "unloaded" in st.lower() and not alive,
          "pid=%d alive=%s worker=%s" % (pid, alive, after))
    # reload: fresh job on PNG plate (2 frames)
    out = OUT + "/ck_reload"
    os.makedirs(out, exist_ok=True)
    r = mk_node(INP + "/plate_2k_png", out + "/matte.####.exr",
                lambda n: box_params(n, 435, 350, 793, 838, 2048, 1080), "CorridorKey")
    r.knob("Bake").execute()
    st2, dt = wait_done(r, 240)
    mattes = sorted(glob.glob(out + "/matte.*.exr"))
    worker = str(r.knob("Worker").value())
    ok = st2.startswith("done:") and len(mattes) == 2 and "loaded" in worker and "not loaded" not in worker
    check("K10 worker reloads on next CK job", ok, "%.1f s | %d mattes | %s | %s" % (dt, len(mattes), worker, st2[:120]))
    r.knob("Refresh_diagnostics").execute()
    ckst = str(r.knob("CK_backend_status").value())
    check("K11 Diagnostics CK backend status", "backend found" in ckst and "worker script ok" in ckst and "loaded" in ckst, ckst.replace("\n", " | ")[:180])
    for x in (r, n):
        try:
            nuke.delete(x)
        except Exception:
            pass


try:
    log("nuke " + nuke.NUKE_VERSION_STRING + " | M2.5 tests start " + time.strftime("%H:%M:%S"))
    for fn in (test_k1_ck_2k, test_k4_green_screen, test_k5_vitmatte_hint, test_k6_bus_text_ck, test_k7_ck_4k,
               test_k8_clip_reject, test_k9_unload_and_reload):
        try:
            fn()
        except Exception:
            log("TEST EXCEPTION in %s:\n%s" % (fn.__name__, traceback.format_exc()))
            check(fn.__name__ + " (exception)", False, traceback.format_exc(limit=2).replace("\n", " | ")[:300])
    fails = [r for r in results if not r[1]]
    log("== M2.5 Nuke tests: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(results) - len(fails), len(results)))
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
