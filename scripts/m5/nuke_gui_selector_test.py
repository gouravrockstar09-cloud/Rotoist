# Rotoist M5 - GUI test of the Rotoist Selector window + GUI Run flow (launched as Nuke17.1.exe script.py).
# Uses the real PySide6 dialog: Auto-detect -> add vehicle candidate -> Next -> quality Standard/Rough -> Back/Next
# -> Save -> node selection knobs; then Run Rotoist (GUI QTimer polling) -> Rough/Standard vehicle job -> outputs.
import glob
import json
import os
import shutil
import sys
import time
import traceback

import nuke
from PySide6 import QtCore, QtGui, QtWidgets, QtTest

ROOT = (os.environ.get("ROTOIST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))).replace("\\", "/")
M5 = ROOT + "/cache/Rotoist/m5"
CACHE = M5 + "/gui_selector_cache"
BUS = ROOT + "/cache/Rotoist/m1/text_test/bus_move/bus.######.png"
LOG = M5 + "/gui_selector_test.log"
RESULT = M5 + "/gui_selector_test.result.txt"
lines, checks = [], []
refs = {}
timers = {}
t0 = time.time()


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
    log("== M5 GUI selector test: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    try:
        with open(RESULT, "w", encoding="utf-8") as f:
            f.write(("PASS" if not fails else "FAIL") + "\n")
            for n, ok, d in checks:
                f.write(("PASS " if ok else "FAIL ") + n + " - " + d + "\n")
    except Exception:
        pass
    os._exit(0 if not fails else 1)


def find_dialog():
    try:
        for w in QtWidgets.QApplication.topLevelWidgets():
            if isinstance(w, QtWidgets.QDialog) and w.isVisible() and "Rotoist" in str(w.windowTitle()):
                return w
    except Exception:
        pass
    return None


def driver():
    if refs.get("busy"):
        return
    dlg = refs.get("dlg") or find_dialog()
    if dlg is None:
        return
    refs["dlg"] = dlg
    refs["busy"] = True
    st = refs.get("state", 0)
    try:
        if st == 0:
            if dlg.cand_list.count() == 0:
                dlg.btn_auto.click()                   # auto-detect runs on open; click only if it has not populated yet
            names = [dlg.cand_list.item(i).text() for i in range(dlg.cand_list.count())]
            if not names:
                refs["busy"] = False
                return
            refs["state"] = 1
            refs["cand_names"] = names
            refs["cand_count"] = len(names)
            row = 0
            for i, t in enumerate(names):
                if "vehicle" in t:
                    row = i
                    break
            if dlg.cand_list.count() > 0:
                dlg.cand_list.setCurrentRow(row)
                dlg.btn_add_cand.click()
            refs["table_rows"] = dlg.obj_table.rowCount()
            info = []
            for ov in dlg.canvas.overlays.values():
                if ov is None or ov.isNull():
                    continue
                raw = bytes(ov.constBits())[:ov.sizeInBytes()]
                al = raw[3::4]
                info.append((ov.width(), ov.height(), round(sum(1 for a in al if a > 0) / float(max(1, len(al))), 4), int(al[0])))
            refs["overlay_info"] = info
        elif st == 1:
            refs["state"] = 2
            # --- refinement point (Alt+click subtract) on the selected object + zoom/pan/fit checks (real GUI events)
            try:
                c = dlg.canvas
                dlg.obj_table.selectRow(0)
                o_before = dict(dlg.session.objects[0])
                c.repaint()
                r = c._view_rect()
                nx, ny = 0.08, 0.08
                pt = QtCore.QPoint(int(r.x() + nx * r.width()), int(r.y() + ny * r.height()))
                QtTest.QTest.mouseClick(c, QtCore.Qt.LeftButton, QtCore.Qt.AltModifier, pt)
                o_after = dict(dlg.session.objects[0])
                refs["refine_info"] = {"count": len(dlg.session.objects), "points": len(o_after.get("prompt_points") or []),
                                       "last": (o_after.get("prompt_points") or [[0, 0, 1]])[-1],
                                       "mask": os.path.basename(o_after.get("mask_file", "")),
                                       "mask_before": os.path.basename(o_before.get("mask_file", "")),
                                       "status": str(dlg.lbl_status1.text())}
                c.repaint()
                r = c._view_rect()
                pos = QtCore.QPointF(r.center())
                ev = QtGui.QWheelEvent(pos, QtCore.QPointF(c.mapToGlobal(QtCore.QPoint(int(pos.x()), int(pos.y())))),
                                       QtCore.QPoint(0, 0), QtCore.QPoint(0, 120), QtCore.Qt.NoButton, QtCore.Qt.NoModifier,
                                       QtCore.Qt.NoScrollPhase, False)
                QtWidgets.QApplication.sendEvent(c, ev)
                c.repaint()
                ncenter = c._to_norm(pos)
                refs["zoom_info"] = {"wheel": round(float(c.zoom), 3),
                                     "center": None if ncenter is None else (round(ncenter[0], 3), round(ncenter[1], 3))}
                QtTest.QTest.keyClick(c, QtCore.Qt.Key_F)
                refs["zoom_info"]["fit"] = round(float(c.zoom), 3)
            except Exception:
                refs["zoom_refine_err"] = traceback.format_exc()
            check_plan1 = dlg.plan_view.toPlainText() if dlg.stack.currentIndex() == 1 else ""
            if dlg.stack.currentIndex() == 0:
                dlg.btn_next.click()
            check_plan1 = dlg.plan_view.toPlainText()
            refs["plan_text"] = check_plan1
            refs["stack_after_next"] = dlg.stack.currentIndex()
        elif st == 2:
            refs["state"] = 3
            dlg.quality_combo.setCurrentText("Rough")
            refs["plan_draft"] = dlg.plan_view.toPlainText()
            dlg.quality_combo.setCurrentText("Standard")
            refs["plan_standard"] = dlg.plan_view.toPlainText()
        elif st == 3:
            refs["state"] = 4
            dlg.btn_back.click()
            refs["stack_after_back"] = dlg.stack.currentIndex()
            dlg.btn_next.click()
            refs["stack_next2"] = dlg.stack.currentIndex()
        elif st == 4:
            refs["state"] = 5
            try:
                timers["driver"].stop()
            except Exception:
                pass
            dlg.btn_save.click()                       # saves selection -> on_save -> accept
    except Exception:
        refs["driver_err"] = traceback.format_exc()
        try:
            if timers.get("driver"):
                timers["driver"].stop()
        except Exception:
            pass
        try:
            dlg.reject()
        except Exception:
            pass
    finally:
        refs["busy"] = False


def run_poll():
    try:
        g = refs.get("node")
        st = str(g["status"].value()) if g is not None else ""
        if st.startswith(("done:", "error:", "cancelled")):
            refs["run_final"] = st
            refs["run_time"] = time.time() - refs.get("run_t0", time.time())
            try:
                timers["run"].stop()
            except Exception:
                pass
            # Reader/preview refresh is intentionally deferred out of the completion timer callback (QTimer
            # singleShot(0)); give that zero-timer a moment to run before inspecting root readers.
            QtCore.QTimer.singleShot(500, finish_run)
            return
        if time.time() - refs.get("run_t0", time.time()) > 180:
            refs["run_final"] = st + " (GUI run timeout)"
            try:
                timers["run"].stop()
            except Exception:
                pass
            QtCore.QTimer.singleShot(500, finish_run)
            return
    except Exception:
        refs["run_err"] = traceback.format_exc()
        try:
            timers["run"].stop()
        except Exception:
            pass
        finish_run()
    timers["run"].start(300)


def finish_run():
    try:
        g = refs.get("node")
        st = refs.get("run_final", "")
        files = sorted(os.path.basename(p) for p in glob.glob(CACHE + "/out/**/*.exr", recursive=True))
        check("GUI3 Run Rotoist (Standard vehicle, no CK) completes via GUI QTimer", st.startswith("done:") and g["ready"].value() == 1 and len(files) == 4,
              "%.1fs | %s | files=%s" % (refs.get("run_time", 0), st, files))
        import rotoist_simple
        reads = sorted(n.name() for n in nuke.root().nodes()
                       if n.name().startswith("Read_RotoistGui_") and rotoist_simple._is_our_reader(n))
        bds = [n.name() for n in nuke.root().nodes() if n.name() == "Rotoist_cache_RotoistGui"]
        rdg = nuke.root().node("Read_RotoistGui_Mattes")
        rl = nuke.layers(rdg) if rdg is not None else []
        check("GUI4 cache-backed root-level AOV reader group (combined + object layers) + backdrop created after GUI run",
              reads == ["Read_RotoistGui_Mattes"] and len(bds) == 1 and "combined" in rl and "obj01_minibus" in rl,
              "%s | %s layers=%s" % (reads, bds, rl))
    except Exception:
        log("finish_run EXC\n" + traceback.format_exc())
        check("GUI finish_run exception", False, traceback.format_exc().splitlines()[-1][:140])
    finish()


def start():
    try:
        log("GUI selector test start %s GUI=%s" % (nuke.NUKE_VERSION_STRING, nuke.GUI))
        import rotoist_simple
        import rotoist_selector
        shutil.rmtree(CACHE, ignore_errors=True)
        os.makedirs(CACHE, exist_ok=True)
        # GUI0: mask_overlay itself must be mask-shaped (transparent outside the mask, fill + bright rim inside)
        tm = CACHE + "/_overlay_selftest_mask.png"
        mi = QtGui.QImage(64, 64, QtGui.QImage.Format_Grayscale8)
        mi.fill(0)
        mp = QtGui.QPainter(mi)
        mp.fillRect(16, 16, 32, 32, QtGui.QColor(255, 255, 255))
        mp.end()
        mi.save(tm)
        ov = rotoist_selector.mask_overlay(tm, (255, 88, 88), alpha_fill=105, alpha_rim=215, max_dim=64)
        pin, pout, prim = ov.pixelColor(32, 32), ov.pixelColor(2, 2), ov.pixelColor(15, 32)
        check("GUI0 mask overlay is mask-shaped (fill alpha inside, transparent outside, bright rim)",
              ov is not None and not ov.isNull() and 100 <= pin.alpha() <= 112 and pout.alpha() == 0 and prim.alpha() >= 180,
              "inside a=%d outside a=%d rim a=%d size=%dx%d" % (pin.alpha(), pout.alpha(), prim.alpha(), ov.width(), ov.height()))
        r = nuke.createNode("Read", inpanel=False)
        r["file"].setValue(BUS); r["first"].setValue(0); r["last"].setValue(1)
        g = rotoist_simple.create(connect_selected=False)
        g.setName("RotoistGui", uncollide=True)
        g.setInput(0, r)
        g["range_first"].setValue(0); g["range_last"].setValue(1); g["ref_frame"].setValue(0)
        g["cache_dir"].setValue(CACHE)
        refs["node"] = g
        refs["state"] = 0
        dt = QtCore.QTimer()
        dt.setInterval(300)
        dt.timeout.connect(driver)
        timers["driver"] = dt
        dt.start()
        # blocks in the modal selector dialog while driver() interacts with it via QTimer
        rotoist_simple.select_objects(g)
        try:
            dt.stop()
        except Exception:
            pass
        log("select_objects returned; driver state=%s" % refs.get("state"))
        check("GUI1 selector dialog opened and Save closed it", refs.get("state") == 5 and refs.get("dlg") is not None,
              "state=%s err=%s" % (refs.get("state"), (refs.get("driver_err") or "")[-160:]))
        check("GUI2 auto-detect candidates + add vehicle candidate via dialog", refs.get("cand_count", 0) >= 1 and refs.get("table_rows", 0) == 1,
              "candidates=%s" % (refs.get("cand_names") or [])[:3])
        oi = refs.get("overlay_info") or []
        check("GUI5 canvas object overlay covers only the selected mask (not the full frame)",
              len(oi) >= 1 and all(0.002 < frac < 0.85 and corner == 0 for _w, _h, frac, corner in oi), str(oi))
        pstd = refs.get("plan_standard", "")
        pdft = refs.get("plan_draft", "")
        check("GUI2b Next -> plan page populated; quality toggle updates plan; Back/Next works",
              refs.get("stack_after_next") == 1 and "Auto plan" in refs.get("plan_text", "") and refs.get("stack_after_back") == 0
              and refs.get("stack_next2") == 1 and "ViTMatte" in pstd and "Auto plan" in pdft,
              "plan_std=%s... draft_lines=%d" % (pstd[25:110].replace("\n", " "), pdft.count("\n")))
        ri = refs.get("refine_info") or {}
        check("GUI6 Alt+click subtract refinement point refines the selected object in place (real mouse event)",
              ri.get("count") == 1 and ri.get("points") == 2 and ri.get("last", [0, 0, 1])[2] == 0
              and str(ri.get("mask", "")).startswith("refine_") and ri.get("mask") != ri.get("mask_before")
              and "Refined #1" in str(ri.get("status", "")),
              "%s%s" % (ri, (" ERR=" + (refs.get("zoom_refine_err") or "")[-200:]) if refs.get("zoom_refine_err") else ""))
        zi = refs.get("zoom_info") or {}
        check("GUI7 wheel zoom (keeps cursor image point) + F resets fit",
              float(zi.get("wheel", 0) or 0) > 1.05 and zi.get("fit") == 1.0
              and zi.get("center") is not None and abs(zi["center"][0] - 0.5) < 0.03 and abs(zi["center"][1] - 0.5) < 0.03,
              "%s%s" % (zi, (" ERR=" + (refs.get("zoom_refine_err") or "")[-200:]) if refs.get("zoom_refine_err") else ""))
        sel = json.loads(str(g["selection_json"].value() or "{}"))
        masks = glob.glob(CACHE + "/analysis/selection/obj*.png")
        check("GUI2c selection saved into node + cache (mask, selection.json, plan.json)",
              len(sel.get("objects", [])) == 1 and sel["objects"][0]["category"] == "vehicle" and len(masks) == 1
              and os.path.isfile(CACHE + "/analysis/selection/selection.json") and os.path.isfile(CACHE + "/analysis/plan.json")
              and "minibus" in str(g["selection_summary"].value()),
              "summary=%s category=%s mask=%s" % (g["selection_summary"].value(), sel.get("objects", [{}])[0].get("category"), [os.path.basename(m) for m in masks]))
        refs["run_t0"] = time.time()
        rst = rotoist_simple.run(g)
        rt = QtCore.QTimer()
        rt.timeout.connect(run_poll)
        timers["run"] = rt
        rt.start(300)
    except Exception:
        log("start EXC\n" + traceback.format_exc())
        check("GUI start exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


QtCore.QTimer.singleShot(5000, start)
