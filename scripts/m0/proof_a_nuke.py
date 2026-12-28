# Rotoist M0 — Proof A: load the probe OFX bundle in Nuke 17.1 and render one frame.
# Run:  Nuke17.1.exe -t proof_a_nuke.py   (with OFX_PLUGIN_PATH=<root>\dist\ofx)
import os
import sys
import traceback
import nuke

ROOT = (os.environ.get("ROTOIST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))).replace("\\", "/")
OUT_DIR = os.path.join(ROOT, "cache", "Rotoist", "m0")
os.makedirs(OUT_DIR, exist_ok=True)
log_path = os.path.join(ROOT, "cache", "Rotoist", "logs", "m0_proof_a_nuke.log")
lines = []

def log(s):
    lines.append(str(s))
    print("[proofA]", s)
    with open(log_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

try:
    log("nuke version: %s" % nuke.NUKE_VERSION_STRING)
    log("OFX_PLUGIN_PATH = %s" % os.environ.get("OFX_PLUGIN_PATH", ""))
    # discover OFX plugins known to Nuke
    try:
        plist = nuke.plugins(nuke.PLUGINPATH, nuke.OFX_PLUGIN)
        log("ofx plugins (%d): %s" % (len(plist), ", ".join(sorted([os.path.basename(p) for p in plist]))))
    except Exception as e:
        log("nuke.plugins query failed: %r" % (e,))
    try:
        names = [n for n in nuke.pluginInfo()] if False else None
    except Exception:
        pass

    # create graph: Constant -> RotoistProbe -> Write
    c = nuke.nodes.Constant(format="1920 1080 0 0 1920 1080 1", channels="rgba", color=(0.25, 0.5, 0.75, 1.0))
    c.setName("ProofSource")
    node = nuke.createNode("Rotoist Probe", inpanel=False)   # Nuke command name = OFX label
    node.setInput(0, c)
    log("created node: %s (class %s)" % (node.name(), node.Class()))
    w = nuke.createNode("Write", inpanel=False)
    w.setInput(0, node)
    w["file"].setValue(os.path.join(OUT_DIR, "probe_out.png").replace("\\", "/"))
    w["file_type"].setValue("png")
    w["channels"].setValue("rgba")
    try:
        if w.knob("views") is not None:
            log("write views default = %r" % (w["views"].value(),))
            w["views"].setValue("main")
            log("write views set = %r" % (w["views"].value(),))
    except Exception as e:
        log("views knob adjust failed: %r" % (e,))
    log("executing Write frames 1-1 ...")
    nuke.execute(w, 1, 1, 1)
    out_png = os.path.join(OUT_DIR, "probe_out.png")
    log("write done, file exists=%s size=%s" % (os.path.exists(out_png), os.path.getsize(out_png) if os.path.exists(out_png) else -1))
    log("PROOF_A_NUKE: DONE")
except Exception:
    log("PROOF_A_NUKE: EXCEPTION\n" + traceback.format_exc())
finally:
    try:
        nuke.scriptExit()
    except Exception:
        pass
