# Rotoist polish GUI test: chroma-key detection question in the Selection phase + Viewer-frame default reference frame.
# Launched as Nuke17.1.exe script.py. Uses a synthetic green-screen sequence in a temp cache.
import glob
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
TMP = M5 + "/gui_chroma_frame"
CACHE = TMP + "/cache"
LOG = M5 + "/gui_chroma_frame_test.log"
RESULT = M5 + "/gui_chroma_frame_test.result.txt"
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
    log("== GUI chroma/frame test: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    try:
        with open(RESULT, "w", encoding="utf-8") as f:
            f.write(("PASS" if not fails else "FAIL") + "\n")
            for n, ok, d in checks:
                f.write(("PASS " if ok else "FAIL ") + n + " - " + d + "\n")
    except Exception:
        pass
    os._exit(0 if not fails else 1)


def make_frames():
    d = TMP + "/plate"
    os.makedirs(d, exist_ok=True)
    W, H = 640, 360
    for f in range(1, 6):
        im = QtGui.QImage(W, H, QtGui.QImage.Format_RGB32)
        im.fill(QtGui.QColor(20, 190, 45))                      # green screen
        p = QtGui.QPainter(im)
        p.fillRect(0, 0, 32, H, QtGui.QColor(95, 65, 40))        # wooden edge at one side
        p.setBrush(QtGui.QColor(190, 150, 120)); p.setPen(QtGui.QPen(QtGui.QColor(60, 45, 35), 3))
        p.drawEllipse(QtCore.QRect(215, 90, 210, 230))           # subject
        if f == 3:
            p.setBrush(QtGui.QColor(35, 70, 205)); p.setPen(QtCore.Qt.NoPen)
            p.drawEllipse(QtCore.QRect(90, 25, 64, 64))          # marker only on frame 3
        p.end()
        im.save(d + "/chroma.%04d.png" % f)


def make_non_chroma_frames():
    # mimics a real film plate: warm grey wall + subject + a small pale-blue poster inside the frame.
    # The pale-blue patch must NOT touch the frame border: a border-touching pale-blue region is detected as a
    # pale chroma backdrop (down to ~0.1% coverage), which is the intended automatic keying-range behaviour.
    d = TMP + "/plate_nc"
    os.makedirs(d, exist_ok=True)
    W, H = 640, 360
    for f in range(1, 4):
        im = QtGui.QImage(W, H, QtGui.QImage.Format_RGB32)
        im.fill(QtGui.QColor(128, 122, 116))
        p = QtGui.QPainter(im)
        p.fillRect(0, 0, 90, H, QtGui.QColor(112, 104, 96))
        p.fillRect(430, 120, 90, 70, QtGui.QColor(150, 180, 205))
        p.setBrush(QtGui.QColor(120, 86, 60)); p.setPen(QtGui.QPen(QtGui.QColor(60, 45, 35), 3))
        p.drawEllipse(QtCore.QRect(200, 110, 230, 240))
        p.setBrush(QtGui.QColor(128, 128, 132)); p.setPen(QtCore.Qt.NoPen)
        p.drawEllipse(QtCore.QRect(255, 40, 130, 100))
        p.end()
        im.save(d + "/nonchroma.%04d.png" % f)


def find_dialog():
    for w in QtWidgets.QApplication.topLevelWidgets():
        if isinstance(w, QtWidgets.QDialog) and w.isVisible() and "Rotoist" in str(w.windowTitle()):
            return w
    return None


def handle_prompt(rec):
    mw = QtWidgets.QApplication.activeModalWidget()
    if isinstance(mw, QtWidgets.QMessageBox) and "Chroma key" in str(mw.windowTitle()):
        btns = [b.text() for b in mw.buttons()]
        key_btn = None
        for b in mw.buttons():
            if "Key the screen" in b.text():
                key_btn = b
                break
        rec["prompt_seen"] += 1
        rec.setdefault("prompt_titles", []).append(str(mw.windowTitle()))
        rec.setdefault("prompt_texts", []).append(str(mw.text()))
        rec.setdefault("prompt_buttons", []).append(btns)
        rec.setdefault("prompt_info", []).append(str(mw.informativeText()))
        if key_btn is not None:
            key_btn.click()
        else:
            mw.reject()
        return True
    return False


def driver1():
    if refs.get("busy"):
        return
    dlg = refs.get("dlg") or find_dialog()
    rec = refs["flow"]
    st = rec.get("state", 0)
    if handle_prompt(rec):
        return
    if dlg is None:
        return
    refs["dlg"] = dlg
    refs["busy"] = True
    try:
        if st == 0:
            # wait until prompt was answered and keying mode applied
            if not rec.get("prompt_seen"):
                return
            rec["state"] = 1
            info = dlg.session.green_screen_info or {}
            rec["keying"] = {
                "ref_frame": int(dlg.session.ref_frame), "spin": int(dlg.frame_spin.value()),
                "use_gs": bool(dlg.session.use_green_screen), "key": info.get("key"), "detected": info.get("detected"),
                "frac": info.get("fraction"), "conf": info.get("confidence"),
                "bar_visible": bool(dlg.chroma_bar.isVisible()), "mode_key": bool(dlg.btn_mode_key.isChecked()),
                "mode_sep": bool(dlg.btn_mode_sep.isChecked()), "keying_note": bool(dlg.lbl_keying.isVisible()),
                "cands": len(dlg.session.candidates), "table_enabled": bool(dlg.obj_table.isEnabled()),
                "sep_enabled": bool(dlg.chk_separate.isEnabled()), "comb_enabled": bool(dlg.chk_combined.isEnabled()),
                "comb_checked": bool(dlg.chk_combined.isChecked()), "sep_checked": bool(dlg.chk_separate.isChecked()),
                "next_enabled": bool(dlg.btn_next.isEnabled()),
                "lbl_ref": str(dlg.lbl_ref.text()), "chroma_lbl": str(dlg.lbl_chroma.text()),
            }
            dlg.btn_next.click()
            rec["stack_after_next1"] = int(dlg.stack.currentIndex())
        elif st == 1:
            rec["state"] = 2
            rec["plan_key"] = dlg.plan_view.toPlainText()
            rec["stack_plan"] = int(dlg.stack.currentIndex())
            dlg.btn_back.click()
            rec["stack_after_back"] = int(dlg.stack.currentIndex())
        elif st == 2:
            rec["state"] = 3
            dlg.btn_mode_sep.click()       # switch to Separate mattes -> auto-detect runs
            rec["separate"] = {
                "use_gs": bool(dlg.session.use_green_screen), "mode_sep": bool(dlg.btn_mode_sep.isChecked()),
                "mode_key": bool(dlg.btn_mode_key.isChecked()), "bar_visible": bool(dlg.chroma_bar.isVisible()),
                "cands": len(dlg.session.candidates), "cand_rows": dlg.cand_list.count(),
                "table_enabled": bool(dlg.obj_table.isEnabled()), "keying_note": bool(dlg.lbl_keying.isVisible()),
                "status": str(dlg.lbl_status1.text()),
            }
        elif st == 3:
            rec["state"] = 4
            dlg.btn_mode_key.click()       # back to Keying
            rec["re_key"] = {"use_gs": bool(dlg.session.use_green_screen), "mode_key": bool(dlg.btn_mode_key.isChecked()),
                             "cands": len(dlg.session.candidates), "table_enabled": bool(dlg.obj_table.isEnabled())}
            dlg.btn_next.click()
            rec["stack_after_next2"] = int(dlg.stack.currentIndex())
        elif st == 4:
            rec["state"] = 5
            rec["plan_key2"] = dlg.plan_view.toPlainText()
            dlg.btn_save.click()
            try:
                timers["driver1"].stop()
            except Exception:
                pass
    except Exception:
        rec["err"] = traceback.format_exc()
        try:
            timers["driver1"].stop()
        except Exception:
            pass
        try:
            dlg.reject()
        except Exception:
            pass
    finally:
        refs["busy"] = False


def begin_reopen():
    try:
        import rotoist_simple
        g = refs["node"]
        nuke.frame(5)
        refs["reopen"] = {"prompt_seen": 0, "dlg": None, "reopen_frame_before": int(nuke.frame())}
        rotoist_simple._status(g, "before reopen")
        t = QtCore.QTimer()
        t.setInterval(120)
        t.timeout.connect(driver2)
        timers["driver2"] = t
        t.start()
        rotoist_simple.select_objects(g)      # modal: reopens existing selection (no prompt expected)
        try:
            t.stop()
        except Exception:
            pass
        after_reopen(g)
    except Exception:
        log("reopen EXC\n" + traceback.format_exc())
        check("reopen exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def driver2():
    if refs.get("busy"):
        return
    rec = refs["reopen"]
    dlg = rec.get("dlg") or find_dialog()
    # there must be NO chroma question when reopening an existing saved selection
    if handle_prompt(rec):
        return
    if dlg is None:
        return
    rec["dlg"] = dlg
    refs["busy"] = True
    try:
        if rec.get("checked"):
            return
        rec["checked"] = True
        info = dlg.session.green_screen_info or {}
        rec["state"] = {
            "ref_frame": int(dlg.session.ref_frame), "spin": int(dlg.frame_spin.value()),
            "use_gs": bool(dlg.session.use_green_screen), "bar_visible": bool(dlg.chroma_bar.isVisible()),
            "mode_key": bool(dlg.btn_mode_key.isChecked()), "key": info.get("key"),
            "lbl_ref": str(dlg.lbl_ref.text()),
        }
        try:
            timers["driver2"].stop()
        except Exception:
            pass
        dlg.reject()
    except Exception:
        rec["err"] = traceback.format_exc()
        try:
            dlg.reject()
        except Exception:
            pass
    finally:
        refs["busy"] = False


def after_reopen(g):
    try:
        import rotoist_simple
        f = refs["flow"]
        ro = refs["reopen"]
        k = f.get("keying") or {}
        rp = ro.get("state") or {}
        sel = json.loads(str(g["selection_json"].value() or "{}"))
        pj = json.loads(str(g["plan_json"].value() or "{}"))
        o = (pj.get("objects") or [{}])[0]
        pl = (o.get("pipeline") or {})
        ref_png = CACHE + "/analysis/reference.png"
        col = QtGui.QImage(ref_png).pixelColor(122, 57) if os.path.isfile(ref_png) else QtGui.QColor(0, 0, 0)
        reflog = ""
        try:
            reflog = open(CACHE + "/logs/rotoist_simple.log", encoding="utf-8", errors="replace").read()
        except Exception:
            pass
        check("CF1 chroma-key question shown in Selection phase (green screen detected; both choices offered)",
              f.get("prompt_seen") == 1 and "Chroma key" in " ".join(f.get("prompt_titles") or [])
              and "Chroma key background detected" in " ".join(f.get("prompt_texts") or [])
              and any("Key the screen" in b for b in (f.get("prompt_buttons") or [[]])[0])
              and any("Separate mattes" in b for b in (f.get("prompt_buttons") or [[]])[0]),
              "titles=%s texts=%s buttons=%s" % (f.get("prompt_titles"), f.get("prompt_texts"), f.get("prompt_buttons")))
        check("CF2 choosing Key the screen enters keying mode (no objects/auto-detect; Combined only; CorridorKey no-hint plan)",
              k.get("use_gs") and k.get("key") == "green" and k.get("detected") and k.get("bar_visible") and k.get("mode_key") and not k.get("mode_sep")
              and k.get("keying_note") and k.get("cands") == 0 and not k.get("table_enabled") and not k.get("sep_enabled") and not k.get("comb_enabled")
              and k.get("comb_checked") and not k.get("sep_checked") and k.get("next_enabled")
              and f.get("stack_plan") == 1 and "CorridorKey (no hint)" in f.get("plan_key", "") and "Combined matte" in f.get("plan_key", "")
              and "Separate matte per object" not in f.get("plan_key", ""),
              "keying=%s | plan_has_corridorkey=%s" % (k, "CorridorKey (no hint)" in f.get("plan_key", "")))
        sep = f.get("separate") or {}
        check("CF3 switching to Separate mattes keeps chroma banner, enables object tools and runs auto-detect",
              (not sep.get("use_gs")) and sep.get("mode_sep") and not sep.get("mode_key") and sep.get("bar_visible")
              and sep.get("table_enabled") and (not sep.get("keying_note")) and (sep.get("cands", 0) >= 1),
              "separate=%s" % sep)
        rk = f.get("re_key") or {}
        check("CF4 switching back to Keying re-enters keying mode and plan shows CorridorKey no-hint",
              rk.get("use_gs") and rk.get("mode_key") and rk.get("cands") == 0 and not rk.get("table_enabled")
              and "CorridorKey (no hint)" in f.get("plan_key2", ""),
              "re_key=%s key2=%s" % (rk, "CorridorKey (no hint)" in f.get("plan_key2", "")))
        check("CF5 saved selection: reference_frame == current Viewer frame 3, green-screen key green, Combined only",
              k.get("ref_frame") == 3 and k.get("spin") == 3 and "frame 3" in k.get("lbl_ref", "")
              and sel.get("reference_frame") == 3 and (sel.get("green_screen") or {}).get("enabled") is True
              and (sel.get("green_screen") or {}).get("key") == "green"
              and (sel.get("outputs") or {}) == {"combined": True, "separate": False}
              and (pl.get("prompt") == "none" and pl.get("refiner") == "corridorkey")
              and "green-screen key" in str(g["selection_summary"].value()),
              "ref=%s sel_ref=%s key=%s outputs=%s summary=%s" % (k.get("ref_frame"), sel.get("reference_frame"), (sel.get("green_screen") or {}).get("key"), sel.get("outputs"), g["selection_summary"].value()))
        check("CF6 reference image rendered at frame 3 (frame-3 marker pixel is blue-dominant) + log records viewer frame source",
              col.blue() > col.green() + 10 and "reference frame 3 (viewer)" in reflog,
              "pixel=(%d,%d,%d) log_has=%s" % (col.red(), col.green(), col.blue(), "reference frame 3 (viewer)" in reflog))
        check("CF7 reopening saved selection uses its saved frame 3 + keying mode, no chroma question even though Viewer is on frame 5",
              ro.get("prompt_seen") == 0 and ro.get("reopen_frame_before") == 5 and rp.get("ref_frame") == 3 and rp.get("spin") == 3
              and rp.get("use_gs") and rp.get("bar_visible") and rp.get("mode_key") and "frame 3" in rp.get("lbl_ref", ""),
              "reopen=%s prompt=%s" % (rp, ro.get("prompt_seen")))
    except Exception:
        log("after_reopen EXC\n" + traceback.format_exc())
        check("after_reopen exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()
        return
    QtCore.QTimer.singleShot(300, begin_override)


# ============================================================================================
# phase 3: non-chroma plate (grey wall + interior pale-blue patch, not touching border) -> no prompt, manual keying link
# ============================================================================================
def begin_override():
    try:
        import rotoist_simple
        make_non_chroma_frames()
        r = nuke.nodes.Read()
        r["file"].setValue(TMP + "/plate_nc/nonchroma.####.png")
        r["first"].setValue(1); r["last"].setValue(3)
        g2 = rotoist_simple.create(connect_selected=False)
        g2.setName("RotoistKeyOverride", uncollide=True)
        g2.setInput(0, r)
        g2["range_first"].setValue(1); g2["range_last"].setValue(3); g2["ref_frame"].setValue(1)
        g2["cache_dir"].setValue(CACHE + "_nc")
        refs["ov_node"] = g2
        nuke.frame(2)
        refs["ov"] = {"prompt_seen": 0, "state": 0, "dlg": None, "err": ""}
        refs["ov_busy"] = False
        refs["ov_frame_before"] = int(nuke.frame())
        t = QtCore.QTimer()
        t.setInterval(150)
        t.timeout.connect(driver3)
        timers["driver3"] = t
        t.start()
        rotoist_simple.select_objects(g2)
        try:
            t.stop()
        except Exception:
            pass
        after_override_save(g2)
    except Exception:
        log("override EXC\n" + traceback.format_exc())
        check("override exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def driver3():
    if refs.get("ov_busy"):
        return
    rec = refs["ov"]
    dlg = rec.get("dlg") or find_dialog()
    if handle_prompt(rec):
        return
    if dlg is None:
        return
    rec["dlg"] = dlg
    refs["ov_busy"] = True
    try:
        st = rec.get("state", 0)
        if st == 0:
            rec.setdefault("t0", time.time())
            # wait until the startup auto-detect has fully settled (two quiet polls)
            settled_now = (not dlg._busy) and (bool(dlg.session.candidates) or (time.time() - rec["t0"] > 6.0))
            rec["settled"] = rec.get("settled", 0) + 1 if settled_now else 0
            if rec["settled"] < 2 or dlg.stack.currentIndex() != 0:
                return
            rec["state"] = 1
            info = dlg.session.green_screen_info or {}
            rec["initial"] = {
                "ref_frame": int(dlg.session.ref_frame), "spin": int(dlg.frame_spin.value()),
                "use_gs": bool(dlg.session.use_green_screen), "detected": bool(info.get("detected")),
                "key": info.get("key"), "cands": len(dlg.session.candidates or []),
                "bar_visible": bool(dlg.chroma_bar.isVisible()), "force_visible": bool(dlg.btn_force_key.isVisible()),
                "force_text": str(dlg.btn_force_key.text()), "mode_key": bool(dlg.btn_mode_key.isChecked()),
                "mode_sep": bool(dlg.btn_mode_sep.isChecked()), "table_enabled": bool(dlg.obj_table.isEnabled()),
                "lbl_ref": str(dlg.lbl_ref.text()), "prompt_seen": rec.get("prompt_seen", 0),
            }
            dlg.btn_force_key.click()
            rec["forced"] = {
                "use_gs": bool(dlg.session.use_green_screen), "bar_visible": bool(dlg.chroma_bar.isVisible()),
                "mode_key": bool(dlg.btn_mode_key.isChecked()), "mode_sep": bool(dlg.btn_mode_sep.isChecked()),
                "force_visible": bool(dlg.btn_force_key.isVisible()), "lbl_chroma": str(dlg.lbl_chroma.text()),
                "table_enabled": bool(dlg.obj_table.isEnabled()), "sep_enabled": bool(dlg.chk_separate.isEnabled()),
                "comb_enabled": bool(dlg.chk_combined.isEnabled()), "comb_checked": bool(dlg.chk_combined.isChecked()),
                "sep_checked": bool(dlg.chk_separate.isChecked()), "cands": len(dlg.session.candidates or []),
                "keying_note": bool(dlg.lbl_keying.isVisible()), "next_enabled": bool(dlg.btn_next.isEnabled()),
                "status": str(dlg.lbl_status1.text()),
            }
        elif st == 1:
            rec["state"] = 2
            dlg.btn_next.click()
            rec["stack_plan"] = int(dlg.stack.currentIndex())
            rec["plan_text"] = dlg.plan_view.toPlainText()
            dlg.btn_save.click()
            try:
                timers["driver3"].stop()
            except Exception:
                pass
    except Exception:
        rec["err"] = traceback.format_exc()
        try:
            timers["driver3"].stop()
        except Exception:
            pass
        try:
            dlg.reject()
        except Exception:
            pass
    finally:
        refs["ov_busy"] = False


def after_override_save(g2):
    try:
        rec = refs["ov"]
        init = rec.get("initial") or {}
        forced = rec.get("forced") or {}
        sel = json.loads(str(g2["selection_json"].value() or "{}"))
        pj = json.loads(str(g2["plan_json"].value() or "{}"))
        o = (pj.get("objects") or [{}])[0]
        pl = (o.get("pipeline") or {})
        nclog = ""
        try:
            nclog = open(CACHE + "_nc/logs/rotoist_simple.log", encoding="utf-8", errors="replace").read()
        except Exception:
            pass
        check("CF8 non-chroma plate (grey wall + small interior blue patch): no prompt/banner, auto-detect runs, manual key link visible; Viewer frame 2",
              rec.get("prompt_seen") == 0 and not rec.get("err") and rec.get("state") == 2
              and refs.get("ov_frame_before") == 2 and init.get("ref_frame") == 2 and init.get("spin") == 2
              and not init.get("use_gs") and not init.get("detected") and init.get("key") is None
              and not init.get("bar_visible") and init.get("force_visible") and "CorridorKey" in init.get("force_text", "")
              and init.get("cands", 0) >= 1 and init.get("table_enabled")
              and "rendering reference frame 2 (viewer)" in nclog,
              "init=%s err=%s" % (init, (rec.get("err") or "")[-160:]))
        check("CF9 clicking the manual key link enters keying mode: banner shows manual keying, Combined only locked, object tools off, no candidates",
              forced.get("use_gs") and forced.get("bar_visible") and forced.get("mode_key") and not forced.get("mode_sep")
              and not forced.get("force_visible") and "no chroma screen auto-detected" in forced.get("lbl_chroma", "")
              and not forced.get("table_enabled") and not forced.get("sep_enabled") and not forced.get("comb_enabled")
              and forced.get("comb_checked") and not forced.get("sep_checked") and forced.get("cands") == 0
              and forced.get("keying_note") and forced.get("next_enabled")
              and "no chroma screen auto-detected" in forced.get("status", ""),
              "forced=%s" % forced)
        check("CF10 manual keying plan + saved selection: CorridorKey no-hint, Combined only, key auto -> summary blue/green, reference_frame 2",
              rec.get("stack_plan") == 1 and "CorridorKey (no hint)" in rec.get("plan_text", "")
              and "Combined matte" in rec.get("plan_text", "") and "Separate matte per object" not in rec.get("plan_text", "")
              and sel.get("reference_frame") == 2 and (sel.get("green_screen") or {}).get("enabled") is True
              and (sel.get("green_screen") or {}).get("key") == "auto"
              and (sel.get("outputs") or {}) == {"combined": True, "separate": False}
              and (pl.get("prompt") == "none" and pl.get("refiner") == "corridorkey")
              and "green-screen key (blue/green)" in str(g2["selection_summary"].value()),
              "ref=%s gs=%s outputs=%s pipeline=%s/%s summary=%s" % (sel.get("reference_frame"), sel.get("green_screen"), sel.get("outputs"), pl.get("prompt"), pl.get("refiner"), g2["selection_summary"].value()))
    except Exception:
        log("after_override_save EXC\n" + traceback.format_exc())
        check("after_override_save exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()
        return
    QtCore.QTimer.singleShot(300, begin_reopen2)


def begin_reopen2():
    try:
        import rotoist_simple
        g = refs["ov_node"]
        nuke.frame(3)
        refs["ov2"] = {"prompt_seen": 0, "state": 0, "dlg": None, "err": "", "frame_before": int(nuke.frame())}
        refs["ov2_busy"] = False
        t = QtCore.QTimer()
        t.setInterval(120)
        t.timeout.connect(driver4)
        timers["driver4"] = t
        t.start()
        rotoist_simple.select_objects(g)      # reopens saved forced-key selection (no prompt expected)
        try:
            t.stop()
        except Exception:
            pass
        after_override_toggle(g)
    except Exception:
        log("reopen2 EXC\n" + traceback.format_exc())
        check("reopen2 exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def driver4():
    if refs.get("ov2_busy"):
        return
    rec = refs["ov2"]
    dlg = rec.get("dlg") or find_dialog()
    if handle_prompt(rec):
        return
    if dlg is None:
        return
    rec["dlg"] = dlg
    refs["ov2_busy"] = True
    try:
        st = rec.get("state", 0)
        if st == 0:
            if dlg._busy:
                return
            info = dlg.session.green_screen_info or {}
            rec["state"] = 1
            rec["restored"] = {
                "ref_frame": int(dlg.session.ref_frame), "spin": int(dlg.frame_spin.value()),
                "reopen_frame_before": rec.get("frame_before"),
                "use_gs": bool(dlg.session.use_green_screen), "bar_visible": bool(dlg.chroma_bar.isVisible()),
                "mode_key": bool(dlg.btn_mode_key.isChecked()), "mode_sep": bool(dlg.btn_mode_sep.isChecked()),
                "force_visible": bool(dlg.btn_force_key.isVisible()), "key": info.get("key"),
                "detected": bool(info.get("detected")), "lbl_chroma": str(dlg.lbl_chroma.text()),
                "lbl_ref": str(dlg.lbl_ref.text()), "table_enabled": bool(dlg.obj_table.isEnabled()),
            }
            dlg.btn_mode_sep.click()       # back to Separate mattes -> banner hides, object tools return, auto-detect runs
            rec["after_sep"] = {
                "use_gs": bool(dlg.session.use_green_screen), "bar_visible": bool(dlg.chroma_bar.isVisible()),
                "force_visible": bool(dlg.btn_force_key.isVisible()),
                "cands": len(dlg.session.candidates or []), "cand_rows": dlg.cand_list.count(),
                "table_enabled": bool(dlg.obj_table.isEnabled()),
                "comb_enabled": bool(dlg.chk_combined.isEnabled()), "sep_enabled": bool(dlg.chk_separate.isEnabled()),
                "comb_checked": bool(dlg.chk_combined.isChecked()), "sep_checked": bool(dlg.chk_separate.isChecked()),
                "keying_note": bool(dlg.lbl_keying.isVisible()),
            }
        elif st == 1:
            rec["state"] = 2
            try:
                timers["driver4"].stop()
            except Exception:
                pass
            dlg.reject()
    except Exception:
        rec["err"] = traceback.format_exc()
        try:
            timers["driver4"].stop()
        except Exception:
            pass
        try:
            dlg.reject()
        except Exception:
            pass
    finally:
        refs["ov2_busy"] = False


def after_override_toggle(g2):
    try:
        rec = refs["ov2"]
        rp = rec.get("restored") or {}
        sep = rec.get("after_sep") or {}
        check("CF11 reopening the manually keyed selection restores keying mode + manual-key banner (no prompt) even though Viewer moved to frame 3",
              rec.get("prompt_seen") == 0 and not rec.get("err") and rec.get("state") == 2
              and rp.get("reopen_frame_before") == 3 and rp.get("ref_frame") == 2 and rp.get("spin") == 2
              and rp.get("use_gs") and rp.get("bar_visible") and rp.get("mode_key") and not rp.get("mode_sep")
              and not rp.get("force_visible") and rp.get("key") is None and not rp.get("detected")
              and "no chroma screen auto-detected" in rp.get("lbl_chroma", "") and "frame 2" in rp.get("lbl_ref", "")
              and not rp.get("table_enabled"),
              "restored=%s prompt=%s err=%s" % (rp, rec.get("prompt_seen"), (rec.get("err") or "")[-160:]))
        check("CF12 switching back to Separate mattes on the non-chroma plate hides the banner, restores object tools/outputs and runs auto-detect",
              (not sep.get("use_gs")) and not sep.get("bar_visible") and sep.get("force_visible")
              and sep.get("cands", 0) >= 1 and sep.get("table_enabled")
              and sep.get("comb_enabled") and sep.get("sep_enabled") and sep.get("comb_checked") and sep.get("sep_checked")
              and not sep.get("keying_note"),
              "after_sep=%s" % sep)
    except Exception:
        log("after_override_toggle EXC\n" + traceback.format_exc())
        check("after_override_toggle exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()
        return
    QtCore.QTimer.singleShot(300, begin_selector_mode)


# ============================================================================================
# phase 4: manual chroma keyer selector on the node (Auto / CorridorKey key screen / Separate mattes)
# ============================================================================================
def set_chroma_keyer(g, label):
    import rotoist_simple
    g["chroma_keyer"].setValue(label)
    rotoist_simple.knob_changed(g, g.knob("chroma_keyer"))


def begin_selector_mode():
    try:
        import rotoist_simple
        r = nuke.nodes.Read()
        r["file"].setValue(TMP + "/plate_nc/nonchroma.####.png")
        r["first"].setValue(1); r["last"].setValue(3)
        gm = rotoist_simple.create(connect_selected=False)
        gm.setName("RotoistKeyerMode", uncollide=True)
        gm.setInput(0, r)
        gm["range_first"].setValue(1); gm["range_last"].setValue(3); gm["ref_frame"].setValue(1)
        gm["cache_dir"].setValue(CACHE + "_mode")
        refs["mode_node"] = gm
        nuke.frame(2)
        refs["mode_frame_before"] = int(nuke.frame())
        set_chroma_keyer(gm, "CorridorKey (key screen)")
        sel = json.loads(str(gm["selection_json"].value() or "{}"))
        pj = json.loads(str(gm["plan_json"].value() or "{}"))
        o = (pj.get("objects") or [{}])[0]
        pl = o.get("pipeline") or {}
        rec = refs["mode"] = {}
        rec["auto_sel"] = {
            "knob": str(gm["chroma_keyer"].value()), "ref_frame": sel.get("reference_frame"),
            "gs": sel.get("green_screen"), "outputs": sel.get("outputs"), "prompt": pl.get("prompt"),
            "refiner": pl.get("refiner"), "summary": str(gm["selection_summary"].value()),
            "sel_file": os.path.isfile(CACHE + "_mode/analysis/selection/selection.json"),
            "plan_file": os.path.isfile(CACHE + "_mode/analysis/plan.json"),
            "status": str(gm["status"].value()),
        }
        # clear the auto-built selection; the selector stays on CorridorKey -> Selector must open directly in keying mode
        rotoist_simple._set_json_knob(gm, "selection_json", None)
        rotoist_simple._set_json_knob(gm, "plan_json", None)
        rotoist_simple._set_json_knob(gm, "preview_items", None)
        rotoist_simple._set_summary(gm, "no objects selected — press Select objects…")
        rec["key_flow"] = {"prompt_seen": 0, "state": 0, "dlg": None, "err": ""}
        refs["mode_busy"] = False
        t = QtCore.QTimer()
        t.setInterval(150)
        t.timeout.connect(driver5)
        timers["driver5"] = t
        t.start()
        rotoist_simple.select_objects(gm)
        try:
            t.stop()
        except Exception:
            pass
        after_selector_key(gm)
    except Exception:
        log("selector_mode EXC\n" + traceback.format_exc())
        check("selector_mode exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def driver5():
    if refs.get("mode_busy"):
        return
    rec = refs["mode"]["key_flow"]
    dlg = rec.get("dlg") or find_dialog()
    if handle_prompt(rec):
        return
    if dlg is None:
        return
    rec["dlg"] = dlg
    refs["mode_busy"] = True
    try:
        st = rec.get("state", 0)
        if st == 0:
            # the startup flow (250 ms) applies the manual keying mode; wait for it (no question expected)
            if dlg._busy:
                return
            if not dlg.session.use_green_screen:
                rec["ticks"] = rec.get("ticks", 0) + 1
                if rec["ticks"] < 10:
                    return
            rec["settled"] = rec.get("settled", 0) + 1
            if rec["settled"] < 2:
                return
            rec["state"] = 1
            info = dlg.session.green_screen_info or {}
            rec["keying"] = {
                "ref_frame": int(dlg.session.ref_frame), "spin": int(dlg.frame_spin.value()),
                "use_gs": bool(dlg.session.use_green_screen), "bar_visible": bool(dlg.chroma_bar.isVisible()),
                "mode_key": bool(dlg.btn_mode_key.isChecked()), "mode_sep": bool(dlg.btn_mode_sep.isChecked()),
                "force_visible": bool(dlg.btn_force_key.isVisible()), "lbl_chroma": str(dlg.lbl_chroma.text()),
                "status": str(dlg.lbl_status1.text()), "cands": len(dlg.session.candidates or []),
                "table_enabled": bool(dlg.obj_table.isEnabled()), "comb_enabled": bool(dlg.chk_combined.isEnabled()),
                "comb_checked": bool(dlg.chk_combined.isChecked()), "sep_checked": bool(dlg.chk_separate.isChecked()),
                "keying_note": bool(dlg.lbl_keying.isVisible()), "next_enabled": bool(dlg.btn_next.isEnabled()),
                "prompt_seen": rec.get("prompt_seen", 0), "detected": bool(info.get("detected")),
            }
            dlg.btn_next.click()
            rec["stack_plan"] = int(dlg.stack.currentIndex())
            rec["plan_text"] = dlg.plan_view.toPlainText()
        elif st == 1:
            rec["state"] = 2
            dlg.btn_save.click()
            try:
                timers["driver5"].stop()
            except Exception:
                pass
    except Exception:
        rec["err"] = traceback.format_exc()
        try:
            timers["driver5"].stop()
        except Exception:
            pass
        try:
            dlg.reject()
        except Exception:
            pass
    finally:
        refs["mode_busy"] = False


def after_selector_key(gm):
    try:
        rec = refs["mode"]
        au = rec.get("auto_sel") or {}
        kf = rec.get("key_flow") or {}
        k = kf.get("keying") or {}
        sel = json.loads(str(gm["selection_json"].value() or "{}"))
        check("CF13 manual selector 'CorridorKey (key screen)': builds keying selection/plan immediately (no Selector) at Viewer frame 2, files written",
              au.get("knob") == "CorridorKey (key screen)" and au.get("ref_frame") == 2
              and (au.get("gs") or {}).get("enabled") is True and (au.get("gs") or {}).get("key") == "auto"
              and (au.get("outputs") or {}) == {"combined": True, "separate": False}
              and au.get("prompt") == "none" and au.get("refiner") == "corridorkey"
              and "green-screen key (blue/green)" in au.get("summary", "")
              and au.get("sel_file") and au.get("plan_file") and "CorridorKey (key screen)" in au.get("status", ""),
              "auto=%s" % au)
        check("CF14 Selector opened with chroma keyer = CorridorKey starts directly in keying mode: no prompt, no auto-detect, Combined locked, CorridorKey no-hint plan, saved key auto",
              kf.get("err") == "" and kf.get("prompt_seen") == 0 and k.get("use_gs") and k.get("bar_visible")
              and k.get("mode_key") and not k.get("mode_sep") and not k.get("force_visible") and k.get("cands") == 0
              and not k.get("table_enabled") and not k.get("comb_enabled") and k.get("comb_checked") and not k.get("sep_checked")
              and k.get("keying_note") and k.get("next_enabled") and "Keying mode" in k.get("status", "")
              and "no chroma screen auto-detected" in k.get("lbl_chroma", "")
              and k.get("ref_frame") == 2 and k.get("spin") == 2 and kf.get("stack_plan") == 1
              and "CorridorKey (no hint)" in kf.get("plan_text", "") and "Combined matte" in kf.get("plan_text", "")
              and "Separate matte per object" not in kf.get("plan_text", "")
              and sel.get("reference_frame") == 2 and (sel.get("green_screen") or {}).get("enabled") is True
              and (sel.get("green_screen") or {}).get("key") == "auto"
              and (sel.get("outputs") or {}) == {"combined": True, "separate": False}
              and "green-screen key (blue/green)" in str(gm["selection_summary"].value()),
              "keying=%s plan_ok=%s sel=%s" % (k, "CorridorKey (no hint)" in kf.get("plan_text", ""), sel.get("green_screen")))
    except Exception:
        log("after_selector_key EXC\n" + traceback.format_exc())
        check("after_selector_key exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()
        return
    QtCore.QTimer.singleShot(300, begin_objects_mode)


def begin_objects_mode():
    try:
        import rotoist_simple
        gm = refs["mode_node"]
        set_chroma_keyer(gm, "Separate mattes")
        rec = refs["mode"]
        rec["objects_cleared"] = {
            "knob": str(gm["chroma_keyer"].value()),
            "sel_empty": not json.loads(str(gm["selection_json"].value() or "{}")),
            "summary": str(gm["selection_summary"].value()), "status": str(gm["status"].value()),
        }
        rec["obj_flow"] = {"prompt_seen": 0, "state": 0, "dlg": None, "err": ""}
        refs["mode_busy"] = False
        t = QtCore.QTimer()
        t.setInterval(150)
        t.timeout.connect(driver6)
        timers["driver6"] = t
        t.start()
        rotoist_simple.select_objects(gm)
        try:
            t.stop()
        except Exception:
            pass
        after_objects_mode(gm)
    except Exception:
        log("objects_mode EXC\n" + traceback.format_exc())
        check("objects_mode exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def driver6():
    if refs.get("mode_busy"):
        return
    rec = refs["mode"]["obj_flow"]
    dlg = rec.get("dlg") or find_dialog()
    if handle_prompt(rec):
        return
    if dlg is None:
        return
    rec["dlg"] = dlg
    refs["mode_busy"] = True
    try:
        if rec.get("state", 0) == 0:
            rec.setdefault("t0", time.time())
            settled_now = (not dlg._busy) and (bool(dlg.session.candidates) or (time.time() - rec["t0"] > 6.0))
            rec["settled"] = rec.get("settled", 0) + 1 if settled_now else 0
            if rec["settled"] < 2 or dlg.stack.currentIndex() != 0:
                return
            rec["state"] = 1
            rec["initial"] = {
                "ref_frame": int(dlg.session.ref_frame), "spin": int(dlg.frame_spin.value()),
                "use_gs": bool(dlg.session.use_green_screen), "cands": len(dlg.session.candidates or []),
                "bar_visible": bool(dlg.chroma_bar.isVisible()), "force_visible": bool(dlg.btn_force_key.isVisible()),
                "table_enabled": bool(dlg.obj_table.isEnabled()), "mode_sep": bool(dlg.btn_mode_sep.isChecked()),
                "mode_key": bool(dlg.btn_mode_key.isChecked()), "prompt_seen": rec.get("prompt_seen", 0),
                "lbl_step": str(dlg.lbl_step1.text()),
            }
            try:
                timers["driver6"].stop()
            except Exception:
                pass
            dlg.reject()
    except Exception:
        rec["err"] = traceback.format_exc()
        try:
            timers["driver6"].stop()
        except Exception:
            pass
        try:
            dlg.reject()
        except Exception:
            pass
    finally:
        refs["mode_busy"] = False


def after_objects_mode(gm):
    try:
        rec = refs["mode"]
        oc = rec.get("objects_cleared") or {}
        of = rec.get("obj_flow") or {}
        ini = of.get("initial") or {}
        check("CF15 selector = Separate mattes clears the keying selection; Selector opens normal object workflow with no prompt/banner",
              oc.get("knob") == "Separate mattes" and oc.get("sel_empty") and "no objects selected" in oc.get("summary", "")
              and "Separate mattes" in oc.get("status", "")
              and of.get("err") == "" and of.get("prompt_seen") == 0 and not ini.get("use_gs")
              and ini.get("cands", 0) >= 1 and ini.get("table_enabled") and not ini.get("bar_visible")
              and ini.get("force_visible") and ini.get("ref_frame") == 2 and ini.get("spin") == 2,
              "cleared=%s initial=%s err=%s" % (oc, ini, (of.get("err") or "")[-160:]))
        set_chroma_keyer(gm, "Auto (detect)")
        check("CF16 selector back to Auto (detect): no selection auto-created, status notes automatic detection",
              str(gm["chroma_keyer"].value()) == "Auto (detect)"
              and not json.loads(str(gm["selection_json"].value() or "{}"))
              and "Auto (detect)" in str(gm["status"].value()),
              "knob=%s status=%s" % (gm["chroma_keyer"].value(), gm["status"].value()))
    except Exception:
        log("after_objects_mode EXC\n" + traceback.format_exc())
        check("after_objects_mode exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()
        return
    QtCore.QTimer.singleShot(300, begin_hint_modes)


# ============================================================================================
# phase 5: CorridorKey + automated hints (chroma hint / subject hint) through the node selector
# ============================================================================================
def begin_hint_modes():
    try:
        import rotoist_simple
        r = nuke.nodes.Read()
        r["file"].setValue(TMP + "/plate/chroma.####.png")
        r["first"].setValue(1); r["last"].setValue(5)
        gh = rotoist_simple.create(connect_selected=False)
        gh.setName("RotoistHintModes", uncollide=True)
        gh.setInput(0, r)
        gh["range_first"].setValue(1); gh["range_last"].setValue(5); gh["ref_frame"].setValue(1)
        gh["cache_dir"].setValue(CACHE + "_hint")
        gh["quality"].setValue("Standard")
        refs["hint_node"] = gh
        nuke.frame(3)
        set_chroma_keyer(gh, "CorridorKey + chroma hint")
        sel = json.loads(str(gh["selection_json"].value() or "{}"))
        pj = json.loads(str(gh["plan_json"].value() or "{}"))
        o = (pj.get("objects") or [{}])[0]
        pl = o.get("pipeline") or {}
        rec = refs["hints"] = {"chroma_sel": {
            "knob": str(gh["chroma_keyer"].value()), "gs": sel.get("green_screen"), "ref": sel.get("reference_frame"),
            "prompt": pl.get("prompt"), "refiner": pl.get("refiner"), "label": o.get("pipeline_label"),
            "summary": str(gh["selection_summary"].value())}}
        rec["chroma_flow"] = {"prompt_seen": 0, "state": 0, "dlg": None, "err": ""}
        refs["mode_busy"] = False
        t = QtCore.QTimer()
        t.setInterval(150)
        t.timeout.connect(driver7)
        timers["driver7"] = t
        t.start()
        rotoist_simple.select_objects(gh)
        try:
            t.stop()
        except Exception:
            pass
        after_chroma_hint_flow(gh)
    except Exception:
        log("hint_modes EXC\n" + traceback.format_exc())
        check("hint_modes exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def driver7():
    if refs.get("mode_busy"):
        return
    rec = refs["hints"]["chroma_flow"]
    dlg = rec.get("dlg") or find_dialog()
    if handle_prompt(rec):
        return
    if dlg is None:
        return
    rec["dlg"] = dlg
    refs["mode_busy"] = True
    try:
        if rec.get("state", 0) == 0:
            if dlg._busy:
                return
            # wait until the startup flow has applied the keying mode / restored the saved keying selection
            if not dlg.session.use_green_screen or "Keying mode" not in str(dlg.lbl_status1.text()):
                rec["ticks"] = rec.get("ticks", 0) + 1
                if rec["ticks"] < 20:
                    return
            rec["settled"] = rec.get("settled", 0) + 1
            if rec["settled"] < 2:
                return
            rec["state"] = 1
            rec["view"] = {
                "ref_frame": int(dlg.session.ref_frame), "spin": int(dlg.frame_spin.value()),
                "use_gs": bool(dlg.session.use_green_screen), "hint_mode": str(dlg.session.hint_mode),
                "bar_visible": bool(dlg.chroma_bar.isVisible()), "mode_key": bool(dlg.btn_mode_key.isChecked()),
                "lbl_chroma": str(dlg.lbl_chroma.text()), "lbl_keying": str(dlg.lbl_keying.text()),
                "lbl_hint_visible": bool(dlg.lbl_hint.isVisible()), "lbl_hint": str(dlg.lbl_hint.text()),
                "btn_pick_visible": bool(dlg.btn_hint_pick.isVisible()), "cands": len(dlg.session.candidates or []),
                "table_enabled": bool(dlg.obj_table.isEnabled()), "comb_checked": bool(dlg.chk_combined.isChecked()),
                "comb_enabled": bool(dlg.chk_combined.isEnabled()), "next_enabled": bool(dlg.btn_next.isEnabled()),
                "prompt_seen": rec.get("prompt_seen", 0), "status": str(dlg.lbl_status1.text()),
            }
            dlg.btn_next.click()
            rec["stack_plan"] = int(dlg.stack.currentIndex())
            rec["plan_text"] = dlg.plan_view.toPlainText()
        elif rec.get("state", 0) == 1:
            rec["state"] = 2
            dlg.btn_save.click()
            try:
                timers["driver7"].stop()
            except Exception:
                pass
    except Exception:
        rec["err"] = traceback.format_exc()
        try:
            timers["driver7"].stop()
        except Exception:
            pass
        try:
            dlg.reject()
        except Exception:
            pass
    finally:
        refs["mode_busy"] = False


def after_chroma_hint_flow(gh):
    try:
        rec = refs["hints"]
        cs = rec.get("chroma_sel") or {}
        cf = rec.get("chroma_flow") or {}
        v = cf.get("view") or {}
        sel = json.loads(str(gh["selection_json"].value() or "{}"))
        check("CF17 chroma keyer = CorridorKey + chroma hint builds keying plan immediately at Viewer frame 3 (prompt autohint, CorridorKey, Combined only, summary blue/green)",
              cs.get("knob") == "CorridorKey + chroma hint" and cs.get("ref") == 3
              and (cs.get("gs") or {}).get("enabled") is True and (cs.get("gs") or {}).get("hint") == "chroma"
              and cs.get("prompt") == "autohint" and cs.get("refiner") == "corridorkey"
              and cs.get("label") == "CorridorKey (auto chroma hint)" and "green-screen key (blue/green)" in cs.get("summary", ""),
              "sel=%s" % cs)
        check("CF18 Selector opened with chroma hint mode: no prompt, keying mode + auto chroma hint UI, plan CorridorKey (auto chroma hint) + Combined only, saved hint chroma",
              cf.get("err") == "" and cf.get("prompt_seen") == 0 and v.get("use_gs") and v.get("hint_mode") == "chroma"
              and v.get("bar_visible") and v.get("mode_key") and "+ chroma hint" in v.get("lbl_chroma", "")
              and "auto chroma hint" in v.get("lbl_keying", "") and v.get("lbl_hint_visible") and "Auto hint" in v.get("lbl_hint", "")
              and not v.get("btn_pick_visible") and v.get("cands") == 0 and not v.get("table_enabled")
              and v.get("comb_checked") and not v.get("comb_enabled") and v.get("next_enabled")
              and "chroma hint" in v.get("status", "").lower() and v.get("ref_frame") == 3 and v.get("spin") == 3
              and cf.get("stack_plan") == 1 and "CorridorKey (auto chroma hint)" in cf.get("plan_text", "")
              and "Combined matte" in cf.get("plan_text", "") and "Separate matte per object" not in cf.get("plan_text", "")
              and (sel.get("green_screen") or {}).get("hint") == "chroma" and (sel.get("outputs") or {}) == {"combined": True, "separate": False}
              and "green-screen key" in str(gh["selection_summary"].value()) and "Combined" in str(gh["selection_summary"].value()),
              "view=%s plan_ok=%s sel=%s summary=%s" % (v, "CorridorKey (auto chroma hint)" in cf.get("plan_text", ""), sel.get("green_screen"), gh["selection_summary"].value()))
    except Exception:
        log("after_chroma_hint_flow EXC\n" + traceback.format_exc())
        check("after_chroma_hint_flow exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()
        return
    QtCore.QTimer.singleShot(300, begin_subject_hint_flow)


def begin_subject_hint_flow():
    try:
        import rotoist_simple
        gh = refs["hint_node"]
        set_chroma_keyer(gh, "CorridorKey + subject hint")
        sel = json.loads(str(gh["selection_json"].value() or "{}"))
        pj = json.loads(str(gh["plan_json"].value() or "{}"))
        o = (pj.get("objects") or [{}])[0]
        pl = o.get("pipeline") or {}
        rec = refs["hints"]
        rec["subject_sel"] = {"gs": sel.get("green_screen"), "ref": sel.get("reference_frame"),
                              "prompt": pl.get("prompt"), "refiner": pl.get("refiner"),
                              "hq": pl.get("hint_quality"), "label": o.get("pipeline_label"), "mask_rel": o.get("mask_rel")}
        rec["subject_flow"] = {"prompt_seen": 0, "state": 0, "dlg": None, "err": ""}
        refs["mode_busy"] = False
        t = QtCore.QTimer()
        t.setInterval(150)
        t.timeout.connect(driver8)
        timers["driver8"] = t
        t.start()
        # GUI Run on an unconfirmed subject hint must route to the Selector hint review instead of baking immediately
        rotoist_simple.run(gh)
        try:
            t.stop()
        except Exception:
            pass
        refs["hints"]["subject_flow"]["gate_status"] = str(gh["status"].value())
        after_subject_hint_flow(gh)
    except Exception:
        log("subject_hint_flow EXC\n" + traceback.format_exc())
        check("subject_hint_flow exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def driver8():
    if refs.get("mode_busy"):
        return
    rec = refs["hints"]["subject_flow"]
    dlg = rec.get("dlg") or find_dialog()
    if handle_prompt(rec):
        return
    if dlg is None:
        return
    rec["dlg"] = dlg
    refs["mode_busy"] = True
    try:
        if rec.get("state", 0) == 0:
            rec.setdefault("t0", time.time())
            if dlg._busy:
                return
            ready = bool(dlg.session.use_green_screen) and (
                dlg.session.hint_object is not None or dlg.session.hint_mode != "subject"
                or (time.time() - rec["t0"]) > 20.0)
            rec["settled"] = rec.get("settled", 0) + 1 if ready else 0
            if rec["settled"] < 2:
                return
            rec["state"] = 1
            ho = dlg.session.hint_object or {}
            info = dlg.session.green_screen_info or {}
            rec["view"] = {
                "use_gs": bool(dlg.session.use_green_screen), "hint_mode": str(dlg.session.hint_mode),
                "has_hint_obj": bool(ho), "hint_label": str(ho.get("label") or ""), "hint_cat": str(ho.get("category") or ""),
                "bar_visible": bool(dlg.chroma_bar.isVisible()), "mode_key": bool(dlg.btn_mode_key.isChecked()),
                "lbl_chroma": str(dlg.lbl_chroma.text()), "lbl_keying": str(dlg.lbl_keying.text()),
                "lbl_hint_visible": bool(dlg.lbl_hint.isVisible()), "lbl_hint": str(dlg.lbl_hint.text()),
                "btn_pick_visible": bool(dlg.btn_hint_pick.isVisible()), "cands": len(dlg.session.candidates or []),
                "table_enabled": bool(dlg.obj_table.isEnabled()), "comb_checked": bool(dlg.chk_combined.isChecked()),
                "comb_enabled": bool(dlg.chk_combined.isEnabled()), "next_enabled": bool(dlg.btn_next.isEnabled()),
                "prompt_seen": rec.get("prompt_seen", 0), "status": str(dlg.lbl_status1.text()),
                "ref_frame": int(dlg.session.ref_frame), "spin": int(dlg.frame_spin.value()), "key": info.get("key"),
                "hint_panel": bool(dlg.hint_frame_box.isVisible()), "hint_frame_count": int(dlg.hint_frame_list.count()),
                "hint_seed_label": str(dlg.lbl_hint_frame.text()),
            }
            dlg.btn_next.click()
            rec["stack_plan"] = int(dlg.stack.currentIndex())
            rec["plan_text"] = dlg.plan_view.toPlainText()
        elif rec.get("state", 0) == 1:
            rec["state"] = 2
            dlg.btn_save.click()
            try:
                timers["driver8"].stop()
            except Exception:
                pass
    except Exception:
        rec["err"] = traceback.format_exc()
        try:
            timers["driver8"].stop()
        except Exception:
            pass
        try:
            dlg.reject()
        except Exception:
            pass
    finally:
        refs["mode_busy"] = False


def after_subject_hint_flow(gh):
    try:
        rec = refs["hints"]
        ss = rec.get("subject_sel") or {}
        sf = rec.get("subject_flow") or {}
        v = sf.get("view") or {}
        sel = json.loads(str(gh["selection_json"].value() or "{}"))
        ho = sel.get("hint_object") or {}
        hmask = CACHE + "_hint/analysis/selection/hint_subject.png"
        check("CF19 chroma keyer = CorridorKey + subject hint builds keying plan immediately at Viewer frame 3 (prompt fg_hint per-frame foreground, CorridorKey keying hint_quality 0.60, no ViTMatte object matte)",
              (ss.get("gs") or {}).get("hint") == "subject" and ss.get("ref") == 3 and ss.get("prompt") == "fg_hint"
              and ss.get("refiner") == "corridorkey" and abs(float(ss.get("hq", 0.0)) - 0.60) < 1e-6
              and ss.get("label") == "CorridorKey (auto subject hint)"
              and str(ss.get("mask_rel") or "").endswith("hint_subject.png"),
              "sel=%s" % ss)
        check("CF20 Selector opened with subject hint mode: builds rough full-foreground hint (no prompt), UI shows foreground hint + re-detect button, plan CorridorKey keying, saves hint_subject.png",
              sf.get("err") == "" and sf.get("prompt_seen") == 0 and v.get("use_gs") and v.get("hint_mode") == "subject"
              and v.get("has_hint_obj") and v.get("hint_label") == "foreground" and v.get("bar_visible") and v.get("mode_key")
              and "+ subject hint" in v.get("lbl_chroma", "") and "auto subject hint" in v.get("lbl_keying", "")
              and v.get("lbl_hint_visible") and "Auto hint subject" in v.get("lbl_hint", "")
              and v.get("hint_label") in v.get("lbl_hint", "") and v.get("btn_pick_visible")
              and not v.get("table_enabled") and v.get("comb_checked") and not v.get("comb_enabled") and v.get("next_enabled")
              and v.get("ref_frame") == 3 and v.get("spin") == 3
              and sf.get("stack_plan") == 1 and "CorridorKey (auto subject hint)" in sf.get("plan_text", "")
              and "Combined matte" in sf.get("plan_text", "") and "Separate matte per object" not in sf.get("plan_text", "")
              and (sel.get("green_screen") or {}).get("hint") == "subject" and str(ho.get("mask_rel")) == "analysis/selection/hint_subject.png"
              and ho.get("source") == "foreground_hint" and ho.get("category") == "foreground"
              and os.path.isfile(hmask) and (sel.get("outputs") or {}) == {"combined": True, "separate": False}
              and v.get("hint_panel") and v.get("hint_frame_count", 0) >= 1 and "Seed frame: 3" in v.get("hint_seed_label", "")
              and "foreground covers" in v.get("hint_seed_label", "")
              and ho.get("confirmed") is True and int(ho.get("frame", -1)) == 3
              and "selection saved" in str(sf.get("gate_status", ""))
              and "green-screen key" in str(gh["selection_summary"].value()) and "Combined" in str(gh["selection_summary"].value()),
              "view=%s hint_obj=%s mask=%s summary=%s" % (v, ho, os.path.isfile(hmask), gh["selection_summary"].value()))
    except Exception:
        log("after_subject_hint_flow EXC\n" + traceback.format_exc())
        check("after_subject_hint_flow exception", False, traceback.format_exc().splitlines()[-1][:160])
    QtCore.QTimer.singleShot(300, begin_hintbar_flow)


# ============================================================================================
# phase 6: Selector keying-bar hint buttons (Auto detect -> Key the screen -> No/Chroma/Subject hint)
# ============================================================================================
def begin_hintbar_flow():
    try:
        import rotoist_simple
        r = nuke.nodes.Read()
        r["file"].setValue(TMP + "/plate/chroma.####.png")
        r["first"].setValue(1); r["last"].setValue(5)
        gb = rotoist_simple.create(connect_selected=False)
        gb.setName("RotoistHintBar", uncollide=True)
        gb.setInput(0, r)
        gb["range_first"].setValue(1); gb["range_last"].setValue(5); gb["ref_frame"].setValue(1)
        gb["cache_dir"].setValue(CACHE + "_hintbar")
        refs["hb_node"] = gb
        nuke.frame(3)
        refs["hb"] = {"prompt_seen": 0, "state": 0, "dlg": None, "err": "", "ticks": 0}
        refs["hb_busy"] = False
        t = QtCore.QTimer()
        t.setInterval(150)
        t.timeout.connect(driver9)
        timers["driver9"] = t
        t.start()
        rotoist_simple.select_objects(gb)
        try:
            t.stop()
        except Exception:
            pass
        after_hintbar_save(gb)
    except Exception:
        log("hintbar_flow EXC\n" + traceback.format_exc())
        check("hintbar_flow exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def hintbar_state(dlg):
    return {
        "use_gs": bool(dlg.session.use_green_screen), "hint_mode": str(dlg.session.hint_mode),
        "mode_key": bool(dlg.btn_mode_key.isChecked()), "mode_sep": bool(dlg.btn_mode_sep.isChecked()),
        "bar_visible": bool(dlg.chroma_bar.isVisible()),
        "hint_none": bool(dlg.btn_hint_none.isChecked()), "hint_chroma": bool(dlg.btn_hint_chroma.isChecked()),
        "hint_subject": bool(dlg.btn_hint_subject.isChecked()),
        "hint_btns_visible": bool(dlg.btn_hint_none.isVisible() and dlg.btn_hint_chroma.isVisible() and dlg.btn_hint_subject.isVisible()),
        "lbl_chroma": str(dlg.lbl_chroma.text()), "lbl_keying": str(dlg.lbl_keying.text()),
        "lbl_hint_visible": bool(dlg.lbl_hint.isVisible()), "lbl_hint": str(dlg.lbl_hint.text()),
        "pick_visible": bool(dlg.btn_hint_pick.isVisible()), "cands": len(dlg.session.candidates or []),
        "has_hint_obj": bool(dlg.session.hint_object), "table_enabled": bool(dlg.obj_table.isEnabled()),
        "comb_checked": bool(dlg.chk_combined.isChecked()), "comb_enabled": bool(dlg.chk_combined.isEnabled()),
        "sep_checked": bool(dlg.chk_separate.isChecked()), "next_enabled": bool(dlg.btn_next.isEnabled()),
        "status": str(dlg.lbl_status1.text()),
    }


def driver9():
    if refs.get("hb_busy"):
        return
    rec = refs["hb"]
    dlg = rec.get("dlg") or find_dialog()
    if handle_prompt(rec):
        return
    if dlg is None:
        return
    rec["dlg"] = dlg
    refs["hb_busy"] = True
    try:
        st = rec.get("state", 0)
        if st == 0:
            rec["ticks"] = rec.get("ticks", 0) + 1
            if dlg._busy:
                return
            if not (rec.get("prompt_seen") and dlg.session.use_green_screen):
                if rec["ticks"] < 30:
                    return
            rec["settled"] = rec.get("settled", 0) + 1
            if rec["settled"] < 2:
                return
            rec["state"] = 1
            rec["initial"] = hintbar_state(dlg)
            # switch to Separate mattes -> hint buttons visible but unchecked
            dlg.btn_mode_sep.click()
            rec["separate"] = hintbar_state(dlg)
            # clicking Chroma hint from Separate mattes enters keying with chroma hint in one click
            dlg.btn_hint_chroma.click()
            rec["sep_to_chroma"] = hintbar_state(dlg)
            dlg.btn_next.click()
            rec["stack_chroma"] = int(dlg.stack.currentIndex())
            rec["plan_chroma"] = dlg.plan_view.toPlainText()
            dlg.btn_back.click()
        elif st == 1:
            rec["state"] = 2
            dlg.btn_hint_subject.click()      # runs SAM auto-detect synchronously
            rec["subject"] = hintbar_state(dlg)
            ho = dlg.session.hint_object or {}
            rec["subject"]["hint_label"] = str(ho.get("label") or "")
            rec["subject"]["hint_cat"] = str(ho.get("category") or "")
            dlg.btn_next.click()
            rec["stack_subject"] = int(dlg.stack.currentIndex())
            rec["plan_subject"] = dlg.plan_view.toPlainText()
            dlg.btn_back.click()
        elif st == 2:
            rec["state"] = 3
            dlg.btn_hint_none.click()
            rec["none"] = hintbar_state(dlg)
            dlg.btn_next.click()
            rec["stack_none"] = int(dlg.stack.currentIndex())
            rec["plan_none"] = dlg.plan_view.toPlainText()
            dlg.btn_back.click()
        elif st == 3:
            rec["state"] = 4
            dlg.btn_hint_chroma.click()
            rec["final_chroma"] = hintbar_state(dlg)
            dlg.btn_next.click()
            rec["stack_final"] = int(dlg.stack.currentIndex())
            rec["plan_final"] = dlg.plan_view.toPlainText()
            dlg.btn_save.click()
            try:
                timers["driver9"].stop()
            except Exception:
                pass
    except Exception:
        rec["err"] = traceback.format_exc()
        try:
            timers["driver9"].stop()
        except Exception:
            pass
        try:
            dlg.reject()
        except Exception:
            pass
    finally:
        refs["hb_busy"] = False


def after_hintbar_save(gb):
    try:
        rec = refs["hb"]
        ini = rec.get("initial") or {}
        sep = rec.get("separate") or {}
        s2c = rec.get("sep_to_chroma") or {}
        sub = rec.get("subject") or {}
        non = rec.get("none") or {}
        fin = rec.get("final_chroma") or {}
        sel = json.loads(str(gb["selection_json"].value() or "{}"))
        pj = json.loads(str(gb["plan_json"].value() or "{}"))
        o = (pj.get("objects") or [{}])[0]
        pl = o.get("pipeline") or {}
        check("CF21 auto-detected chroma key: after Key the screen the keying bar shows No hint / Chroma hint / Subject hint and starts with No hint checked",
              rec.get("err") == "" and rec.get("prompt_seen") == 1 and ini.get("use_gs") and ini.get("mode_key")
              and ini.get("bar_visible") and ini.get("hint_btns_visible") and ini.get("hint_mode") == "none"
              and ini.get("hint_none") and not ini.get("hint_chroma") and not ini.get("hint_subject"),
              "initial=%s err=%s" % (ini, (rec.get("err") or "")[-160:]))
        check("CF22 Separate mattes unchecks hint buttons; clicking Chroma hint enters keying + chroma hint (UI, plan, labels) in one click",
              (not sep.get("use_gs")) and sep.get("bar_visible") and sep.get("hint_btns_visible")
              and not sep.get("hint_none") and not sep.get("hint_chroma") and not sep.get("hint_subject")
              and s2c.get("use_gs") and s2c.get("mode_key") and s2c.get("hint_mode") == "chroma"
              and s2c.get("hint_chroma") and not s2c.get("hint_none") and not s2c.get("hint_subject")
              and "+ chroma hint" in s2c.get("lbl_chroma", "") and "auto chroma hint" in s2c.get("lbl_keying", "")
              and s2c.get("lbl_hint_visible") and "Auto hint" in s2c.get("lbl_hint", "") and not s2c.get("pick_visible")
              and not s2c.get("table_enabled") and s2c.get("comb_checked") and not s2c.get("comb_enabled")
              and rec.get("stack_chroma") == 1 and "CorridorKey (auto chroma hint)" in rec.get("plan_chroma", "")
              and "Combined matte" in rec.get("plan_chroma", "") and "Separate matte per object" not in rec.get("plan_chroma", ""),
              "sep=%s s2c=%s plan_ok=%s" % (sep, s2c, "CorridorKey (auto chroma hint)" in rec.get("plan_chroma", "")))
        check("CF23 clicking Subject hint switches live to rough full-foreground hint (foreground label, re-detect button, CorridorKey keying plan)",
              sub.get("use_gs") and sub.get("mode_key") and sub.get("hint_mode") == "subject" and sub.get("hint_subject")
              and not sub.get("hint_none") and not sub.get("hint_chroma") and sub.get("has_hint_obj")
              and sub.get("hint_label") == "foreground" and "+ subject hint" in sub.get("lbl_chroma", "")
              and "auto subject hint" in sub.get("lbl_keying", "") and sub.get("lbl_hint_visible")
              and "Auto hint subject" in sub.get("lbl_hint", "") and sub.get("hint_label") in sub.get("lbl_hint", "")
              and sub.get("pick_visible") and rec.get("stack_subject") == 1
              and "CorridorKey (auto subject hint)" in rec.get("plan_subject", "")
              and "Combined matte" in rec.get("plan_subject", ""),
              "subject=%s plan_ok=%s" % (sub, "CorridorKey (auto subject hint)" in rec.get("plan_subject", "")))
        check("CF24 clicking No hint switches back to plain CorridorKey keying (no hint labels/pick button, plan no-hint)",
              non.get("use_gs") and non.get("mode_key") and non.get("hint_mode") == "none" and non.get("hint_none")
              and not non.get("hint_chroma") and not non.get("hint_subject") and "+ chroma hint" not in non.get("lbl_chroma", "")
              and "+ subject hint" not in non.get("lbl_chroma", "") and not non.get("lbl_hint_visible")
              and not non.get("pick_visible") and "auto chroma hint" not in non.get("lbl_keying", "")
              and "auto subject hint" not in non.get("lbl_keying", "") and rec.get("stack_none") == 1
              and "CorridorKey (no hint)" in rec.get("plan_none", "")
              and "Combined matte" in rec.get("plan_none", ""),
              "none=%s plan_ok=%s" % (non, "CorridorKey (no hint)" in rec.get("plan_none", "")))
        check("CF25 saving Chroma hint chosen in the Selector (node was Auto) stores hint chroma + synced node preset and auto-chroma plan",
              fin.get("use_gs") and fin.get("hint_mode") == "chroma" and fin.get("hint_chroma")
              and rec.get("stack_final") == 1 and "CorridorKey (auto chroma hint)" in rec.get("plan_final", "")
              and "Combined matte" in rec.get("plan_final", "")
              and sel.get("reference_frame") == 3 and (sel.get("green_screen") or {}).get("enabled") is True
              and (sel.get("green_screen") or {}).get("hint") == "chroma" and "hint_object" not in sel
              and pl.get("prompt") == "autohint" and pl.get("refiner") == "corridorkey"
              and abs(float(pl.get("hint_quality", 0.0)) - 0.60) < 1e-6
              and str(gb["chroma_keyer"].value()) == "CorridorKey + chroma hint"
              and "green-screen key" in str(gb["selection_summary"].value()),
              "fin=%s sel=%s knob=%s pl=%s" % (fin, sel.get("green_screen"), gb["chroma_keyer"].value(), pl))
    except Exception:
        log("after_hintbar_save EXC\n" + traceback.format_exc())
        check("after_hintbar_save exception", False, traceback.format_exc().splitlines()[-7:][:1])
        finish()
        return
    QtCore.QTimer.singleShot(300, begin_hintbar_reopen)


def begin_hintbar_reopen():
    try:
        import rotoist_simple
        gb = refs["hb_node"]
        refs["hb2"] = {"prompt_seen": 0, "state": 0, "dlg": None, "err": ""}
        refs["hb2_busy"] = False
        t = QtCore.QTimer()
        t.setInterval(120)
        t.timeout.connect(driver10)
        timers["driver10"] = t
        t.start()
        rotoist_simple.select_objects(gb)      # reopened in synced manual chroma-hint preset: no prompt
        try:
            t.stop()
        except Exception:
            pass
        after_hintbar_reopen(gb)
    except Exception:
        log("hintbar_reopen EXC\n" + traceback.format_exc())
        check("hintbar_reopen exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


def driver10():
    if refs.get("hb2_busy"):
        return
    rec = refs["hb2"]
    dlg = rec.get("dlg") or find_dialog()
    if handle_prompt(rec):
        return
    if dlg is None:
        return
    rec["dlg"] = dlg
    refs["hb2_busy"] = True
    try:
        if rec.get("state", 0) == 0:
            if dlg._busy:
                return
            rec["settled"] = rec.get("settled", 0) + 1
            if rec["settled"] < 2:
                return
            rec["state"] = 1
            rec["view"] = hintbar_state(dlg)
            try:
                timers["driver10"].stop()
            except Exception:
                pass
            dlg.reject()
    except Exception:
        rec["err"] = traceback.format_exc()
        try:
            timers["driver10"].stop()
        except Exception:
            pass
        try:
            dlg.reject()
        except Exception:
            pass
    finally:
        refs["hb2_busy"] = False


def after_hintbar_reopen(gb):
    try:
        rec = refs["hb2"]
        v = rec.get("view") or {}
        check("CF26 reopening the saved selection in the synced CorridorKey + chroma hint preset: no prompt, Chroma hint button checked",
              rec.get("err") == "" and rec.get("prompt_seen") == 0 and v.get("use_gs") and v.get("hint_mode") == "chroma"
              and v.get("mode_key") and v.get("hint_chroma") and not v.get("hint_none") and not v.get("hint_subject")
              and v.get("bar_visible") and v.get("hint_btns_visible") and "+ chroma hint" in v.get("lbl_chroma", "")
              and "auto chroma hint" in v.get("lbl_keying", "") and v.get("lbl_hint_visible")
              and not v.get("pick_visible") and not v.get("table_enabled") and v.get("next_enabled"),
              "view=%s prompt=%s err=%s" % (v, rec.get("prompt_seen"), (rec.get("err") or "")[-160:]))
    except Exception:
        log("after_hintbar_reopen EXC\n" + traceback.format_exc())
        check("after_hintbar_reopen exception", False, traceback.format_exc().splitlines()[-1][:160])
    finish()


def start():
    try:
        import rotoist_simple
        log("GUI chroma/frame test start %s GUI=%s" % (nuke.NUKE_VERSION_STRING, nuke.GUI))
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(CACHE, exist_ok=True)
        make_frames()
        r = nuke.nodes.Read()
        r["file"].setValue(TMP + "/plate/chroma.####.png")
        r["first"].setValue(1); r["last"].setValue(5)
        g = rotoist_simple.create(connect_selected=False)
        g.setName("RotoistChroma", uncollide=True)
        g.setInput(0, r)
        g["range_first"].setValue(1); g["range_last"].setValue(5); g["ref_frame"].setValue(1)
        g["cache_dir"].setValue(CACHE)
        refs["node"] = g
        try:
            nuke.frame(3)
        except Exception:
            pass
        refs["frame_before"] = int(nuke.frame())
        refs["flow"] = {"prompt_seen": 0, "state": 0, "dlg": None}
        refs["busy"] = False
        t = QtCore.QTimer()
        t.setInterval(150)
        t.timeout.connect(driver1)
        timers["driver1"] = t
        t.start()
        rotoist_simple.select_objects(g)       # blocks in the modal Selector dialog
        try:
            t.stop()
        except Exception:
            pass
        log("select_objects returned state=%s prompts=%s err=%s" % (refs["flow"].get("state"), refs["flow"].get("prompt_seen"), (refs["flow"].get("err") or "")[-240:]))
        if refs["flow"].get("state") != 5 or refs["flow"].get("err"):
            check("CF0 selector flow completed", False, "state=%s err=%s" % (refs["flow"].get("state"), (refs["flow"].get("err") or "")[-240:]))
            finish()
        QtCore.QTimer.singleShot(400, begin_reopen)
    except Exception:
        log("start EXC\n" + traceback.format_exc())
        check("start exception", False, traceback.format_exc().splitlines()[-1][:160])
        finish()


QtCore.QTimer.singleShot(5000, start)
