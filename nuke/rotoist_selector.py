"""Rotoist Selector: backend session (headless-testable) + PySide6 window for the simple Rotoist node.

Step 1 Selection: auto-detect proposals or click/box on the reference frame; object list with labels/categories;
                  matte needs: Combined, Separate per object (or both); optional green-screen key mode.
Step 2 Quality & Plan: Rough / Standard / Best -> rotoist_plan.plan() shows the auto-chosen refiners; Save / Start Bake.
The backend (SelectionSession) does not import Nuke or PySide6; the Qt window is created only in open_dialog().
"""
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time

try:
    import rotoist_plan
except Exception:  # when imported outside the loader folder in tests
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import rotoist_plan

MAX_OBJECTS = 16
PALETTE = [
    (255, 88, 88), (88, 200, 130), (88, 150, 255), (255, 200, 70),
    (205, 110, 255), (70, 220, 220), (255, 145, 60), (160, 220, 80),
    (255, 110, 180), (120, 200, 200), (240, 240, 100), (150, 140, 255),
    (255, 130, 130), (100, 230, 170), (130, 190, 255), (255, 220, 130),
]
CATEGORY_CHOICES = ["auto", "character", "animal", "ball", "vehicle", "plant", "food", "furniture", "instrument", "object"]
QUALITY_CHOICES = [("Rough", "draft"), ("Standard", "standard"), ("Best", "hero")]


def suggest_hint_frames(cache, first, last, ref_frame, max_n=5):
    """Cheap candidate-frame shortlist for the subject-hint review (no model calls).

    Uses the cached keying-range scan coverage when present (high visible-screen coverage usually means a more
    complete, better separated subject), with a fallback spread across the node range including the current frame.
    """
    first, last, ref_frame = int(first), int(last), int(ref_frame)
    max_n = max(1, int(max_n or 5))
    cache = str(cache or "").replace("\\", "/").rstrip("/")
    scan = None
    span_first, span_last = first, last
    for path in (cache + "/analysis/keying_range.json", cache + "/run_state.json"):
        if not cache or not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            k = (d.get("keying") or d) if path.endswith("run_state.json") else d
            sc = k.get("scan") if isinstance(k, dict) else None
            if isinstance(sc, dict) and (sc.get("frames") or []):
                if path.endswith("run_state.json"):
                    if int(k.get("node_first", first)) != first or int(k.get("node_last", last)) != last:
                        continue
                else:
                    if int(d.get("node_first", first)) != first or int(d.get("node_last", last)) != last:
                        continue
                scan = sc
                span_first = int(k.get("first", first))
                span_last = int(k.get("last", last))
                break
        except Exception:
            continue
    out = []
    if scan:
        fr = {int(x.get("frame")): x for x in (scan.get("frames") or []) if x.get("frame") is not None}
        mid = 0.5 * (span_first + span_last)
        scored = []
        for f in range(span_first, span_last + 1):
            x = fr.get(f) or {}
            cov = float(x.get("coverage") or x.get("candidate_coverage") or 0.0)
            if not x.get("detected") and cov <= 0.0:
                continue
            # prefer high screen coverage, near the middle of the keyed span, slightly prefer exact middle
            sc = cov + 0.015 * max(0.0, 1.0 - abs(f - mid) / max(1.0, 0.5 * (span_last - span_first)))
            scored.append((sc, f, cov, bool(x.get("detected"))))
        scored.sort(key=lambda t: (-t[0], t[1]))
        min_gap = max(1, (span_last - span_first) // max(8, max_n * 2))
        picked = []
        for sc, f, cov, det in scored:
            if any(abs(f - pf) < min_gap for _ps, pf, _pc, _pd in picked):
                continue
            picked.append((sc, f, cov, det))
            if len(picked) >= max_n - 1:
                break
        # always keep the artist's current frame visible for comparison
        if span_first <= ref_frame <= span_last and all(pf != ref_frame for _ps, pf, _pc, _pd in picked):
            x = fr.get(ref_frame) or {}
            picked.append((0.0, ref_frame, float(x.get("coverage") or 0.0), bool(x.get("detected"))))
        for sc, f, cov, det in picked[:max_n]:
            out.append({"frame": int(f), "coverage": round(cov, 4), "score": round(sc, 4),
                        "reason": ("screen visible %.0f%%" % (cov * 100.0)) if cov > 0 else "sampled frame",
                        "recommended": not out})
    if not out:
        n = min(max_n, max(1, last - first + 1))
        frames = sorted(set([ref_frame] + [int(round(first + i * (last - first) / max(1, n - 1))) for i in range(n)]))
        frames = [max(first, min(last, f)) for f in frames][:max_n]
        for i, f in enumerate(frames):
            out.append({"frame": int(f), "coverage": 0.0, "score": 0.0,
                        "reason": "current frame" if f == ref_frame else "sampled frame", "recommended": i == 0})
    return out


def is_foreground_hint(ho):
    src = str((ho or {}).get("source") or "").strip().lower()
    if not (src.startswith("foreground") or str((ho or {}).get("label") or "").strip().lower() == "foreground"):
        return False
    # v2 foreground hint = chroma base + object-verified reflection-protection mask; legacy v1 seeds are invalidated
    try:
        return int((ho or {}).get("protection_version", 0) or 0) >= 2
    except Exception:
        return False


def hint_warnings(ho, hint_frame=None, first=None, last=None, keying_range=None):
    """Human-readable risk flags for a subject/foreground hint seed mask (shown before the expensive bake)."""
    if not ho:
        return ["No subject hint mask selected."]
    m = ho.get("metrics") or {}
    warns = []
    try:
        area = float(m.get("area_frac") or 0.0)
        if is_foreground_hint(ho):
            # Full-foreground hint for keying: large area / border contact are normal; warn about degenerate masks.
            if 0.0 < area < 0.03:
                warns.append("Foreground hint covers only %.1f%% of the frame - almost nothing is marked as foreground to keep." % (area * 100.0))
            elif area > 0.985:
                warns.append("Foreground hint covers %.1f%% of the frame - no blue/green screen area is left to remove." % (area * 100.0))
            sf = m.get("screen_frac")
            try:
                sf = float(sf) if sf is not None else (1.0 - area)
            except Exception:
                sf = 1.0 - area
            if sf <= 0.0 and area > 0.97:
                warns.append("Screen detector found no background area in this foreground hint.")
        else:
            if 0.0 < area < 0.015:
                warns.append("Hint mask covers only %.1f%% of the frame - may be a partial/head/hand fragment." % (area * 100.0))
            elif area > 0.60:
                warns.append("Hint mask covers %.0f%% of the frame - may include background/whole frame." % (area * 100.0))
            bt = float(m.get("border_touch") or 0.0)
            if bt > 0.22:
                warns.append("Hint mask touches the frame border heavily (%.0f%%) - subject may be cropped." % (bt * 100.0))
            conf = float(ho.get("confidence") or 0.0)
            if conf < 0.35 and str(ho.get("source") or "") != "manual_hint":
                warns.append("Low subject classification confidence (%.0f%%)." % (conf * 100.0))
            det = str(ho.get("detected_label") or "").lower()
            if det in ("ski mask", "mask", "hat", "cap", "bonnet", "shower cap", "hand", "finger"):
                warns.append("Detected label is '%s' - the hint may only cover a head/hand part, not the whole subject." % det)
    except Exception:
        pass
    try:
        hf = int(hint_frame if hint_frame is not None else ho.get("frame", -1))
        if keying_range and hf >= 0:
            kf, kl = int(keying_range.get("first", first)), int(keying_range.get("last", last))
            if hf < kf or hf > kl:
                warns.append("Hint seed frame %d is outside the detected keying span %d-%d." % (hf, kf, kl))
        elif first is not None and last is not None and hf >= 0 and (hf < int(first) or hf > int(last)):
            warns.append("Hint seed frame %d is outside the node range %d-%d." % (hf, int(first), int(last)))
    except Exception:
        pass
    return warns


def mask_overlay(mask_path, color, alpha_fill=105, alpha_rim=215, max_dim=2048):
    """Colored RGBA overlay for a grayscale mask, transparent outside the mask (Qt-only, no numpy).

    The mask is downscaled to max_dim before tinting so 4K/6K plates don't allocate full-resolution RGBA
    overlays. Grayscale -> alpha uses QImage.setAlphaChannel: drawing an Alpha8 image with DestinationIn
    does NOT work in Qt 6 (it leaves the whole image tinted = the "everything selected" full-frame bug).
    """
    from PySide6 import QtCore, QtGui
    Qt = QtCore.Qt
    img = QtGui.QImage(mask_path)
    if img.isNull():
        return None
    m = img.convertToFormat(QtGui.QImage.Format_Grayscale8)
    w, h = m.width(), m.height()
    if max(w, h) > int(max_dim):
        scale = float(max_dim) / float(max(w, h))
        sw, sh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
        m = m.scaled(sw, sh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        w, h = sw, sh
    tint = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32)
    tint.fill(QtGui.QColor(int(color[0]), int(color[1]), int(color[2]), 255))
    tint.setAlphaChannel(m)          # alpha = mask gray (0 transparent .. 255 opaque); result is premultiplied
    # bright 2px rim: union of shifted copies (dilate), then cut out the original interior
    rim = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32_Premultiplied)
    rim.fill(Qt.transparent)
    rp = QtGui.QPainter(rim)
    for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2), (2, 2), (-2, 2), (2, -2), (-2, -2)):
        rp.drawImage(dx, dy, tint)
    rp.setCompositionMode(QtGui.QPainter.CompositionMode_DestinationOut)
    rp.drawImage(0, 0, tint)
    rp.end()
    out = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    p = QtGui.QPainter(out)
    p.setOpacity(alpha_fill / 255.0)
    p.drawImage(0, 0, tint)
    p.setOpacity(alpha_rim / 255.0)
    p.drawImage(0, 0, rim)
    p.end()
    return out


class HelperError(RuntimeError):
    pass


class AnalysisClient:
    """Persistent JSON-lines client for engine/rotoist_analysis.py."""

    def __init__(self, python_exe, helper_script, log_path="", env=None):
        self.python_exe = python_exe
        self.helper_script = helper_script
        self.log_path = log_path
        self._env = env
        self.proc = None
        self._q = queue.Queue()
        self._stderr_f = None

    def start(self):
        if self.proc is not None:
            return
        env = dict(self._env or os.environ)
        for var in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE"):
            env.pop(var, None)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONNOUSERSITE"] = "1"
        env["ORT_LOG_SEVERITY_LEVEL"] = "3"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if self.log_path:
            os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
            self._stderr_f = open(self.log_path, "ab", buffering=0)
            err = self._stderr_f
        else:
            err = subprocess.DEVNULL
        self.proc = subprocess.Popen(
            [self.python_exe, "-u", self.helper_script],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            cwd=os.path.dirname(self.helper_script), env=env, creationflags=flags,
        )
        t = threading.Thread(target=self._reader, daemon=True)
        t.start()

    def _reader(self):
        try:
            for line in self.proc.stdout:
                s = line.strip()
                if s:
                    self._q.put(s)
        except Exception:
            pass
        finally:
            self._q.put(None)

    def call(self, req, timeout=240.0):
        if self.proc is None or self.proc.poll() is not None:
            raise HelperError("analysis helper is not running")
        try:
            self.proc.stdin.write(json.dumps(req) + "\n")
            self.proc.stdin.flush()
        except Exception as exc:
            raise HelperError("cannot write to analysis helper: %s" % exc)
        try:
            line = self._q.get(timeout=timeout)
        except queue.Empty:
            raise HelperError("analysis helper timed out after %.0f s (%s)" % (timeout, req.get("cmd")))
        if line is None:
            raise HelperError("analysis helper exited unexpectedly")
        try:
            resp = json.loads(line)
        except Exception as exc:
            raise HelperError("bad helper response: %s" % exc)
        if not resp.get("ok"):
            raise HelperError(resp.get("error") or "analysis helper error")
        return resp

    def close(self):
        proc = self.proc
        if proc is None:
            return
        try:
            if proc.poll() is None:
                try:
                    proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                    proc.stdin.flush()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=3)
                except Exception:
                    proc.kill()
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass
            self.proc = None
            if self._stderr_f:
                try:
                    self._stderr_f.close()
                except Exception:
                    pass
                self._stderr_f = None


def helper_env(python_exe, nuke_dir="", extra_paths=None):
    """Environment for the analysis helper: CUDA runtime DLL dirs (Nuke + refenv torch/lib) first on PATH."""
    env = dict(os.environ)
    for var in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE"):
        env.pop(var, None)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONNOUSERSITE"] = "1"
    env["ORT_LOG_SEVERITY_LEVEL"] = "3"
    paths = []
    if nuke_dir and os.path.isdir(nuke_dir):
        paths.append(nuke_dir)
    torch_lib = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(python_exe))), "Lib", "site-packages", "torch", "lib")
    if os.path.isdir(torch_lib):
        paths.append(torch_lib)
    for p in (extra_paths or []):
        if p and os.path.isdir(p):
            paths.append(p)
    env["PATH"] = os.pathsep.join(paths + [env.get("PATH", "")])
    return env


def _safe_label(label):
    s = re.sub(r"[^a-z0-9]+", "_", str(label or "").lower()).strip("_")
    return (s[:20].strip("_") or "object")


class SelectionSession:
    """Backend for the selector wizard (no Nuke / Qt imports)."""

    def __init__(self, cache, analysis_dir, image_path, models_dir, python_exe, helper_script,
                 ref_frame=0, first=0, last=0, frame_count=1, ck_available=False, existing_selection=None,
                 log_path="", nuke_dir="", render_reference=None, render_hint_reference=None):
        self.cache = cache.replace("\\", "/").rstrip("/")
        self.analysis_dir = analysis_dir.replace("\\", "/").rstrip("/")
        self.auto_dir = self.analysis_dir + "/auto"
        self.selection_dir = self.analysis_dir + "/selection"
        self.image_path = image_path.replace("\\", "/")
        self.models_dir = models_dir.replace("\\", "/").rstrip("/")
        self.python_exe = python_exe
        self.helper_script = helper_script
        self.ref_frame = int(ref_frame)
        self.first = int(first)
        self.last = int(last)
        self.frame_count = int(frame_count)
        self.ck_available = bool(ck_available)
        self.log_path = log_path
        self.nuke_dir = nuke_dir
        self.render_reference = render_reference
        # Separate renderer for subject-hint seed frames so a candidate frame never overwrites the
        # main reference PNG (and each frame gets its own image path, so the preview actually updates).
        self.render_hint_reference = render_hint_reference
        self.client = AnalysisClient(python_exe, helper_script, log_path=log_path,
                                     env=helper_env(python_exe, nuke_dir=nuke_dir))
        self.candidates = []
        self.objects = []
        self.next_id = 1
        self.combined = True
        self.separate = True
        self.use_green_screen = False
        self.hint_mode = "none"          # "none" | "chroma" | "subject" (CorridorKey auto hint in keying mode)
        self.hint_object = None          # subject hint seed record (hint_mode == "subject")
        self.hint_cand_index = 0
        self.hint_frame = int(ref_frame)
        self.hint_confirmed = False
        self.hint_warnings = []
        self.hint_frame_suggestions = []
        self.hint_preview_path = ""      # rendered PNG for a candidate hint frame (may differ from reference frame)
        self._helper_frame = int(ref_frame)
        self._main_image_path = self.image_path
        self.green_screen_info = {"green_screen": False, "key": None}
        self.init_result = {}
        self.started = False
        self.helper_version = ""
        os.makedirs(self.auto_dir, exist_ok=True)
        os.makedirs(self.selection_dir, exist_ok=True)
        if existing_selection:
            self._load_existing(existing_selection)

    # ---------------------------------------------------------------- helper lifecycle
    def start(self):
        if self.started:
            return self.init_result
        self.client.start()
        resp = self.client.call({"cmd": "init", "image": self.image_path, "models_dir": self.models_dir,
                                 "out_dir": self.auto_dir, "use_cuda": True}, timeout=300.0)
        self.init_result = resp
        self._helper_frame = int(self.ref_frame)
        self.green_screen_info = resp.get("green_screen") or {"green_screen": False, "key": None}
        self.started = True
        return resp

    def close(self):
        try:
            self.client.close()
        except Exception:
            pass
        self.started = False

    def _load_existing(self, sel):
        try:
            if int(sel.get("reference_frame", self.ref_frame)) != self.ref_frame:
                return
            gs_sel = sel.get("green_screen") or {}
            self.use_green_screen = bool(gs_sel.get("enabled", False))
            self.hint_mode = "none"
            self.hint_object = None
            if self.use_green_screen:
                hm = str(gs_sel.get("hint") or "none").strip().lower()
                self.hint_mode = hm if hm in ("none", "chroma", "subject") else "none"
                if self.hint_mode == "subject":
                    ho = sel.get("hint_object") or None
                    mrel = str((ho or {}).get("mask_rel") or "analysis/selection/hint_subject.png").replace("\\", "/")
                    mf = os.path.join(self.cache, mrel).replace("\\", "/")
                    if ho and os.path.isfile(mf) and is_foreground_hint(ho):
                        self.hint_frame = int(ho.get("frame", self.ref_frame) or self.ref_frame)
                        self.hint_confirmed = bool(ho.get("confirmed", False))
                        self.hint_warnings = list(ho.get("warnings") or [])
                        prel = str(ho.get("protect_rel") or "").replace("\\", "/")
                        pfile = os.path.join(self.cache, prel).replace("\\", "/") if prel else ""
                        if pfile and not os.path.isfile(pfile):
                            prel, pfile = "", ""
                        self.hint_object = {"label": str(ho.get("label") or "subject"),
                                            "category": str(ho.get("category") or "object"),
                                            "detected_category": str(ho.get("detected_category") or ho.get("category") or "object"),
                                            "detected_label": str(ho.get("detected_label") or ""),
                                            "confidence": float(ho.get("confidence") or 0.0),
                                            "metrics": ho.get("metrics") or {}, "mask_file": mf, "mask_rel": mrel,
                                            "source": str(ho.get("source") or "auto_hint"),
                                            "protection_version": int(ho.get("protection_version", 0) or 0),
                                            "protect_mask_file": pfile, "protect_mask_rel": prel,
                                            "frame": self.hint_frame, "confirmed": self.hint_confirmed,
                                            "warnings": list(self.hint_warnings),
                                            "prompt_point": ho.get("prompt_point"),
                                            "prompt_points": list(ho.get("prompt_points") or [])}
                    else:
                        self.hint_mode = "none"
            outs = sel.get("outputs") or {}
            self.combined = bool(outs.get("combined", True))
            self.separate = bool(outs.get("separate", True))
            maxid = 0
            for o in (sel.get("objects") or []):
                mask_rel = str(o.get("mask_rel") or "").replace("\\", "/")
                mf = os.path.join(self.cache, mask_rel).replace("\\", "/") if mask_rel else ""
                if mf and not os.path.isfile(mf):
                    continue
                oid = int(o.get("id", 0) or 0)
                maxid = max(maxid, oid)
                self.objects.append({
                    "id": oid, "label": str(o.get("label") or "object"),
                    "category": str(o.get("category") or "object"),
                    "detected_category": str(o.get("detected_category") or o.get("category") or "object"),
                    "detected_label": str(o.get("detected_label") or o.get("label") or ""),
                    "confidence": float(o.get("confidence") or 0.0), "source": o.get("source", "auto"),
                    "metrics": o.get("metrics") or {}, "mask_file": mf, "mask_rel": mask_rel,
                    "score": o.get("score", 0.0), "top": o.get("top") or [],
                    "prompt_point": o.get("prompt_point"),
                    "prompt_points": o.get("prompt_points") or [],
                })
            self.next_id = maxid + 1
            if self.use_green_screen:
                self.combined = True
                self.separate = False
        except Exception:
            self.objects = []

    # ---------------------------------------------------------------- reference frame
    def change_reference_frame(self, frame, render_callback=None):
        """Render the new reference frame PNG and re-init the helper; clears objects/candidates."""
        frame = int(frame)
        if frame == self.ref_frame:
            return self.init_result
        cb = render_callback or self.render_reference
        if cb is None:
            raise RuntimeError("no reference renderer available")
        img = cb(frame)
        self.image_path = str(img).replace("\\", "/")
        self._main_image_path = self.image_path
        self.ref_frame = frame
        self._helper_frame = frame
        self.objects = []
        self.candidates = []
        self.next_id = 1
        self.use_green_screen = False
        self.hint_mode = "none"
        self.hint_object = None
        self.hint_cand_index = 0
        self.hint_frame = frame
        self.hint_confirmed = False
        self.hint_warnings = []
        self.hint_preview_path = ""
        self.hint_frame_suggestions = []
        if self.started:
            resp = self.client.call({"cmd": "init", "image": self.image_path, "models_dir": self.models_dir,
                                     "out_dir": self.auto_dir, "use_cuda": True}, timeout=300.0)
            self.init_result = resp
            self.green_screen_info = resp.get("green_screen") or {"green_screen": False, "key": None}
            return resp
        return self.init_result

    # ---------------------------------------------------------------- proposals / segmentation
    def _next_id(self):
        used = {o["id"] for o in self.objects}
        i = 1
        while i in used:
            i += 1
        return i

    def _make_record(self, rec, oid, source):
        return {
            "id": oid, "label": str(rec.get("label") or "object"),
            "category": str(rec.get("category") or "object"),
            "detected_category": str(rec.get("category") or "object"),
            "detected_label": str(rec.get("detected_label") or rec.get("label") or "object"),
            "confidence": float(rec.get("confidence") or 0.0),
            "source": source, "metrics": rec.get("metrics") or {},
            "mask_file": str(rec.get("mask_file") or "").replace("\\", "/"),
            "mask_rel": "", "score": float(rec.get("score") or 0.0),
            "top": rec.get("top") or [],
            "prompt_point": rec.get("prompt_point"),
            "prompt_points": list(rec.get("prompt_points") or []),
        }

    def _add_record(self, rec, source):
        if len(self.objects) >= MAX_OBJECTS:
            raise RuntimeError("at most %d objects are supported" % MAX_OBJECTS)
        obj = self._make_record(rec, self._next_id(), source)
        self.objects.append(obj)
        return obj

    def _ensure_main_helper(self):
        """Point the persistent analysis helper back at the main reference frame image."""
        if self._helper_frame == self.ref_frame and self.image_path == self._main_image_path:
            return
        if not self.started:
            self.start()
            return
        resp = self.client.call({"cmd": "init", "image": self._main_image_path, "models_dir": self.models_dir,
                                 "out_dir": self.auto_dir, "use_cuda": True}, timeout=300.0)
        self.init_result = resp
        self.green_screen_info = resp.get("green_screen") or {"green_screen": False, "key": None}
        self._helper_frame = int(self.ref_frame)
        self.image_path = self._main_image_path

    def _propose_current(self, grid=5, max_n=10):
        resp = self.client.call({"cmd": "propose", "grid": int(grid), "max": int(max_n)}, timeout=300.0)
        return resp.get("candidates") or []

    def auto_detect(self, grid=5, max_n=10):
        self.start()
        self._ensure_main_helper()
        self.candidates = self._propose_current(grid, max_n)
        return self.candidates

    def suggest_hint_frames(self, max_n=5):
        self.hint_frame_suggestions = suggest_hint_frames(self.cache, self.first, self.last, self.ref_frame, max_n=max_n)
        return self.hint_frame_suggestions

    def _hint_warnings(self, ho=None):
        kr = None
        try:
            p = self.cache + "/analysis/keying_range.json"
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as f:
                    kr = json.load(f)
        except Exception:
            kr = None
        return hint_warnings(ho if ho is not None else self.hint_object, self.hint_frame, self.first, self.last, kr)

    def _set_hint_cand(self, cand, frame, source="auto_hint"):
        if not cand:
            self.hint_object = None
            self.hint_warnings = self._hint_warnings(None)
            return None
        rec = self._make_record(cand, 1, source)
        rec["mask_rel"] = "analysis/selection/hint_subject.png"
        rec["frame"] = int(frame)
        rec["confirmed"] = False
        rec["source"] = source
        rec["protection_version"] = int(cand.get("protection_version", 0) or 0)
        for k in ("protect_mask_file", "protect_mask_rel", "protected_components"):
            if cand.get(k) is not None:
                rec[k] = cand.get(k)
        pp = rec.get("prompt_point")
        if not rec.get("prompt_points") and pp:
            try:
                rec["prompt_points"] = [[float(pp[0]), float(pp[1]), 1]]
            except Exception:
                pass
        self.hint_object = rec
        self.hint_frame = int(frame)
        self.hint_confirmed = False
        self.hint_warnings = self._hint_warnings(rec)
        rec["warnings"] = list(self.hint_warnings)
        return rec

    def analyze_hint_frame(self, frame, render_callback=None, grid=6, max_n=16):
        """Build the rough full-foreground hint on a candidate keyed frame without changing selection.reference_frame."""
        frame = int(frame)
        cb = render_callback or self.render_hint_reference or self.render_reference
        if cb is None:
            raise RuntimeError("no reference renderer available for hint frame analysis")
        self.start()
        png = str(cb(frame)).replace("\\", "/")
        self.client.call({"cmd": "init", "image": png, "models_dir": self.models_dir,
                          "out_dir": self.auto_dir, "use_cuda": True}, timeout=300.0)
        self.hint_preview_path = png
        self._helper_frame = frame
        self.candidates = []
        resp = self._foreground_hint_here(grid, max_n)
        rec = self._set_hint_cand(resp, frame, source=str(resp.get("source") or "foreground_hint"))
        if rec:
            self.hint_mode = "subject"
            self.combined = True
            self.separate = False
        return rec

    def _ensure_hint_helper(self):
        if self._helper_frame == self.hint_frame and self._helper_frame != self.ref_frame:
            if self.hint_preview_path and os.path.isfile(self.hint_preview_path):
                return
        if self.hint_frame == self.ref_frame:
            self.start()
            self._ensure_main_helper()
            return
        if not self.hint_preview_path or not os.path.isfile(self.hint_preview_path):
            raise RuntimeError("Render/analyze hint frame %d first." % int(self.hint_frame))
        self.start()
        self.client.call({"cmd": "init", "image": self.hint_preview_path, "models_dir": self.models_dir,
                          "out_dir": self.auto_dir, "use_cuda": True}, timeout=300.0)
        self._helper_frame = int(self.hint_frame)

    def _foreground_edit(self, base_mask_file, mode="add", point=None, box=None, tag="foreground_edit"):
        # Snapshot protection fields BEFORE _set_hint_cand replaces self.hint_object: manual preview edits must not
        # drop the object-verified reflection protection mask saved by auto/analyze hint.
        old = dict(self.hint_object or {})
        self._ensure_hint_helper()
        req = {"cmd": "foreground_edit", "base_mask_file": str(base_mask_file or ""), "mode": mode, "tag": tag,
               "protect_mask_file": str(old.get("protect_mask_file") or "")}
        if point is not None:
            req["point"] = [float(point[0]), float(point[1])]
        if box is not None:
            req["box"] = [float(v) for v in box]
        resp = self.client.call(req, timeout=120.0)
        if not resp or not resp.get("ok"):
            raise RuntimeError(str((resp or {}).get("error") or "foreground hint edit failed"))
        rec = self._set_hint_cand(resp, self.hint_frame, source="foreground_manual")
        if rec:
            for k in ("protect_mask_file", "protect_mask_rel", "protected_components"):
                if not rec.get(k) and old.get(k):
                    rec[k] = old.get(k)
            rec["protection_version"] = 2
            rec["warnings"] = list(self.hint_warnings)
        return rec

    def segment_hint_point(self, nx, ny):
        if not self.hint_object or not self.hint_object.get("mask_file"):
            self.auto_subject_hint()
        obj = self.hint_object or {}
        pts = [list(p) for p in (obj.get("prompt_points") or [])] + [[float(nx), float(ny), 1]]
        rec = self._foreground_edit(obj.get("mask_file"), mode="add", point=(nx, ny), tag="foreground_add")
        if rec:
            rec["prompt_point"] = [float(nx), float(ny)]
            rec["prompt_points"] = pts[-24:]
        return rec

    def segment_hint_box(self, x1, y1, x2, y2):
        x1, x2 = sorted([float(x1), float(x2)])
        y1, y2 = sorted([float(y1), float(y2)])
        if x2 - x1 < 0.002 or y2 - y1 < 0.002:
            raise RuntimeError("box is too small")
        if not self.hint_object or not self.hint_object.get("mask_file"):
            self.auto_subject_hint()
        obj = self.hint_object or {}
        cx, cy = 0.5 * (x1 + x2), 0.5 * (y1 + y2)
        rec = self._foreground_edit(obj.get("mask_file"), mode="add", box=(x1, y1, x2, y2), tag="foreground_add")
        if rec:
            rec["prompt_point"] = [cx, cy]
            rec["prompt_points"] = [list(p) for p in (obj.get("prompt_points") or [])] + [[cx, cy, 1]]
        return rec

    def refine_hint(self, nx, ny, positive=True):
        obj = self.hint_object
        if not obj or not obj.get("mask_file"):
            raise RuntimeError("Generate a foreground hint first, then use Box/Click (Shift add, Alt remove).")
        mode = "add" if positive else "remove"
        pts = [list(p) for p in (obj.get("prompt_points") or [])] + [[float(nx), float(ny), 1 if positive else 0]]
        rec = self._foreground_edit(obj.get("mask_file"), mode=mode, point=(nx, ny), tag="foreground_refine")
        if rec:
            rec["prompt_point"] = obj.get("prompt_point")
            rec["prompt_points"] = pts[-24:]
        return rec

    def add_candidate(self, idx_or_cand, source=None):
        if isinstance(idx_or_cand, dict):
            cand = idx_or_cand
        else:
            if idx_or_cand < 0 or idx_or_cand >= len(self.candidates):
                raise RuntimeError("candidate index out of range")
            cand = self.candidates[idx_or_cand]
        return self._add_record(cand, source or cand.get("source") or "auto")

    def _add_segmented(self, resp, source):
        """Add the best SAM mask as an object and keep the other mask levels as linked alternatives."""
        alts = resp.pop("alternatives", None) or []
        obj = self._add_record(resp, source)
        for a in alts:
            a["replace_id"] = obj["id"]
        self.candidates = alts
        return obj

    def segment_point(self, nx, ny):
        self.start()
        self._ensure_main_helper()
        self.candidates = []
        resp = self.client.call({"cmd": "segment", "point": [float(nx), float(ny)]}, timeout=120.0)
        obj = self._add_segmented(resp, "click")
        obj["prompt_point"] = [float(nx), float(ny)]
        obj["prompt_points"] = [[float(nx), float(ny), 1]]
        for a in self.candidates:
            a["prompt_point"] = obj["prompt_point"]
            a["prompt_points"] = [list(p) for p in obj["prompt_points"]]
        return obj

    def segment_box(self, x1, y1, x2, y2):
        self.start()
        self._ensure_main_helper()
        x1, x2 = sorted([float(x1), float(x2)])
        y1, y2 = sorted([float(y1), float(y2)])
        if x2 - x1 < 0.002 or y2 - y1 < 0.002:
            raise RuntimeError("box is too small")
        self.candidates = []
        resp = self.client.call({"cmd": "segment", "box": [x1, y1, x2, y2]}, timeout=120.0)
        obj = self._add_segmented(resp, "box")
        cx, cy = 0.5 * (x1 + x2), 0.5 * (y1 + y2)
        obj["prompt_point"] = [cx, cy]
        obj["prompt_points"] = [[cx, cy, 1]]
        for a in self.candidates:
            a["prompt_point"] = [cx, cy]
            a["prompt_points"] = [[cx, cy, 1]]
        return obj

    def refine_object(self, oid, nx, ny, positive=True):
        """Add a labelled refinement point (Shift=+, Alt=-) to an object and re-segment in place."""
        obj = self.get_object(oid)
        if obj is None:
            raise RuntimeError("select an object first")
        self.start()
        self._ensure_main_helper()
        self.candidates = []
        seed = [list(p) for p in (obj.get("prompt_points") or [])]
        if not seed:
            if obj.get("prompt_point"):
                seed = [[float(obj["prompt_point"][0]), float(obj["prompt_point"][1]), 1]]
            else:
                bb = (obj.get("metrics") or {}).get("bbox") or [0.25, 0.25, 0.75, 0.75]
                seed = [[0.5 * (float(bb[0]) + float(bb[2])), 0.5 * (float(bb[1]) + float(bb[3])), 1]]
        pts = seed + [[float(nx), float(ny), 1 if positive else 0]]
        if len(pts) > 24:
            pts = pts[:1] + pts[-23:]
        resp = self.client.call({"cmd": "segment", "points": pts, "tag": "refine"}, timeout=120.0)
        alts = resp.pop("alternatives", None) or []
        new = self._make_record(resp, obj["id"], "refine")
        new["prompt_point"] = obj.get("prompt_point")
        new["prompt_points"] = pts
        for i, o in enumerate(self.objects):
            if o["id"] == obj["id"]:
                self.objects[i] = new
                break
        for a in alts:
            a["replace_id"] = obj["id"]
            a["prompt_points"] = [list(p) for p in pts]
        self.candidates = alts
        return new

    def replace_object_candidate(self, oid, cand):
        """Swap an object's mask/label with another SAM mask level from the same click/box prompt."""
        for i, o in enumerate(self.objects):
            if o["id"] == int(oid):
                new = self._make_record(cand, o["id"], cand.get("source") or o.get("source", "click"))
                self.objects[i] = new
                return new
        return self.add_candidate(cand, source=cand.get("source") or "click")

    def remove_object(self, oid):
        self.objects = [o for o in self.objects if o["id"] != oid]

    def clear_objects(self):
        self.objects = []
        self.candidates = []
        self.use_green_screen = False

    def update_object(self, oid, label=None, category=None):
        for o in self.objects:
            if o["id"] == oid:
                if label is not None:
                    o["label"] = str(label).strip() or "object"
                if category is not None:
                    cat = str(category).strip().lower()
                    o["category"] = o["detected_category"] if cat in ("", "auto") else cat
                return True
        return False

    def get_object(self, oid):
        for o in self.objects:
            if o["id"] == oid:
                return o
        return None

    def set_outputs(self, combined=None, separate=None):
        if combined is not None:
            self.combined = bool(combined)
        if separate is not None:
            self.separate = bool(separate)
        if self.use_green_screen:
            self.separate = False

    def set_green_screen(self, enabled):
        was = self.use_green_screen
        self.use_green_screen = bool(enabled)      # artist can choose screen keying even if auto-detection missed
        if self.use_green_screen:
            self.combined = True
            self.separate = False
            self.candidates = []        # keying mode: no object proposals / auto-detect
        elif was:
            self.combined = True
            self.separate = True
        return self.use_green_screen

    def set_hint_mode(self, mode):
        mode = str(mode or "none").strip().lower()
        self.hint_mode = mode if mode in ("none", "chroma", "subject") else "none"
        if self.hint_mode == "subject":
            self.combined = True
            self.separate = False
        return self.hint_mode

    def pick_hint_candidate(self, candidates):
        """Pick the best foreground subject candidate for the automated subject hint."""
        best, best_s = None, -1e9
        for c in (candidates or []):
            m = c.get("metrics") or {}
            area = float(m.get("area_frac") or 0.0)
            if area < 0.015 or area > 0.9:
                continue
            cat = str(c.get("category") or "object").lower()
            conf = float(c.get("confidence") or 0.0)
            score = float(c.get("score") or 0.0)
            sc = min(1.0, score / 10.0) if score > 1.0 else max(0.0, score)
            bb = m.get("bbox") or [0.5, 0.5, 0.5, 0.5]
            try:
                cx = 0.5 * (float(bb[0]) + float(bb[2])); cy = 0.5 * (float(bb[1]) + float(bb[3]))
                center = 1.0 - min(1.0, ((cx - 0.5) ** 2 + (cy - 0.5) ** 2) ** 0.5 * 1.4)
            except Exception:
                center = 0.5
            s = 0.50 * conf + 0.20 * sc + 0.15 * center + 0.15 * min(1.0, area / 0.25)
            if cat in ("character", "animal"):
                s += 0.18
            elif cat in ("furniture", "food", "plant", "ball"):
                s -= 0.06
            if s > best_s:
                best_s = s
                best = c
        if best is None and candidates:
            best = candidates[0]
        return best

    def _foreground_hint_here(self, grid=6, max_n=16):
        resp = self.client.call({"cmd": "foreground_hint", "grid": int(grid), "max": int(max_n)}, timeout=300.0)
        if not resp or not resp.get("ok"):
            raise RuntimeError(str((resp or {}).get("error") or "foreground hint failed"))
        return resp

    def auto_subject_hint(self):
        """Build the rough FULL-FOREGROUND hint for CorridorKey keying (all non-screen foreground, reflections protected)."""
        self.start()
        self._ensure_main_helper()
        self.hint_frame = int(self.ref_frame)
        self.hint_preview_path = ""
        self.candidates = []
        resp = self._foreground_hint_here(6, 16)
        rec = self._set_hint_cand(resp, self.ref_frame, source=str(resp.get("source") or "foreground_hint"))
        if rec:
            self.hint_mode = "subject"
            self.combined = True
            self.separate = False
        return rec

    def ensure_hint_preview(self, render_callback=None):
        """Render/show the confirmed seed frame when it differs from the selection reference frame (no SAM re-run)."""
        if not (self.use_green_screen and self.hint_mode == "subject" and self.hint_object):
            return ""
        if self.hint_frame == self.ref_frame:
            self.hint_preview_path = ""
            return ""
        if self.hint_preview_path and os.path.isfile(self.hint_preview_path):
            return self.hint_preview_path
        cb = render_callback or self.render_hint_reference
        if cb is None:
            return ""
        png = str(cb(self.hint_frame)).replace("\\", "/")
        self.hint_preview_path = png
        return png

    def next_subject_hint(self):
        """Re-detect the rough full-foreground hint on the current seed frame."""
        self.start()
        if self.hint_frame != int(self.ref_frame):
            return self.analyze_hint_frame(self.hint_frame)
        return self.auto_subject_hint()

    def set_quality(self, quality_label):
        try:
            return rotoist_plan.normalize_quality(quality_label) or "standard"
        except Exception:
            return {"draft": "draft", "rough": "draft", "standard": "standard", "hero": "hero", "best": "hero"}.get(
                str(quality_label).lower(), "standard")

    # ---------------------------------------------------------------- selection / plan
    def build_selection(self, save_masks=False):
        os.makedirs(self.selection_dir, exist_ok=True)
        if self.use_green_screen:
            gs = {"enabled": True, "key": self.green_screen_info.get("key") or "auto", "hint": self.hint_mode}
            out = {"version": 1, "reference_frame": self.ref_frame, "green_screen": gs,
                   "outputs": {"combined": True, "separate": False}, "objects": []}
            if self.hint_mode == "subject" and self.hint_object:
                mask_rel = "analysis/selection/hint_subject.png"
                if save_masks:
                    src = str(self.hint_object.get("mask_file") or "")
                    if not src or not os.path.isfile(src):
                        raise RuntimeError("auto subject hint mask missing: %s" % src)
                    dst = os.path.join(self.selection_dir, "hint_subject.png").replace("\\", "/")
                    os.makedirs(self.selection_dir, exist_ok=True)
                    # Re-saving a loaded selection already points mask_file at hint_subject.png; copying a
                    # file onto itself raises SameFileError (which used to trap Save/Start Bake in a loop).
                    if os.path.normcase(os.path.abspath(src)) != os.path.normcase(os.path.abspath(dst)):
                        shutil.copyfile(src, dst)
                confirmed = bool(self.hint_confirmed)
                protect_rel = ""
                pfile = str(self.hint_object.get("protect_mask_file") or "")
                if pfile and os.path.isfile(pfile):
                    pdst = os.path.join(self.selection_dir, "hint_subject_protect.png").replace("\\", "/")
                    same = os.path.normcase(os.path.abspath(pfile)) == os.path.normcase(os.path.abspath(pdst))
                    if save_masks and not same:
                        os.makedirs(self.selection_dir, exist_ok=True)
                        shutil.copyfile(pfile, pdst)
                    if save_masks or same:
                        protect_rel = "analysis/selection/hint_subject_protect.png"
                out["hint_object"] = {
                    "label": str(self.hint_object.get("label") or "subject"),
                    "category": str(self.hint_object.get("category") or "object"),
                    "detected_category": str(self.hint_object.get("detected_category") or self.hint_object.get("category") or "object"),
                    "detected_label": str(self.hint_object.get("detected_label") or ""),
                    "confidence": float(self.hint_object.get("confidence") or 0.0),
                    "metrics": self.hint_object.get("metrics") or {},
                    "mask_rel": mask_rel,
                    "source": str(self.hint_object.get("source") or "auto_hint"),
                    "protection_version": int(self.hint_object.get("protection_version", 0) or 0),
                    "protect_rel": protect_rel,
                    "frame": int(self.hint_object.get("frame", self.hint_frame)),
                    "confirmed": confirmed,
                    "warnings": list(self.hint_warnings or self.hint_object.get("warnings") or []),
                    "prompt_point": self.hint_object.get("prompt_point"),
                    "prompt_points": self.hint_object.get("prompt_points") or [],
                }
            return out
        objs = []
        for o in sorted(self.objects, key=lambda x: x["id"]):
            oid = int(o["id"])
            safe = _safe_label(o.get("label"))
            fname = "obj%02d_%s.png" % (oid, safe)
            dst = os.path.join(self.selection_dir, fname).replace("\\", "/")
            if save_masks:
                src = o.get("mask_file", "")
                if not src or not os.path.isfile(src):
                    raise RuntimeError("mask file for object %d missing: %s" % (oid, src))
                shutil.copyfile(src, dst)
            mask_rel = "analysis/selection/" + fname
            objs.append({
                "id": oid, "label": o.get("label", "object"), "category": o.get("category", "object"),
                "detected_category": o.get("detected_category", o.get("category", "object")),
                "detected_label": o.get("detected_label", o.get("label", "object")),
                "confidence": float(o.get("confidence", 0.0)), "source": o.get("source", "manual"),
                "metrics": o.get("metrics") or {}, "mask_rel": mask_rel, "score": float(o.get("score", 0.0)),
                "top": o.get("top") or [],
                "prompt_point": o.get("prompt_point"),
                "prompt_points": o.get("prompt_points") or [],
            })
        return {
            "version": 1, "reference_frame": self.ref_frame,
            "green_screen": {"enabled": False, "key": None},
            "outputs": {"combined": bool(self.combined), "separate": bool(self.separate)},
            "objects": objs,
        }

    def build_plan(self, quality_label, frame_count=None):
        sel = self.build_selection(save_masks=False)
        q = self.set_quality(quality_label)
        pl = rotoist_plan.plan(sel, q, self.ck_available, self.frame_count if frame_count is None else int(frame_count))
        return pl, sel

    def save(self, plan=None, quality_label="Standard"):
        os.makedirs(self.selection_dir, exist_ok=True)
        if self.hint_mode == "subject" and self.hint_object:
            self.hint_confirmed = True
            self.hint_object["confirmed"] = True
            self.hint_frame = int(self.hint_object.get("frame", self.hint_frame))
            self.hint_warnings = self._hint_warnings(self.hint_object)
            self.hint_object["warnings"] = list(self.hint_warnings)
            if isinstance(plan, dict):
                plan["hint_confirmed"] = True
                plan["hint_frame"] = self.hint_frame
                for o in (plan.get("objects") or []):
                    if o.get("green_screen"):
                        o["hint_confirmed"] = True
                        o["hint_frame"] = self.hint_frame
        sel = self.build_selection(save_masks=True)
        sel_path = os.path.join(self.selection_dir, "selection.json")
        with open(sel_path, "w", encoding="utf-8") as f:
            json.dump(sel, f, indent=1)
        if plan is None:
            plan, _ = self.build_plan(quality_label)
        plan_path = os.path.join(self.analysis_dir, "plan.json")
        try:
            with open(plan_path, "w", encoding="utf-8") as f:
                json.dump(plan, f, indent=1)
        except Exception:
            pass
        return sel


# ============================================================================================
# PySide6 wizard window (imported/defined lazily so headless tests never need Qt)
# ============================================================================================
def open_dialog(session, quality_label="Standard", on_save=None, on_render_reference=None, chroma_mode="auto",
                on_render_hint_reference=None):
    """Show the 2-step selector dialog (modal). Returns dict {selection, plan, quality, start_bake} or None.

    chroma_mode: 'auto' = ask the chroma question when a green/blue screen is detected; 'key' = manual chroma keyer
    (start directly in CorridorKey screen-keying mode, no question, no object auto-detect); 'objects' = manual
    separate mattes (never ask the chroma question, run the normal object workflow).
    """
    from PySide6 import QtCore, QtGui, QtWidgets
    Qt = QtCore.Qt
    hint_render = on_render_hint_reference or on_render_reference

    class Canvas(QtWidgets.QWidget):
        def __init__(self, image_path, parent=None):
            super().__init__(parent)
            self.setMinimumSize(760, 500)
            self.setMouseTracking(True)
            self.setFocusPolicy(Qt.StrongFocus)      # F = fit, keys reach the canvas
            self.qimage = QtGui.QImage(image_path)
            self.tool = "click"
            self.objects = []        # list of dicts with mask_file/color/id
            self.cand_overlay = None
            self.show_overlay = True
            self.overlays = {}
            self.zoom = 1.0
            self.pan = QtCore.QPointF(0.0, 0.0)
            self.refine_marks = []   # [(nx, ny, positive)]
            self._drag = None
            self._panning = False
            self._pan_last = None
            self._image_rect = QtCore.QRectF()
            self.obj_callback = None

        def set_image(self, path):
            self.qimage = QtGui.QImage(path)
            self.objects = []
            self.overlays = {}
            self.cand_overlay = None
            self.refine_marks = []
            self.zoom = 1.0
            self.pan = QtCore.QPointF(0.0, 0.0)
            self.update()

        def set_objects(self, objects):
            self.objects = list(objects)
            keys = set()
            for o in self.objects:
                key = (o["id"], o.get("mask_file", ""))
                keys.add(key)
                if key not in self.overlays:
                    col = PALETTE[(int(o["id"]) - 1) % len(PALETTE)]
                    self.overlays[key] = mask_overlay(o.get("mask_file", ""), col)
            for k in list(self.overlays):      # drop overlays of removed objects / old mask levels
                if k not in keys:
                    del self.overlays[k]
            self.update()

        def set_candidate_overlay(self, mask_path):
            col = (255, 225, 60)
            self.cand_overlay = mask_overlay(mask_path, col, 80) if mask_path else None
            self.update()

        def set_refine_marks(self, points):
            self.refine_marks = [(float(p[0]), float(p[1]), bool(p[2]) if len(p) > 2 else True) for p in (points or [])]
            self.update()

        def fit_view(self):
            self.zoom = 1.0
            self.pan = QtCore.QPointF(0.0, 0.0)
            self.update()

        def _base_rect(self):
            if self.qimage.isNull():
                return QtCore.QRectF(0, 0, self.width(), self.height())
            iw, ih = self.qimage.width(), self.qimage.height()
            w, h = self.width(), self.height()
            s = min(w / float(iw), h / float(ih))
            dw, dh = iw * s, ih * s
            return QtCore.QRectF((w - dw) * 0.5, (h - dh) * 0.5, dw, dh)

        def _view_rect(self):
            b = self._base_rect()
            bw, bh = b.width() * self.zoom, b.height() * self.zoom
            cx = b.center().x() + self.pan.x()
            cy = b.center().y() + self.pan.y()
            return QtCore.QRectF(cx - bw * 0.5, cy - bh * 0.5, bw, bh)

        def _to_norm(self, pos):
            r = self._view_rect()
            if r.width() <= 0 or r.height() <= 0:
                return None
            x = (pos.x() - r.x()) / float(r.width())
            y = (pos.y() - r.y()) / float(r.height())
            if x < 0 or x > 1 or y < 0 or y > 1:
                return None
            return (x, y)

        def paintEvent(self, ev):
            p = QtGui.QPainter(self)
            p.fillRect(self.rect(), QtGui.QColor(28, 28, 30))
            if self.qimage.isNull():
                p.setPen(QtGui.QColor(200, 200, 200))
                p.drawText(self.rect(), Qt.AlignCenter, "no reference image")
                return
            r = self._view_rect()
            self._image_rect = r
            p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)
            p.drawImage(r, self.qimage)
            if self.show_overlay:
                if self.cand_overlay is not None:
                    p.setOpacity(0.9)
                    p.drawImage(r, self.cand_overlay)
                    p.setOpacity(1.0)
                for o in self.objects:
                    key = (o["id"], o.get("mask_file", ""))
                    ov = self.overlays.get(key)
                    if ov is not None:
                        p.drawImage(r, ov)
            # refinement markers (Shift+click add / Alt+click subtract)
            for nx, ny, pos in self.refine_marks:
                mx = r.x() + nx * r.width()
                my = r.y() + ny * r.height()
                p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255), 1.5))
                p.setBrush(QtGui.QColor(40, 190, 90, 220) if pos else QtGui.QColor(220, 60, 60, 220))
                p.drawEllipse(QtCore.QPointF(mx, my), 6.0, 6.0)
                p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255), 1.5))
                p.drawLine(QtCore.QPointF(mx - 3, my), QtCore.QPointF(mx + 3, my))
                if pos:
                    p.drawLine(QtCore.QPointF(mx, my - 3), QtCore.QPointF(mx, my + 3))
            p.setBrush(Qt.NoBrush)
            if self._drag is not None:
                x1, y1, x2, y2 = self._drag
                dr = QtCore.QRectF(QtCore.QPointF(min(x1, x2), min(y1, y2)),
                                   QtCore.QPointF(max(x1, x2), max(y1, y2)))
                p.setPen(QtGui.QPen(QtGui.QColor(255, 230, 80), 2, Qt.DashLine))
                p.drawRect(dr)
            p.setPen(QtGui.QColor(180, 180, 180))
            p.drawText(8, self.height() - 8, "Tool: %s   %dx%d   zoom %d%%   wheel zoom · middle/right-drag pan · F fit · Shift+click add / Alt+click subtract" % (
                self.tool, self.qimage.width(), self.qimage.height(), int(round(self.zoom * 100))))

        def wheelEvent(self, ev):
            if self.qimage.isNull():
                return
            delta = ev.angleDelta().y()
            if not delta:
                return
            n = self._to_norm(ev.position())
            if not n:
                return
            b = self._base_rect()
            old_z = self.zoom
            factor = 1.25 if delta > 0 else 0.8
            new_z = max(1.0, min(16.0, old_z * factor))
            if abs(new_z - old_z) < 1e-4:
                return
            if new_z <= 1.0001:
                self.zoom = 1.0
                self.pan = QtCore.QPointF(0.0, 0.0)
            else:
                nx, ny = n
                # keep the image point under the cursor fixed while zooming
                bw, bh = b.width() * new_z, b.height() * new_z
                cx = ev.position().x() + (0.5 - nx) * bw
                cy = ev.position().y() + (0.5 - ny) * bh
                half_w, half_h = bw * 0.5, bh * 0.5
                mx = min(60.0, half_w)
                my = min(60.0, half_h)
                cx = max(mx, min(self.width() - mx, cx))
                cy = max(my, min(self.height() - my, cy))
                self.zoom = new_z
                self.pan = QtCore.QPointF(cx - b.center().x(), cy - b.center().y())
            ev.accept()
            self.update()

        def keyPressEvent(self, ev):
            if ev.key() == Qt.Key_F:
                self.fit_view()
                return
            super().keyPressEvent(ev)

        def mousePressEvent(self, ev):
            if self.qimage.isNull():
                return
            if ev.button() in (Qt.MiddleButton, Qt.RightButton):
                self._panning = True
                self._pan_last = ev.position()
                self.setCursor(Qt.ClosedHandCursor)
                ev.accept()
                return
            if self.tool is None or ev.button() != Qt.LeftButton:
                return
            self.setFocus()
            if self.tool == "box":
                self._drag = (ev.position().x(), ev.position().y(), ev.position().x(), ev.position().y())
            elif self.tool == "click":
                n = self._to_norm(ev.position())
                if not n or not self.obj_callback:
                    return
                mods = ev.modifiers()
                if mods & Qt.AltModifier:
                    self.obj_callback("refine", n[0], n[1], False)
                elif mods & Qt.ShiftModifier:
                    self.obj_callback("refine", n[0], n[1], True)
                else:
                    self.obj_callback("click", n[0], n[1])

        def mouseMoveEvent(self, ev):
            if self._panning and self._pan_last is not None:
                d = ev.position() - self._pan_last
                self.pan = QtCore.QPointF(self.pan.x() + d.x(), self.pan.y() + d.y())
                self._pan_last = ev.position()
                self.update()
                return
            if self._drag is not None:
                x1, y1, _, _ = self._drag
                self._drag = (x1, y1, ev.position().x(), ev.position().y())
                self.update()

        def mouseReleaseEvent(self, ev):
            if self._panning and ev.button() in (Qt.MiddleButton, Qt.RightButton):
                self._panning = False
                self._pan_last = None
                self.unsetCursor()
                return
            if self._drag is None:
                return
            x1, y1, x2, y2 = self._drag
            self._drag = None
            self.update()
            if abs(x2 - x1) < 4 or abs(y2 - y1) < 4:
                return
            a = self._to_norm(QtCore.QPointF(x1, y1))
            b = self._to_norm(QtCore.QPointF(x2, y2))
            if a and b and self.obj_callback:
                self.obj_callback("box", a[0], a[1], b[0], b[1])

        def mouseDoubleClickEvent(self, ev):
            if ev.button() == Qt.MiddleButton:
                self.fit_view()

    class Dialog(QtWidgets.QDialog):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Rotoist — Select objects")
            self.resize(1320, 840)
            self.result_data = None
            self.session = session
            _q = rotoist_plan.quality_label(quality_label)
            self.quality_label = _q if _q in ("Rough", "Standard", "Best") else "Standard"
            self._busy = False
            self._cand_title = "Candidates"
            self._selected_oid = None
            self._chroma_prompt_done = False
            self.chroma_mode = str(chroma_mode or "auto").strip().lower()
            if self.chroma_mode == "chroma":
                self.chroma_mode = "key_chroma"
            elif self.chroma_mode == "subject":
                self.chroma_mode = "key_subject"
            if self.chroma_mode not in ("auto", "key", "key_chroma", "key_subject", "objects"):
                self.chroma_mode = "auto"
            self.default_hint = {"key": "none", "key_chroma": "chroma", "key_subject": "subject"}.get(self.chroma_mode, "none")
            self._key_hint = self.default_hint      # remembered "no hint" / "chroma" / "subject" for the keying button
            self._build_ui()
            self._refresh_all()
            # if a chroma-key background is detected: ask Key screen vs Separate mattes; otherwise auto-detect objects
            QtCore.QTimer.singleShot(250, self._startup_flow)

        # ------------------------------------------------------------ UI
        def _build_ui(self):
            root = QtWidgets.QVBoxLayout(self)
            self.stack = QtWidgets.QStackedWidget()
            root.addWidget(self.stack, 1)
            # ---------------- page 0: selection
            p0 = QtWidgets.QWidget()
            l0 = QtWidgets.QHBoxLayout(p0)
            left = QtWidgets.QVBoxLayout()
            top = QtWidgets.QHBoxLayout()
            top.addWidget(QtWidgets.QLabel("Reference frame:"))
            self.frame_spin = QtWidgets.QSpinBox()
            self.frame_spin.setRange(int(session.first), int(session.last))
            self.frame_spin.setValue(int(session.ref_frame if session.ref_frame else session.first))
            top.addWidget(self.frame_spin)
            self.btn_load_frame = QtWidgets.QPushButton("Load frame")
            top.addWidget(self.btn_load_frame)
            self.lbl_ref = QtWidgets.QLabel("")
            top.addWidget(self.lbl_ref, 1)
            left.addLayout(top)
            # chroma-key banner: only shown when the reference frame looks like a blue/green screen
            self.chroma_bar = QtWidgets.QFrame()
            self.chroma_bar.setObjectName("chromaBar")
            self.chroma_bar.setStyleSheet(
                "QFrame#chromaBar { background:#26303b; border:1px solid #4a90e2; border-radius:4px; }"
                "QLabel { color:#e8eef5; }"
                "QPushButton { padding:4px 10px; }"
                "QPushButton:checked { background:#2e6fa8; color:white; font-weight:600; }")
            cl = QtWidgets.QVBoxLayout(self.chroma_bar)
            cl.setContentsMargins(8, 5, 8, 5)
            cl.setSpacing(4)
            crow = QtWidgets.QHBoxLayout()
            self.lbl_chroma = QtWidgets.QLabel("")
            crow.addWidget(self.lbl_chroma)
            crow.addStretch(1)
            self.btn_mode_sep = QtWidgets.QPushButton("Separate mattes (select objects)")
            self.btn_mode_sep.setCheckable(True)
            self.btn_mode_sep.setToolTip("Select the objects to extract as separate mattes - chroma background is ignored.")
            self.btn_mode_key = QtWidgets.QPushButton("Key the screen (CorridorKey)")
            self.btn_mode_key.setCheckable(True)
            self.btn_mode_key.setToolTip("Key the whole frame with CorridorKey (no objects needed) - Combined matte only. "
                                         "Use the hint row below to guide CorridorKey (No hint / Chroma hint / Subject hint).")
            self.mode_group = QtWidgets.QButtonGroup(self)
            self.mode_group.setExclusive(True)
            self.mode_group.addButton(self.btn_mode_sep)
            self.mode_group.addButton(self.btn_mode_key)
            crow.addWidget(self.btn_mode_sep)
            crow.addWidget(self.btn_mode_key)
            cl.addLayout(crow)
            hrow = QtWidgets.QHBoxLayout()
            hrow.setSpacing(6)
            self.lbl_hint_choose = QtWidgets.QLabel("CorridorKey hint:")
            hrow.addWidget(self.lbl_hint_choose)
            self.btn_hint_none = QtWidgets.QPushButton("No hint")
            self.btn_hint_none.setCheckable(True)
            self.btn_hint_none.setToolTip("Plain CorridorKey whole-frame keying - no hint.")
            self.btn_hint_chroma = QtWidgets.QPushButton("Chroma hint")
            self.btn_hint_chroma.setCheckable(True)
            self.btn_hint_chroma.setToolTip("Guide CorridorKey with an automated rough foreground hint matte computed per frame "
                                            "from the detected screen colour (hint quality 0.60).")
            self.btn_hint_subject = QtWidgets.QPushButton("Subject hint")
            self.btn_hint_subject.setCheckable(True)
            self.btn_hint_subject.setToolTip("Guide CorridorKey with an automatically detected subject hint from the reference frame "
                                             "(Rough = SAM mask hint, quality 0.75; Standard/Best = ViTMatte -> CorridorKey, quality 0.90). "
                                             "Use 'Try next hint candidate' to cycle subjects.")
            hrow.addWidget(self.btn_hint_none)
            hrow.addWidget(self.btn_hint_chroma)
            hrow.addWidget(self.btn_hint_subject)
            self.lbl_hint_note = QtWidgets.QLabel("optional - guides CorridorKey")
            self.lbl_hint_note.setStyleSheet("color:#8aa4bd;")
            hrow.addWidget(self.lbl_hint_note)
            hrow.addStretch(1)
            cl.addLayout(hrow)
            self.chroma_bar.setVisible(False)
            left.addWidget(self.chroma_bar)
            self.canvas = Canvas(session.image_path)
            self.canvas.obj_callback = self._canvas_object
            left.addWidget(self.canvas, 1)
            l0.addLayout(left, 1)
            # right panel
            right = QtWidgets.QWidget()
            right.setFixedWidth(390)
            rv = QtWidgets.QVBoxLayout(right)
            rv.setContentsMargins(4, 0, 4, 0)
            self.lbl_step1 = QtWidgets.QLabel("<b>1. Select objects</b>")
            rv.addWidget(self.lbl_step1)
            self.lbl_keying = QtWidgets.QLabel("Keying mode — no objects needed. CorridorKey keys the whole frame; output is Combined only.")
            self.lbl_keying.setWordWrap(True)
            self.lbl_keying.setStyleSheet("color:#9cc4ef; padding:4px 0;")
            self.lbl_keying.setVisible(False)
            rv.addWidget(self.lbl_keying)
            self.lbl_hint = QtWidgets.QLabel("")
            self.lbl_hint.setWordWrap(True)
            self.lbl_hint.setStyleSheet("color:#b9d7f2; padding:2px 0;")
            self.lbl_hint.setVisible(False)
            rv.addWidget(self.lbl_hint)
            self.btn_hint_pick = QtWidgets.QPushButton("Re-detect foreground hint")
            self.btn_hint_pick.setToolTip("Recompute the rough full-foreground hint (all non-screen foreground incl. reflections on the door/set; blue/green screen removed).")
            self.btn_hint_pick.setVisible(False)
            rv.addWidget(self.btn_hint_pick)
            # subject-hint review panel: suggested frames + seed warnings (artist-assisted, shown before baking)
            self.hint_frame_box = QtWidgets.QGroupBox("Foreground hint (subject hint) - review before bake")
            hfl = QtWidgets.QVBoxLayout(self.hint_frame_box)
            hfl.setContentsMargins(6, 4, 6, 4)
            self.lbl_hint_frame = QtWidgets.QLabel("Seed frame: -")
            self.lbl_hint_frame.setWordWrap(True)
            hfl.addWidget(self.lbl_hint_frame)
            hfrow = QtWidgets.QHBoxLayout()
            hfrow.addWidget(QtWidgets.QLabel("Analyze hint frame:"))
            self.hint_frame_spin = QtWidgets.QSpinBox()
            self.hint_frame_spin.setRange(int(session.first), int(session.last))
            self.hint_frame_spin.setValue(int(session.ref_frame if session.ref_frame else session.first))
            hfrow.addWidget(self.hint_frame_spin)
            self.btn_hint_analyze = QtWidgets.QPushButton("Analyze frame")
            self.btn_hint_analyze.setToolTip("Build the rough full-foreground hint on this keyed frame (does not change the selection reference frame).")
            hfrow.addWidget(self.btn_hint_analyze)
            hfrow.addStretch(1)
            hfl.addLayout(hfrow)
            self.hint_frame_list = QtWidgets.QListWidget()
            self.hint_frame_list.setMaximumHeight(96)
            self.hint_frame_list.setToolTip("Suggested frames in the keyed span (ranked by visible screen coverage). "
                                            "Click a frame to analyze it for a subject hint.")
            hfl.addWidget(self.hint_frame_list)
            self.lbl_hint_warn = QtWidgets.QLabel("")
            self.lbl_hint_warn.setWordWrap(True)
            self.lbl_hint_warn.setStyleSheet("color:#ffb86b; padding:2px 0;")
            self.lbl_hint_warn.setVisible(False)
            hfl.addWidget(self.lbl_hint_warn)
            self.lbl_hint_edit = QtWidgets.QLabel("Per-frame foreground hint preview: white = foreground to keep (character, door, props, reflections); black = blue/green screen to remove. Click/Box/Shift Add on the reflection or foreground region -> added pixels become tracked protection for the bake. Pick another suggested frame / Analyze frame to preview it.")
            self.lbl_hint_edit.setWordWrap(True)
            self.lbl_hint_edit.setStyleSheet("color:#9fb3c8;")
            hfl.addWidget(self.lbl_hint_edit)
            self.hint_frame_box.setVisible(False)
            rv.addWidget(self.hint_frame_box)
            row = QtWidgets.QHBoxLayout()
            self.btn_auto = QtWidgets.QPushButton("Auto-detect")
            self.btn_auto.setToolTip("Re-run automatic object detection (SAM 3.1 proposals + classifier); runs automatically when the Selector opens")
            row.addWidget(self.btn_auto)
            self.btn_click = QtWidgets.QPushButton("Click")
            self.btn_click.setCheckable(True)
            self.btn_box = QtWidgets.QPushButton("Box")
            self.btn_box.setCheckable(True)
            self.tool_group = QtWidgets.QButtonGroup(self)
            self.tool_group.setExclusive(True)
            self.tool_group.addButton(self.btn_click)
            self.tool_group.addButton(self.btn_box)
            self.btn_click.setChecked(True)
            row.addWidget(self.btn_click)
            row.addWidget(self.btn_box)
            rv.addLayout(row)
            self.cand_box = QtWidgets.QGroupBox("Auto-detected candidates")
            cv = QtWidgets.QVBoxLayout(self.cand_box)
            self.cand_list = QtWidgets.QListWidget()
            self.cand_list.setMaximumHeight(130)
            cv.addWidget(self.cand_list)
            brow = QtWidgets.QHBoxLayout()
            self.btn_add_cand = QtWidgets.QPushButton("Add selected candidate")
            brow.addWidget(self.btn_add_cand)
            brow.addStretch(1)
            cv.addLayout(brow)
            rv.addWidget(self.cand_box)
            self.cand_box.setVisible(False)
            rv.addWidget(QtWidgets.QLabel("<b>Selected objects</b> (double-click label/type to edit)"))
            self.obj_table = QtWidgets.QTableWidget(0, 4)
            self.obj_table.setHorizontalHeaderLabels(["#", "Label", "Type", "Conf"])
            self.obj_table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
            self.obj_table.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
            self.obj_table.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
            self.obj_table.horizontalHeader().setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
            self.obj_table.verticalHeader().setVisible(False)
            self.obj_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
            self.obj_table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
            self.obj_table.setEditTriggers(QtWidgets.QAbstractItemView.DoubleClicked | QtWidgets.QAbstractItemView.EditKeyPressed)
            self.obj_table.setMinimumHeight(130)
            self.obj_table.setToolTip("Select a row to refine it on the image: Shift+click adds a point, Alt+click subtracts a point.")
            rv.addWidget(self.obj_table, 1)
            orow = QtWidgets.QHBoxLayout()
            self.btn_remove = QtWidgets.QPushButton("Remove selected")
            self.btn_clear = QtWidgets.QPushButton("Clear all")
            orow.addWidget(self.btn_remove)
            orow.addWidget(self.btn_clear)
            orow.addStretch(1)
            rv.addLayout(orow)
            self.chk_overlay = QtWidgets.QCheckBox("Show mask overlay")
            self.chk_overlay.setChecked(True)
            rv.addWidget(self.chk_overlay)
            # legacy checkbox kept hidden (the chroma banner / startup question replaces it when a screen is detected)
            self.chk_green = QtWidgets.QCheckBox("Green-screen background detected — key without objects (CorridorKey)")
            self.chk_green.setVisible(False)
            out_box = QtWidgets.QGroupBox("Which mattes do you need?")
            ov = QtWidgets.QVBoxLayout(out_box)
            self.chk_combined = QtWidgets.QCheckBox("Combined matte (all selected objects)")
            self.chk_separate = QtWidgets.QCheckBox("Separate matte for each object")
            self.chk_combined.setChecked(True)
            self.chk_separate.setChecked(True)
            ov.addWidget(self.chk_combined)
            ov.addWidget(self.chk_separate)
            rv.addWidget(out_box)
            # manual keying fallback: chroma detection drives the startup question, but the artist can still choose
            # whole-frame keying when auto-detection misses a washed/partial/custom screen (small link, normal mode only)
            self.btn_force_key = QtWidgets.QPushButton("Blue/green screen? Key the whole frame with CorridorKey…")
            self.btn_force_key.setFlat(True)
            self.btn_force_key.setCursor(QtCore.Qt.PointingHandCursor)
            self.btn_force_key.setStyleSheet(
                "QPushButton { color:#7fb2e5; border:none; text-align:left; padding:2px 0; }"
                "QPushButton:hover { color:#b5d8fa; text-decoration:underline; }")
            self.btn_force_key.setToolTip("Key the whole frame with CorridorKey (no objects needed, Combined matte only). "
                                          "Use this if a green/blue screen was not detected automatically or you want to key this frame anyway.")
            rv.addWidget(self.btn_force_key)
            self.lbl_status1 = QtWidgets.QLabel("")
            self.lbl_status1.setWordWrap(True)
            rv.addWidget(self.lbl_status1)
            nrow = QtWidgets.QHBoxLayout()
            nrow.addStretch(1)
            self.btn_next = QtWidgets.QPushButton("Next: Quality →")
            self.btn_next.setDefault(True)
            nrow.addWidget(self.btn_next)
            rv.addLayout(nrow)
            l0.addWidget(right)
            self.stack.addWidget(p0)
            # ---------------- page 1: quality & plan
            p1 = QtWidgets.QWidget()
            l1 = QtWidgets.QVBoxLayout(p1)
            l1.addWidget(QtWidgets.QLabel("<b>2. Quality &amp; auto plan</b> — the tool picks the refiners/settings per object."))
            qrow = QtWidgets.QHBoxLayout()
            qrow.addWidget(QtWidgets.QLabel("Quality:"))
            self.quality_combo = QtWidgets.QComboBox()
            self.quality_combo.addItems([x[0] for x in QUALITY_CHOICES])
            self.quality_combo.setCurrentText(self.quality_label)
            qrow.addWidget(self.quality_combo)
            self.lbl_quality_hint = QtWidgets.QLabel("")
            qrow.addWidget(self.lbl_quality_hint, 1)
            l1.addLayout(qrow)
            self.plan_view = QtWidgets.QTextBrowser()
            self.plan_view.setOpenExternalLinks(False)
            l1.addWidget(self.plan_view, 1)
            prow = QtWidgets.QHBoxLayout()
            self.btn_back = QtWidgets.QPushButton("← Back")
            prow.addWidget(self.btn_back)
            prow.addStretch(1)
            self.btn_save = QtWidgets.QPushButton("Save selection")
            self.btn_start = QtWidgets.QPushButton("  Start Bake  ")
            self.btn_start.setDefault(True)
            prow.addWidget(self.btn_save)
            prow.addWidget(self.btn_start)
            l1.addLayout(prow)
            self.stack.addWidget(p1)
            # signals
            self.btn_auto.clicked.connect(self._auto_detect)
            self.btn_click.clicked.connect(lambda: self._set_tool("click"))
            self.btn_box.clicked.connect(lambda: self._set_tool("box"))
            self.btn_add_cand.clicked.connect(self._add_selected_candidate)
            self.cand_list.currentRowChanged.connect(self._candidate_selected)
            self.cand_list.itemDoubleClicked.connect(lambda it: self._add_selected_candidate())
            self.btn_remove.clicked.connect(self._remove_selected)
            self.btn_clear.clicked.connect(self._clear_all)
            self.chk_overlay.toggled.connect(lambda v: self._set_overlay(v))
            self.chk_green.toggled.connect(self._green_toggled)
            self.btn_mode_sep.clicked.connect(lambda: self._apply_screen_mode(False))
            self.btn_mode_key.clicked.connect(self._key_button_clicked)
            self.btn_force_key.clicked.connect(lambda: self._apply_screen_mode(True, hint=self._key_hint))
            self.btn_hint_none.clicked.connect(lambda: self._pick_hint("none"))
            self.btn_hint_chroma.clicked.connect(lambda: self._pick_hint("chroma"))
            self.btn_hint_subject.clicked.connect(lambda: self._pick_hint("subject"))
            self.btn_hint_pick.clicked.connect(self._next_hint_candidate)
            self.hint_frame_list.currentRowChanged.connect(self._hint_frame_selected)
            self.btn_hint_analyze.clicked.connect(lambda: self._analyze_hint_frame(int(self.hint_frame_spin.value())))
            self.chk_combined.toggled.connect(self._combined_toggled)
            self.chk_separate.toggled.connect(self._separate_toggled)
            self.obj_table.itemChanged.connect(self._obj_item_changed)
            self.obj_table.itemSelectionChanged.connect(self._obj_selection_changed)
            self.btn_next.clicked.connect(self._next)
            self.btn_back.clicked.connect(self._back)
            self.quality_combo.currentTextChanged.connect(self._quality_changed)
            self.btn_save.clicked.connect(lambda: self._finish(False))
            self.btn_start.clicked.connect(lambda: self._finish(True))
            self.btn_load_frame.clicked.connect(self._load_frame)
            self._update_quality_hint()
            self._set_tool("click")
            self.lbl_ref.setText("frame %d" % session.ref_frame)
            self.canvas_path = str(session.image_path or "")

        # ------------------------------------------------------------ busy/status
        def _busy_run(self, fn, status):
            if self._busy:
                return
            self._busy = True
            self.lbl_status1.setText(status)
            QtWidgets.QApplication.setOverrideCursor(Qt.WaitCursor)
            QtWidgets.QApplication.processEvents()
            try:
                return fn()
            except Exception as exc:
                QtWidgets.QMessageBox.warning(self, "Rotoist", str(exc))
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()
                self._busy = False
                QtWidgets.QApplication.processEvents()

        # ------------------------------------------------------------ refresh
        def _helper_note(self):
            r = session.init_result or {}
            prov = "CUDA" if "CUDAExecutionProvider" in (r.get("providers") or []) else "CPU (slow)"
            cls = "classifier ready" if r.get("classifier") else "no classifier (generic)"
            return "SAM %s · %s" % (prov, cls)

        def _chroma_info(self):
            info = session.green_screen_info or {}
            detected = bool(info.get("green_screen") or info.get("detected"))
            return detected, str(info.get("key") or "").lower(), float(info.get("fraction") or 0.0)

        def _refresh_all(self):
            gs_now = bool(session.use_green_screen)
            hint_subject_now = bool(gs_now and session.hint_mode == "subject")
            desired = str(session.image_path or "")
            if hint_subject_now and session.hint_preview_path and session.hint_frame != session.ref_frame and os.path.isfile(session.hint_preview_path):
                desired = str(session.hint_preview_path)
            if desired and desired != getattr(self, "canvas_path", ""):
                self.canvas.set_image(desired)
                self.canvas_path = desired
            self.canvas.set_objects(session.objects)
            self._refresh_table()
            detected, ckey, cfrac = self._chroma_info()
            gs = bool(session.use_green_screen)
            hint_on = session.hint_mode if gs else "none"
            hint_subject = bool(gs and hint_on == "subject")
            hint_tag = " + chroma hint" if hint_on == "chroma" else (" + subject hint" if hint_on == "subject" else "")
            if detected:
                ktxt = ckey if ckey in ("green", "blue") else "blue/green"
                self.lbl_chroma.setText("Chroma key detected: %s screen · ~%.0f%% of frame%s" % (ktxt, cfrac * 100.0, hint_tag))
                self.chroma_bar.setVisible(True)
                for b, v in ((self.btn_mode_sep, not gs), (self.btn_mode_key, gs)):
                    b.blockSignals(True)
                    b.setChecked(bool(v))
                    b.blockSignals(False)
            elif gs:
                # artist chose whole-frame keying manually although no chroma screen was auto-detected
                self.lbl_chroma.setText("Keying mode: whole frame with CorridorKey (no chroma screen auto-detected)%s" % hint_tag)
                self.chroma_bar.setVisible(True)
                for b, v in ((self.btn_mode_sep, False), (self.btn_mode_key, True)):
                    b.blockSignals(True)
                    b.setChecked(bool(v))
                    b.blockSignals(False)
            else:
                self.chroma_bar.setVisible(False)
            try:
                self.btn_force_key.setVisible((not detected) and (not gs))
            except Exception:
                pass
            hint_btns = {"none": self.btn_hint_none, "chroma": self.btn_hint_chroma, "subject": self.btn_hint_subject}
            for hname, hb in hint_btns.items():
                hb.blockSignals(True)
                hb.setChecked(bool(gs and hint_on == hname))
                hb.blockSignals(False)
            if gs:
                self._key_hint = hint_on if hint_on in ("none", "chroma", "subject") else "none"
            for _c, _v in ((self.chk_combined, bool(session.combined or gs)),
                           (self.chk_separate, bool(session.separate and not gs))):
                _c.blockSignals(True)
                _c.setChecked(_v)
                _c.blockSignals(False)
            self.chk_combined.setEnabled(not gs)
            self.chk_separate.setEnabled(not gs)
            self.lbl_step1.setText("<b>1. Key the screen (CorridorKey)</b>" if gs else "<b>1. Select objects</b>")
            self.lbl_keying.setVisible(gs)
            if gs and hint_on == "subject":
                self.lbl_keying.setText("Keying mode + auto subject hint — rough full-foreground mask (character, door, props; blue screen removed) guides CorridorKey keying; output is Combined only.")
            elif gs and hint_on == "chroma":
                self.lbl_keying.setText("Keying mode + auto chroma hint — CorridorKey is guided by a rough foreground hint from the screen colour; output is Combined only.")
            else:
                self.lbl_keying.setText("Keying mode — no objects needed. CorridorKey keys the whole frame; output is Combined only.")
            try:
                if gs and hint_on == "subject":
                    ho = session.hint_object or {}
                    if ho:
                        seed_txt = " \u00b7 seed frame %d" % int(ho.get("frame", session.hint_frame))
                        self.lbl_hint.setText("Auto hint subject: %s (%s, %.0f%%)%s" % (
                            ho.get("label", "subject"), ho.get("category", "object"),
                            100.0 * float(ho.get("confidence", 0.0) or 0.0), seed_txt))
                    else:
                        self.lbl_hint.setText("Auto hint subject: detecting.")
                    self.lbl_hint.setVisible(True)
                    self.btn_hint_pick.setVisible(True)
                    self.hint_frame_box.setVisible(True)
                    self._populate_hint_frames()
                    self._refresh_hint_review()
                elif gs and hint_on == "chroma":
                    self.lbl_hint.setText("Auto hint: rough foreground matte from the detected screen colour (CorridorKey refines it)")
                    self.lbl_hint.setVisible(True)
                    self.btn_hint_pick.setVisible(False)
                    self.hint_frame_box.setVisible(False)
                else:
                    self.lbl_hint.setVisible(False)
                    self.btn_hint_pick.setVisible(False)
                    self.hint_frame_box.setVisible(False)
            except Exception:
                pass
            if hint_subject and session.hint_object and session.hint_object.get("mask_file"):
                self.canvas.set_candidate_overlay(session.hint_object.get("mask_file"))
            else:
                self.canvas.set_candidate_overlay(None)
            if gs:
                self.cand_box.setVisible(False)
            self.obj_table.setEnabled(not gs)
            self.btn_auto.setEnabled(not gs)
            self.btn_click.setEnabled(not gs)
            self.btn_box.setEnabled(not gs)
            self.btn_add_cand.setEnabled(not gs)
            self.btn_remove.setEnabled(not gs)
            self.btn_clear.setEnabled(not gs)
            self._update_next_enabled()
            self._sync_refine_marks()
            self.lbl_status1.setText(self._helper_note())
            shown_w = int((session.init_result or {}).get("width", 0))
            shown_h = int((session.init_result or {}).get("height", 0))
            if hint_subject and session.hint_frame != session.ref_frame and session.hint_preview_path and os.path.isfile(session.hint_preview_path):
                self.lbl_ref.setText("showing hint seed frame %d · %dx%d  (selection reference frame %d)" % (
                    int(session.hint_frame), shown_w, shown_h, int(session.ref_frame)))
            else:
                self.lbl_ref.setText("frame %d · %dx%d" % (session.ref_frame, shown_w, shown_h))

        def _startup_flow(self):
            if self._busy:
                return
            detected, ckey, cfrac = self._chroma_info()
            if session.use_green_screen or session.objects:
                # existing saved selection (objects or screen-key mode): restore it, no question
                self._auto_detect_on_open()
                if session.use_green_screen:
                    if session.hint_mode == "subject" and session.hint_frame != session.ref_frame:
                        try:
                            session.ensure_hint_preview(hint_render)
                        except Exception:
                            pass
                    self._refresh_all()
                    ho = session.hint_object or {}
                    if session.hint_mode == "chroma":
                        self.lbl_status1.setText("Keying mode restored: CorridorKey guided by an automated chroma hint (no objects needed).")
                    elif session.hint_mode == "subject":
                        self.lbl_status1.setText("Keying mode restored: CorridorKey guided by an automated subject hint%s." % (
                            (" (%s)" % ho.get("label")) if ho else ""))
                    elif detected:
                        self.lbl_status1.setText("Keying mode restored: whole frame keyed with CorridorKey, no objects needed.")
                    else:
                        self.lbl_status1.setText("Keying mode restored: whole frame keyed with CorridorKey (no chroma screen auto-detected).")
                return
            if self.chroma_mode in ("key", "key_chroma", "key_subject"):
                # manual chroma keyer selector on the node: CorridorKey key screen (+ optional auto hint), no question
                hint = {"key": "none", "key_chroma": "chroma", "key_subject": "subject"}[self.chroma_mode]
                self._apply_screen_mode(True, from_prompt=True, hint=hint)
                return
            if self.chroma_mode == "objects":
                # manual separate-mattes selector: skip the chroma question even when a screen is detected
                self._auto_detect_on_open()
                return
            if detected and not self._chroma_prompt_done:
                self._chroma_prompt_done = True
                self._ask_chroma_choice()
                return
            self._auto_detect_on_open()

        def _ask_chroma_choice(self):
            detected, ckey, cfrac = self._chroma_info()
            ktxt = ckey if ckey in ("green", "blue") else "blue/green"
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle("Rotoist — Chroma key detected")
            box.setIcon(QtWidgets.QMessageBox.Question)
            box.setText("Chroma key background detected (%s screen, ~%.0f%% of the frame)." % (ktxt, cfrac * 100.0))
            box.setInformativeText("What do you want to do?\n(You can add a Chroma hint or Subject hint in the keying bar after choosing Key the screen.)")
            b_key = box.addButton("Key the screen (CorridorKey)", QtWidgets.QMessageBox.AcceptRole)
            b_sep = box.addButton("Separate mattes (select objects)", QtWidgets.QMessageBox.RejectRole)
            box.setDefaultButton(b_key)
            box.exec()
            keying = box.clickedButton() is b_key
            self._apply_screen_mode(keying, from_prompt=True)

        def _key_button_clicked(self):
            hint = self._key_hint if self._key_hint in ("none", "chroma", "subject") else self.default_hint
            self._apply_screen_mode(True, hint=hint)

        def _pick_hint(self, hint):
            """Hint buttons in the chroma bar: pick no / chroma / subject hint, entering keying mode if needed."""
            if self._busy:
                self._refresh_all()
                return
            hint = hint if hint in ("none", "chroma", "subject") else "none"
            if session.use_green_screen and session.hint_mode == hint:
                self._refresh_all()
                return
            self._apply_screen_mode(True, hint=hint)

        def _apply_screen_mode(self, keying, from_prompt=False, hint="none"):
            if self._busy:
                return
            keying = bool(keying)
            hint = hint if hint in ("none", "chroma", "subject") else "none"
            if (session.use_green_screen == keying) and (not from_prompt) and ((not keying) or (session.hint_mode == hint)):
                self._refresh_all()
                return
            session.set_green_screen(keying)
            session.set_hint_mode(hint if keying else "none")
            if keying:
                self._selected_oid = None
                self.cand_list.blockSignals(True)
                self.cand_list.clear()
                self.cand_list.blockSignals(False)
                self.cand_box.setVisible(False)
                self.canvas.set_candidate_overlay(None)
                self.canvas.set_refine_marks([])
                self._refresh_all()
                detected, ckey, cfrac = self._chroma_info()
                ktxt = (ckey if ckey in ("green", "blue") else "blue/green") if detected else ""
                if hint == "chroma":
                    self.lbl_status1.setText("Keying mode: %sCorridorKey guided by an automated chroma hint (no objects needed)." % (
                        ("%s screen detected — " % ktxt) if detected else "whole frame keyed with "))
                elif hint == "subject":
                    ho = session.hint_object or {}
                    self.lbl_status1.setText("Keying mode: %sCorridorKey guided by an automated subject hint%s." % (
                        ("%s screen detected — " % ktxt) if detected else "whole frame keyed with ",
                        (" (%s)" % ho.get("label")) if ho else ""))
                    if not ho:
                        self._auto_subject_hint()
                        return
                elif detected:
                    self.lbl_status1.setText("Keying mode: %s screen detected — whole frame keyed with CorridorKey, no objects needed." % ktxt)
                else:
                    self.lbl_status1.setText("Keying mode: whole frame keyed with CorridorKey (no chroma screen auto-detected).")
            else:
                self._refresh_all()
                if not session.objects and not session.candidates:
                    self._auto_detect()
                else:
                    self.lbl_status1.setText("Separate mattes: select the objects to extract (chroma background ignored).")

        def _auto_subject_hint(self):
            if self._busy or not session.use_green_screen:
                return
            ho = self._busy_run(lambda: session.auto_subject_hint(), "Building full-foreground hint (screen detection + foreground objects)...")
            if ho is None:
                # no candidate: fall back to the automated chroma hint so keying still works automatically
                session.set_hint_mode("chroma")
                self._refresh_all()
                self.lbl_status1.setText("Auto hint: no reliable foreground hint found - using automated chroma hint instead.")
                return
            self._refresh_all()
            warnings = session.hint_warnings or []
            m = ho.get("metrics") or {}
            extra = ""
            try:
                if m.get("reflection_fixed_frac"):
                    extra = " (%.1f%% screen-coloured reflection protected as foreground)" % (100.0 * float(m.get("reflection_fixed_frac")))
            except Exception:
                extra = ""
            self.lbl_status1.setText("Auto subject hint (full foreground preview): %s on frame %d%s - review the foreground overlay (character + door + props, blue screen removed); the bake computes this per frame." % (
                ho.get("label", "foreground"), int(ho.get("frame", session.hint_frame)), extra))
            if warnings:
                self.lbl_hint_warn.setText("Review: " + " ".join(warnings))

        def _next_hint_candidate(self):
            if self._busy or not session.use_green_screen or session.hint_mode != "subject":
                return
            ho = self._busy_run(lambda: session.next_subject_hint(), "Re-detecting full-foreground hint...")
            if ho is None:
                return
            self._refresh_all()
            self.lbl_status1.setText("Foreground hint re-detected on frame %d: %s (%s) - review the overlay." % (
                int(ho.get("frame", session.hint_frame)), ho.get("label", "foreground"), ho.get("category", "foreground")))

        def _populate_hint_frames(self):
            try:
                sugg = session.hint_frame_suggestions or session.suggest_hint_frames(5)
            except Exception:
                sugg = []
            self.hint_frame_list.blockSignals(True)
            self.hint_frame_list.clear()
            cur_row = -1
            seed_f = int(session.hint_object.get("frame", session.hint_frame)) if session.hint_object else int(session.hint_frame)
            for i, sg in enumerate(sugg):
                f = int(sg.get("frame", 0))
                tag = "suggested" if sg.get("recommended") else "candidate"
                cov = float(sg.get("coverage") or 0.0)
                txt = "f%d  %s  %s" % (f, ("screen %.0f%%" % (cov * 100.0)) if cov > 0 else sg.get("reason", ""), tag)
                it = QtWidgets.QListWidgetItem(txt)
                it.setData(Qt.UserRole, f)
                self.hint_frame_list.addItem(it)
                if f == seed_f:
                    cur_row = i
            if cur_row >= 0:
                self.hint_frame_list.setCurrentRow(cur_row)
            self.hint_frame_list.blockSignals(False)

        def _refresh_hint_review(self):
            ho = session.hint_object or {}
            frame_txt = "Seed frame: %d" % int(ho.get("frame", session.hint_frame)) if ho else "Seed frame: not analyzed"
            if ho:
                m = ho.get("metrics") or {}
                try:
                    area = 100.0 * float(m.get("area_frac") or 0.0)
                    if is_foreground_hint(ho):
                        frame_txt += " \u00b7 foreground covers %.1f%% of frame" % area
                        try:
                            sf = m.get("screen_frac")
                            if sf is not None:
                                frame_txt += " (screen ~%.1f%%)" % (100.0 * float(sf))
                            rf = m.get("reflection_fixed_frac")
                            if rf:
                                frame_txt += " \u00b7 %.1f%% reflection protected" % (100.0 * float(rf))
                        except Exception:
                            pass
                    else:
                        frame_txt += " \u00b7 mask covers %.1f%% of frame" % area
                except Exception:
                    pass
                if session.hint_confirmed:
                    frame_txt += " \u00b7 confirmed"
                else:
                    frame_txt += " \u00b7 review and Save / Start Bake to confirm"
            else:
                frame_txt += " - pick a suggested frame or use Box/Click on the image."
            self.lbl_hint_frame.setText(frame_txt)
            warns = list(session.hint_warnings or [])
            if warns:
                self.lbl_hint_warn.setText("Review: " + " ".join(warns))
                self.lbl_hint_warn.setVisible(True)
            elif ho and not session.hint_confirmed:
                self.lbl_hint_warn.setText("Review the hint mask overlay, then Save / Start Bake to confirm this seed frame.")
                self.lbl_hint_warn.setVisible(True)
            else:
                self.lbl_hint_warn.setText("")
                self.lbl_hint_warn.setVisible(False)
            try:
                self.hint_frame_spin.blockSignals(True)
                self.hint_frame_spin.setValue(int(ho.get("frame", session.hint_frame)) if ho else int(session.hint_frame))
                self.hint_frame_spin.blockSignals(False)
                self.hint_frame_list.blockSignals(True)
                seed_f = int(ho.get("frame", session.hint_frame)) if ho else -1
                for i in range(self.hint_frame_list.count()):
                    it = self.hint_frame_list.item(i)
                    if it is not None and int(it.data(Qt.UserRole)) == seed_f:
                        self.hint_frame_list.setCurrentRow(i)
                        break
                self.hint_frame_list.blockSignals(False)
            except Exception:
                pass

        def _hint_frame_selected(self, row):
            if self._busy or not session.use_green_screen or session.hint_mode != "subject":
                return
            it = self.hint_frame_list.item(row) if row >= 0 else None
            if it is None:
                return
            try:
                frame = int(it.data(Qt.UserRole))
            except Exception:
                return
            self._analyze_hint_frame(frame)

        def _analyze_hint_frame(self, frame):
            if self._busy or not session.use_green_screen or session.hint_mode != "subject":
                return
            try:
                frame = max(int(session.first), min(int(session.last), int(frame)))
            except Exception:
                return
            ho = self._busy_run(lambda: session.analyze_hint_frame(frame, hint_render), "Building full-foreground hint on frame %d (screen detection + foreground objects)..." % frame)
            if ho is None:
                self._refresh_all()
                self.lbl_status1.setText("Frame %d: no reliable foreground hint - try another suggested frame or Box/Click." % frame)
                return
            self._refresh_all()
            self.lbl_status1.setText("Foreground hint frame %d: %s (%s) - review the overlay (white = foreground to keep, black = blue/green screen), then Save / Start Bake." % (
                frame, ho.get("label", "foreground"), ho.get("category", "foreground")))

        def _sync_refine_marks(self):
            marks = []
            if session.use_green_screen and session.hint_mode == "subject":
                ho = session.hint_object or {}
                if self.canvas.tool == "click":
                    marks = ho.get("prompt_points") or []
                self.canvas.set_refine_marks(marks)
                return
            obj = session.get_object(self._selected_oid) if self._selected_oid is not None else None
            if obj and self.canvas.tool == "click":
                marks = obj.get("prompt_points") or []
            self.canvas.set_refine_marks(marks)

        def _refresh_table(self):
            keep = self._selected_oid
            self.obj_table.blockSignals(True)
            self.obj_table.setRowCount(0)
            ids = []
            select_row = -1
            for o in sorted(session.objects, key=lambda x: x["id"]):
                row = self.obj_table.rowCount()
                self.obj_table.insertRow(row)
                ids.append(int(o["id"]))
                if keep is not None and int(o["id"]) == int(keep):
                    select_row = row
                col = PALETTE[(int(o["id"]) - 1) % len(PALETTE)]
                it0 = QtWidgets.QTableWidgetItem("#%d" % o["id"])
                it0.setFlags(it0.flags() & ~Qt.ItemIsEditable)
                it0.setBackground(QtGui.QColor(col[0], col[1], col[2], 120))
                it0.setData(Qt.UserRole, o["id"])
                self.obj_table.setItem(row, 0, it0)
                it1 = QtWidgets.QTableWidgetItem(str(o.get("label", "object")))
                it1.setData(Qt.UserRole, o["id"])
                det_lab = o.get("detected_label") or ""
                if det_lab and det_lab != o.get("label") and det_lab != o.get("category"):
                    it1.setToolTip("detected ImageNet label: %s" % det_lab)
                self.obj_table.setItem(row, 1, it1)
                combo = QtWidgets.QComboBox()
                combo.addItems(CATEGORY_CHOICES)
                det = o.get("detected_category", o.get("category", "object"))
                cur = "auto" if str(o.get("category")) == str(det) else str(o.get("category"))
                combo.setCurrentText(cur if cur in CATEGORY_CHOICES else "auto")
                combo.currentTextChanged.connect(lambda txt, oid=o["id"]: self._type_changed(oid, txt))
                self.obj_table.setCellWidget(row, 2, combo)
                it3 = QtWidgets.QTableWidgetItem("%.0f%%" % (100.0 * float(o.get("confidence", 0.0))))
                it3.setFlags(it3.flags() & ~Qt.ItemIsEditable)
                it3.setToolTip("detected: %s%s" % (det, (" · ImageNet: %s" % det_lab) if det_lab else ""))
                self.obj_table.setItem(row, 3, it3)
            if select_row >= 0:
                self.obj_table.selectRow(select_row)
            elif keep is not None and ids:
                if int(keep) not in ids:
                    self._selected_oid = None
            self.obj_table.blockSignals(False)

        def _obj_selection_changed(self):
            try:
                rows = sorted({i.row() for i in self.obj_table.selectedIndexes()})
                if rows:
                    it = self.obj_table.item(rows[0], 0)
                    self._selected_oid = int(it.data(Qt.UserRole)) if it is not None else None
                else:
                    self._selected_oid = None
            except Exception:
                self._selected_oid = None
            self._sync_refine_marks()

        def _update_next_enabled(self):
            has_obj = bool(session.objects) or session.use_green_screen
            has_out = (session.combined or session.separate) if not session.use_green_screen else session.combined
            if not session.use_green_screen:
                has_out = (self.chk_combined.isChecked() or self.chk_separate.isChecked())
            self.btn_next.setEnabled(bool(has_obj and has_out))

        # ------------------------------------------------------------ tool / canvas
        def _set_tool(self, t):
            self.canvas.tool = t
            if t == "click":
                self.btn_click.setChecked(True)
            elif t == "box":
                self.btn_box.setChecked(True)
            self._sync_refine_marks()
            self.canvas.update()

        def _set_overlay(self, v):
            self.canvas.show_overlay = bool(v)
            self.canvas.update()

        def _canvas_object(self, kind, *coords):
            if session.use_green_screen:
                if session.hint_mode != "subject":
                    return
                ho = None
                mode_add = True
                if kind == "click":
                    ho = self._busy_run(lambda: session.segment_hint_point(coords[0], coords[1]),
                                        "Adding foreground object region to hint (SAM)...")
                elif kind == "box":
                    ho = self._busy_run(lambda: session.segment_hint_box(coords[0], coords[1], coords[2], coords[3]),
                                        "Adding foreground box region to hint (SAM)...")
                elif kind == "refine":
                    mode_add = bool(coords[2])
                    ho = self._busy_run(lambda: session.refine_hint(coords[0], coords[1], mode_add),
                                        "Adding foreground region to hint..." if mode_add else "Removing foreground region from hint...")
                if ho is not None:
                    self._refresh_all()
                    self.lbl_status1.setText("Foreground hint %s on frame %d: foreground %.1f%% of frame - review and Save / Start Bake." % (
                        "added" if mode_add else "removed", int(ho.get("frame", session.hint_frame)),
                        100.0 * float((ho.get("metrics") or {}).get("area_frac") or 0.0)))
                else:
                    self._refresh_all()
                return
            if kind == "refine":
                pos = bool(coords[2])
                if self._selected_oid is None or session.get_object(self._selected_oid) is None:
                    self.lbl_status1.setText("Select an object row first, then Shift+click to add a point or Alt+click to subtract one.")
                    return
                obj = self._busy_run(lambda: session.refine_object(self._selected_oid, coords[0], coords[1], pos),
                                     "Refining mask with SAM…")
                self._refresh_all()
                if obj is not None:
                    self._selected_oid = obj["id"]
                    self._show_candidates("Other mask levels for this refinement — pick one + Add to replace #%d" % obj["id"], select_first=False)
                    self._refresh_table()
                    self._sync_refine_marks()
                    self.lbl_status1.setText("Refined #%d with %s point (%d point%s): %s (%s)" % (
                        obj["id"], "add" if pos else "subtract", len(obj.get("prompt_points") or []),
                        "" if len(obj.get("prompt_points") or []) == 1 else "s",
                        obj.get("label", "object"), obj.get("category", "object")))
                return
            obj = None
            if kind == "click":
                obj = self._busy_run(lambda: session.segment_point(coords[0], coords[1]), "Segmenting with SAM…")
            elif kind == "box":
                obj = self._busy_run(lambda: session.segment_box(coords[0], coords[1], coords[2], coords[3]), "Segmenting with SAM…")
            if obj is not None:
                self._selected_oid = obj["id"]
            self._refresh_all()
            if obj is None:
                self._show_candidates("Candidates")
                return
            if session.candidates:
                self._show_candidates("Other mask levels for this %s — pick one + Add to replace #%d" % (kind, obj["id"]), select_first=False)
                self.lbl_status1.setText("Added #%d %s (%s) — if this is only part of the object, pick another mask level below and press Add" % (
                    obj["id"], obj.get("label", "object"), obj.get("category", "object")))
            else:
                self._show_candidates("Candidates")
                self.lbl_status1.setText("Added #%d %s (%s)" % (obj["id"], obj.get("label", "object"), obj.get("category", "object")))

        # ------------------------------------------------------------ candidates
        def _candidate_item_text(self, c):
            return "[%d] %s · %s %.0f%% · area %.0f%%" % (
                c.get("id", 0), c.get("label", "object"), c.get("category", "object"),
                100.0 * float(c.get("confidence", 0.0)), 100.0 * float((c.get("metrics") or {}).get("area_frac", 0.0)))

        def _show_candidates(self, title, select_first=False):
            self._cand_title = title
            self.cand_list.blockSignals(True)
            self.cand_list.clear()
            for c in session.candidates:
                it = QtWidgets.QListWidgetItem(self._candidate_item_text(c))
                it.setData(Qt.UserRole, c.get("id"))
                self.cand_list.addItem(it)
            self.cand_list.blockSignals(False)
            if session.candidates:
                self.cand_box.setTitle("%s (%d)" % (title, len(session.candidates)))
                self.cand_box.setVisible(True)
                if select_first:
                    self.cand_list.setCurrentRow(0)
                else:
                    self.cand_list.setCurrentRow(-1)
                    self.canvas.set_candidate_overlay(None)
            else:
                self.cand_box.setTitle(title)
                self.cand_box.setVisible(False)
                self.canvas.set_candidate_overlay(None)

        def _auto_detect_on_open(self):
            if self._busy or session.use_green_screen:
                return
            if session.candidates:
                return
            if session.objects:
                return      # existing saved selection: don't churn the candidate list/timer on open
            self._auto_detect()

        def _auto_detect(self):
            if self._busy or session.use_green_screen:
                return
            cands = self._busy_run(lambda: session.auto_detect(5, 10), "Auto-detecting objects (SAM 3.1 proposals)…")
            if cands is None:
                return
            self._show_candidates("Auto-detected candidates", select_first=True)
            if not session.candidates:
                self.lbl_status1.setText("Auto-detect found no candidates — use Click or Box instead")
            self._update_next_enabled()

        def _candidate_selected(self, row):
            if row < 0 or row >= len(session.candidates):
                self.canvas.set_candidate_overlay(None)
                return
            c = session.candidates[row]
            self.canvas.set_candidate_overlay(c.get("mask_file", ""))
            self.lbl_status1.setText("Candidate %s: %s (%s, %.0f%%) — press Add selected candidate" % (
                c.get("id"), c.get("label"), c.get("category"), 100.0 * float(c.get("confidence", 0.0))))

        def _add_selected_candidate(self):
            row = self.cand_list.currentRow()
            if row < 0 or row >= len(session.candidates):
                return
            try:
                cand = session.candidates[row]
                rid = cand.get("replace_id")
                if rid is not None and session.get_object(int(rid)) is not None:
                    ob = session.replace_object_candidate(int(rid), cand)
                    msg = "Replaced #%d with %s (%s) — %s" % (ob["id"], ob.get("label", "object"), ob.get("category", "object"), ob.get("source", ""))
                else:
                    ob = session.add_candidate(cand)
                    msg = "Added #%d %s (%s)" % (ob["id"], ob.get("label", "object"), ob.get("category", "object"))
                self._selected_oid = ob["id"]
                session.candidates.pop(row)
            except Exception as exc:
                QtWidgets.QMessageBox.warning(self, "Rotoist", str(exc))
                return
            self._show_candidates(self._cand_title, select_first=False)   # no auto-preview; canvas shows the chosen result
            self._refresh_all()
            self.lbl_status1.setText(msg + (" — choose another level below if needed" if session.candidates else ""))

        # ------------------------------------------------------------ objects / outputs
        def _obj_item_changed(self, item):
            if item.column() != 1:
                return
            oid = item.data(Qt.UserRole)
            try:
                oid = int(oid)
            except Exception:
                return
            session.update_object(oid, label=item.text())

        def _type_changed(self, oid, txt):
            session.update_object(oid, category=txt)

        def _combined_toggled(self, v):
            if not v and not self.chk_separate.isChecked():
                self.chk_combined.blockSignals(True)
                self.chk_combined.setChecked(True)
                self.chk_combined.blockSignals(False)
                return
            session.set_outputs(combined=bool(v))
            self._update_next_enabled()

        def _separate_toggled(self, v):
            if session.use_green_screen:
                return
            if not v and not self.chk_combined.isChecked():
                self.chk_separate.blockSignals(True)
                self.chk_separate.setChecked(True)
                self.chk_separate.blockSignals(False)
                return
            session.set_outputs(separate=bool(v))
            self._update_next_enabled()

        def _remove_selected(self):
            rows = sorted({i.row() for i in self.obj_table.selectedIndexes()}, reverse=True)
            if not rows:
                return
            for r in rows:
                it = self.obj_table.item(r, 0)
                if it is not None:
                    oid = int(it.data(Qt.UserRole))
                    session.remove_object(oid)
                    if self._selected_oid == oid:
                        self._selected_oid = None
            self._refresh_all()

        def _clear_all(self):
            session.clear_objects()
            self._selected_oid = None
            self.cand_list.clear()
            self.cand_box.setVisible(False)
            self.canvas.set_candidate_overlay(None)
            self.canvas.set_refine_marks([])
            self._refresh_all()

        def _green_toggled(self, v):
            session.set_green_screen(v)
            self._refresh_all()

        # ------------------------------------------------------------ frame / step 2
        def _load_frame(self):
            if self._busy:
                return
            frame = int(self.frame_spin.value())
            if frame == session.ref_frame:
                return
            if session.objects:
                r = QtWidgets.QMessageBox.question(self, "Rotoist", "Changing the reference frame clears the current selection. Continue?")
                if r != QtWidgets.QMessageBox.Yes:
                    self.frame_spin.setValue(int(session.ref_frame))
                    return
            def do():
                self.lbl_status1.setText("Rendering reference frame %d…" % frame)
                QtWidgets.QApplication.processEvents()
                session.change_reference_frame(frame, on_render_reference)
                session.start()
            self._busy_run(do, "Loading reference frame %d…" % frame)
            self.canvas.set_image(session.image_path)
            self._refresh_all()

        def _next(self):
            if not ((session.combined or session.separate) and (session.objects or session.use_green_screen)):
                QtWidgets.QMessageBox.information(self, "Rotoist", "Select at least one object (or green-screen key) and at least one matte output.")
                return
            self.stack.setCurrentIndex(1)
            self._refresh_plan()

        def _back(self):
            self.stack.setCurrentIndex(0)
            self._refresh_all()

        def _update_quality_hint(self):
            q = self.quality_combo.currentText()
            hints = {
                "Rough": "fast rough result: no auto-probe, no CorridorKey; good for previews",
                "Standard": "production default: auto preset; targeted auto-probe when useful; CorridorKey on sequences when it helps",
                "Best": "best matte: broader automatic preset probe; ViTMatte Base + hair/guide + CorridorKey where beneficial",
            }
            self.lbl_quality_hint.setText(hints.get(q, ""))

        def _quality_changed(self, txt):
            self.quality_label = txt
            self._update_quality_hint()
            if self.stack.currentIndex() == 1:
                self._refresh_plan()

        def _refresh_plan(self):
            pl, sel = session.build_plan(self.quality_combo.currentText(), session.frame_count)
            self._current_plan = pl
            self._current_selection = sel
            if not pl.get("ok"):
                self.plan_view.setHtml("<p style='color:#c00'><b>Cannot plan:</b> %s</p>" % pl.get("error", "error"))
                self.btn_start.setEnabled(False)
                return
            self.btn_start.setEnabled(True)
            q = self.quality_combo.currentText()
            html = ["<h3>Auto plan — %s</h3>" % q]
            outs = pl.get("outputs") or {}
            onames = []
            if outs.get("combined"):
                onames.append("Combined matte")
            if outs.get("separate"):
                onames.append("Separate matte per object")
            html.append("<p><b>Quality:</b> %s &nbsp;·&nbsp; <b>Outputs:</b> %s</p>" % (q, ", ".join(onames)))
            try:
                hist = []
                hp = session.cache + "/analysis/timing_history.json"
                if os.path.isfile(hp):
                    with open(hp, encoding="utf-8") as f:
                        hist = json.load(f)
                est_txt = rotoist_plan.format_estimate(rotoist_plan.estimate_plan_seconds(pl, hist if isinstance(hist, list) else []))
                if est_txt:
                    html.append("<p><b>Estimated bake:</b> %s</p>" % est_txt)
            except Exception:
                pass
            html.append("<table border='1' cellspacing='0' cellpadding='5' width='100%'>")
            html.append("<tr><th>Object</th><th>Type</th><th>Auto-chosen pipeline</th><th>Reason</th><th>Output files</th></tr>")
            for o in pl.get("objects", []):
                outs_txt = []
                if outs.get("combined"):
                    outs_txt.append("out/combined/combined.####.exr")
                if outs.get("separate") and o.get("green_screen") is not True:
                    outs_txt.append(o.get("final_output_rel", ""))
                at = o.get("auto_tune") or {}
                if at.get("enabled") and at.get("candidates"):
                    tune_txt = "auto-probe: %d preset%s (best selected automatically)" % (
                        len(at["candidates"]), "" if len(at["candidates"]) == 1 else "s")
                else:
                    tune_txt = "auto preset (no probe needed)"
                html.append("<tr><td><b>%s</b> (#%d)</td><td>%s</td><td>%s</td><td>%s<br><span style='color:#555'>%s</span></td><td>%s</td></tr>" % (
                    o.get("label", "object"), int(o.get("id", 0)), o.get("category", ""), o.get("pipeline_label", ""),
                    o.get("reason", ""), tune_txt, "<br>".join(outs_txt) if outs_txt else "-"))
            html.append("</table>")
            if pl.get("ck_passes"):
                html.append("<p><b>CorridorKey passes:</b> %d</p>" % pl.get("ck_passes"))
            if pl.get("green_screen") and (pl.get("hint") == "subject") and sel.get("hint_object"):
                ho = sel.get("hint_object") or {}
                try:
                    harea = 100.0 * float((ho.get("metrics") or {}).get("area_frac") or 0.0)
                except Exception:
                    harea = 0.0
                html.append("<p><b>Foreground hint (subject hint):</b> frame %s &nbsp;\u00b7&nbsp; foreground %.1f%% of frame &nbsp;\u00b7&nbsp; %s</p>" % (
                    ho.get("frame", session.hint_frame), harea, "confirmed" if ho.get("confirmed") else "will be confirmed on Save / Start Bake"))
                ws = ho.get("warnings") or session.hint_warnings or []
                if ws:
                    html.append("<p style='color:#b06000'><b>Hint review:</b> %s</p>" % " ".join(str(w) for w in ws))
            for n in pl.get("notes", []):
                html.append("<p style='color:#444'>Note: %s</p>" % n)
            for w in pl.get("warnings", []):
                html.append("<p style='color:#b06000'><b>Warning:</b> %s</p>" % w)
            html.append("<p style='color:#555'>Cache: %s<br>Reference frame: %d &nbsp;·&nbsp; Frames: %d</p>" % (session.cache, session.ref_frame, session.frame_count))
            self.plan_view.setHtml("".join(html))

        def _finish(self, start_bake):
            if self._busy:
                return
            try:
                pl, sel = session.build_plan(self.quality_combo.currentText(), session.frame_count)
                if not pl.get("ok"):
                    raise RuntimeError(pl.get("error", "invalid selection"))
                saved = session.save(plan=pl, quality_label=self.quality_combo.currentText())
                self.result_data = {
                    "selection": saved, "plan": pl, "quality": self.quality_combo.currentText(),
                    "start_bake": bool(start_bake), "ref_frame": int(session.ref_frame),
                }
                if on_save:
                    on_save(self.result_data)
                self.accept()
            except Exception as exc:
                QtWidgets.QMessageBox.warning(self, "Rotoist", str(exc))

    dlg = Dialog()
    try:
        ok = dlg.exec()
        return dlg.result_data if ok else None
    finally:
        session.close()


def _dummy():  # keep linter quiet; open_dialog returns None when cancelled
    return None
