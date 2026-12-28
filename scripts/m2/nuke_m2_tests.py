# Rotoist M2 — headless Nuke 17.1 acceptance tests (sequence + clip modes, prompts, formats, cache, diagnostics).
# Run:  OFX_PLUGIN_PATH=<root>\dist\ofx  Nuke17.1.exe -t nuke_m2_tests.py
import glob
import os
import time
import traceback

import nuke

ROOT = (os.environ.get("ROTOIST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))).replace("\\", "/")
M0 = ROOT + "/cache/Rotoist/m0/ck_test"
TEXT = ROOT + "/cache/Rotoist/m1/text_test"
INP = ROOT + "/cache/Rotoist/m2/inputs"
OUT = ROOT + "/cache/Rotoist/m2/out"
LOG = ROOT + "/cache/Rotoist/m2/nuke_m2_tests.log"
os.makedirs(OUT, exist_ok=True)
lines = []
results = []


def log(s):
    lines.append(str(s))
    print("[m2]", s)
    with open(LOG, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" — " + detail if detail else ""))


def setv(n, name, val):
    k = n.knob(name)
    if k is None:
        raise RuntimeError("knob not found: " + name)
    k.setValue(val)


def make_read(path, first=None, last=None):
    r = nuke.createNode("Read", inpanel=False)
    r["file"].setValue(path)
    if first is not None and r.knob("first"):
        r["first"].setValue(first)
    if last is not None and r.knob("last"):
        r["last"].setValue(last)
    return r


def make_write(src, out_pattern, channels="rgba", file_type="exr"):
    w = nuke.createNode("Write", inpanel=False)
    if src is not None:
        w.setInput(0, src)
    w["file"].setValue(out_pattern)
    try:
        w["file_type"].setValue(file_type)
    except Exception:
        pass
    try:
        w["channels"].setValue(channels)
    except Exception:
        pass
    if w.knob("views"):
        w["views"].setValue("main")
    return w


def wait_done(n, timeout=240):
    t0 = time.time()
    last = ""
    while time.time() - t0 < timeout:
        st = str(n.knob("Status").value())
        if st != last:
            log("      status: %s" % st)
            last = st
        if st.startswith("done:") or st.startswith("error:") or st.startswith("cancelled"):
            return st
        time.sleep(0.4)
    return last


def box_params(n, x1, y1, x2, y2, w, h):
    setv(n, "Prompt", "Box")
    setv(n, "Box_x1", x1 / float(w))
    setv(n, "Box_y1", y1 / float(h))
    setv(n, "Box_x2", x2 / float(w))
    setv(n, "Box_y2", y2 / float(h))


def cleanup(*nodes):
    for n in nodes:
        try:
            nuke.delete(n)
        except Exception:
            pass


def flush_ui():
    try:
        nuke.executeInMainThreadWithResult(lambda: None)
    except Exception:
        pass


# ---------------------------------------------------------------------------------------------
def test_a_resume_and_full_range():
    log("== A. sequence mode EXR: resume cached job + full 8-frame range, auto-bake via render ==")
    out = OUT + "/a_exr_box"
    os.makedirs(out, exist_ok=True)
    r = make_read(M0 + "/plate_2k/plate.######.exr", 0, 7)
    n = nuke.createNode("Rotoist", inpanel=False)
    n.setInput(0, r)
    setv(n, "Sequence", M0 + "/plate_2k")
    box_params(n, 435, 350, 793, 838, 2048, 1080)
    setv(n, "Output_pattern", out + "/matte.####.exr")
    w = make_write(n, out + "/render.####.exr")
    t0 = time.time()
    nuke.execute(w, 0, 7, 1)
    dt = time.time() - t0
    st = wait_done(n, 60)   # export stage finishes just after the last alpha frame is ready
    log("      status after render: %s" % st)
    mattes = sorted(glob.glob(out + "/matte.*.exr"))
    renders = sorted(glob.glob(out + "/render.*.exr"))
    check("A1 sequence EXR auto-bake render 0-7", len(renders) == 8 and st.startswith("done:"), "%d render files, %.1f s, %s" % (len(renders), dt, st))
    check("A2 matte sequence exported (8 frames)", len(mattes) == 8, "files: %d" % len(mattes))
    # cache-hit render
    t0 = time.time()
    nuke.execute(w, 3, 3, 1)
    check("A3 cache-hit render fast", (time.time() - t0) < 1.0, "%.2f s" % (time.time() - t0))
    cleanup(w, n, r)


def test_b_text_bake_button():
    log("== B. sequence mode PNG: text prompt 'bus', Bake push button (Auto bake off), Write from cache ==")
    out = OUT + "/b_text_bus"
    os.makedirs(out, exist_ok=True)
    r = make_read(TEXT + "/bus_move/bus.######.png", 0, 5)
    n = nuke.createNode("Rotoist", inpanel=False)
    n.setInput(0, r)
    setv(n, "Sequence", TEXT + "/bus_move")
    setv(n, "Prompt", "Text")
    setv(n, "Text_prompt", "bus")
    setv(n, "Reference_frame", 0)
    setv(n, "Hair_pass", False)
    setv(n, "Output_pattern", out + "/matte.####.exr")
    setv(n, "Auto_bake", False)
    w = make_write(n, out + "/render.####.exr")
    try:
        n.knob("Bake").execute()
        clicked = True
    except Exception as e:
        clicked = False
        log("Bake execute failed: %r" % (e,))
    st = wait_done(n)
    mattes = sorted(glob.glob(out + "/matte.*.exr"))
    check("B1 Bake push button ran text job", clicked and st.startswith("done:"), st)
    check("B2 6 matte EXRs exported", len(mattes) == 6, "files: %d" % len(mattes))
    prog = float(n.knob("Progress").value())
    check("B3 progress = 1", abs(prog - 1.0) < 1e-6, "progress=%s" % prog)
    # Auto bake off: rendering a new node frame from cache works
    nuke.execute(w, 0, 0, 1)
    check("B4 Write render from cache", os.path.exists(out + "/render.0000.exr"), "")
    cleanup(w, n, r)


def test_c_formats():
    log("== C. input sequences PNG / DPX / TIFF: box prompt -> matte exported in the same format ==")
    for fmt, ext in (("png", "png"), ("dpx", "dpx"), ("tif", "tif")):
        out = OUT + "/c_fmt_" + fmt
        os.makedirs(out, exist_ok=True)
        folder = INP + "/plate_2k_" + fmt
        r = make_read(folder + "/plate.######." + ext, 0, 1)
        n = nuke.createNode("Rotoist", inpanel=False)
        n.setInput(0, r)
        setv(n, "Sequence", folder)
        box_params(n, 435, 350, 793, 838, 2048, 1080)
        setv(n, "Output_pattern", out + "/matte.####." + ext)
        setv(n, "Hair_pass", False)
        n.knob("Bake").execute()
        st = wait_done(n)
        mattes = sorted(glob.glob(out + "/matte.*." + ext))
        w = make_write(n, out + "/render.####.exr")
        nuke.execute(w, 0, 0, 1)
        ok = st.startswith("done:") and len(mattes) == 2 and os.path.exists(out + "/render.0000.exr")
        check("C %s sequence -> matte .%s" % (fmt.upper(), ext), ok, "%d matte files | %s" % (len(mattes), st))
        cleanup(w, n, r)


def test_d_clip_mode():
    log("== D. clip mode: Read EXR plate -> Rotoist (box, tracking) -> Write matte ==")
    out = OUT + "/d_clip_exr"
    os.makedirs(out, exist_ok=True)
    r = make_read(M0 + "/plate_2k/plate.######.exr", 0, 7)
    n = nuke.createNode("Rotoist", inpanel=False)
    n.setInput(0, r)
    setv(n, "Source", "Source clip")
    setv(n, "Input_colour_space", "Linear")
    box_params(n, 435, 350, 793, 838, 2048, 1080)
    setv(n, "Reference_frame", 0)
    setv(n, "Hair_pass", False)
    w = make_write(n, out + "/clip.####.exr")
    t0 = time.time()
    nuke.execute(w, 0, 3, 1)
    dt = time.time() - t0
    files = sorted(glob.glob(out + "/clip.*.exr"))
    st = str(n.knob("Status").value())
    log("      status: %s" % st)
    check("D1 clip mode box tracking, 4 frames via Write", len(files) == 4, "%d files, %.1f s, %s" % (len(files), dt, st))
    cleanup(w, n, r)

    log("== D2. clip mode: text prompt 'bus' on PNG frames ==")
    out = OUT + "/d_clip_text"
    os.makedirs(out, exist_ok=True)
    r = make_read(TEXT + "/bus_move/bus.######.png", 0, 5)
    n = nuke.createNode("Rotoist", inpanel=False)
    n.setInput(0, r)
    setv(n, "Source", "Source clip")
    setv(n, "Prompt", "Text")
    setv(n, "Text_prompt", "bus")
    setv(n, "Reference_frame", 0)
    setv(n, "Hair_pass", False)
    w = make_write(n, out + "/clip_text.####.exr")
    nuke.execute(w, 0, 2, 1)
    files = sorted(glob.glob(out + "/clip_text.*.exr"))
    st = str(n.knob("Status").value())
    log("      status: %s" % st)
    check("D2 clip mode text prompt, 3 frames", len(files) == 3, "%d files | %s" % (len(files), st))
    cleanup(w, n, r)

    log("== D3. clip mode: mask clip (second input) ==")
    out = OUT + "/d_clip_maskclip"
    os.makedirs(out, exist_ok=True)
    r = make_read(M0 + "/plate_2k/plate.######.exr", 0, 7)
    rm = make_read(M0 + "/hint_2k/hint.######.exr", 0, 7)
    n = nuke.createNode("Rotoist", inpanel=False)
    n.setInput(0, r)
    n.setInput(1, rm)
    setv(n, "Source", "Source clip")
    setv(n, "Input_colour_space", "Linear")
    setv(n, "Prompt", "Mask clip")
    setv(n, "Hair_pass", False)
    w = make_write(n, out + "/clip_maskclip.####.exr")
    nuke.execute(w, 0, 1, 1)
    files = sorted(glob.glob(out + "/clip_maskclip.*.exr"))
    st = str(n.knob("Status").value())
    log("      status: %s" % st)
    check("D3 clip mode Mask clip input", len(files) == 2, "%d files | %s" % (len(files), st))
    cleanup(w, n, rm, r)


def test_f_no_input():
    log("== F. sequence mode node with no input connected: Bake button writes the matte sequence ==")
    # Nuke only calls OFX render for a filter node when an input clip is connected; a standalone node still bakes
    # via its Bake button (async, no graph needed).
    out = OUT + "/f_noinput"
    os.makedirs(out, exist_ok=True)
    n = nuke.createNode("Rotoist", inpanel=False)
    setv(n, "Sequence", M0 + "/plate_2k")
    setv(n, "Range", "Custom")
    setv(n, "First", 0)
    setv(n, "Last", 1)
    box_params(n, 435, 350, 793, 838, 2048, 1080)
    setv(n, "Hair_pass", False)
    setv(n, "Output_pattern", out + "/matte.####.exr")
    n.knob("Bake").execute()
    st = wait_done(n, 90)
    mattes = sorted(glob.glob(out + "/matte.*.exr"))
    check("F no-input node Bake exports 2 mattes", len(mattes) == 2 and st.startswith("done:"), "%d mattes | %s" % (len(mattes), st))
    cleanup(n)


def test_g_diagnostics_and_errors():
    log("== G. diagnostics ==")
    n = nuke.createNode("Rotoist", inpanel=False)
    n.knob("Refresh_diagnostics").execute()
    models = str(n.knob("Models").value())
    ort = str(n.knob("ORT_/_CUDA").value())
    oiio = str(n.knob("OIIO_formats").value())
    ck = str(n.knob("CK_backend_status").value())
    lf = str(n.knob("Log_file").value())
    ver = str(n.knob("Version").value())
    log("      Version: %s" % ver)
    log("      Models: %s" % models)
    log("      ORT/CUDA: %s" % ort)
    log("      CK: %s" % ck)
    log("      Log: %s" % lf)
    log("      OIIO: %s" % oiio[:160].replace("\n", " | "))
    check("G1 diagnostics ORT/CUDA", "CUDA" in ort and "ONNX Runtime" in ort, ort[:120])
    check("G2 diagnostics models", "sam31 ok" in models and "vitmatte ok" in models, models[:120])
    check("G3 diagnostics OIIO formats", "openexr" in oiio and "dpx" in oiio and "OIIO 3." in oiio, oiio[:90].replace("\n", " "))
    check("G4 diagnostics log file", lf.endswith(".log") and os.path.exists(lf), lf)
    check("G5 diagnostics CK backend status", "backend found" in ck and "worker script ok" in ck, ck.replace("\n", " | ")[:140])
    cleanup(n)

    log("== H. error path: text prompt with no detection ==")
    out = OUT + "/h_error"
    os.makedirs(out, exist_ok=True)
    n = nuke.createNode("Rotoist", inpanel=False)
    setv(n, "Sequence", M0 + "/plate_2k")
    setv(n, "Range", "Custom")
    setv(n, "First", 0)
    setv(n, "Last", 0)
    setv(n, "Prompt", "Text")
    setv(n, "Text_prompt", "xyzzynothing")
    setv(n, "Output_pattern", out + "/matte.####.exr")
    n.knob("Bake").execute()
    st = wait_done(n, 120)
    check("H1 no-detection error reported in Status", st.startswith("error:") and "no detection" in st, st[:160])
    cleanup(n)

    log("== I. Clear cache button ==")
    n = nuke.createNode("Rotoist", inpanel=False)
    n.knob("Clear_cache").execute()
    st = str(n.knob("Status").value())
    jobs = ROOT + "/cache/Rotoist/jobs"
    gone = (not os.path.exists(jobs)) or (len(os.listdir(jobs)) == 0)
    check("I1 Clear cache removes job cache", "cache cleared" in st and gone, st)
    cleanup(n)


try:
    log("nuke " + nuke.NUKE_VERSION_STRING + " | tests start " + time.strftime("%H:%M:%S"))
    for fn in (test_a_resume_and_full_range, test_b_text_bake_button, test_c_formats, test_d_clip_mode,
               test_f_no_input, test_g_diagnostics_and_errors):
        try:
            fn()
        except Exception:
            log("TEST EXCEPTION in %s:\n%s" % (fn.__name__, traceback.format_exc()))
            check(fn.__name__ + " (exception)", False, traceback.format_exc(limit=2).replace("\n", " | ")[:300])
    fails = [r for r in results if not r[1]]
    log("== M2 Nuke tests: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(results) - len(fails), len(results)))
    with open(ROOT + "/cache/Rotoist/m2/nuke_m2_tests.result.txt", "w", encoding="utf-8") as f:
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
