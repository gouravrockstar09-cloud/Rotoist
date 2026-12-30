# Rotoist GUI regression test: subject-hint review fixes.
#  - clicking a suggested seed frame updates the actual canvas frame (distinct per-frame PNG, main reference.png untouched)
#  - confirming and reopening a loaded subject hint + Start Bake works (no SameFileError warning loop)
#  - a stale node selection knob falls back to the confirmed on-disk selection instead of looping into review
# Launched as Nuke17.1.exe script.py (synthetic green-screen frames in a temp cache).
import json
import os
import shutil
import sys
import time
import traceback

import nuke
from PySide6 import QtCore, QtGui, QtWidgets

ROOT = (os.environ.get("ROTOIST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))).replace("\\", "/")
M5 = ROOT + "/cache/Rotoist/m5"
TMP = M5 + "/gui_hint_review"
CACHE = TMP + "/cache"
LOG = M5 + "/gui_hint_review_test.log"
RESULT = M5 + "/gui_hint_review_test.result.txt"
lines, checks, refs, timers = [], [], {}, {}


def log(s):
    lines.append(str(s))
    try:
        with open(LOG, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass


def check(name, ok, detail=""):
    detail = " ".join(str(detail or "").split())
    checks.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


def finish():
    fails = [c for c in checks if not c[1]]
    log("== GUI subject-hint review test: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    try:
        with open(RESULT, "w", encoding="utf-8") as f:
            f.write(("PASS" if not fails else "FAIL") + "\n")
            for n, ok, d in checks:
                f.write(("PASS " if ok else "FAIL ") + n + " - " + d + "\n")
    except Exception:
        pass
    os._exit(0 if not fails else 1)


def find_dialog():
    for w in QtWidgets.QApplication.topLevelWidgets():
        if isinstance(w, QtWidgets.QDialog) and w.isVisible() and "Rotoist" in str(w.windowTitle()):
            return w
    return None


def make_frames():
    d = TMP + "/plate"
    os.makedirs(d, exist_ok=True)
    W, H = 640, 360
    for f in range(1, 6):
        im = QtGui.QImage(W, H, QtGui.QImage.Format_RGB32)
        im.fill(QtGui.QColor(20, 190, 45))
        p = QtGui.QPainter(im)
        p.fillRect(0, 0, 32, H, QtGui.QColor(95, 65, 40))
        p.setBrush(QtGui.QColor(190, 150, 120))
        p.setPen(QtGui.QPen(QtGui.QColor(60, 45, 35), 3))
        p.drawEllipse(QtCore.QRect(215, 90, 210, 230))
        if f == 2:
            p.setBrush(QtGui.QColor(35, 70, 205))
            p.setPen(QtCore.Qt.NoPen)
            p.drawEllipse(QtCore.QRect(90, 25, 64, 64))
        p.end()
        im.save(d + "/chroma.%04d.png" % f)


def canvas_px(dlg):
    if dlg is None or dlg.canvas.qimage.isNull():
        return None
    c = dlg.canvas.qimage.pixelColor(122, 57)
    return (c.red(), c.green(), c.blue())


def file_px(path):
    if not path or not os.path.isfile(path):
        return None
    c = QtGui.QImage(path).pixelColor(122, 57)
    return (c.red(), c.green(), c.blue())


def handle_message():
    mw = QtWidgets.QApplication.activeModalWidget()
    if isinstance(mw, QtWidgets.QMessageBox) and "Chroma key" not in str(mw.windowTitle()):
        refs["warnings"] = refs.get("warnings", 0) + 1
        refs.setdefault("messages", []).append((refs.get("phase"), str(mw.windowTitle()), str(mw.text())))
        log("MSGBOX phase=%s: %r | %r" % (refs.get("phase"), mw.windowTitle(), mw.text()))
        mw.accept()
        return True
    return False


def driver():
    if refs.get("busy"):
        return
    if handle_message():
        return
    dlg = refs.get("dlg") or find_dialog()
    if dlg is None:
        return
    refs["dlg"] = dlg
    refs["busy"] = True
    try:
        phase = refs.get("phase")
        st = refs.get("state", 0)
        if phase == "pick":
            if st == 0:
                if dlg._busy:
                    return
                ready = bool(dlg.session.use_green_screen) and dlg.session.hint_object is not None
                refs["settled"] = refs.get("settled", 0) + 1 if ready else 0
                if refs["settled"] < 2:
                    return
                refs["state"] = 1
                refs["initial"] = {
                    "hint_frame": int(dlg.session.hint_frame), "ref": int(dlg.session.ref_frame),
                    "canvas_px": canvas_px(dlg), "ref_px": file_px(CACHE + "/analysis/reference.png"),
                    "items": [(int(dlg.hint_frame_list.item(i).data(QtCore.Qt.UserRole)), dlg.hint_frame_list.item(i).text())
                              for i in range(dlg.hint_frame_list.count())],
                }
                target = -1
                for i in range(dlg.hint_frame_list.count()):
                    if int(dlg.hint_frame_list.item(i).data(QtCore.Qt.UserRole)) == 2:
                        target = i
                        break
                refs["target_row"] = target
                dlg.hint_frame_list.setCurrentRow(target)
            elif st == 1:
                if dlg._busy or int(dlg.session.hint_frame) != 2:
                    return
                refs["state"] = 2
                ho_p = dlg.session.hint_object or {}
                refs["picked"] = {
                    "hint_frame": int(dlg.session.hint_frame), "ref": int(dlg.session.ref_frame),
                    "hint_obj_frame": ho_p.get("frame"), "hint_label": str(ho_p.get("label") or ""),
                    "hint_cat": str(ho_p.get("category") or ""), "hint_source": str(ho_p.get("source") or ""),
                    "preview": str(dlg.session.hint_preview_path), "image": str(dlg.session.image_path),
                    "canvas_path": str(getattr(dlg, "canvas_path", "")), "canvas_px": canvas_px(dlg),
                    "ref_px": file_px(CACHE + "/analysis/reference.png"),
                    "lbl_ref": str(dlg.lbl_ref.text()), "lbl_seed": str(dlg.lbl_hint_frame.text()),
                }
                dlg.btn_next.click()
            elif st == 2:
                refs["state"] = 3
                refs["plan_text"] = dlg.plan_view.toPlainText()[:400]
                log("phase pick: clicking Save selection")
                dlg.btn_save.click()
                try:
                    timers["driver"].stop()
                except Exception:
                    pass
        elif phase == "reopen":
            if st == 0:
                if dlg._busy:
                    return
                refs["rsettled"] = refs.get("rsettled", 0) + 1
                if refs["rsettled"] < 3:
                    return
                refs["state"] = 1
                ho = dlg.session.hint_object or {}
                refs["reopen_view"] = {
                    "ref": int(dlg.session.ref_frame), "hint_frame": int(dlg.session.hint_frame),
                    "confirmed": bool(dlg.session.hint_confirmed), "mask_file": str(ho.get("mask_file")),
                    "canvas_path": str(getattr(dlg, "canvas_path", "")), "canvas_px": canvas_px(dlg),
                    "lbl_ref": str(dlg.lbl_ref.text()), "lbl_seed": str(dlg.lbl_hint_frame.text()),
                }
                dlg.btn_next.click()
            elif st == 1:
                refs["state"] = 2
                log("phase reopen: clicking Start Bake on loaded confirmed selection")
                dlg.btn_start.click()
                log("phase reopen: after click dlg_visible=%s warnings=%d" % (dlg.isVisible(), refs.get("warnings", 0)))
                try:
                    timers["driver"].stop()
                except Exception:
                    pass
    except Exception:
        refs["err"] = traceback.format_exc()
        log("DRIVER EXC phase=%s\n%s" % (refs.get("phase"), refs["err"]))
        try:
            timers["driver"].stop()
        except Exception:
            pass
        try:
            dlg.reject()
        except Exception:
            pass
    finally:
        refs["busy"] = False


def after_pick_save():
    import rotoist_simple
    g = refs["node"]
    try:
        sel = json.loads(str(g["selection_json"].value() or "{}"))
        ho = sel.get("hint_object") or {}
        refs["confirmed_sel"] = sel
        refs["after_save"] = {
            "status": str(g["status"].value())[:160], "confirmed": ho.get("confirmed"), "frame": ho.get("frame"),
            "ref": sel.get("reference_frame"), "job_running": g["job_running"].value(),
            "label": ho.get("label"), "source": ho.get("source"),
        }
        phase_fallback()
    except Exception:
        refs["err"] = traceback.format_exc()
        log("after_pick_save EXC\n" + refs["err"])
        finish()


def _watch_fallback():
    if refs.get("fb_busy"):
        return
    refs["fb_busy"] = True
    try:
        mw = QtWidgets.QApplication.activeModalWidget()
        if isinstance(mw, QtWidgets.QMessageBox) and "Chroma key" not in str(mw.windowTitle()):
            refs["fallback_warnings"] = refs.get("fallback_warnings", 0) + 1
            log("FALLBACK MSGBOX: %r | %r" % (mw.windowTitle(), mw.text()))
            mw.accept()
            return
        d = find_dialog()
        if d is not None:
            refs["fallback_dialogs"] = refs.get("fallback_dialogs", 0) + 1
            log("FALLBACK UNEXPECTED SELECTOR DIALOG %r" % str(d.windowTitle()))
            try:
                d.reject()
            except Exception:
                pass
    finally:
        refs["fb_busy"] = False


def phase_fallback():
    import rotoist_simple
    g1 = refs["node"]
    cache2 = TMP + "/cache2"
    try:
        # fresh cache with the Selector-confirmed selection on disk, plus a node whose selection knob is stale/blank
        os.makedirs(cache2 + "/analysis/selection", exist_ok=True)
        shutil.copyfile(CACHE + "/analysis/selection/hint_subject.png", cache2 + "/analysis/selection/hint_subject.png")
        json.dump(refs.get("confirmed_sel") or {}, open(cache2 + "/analysis/selection/selection.json", "w", encoding="utf-8"), indent=1)
        r2 = nuke.nodes.Read()
        r2["file"].setValue(TMP + "/plate/chroma.####.png")
        r2["first"].setValue(1)
        r2["last"].setValue(5)
        g2 = rotoist_simple.create(connect_selected=False)
        g2.setName("RotoistHintReviewFallback", uncollide=True)
        g2.setInput(0, r2)
        g2["range_first"].setValue(1)
        g2["range_last"].setValue(5)
        g2["ref_frame"].setValue(1)
        g2["cache_dir"].setValue(cache2)
        g2["quality"].setValue("Best")
        g2["chroma_keyer"].setValue("CorridorKey + subject hint")
        # the knob change writes a blank selection to disk; restore the Selector-confirmed selection, then make the node knob stale
        json.dump(refs.get("confirmed_sel") or {}, open(cache2 + "/analysis/selection/selection.json", "w", encoding="utf-8"), indent=1)
        stale = {"version": 1, "reference_frame": 3,
                 "green_screen": {"enabled": True, "key": "auto", "hint": "subject"},
                 "outputs": {"combined": True, "separate": False}, "objects": []}
        rotoist_simple._set_json_knob(g2, "selection_json", stale)
        rotoist_simple._set_json_knob(g2, "plan_json", {})
        refs["fallback_node"] = g2
        refs["fallback_warnings"] = 0
        refs["fallback_dialogs"] = 0
        refs["fb_busy"] = False
        t = QtCore.QTimer()
        t.setInterval(120)
        t.timeout.connect(_watch_fallback)
        timers["watcher"] = t
        t.start()
        # stub the actual plate/engine stage: this check only needs run() to accept the recovered confirmed
        # selection and reach job creation (no Selector dialog); the real bake start is covered in HR3.
        orig_begin, orig_after = rotoist_simple._begin_plate, rotoist_simple._after_plate
        rotoist_simple._begin_plate = lambda node, job: None
        rotoist_simple._after_plate = lambda node, job: None
        try:
            ret = rotoist_simple.run(g2)
        finally:
            rotoist_simple._begin_plate, rotoist_simple._after_plate = orig_begin, orig_after
        refs["fallback_ret"] = ret if not isinstance(ret, str) else ret[:160]
        sel2 = json.loads(str(g2["selection_json"].value() or "{}"))
        ho2 = sel2.get("hint_object") or {}
        refs["fallback"] = {
            "status": str(g2["status"].value())[:220], "confirmed": ho2.get("confirmed"), "frame": ho2.get("frame"),
            "job_running": g2["job_running"].value(), "dialogs": refs.get("fallback_dialogs", 0),
            "warnings": refs.get("fallback_warnings", 0),
        }
        try:
            timers["watcher"].stop()
        except Exception:
            pass
        try:
            rotoist_simple.cancel_rotoist(g2)
        except Exception:
            pass
        phase_reopen()
    except Exception:
        refs["err"] = traceback.format_exc()
        log("phase_fallback EXC\n" + refs["err"])
        finish()


def phase_reopen():
    import rotoist_simple
    g = refs["node"]
    try:
        refs["phase"] = "reopen"
        refs["state"] = 0
        refs["rsettled"] = 0
        refs["dlg"] = None
        refs["warnings"] = 0
        t = QtCore.QTimer()
        t.setInterval(150)
        t.timeout.connect(driver)
        timers["driver"] = t
        t.start()
        rotoist_simple.select_objects(g)
        try:
            t.stop()
        except Exception:
            pass
        refs["reopen_returned"] = True
        sel = json.loads(str(g["selection_json"].value() or "{}"))
        ho = sel.get("hint_object") or {}
        refs["after_reopen"] = {
            "status": str(g["status"].value())[:220], "confirmed": ho.get("confirmed"), "frame": ho.get("frame"),
            "job_running": g["job_running"].value(), "warnings": refs.get("warnings", 0),
        }
        try:
            rotoist_simple.cancel_rotoist(g)
        except Exception:
            pass
        verify_results()
    except Exception:
        refs["err"] = traceback.format_exc()
        log("phase_reopen EXC\n" + refs["err"])
        finish()


def verify_results():
    init = refs.get("initial") or {}
    picked = refs.get("picked") or {}
    asave = refs.get("after_save") or {}
    rv = refs.get("reopen_view") or {}
    aro = refs.get("after_reopen") or {}
    fb = refs.get("fallback") or {}
    ref_path = CACHE + "/analysis/reference.png"
    hint_path = CACHE + "/analysis/hint_frames/hint_000002.png"
    check("HR1 clicking suggested seed frame 2 builds the rough full-foreground hint and switches the actual canvas frame (blue marker), keeps main reference.png on frame 3 and labels the shown seed frame",
          init.get("canvas_px") == (20, 190, 45) and picked.get("hint_frame") == 2 and picked.get("ref") == 1
          and picked.get("hint_label") == "foreground" and picked.get("hint_cat") == "foreground"
          and picked.get("hint_source") == "foreground_hint"
          and picked.get("canvas_px") == (35, 70, 205) and picked.get("ref_px") == (20, 190, 45)
          and os.path.normcase(picked.get("preview", "")) != os.path.normcase(ref_path)
          and os.path.isfile(hint_path) and os.path.normcase(picked.get("canvas_path", "")) == os.path.normcase(hint_path)
          and "hint seed frame 2" in picked.get("lbl_ref", "") and "Seed frame: 2" in picked.get("lbl_seed", ""),
          "init=%s picked=%s" % (init, picked))
    check("HR2 Save selection persists confirmed foreground hint seed frame 2 separately from reference frame 1",
          asave.get("confirmed") is True and asave.get("frame") == 2 and asave.get("ref") == 1 and asave.get("job_running") == 0
          and asave.get("label") == "foreground" and asave.get("source") == "foreground_hint"
          and "selection saved" in asave.get("status", ""),
          "after_save=%s" % (asave,))
    check("HR3 reopening the confirmed subject hint renders the seed frame preview, keeps seed/confirmation and Start Bake starts without warnings",
          rv.get("confirmed") is True and rv.get("hint_frame") == 2 and rv.get("ref") == 1
          and rv.get("canvas_px") == (35, 70, 205) and os.path.normcase(rv.get("canvas_path", "")) == os.path.normcase(hint_path)
          and "hint seed frame 2" in rv.get("lbl_ref", "") and "confirmed" in rv.get("lbl_seed", "")
          and aro.get("job_running") == 1 and aro.get("confirmed") is True and aro.get("frame") == 2
          and aro.get("warnings", 0) == 0 and refs.get("reopen_returned") and not refs.get("err"),
          "reopen_view=%s after_reopen=%s err=%s" % (rv, aro, (refs.get("err") or "")[-160:]))
    check("HR4 stale node selection knob falls back to the confirmed on-disk selection: Run bakes seeded frame 2 with no Selector dialog loop",
          fb.get("confirmed") is True and fb.get("frame") == 2 and fb.get("job_running") == 1
          and fb.get("dialogs", 0) == 0 and fb.get("warnings", 0) == 0 and not refs.get("err"),
          "fallback=%s ret=%s err=%s" % (fb, refs.get("fallback_ret"), (refs.get("err") or "")[-160:]))
    finish()


def start():
    try:
        import rotoist_simple
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(CACHE + "/analysis", exist_ok=True)
        make_frames()
        json.dump({"node_first": 1, "node_last": 5, "first": 1, "last": 5, "key": "green", "detector_version": 6,
                   "scan": {"frames": [
                       {"frame": 1, "detected": True, "coverage": 0.10}, {"frame": 2, "detected": True, "coverage": 0.40},
                       {"frame": 3, "detected": True, "coverage": 0.08}, {"frame": 4, "detected": True, "coverage": 0.12},
                       {"frame": 5, "detected": True, "coverage": 0.09}]}},
                  open(CACHE + "/analysis/keying_range.json", "w", encoding="utf-8"))
        r = nuke.nodes.Read()
        r["file"].setValue(TMP + "/plate/chroma.####.png")
        r["first"].setValue(1)
        r["last"].setValue(5)
        g = rotoist_simple.create(connect_selected=False)
        g.setName("RotoistHintReview", uncollide=True)
        g.setInput(0, r)
        g["range_first"].setValue(1)
        g["range_last"].setValue(5)
        g["ref_frame"].setValue(1)
        g["cache_dir"].setValue(CACHE)
        g["quality"].setValue("Best")
        g["chroma_keyer"].setValue("CorridorKey + subject hint")
        rotoist_simple._set_json_knob(g, "selection_json", {
            "version": 1, "reference_frame": 3, "green_screen": {"enabled": True, "key": "auto", "hint": "subject"},
            "outputs": {"combined": True, "separate": False}, "objects": []})
        refs["node"] = g
        refs["phase"] = "pick"
        refs["state"] = 0
        refs["warnings"] = 0
        t = QtCore.QTimer()
        t.setInterval(150)
        t.timeout.connect(driver)
        timers["driver"] = t
        t.start()
        rotoist_simple.run(g)
        log("run returned status=%r" % str(g["status"].value())[:200])
        QtCore.QTimer.singleShot(600, after_pick_save)
    except Exception:
        refs["err"] = traceback.format_exc()
        log("START EXC\n" + refs["err"])
        finish()


QtCore.QTimer.singleShot(5000, start)
