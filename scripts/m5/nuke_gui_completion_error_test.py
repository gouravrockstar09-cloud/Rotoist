# Rotoist GUI regression: bake completion with an active Viewer on the Rotoist node must not pop Nuke's
# "I'm already executing something else" error dialog (deferred post-finish UI refresh / queued Read reload).
# Launched as Nuke17.1.exe script.py (real GUI).
import glob
import json
import os
import shutil
import sys
import time
import traceback

import nuke
from PySide6 import QtCore, QtWidgets

ROOT = (os.environ.get("ROTOIST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))).replace("\\", "/")
M5 = ROOT + "/cache/Rotoist/m5"
CACHE = M5 + "/gui_completion_error_cache"
BUS = ROOT + "/cache/Rotoist/m1/text_test/bus_move/bus.%06d.png"
LOG = M5 + "/gui_completion_error_test.log"
RESULT = M5 + "/gui_completion_error_test.result.txt"
lines, checks, refs = [], [], {}
timers = {}


def log(s):
    lines.append(str(s))
    try:
        with open(LOG, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass
    try:
        sys.stdout.write("[gui-completion] " + str(s) + "\n")
        sys.stdout.flush()
    except Exception:
        pass


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


def finish():
    fails = [c for c in checks if not c[1]]
    log("== GUI completion (Viewer open) test: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    try:
        with open(RESULT, "w", encoding="utf-8") as f:
            f.write(("PASS" if not fails else "FAIL") + "\n")
            for n, ok, d in checks:
                f.write(("PASS " if ok else "FAIL ") + n + " - " + d + "\n")
    except Exception:
        pass
    os._exit(0 if not fails else 1)


def build_selection(g, cache):
    import rotoist_simple, rotoist_selector
    first, last = int(g["range_first"].value()), int(g["range_last"].value())
    png = rotoist_simple.render_reference(g, first)
    sess = rotoist_selector.SelectionSession(
        cache=cache, analysis_dir=cache + "/analysis", image_path=png, models_dir=rotoist_simple._models_dir(),
        python_exe=rotoist_simple._python_exe(), helper_script=rotoist_simple._helper_script(),
        ref_frame=first, first=first, last=last, frame_count=max(1, last - first + 1),
        ck_available=rotoist_simple._ck_available(), existing_selection=None,
        log_path=cache + "/logs/analysis_stderr.log", nuke_dir=rotoist_simple._nuke_dir(),
        render_reference=lambda f: rotoist_simple.render_reference(g, f))
    try:
        sess.start()
        o = sess.segment_box(0.25, 0.3, 0.78, 0.72)
        sess.update_object(o["id"], label="minibus", category="vehicle")
        sess.set_outputs(combined=True, separate=True)
        pl, sel = sess.build_plan("Rough", frame_count=max(1, last - first + 1))
        saved = sess.save(plan=pl, quality_label="Rough")
    finally:
        sess.close()
    rotoist_simple._apply_selection(g, saved, pl, "Rough")
    return pl, saved


def error_dialogs(close=True):
    """Visible message/dialogs with text (Nuke error modals); closes them if requested."""
    found = []
    try:
        for w in QtWidgets.QApplication.topLevelWidgets():
            try:
                if not w.isVisible():
                    continue
                # Only real dialogs/message boxes - never close Nuke's main window (its title may contain "Nuke").
                is_dlg = isinstance(w, (QtWidgets.QDialog, QtWidgets.QMessageBox)) and not isinstance(w, QtWidgets.QMainWindow)
                if not is_dlg:
                    continue
                texts = [str(w.windowTitle())]
                for fn in ("text", "informativeText", "detailedText"):
                    try:
                        v = getattr(w, fn)()
                        if v:
                            texts.append(str(v))
                    except Exception:
                        pass
                txt = " | ".join(texts)
                if not txt.strip():
                    continue
                if "Chroma key" in txt or "Rotoist" in txt and "Update" in txt:
                    continue
                found.append(txt)
                if close:
                    try:
                        if isinstance(w, QtWidgets.QMessageBox):
                            w.accept()
                        else:
                            w.close()
                    except Exception:
                        pass
            except Exception:
                continue
    except Exception:
        pass
    return found


def start():
    try:
        import rotoist_simple
        log("GUI completion test start %s GUI=%s" % (nuke.NUKE_VERSION_STRING, nuke.GUI))
        shutil.rmtree(CACHE, ignore_errors=True)
        os.makedirs(CACHE, exist_ok=True)
        r = nuke.createNode("Read", inpanel=False)
        r["file"].setValue(BUS); r["first"].setValue(0); r["last"].setValue(1)
        g = rotoist_simple.create(connect_selected=False)
        g.setName("RotoistViewer", uncollide=True)
        g.setInput(0, r)
        g["range_first"].setValue(0); g["range_last"].setValue(1); g["ref_frame"].setValue(0)
        g["cache_dir"].setValue(CACHE)
        refs["node"] = g
        build_selection(g, CACHE)
        log("selection built; creating Viewer")
        # Active Viewer displaying the Rotoist node while the bake runs and finishes
        v = nuke.nodes.Viewer()
        log("Viewer created")
        try:
            v.setInput(0, g)
        except Exception:
            pass
        refs["viewer"] = v
        log("Viewer connected")
        nuke.frame(0)
        log("frame set; scheduling run")
        QtCore.QTimer.singleShot(900, begin_run)
    except Exception:
        log("start EXC\n" + traceback.format_exc())
        check("start exception", False, traceback.format_exc().splitlines()[-1][:180])
        finish()


def begin_run():
    try:
        import rotoist_simple
        g = refs["node"]
        refs["dialogs_start"] = error_dialogs(close=True)
        refs["t0"] = time.time()
        log("starting bake with Viewer input = %s" % (refs.get("viewer").input(0).name() if refs.get("viewer") and refs.get("viewer").input(0) else "none"))
        rotoist_simple.run(g)
        t = QtCore.QTimer()
        t.setInterval(150)
        t.timeout.connect(poll_done)
        timers["poll"] = t
        t.start()
    except Exception:
        log("begin_run EXC\n" + traceback.format_exc())
        check("begin_run exception", False, traceback.format_exc().splitlines()[-1][:180])
        finish()


def poll_done():
    try:
        import rotoist_simple
        g = refs["node"]
        dlgs = error_dialogs(close=True)
        refs.setdefault("dialogs", []).extend(dlgs)
        if g is None or nuke.toNode(g.fullName()) is None:
            return
        if int(g["job_running"].value()) == 0 and str(g["status"].value()).startswith(("done:", "error:", "cancelled")):
            timers["poll"].stop()
            refs["elapsed"] = time.time() - refs.get("t0", time.time())
            # give the deferred post-finish singleShot refresh time to run with the Viewer active
            QtCore.QTimer.singleShot(1200, check_done)
    except Exception:
        log("poll EXC\n" + traceback.format_exc())
        try: timers["poll"].stop()
        except Exception: pass
        check("poll exception", False, traceback.format_exc().splitlines()[-1][:180])
        finish()


def check_done():
    try:
        import rotoist_simple
        g = refs["node"]
        dlgs = error_dialogs(close=True)
        refs.setdefault("dialogs", []).extend(dlgs)
        all_dlgs = [str(x) for x in refs.get("dialogs", [])]
        executing = [x for x in all_dlgs if "already executing" in x.lower()]
        others = [x for x in all_dlgs if "already executing" not in x.lower()]
        st = str(g["status"].value())
        files = sorted(os.path.basename(p) for p in glob.glob(CACHE + "/out/**/*.exr", recursive=True))
        rdg = nuke.root().node("Read_%s_Mattes" % g.name())
        pvr = rotoist_simple._inner(g, "Read_preview")
        reader_ok = rdg is not None and rdg.node("Read_matte") is not None and pvr is not None
        layers = nuke.layers(rdg) if rdg is not None else []
        check("GC1 bake completes with Viewer showing Rotoist node: done + outputs + ready=1",
              st.startswith("done:") and g["ready"].value() == 1 and "combined.0000.exr" in files and "combined.0001.exr" in files,
              "%.1fs | %s | files=%s" % (refs.get("elapsed", 0), st[:120], files))
        check("GC2 no Nuke 'I'm already executing something else' dialog after completion (Viewer active)",
              not executing, "executing_dialogs=%s other_dialogs=%s" % (executing[:2], others[:2]))
        check("GC3 deferred post-finish refresh still runs: preview Read + AOV reader updated while Viewer active",
              reader_ok and "combined" in layers and "obj01_minibus" in layers
              and "/out/combined/combined." in str(pvr["file"].value()) and str(pvr["file"].value()).endswith(".exr"),
              "reader=%s layers=%s preview=%s" % (rdg.name() if rdg is not None else None, layers,
                                                   str(pvr["file"].value()) if pvr is not None else None))
        check("GC4 Viewer remains connected to the Rotoist node after completion",
              refs.get("viewer") is not None and refs["viewer"].input(0) is not None and refs["viewer"].input(0).name() == g.name(),
              str(refs["viewer"].input(0).name() if refs.get("viewer") and refs["viewer"].input(0) else None))
        finish()
    except Exception:
        log("check_done EXC\n" + traceback.format_exc())
        check("check_done exception", False, traceback.format_exc().splitlines()[-1][:180])
        finish()


QtCore.QTimer.singleShot(4500, start)
