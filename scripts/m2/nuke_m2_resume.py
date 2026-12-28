# Rotoist M2 — resume test (run twice with ROTOIST_RESUME_PHASE=1 then 2).
# Uses a mask-file prompt job on plate_2k with Reference frame 1 (job hash differs from the main test).
#   Phase 1: render only frame 1 and exit immediately -> background bake cancelled mid-way, partial cache left.
#   Phase 2: render frames 0..7 -> resumes from cached masks/alpha, finishes the job (computed < 8, cached > 0).
import glob
import os
import time
import traceback

import nuke

ROOT = (os.environ.get("ROTOIST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))).replace("\\", "/")
M0 = ROOT + "/cache/Rotoist/m0/ck_test"
OUT = ROOT + "/cache/Rotoist/m2/out/resume"
PHASE = os.environ.get("ROTOIST_RESUME_PHASE", "1")
LOG = ROOT + "/cache/Rotoist/m2/nuke_m2_resume_phase%s.log" % PHASE
os.makedirs(OUT, exist_ok=True)
lines = []


def log(s):
    lines.append(str(s))
    print("[m2]", s)
    with open(LOG, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


try:
    r = nuke.createNode("Read", inpanel=False)
    r["file"].setValue(M0 + "/plate_2k/plate.######.exr")
    r["first"].setValue(0)
    r["last"].setValue(7)
    n = nuke.createNode("Rotoist", inpanel=False)
    n.setInput(0, r)
    n.knob("Sequence").setValue(M0 + "/plate_2k")
    # Mask file prompt at reference frame 1 (the synthetic plate moves, so a fixed pixel box is only valid at frame 0):
    # SAM 3.1 tracks the hint mask both backward and forward from frame 1.
    n.knob("Prompt").setValue("Mask file")
    n.knob("Mask_file").setValue(M0 + "/hint_2k/hint.000001.exr")
    n.knob("Reference_frame").setValue(1)
    n.knob("Output_pattern").setValue(OUT + "/matte.####.exr")
    w = nuke.createNode("Write", inpanel=False)
    w.setInput(0, n)
    w["file"].setValue(OUT + "/render.####.exr")
    w["file_type"].setValue("exr")
    w["channels"].setValue("rgba")
    if w.knob("views"):
        w["views"].setValue("main")
    t0 = time.time()
    if PHASE == "1":
        nuke.execute(w, 1, 1, 1)
        log("phase 1: rendered frame 1 in %.1f s; status=%r (exiting while bake continues)" % (time.time() - t0, n.knob("Status").value()))
    else:
        nuke.execute(w, 0, 7, 1)
        t_render = time.time() - t0
        st = ""
        t1 = time.time()
        while time.time() - t1 < 90:
            st = str(n.knob("Status").value())
            if st.startswith("done:") or st.startswith("error:") or st.startswith("cancelled"):
                break
            time.sleep(0.3)
        mattes = sorted(glob.glob(OUT + "/matte.*.exr"))
        renders = sorted(glob.glob(OUT + "/render.*.exr"))
        log("phase 2: render 0-7 in %.1f s, final status: %s" % (t_render, st))
        log("phase 2: mattes=%d renders=%d" % (len(mattes), len(renders)))
        ok = st.startswith("done:") and len(mattes) == 8 and len(renders) == 8 and "cached" in st and ", 0 cached" not in st
        log("RESUME_TEST: " + ("PASS" if ok else "FAIL"))
    log("DONE phase " + PHASE)
except Exception:
    log("EXCEPTION\n" + traceback.format_exc())
finally:
    try:
        nuke.scriptExit()
    except Exception:
        pass
