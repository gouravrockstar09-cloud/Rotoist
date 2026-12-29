# Rotoist polish GUI test: embedded Progress tab in the node properties (replaces floating Bake Monitor),
# live progress, Cancel, resume/done, node badge/panel, Open in Viewer, Create Reads Viewer connect.
# Launched as Nuke17.1.exe script.py.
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
CACHE = M5 + "/gui_progress_tab_cache"
BUS = ROOT + "/cache/Rotoist/m1/text_test/bus_move/bus.%06d.png"
LOG = M5 + "/gui_bake_monitor_test.log"
RESULT = M5 + "/gui_bake_monitor_test.result.txt"
lines, checks, refs = [], [], {}
timers = {}


def log(s):
    lines.append(str(s))
    try:
        with open(LOG, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


def finish():
    fails = [c for c in checks if not c[1]]
    log("== GUI Progress tab test: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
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


def find_progress_widget(node_name):
    for w in QtWidgets.QApplication.allWidgets():
        try:
            if w.objectName() == "RotoistProgressTab" and getattr(w, "node_name", "") == node_name:
                return w
        except Exception:
            continue
    return None


def start():
    try:
        import rotoist_simple, rotoist_monitor
        log("GUI Progress tab test start %s GUI=%s" % (nuke.NUKE_VERSION_STRING, nuke.GUI))
        shutil.rmtree(CACHE, ignore_errors=True)
        os.makedirs(CACHE, exist_ok=True)
        r = nuke.createNode("Read", inpanel=False)
        r["file"].setValue(BUS); r["first"].setValue(0); r["last"].setValue(5)
        g = rotoist_simple.create(connect_selected=False)
        g.setName("RotoistMon", uncollide=True)
        g.setInput(0, r)
        g["range_first"].setValue(0); g["range_last"].setValue(5); g["ref_frame"].setValue(0)
        g["cache_dir"].setValue(CACHE)
        refs["node"] = g
        build_selection(g, CACHE)
        # open the node properties so Nuke builds the embedded Progress tab widget
        try:
            g.showControlPanel()
        except Exception:
            log("showControlPanel EXC\n" + traceback.format_exc())
        QtCore.QTimer.singleShot(700, begin_run)
    except Exception:
        log("start EXC\n" + traceback.format_exc())
        check("progress tab start exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def begin_run():
    try:
        import rotoist_simple
        g = refs["node"]
        QtWidgets.QApplication.processEvents()
        w = find_progress_widget(g.fullName())
        refs["widget"] = w
        refs["embedded_found"] = w is not None
        refs["has_knob"] = g.knob("bake_progress") is not None
        refs["tab_knob"] = g.knob("progress") is not None
        refs["monitor_classes"] = [type(x).__name__ for x in QtWidgets.QApplication.topLevelWidgets() if "Monitor" in type(x).__name__ or "Baking mattes" in str(x.windowTitle())]
        refs["started_t0"] = time.time()
        rotoist_simple.run(g)
        refs["run1"] = {"pcts": [], "saw_visible": False, "saw_engine": False, "saw_badge": False, "saw_panel": False,
                        "snap_rows": [], "cancel_clicked": False, "widget_seen": False}
        t = QtCore.QTimer()
        t.setInterval(90)
        t.timeout.connect(poll_cancel)
        timers["cancel"] = t
        t.start()
    except Exception:
        log("begin_run EXC\n" + traceback.format_exc())
        check("progress tab begin exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def poll_cancel():
    try:
        import rotoist_simple
        g = refs.get("node")
        info = refs["run1"]
        if g is None:
            return
        w = refs.get("widget") or find_progress_widget(g.fullName())
        if w is not None:
            refs["widget"] = w
            info["widget_seen"] = True
            try:
                w._tick()
            except Exception:
                pass
        nm = g.fullName()
        job = rotoist_simple._JOBS.get(nm)
        if job is not None:
            snap = job.get("snap") or rotoist_simple._progress_snapshot(job)
            try:
                pv = float(snap.get("pct", 0.0) or 0.0)
                if 0.0 < pv < 0.999:
                    info["pcts"].append(round(pv, 3))
            except Exception:
                pass
            if snap.get("phase_kind") == "engine" and not info["saw_engine"]:
                info["saw_engine"] = True
                info["snap_rows"] = [(r.get("label"), r.get("state"), r.get("kind")) for r in snap.get("rows") or []]
                try:
                    info["panel_engine"] = str(g["status"].value())
                except Exception:
                    pass
            try:
                lab = str(g["label"].value() if g.knob("label") else "")
                if "\u25b0" in lab or "\u25b1" in lab:
                    info["saw_badge"] = True
                    info["badge"] = lab
            except Exception:
                pass
            try:
                stt = str(g["status"].value())
                if "Baking" in stt:
                    info["saw_panel"] = True
            except Exception:
                pass
        if not info["cancel_clicked"] and job is not None:
            if info["saw_engine"] and len(set(info["pcts"])) >= 2:
                info["cancel_clicked"] = True
                info["cancel_state"] = {
                    "widget": w is not None,
                    "title": w.title.text() if w is not None else "",
                    "pct": w.pct_lbl.text() if w is not None else "",
                    "cancel_enabled": w.btn_cancel.isEnabled() if w is not None else False,
                    "phase": w.phase_lbl.text() if w is not None else "",
                    "rows": [(r.get("label"), r.get("state")) for r in (w.rows.rows if w is not None else [])],
                }
                if w is not None:
                    w.btn_cancel.click()
                else:
                    rotoist_simple.cancel(g)
        if g["job_running"].value() == 0:
            info["cancelled_status"] = str(g["status"].value())
            info["cancelled_snap"] = json.loads(str(g["progress_json"].value() or "{}")) if g.knob("progress_json") else {}
            if w is not None:
                try:
                    w._tick()
                except Exception:
                    pass
                info["widget_after_cancel"] = {"title": w.title.text(), "state": (w.last_snap or {}).get("state"), "pct": w.pct_lbl.text()}
            try:
                timers["cancel"].stop()
            except Exception:
                pass
            check_cancel_and_start_resume()
    except Exception:
        log("poll_cancel EXC\n" + traceback.format_exc())
        try:
            timers["cancel"].stop()
        except Exception:
            pass
        check("poll_cancel exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def check_cancel_and_start_resume():
    import rotoist_simple
    g = refs["node"]
    info = refs["run1"]
    rows = info.get("snap_rows") or []
    pcts = info.get("pcts") or []
    check("PT1 Progress tab widget embedded in node properties (PythonCustomKnob, no floating monitor window)",
          refs.get("embedded_found") and refs.get("has_knob") and refs.get("tab_knob") and not refs.get("monitor_classes"),
          "widget=%s knob=%s tab=%s monitors=%s" % (refs.get("embedded_found"), refs.get("has_knob"), refs.get("tab_knob"), refs.get("monitor_classes")))
    check("PT2 Progress tab shows live bake progress: widget state, badge + panel progress, object row, advancing %",
          info.get("widget_seen") and info.get("saw_badge") and info.get("saw_panel")
          and info.get("saw_engine") and any(r[2] == "object" and r[1] == "active" for r in rows) and len(set(pcts)) >= 2,
          "rows=%s pcts=%s" % (rows, sorted(set(pcts))[:8]))
    cs = info.get("cancel_state") or {}
    check("PT3 Progress tab Cancel button cancels the bake -> status/snapshot cancelled + widget Cancelled",
          cs.get("widget") and cs.get("cancel_enabled") and "Baking mattes" in str(cs.get("title", "")) and "Object 1 of 1" in str(cs.get("phase", ""))
          and str(info.get("cancelled_status", "")).startswith("cancelled") and (info.get("cancelled_snap") or {}).get("state") == "cancelled"
          and (info.get("widget_after_cancel") or {}).get("state") == "cancelled" and (info.get("widget_after_cancel") or {}).get("title") == "Cancelled",
          "cancel=%s | after=%s" % (cs, info.get("widget_after_cancel")))
    refs["run2"] = {"pcts": []}
    refs["run2_t0"] = time.time()
    rotoist_simple.run(g)
    t = QtCore.QTimer()
    t.setInterval(120)
    t.timeout.connect(poll_done)
    timers["done"] = t
    t.start()


def poll_done():
    try:
        import rotoist_simple
        g = refs["node"]
        info = refs["run2"]
        nm = g.fullName()
        job = rotoist_simple._JOBS.get(nm)
        if job is not None:
            snap = job.get("snap") or {}
            try:
                pv = float(snap.get("pct", 0.0) or 0.0)
                if 0.0 < pv < 0.999:
                    info["pcts"].append(round(pv, 3))
            except Exception:
                pass
        if g["job_running"].value() == 0:
            st = str(g["status"].value())
            info["final_status"] = st
            info["elapsed"] = time.time() - refs["run2_t0"]
            try:
                info["final_snap"] = json.loads(str(g["progress_json"].value() or "{}"))
            except Exception:
                info["final_snap"] = {}
            info["ready"] = g["ready"].value()
            info["label_after"] = str(g["label"].value()) if g.knob("label") else ""
            try:
                info["tile_after"] = int(g["tile_color"].value())
            except Exception:
                info["tile_after"] = None
            info["final_snap_knob"] = info.get("final_snap", {})
            w = refs.get("widget") or find_progress_widget(nm)
            if w is not None:
                try:
                    w._tick()
                except Exception:
                    pass
                refs["widget_after_done"] = w
                info["widget"] = {"title": w.title.text(), "pct": w.pct_lbl.text(), "state": (w.last_snap or {}).get("state"),
                                  "viewer_visible": (not w.btn_viewer.isHidden()), "cancel_enabled": w.btn_cancel.isEnabled(),
                                  "timing_dots": w.dot.text(), "bar_state": w.bar.state,
                                  "rows": [(r.get("label"), r.get("state")) for r in (w.rows.rows or [])]}
            try:
                timers["done"].stop()
            except Exception:
                pass
            check_done()
    except Exception:
        log("poll_done EXC\n" + traceback.format_exc())
        try:
            timers["done"].stop()
        except Exception:
            pass
        check("poll_done exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def check_done():
    import rotoist_simple
    g = refs["node"]
    i2 = refs["run2"]
    fs = i2.get("final_snap") or {}
    files = sorted(os.path.basename(p) for p in glob.glob(CACHE + "/out/**/*.exr", recursive=True))
    w = i2.get("widget") or {}
    rows = w.get("rows") or []
    check("PT4 rerun same plan resumes and completes -> done snapshot, outputs, ready=1",
          str(i2.get("final_status", "")).startswith("done:") and i2.get("ready") == 1 and fs.get("state") == "done" and fs.get("pct") == 1.0
          and len(files) == 12, "%.1fs | %s | files=%d" % (i2.get("elapsed", 0), str(i2.get("final_status", ""))[:70], len(files)))
    check("PT5 Progress tab done state stays: green 'Bake complete', 100%, all rows done, Open in Viewer visible; node badge restored",
          w.get("title") == "Bake complete" and w.get("pct") == "100%" and w.get("state") == "done" and w.get("bar_state") == "done"
          and w.get("viewer_visible") and (not w.get("cancel_enabled")) and rows and all(r[1] == "done" for r in rows)
          and i2.get("label_after") == "" and i2.get("tile_after") == 0xE08A2EFF,
          "widget=%s label=%r tile=%s" % (w, i2.get("label_after"), i2.get("tile_after")))
    # ---- interactive Create Reads connects primary reader to the active Viewer; Open in Viewer button invokes it
    try:
        viewers = nuke.allNodes("Viewer")
        if not viewers:
            nuke.nodes.Viewer()
        with g:
            readers = rotoist_simple.make_reads(g)
        v = None
        try:
            av = nuke.activeViewer()
            v = av.node() if av else None
        except Exception:
            v = None
        if v is None:
            vs = nuke.allNodes("Viewer")
            v = vs[0] if vs else None
        inp = None
        try:
            inp = v.input(0) if v is not None else None
        except Exception:
            inp = None
        stcr = str(g["status"].value())
        # also use the tab's Open in Viewer button
        ww = refs.get("widget_after_done")
        if ww is not None:
            try:
                ww._invoke("open_viewer")
            except Exception:
                pass
        rl = nuke.layers(readers[0]) if readers else []
        check("PT6 Create Reads connects primary AOV reader to Viewer input A; Open in Viewer works from Progress tab",
              len(readers) == 1 and inp is not None and inp.name() == "Read_RotoistMon_Mattes" and "shown in Viewer" in stcr
              and "combined" in rl and "obj01_minibus" in rl,
              "readers=%s viewer_input=%s status=%s layers=%s" % ([r.name() for r in readers], inp.name() if inp is not None else None, stcr[:100], rl))
    except Exception:
        log("viewer EXC\n" + traceback.format_exc())
        check("PT6 viewer exception", False, traceback.format_exc().splitlines()[-1][:160])
    finish()


QtCore.QTimer.singleShot(4500, start)
