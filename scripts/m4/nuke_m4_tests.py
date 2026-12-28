# Rotoist M4 - headless Nuke 17.1 packaging tests: example .nk graph, node presets, version/diagnostics.
# Run:  OFX_PLUGIN_PATH=<user env>  Nuke17.1.exe -t scripts\m4\nuke_m4_tests.py
import glob
import os
import shutil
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
M4 = ROOT + "/cache/Rotoist/m4"
OUT = M4 + "/out"
LOG = M4 + "/nuke_m4_tests.log"
RESULT = M4 + "/nuke_m4_tests.result.txt"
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
        sys.stdout.write("[m4] " + s + "\n")
        sys.stdout.flush()
    except Exception:
        pass


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


def setv(n, name, val):
    k = n.knob(name)
    if k is None:
        raise RuntimeError("knob not found: " + name)
    k.setValue(val)


def getv(n, name):
    k = n.knob(name)
    return None if k is None else k.value()


def wait_files(pattern, count, timeout=180):
    t0 = time.time()
    while time.time() - t0 < timeout:
        files = sorted(glob.glob(pattern))
        if len(files) >= count:
            return files
        time.sleep(0.5)
    return sorted(glob.glob(pattern))


def test_example():
    log("== M4-1. examples/Rotoist_example.nk load + render on plate_2k (2 frames) ==")
    out_export = OUT + "/example/export/matte.####.exr"
    out_write = OUT + "/example/write/write.####.exr"
    for d in (os.path.dirname(out_export), os.path.dirname(out_write)):
        os.makedirs(d, exist_ok=True)
        for f in glob.glob(d + "/*"):
            os.remove(f)
    shutil.rmtree(ROOT + "/cache/Rotoist/jobs", ignore_errors=True)   # force a fresh bake (deleted export + cached alpha would only render from cache)
    nuke.scriptOpen(ROOT + "/examples/Rotoist_example.nk")
    r = nuke.toNode("Read_Plate")
    n = nuke.toNode("Rotoist1")
    w = nuke.toNode("Write_Matte")
    ok_nodes = r is not None and n is not None and w is not None
    check("M4-1a example .nk loads Read_Plate -> Rotoist1 -> Write_Matte",
          ok_nodes and str(n.Class()).startswith("OFXcom.vfxtoolset.rotoist"),
          "nodes=%s class=%s" % ([x.name() for x in nuke.allNodes()] if ok_nodes else None, n.Class() if n else None))
    if not ok_nodes:
        return
    check("M4-1b example defaults: Source/Sequence/Prompt Box/ViTMatte",
          str(n.knob("Source").value()) == "Image sequence" and "plate.####.exr" in str(n.knob("Sequence").value())
          and str(n.knob("Prompt").value()) == "Box" and str(n.knob("Refiner_mode").value()) == "ViTMatte"
          and abs(float(n.knob("Box_x1").value()) - 0.25) < 1e-6,
          "Sequence=%s Prompt=%s Refiner=%s" % (n.knob("Sequence").value(), n.knob("Prompt").value(), n.knob("Refiner_mode").value()))

    # retarget the example at the 2-frame 2K fixture, keep hair pass off for a fast packaged smoke render
    r["file"].setValue(M0 + "/plate_2k/plate.######.exr")
    r["first"].setValue(0); r["last"].setValue(1)
    setv(n, "Sequence", M0 + "/plate_2k")
    setv(n, "Range", "Custom"); setv(n, "First", 0); setv(n, "Last", 1); setv(n, "Step", 1)
    setv(n, "Reference_frame", 0)
    setv(n, "Hair_pass", False)
    setv(n, "Output_pattern", out_export)
    w["file"].setValue(out_write)
    w["file_type"].setValue("exr")
    t0 = time.time()
    err = ""
    try:
        nuke.execute(w, 0, 1)
    except Exception as exc:
        err = str(exc)
    st = str(n.knob("Status").value())
    exp = wait_files(out_export.replace("####", "*"), 2, 120)
    wr = wait_files(out_write.replace("####", "*"), 2, 120)
    good_sizes = all(os.path.getsize(f) > 1000 for f in exp + wr)
    check("M4-1c example renders/exports 2 frames via Write (Auto bake)",
          not err and len(exp) == 2 and len(wr) == 2 and good_sizes and (st.startswith("done:") or "frame" in st),
          "%.1f s | export=%d write=%d | status=%s%s" % (time.time() - t0, len(exp), len(wr), st[:90], (" | err=" + err[:80]) if err else ""))


def test_presets():
    log("== M4-2. presets: loader list + menu submenu + apply ==")
    import rotoist_nuke
    ps = rotoist_nuke.list_presets()
    names = [p["name"] for p in ps]
    ids = [p["id"] for p in ps]
    check("M4-2a presets listed from presets\\*.json", len(ps) == 6 and "greenscreen_cutout" in ids,
          "%d presets: %s" % (len(ps), "; ".join(names)))

    # fresh node, verify every preset key exists as a knob, then apply presets directly (menu path is covered by the GUI test)
    n = nuke.createNode("Rotoist", inpanel=False)
    missing = []
    for p in ps:
        for k in p["values"].keys():
            if n.knob(k) is None:
                missing.append(k)
    missing = sorted(set(missing))
    check("M4-2b every preset knob name exists on the node", len(missing) == 0, "missing=%s" % missing if missing else "all %d keys matched" % len(set(k for p in ps for k in p["values"])))

    rotoist_nuke.apply_preset("greenscreen_cutout", nodes=[n])
    g_ok = (str(n.knob("Prompt").value()) == "None (CK green screen)" and str(n.knob("Refiner_mode").value()) == "CorridorKey"
            and str(n.knob("Output_mode").value()) == "RGBA cutout" and abs(float(n.knob("Despill").value()) - 0.5) < 1e-6
            and str(n.knob("Source").value()) == "Image sequence")
    check("M4-2c preset 'Green screen cutout - CorridorKey' applies",
          g_ok, "Source=%s Prompt=%s Refiner=%s Output=%s Despill=%s" % (
              n.knob("Source").value(), n.knob("Prompt").value(), n.knob("Refiner_mode").value(),
              n.knob("Output_mode").value(), n.knob("Despill").value()))

    rotoist_nuke.apply_preset("hero_hair_vitmatte", nodes=[n])
    h_ok = (str(n.knob("Refiner_mode").value()) == "ViTMatte" and str(n.knob("ViTMatte_model").value()) == "Base"
            and bool(n.knob("Hair_pass").value()) and bool(n.knob("BiRefNet_guide").value())
            and int(n.knob("Guided_filter_radius").value()) == 4)
    check("M4-2d preset 'Hero hair - ViTMatte Base + guide' applies",
          h_ok, "Refiner=%s model=%s hair=%s guide=%s guided_r=%s" % (
              n.knob("Refiner_mode").value(), n.knob("ViTMatte_model").value(), n.knob("Hair_pass").value(),
              n.knob("BiRefNet_guide").value(), n.knob("Guided_filter_radius").value()))

    # CorridorKey ViTMatte hint preset has a Unicode choice label - verify setValue works
    rotoist_nuke.apply_preset("corridorkey_vitmatte_hint", nodes=[n])
    ck_ok = (str(n.knob("Refiner_mode").value()).startswith("ViTMatte") and "CorridorKey" in str(n.knob("Refiner_mode").value())
             and abs(float(n.knob("Hint_quality").value()) - 0.9) < 1e-6)
    check("M4-2e preset 'CorridorKey - ViTMatte hint' applies (Unicode choice)",
          ck_ok, "Refiner=%s Hint_quality=%s" % (n.knob("Refiner_mode").value(), n.knob("Hint_quality").value()))
    nuke.delete(n)


def test_diag():
    log("== M4-3. installed version + diagnostics (new program root) ==")
    n = nuke.createNode("Rotoist", inpanel=False)
    setv(n, "Output_pattern", "")
    try:
        n.knob("Refresh_diagnostics").execute()
    except Exception as exc:
        log("refresh diagnostics exception: %s" % exc)
    ver = str(n.knob("Version").value())
    models = str(n.knob("Models").value())
    logf = str(n.knob("Log_file").value()).replace("\\", "/")
    ck = str(n.knob("CK_backend_status").value())
    ocio = str(n.knob("OCIO").value())
    ort = str(n.knob("ORT_/_CUDA").value())
    check("M4-3a Version = Rotoist 1.0.0 (M4)", "Rotoist 1.0.0" in ver and "(M4)" in ver and "com.vfxtoolset.rotoist" in ver, ver)
    check("M4-3b Models summary: all sets ok under new root", all(("%s ok" % s) in models for s in ("sam31", "sam3", "vitmatte", "birefnet")) and "/Rotoist/models" in models.replace("\\", "/"), models[:160])
    check("M4-3c Log file under new root cache", "/Rotoist/cache/Rotoist/logs/" in logf, logf)
    check("M4-3d CK backend detected (read-only)", "CorridorKey2.0" in ck and "python" in ck.lower(), ck[:160])
    check("M4-3e OCIO diagnostics populated", "ACEScg" in ocio and "57" in ocio, ocio[:160].replace("\n", " | "))
    check("M4-3f ORT/CUDA diagnostics populated", "CUDA" in ort and "1.32.0" in ort, ort[:140])
    nuke.delete(n)


def main():
    log("Rotoist M4 headless tests - Nuke %s" % nuke.NUKE_VERSION_STRING)
    for fn in (test_example, test_presets, test_diag):
        try:
            fn()
        except Exception:
            log("EXCEPTION in %s\n%s" % (fn.__name__, traceback.format_exc()))
            check(fn.__name__, False, "exception")
    fails = [r for r in results if not r[1]]
    log("== M4 headless Nuke suite: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(results) - len(fails), len(results)))
    with open(RESULT, "w", encoding="utf-8") as f:
        f.write(("PASS" if not fails else "FAIL") + "\n")
        for name, ok, detail in results:
            f.write(("PASS " if ok else "FAIL ") + name + " - " + detail + "\n")
    try:
        sys.stdout.flush()
    except Exception:
        pass
    os._exit(0 if not fails else 1)


main()
