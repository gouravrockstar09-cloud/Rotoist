# Rotoist M2 — installed GUI test: Nodes > Rotoist > Rotoist creates the node, menu "Bake selected node(s)"
# runs a real PNG sequence job, diagnostics menu refreshes.  Launched as: Nuke17.1.exe nuke_gui_installed_test.py
import glob
import os
import time
import traceback

import nuke
from PySide6 import QtCore

ROOT = (os.environ.get("ROTOIST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))).replace("\\", "/")
INP = ROOT + "/cache/Rotoist/m2/inputs/plate_2k_png"
OUT = ROOT + "/cache/Rotoist/m2/out/gui_installed"
LOG = ROOT + "/cache/Rotoist/m2/gui_installed_test.log"
RESULT = ROOT + "/cache/Rotoist/m2/gui_installed_test.result.txt"
os.makedirs(OUT, exist_ok=True)
lines = []
checks = []
node_ref = {}
timer_ref = {}
t0 = time.time()


def log(s):
    lines.append(str(s))
    with open(LOG, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" — " + detail if detail else ""))


def finish():
    fails = [c for c in checks if not c[1]]
    log("== M2 GUI installed test: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    try:
        with open(RESULT, "w", encoding="utf-8") as f:
            f.write(("PASS" if not fails else "FAIL") + "\n")
            for name, ok, detail in checks:
                f.write(("PASS " if ok else "FAIL ") + name + " — " + detail + "\n")
    except Exception:
        pass
    os._exit(0)


def poll():
    try:
        n = node_ref.get("node")
        st = str(n.knob("Status").value()) if n is not None else ""
        if st.startswith("done:") or st.startswith("error:") or st.startswith("cancelled"):
            log("      final status: %s" % st)
            mattes = sorted(glob.glob(OUT + "/matte.*.exr"))
            check("G3 menu Bake selected node(s) -> 2 matte EXRs", len(mattes) == 2 and st.startswith("done:"), "%d mattes | %s" % (len(mattes), st))
            # diagnostics via menu
            menu = nuke.menu("Nodes").findItem("Rotoist")
            menu.findItem("Refresh diagnostics (selected)").invoke()
            ort = str(n.knob("ORT_/_CUDA").value())
            models = str(n.knob("Models").value())
            lf = str(n.knob("Log_file").value())
            check("G4 menu Refresh diagnostics (selected)", "CUDA" in ort and "sam31 ok" in models and "/cache/Rotoist/logs/" in lf.replace("\\", "/"), "ORT=%s" % ort[:60])
            finish()
            return
        if time.time() - t0 > 150:
            log("      timeout; status=%s" % st)
            check("G3 menu Bake selected node(s) finished in time", False, st)
            finish()
            return
    except Exception:
        log("poll EXC\n" + traceback.format_exc())
        finish()
        return
    timer_ref["t"].start()


def start():
    try:
        t0 = time.time()
        log("GUI installed test start %s" % nuke.NUKE_VERSION_STRING)
        nodes = nuke.menu("Nodes")
        m = nodes.findItem("Rotoist")
        names = [it.name() for it in m.items()] if m else []
        log("Nodes > Rotoist items: %s" % names)
        check("G1 Nodes > Rotoist > Rotoist menu present", m is not None and "Rotoist" in names, ", ".join(names))
        m.findItem("Rotoist").invoke()
        sel = nuke.selectedNodes()
        n = sel[0] if sel else None
        node_ref["node"] = n
        check("G2 menu Rotoist command creates OFX node", n is not None and n.Class().startswith("OFXcom.vfxtoolset.rotoist"),
              "%s %s" % (n.name() if n else None, n.Class() if n else ""))
        if n is None:
            finish()
            return
        pm = m.findItem("Presets")
        pnames = [it.name() for it in pm.items()] if pm else []
        preset_ok = False
        if pm:
            n.setSelected(True)
            pm.findItem("Fast 2K - ViTMatte Small").invoke()
            preset_ok = (str(n.knob("Refiner_mode").value()) == "ViTMatte" and str(n.knob("ViTMatte_model").value()) == "Small"
                         and bool(n.knob("Hair_pass").value()) and not bool(n.knob("BiRefNet_guide").value()))
        check("G2b Nodes > Rotoist > Presets submenu lists + applies a preset", pm is not None and len(pnames) >= 6 and preset_ok,
              "%d presets: %s" % (len(pnames), "; ".join(pnames[:3])))
        n.knob("Sequence").setValue(INP)
        n.knob("Prompt").setValue("Box")
        n.knob("Box_x1").setValue(435.0 / 2048.0)
        n.knob("Box_y1").setValue(350.0 / 1080.0)
        n.knob("Box_x2").setValue(793.0 / 2048.0)
        n.knob("Box_y2").setValue(838.0 / 1080.0)
        n.knob("Hair_pass").setValue(False)
        n.knob("Output_pattern").setValue(OUT + "/matte.####.exr")
        n.setSelected(True)
        m.findItem("Bake selected node(s)").invoke()
        t = QtCore.QTimer()
        t.setSingleShot(True)
        t.timeout.connect(poll)
        timer_ref["t"] = t
        t.start(400)
    except Exception:
        log("start EXC\n" + traceback.format_exc())
        check("GUI installed test start", False, "exception")
        finish()


QtCore.QTimer.singleShot(5000, start)
