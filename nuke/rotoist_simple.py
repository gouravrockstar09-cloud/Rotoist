"""Rotoist — simple cache-folder-first Group node (new primary workflow).

Connect a plate -> set a cache folder -> Select objects (own Selector window) -> Quality (Rough/Standard/Best)
-> Run Rotoist. The node renders its plate range into <cache>/plate, lets the planner choose refiners per object,
drives the hidden native Rotoist OFX engine node (one job per selected object) and writes only the requested mattes
under <cache>/out (combined and/or per object). Outputs are read back through a cache-backed Read/Switch.

UX pattern follows the CorridorKey 2.0 Nuke plugin (Group node, required cache folder, internal Write + hidden state,
cache-backed Read, Create Reads). Implementation is Rotoist's own and uses the Rotoist data model/planner.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback

import nuke

try:
    import rotoist_plan
    import rotoist_selector
except Exception:
    _here = os.path.dirname(os.path.abspath(__file__))
    if _here not in sys.path:
        sys.path.insert(0, _here)
    import rotoist_plan
    import rotoist_selector

_HERE = os.path.dirname(os.path.abspath(__file__))
_JOBS = {}
_APPLYING = False

QUALITY_LABELS = ["Rough", "Standard", "Best"]
# manual chroma keyer selector on the node panel
CHROMA_KEYER_LABELS = ["Auto (detect)", "CorridorKey (key screen)", "CorridorKey + chroma hint",
                       "CorridorKey + subject hint", "Separate mattes"]
CHROMA_KEYER_TOOLTIP = (
    "Manual chroma keyer selector. Auto (detect): when a green/blue screen is detected the Selector asks whether to "
    "key the screen (CorridorKey) or select separate mattes. CorridorKey (key screen): use Rotoist as a chroma keyer — "
    "the whole frame is keyed with CorridorKey without hints (Combined matte only); Selector opens in keying mode and "
    "Run Rotoist keys directly. CorridorKey + chroma hint: CorridorKey is guided by an automated rough foreground hint "
    "computed per frame from the detected screen colour. CorridorKey + subject hint: CorridorKey keys the screen guided "
    "by a reviewed rough FULL-FOREGROUND hint (character, door, props and everything else that is not blue/green screen; "
    "screen-colour reflections on foreground surfaces are protected; no ViTMatte object matte). Keying modes "
    "auto-detect the frames containing the screen and compute only that keying range. Separate mattes: never key, "
    "always select objects.")
_CHROMA_KEYER_MODES = {
    "auto": "auto", "auto (detect)": "auto", "detect": "auto",
    "corridorkey (key screen)": "key", "corridorkey": "key", "key": "key", "key screen": "key",
    "key screen (corridorkey)": "key", "screen key": "key",
    "corridorkey + chroma hint": "key_chroma", "chroma hint": "key_chroma", "key_chroma": "key_chroma",
    "corridorkey + subject hint": "key_subject", "subject hint": "key_subject", "key_subject": "key_subject",
    "separate mattes": "objects", "separate": "objects", "objects": "objects",
}
_MODE_TO_HINT = {"key": "none", "key_chroma": "chroma", "key_subject": "subject"}
_HINT_TO_MODE = {"none": "key", "chroma": "key_chroma", "subject": "key_subject"}
_HINT_TO_LABEL = {"none": "CorridorKey (key screen)", "chroma": "CorridorKey + chroma hint",
                  "subject": "CorridorKey + subject hint"}


def _is_key_mode(mode):
    return mode in _MODE_TO_HINT


def _hint_for_mode(mode):
    return _MODE_TO_HINT.get(mode, "none")


def _chroma_keyer_mode(node):
    """Manual chroma keyer mode from the node selector: 'auto' | 'key' | 'key_chroma' | 'key_subject' | 'objects'."""
    try:
        k = node.knob("chroma_keyer")
        raw = str(k.value() if k is not None else "auto").strip().lower()
    except Exception:
        raw = "auto"
    return _CHROMA_KEYER_MODES.get(raw, "auto")


def _set_chroma_keyer_label(node, label):
    """Set the chroma keyer selector without triggering knob_changed side effects."""
    global _APPLYING
    try:
        k = node.knob("chroma_keyer")
        if k is None or label not in CHROMA_KEYER_LABELS:
            return
        prev = _APPLYING
        _APPLYING = True
        try:
            k.setValue(label)
        finally:
            _APPLYING = prev
    except Exception:
        pass


def _manual_keying_selection(node, first, last, existing=None, hint="none"):
    """Whole-frame CorridorKey keying selection (no objects) for the manual chroma keyer mode."""
    first, last = int(first), int(last)
    hint = hint if hint in ("none", "chroma", "subject") else "none"
    rf = None
    hint_obj = None
    if isinstance(existing, dict) and (existing.get("green_screen") or {}).get("enabled"):
        try:
            rf = int(existing.get("reference_frame"))
        except Exception:
            rf = None
        if hint == "subject" and existing.get("hint_object"):
            hint_obj = existing.get("hint_object")
    if rf is None or not (first <= rf <= last):
        vf = _viewer_current_frame(node, first, last)
        if vf is not None:
            rf = vf
        else:
            try:
                rf = int(node["ref_frame"].value() or first)
            except Exception:
                rf = first
            rf = max(first, min(last, int(rf)))
    sel = {"version": 1, "reference_frame": int(rf),
           "green_screen": {"enabled": True, "key": "auto", "hint": hint},
           "outputs": {"combined": True, "separate": False}, "objects": []}
    if hint_obj:
        sel["hint_object"] = hint_obj
    return sel


def _selection_hint(selection):
    gs = (selection or {}).get("green_screen") or {}
    if not gs.get("enabled"):
        return "none"
    h = str(gs.get("hint") or "none").strip().lower()
    return h if h in ("none", "chroma", "subject") else "none"


def _chroma_keyer_status_text(mode, rf):
    hint = _hint_for_mode(mode)
    if hint == "chroma":
        return ("chroma keyer: CorridorKey + chroma hint — whole frame keyed with CorridorKey guided by an automated "
                "chroma hint (reference frame %d); press Run Rotoist" % int(rf))
    if hint == "subject":
        return ("chroma keyer: CorridorKey + subject hint - CorridorKey keys the screen guided by a rough full-foreground "
                "hint (reference frame %d); review/confirm the foreground hint seed frame in Selector (Run Rotoist opens it before baking)" % int(rf))
    return ("chroma keyer: CorridorKey (key screen) — whole frame keyed, no objects needed (reference frame %d); "
            "press Run Rotoist" % int(rf))


# ---------------------------------------------------------------- auto keying range / subject hint helpers
_PROBE_DETECT_CODE = (
    "import sys, json\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import numpy as np\n"
    "from PIL import Image\n"
    "import rotoist_analysis as A\n"
    "out = []\n"
    "for p in sys.argv[2:]:\n"
    "    try:\n"
    "        im = Image.open(p).convert('RGB')\n"
    "        info = A._detect_green_screen(np.asarray(im, dtype=np.uint8))\n"
    "        out.append({'detected': bool(info.get('detected')), 'key': info.get('key'), "
    "'candidate_key': info.get('candidate_key'), 'fraction': float(info.get('fraction', 0.0))})\n"
    "    except Exception:\n"
    "        out.append(None)\n"
    "print(json.dumps(out))\n"
)


def _detect_pngs(paths):
    """Run the Python chroma detector on PNG files in one refenv python subprocess."""
    if not paths:
        return []
    py = _python_exe()
    if not py or not os.path.isfile(py):
        return [None] * len(paths)
    cmd = [py, "-X", "utf8", "-c", _PROBE_DETECT_CODE, _program_root() + "/engine"] + list(paths)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=_subprocess_env(), timeout=180)
        if r.returncode != 0:
            return [None] * len(paths)
        lines = [ln for ln in (r.stdout or "").splitlines() if ln.strip()]
        data = json.loads(lines[-1])
        return data if isinstance(data, list) and len(data) == len(paths) else [None] * len(paths)
    except Exception:
        return [None] * len(paths)


def _render_probe_frame(node, frame):
    """Fast downscaled probe frame (Write_probe) for the coarse keying-range scan; falls back to Write_ref."""
    cache = _cache_dir(node)
    outdir = cache + "/analysis/range_probe"
    os.makedirs(outdir, exist_ok=True)
    p = outdir + "/probe.%06d.png" % int(frame)
    wp = _inner(node, "Write_probe")
    proxy_was_on = _proxy_state()
    if proxy_was_on:
        _set_proxy(False)
    try:
        if wp is not None:
            node["rendering_ref"].setValue(1)
            try:
                nuke.execute(wp, int(frame), int(frame), 1)
            finally:
                try:
                    node["rendering_ref"].setValue(0)
                except Exception:
                    pass
            if os.path.isfile(p):
                return p
        # older saved nodes without the internal probe writer: full-res reference render, copied to the probe path
        png = render_reference(node, int(frame))
        try:
            shutil.copyfile(png, p)
            return p
        except Exception:
            return png
    finally:
        if proxy_was_on:
            _set_proxy(True)


def _probe_screen_samples(node, cache, first, last):
    """Coarse screen window: sample evenly spaced downscaled frames, detect screen colour, return (wf, wl, info)."""
    first, last = int(first), int(last)
    n = last - first + 1
    if n <= 12:
        return first, last, {"samples": [], "skipped": "short range"}
    ns = 9
    frames = sorted(set(int(round(first + i * (last - first) / float(ns - 1))) for i in range(ns)))
    okf, paths = [], []
    for i, f in enumerate(frames):
        _status(node, "scanning chroma keying range: probe frame %d (%d/%d)\u2026" % (f, i + 1, len(frames)))
        _ui_pump()
        try:
            p = _render_probe_frame(node, f)
        except Exception:
            p = None
        if p and os.path.isfile(p):
            okf.append(f); paths.append(p)
    if not paths:
        return first, last, {"samples": [], "error": "no probe frames"}
    res = _detect_pngs(paths)
    det = [f for f, r in zip(okf, res) if r and r.get("detected")]
    info = {"samples": [{"frame": f, "detected": bool(r and r.get("detected")),
                         "key": (r or {}).get("key") or ((r or {}).get("candidate_key") or "")}
                        for f, r in zip(okf, res)]}
    if not det:
        info["result"] = "no screen in probe samples"
        return first, last, info
    if len(det) == len(okf):
        info["result"] = "screen in all probe samples"
        return first, last, info
    step = (last - first) / float(ns - 1)
    wf = max(first, int(round(min(det) - step)))
    wl = min(last, int(round(max(det) + step)))
    info["result"] = "coarse window %d..%d" % (wf, wl)
    return int(wf), int(wl), info


# bump when chroma detection rules change so cached keying ranges are recomputed instead of reused
KEYING_DETECTOR_VERSION = 2


def _keying_range_path(cache):
    return cache + "/analysis/keying_range.json"


def _load_keying_range(cache):
    try:
        with open(_keying_range_path(cache), "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def _save_keying_range(cache, data):
    try:
        os.makedirs(cache + "/analysis", exist_ok=True)
        with open(_keying_range_path(cache), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
    except Exception:
        pass


def _is_foreground_hint(ho):
    src = str((ho or {}).get("source") or "").strip().lower()
    if not (src.startswith("foreground") or str((ho or {}).get("label") or "").strip().lower() == "foreground"):
        return False
    # v2 = chroma base foreground + object-verified reflection protection mask (v1 marked all smaller screen comps foreground)
    try:
        return int((ho or {}).get("protection_version", 0) or 0) >= 2
    except Exception:
        return False


def _subject_hint_ready(cache, selection):
    ho = (selection or {}).get("hint_object") or {}
    # Only the full-foreground keying hint is valid now; older SAM object/body-part subject hints are re-generated.
    if not _is_foreground_hint(ho):
        return False
    rel = str(ho.get("mask_rel") or "").replace("\\", "/")
    return bool(ho) and bool(rel) and os.path.isfile(cache + "/" + rel)


def _subject_hint_confirmed(cache, selection):
    """True only after the artist confirmed the seed in the Selector (or a headless auto-run stored it)."""
    if not _subject_hint_ready(cache, selection):
        return False
    ho = (selection or {}).get("hint_object") or {}
    return bool(ho.get("confirmed", False))


def _ensure_subject_hint(node, cache, selection, first, last, ref_frame):
    """Build the rough full-foreground subject hint for keying (screen detection + foreground objects). Returns (selection, ok)."""
    if _subject_hint_ready(cache, selection):
        return selection, True
    _status(node, "auto subject hint: building full-foreground hint on reference frame %d (screen detection + foreground objects)\u2026" % int(ref_frame), log=True)
    _ui_pump()
    try:
        eng = _inner(node, "Engine")
        if eng is not None and eng.knob("Release_models") is not None:
            eng.knob("Release_models").execute()
    except Exception:
        pass
    ho = None
    try:
        png = render_reference(node, int(ref_frame))
        sess = rotoist_selector.SelectionSession(
            cache=cache, analysis_dir=cache + "/analysis", image_path=png, models_dir=_models_dir(),
            python_exe=_python_exe(), helper_script=_helper_script(), ref_frame=int(ref_frame),
            first=int(first), last=int(last), frame_count=max(1, int(last) - int(first) + 1),
            ck_available=_ck_available(), existing_selection=None, log_path=cache + "/logs/analysis_stderr.log",
            nuke_dir=_nuke_dir(), render_reference=lambda f: render_reference(node, f))
        try:
            sess.start()
            ho = sess.auto_subject_hint()
        finally:
            sess.close()
    except Exception as exc:
        _status(node, "auto subject hint failed (%s) \u2014 falling back to auto chroma hint" % exc, log=True)
        ho = None
    if not ho or not os.path.isfile(str(ho.get("mask_file") or "")):
        return selection, False
    dst_rel = "analysis/selection/hint_subject.png"
    dst = cache + "/" + dst_rel
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(ho["mask_file"], dst)
    except Exception:
        return selection, False
    protect_rel = ""
    psrc = str(ho.get("protect_mask_file") or "")
    if psrc and os.path.isfile(psrc):
        pdst_rel = "analysis/selection/hint_subject_protect.png"
        pdst = cache + "/" + pdst_rel
        try:
            os.makedirs(os.path.dirname(pdst), exist_ok=True)
            if os.path.normcase(os.path.abspath(psrc)) != os.path.normcase(os.path.abspath(pdst)):
                shutil.copyfile(psrc, pdst)
            protect_rel = pdst_rel
        except Exception:
            protect_rel = ""
    hint_obj = {"label": str(ho.get("label") or "foreground"), "category": str(ho.get("category") or "foreground"),
                "confidence": float(ho.get("confidence") or 1.0), "metrics": ho.get("metrics") or {},
                "detected_category": str(ho.get("detected_category") or ho.get("category") or "foreground"),
                "detected_label": str(ho.get("detected_label") or ho.get("label") or "foreground"),
                "mask_rel": dst_rel, "source": str(ho.get("source") or "foreground_hint"),
                "protection_version": int(ho.get("protection_version", 2) or 2),
                "protect_rel": protect_rel,
                "frame": int(ref_frame), "confirmed": True}
    try:
        hint_obj["warnings"] = rotoist_selector.hint_warnings(hint_obj, int(ref_frame), int(first), int(last))
    except Exception:
        hint_obj["warnings"] = []
    selection.setdefault("green_screen", {})["hint"] = "subject"
    selection["hint_object"] = hint_obj
    extra = (" [review: %s]" % " ".join(hint_obj["warnings"])) if hint_obj.get("warnings") else ""
    _status(node, "auto subject hint: %s (%s) full-foreground hint on frame %d \u2014 CorridorKey keys the screen with this foreground guide%s" % (
        hint_obj["label"], hint_obj["category"], int(ref_frame), extra), log=True)
    return selection, True


def _scan_keying_range(node, job):
    """Exact chroma scan (rotoist_cli scan-chroma) over the cached plate window -> restrict engine/CK to the span."""
    cli = _cli_path()
    cache, plan, selection = job["cache"], job["plan"], job["selection"]
    pf, pl = int(job["plate_first"]), int(job["plate_last"])
    nf, nl = int(job["node_first"]), int(job["node_last"])
    pat = cache + "/plate/plate.%06d.exr"
    _status(node, "scanning chroma keying range: frames %d..%d\u2026" % (pf, pl), log=True)
    _ui_pump()
    data = None
    if os.path.isfile(cli):
        try:
            cmd = [cli, "scan-chroma", "--sequence", pat, "--first", str(pf), "--last", str(pl)]
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               env=_subprocess_env(), timeout=600)
            lines = [ln for ln in (r.stdout or "").splitlines() if ln.strip()]
            if r.returncode == 0 and lines:
                data = json.loads(lines[-1])
        except Exception:
            data = None
    span = (data or {}).get("keying_range")
    key = str((data or {}).get("key") or "")
    det_frames = list((data or {}).get("detected_frames") or [])
    if span:
        kf, kl = int(span["first"]), int(span["last"])
        kf, kl = max(nf, min(nl, kf)), max(nf, min(nl, kl))
        if kl < kf:
            span = None
    if not span:
        # no screen found in the cached window: make sure the full node range is cached and key full range (warning)
        if pf != nf or pl != nl:
            job["plate_first"], job["plate_last"] = nf, nl
            _render_plate(node, nf, nl)
            job["plate_total"] = nl - nf + 1
            job["plate_done"] = job["plate_total"]
        kf, kl = nf, nl
        _status(node, "chroma keying range: no screen detected in frames %d..%d \u2014 keying full range %d..%d" % (pf, pl, nf, nl), log=True)
        frames = []
    else:
        frames = det_frames
        _status(node, "auto keying range %d..%d (%d of %d frames; %s screen detected; %d frame%s skipped)" % (
            kf, kl, kl - kf + 1, nl - nf + 1, key or "blue/green", (nl - nf + 1) - (kl - kf + 1),
            "" if (nl - nf + 1) - (kl - kf + 1) == 1 else "s"), log=True)
    job["first"], job["last"] = kf, kl
    rf = int(job.get("ref_frame", kf))
    if rf < kf or rf > kl:
        rf = kf
    job["ref_frame"] = rf
    # patch selection key (blue/green) if it was still auto/unknown
    try:
        gs = selection.setdefault("green_screen", {})
        if key in ("blue", "green") and str(gs.get("key") or "auto") in ("auto", "", "None"):
            gs["key"] = key
        _set_json_knob(node, "selection_json", selection)
        _set_summary(node, rotoist_plan.selection_summary(selection))
    except Exception:
        pass
    keying = {"plate_identity": job.get("plate_identity", ""), "node_first": nf, "node_last": nl,
              "plate_first": pf, "plate_last": pl, "first": kf, "last": kl,
              "frames": kl - kf + 1, "skipped": (nl - nf + 1) - (kl - kf + 1),
              "detected_frames": frames, "key": key, "scan": data,
              "detector_version": KEYING_DETECTOR_VERSION}
    job["keying"] = keying
    plan["keying_range"] = {"first": kf, "last": kl, "frames": kl - kf + 1,
                            "node_first": nf, "node_last": nl, "skipped": keying["skipped"], "key": key,
                            "detector_version": KEYING_DETECTOR_VERSION}
    _set_json_knob(node, "plan_json", plan)
    _write_selection_files(cache, selection, plan)
    _save_keying_range(cache, keying)
    _push_progress(node, job, force=True)


def _write_selection_files(cache, selection, plan):
    """Persist analysis/selection/selection.json + analysis/plan.json (same files the Selector writes)."""
    if not cache:
        return
    try:
        sel_dir = os.path.join(cache, "analysis", "selection")
        os.makedirs(sel_dir, exist_ok=True)
        with open(os.path.join(sel_dir, "selection.json"), "w", encoding="utf-8") as f:
            json.dump(selection, f, indent=1)
        if plan:
            with open(os.path.join(cache, "analysis", "plan.json"), "w", encoding="utf-8") as f:
                json.dump(plan, f, indent=1)
    except Exception:
        pass


# ---------------------------------------------------------------- config / helpers
def load_config():
    cands = [os.path.join(_HERE, "rotoist_config.json"),
             os.path.join(os.path.expanduser("~"), ".nuke", "Rotoist", "rotoist_config.json")]
    for p in cands:
        try:
            with open(p, "r", encoding="utf-8-sig") as f:
                return json.load(f)
        except Exception:
            continue
    return {}


def _cfg_path(key, default=""):
    v = str(load_config().get(key, "") or "").replace("\\", "/")
    return v or default


def _program_root():
    root = _cfg_path("program_root", "")
    if root:
        return root
    # loader folder in the repo: <root>/nuke -> parent is root; installed loader has config with program_root
    p = os.path.dirname(_HERE)
    if os.path.isdir(os.path.join(p, "engine")):
        return p.replace("\\", "/")
    return p.replace("\\", "/")


def _models_dir():
    return _cfg_path("models_dir", _program_root() + "/models")


def _python_exe():
    root = _program_root()
    cands = [_cfg_path("python_tools", ""), root + "/tools/refenv/Scripts/python.exe"]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return ""


def _helper_script():
    return _program_root() + "/engine/rotoist_analysis.py"


def _cli_path():
    root = _program_root()
    cands = [
        _cfg_path("cli", ""),
        root + "/build/core/bin/Release/rotoist_cli.exe",
        root + "/dist/ofx/Rotoist.ofx.bundle/Contents/Win64/rotoist_cli.exe",
        root + "/bin/rotoist_cli.exe",
    ]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return root + "/build/core/bin/Release/rotoist_cli.exe"


def _nuke_dir():
    try:
        exe = nuke.executable()
        d = os.path.dirname(str(exe).replace("\\", "/"))
        if d and os.path.isdir(d):
            return d.replace("\\", "/")
    except Exception:
        pass
    for d in (os.environ.get("ROTOIST_NUKE_DIR", ""), "C:/Program Files/Nuke17.1v2"):
        if d and os.path.isdir(d):
            return d.replace("\\", "/")
    return ""


def _ck_available():
    cfg = load_config()
    backend = str(cfg.get("corridorkey_backend", "") or "").replace("\\", "/").rstrip("/")
    py = str(cfg.get("corridorkey_python", "") or "").replace("\\", "/")
    worker = _program_root() + "/engine/ck_worker.py"
    return bool(backend and os.path.isfile(backend + "/corridorkey/runtime.py") and py and os.path.isfile(py) and os.path.isfile(worker))


def _norm(p):
    return str(p or "").replace("\\", "/").rstrip("/").lower()


def _cache_dir(node):
    try:
        return str(node["cache_dir"].value() or "").strip().replace("\\", "/").rstrip("/")
    except Exception:
        return ""


def _inner(node, name):
    try:
        return node.node(name)
    except Exception:
        return None


def _knob(group, knob):
    try:
        group.addKnob(knob)
    except Exception:
        pass
    try:
        knob.setFlag(nuke.STARTLINE)
    except Exception:
        pass
    return knob


def _add_progress_tab(node):
    """Add the embedded Progress tab (PyCustom_Knob widget polling progress_json) to a Rotoist Group."""
    try:
        if node.knob("bake_progress") is not None:
            return
        node.addKnob(nuke.Tab_Knob("progress", "Progress"))
        k = nuke.PyCustom_Knob("bake_progress", "", "__import__('rotoist_monitor').progress_knob(nuke.thisNode())")
        try:
            k.setFlag(nuke.STARTLINE)
        except Exception:
            pass
        node.addKnob(k)
    except Exception:
        pass


def _status(node, text, log=False):
    text = str(text or "")
    try:
        node["status"].setValue(text)
    except Exception:
        pass
    if log:
        cache = _cache_dir(node)
        if cache:
            try:
                os.makedirs(cache + "/logs", exist_ok=True)
                with open(cache + "/logs/rotoist_simple.log", "a", encoding="utf-8") as f:
                    f.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
            except Exception:
                pass
    try:
        nuke.tprint("[Rotoist] " + text)
    except Exception:
        pass


def _set_summary(node, text):
    try:
        node["selection_summary"].setValue(text)
    except Exception:
        pass


def _json_knob(node, name, default=None):
    try:
        s = str(node[name].value() or "").strip()
        return json.loads(s) if s else default
    except Exception:
        return default


def _set_json_knob(node, name, obj):
    try:
        node[name].setValue(json.dumps(obj) if obj is not None else "")
        return True
    except Exception as exc:
        try:
            nuke.tprint("[Rotoist] warning: could not write %s knob: %s" % (name, exc))
        except Exception:
            pass
        return False


def _read_selection_file(cache):
    """Load the Selector-persisted selection.json if present (used as a fallback when node knobs are stale)."""
    if not cache:
        return None
    p = os.path.join(str(cache), "analysis", "selection", "selection.json")
    try:
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else None
    except Exception:
        pass
    return None


def _ensure_dirs(cache):
    for sub in ("plate", "analysis/auto", "analysis/selection", "work", "out/combined", "out/objects", "logs"):
        os.makedirs(os.path.join(cache, sub), exist_ok=True)


def _is_running(node):
    try:
        return int(node["job_running"].value()) == 1
    except Exception:
        return False


def _format_frame_path(pattern, frame):
    p = str(pattern)
    m = re.search(r"#+", p)
    if m:
        tok = m.group(0)
        p = p[:m.start()] + ("%0" + str(len(tok)) + "d") + p[m.end():]
    if "%" in p:
        try:
            return p % int(frame)
        except Exception:
            return p
    return p


def _missing_outputs(cache, rel_pattern, first, last):
    miss = []
    for f in range(int(first), int(last) + 1):
        p = os.path.join(cache, _format_frame_path(rel_pattern, f))
        if not os.path.isfile(p):
            miss.append(os.path.basename(p))
            if len(miss) >= 4:
                break
    return miss


def _proxy_state():
    try:
        return bool(nuke.root()["proxy"].value())
    except Exception:
        return False


def _set_proxy(v):
    try:
        nuke.root()["proxy"].setValue(bool(v))
    except Exception:
        pass


# ---------------------------------------------------------------- create node
HELP_HTML = """
<b>Rotoist — simple workflow</b><br><br>
<b>1.</b> Connect a plate to the input.<br>
<b>2.</b> Set <b>cache folder</b> — everything is created there: <i>plate/, analysis/, work/, out/, logs/</i>.<br>
<b>3.</b> Press <b>Select objects…</b>: auto-detect candidates or click/box objects in the Selector window, choose
<b>Combined</b> and/or <b>Separate per object</b> mattes, then press <i>Next</i>. Blue/green screen? The Selector asks
<i>Key the screen (CorridorKey)</i> or <i>Separate mattes</i>; after choosing Key the screen, use the
<b>CorridorKey hint</b> buttons in the keying bar (<i>No hint</i> / <i>Chroma hint</i> / <i>Subject hint</i>) to add or
change a hint. You can also set <b>chroma keyer</b> manually to
<i>CorridorKey (key screen)</i> (no hint), <i>CorridorKey + chroma hint</i> (automated rough foreground hint from the
screen colour) or <i>CorridorKey + subject hint</i> (rough full-foreground hint: character, door, props and everything
that is not blue/green screen; reflections protected; CorridorKey keys the screen - no object matte) and press Run directly.
Keying modes auto-detect the frames containing the screen and compute only that keying range.<br>
<b>4.</b> Pick <b>Quality</b> (Rough / Standard / Best). Rotoist automatically chooses the best preset per object — e.g. ball → fast
ViTMatte, character/hair → ViTMatte + hair + CorridorKey, green screen → CorridorKey without hint — and shows the auto plan.<br>
<b>5.</b> Press <b>Run Rotoist</b>. Completed mattes appear in <i>&lt;cache&gt;/out/combined/</i> and/or
<i>&lt;cache&gt;/out/objects/obj01_&lt;label&gt;/</i>; the node shows the chosen matte (<b>preview matte</b>) after the run.
<b>Create Reads</b> builds display-ready matte readers beside the node (also refreshed automatically after each run).<br><br>
Quality is only your expectation: Rough = fast result (no auto-probe, no CorridorKey), Standard = production default
(auto preset, targeted auto-probe when useful, CorridorKey on sequences when it helps), Best = best matte (broader
automatic preset probe; ViTMatte Base + hair/guide + CorridorKey where beneficial).
"""


def create(connect_selected=True):
    upstream, downstream = None, []
    if connect_selected:
        try:
            upstream = nuke.selectedNode()
        except Exception:
            upstream = None
        if upstream is not None:
            try:
                downstream = [(d, i) for d in upstream.dependent(nuke.INPUTS | nuke.HIDDEN_INPUTS, forceEvaluate=False)
                              for i in range(d.inputs()) if d.input(i) is upstream]
            except Exception:
                downstream = []
        g = nuke.createNode("Group", inpanel=False)
    else:
        for n in nuke.allNodes():
            try:
                n.setSelected(False)
            except Exception:
                pass
        g = nuke.nodes.Group()
    g.setName("Rotoist1", uncollide=True)
    try:
        g["tile_color"].setValue(0xE08A2EFF)
        g["note_font"].setValue("Bold")
    except Exception:
        pass

    _knob(g, nuke.Tab_Knob("rotoist", "Rotoist"))
    _knob(g, nuke.Text_Knob("about", "", "<b>Rotoist</b> &nbsp; select objects → quality → cache mattes"))
    k = _knob(g, nuke.File_Knob("cache_dir", "cache folder"))
    k.setTooltip("Required. Where this node saves its plate cache, analysis/selection, work and out mattes. "
                 "All subfolders are created automatically; only the requested mattes are written under out/.")
    _knob(g, nuke.PyScript_Knob("open_cache", "open", "import rotoist_simple; rotoist_simple.open_cache(nuke.thisNode())"))
    k = _knob(g, nuke.PyScript_Knob("select_objects", "  Select objects…  ", "import rotoist_simple; rotoist_simple.select_objects(nuke.thisNode())"))
    k.setFlag(nuke.STARTLINE)
    k.setTooltip("Open the Rotoist Selector window: auto-detect/click/box objects, labels, Combined/Separate matte needs, then Quality & auto plan.")
    _knob(g, nuke.Text_Knob("selection_summary", "selection", "no objects selected — press Select objects…"))
    k = _knob(g, nuke.Enumeration_Knob("chroma_keyer", "chroma keyer", CHROMA_KEYER_LABELS))
    k.setValue(0)   # Auto (detect)
    k.setTooltip(CHROMA_KEYER_TOOLTIP)
    k = _knob(g, nuke.Enumeration_Knob("quality", "quality", QUALITY_LABELS))
    k.setValue(1)   # Standard
    k.setTooltip("Artist expectation only — Rough (fast rough result, no auto-probe, no CorridorKey), Standard (production default, targeted auto-probe, CorridorKey on sequences when it helps), Best (best matte: broader auto-probe, ViTMatte Base + hair/guide + CorridorKey where beneficial). No manual settings: the tool chooses the preset per object.")
    _knob(g, nuke.Enumeration_Knob("preview_matte", "preview matte", ["Combined"]))
    k = _knob(g, nuke.PyScript_Knob("run_rotoist", "  Run Rotoist  ", "import rotoist_simple; rotoist_simple.run(nuke.thisNode())"))
    k.setFlag(nuke.STARTLINE)
    k.setTooltip("Cache the plate range, run the planned per-object refiners and write the requested mattes under <cache>/out.")
    _knob(g, nuke.PyScript_Knob("cancel_rotoist", "Cancel", "import rotoist_simple; rotoist_simple.cancel(nuke.thisNode())"))
    _knob(g, nuke.PyScript_Knob("create_reads", "Create Reads", "import rotoist_simple; rotoist_simple.make_reads(nuke.thisNode())"))
    sf = _knob(g, nuke.Boolean_Knob("start_fresh", "start fresh"))
    sf.setValue(False)
    try:
        sf.setTooltip("Optional: ignore cached plate / engine frames and bake everything from scratch (default off — an interrupted bake resumes automatically).")
    except Exception:
        pass
    sf.clearFlag(nuke.STARTLINE)
    st = _knob(g, nuke.Text_Knob("status", "status", "not run — set a cache folder, select objects, then press Run Rotoist"))
    st.setFlag(nuke.STARTLINE)

    _knob(g, nuke.Text_Knob("div_range", "frame range"))
    kf = _knob(g, nuke.Int_Knob("range_first", "first"))
    kl = _knob(g, nuke.Int_Knob("range_last", "last"))
    try:
        f0 = int(upstream.firstFrame()) if upstream is not None else int(nuke.root()["first_frame"].value())
        l0 = int(upstream.lastFrame()) if upstream is not None else int(nuke.root()["last_frame"].value())
    except Exception:
        f0, l0 = 1, 1
    kf.setValue(f0)
    kl.setValue(l0)
    k = _knob(g, nuke.PyScript_Knob("range_from_input", "from input", "import rotoist_simple; rotoist_simple.range_from_input(nuke.thisNode())"))
    k.clearFlag(nuke.STARTLINE)
    _knob(g, nuke.PyScript_Knob("range_from_viewer", "in/out", "import rotoist_simple; rotoist_simple.range_from_viewer(nuke.thisNode())"))

    # hidden state
    for name, typ, val in (
        ("selection_json", "str", ""), ("plan_json", "str", ""), ("preview_items", "str", ""),
        ("ready", "int", 0), ("rendering", "int", 0), ("rendering_ref", "int", 0),
        ("job_running", "int", 0), ("ref_frame", "int", int(f0)),
        ("progress_json", "str", ""),
    ):
        if typ == "str":
            kk = nuke.String_Knob(name, name)
            kk.setValue(str(val))
        else:
            kk = nuke.Int_Knob(name, name)
            kk.setValue(int(val))
        _knob(g, kk)
        kk.setFlag(nuke.INVISIBLE)

    _add_progress_tab(g)
    _knob(g, nuke.Tab_Knob("howto", "How to use"))
    _knob(g, nuke.Text_Knob("help_text", "", HELP_HTML))

    # internal nodes
    with g:
        plate = nuke.nodes.Input(name="Plate", number=0, xpos=0, ypos=-420)
        wp = nuke.nodes.Write(name="Write_plate", inputs=[plate], xpos=200, ypos=-320)
        wp["file_type"].setValue("exr")
        wp["channels"].setValue("rgb")
        wp["raw"].setValue(True)
        wp["datatype"].setValue("16 bit half")
        wp["compression"].setValue("Zip (1 scanline)")
        if wp.knob("create_directories"):
            wp["create_directories"].setValue(True)
        wp["file"].setValue("[value parent.cache_dir]/plate/plate.%06d.exr")
        wp["disable"].setExpression("!parent.rendering")
        wr = nuke.nodes.Write(name="Write_ref", inputs=[plate], xpos=420, ypos=-320)
        wr["file_type"].setValue("png")
        wr["channels"].setValue("rgb")
        if wr.knob("create_directories"):
            wr["create_directories"].setValue(True)
        wr["file"].setValue("[value parent.cache_dir]/analysis/reference.png")
        wr["disable"].setExpression("!parent.rendering_ref")
        # fast downscaled probe path for automatic keying-range detection (does not touch analysis/reference.png)
        try:
            rfp = nuke.nodes.Reformat(name="Reformat_probe", inputs=[plate], xpos=620, ypos=-320)
            rfp["type"].setValue("to box")
            rfp["box_width"].setValue(960)
            rfp["box_height"].setValue(506)
            rfp["resize"].setValue("fit")
            wpr = nuke.nodes.Write(name="Write_probe", inputs=[rfp], xpos=800, ypos=-320)
            wpr["file_type"].setValue("png")
            wpr["channels"].setValue("rgb")
            if wpr.knob("create_directories"):
                wpr["create_directories"].setValue(True)
            wpr["file"].setValue("[value parent.cache_dir]/analysis/range_probe/probe.%06d.png")
            wpr["disable"].setExpression("!parent.rendering_ref")
        except Exception:
            pass
        # hidden native OFX engine (label "Rotoist" — internal node inside this Group)
        eng = None
        try:
            eng = nuke.nodes.Rotoist(name="Engine", xpos=-300, ypos=-220)
        except Exception:
            try:
                for n in nuke.allNodes():
                    n.setSelected(False)
                eng = nuke.createNode("Rotoist", inpanel=False)
                eng.setName("Engine")
            except Exception:
                eng = None
        if eng is not None:
            try:
                eng.setInput(0, None)
            except Exception:
                pass
        rd = nuke.nodes.Read(name="Read_preview", xpos=-200, ypos=-200)
        rd["file"].setValue("")
        rd["raw"].setValue(True)
        rd["disable"].setExpression("!parent.ready")
        ex = nuke.nodes.Expression(name="Matte_rgba", inputs=[rd], xpos=-200, ypos=-150)
        ex["channel0"].setValue("rgb"); ex["expr0"].setValue("a")
        try:
            ex["channel3"].setValue("alpha"); ex["expr3"].setValue("a")
        except Exception:
            pass
        sw = nuke.nodes.Switch(name="Switch_ready", inputs=[plate, ex], xpos=0, ypos=0)
        sw["which"].setExpression("parent.ready")
        nuke.nodes.Output(name="Output1", inputs=[sw], xpos=0, ypos=80)

    try:
        g["knobChanged"].setValue("import rotoist_simple; rotoist_simple.knob_changed(nuke.thisNode(), nuke.thisKnob())")
    except Exception:
        pass

    if upstream is not None and g.input(0) is None and upstream is not g:
        try:
            g.setInput(0, upstream)
        except Exception:
            pass
    for d, i in downstream:
        if d is not g and d.input(i) is upstream:
            try:
                d.setInput(i, g)
            except Exception:
                pass
    try:
        g.setSelected(True)
    except Exception:
        pass
    if connect_selected and nuke.GUI:
        try:
            g.showControlPanel()
        except Exception:
            pass
    return g


# ---------------------------------------------------------------- range / open buttons
def range_from_input(node):
    src = node.input(0)
    if src is None:
        nuke.message("Connect a plate to the Rotoist node first.")
        return
    try:
        node["range_first"].setValue(int(src.firstFrame()))
        node["range_last"].setValue(int(src.lastFrame()))
    except Exception as exc:
        nuke.message("Cannot read the input frame range: %s" % exc)


def range_from_viewer(node):
    viewer = None
    try:
        av = nuke.activeViewer()
        viewer = av.node() if av else None
    except Exception:
        viewer = None
    if viewer is None:
        try:
            viewers = nuke.allNodes("Viewer")
            viewer = viewers[0] if viewers else None
        except Exception:
            viewer = None
    rng = ""
    try:
        if viewer is not None and viewer.knob("frame_range"):
            rng = str(viewer["frame_range"].value()).strip()
    except Exception:
        rng = ""
    m = re.match(r"^\s*(-?\d+)\s*[-–]\s*(-?\d+)\s*$", rng)
    if not m:
        nuke.message("No in/out range found on the Viewer.\nSet in and out points in the Viewer timeline first.")
        return
    a, b = int(m.group(1)), int(m.group(2))
    node["range_first"].setValue(min(a, b))
    node["range_last"].setValue(max(a, b))


def open_cache(node):
    cache = _cache_dir(node)
    if not cache:
        nuke.message("Set a cache folder first.")
        return
    try:
        os.makedirs(cache, exist_ok=True)
        os.startfile(cache)
    except Exception as exc:
        nuke.message("Can't open the cache folder:\n%s\n\n%s" % (cache, exc))


def _cache_sharers(node, cache):
    out = []
    me = _norm(cache)
    for n in nuke.allNodes():
        if n is node:
            continue
        try:
            if n.knob("cache_dir") is None or n.knob("run_rotoist") is None:
                continue
            if _norm(_cache_dir(n)) == me:
                out.append(n)
        except Exception:
            continue
    return out


# ---------------------------------------------------------------- render helpers
def render_reference(node, frame, dest=None):
    """Render one reference frame to PNG. With dest, write to that exact path (per-frame previews / hint seeds)
    so candidate frames never overwrite the main analysis/reference.png used by the selection."""
    cache = _cache_dir(node)
    if not cache:
        raise RuntimeError("Set a cache folder first.")
    _ensure_dirs(cache)
    if node.input(0) is None:
        raise RuntimeError("Connect a plate to the Rotoist node first.")
    wr = _inner(node, "Write_ref")
    if wr is None:
        raise RuntimeError("Rotoist node is missing its internal Write_ref node (recreate the node).")
    dest_path = str(dest).replace("\\", "/") if dest else ""
    orig_file = None
    if dest_path:
        try:
            orig_file = str(wr["file"].value())
        except Exception:
            orig_file = None
        try:
            d = os.path.dirname(dest_path)
            if d:
                os.makedirs(d, exist_ok=True)
            wr["file"].setValue(dest_path)
        except Exception as exc:
            raise RuntimeError("Could not set the reference render path: %s" % exc)
    proxy_was_on = _proxy_state()
    if proxy_was_on:
        _set_proxy(False)
    try:
        node["rendering_ref"].setValue(1)
        nuke.execute(wr, int(frame), int(frame), 1)
    finally:
        try:
            node["rendering_ref"].setValue(0)
        except Exception:
            pass
        if dest_path and orig_file is not None:
            try:
                wr["file"].setValue(orig_file)
            except Exception:
                pass
        if proxy_was_on:
            _set_proxy(True)
    png = dest_path or (cache + "/analysis/reference.png")
    if not os.path.isfile(png):
        raise RuntimeError("Reference frame render did not produce %s" % png)
    return png


def _render_hint_frame(node, cache, frame):
    """Render a subject-hint candidate seed frame to its own PNG (never overwrites analysis/reference.png)."""
    frame = int(frame)
    dest = cache + "/analysis/hint_frames/hint_%06d.png" % frame
    return render_reference(node, frame, dest=dest)


def _render_plate(node, first, last):
    cache = _cache_dir(node)
    wp = _inner(node, "Write_plate")
    if wp is None:
        raise RuntimeError("Rotoist node is missing its internal Write_plate node (recreate the node).")
    proxy_was_on = _proxy_state()
    if proxy_was_on:
        _set_proxy(False)
    try:
        node["rendering"].setValue(1)
        nuke.execute(wp, int(first), int(last), 1)
    finally:
        try:
            node["rendering"].setValue(0)
        except Exception:
            pass
        if proxy_was_on:
            _set_proxy(True)
    plate_dir = cache + "/plate"
    files = [f for f in os.listdir(plate_dir) if f.lower().endswith(".exr")] if os.path.isdir(plate_dir) else []
    if len(files) < (int(last) - int(first) + 1):
        raise RuntimeError("Plate cache render failed (expected %d EXR files in %s, found %d)" % (int(last) - int(first) + 1, plate_dir, len(files)))


# ---------------------------------------------------------------- selection / plan knobs
def _keying_variant_rel(vid):
    return "out/keying/%s/%s.####.exr" % (vid, vid)


def _keying_variant_label(vid):
    kv = rotoist_plan.keying_variant_from_id(vid)
    return ("Combined (%s)" % kv["label"]) if kv else ("Combined (%s)" % vid)


def _keying_plan_item(plan):
    if not plan or not plan.get("green_screen"):
        return None
    vid = str(plan.get("keying_variant") or "")
    if not vid:
        kv = rotoist_plan.keying_variant(plan.get("hint") or "none", plan.get("quality") or "standard")
        vid = kv["id"]
    kv = rotoist_plan.keying_variant_from_id(vid) or {}
    rel = plan.get("combined_rel") or _keying_variant_rel(vid)
    label = plan.get("combined_label") or _keying_variant_label(vid)
    return {"key": "key_" + vid, "label": label, "rel": rel, "kind": "keying",
            "variant": vid, "hint": kv.get("hint"), "quality": kv.get("quality"),
            "quality_label": kv.get("quality_label"), "layer": kv.get("layer") or ("key_" + vid)}


def _keying_variant_items_on_disk(cache, span_first, span_last):
    """All existing keying matte variants under <cache>/out/keying/<variant>/ (validated at span edges)."""
    base = cache + "/out/keying"
    out = []
    try:
        names = sorted(os.listdir(base))
    except Exception:
        return out
    for vid in names:
        kv = rotoist_plan.keying_variant_from_id(vid)
        if not kv:
            continue
        rel = _keying_variant_rel(vid)
        pat = cache + "/" + rel
        if not (os.path.isfile(_format_frame_path(pat, span_first)) and os.path.isfile(_format_frame_path(pat, span_last))):
            continue
        out.append({"key": "key_" + vid, "label": _keying_variant_label(vid), "rel": rel, "kind": "keying",
                    "variant": vid, "hint": kv["hint"], "quality": kv["quality"],
                    "quality_label": kv["quality_label"], "layer": kv["layer"]})
    return out


def _selection_summary_items(node, selection, plan):
    items = []
    if not plan or not plan.get("ok"):
        return items
    outs = plan.get("outputs") or {}
    if outs.get("combined"):
        if plan.get("green_screen"):
            it = _keying_plan_item(plan)
            if it:
                items.append(it)
        else:
            items.append({"key": "combined", "label": "Combined", "rel": plan.get("combined_rel", "out/combined/combined.####.exr"),
                          "kind": "object", "layer": "combined"})
    if outs.get("separate") and not plan.get("green_screen"):
        for o in plan.get("objects", []):
            safe = str(o.get("safe_label") or rotoist_plan._safe_label(o.get("label", "object")))
            items.append({"key": "obj%d" % int(o["id"]), "label": "Object %d - %s" % (int(o["id"]), o.get("label", "object")),
                          "rel": o.get("final_output_rel", ""), "kind": "object",
                          "layer": "obj%02d_%s" % (int(o["id"]), safe)})
    return items


def _set_preview_choices(node, items, current_key=None):
    labels = [it["label"] for it in items] if items else ["Combined"]
    k = node.knob("preview_matte")
    try:
        k.setValues(labels)
    except Exception:
        pass
    want = labels[0]
    if current_key:
        for it in items:
            if it.get("key") == current_key:
                want = it["label"]
                break
    else:
        # preserve the current choice if it still exists
        try:
            cur = str(k.value())
            if cur in labels:
                want = cur
        except Exception:
            pass
    try:
        k.setValue(want)
    except Exception:
        pass


def _current_preview_item(node):
    items = _json_knob(node, "preview_items", []) or []
    if not items:
        return None
    try:
        cur = str(node["preview_matte"].value())
    except Exception:
        cur = ""
    for it in items:
        if it.get("label") == cur:
            return it
    return items[0]


def _request_read_reload(rd):
    """Queue a Read 'reload' knob execution outside the current Nuke callback/timer context.

    Calling knob.execute() synchronously from a timer/knob callback while Nuke or the Viewer is still unwinding
    triggers Nuke's modal error 'I'm already executing something else'. The deferred single-shot runs when Nuke is
    idle; the node is re-resolved by name before execution in case it was deleted meanwhile."""
    if rd is None or not nuke.GUI:
        return
    try:
        if rd.knob("reload") is None:
            return
    except Exception:
        return
    try:
        name = rd.fullName()
    except Exception:
        return
    def _do():
        try:
            n = nuke.toNode(name)
            if n is not None and n.knob("reload") is not None:
                n.knob("reload").execute()
        except Exception:
            pass
    try:
        from PySide6 import QtCore
        QtCore.QTimer.singleShot(0, _do)
    except Exception:
        try:
            rd.knob("reload").execute()
        except Exception:
            pass


def _set_preview_read_pattern(node, pat, first, last, reload=True):
    rd = _inner(node, "Read_preview")
    if rd is None:
        return False
    try:
        rd["file"].setValue(pat)
        rd["first"].setValue(int(first))
        rd["last"].setValue(int(last))
        try:
            rd["origfirst"].setValue(int(first))
            rd["origlast"].setValue(int(last))
            rd["frame_mode"].setValue("start at")
            rd["frame"].setValue(str(int(first)))
        except Exception:
            pass
        if rd.knob("before"):
            rd["before"].setValue("black")
        if rd.knob("after"):
            rd["after"].setValue("black")
        if rd.knob("on_error"):
            rd["on_error"].setValue("black")
        if reload and nuke.GUI and rd.knob("reload"):
            _request_read_reload(rd)
        return True
    except Exception:
        return False


def _baked_span(node, cache, selection=None):
    """Frame span of the baked mattes: the detected keying span for green-screen keying, else the node range.

    Automatic keying range writes outputs only for the frames that contain the screen (e.g. 6-43 inside a
    1-84 node range). Readers and the node preview must use that baked span instead of checking/holding the
    full node range (which made frames outside the span black and made Create Reads report 'missing')."""
    try:
        first, last = int(node["range_first"].value()), int(node["range_last"].value())
    except Exception:
        return 1, 1
    if last < first:
        first, last = last, first
    try:
        sel = selection if selection is not None else _json_knob(node, "selection_json", None)
        if not ((sel or {}).get("green_screen") or {}).get("enabled"):
            return first, last
        kr = _load_keying_range(cache)
        if isinstance(kr, dict) and kr:
            try:
                kf, kl = int(kr.get("first")), int(kr.get("last"))
                nf, nl = int(kr.get("node_first", first)), int(kr.get("node_last", last))
                if nf == first and nl == last and first <= kf <= kl <= last:
                    return kf, kl
            except Exception:
                pass
        try:
            pj = _json_knob(node, "plan_json", None) or {}
            pr = pj.get("keying_range") or {}
            if pr:
                kf, kl = int(pr.get("first")), int(pr.get("last"))
                nf, nl = int(pr.get("node_first", first)), int(pr.get("node_last", last))
                if nf == first and nl == last and first <= kf <= kl <= last:
                    return kf, kl
        except Exception:
            pass
    except Exception:
        pass
    return first, last


def _update_preview_read(node):
    cache = _cache_dir(node)
    rd = _inner(node, "Read_preview")
    if rd is None or not cache:
        return
    it = _current_preview_item(node)
    if not it:
        return
    first, last = _baked_span(node, cache)
    pat = cache + "/" + str(it.get("rel", "")).lstrip("/")
    _set_preview_read_pattern(node, pat, first, last, reload=True)


def _apply_selection(node, selection, plan, quality_label):
    """Persist selection/plan into node hidden knobs and update summary/preview choices."""
    global _APPLYING
    _APPLYING = True
    try:
        _set_json_knob(node, "selection_json", selection)
        _set_json_knob(node, "plan_json", plan)
        try:
            node["ref_frame"].setValue(int(selection.get("reference_frame", int(node["range_first"].value()))))
        except Exception:
            pass
        ql = rotoist_plan.quality_label(quality_label)
        if ql in QUALITY_LABELS:
            try:
                node["quality"].setValue(ql)
            except Exception:
                pass
        _set_summary(node, rotoist_plan.selection_summary(selection))
        items = _selection_summary_items(node, selection, plan)
        _set_json_knob(node, "preview_items", items)
        _set_preview_choices(node, items)
        node["ready"].setValue(0)
        _status(node, "selection saved — %s · press Run Rotoist to compute mattes" % rotoist_plan.selection_summary(selection), log=True)
    finally:
        _APPLYING = False


def _replan(node, write_file=True):
    """Recompute plan from current selection + quality (no compute)."""
    selection = _json_knob(node, "selection_json", None)
    if not selection:
        return None, None
    try:
        q = str(node["quality"].value()).lower()
    except Exception:
        q = "standard"
    first, last = int(node["range_first"].value()), int(node["range_last"].value())
    plan = rotoist_plan.plan(selection, q, _ck_available(), max(1, last - first + 1))
    _set_json_knob(node, "plan_json", plan)
    if plan.get("ok"):
        cache = _cache_dir(node)
        if cache and write_file:
            try:
                os.makedirs(cache + "/analysis", exist_ok=True)
                with open(cache + "/analysis/plan.json", "w", encoding="utf-8") as f:
                    json.dump(plan, f, indent=1)
            except Exception:
                pass
        items = _selection_summary_items(node, selection, plan)
        _set_json_knob(node, "preview_items", items)
        _set_preview_choices(node, items)
    return plan, selection


def _apply_chroma_keyer_change(node):
    """React to the manual chroma keyer selector: build a keying plan, clear keying, or leave Auto alone."""
    mode = _chroma_keyer_mode(node)
    try:
        first, last = int(node["range_first"].value()), int(node["range_last"].value())
    except Exception:
        first, last = 1, 1
    if last < first:
        first, last = last, first
    cache = _cache_dir(node)
    selection = _json_knob(node, "selection_json", None)
    is_key = bool(selection and (selection.get("green_screen") or {}).get("enabled"))
    try:
        qlabel = str(node["quality"].value())
    except Exception:
        qlabel = "Standard"
    if _is_key_mode(mode):
        hint = _hint_for_mode(mode)
        if selection and is_key and _selection_hint(selection) == hint:
            try:
                rf_ok = first <= int(selection.get("reference_frame", first)) <= last
            except Exception:
                rf_ok = False
            sel = selection if rf_ok else _manual_keying_selection(node, first, last, selection, hint=hint)
        else:
            sel = _manual_keying_selection(node, first, last, None, hint=hint)
        q = rotoist_plan.normalize_quality(qlabel) or "standard"
        plan = rotoist_plan.plan(sel, q, _ck_available(), max(1, last - first + 1))
        if plan.get("ok"):
            _apply_selection(node, sel, plan, qlabel)
            _write_selection_files(cache, sel, plan)
            _status(node, _chroma_keyer_status_text(mode, sel["reference_frame"]), log=True)
    elif mode == "objects":
        if is_key:
            _set_json_knob(node, "selection_json", None)
            _set_json_knob(node, "plan_json", None)
            _set_json_knob(node, "preview_items", None)
            _set_summary(node, "no objects selected — press Select objects…")
            try:
                node["ready"].setValue(0)
            except Exception:
                pass
            _status(node, "chroma keyer: Separate mattes — select objects to extract (chroma keying off)", log=True)
    else:
        _status(node, "chroma keyer: Auto (detect) — green/blue screens are detected automatically")


def knob_changed(node, knob):
    if _APPLYING or knob is None:
        return
    try:
        name = knob.name()
    except Exception:
        return
    if name in ("selection_summary", "preview_matte"):
        if name == "preview_matte" and int(node["ready"].value()) == 1:
            _update_preview_read(node)
        return
    if name in ("status", "ready", "rendering", "rendering_ref", "job_running", "selection_json", "plan_json", "preview_items", "ref_frame", "progress_json", "start_fresh"):
        return
    if name == "chroma_keyer":
        _apply_chroma_keyer_change(node)
        return
    if name == "quality":
        if _json_knob(node, "selection_json", None):
            plan, sel = _replan(node)
            if plan and plan.get("ok"):
                node["ready"].setValue(0)
                _status(node, "quality changed to %s — plan updated (%d CorridorKey pass%s); press Run Rotoist" %
                        (node["quality"].value(), plan.get("ck_passes", 0), "" if plan.get("ck_passes", 0) == 1 else "es"))
        return
    if name == "cache_dir":
        # masks live in the old cache: invalidate selection when the folder changes
        _set_json_knob(node, "selection_json", None)
        _set_json_knob(node, "plan_json", None)
        _set_json_knob(node, "preview_items", None)
        _set_summary(node, "no objects selected — press Select objects…")
        try:
            node["ready"].setValue(0)
        except Exception:
            pass
        _update_preview_read(node)
        return
    if name in ("range_first", "range_last"):
        try:
            first, last = int(node["range_first"].value()), int(node["range_last"].value())
            rf = int(node["ref_frame"].value())
            if rf < first or rf > last:
                node["ref_frame"].setValue(first)
                if _json_knob(node, "selection_json", None):
                    _set_json_knob(node, "selection_json", None)
                    _set_json_knob(node, "plan_json", None)
                    _set_json_knob(node, "preview_items", None)
                    _set_summary(node, "no objects selected — press Select objects…")
            node["ready"].setValue(0)
            _update_preview_read(node)
        except Exception:
            pass
        return


def _viewer_current_frame(node, first, last):
    """Current Viewer/timeline frame clamped to the node range (None if unavailable)."""
    first, last = int(first), int(last)
    cands = []
    # nuke.frame() is the current timeline/Viewer frame (settable with nuke.frame(f) in scripts)
    try:
        cands.append(int(nuke.frame()))
    except Exception:
        pass
    try:
        av = nuke.activeViewer()
        if av is not None:
            for meth in ("frame", "getFrame"):
                try:
                    fn = getattr(av, meth, None)
                    if callable(fn):
                        v = fn()
                        if v is not None:
                            cands.append(int(v))
                            break
                except Exception:
                    pass
    except Exception:
        pass
    for f in cands:
        if first <= f <= last:
            return f
    for f in cands:
        try:
            return max(first, min(last, int(f)))
        except Exception:
            pass
    return None


def _valid_existing_selection(cache, sel, first=None, last=None):
    """Return sel if it still has usable masks (or is a screen-key mode) and its reference frame is in range."""
    if not isinstance(sel, dict):
        return None
    try:
        rf = sel.get("reference_frame")
        if rf is not None and first is not None and last is not None:
            if not (int(first) <= int(rf) <= int(last)):
                return None
        gs = sel.get("green_screen") or {}
        if gs.get("enabled"):
            if str(gs.get("hint") or "none").lower() == "subject":
                ho = sel.get("hint_object") or {}
                rel = str(ho.get("mask_rel") or "").replace("\\", "/").lstrip("/")
                if not _is_foreground_hint(ho):
                    return None      # legacy SAM object subject hint -> treat as new selection (build foreground hint)
                if not rel or not os.path.isfile(cache + "/" + rel):
                    return None      # subject hint mask missing -> treat as a new selection (re-detect)
            return sel
        objs = sel.get("objects") or []
        if not objs:
            return None
        for o in objs:
            rel = str(o.get("mask_rel") or "").replace("\\", "/").lstrip("/")
            if not rel or not os.path.isfile(cache + "/" + rel):
                return None
        return sel
    except Exception:
        return None


# ---------------------------------------------------------------- selector entry
def select_objects(node):
    _ensure_runtime_knobs(node)
    if _is_running(node):
        nuke.message("Rotoist is running for this node. Wait or press Cancel first.")
        return
    cache = _cache_dir(node)
    if not cache:
        _status(node, "not started - set a cache folder first")
        nuke.message("Set a cache folder first.\n\nClick the folder icon next to 'cache folder' (or type a path). Everything\n"
                     "(plate cache, analysis, work, out mattes) is created under that folder.")
        return
    if node.input(0) is None:
        nuke.message("Connect a plate to the Rotoist node first.")
        return
    first, last = int(node["range_first"].value()), int(node["range_last"].value())
    if last < first:
        nuke.message("Frame range: last is before first.")
        return
    py = _python_exe()
    if not py or not os.path.isfile(py):
        nuke.message("Rotoist tools Python not found:\n%s\n\nExpected <program_root>/tools/refenv/Scripts/python.exe." % py)
        return
    helper = _helper_script()
    if not os.path.isfile(helper):
        nuke.message("Analysis helper not found:\n%s" % helper)
        return
    try:
        os.makedirs(cache, exist_ok=True)
        _ensure_dirs(cache)
    except Exception as exc:
        nuke.message("Can't create the cache folder:\n%s\n\n%s" % (cache, exc))
        return
    # free VRAM held by the engine / CK worker before the analysis helper loads SAM on the GPU
    try:
        eng = _inner(node, "Engine")
        if eng is not None and eng.knob("Release_models") is not None:
            eng.knob("Release_models").execute()
    except Exception:
        pass
    existing = _valid_existing_selection(cache, _json_knob(node, "selection_json", None), first, last)
    chroma_mode = _chroma_keyer_mode(node)
    if existing is not None:
        # manual chroma keyer selector wins over a saved selection of the other kind / hint mode
        _ex_key = bool((existing.get("green_screen") or {}).get("enabled"))
        if chroma_mode == "objects" and _ex_key:
            existing = None
        elif _is_key_mode(chroma_mode):
            if (not _ex_key) or _selection_hint(existing) != _hint_for_mode(chroma_mode):
                existing = None
    if existing is not None:
        # reopen an existing selection at its saved reference frame (masks belong to that frame)
        try:
            ref_frame = int(existing.get("reference_frame", node["ref_frame"].value()))
        except Exception:
            ref_frame = first
        ref_frame = max(first, min(last, ref_frame))
        frame_src = "saved selection"
    else:
        # new selection: start on the frame the artist is looking at in the Viewer (clamped to range)
        vf = _viewer_current_frame(node, first, last)
        if vf is not None:
            ref_frame = vf
            frame_src = "viewer"
        else:
            try:
                ref_frame = int(node["ref_frame"].value() or first)
            except Exception:
                ref_frame = first
            ref_frame = max(first, min(last, ref_frame))
            frame_src = "node"
    try:
        node["ref_frame"].setValue(ref_frame)
    except Exception:
        pass
    try:
        _status(node, "rendering reference frame %d (%s)…" % (ref_frame, frame_src), log=True)
        png = render_reference(node, ref_frame)
    except Exception as exc:
        _status(node, "error: %s" % exc, log=True)
        nuke.message("Could not render the reference frame:\n%s" % exc)
        return
    try:
        try:
            _tk = nuke.ProgressTask("Rotoist — loading analysis")
            _tk.setProgress(10)
        except Exception:
            _tk = None
        _status(node, "loading analysis models (SAM 3.1 / classifier)…")
        from PySide6 import QtWidgets, QtCore
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        QtWidgets.QApplication.processEvents()
        def _render_hint_ref(frame):
            return _render_hint_frame(node, cache, frame)
        try:
            session = rotoist_selector.SelectionSession(
                cache=cache, analysis_dir=cache + "/analysis", image_path=png, models_dir=_models_dir(),
                python_exe=py, helper_script=helper, ref_frame=ref_frame, first=first, last=last,
                frame_count=max(1, last - first + 1), ck_available=_ck_available(), existing_selection=existing,
                log_path=cache + "/logs/analysis_stderr.log", nuke_dir=_nuke_dir(),
                render_reference=lambda f: render_reference(node, f),
                render_hint_reference=_render_hint_ref)
            try:
                session.start()
            except Exception as exc:
                session.close()
                raise RuntimeError("Analysis helper failed to start:\n%s\n\nCheck SAM 3.1 models in %s and %s." % (exc, _models_dir(), helper))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
            try:
                if _tk is not None:
                    _tk.setProgress(100); del _tk
            except Exception:
                pass
        _status(node, "Selector open — %d frame(s), reference frame %d" % (max(1, last - first + 1), ref_frame))

        def _on_save(res):
            sel = res["selection"]
            plan_saved = res.get("plan") or {}
            _apply_selection(node, sel, plan_saved, res.get("quality", "Standard"))
            try:
                # Keep the on-disk selection in sync with the confirmed node selection (also lets a
                # stale node string knob fall back to the confirmed seed instead of re-detecting).
                _write_selection_files(cache, sel, plan_saved)
            except Exception:
                pass
            # keep the manual selector coherent with what was actually saved in the Selector. A hint chosen
            # in the Selector's keying bar (even when the node was Auto) becomes the explicit hint preset.
            keying = bool((sel.get("green_screen") or {}).get("enabled"))
            saved_hint = _selection_hint(sel) if keying else "none"
            if keying:
                if chroma_mode != "auto" or saved_hint in ("chroma", "subject"):
                    _set_chroma_keyer_label(node, _HINT_TO_LABEL.get(saved_hint, "CorridorKey (key screen)"))
            elif chroma_mode != "auto":
                _set_chroma_keyer_label(node, "Separate mattes")

        try:
            quality_label = str(node["quality"].value())
        except Exception:
            quality_label = "Standard"
        res = rotoist_selector.open_dialog(session, quality_label=quality_label, on_save=_on_save,
                                           on_render_reference=lambda f: render_reference(node, f),
                                           on_render_hint_reference=_render_hint_ref,
                                           chroma_mode=chroma_mode)
        if res is None:
            _status(node, "selection cancelled")
            return
        if res.get("start_bake"):
            # pass through the review gate: allows this confirmed selection to bake, but never reopens
            # the Selector in an infinite loop if the confirmation was not persisted for some reason.
            run(node, _after_review=True)
        else:
            _status(node, "selection saved — press Run Rotoist to compute mattes")
    except Exception as exc:
        _status(node, "error: %s" % exc, log=True)
        nuke.message("Selector error:\n%s" % exc)


# ---------------------------------------------------------------- engine driver
def _set_eng(eng, name, value):
    k = eng.knob(name)
    if k is None:
        # some OFX names differ slightly; ignore optional ones silently
        return False
    try:
        k.setValue(value)
        return True
    except Exception:
        return False


def _configure_engine(node, cache, plan, obj, first, last, ref_frame, pipeline=None, output_pattern=None):
    eng = _inner(node, "Engine")
    if eng is None:
        raise RuntimeError("Rotoist internal engine node is missing (recreate the Rotoist node).")
    p = pipeline if pipeline is not None else obj["pipeline"]
    _set_eng(eng, "Source", "Image sequence")
    _set_eng(eng, "Sequence", cache + "/plate")
    _set_eng(eng, "Range", "Custom")
    _set_eng(eng, "First", int(first)); _set_eng(eng, "Last", int(last)); _set_eng(eng, "Step", 1)
    _set_eng(eng, "Layer", "")
    _set_eng(eng, "Input_colour_space", "Auto")
    _set_eng(eng, "Input_OCIO_space", "")
    _set_eng(eng, "Device", "CUDA (GPU)")
    _set_eng(eng, "Threads", 8)
    _set_eng(eng, "Objects", "")
    _set_eng(eng, "Track", True)
    _set_eng(eng, "Reference_frame", int(ref_frame))
    _set_eng(eng, "Auto_bake", False)
    # explicit auto-chosen post / cleanup / temporal values (reset every job so nothing leaks from earlier settings)
    _set_eng(eng, "Feather", float(p.get("feather", 0.0) or 0.0))
    _set_eng(eng, "Grow_/_shrink", float(p.get("grow_shrink", 0.0) or 0.0))
    _set_eng(eng, "Black", float(p.get("black", 0.0) or 0.0))
    _set_eng(eng, "White", float(p.get("white", 1.0) if p.get("white") is not None else 1.0))
    _set_eng(eng, "Gamma", float(p.get("gamma", 1.0) if p.get("gamma") is not None else 1.0))
    _set_eng(eng, "Binarize", bool(p.get("binarize", False)))
    _set_eng(eng, "Binarize_threshold", float(p.get("binarize_threshold", 0.5) or 0.5))
    _set_eng(eng, "Remove_sprinkles", int(p.get("sprinkles", 0) or 0))
    _set_eng(eng, "Fill_holes", int(p.get("fill_holes", 0) or 0))
    _set_eng(eng, "Temporal_smooth", float(p.get("temporal_smooth", 0.0) or 0.0))
    _set_eng(eng, "Guided_filter_radius", int(p.get("guided_radius", 0) or 0))
    _set_eng(eng, "Guided_filter_eps", float(p.get("guided_eps", 0.01) or 0.01))
    _set_eng(eng, "Keep_intermediates", True)
    _set_eng(eng, "Cache_folder", cache + "/work/engine_cache")
    _set_eng(eng, "Models_folder", _models_dir())
    _set_eng(eng, "Output_mode", "Matte only")
    _set_eng(eng, "Output_pattern", output_pattern if output_pattern else (cache + "/" + str(obj["engine_output_rel"]).lstrip("/")))
    _set_eng(eng, "Bit_depth", "Auto")
    _set_eng(eng, "EXR_compression", "ZIP")
    _set_eng(eng, "Frame_offset", 0)
    _set_eng(eng, "Overwrite", True)
    if obj.get("green_screen"):
        hint = str(obj.get("hint") or p.get("hint") or "none").lower()
        prompt_val = str(p.get("prompt") or "none")
        if prompt_val == "autohint" or hint == "chroma":
            _set_eng(eng, "Prompt", "Auto chroma hint (CK)")
            _set_eng(eng, "Refiner_mode", "CorridorKey")
            _set_eng(eng, "Hint_quality", float(p.get("hint_quality", 0.60)))
            _set_eng(eng, "Carry_hint", bool(p.get("carry_hint", True)))
            _set_eng(eng, "Window", "Auto"); _set_eng(eng, "Low_VRAM", "Auto"); _set_eng(eng, "Internal_resolution", 1.0)
        elif hint == "subject" or prompt_val == "fg_hint":
            # Per-frame rough full-foreground keying hint computed by the engine from each plate frame
            # (screen backdrop removed, screen-colour reflections on foreground objects kept). No SAM mask tracking.
            mask_abs = cache + "/" + str(obj.get("mask_rel", "")).lstrip("/")
            if not os.path.isfile(mask_abs):
                raise RuntimeError("Subject hint preview mask missing: %s (press Run Rotoist again or re-open Select objects.)" % mask_abs)
            prel = str(obj.get("hint_protect_rel") or "").replace("\\", "/").lstrip("/")
            protect_abs = (cache + "/" + prel) if prel else ""
            if protect_abs and not os.path.isfile(protect_abs):
                protect_abs = ""
            _set_eng(eng, "Prompt", "Foreground hint (CK)")
            _set_eng(eng, "Mask_file", protect_abs)
            _set_eng(eng, "Track", bool(protect_abs))
            _set_eng(eng, "Refiner_mode", "CorridorKey")
            _set_eng(eng, "Hint_quality", float(p.get("hint_quality", 0.60)))
            _set_eng(eng, "Carry_hint", bool(p.get("carry_hint", True)))
            _set_eng(eng, "Window", "Auto"); _set_eng(eng, "Low_VRAM", "Auto")
            _set_eng(eng, "Internal_resolution", float(p.get("ck_internal", 1.0)))
        elif prompt_val == "maskfile":
            mask_abs = cache + "/" + str(obj.get("mask_rel", "")).lstrip("/")
            if not os.path.isfile(mask_abs):
                raise RuntimeError("Auto subject hint mask missing: %s (press Run Rotoist again or re-open Select objects.)" % mask_abs)
            _set_eng(eng, "Prompt", "Mask file")
            _set_eng(eng, "Mask_file", mask_abs)
            _set_eng(eng, "Track", True)
            refmap = {"vitmatte": "ViTMatte", "none": "None (SAM mask)", "corridorkey": "CorridorKey",
                      "vitmatte_ck": "ViTMatte → CorridorKey"}
            _set_eng(eng, "Refiner_mode", refmap.get(p.get("refiner"), "CorridorKey"))
            _set_eng(eng, "ViTMatte_model", "Base" if p.get("vi_model") == "base" else "Small")
            _set_eng(eng, "Trimap_erode", float(p.get("trimap_erode", 15.0)))
            _set_eng(eng, "Trimap_dilate", float(p.get("trimap_dilate", 40.0)))
            _set_eng(eng, "ViTMatte_pad", float(p.get("vitmatte_pad", 0.10)))
            _set_eng(eng, "Hair_pass", bool(p.get("hair", False)))
            _set_eng(eng, "BiRefNet_guide", bool(p.get("guide", False)))
            _set_eng(eng, "Guided_filter_radius", int(p.get("guided_radius", 0) or 0))
            _set_eng(eng, "Guided_filter_eps", float(p.get("guided_eps", 0.01)))
            _set_eng(eng, "Hint_quality", float(p.get("hint_quality", 0.90)))
            _set_eng(eng, "Carry_hint", bool(p.get("carry_hint", True)))
            _set_eng(eng, "Window", "Auto"); _set_eng(eng, "Low_VRAM", "Auto")
            _set_eng(eng, "Internal_resolution", float(p.get("ck_internal", 1.0)))
        else:
            _set_eng(eng, "Prompt", "None (CK green screen)")
            _set_eng(eng, "Refiner_mode", "CorridorKey")
            _set_eng(eng, "Hint_quality", 0.75)
            _set_eng(eng, "Carry_hint", True)
            _set_eng(eng, "Window", "Auto"); _set_eng(eng, "Low_VRAM", "Auto"); _set_eng(eng, "Internal_resolution", 1.0)
    else:
        mask_abs = cache + "/" + str(obj.get("mask_rel", "")).lstrip("/")
        if not os.path.isfile(mask_abs):
            raise RuntimeError("Selected mask file missing: %s (re-open Select objects…)" % mask_abs)
        _set_eng(eng, "Prompt", "Mask file")
        _set_eng(eng, "Mask_file", mask_abs)
        refmap = {"vitmatte": "ViTMatte", "none": "None (SAM mask)", "corridorkey": "CorridorKey",
                  "vitmatte_ck": "ViTMatte → CorridorKey"}
        _set_eng(eng, "Refiner_mode", refmap.get(p.get("refiner"), "ViTMatte"))
        _set_eng(eng, "ViTMatte_model", "Base" if p.get("vi_model") == "base" else "Small")
        _set_eng(eng, "Trimap_erode", float(p.get("trimap_erode", 15.0)))
        _set_eng(eng, "Trimap_dilate", float(p.get("trimap_dilate", 40.0)))
        _set_eng(eng, "ViTMatte_pad", float(p.get("vitmatte_pad", 0.10)))
        _set_eng(eng, "Hair_pass", bool(p.get("hair", False)))
        _set_eng(eng, "BiRefNet_guide", bool(p.get("guide", False)))
        _set_eng(eng, "Guided_filter_radius", int(p.get("guided_radius", 0) or 0))
        _set_eng(eng, "Guided_filter_eps", float(p.get("guided_eps", 0.01)))
        _set_eng(eng, "Hint_quality", float(p.get("hint_quality", 0.75)))
        _set_eng(eng, "Carry_hint", bool(p.get("carry_hint", True)))
        _set_eng(eng, "Window", "Auto"); _set_eng(eng, "Low_VRAM", "Auto")
        _set_eng(eng, "Internal_resolution", float(p.get("ck_internal", 1.0)))
    try:
        eng.knob("Status").setValue("queued")
        eng.knob("Progress").setValue(0.0)
    except Exception:
        pass
    return eng


def _combine_outputs(cache, plan, first, last):
    cli = _cli_path()
    if not os.path.isfile(cli):
        raise RuntimeError("rotoist_cli.exe not found: %s" % cli)
    inputs = []
    for o in plan["objects"]:
        rel = o["engine_output_rel"] if plan["outputs"].get("separate") else o["work_output_rel"]
        # directory containing the frames (pattern's parent)
        d = os.path.dirname(os.path.join(cache, rel))
        inputs.append(d)
    out_pat = os.path.join(cache, plan["combined_rel"])
    cmd = [cli, "combine-mattes", "--output", out_pat, "--first", str(int(first)), "--last", str(int(last))] + inputs
    env = dict(os.environ)
    nd = _nuke_dir()
    if nd:
        env["PATH"] = nd + os.pathsep + env.get("PATH", "")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, creationflags=flags)
    try:
        os.makedirs(cache + "/logs", exist_ok=True)
        with open(cache + "/logs/combine.log", "w", encoding="utf-8") as f:
            f.write(" ".join(cmd) + "\n" + (r.stdout or "") + (r.stderr or ""))
    except Exception:
        pass
    if r.returncode != 0:
        raise RuntimeError("combine-mattes failed (exit %d): %s" % (r.returncode, ((r.stderr or r.stdout or "").strip())[-400:]))


def _write_info(node, cache, selection, plan, status="", first=None, last=None):
    cfg = {"node": node.fullName(), "script": nuke.root().name(), "selection": selection, "plan": plan, "status": status}
    try:
        cfg["first"] = int(node["range_first"].value() if first is None else first)
        cfg["last"] = int(node["range_last"].value() if last is None else last)
        cfg["reference_frame"] = int(node["ref_frame"].value())
    except Exception:
        pass
    try:
        with open(cache + "/rotoist_info.json", "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=1)
    except Exception:
        pass


class _BakeCancelled(Exception):
    pass


def _ensure_runtime_knobs(node):
    """Add runtime knobs + migrate labels on older saved Rotoist nodes (start_fresh / progress_json / Rough-Best)."""
    try:
        qk = node.knob("quality")
        if qk is not None:
            vals = [str(x) for x in (qk.values() or [])]
            if vals != list(QUALITY_LABELS):
                cur = str(qk.value() or "")
                ql = rotoist_plan.quality_label(cur)
                qk.setValues(list(QUALITY_LABELS))
                if ql in QUALITY_LABELS:
                    qk.setValue(ql)
    except Exception:
        pass
    try:
        ck = node.knob("chroma_keyer")
        if ck is None:
            k = nuke.Enumeration_Knob("chroma_keyer", "chroma keyer", CHROMA_KEYER_LABELS)
            node.addKnob(k)
            k.setValue(0)
            try:
                k.setTooltip(CHROMA_KEYER_TOOLTIP)
            except Exception:
                pass
        else:
            vals = [str(x) for x in (ck.values() or [])]
            if vals != list(CHROMA_KEYER_LABELS):
                cur = str(ck.value() or "").strip().lower()
                mode = _CHROMA_KEYER_MODES.get(cur, "auto")
                ck.setValues(list(CHROMA_KEYER_LABELS))
                label = {"auto": "Auto (detect)", "key": "CorridorKey (key screen)", "key_chroma": "CorridorKey + chroma hint",
                         "key_subject": "CorridorKey + subject hint", "objects": "Separate mattes"}.get(mode, "Auto (detect)")
                ck.setValue(label)
    except Exception:
        pass
    try:
        if node.knob("start_fresh") is None:
            k = nuke.Boolean_Knob("start_fresh", "start fresh")
            k.setValue(False)
            try:
                k.setTooltip("Optional: ignore cached plate / engine frames and bake everything from scratch (default off - an interrupted bake resumes automatically).")
            except Exception:
                pass
            node.addKnob(k)
    except Exception:
        pass
    try:
        if node.knob("progress_json") is None:
            k = nuke.String_Knob("progress_json", "progress_json")
            k.setValue("")
            node.addKnob(k)
            try:
                k.setFlag(nuke.INVISIBLE)
            except Exception:
                pass
    except Exception:
        pass
    _add_progress_tab(node)


def _start_fresh_value(node):
    try:
        k = node.knob("start_fresh")
        return bool(k.value()) if k is not None else False
    except Exception:
        return False


def _ui_pump():
    try:
        from PySide6 import QtWidgets
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.processEvents()
    except Exception:
        pass


def _fmt_mmss(sec):
    try:
        s = max(0, int(round(float(sec))))
    except Exception:
        return "--:--"
    return "%02d:%02d" % (s // 60, s % 60)


def _bar_text(frac, n=12):
    try:
        f = max(0.0, min(1.0, float(frac)))
    except Exception:
        f = 0.0
    k = int(round(f * n))
    return ("\u2588" * k) + ("\u2591" * (n - k))


def _parse_engine_status(text):
    """'Refining: frame 1042 (18/48)  (37%)' -> ('Refining', 'Refining: frame 1042 (18/48)')."""
    s = str(text or "").strip()
    s = re.sub(r"\s*\(\s*\d+%\s*\)\s*$", "", s).strip()
    if ":" in s:
        stage = s.split(":", 1)[0].strip()
    else:
        stage = s
    return stage, s


def _engine_stage_label(stage):
    low = str(stage or "").lower()
    if low.startswith("corridorkey"):
        return "CorridorKey"
    if low.startswith("refin"):
        return "Refining matte"
    if low.startswith("writing"):
        return "Writing mattes"
    if low.startswith(("sam", "prompt", "union")):
        return "Tracking / masks"
    if low.startswith("prepar"):
        return "Preparing models"
    if low.startswith(("alpha cached", "masks ready")):
        return "Caching frames"
    return (str(stage or "")[:28] or "Working")


def _tail_text(path, n=8, max_chars=900):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = [ln.rstrip() for ln in f.readlines() if ln.strip()]
        return "\n".join(lines[-n:])[-max_chars:]
    except Exception:
        return ""


def _open_logs(node):
    cache = _cache_dir(node)
    if not cache:
        return
    try:
        d = cache + "/logs"
        os.makedirs(d, exist_ok=True)
        os.startfile(d)
    except Exception:
        pass


def _subprocess_env():
    env = dict(os.environ)
    for var in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE"):
        env.pop(var, None)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONNOUSERSITE"] = "1"
    return env


# ---------------------------------------------------------------- resume / fingerprints
def _state_path(cache):
    return cache + "/run_state.json"


def _load_run_state(cache):
    try:
        with open(_state_path(cache), "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_run_state(cache, state):
    try:
        os.makedirs(cache, exist_ok=True)
        p = _state_path(cache)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=1)
        try:
            os.replace(tmp, p)
        except Exception:
            os.remove(tmp) if os.path.isfile(tmp) else None
    except Exception:
        pass


def _input_identity(node):
    bits = []
    try:
        src = node.input(0)
        if src is None:
            return "none"
        cur = src
        for _ in range(4):
            if cur is None:
                break
            bits.append(str(cur.fullName()))
            bits.append(str(cur.Class()))
            try:
                if cur.knob("file"):
                    bits.append(str(cur["file"].value()))
            except Exception:
                pass
            try:
                cur = cur.input(0)
            except Exception:
                break
    except Exception:
        pass
    return "|".join(bits) or "root"


def _fingerprint(node, selection, quality, first, last):
    import hashlib
    payload = {
        "selection": selection,
        "quality": quality,
        "first": int(first),
        "last": int(last),
        "input": _input_identity(node),
        "models": _models_dir(),
        "plan_version": getattr(rotoist_plan, "VERSION", 1),
        "ck": bool(_ck_available()),
    }
    s = json.dumps(payload, sort_keys=True, ensure_ascii=True)
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def _plate_identity(node, first, last):
    import hashlib
    payload = {"input": _input_identity(node), "first": int(first), "last": int(last)}
    return hashlib.sha1(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _extract_auto_choices(plan):
    out = {}
    for o in plan.get("objects") or []:
        try:
            oid = str(int(o.get("id", 0)))
        except Exception:
            continue
        out[oid] = {
            "pipeline": dict(o.get("pipeline") or {}),
            "pipeline_label": o.get("pipeline_label", ""),
            "reason": o.get("reason", ""),
            "uses_ck": bool(o.get("uses_ck")),
            "auto_tune": dict(o.get("auto_tune") or {}),
        }
    return out


def _apply_auto_choices(plan, choices):
    if not choices:
        return False
    applied = 0
    for o in plan.get("objects") or []:
        ch = choices.get(str(o.get("id", "")))
        if not ch:
            continue
        if ch.get("pipeline"):
            o["pipeline"] = dict(ch["pipeline"])
            o["pipeline_label"] = ch.get("pipeline_label") or rotoist_plan.pipeline_label(o["pipeline"])
            o["reason"] = ch.get("reason") or o.get("reason", "")
            o["uses_ck"] = bool(ch.get("uses_ck", o["pipeline"].get("refiner") in ("corridorkey", "vitmatte_ck")))
            at = dict(ch.get("auto_tune") or o.get("auto_tune") or {})
            if at.get("method") == "probe":
                at["method"] = "probe-cached"
            o["auto_tune"] = at
            applied += 1
    if applied:
        plan["ck_passes"] = sum(1 for o in plan.get("objects") or [] if o.get("uses_ck"))
    return applied > 0


def _plan_needs_probe(plan):
    for o in plan.get("objects") or []:
        at = o.get("auto_tune") or {}
        if at.get("enabled") and len(at.get("candidates") or []) > 1 and not at.get("result") and at.get("method") != "probe-cached":
            return True
    return False


def _persist_run_state(cache, job, status):
    plan = job.get("plan") or {}
    auto_ok = (not job.get("need_autotune")) or job.get("autotune_done") or job.get("skip_probe")
    state = {
        "version": 1,
        "fingerprint": job.get("fingerprint", ""),
        "plate_identity": job.get("plate_identity", ""),
        "quality": job.get("quality", "standard"),
        "first": job.get("first"), "last": job.get("last"),
        "keying": job.get("keying"),
        "status": status,
        "updated": time.time(),
        "auto_choices": _extract_auto_choices(plan) if auto_ok else None,
    }
    _save_run_state(cache, state)


# ---------------------------------------------------------------- timing history
def _timing_path(cache):
    return cache + "/analysis/timing_history.json"


def _load_timing_history(cache):
    try:
        with open(_timing_path(cache), "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except Exception:
        return []


def _record_timing(cache, obj, seconds, frames):
    try:
        p = obj.get("pipeline") or {}
        rec = {
            "refiner": p.get("refiner", "vitmatte"),
            "vi_model": p.get("vi_model", "small"),
            "hair": bool(p.get("hair")),
            "guide": bool(p.get("guide")),
            "frames": int(max(1, frames)),
            "seconds": round(float(max(0.01, seconds)), 2),
            "ts": time.time(),
            "label": obj.get("label", "object"),
        }
        hist = _load_timing_history(cache)
        hist.append(rec)
        hist = hist[-30:]
        os.makedirs(os.path.dirname(_timing_path(cache)), exist_ok=True)
        with open(_timing_path(cache), "w", encoding="utf-8") as f:
            json.dump(hist, f, indent=1)
        return rec
    except Exception:
        return None


# ---------------------------------------------------------------- progress snapshot / badge (embedded Progress tab polls progress_json)
def _job_weights(job):
    w_plate = 4.0
    w_tune = 6.0 if (job.get("need_autotune") and not job.get("skip_probe")) else 0.0
    w_fin = 4.0
    w_objs = max(1.0, 100.0 - w_plate - w_tune - w_fin)
    return w_plate, w_tune, w_objs, w_fin


def _progress_snapshot(job):
    plan = job.get("plan") or {}
    objs = plan.get("objects") or []
    n = max(1, len(objs))
    w_plate, w_tune, w_objs, w_fin = _job_weights(job)
    state = job.get("state", "running")
    phase = job.get("phase", "")
    first, last = int(job.get("first", 0)), int(job.get("last", 0))
    total_frames = max(1, last - first + 1)
    plate_first, plate_last = int(job.get("plate_first", first)), int(job.get("plate_last", last))
    plate_total = max(1, plate_last - plate_first + 1)
    qlabel = rotoist_plan.quality_label(job.get("quality", "standard"))
    headline = "%d frame%s \u00b7 Quality %s \u00b7 %d object%s" % (
        total_frames, "" if total_frames == 1 else "s", qlabel, len(objs), "" if len(objs) == 1 else "s")
    if job.get("resume"):
        headline += " \u00b7 resuming"
    pct = float(job.get("last_pct_val", 0.0) or 0.0)
    phase_kind = phase
    phase_text = ""
    pipeline = ""
    detail = ""
    rows = []
    # plate row
    plate_done, plate_pct = int(job.get("plate_done", 0)), float(job.get("plate_pct", 0.0) or 0.0)
    if phase == "plate" and state == "running":
        pstate = "active"
    elif plate_pct >= 1.0 or phase != "plate":
        pstate = "done" if plate_pct >= 1.0 else "queued"
    else:
        pstate = "queued"
    if state in ("error", "cancelled") and phase == "plate":
        pstate = state
    rows.append({"label": "Plate cache", "state": pstate, "pct": plate_pct, "detail": "", "kind": "plate",
                 "right": "%d/%d" % (min(plate_done, plate_total), plate_total)})
    # tune row
    need_tune_row = bool(job.get("need_autotune") and not job.get("skip_probe"))
    probe = job.get("probe") or {}
    probe_total = max(1, int(probe.get("total", len(probe.get("tasks") or []))))
    probe_done = int(probe.get("index", 0))
    if need_tune_row:
        if phase == "autotune" and state == "running":
            tstate = "active"
        elif job.get("autotune_done") or phase in ("engine", "combine", "finalize") or state == "done":
            tstate = "done"
        else:
            tstate = "queued"
        if state in ("error", "cancelled") and phase == "autotune":
            tstate = state
        rows.append({"label": "Auto-select preset", "state": tstate, "pct": (probe_done / float(probe_total)),
                     "detail": "", "kind": "tune", "right": "%d/%d" % (min(probe_done, probe_total), probe_total)})
    # object rows
    obj_states = job.get("obj_states") or ["queued"] * len(objs)
    obj_pcts = job.get("obj_pcts") or [0.0] * len(objs)
    for i, o in enumerate(objs):
        ost = obj_states[i] if i < len(obj_states) else "queued"
        if state in ("error", "cancelled") and i == job.get("obj_index", 0) and phase == "engine" and ost == "active":
            ost = state
        rows.append({"label": "#%d  %s" % (int(o.get("id", i + 1)), o.get("label", "object")), "state": ost,
                     "pct": float(obj_pcts[i]) if i < len(obj_pcts) else 0.0,
                     "detail": o.get("pipeline_label", ""), "kind": "object", "right": ""})
    # combine/finalize row
    need_combine = bool(job.get("need_combine"))
    if need_combine:
        if phase == "combine" and state == "running":
            cstate = "active"
        elif phase in ("finalize",) or state == "done":
            cstate = "done"
        else:
            cstate = "queued"
        if state in ("error", "cancelled") and phase == "combine":
            cstate = state
        rows.append({"label": "Combine mattes", "state": cstate, "pct": float(job.get("combine_frac", 0.0) or 0.0),
                     "detail": "union of objects", "kind": "combine", "right": ""})

    done_objs = 0.0
    for i in range(len(objs)):
        if i < len(obj_states) and obj_states[i] == "done":
            done_objs += 1.0
    if state == "done":
        pct = 1.0
        phase_kind = "done"
        phase_text = "Done"
        detail = str(job.get("done_msg") or job.get("message") or "")
        pipeline = ""
        for r in rows:
            if r["state"] not in ("error", "cancelled"):
                r["state"] = "done"
                r["pct"] = 1.0
    elif state in ("error", "cancelled"):
        txt = str(job.get("message") or ("cancelled" if state == "cancelled" else "error"))
        phase_kind = state
        phase_text = "Cancelled" if state == "cancelled" else "Bake failed"
        detail = txt
        pipeline = ""
    elif job.get("cancelled"):
        phase_kind = phase
        phase_text = "Cancelling"
        detail = "waiting for engine to stop safely\u2026"
        pipeline = ""
    elif phase == "plate":
        pct = w_plate * plate_pct
        phase_kind = "plate"
        phase_text = "Caching plate"
        pipeline = "frames %d\u2013%d" % (plate_first, plate_last)
        detail = "%d of %d frame%s cached%s" % (min(plate_done, plate_total), plate_total, "" if plate_total == 1 else "s",
                                                " (resuming)" if job.get("resume") else "")
    elif phase == "autotune" and probe:
        cur = probe.get("cur") or {}
        epct = float(probe.get("engine_pct", 0.0) or 0.0)
        frac = (probe_done + max(0.0, min(1.0, epct))) / float(probe_total)
        pct = w_plate + w_tune * max(0.0, min(1.0, frac))
        phase_kind = "autotune"
        oi = int(cur.get("obj_index", 0))
        o = objs[oi] if 0 <= oi < len(objs) else {}
        ci, ct = int(cur.get("cand_index", 0)), max(1, int(cur.get("cand_total", 1)))
        phase_text = "Auto-selecting preset \u00b7 %s" % o.get("label", "object")
        pipeline = "candidate %d of %d%s" % (ci + 1, ct, (" \u00b7 " + cur.get("note")) if cur.get("note") else "")
        stg = job.get("engine_stage_label") or ""
        detail = ((stg + ": ") if stg else "") + str(job.get("engine_detail") or "testing candidate")
    elif phase == "engine" and objs:
        oi = min(max(0, int(job.get("obj_index", 0))), len(objs) - 1)
        o = objs[oi]
        epct = max(0.0, min(1.0, float(job.get("engine_pct", 0.0) or 0.0)))
        done_eff = done_objs + epct
        pct = w_plate + w_tune + w_objs * (done_eff / float(n))
        phase_kind = "engine"
        phase_text = "Object %d of %d \u00b7 %s" % (oi + 1, len(objs), o.get("label", "object"))
        pipeline = o.get("pipeline_label", "")
        stg = job.get("engine_stage_label") or ""
        raw = str(job.get("engine_detail") or "")
        detail = raw if raw else ("Working" + ((" \u00b7 " + stg) if stg else ""))
        if job.get("preview_note"):
            headline = headline + " \u00b7 " + job["preview_note"]
    elif phase == "combine":
        cf = max(0.0, min(1.0, float(job.get("combine_frac", 0.0) or 0.0)))
        pct = w_plate + w_tune + w_objs + w_fin * (0.85 * cf)
        phase_kind = "combine"
        phase_text = "Combining mattes"
        ct = max(1, int(job.get("combine_total", total_frames)))
        cdone = min(ct, int(round(cf * ct)))
        detail = "writing Combined matte \u00b7 %d/%d frames" % (cdone, ct)
        pipeline = "pixel-wise max union"
    elif phase == "finalize":
        pct = 99.0
        phase_kind = "finalize"
        phase_text = "Finalizing"
        detail = "verifying outputs and refreshing readers\u2026"
    else:
        phase_text = "Starting"
        detail = "preparing bake"
    pv = 1.0 if state == "done" else max(0.0, min(1.0, float(pct) / 100.0))
    try:
        job["last_pct_val"] = pv
    except Exception:
        pass
    elapsed = max(0.0, time.time() - float(job.get("started", time.time())))
    if state == "running" and elapsed < 2.0 and pv <= 0.005:
        elapsed = max(0.0, elapsed)
    eta = None
    if state == "running" and pv >= 0.02 and elapsed >= 2.0 and pv < 0.999:
        try:
            eta = max(0.0, elapsed * (1.0 - pv) / max(1e-6, pv))
            if eta > 6 * 3600:
                eta = None
        except Exception:
            eta = None
    panel_bits = []
    if state == "running":
        panel_bits.append("Baking %3d%% %s" % (int(round(pv * 100)), _bar_text(pv)))
        panel_bits.append(phase_text + ((" \u00b7 " + pipeline) if pipeline else ""))
        third = detail
        tail = "elapsed " + _fmt_mmss(elapsed) + ((" \u00b7 ETA ~" + _fmt_mmss(eta)) if eta is not None else "")
        panel_bits.append((third + " \u00b7 " + tail).strip(" \u00b7"))
        panel_text = "\n".join(panel_bits)
    else:
        panel_text = ""
    return {
        "state": state, "phase": phase, "phase_kind": phase_kind, "pct": round(float(pv), 4),  # 0..1
        "phase_text": phase_text, "pipeline": pipeline, "headline": headline, "detail": detail,
        "elapsed": round(elapsed, 2), "eta": None if eta is None else round(eta, 1),
        "rows": rows, "can_cancel": state == "running", "panel_text": panel_text,
        "error": str(job.get("error_detail") or "") if state == "error" else "",
        "node": job.get("node_name", ""),
    }


def _update_graph_badge(node, job, snap, force=False):
    try:
        pv = max(0.0, min(1.0, float(snap.get("pct", 0.0) or 0.0)))
        state = snap.get("state", "running")
        kind = snap.get("phase_kind", "")
        bar = "\u25b0" * int(round(pv * 8)) + "\u25b1" * (8 - int(round(pv * 8)))
        if state == "running":
            if kind == "autotune":
                txt = "%s %d%% \u00b7 tuning" % (bar, int(round(pv * 100)))
                base = (74, 144, 226)
            elif kind == "engine":
                nobj = max(1, len((job.get("plan") or {}).get("objects") or []))
                txt = "%s %d%% \u00b7 obj %d/%d" % (bar, int(round(pv * 100)), min(nobj, int(job.get("obj_index", 0)) + 1), nobj)
                base = (46, 138, 224)
            elif kind == "combine":
                txt = "%s %d%% \u00b7 combine" % (bar, int(round(pv * 100)))
                base = (46, 138, 224)
            elif kind == "plate":
                txt = "%s %d%% \u00b7 plate" % (bar, int(round(pv * 100)))
                base = (46, 138, 224)
            else:
                txt = "%s %d%%" % (bar, int(round(pv * 100)))
                base = (46, 138, 224)
            pulse = int(time.time() * 2.0) % 2 == 0
            rgb = tuple(min(255, c + (28 if pulse else 0)) for c in base)
        elif state == "done":
            txt = "done \u00b7 100%"
            rgb = (53, 179, 107)
        elif state == "cancelled":
            txt = "cancelled"
            rgb = (211, 154, 46)
        else:
            txt = "error"
            rgb = (224, 85, 77)
        try:
            if node.knob("label"):
                node["label"].setValue(txt)
        except Exception:
            pass
        try:
            node["tile_color"].setValue((rgb[0] << 24) | (rgb[1] << 16) | (rgb[2] << 8) | 0xFF)
        except Exception:
            pass
    except Exception:
        pass


def _clear_graph_badge(node, job):
    try:
        if node.knob("label"):
            node["label"].setValue(job.get("orig_label", "") or "")
    except Exception:
        pass
    try:
        node["tile_color"].setValue(int(job.get("orig_tile", 0xE08A2EFF)))
    except Exception:
        pass


def _push_progress(node, job, force=False):
    now = time.time()
    if not force and now - job.get("last_push", 0.0) < 0.1:
        return None
    job["last_push"] = now
    snap = _progress_snapshot(job)
    job["snap"] = snap
    _set_json_knob(node, "progress_json", snap)
    if snap.get("panel_text") and snap["panel_text"] != job.get("last_panel"):
        try:
            node["status"].setValue(snap["panel_text"])
        except Exception:
            pass
        job["last_panel"] = snap["panel_text"]
    if force or now - job.get("last_badge", 0.0) >= 0.35:
        _update_graph_badge(node, job, snap, force=force)
        job["last_badge"] = now
    return snap


# ---------------------------------------------------------------- plate cache (chunked + progress)
def _plate_complete(cache, first, last):
    try:
        for f in range(int(first), int(last) + 1):
            p = os.path.join(cache, "plate", "plate.%06d.exr" % int(f))
            if not os.path.isfile(p):
                return False
        return True
    except Exception:
        return False


def _render_plate(node, first, last, progress_cb=None, cancel_cb=None, chunk=8):
    cache = _cache_dir(node)
    wp = _inner(node, "Write_plate")
    if wp is None:
        raise RuntimeError("Rotoist node is missing its internal Write_plate node (recreate the Rotoist node).")
    proxy_was_on = _proxy_state()
    if proxy_was_on:
        _set_proxy(False)
    total = int(last) - int(first) + 1
    done = 0
    try:
        node["rendering"].setValue(1)
        f = int(first)
        while f <= int(last):
            if cancel_cb and cancel_cb():
                raise _BakeCancelled("cancelled")
            e = min(int(last), f + max(1, int(chunk)) - 1)
            nuke.execute(wp, int(f), int(e), 1)
            done += (e - f + 1)
            if progress_cb:
                try:
                    progress_cb(done, total)
                except Exception:
                    pass
            _ui_pump()
            f = e + 1
    finally:
        try:
            node["rendering"].setValue(0)
        except Exception:
            pass
        if proxy_was_on:
            _set_proxy(True)
    missing = []
    for f in range(int(first), int(last) + 1):
        p = os.path.join(cache, "plate", "plate.%06d.exr" % int(f))
        if not os.path.isfile(p):
            missing.append("plate.%06d.exr" % int(f))
            if len(missing) >= 4:
                break
    if missing:
        raise RuntimeError("Plate cache render failed (missing %s in %s/plate)" % (", ".join(missing), cache))


# ---------------------------------------------------------------- auto-tune probe state machine
def _probe_frames(job):
    first, last, ref = int(job["first"]), int(job["last"]), int(job.get("ref_frame", job["first"]))
    if last <= first:
        return [first]
    rf = min(max(ref, first), last)
    if rf < last:
        return [rf, rf + 1]
    return [rf - 1, rf]


def _probe_setup(node, job):
    plan = job["plan"]
    tasks = []
    for oi, obj in enumerate(plan.get("objects") or []):
        at = obj.get("auto_tune") or {}
        cands = at.get("candidates") or []
        if not (at.get("enabled") and len(cands) > 1) or obj.get("green_screen"):
            continue
        if at.get("method") in ("probe", "probe-cached") and at.get("result"):
            continue
        safe = obj.get("safe_label") or ("obj%02d" % int(obj.get("id", oi + 1)))
        for ci, cand in enumerate(cands):
            rel = "work/auto_probe/obj%02d_%s/cand%d/matte.####.png" % (int(obj.get("id", oi + 1)), safe, ci)
            notes = at.get("candidate_notes") or []
            tasks.append({"obj_index": oi, "cand_index": ci, "cand_total": len(cands), "pipeline": cand,
                          "note": notes[ci] if ci < len(notes) else "", "rel": rel})
    if not tasks:
        return False
    job["probe"] = {"tasks": tasks, "index": 0, "results": {}, "frames": _probe_frames(job), "engine_pct": 0.0,
                    "total": len(tasks), "cur": None, "started": time.time()}
    job["need_autotune"] = True
    return True


def _probe_record_failure(job, task, err):
    pr = job["probe"]
    pr.setdefault("results", {}).setdefault(task["obj_index"], []).append({
        "cand_index": task["cand_index"], "note": task.get("note", ""), "score": None, "ok": False,
        "error": str(err)[:300], "pipeline": task["pipeline"],
    })


def _start_probe_task(node, job):
    pr = job.get("probe")
    if pr is None:
        _start_objects(node, job)
        return
    tasks = pr.get("tasks") or []
    idx = int(pr.get("index", 0))
    if idx >= len(tasks):
        _finish_probe(node, job)
        return
    task = tasks[idx]
    plan, cache = job["plan"], job["cache"]
    obj = plan["objects"][task["obj_index"]]
    pr["cur"] = task
    pr["engine_pct"] = 0.0
    job["phase"] = "autotune"
    job["engine_pct"] = 0.0
    job["engine_detail"] = "starting candidate"
    job["engine_stage_label"] = "Preparing"
    out_pat = cache + "/" + task["rel"]
    try:
        os.makedirs(os.path.dirname(out_pat), exist_ok=True)
        for fn in os.listdir(os.path.dirname(out_pat)):
            if fn.startswith("matte."):
                try:
                    os.remove(os.path.join(os.path.dirname(out_pat), fn))
                except Exception:
                    pass
        pf = pr["frames"]
        # Probe only the ViTMatte stage for ViTMatte -> CorridorKey candidates: the hint matte decides the
        # model/trimap/guide/guided choice much faster; CorridorKey still runs once on the final chosen pipeline.
        probe_pipe = dict(task["pipeline"])
        if probe_pipe.get("refiner") == "vitmatte_ck":
            probe_pipe["refiner"] = "vitmatte"
        eng = _configure_engine(node, cache, plan, obj, pf[0], pf[-1], job["ref_frame"],
                                pipeline=probe_pipe, output_pattern=out_pat)
        _status(node, "auto-tuning %s: candidate %d/%d (%s)\u2026" % (
            obj.get("label", "object"), task["cand_index"] + 1, task["cand_total"], task.get("note", "")), log=False)
        _push_progress(node, job, force=True)
        eng.knob("Bake").execute()
    except Exception as exc:
        _probe_record_failure(job, task, str(exc))
        pr["index"] = idx + 1
        _start_probe_task(node, job)


def _score_probe_candidate(node, job, task):
    plan, cache = job["plan"], job["cache"]
    obj = plan["objects"][task["obj_index"]]
    mask_abs = cache + "/" + str(obj.get("mask_rel", "")).lstrip("/")
    ref_png = cache + "/analysis/reference.png"
    if not os.path.isfile(ref_png):
        try:
            render_reference(node, int(job["ref_frame"]))
        except Exception:
            pass
    if not os.path.isfile(mask_abs):
        return {"ok": False, "error": "selection mask missing: " + mask_abs}
    if not os.path.isfile(ref_png):
        return {"ok": False, "error": "reference image missing: " + ref_png}
    py = _python_exe()
    script = _program_root() + "/engine/rotoist_score.py"
    if not py or not os.path.isfile(script):
        return {"ok": False, "error": "scoring helper/python missing"}
    req = {"plate": ref_png, "mask": mask_abs, "pattern": cache + "/" + task["rel"],
           "frames": job["probe"]["frames"], "ref_frame": int(job["ref_frame"]), "work_max": 1024}
    try:
        r = subprocess.run([py, script, json.dumps(req)], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=120, env=_subprocess_env(),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = None
        for line in (r.stdout or "").splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    out = json.loads(line)
                except Exception:
                    pass
        if not isinstance(out, dict):
            return {"ok": False, "error": "scoring failed (exit %d): %s" % (r.returncode, ((r.stderr or r.stdout or "")[-200:]))}
        return out
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _poll_autotune(node, job):
    pr = job.get("probe") or {}
    tasks = pr.get("tasks") or []
    idx = int(pr.get("index", 0))
    if idx >= len(tasks):
        _finish_probe(node, job)
        return
    eng = _inner(node, "Engine")
    if eng is None:
        _finish_job(node, job, False, "error: internal engine node missing")
        return
    try:
        st = str(eng.knob("Status").value() or "")
        pct = float(eng.knob("Progress").value() or 0.0)
    except Exception:
        st, pct = "", 0.0
    if st.startswith("done:"):
        task = tasks[idx]
        res = _score_probe_candidate(node, job, task)
        res.update({"cand_index": task["cand_index"], "note": task.get("note", ""), "pipeline": task["pipeline"]})
        if res.get("ok"):
            res["score"] = float(res.get("score", 0.0))
        pr.setdefault("results", {}).setdefault(task["obj_index"], []).append(res)
        pr["index"] = idx + 1
        pr["engine_pct"] = 0.0
        _start_probe_task(node, job)
        return
    if st.startswith("error:") or st.startswith("cancelled"):
        task = tasks[idx]
        _probe_record_failure(job, task, st)
        pr["index"] = idx + 1
        pr["engine_pct"] = 0.0
        _start_probe_task(node, job)
        return
    stage, detail = _parse_engine_status(st)
    job["engine_pct"] = max(0.0, min(1.0, pct))
    job["engine_detail"] = detail or "testing candidate"
    job["engine_stage_label"] = _engine_stage_label(stage)
    pr["engine_pct"] = job["engine_pct"]
    _push_progress(node, job)


def _finish_probe(node, job):
    plan, cache = job["plan"], job["cache"]
    pr = job.get("probe") or {}
    results = pr.get("results") or {}
    chosen_summary = []
    for oi, obj in enumerate(plan.get("objects") or []):
        rs = results.get(oi) or []
        if not rs:
            continue
        at = obj.get("auto_tune") or {}
        okrs = [r for r in rs if r.get("ok") and r.get("score") is not None]
        if okrs:
            best = max(okrs, key=lambda r: r["score"])
            cand = dict(best.get("pipeline") or obj.get("pipeline") or {})
            cand.pop("_note", None)
            obj["pipeline"] = cand
            p = obj["pipeline"]
            obj["pipeline_label"] = rotoist_plan.pipeline_label(p)
            obj["uses_ck"] = p.get("refiner") in ("corridorkey", "vitmatte_ck")
            note = best.get("note") or ("preset %d" % (int(best.get("cand_index", 0)) + 1))
            base_reason = str(obj.get("reason") or "")
            obj["reason"] = "%s | auto-probe chose %s (score %.2f of %d)" % (base_reason, note, float(best["score"]), len(rs))
            at.update({"method": "probe", "enabled": True, "chosen_index": int(best.get("cand_index", 0)),
                       "result": {"score": float(best["score"]), "components": best.get("components") or {}, "note": note},
                       "results": [{"cand_index": r.get("cand_index"), "note": r.get("note"), "score": r.get("score"),
                                    "ok": bool(r.get("ok")), "error": r.get("error", "")} for r in rs]})
            chosen_summary.append("%s -> %s (%.2f)" % (obj.get("label", "object"), obj["pipeline_label"], float(best["score"])))
        else:
            at.update({"method": "heuristic", "enabled": True, "result": {"error": "all probe candidates failed"},
                       "results": [{"cand_index": r.get("cand_index"), "note": r.get("note"), "score": r.get("score"),
                                    "ok": bool(r.get("ok")), "error": r.get("error", "")} for r in rs]})
        obj["auto_tune"] = at
    plan["ck_passes"] = sum(1 for o in plan.get("objects") or [] if o.get("uses_ck"))
    job["autotune_done"] = True
    try:
        shutil.rmtree(cache + "/work/auto_probe", ignore_errors=True)
    except Exception:
        pass
    _set_json_knob(node, "plan_json", plan)
    try:
        os.makedirs(cache + "/analysis", exist_ok=True)
        with open(cache + "/analysis/plan.json", "w", encoding="utf-8") as f:
            json.dump(plan, f, indent=1)
    except Exception:
        pass
    if chosen_summary:
        _status(node, "auto-selected preset: " + "; ".join(chosen_summary), log=True)
    _persist_run_state(cache, job, "running")
    _push_progress(node, job, force=True)
    _start_objects(node, job)


# ---------------------------------------------------------------- live preview during bake
def _live_preview_step(node, job, force=False):
    try:
        plan, cache = job.get("plan") or {}, job.get("cache", "")
        objs = plan.get("objects") or []
        if job.get("phase") != "engine" or not objs:
            return
        idx = int(job.get("obj_index", 0))
        if idx < 0 or idx >= len(objs):
            return
        now = time.time()
        if not force and now - job.get("last_live", 0.0) < 1.5:
            return
        obj = objs[idx]
        rel = obj.get("engine_output_rel") or ""
        if not rel:
            return
        pat = cache + "/" + str(rel).lstrip("/")
        first, last = int(job["first"]), int(job["last"])
        found = []
        for f in range(first, last + 1):
            if os.path.isfile(_format_frame_path(pat, f)):
                found.append(f)
        if not found:
            return
        maxf = max(found)
        cnt = len(found)
        if cnt == job.get("live_count") and maxf == job.get("live_maxf") and not force:
            return
        # only show a contiguous prefix from the first frame (Read pattern ranges otherwise show black gaps)
        if min(found) != first:
            return
        _set_preview_read_pattern(node, pat, first, maxf, reload=True)
        try:
            node["ready"].setValue(1)
        except Exception:
            pass
        job["last_live"] = now
        job["live_count"] = cnt
        job["live_maxf"] = maxf
        job["preview_note"] = "preview: object %d/%d \u00b7 %d/%d frames" % (idx + 1, len(objs), cnt, last - first + 1)
    except Exception:
        pass


# ---------------------------------------------------------------- object jobs
def _start_object(node, job, idx):
    plan, cache = job["plan"], job["cache"]
    obj = plan["objects"][idx]
    job["obj_index"] = idx
    job["phase"] = "engine"
    job["last_pct"] = -1
    job["engine_pct"] = 0.0
    job["engine_detail"] = "Preparing"
    job["engine_stage_label"] = "Preparing models"
    job["preview_note"] = ""
    job["live_count"] = -1
    job["live_maxf"] = -1
    job["last_live"] = 0.0
    states = job.setdefault("obj_states", ["queued"] * len(plan["objects"]))
    pcts = job.setdefault("obj_pcts", [0.0] * len(plan["objects"]))
    if idx < len(states):
        states[idx] = "active"
    if idx < len(pcts):
        pcts[idx] = 0.0
    job["obj_t0"] = time.time()
    try:
        eng = _configure_engine(node, cache, plan, obj, job["first"], job["last"], job["ref_frame"])
        _status(node, "object %d/%d (%s): starting %s\u2026" % (
            idx + 1, len(plan["objects"]), obj.get("label", "object"), obj.get("pipeline_label", "")), log=True)
        _push_progress(node, job, force=True)
        eng.knob("Bake").execute()
    except Exception as exc:
        _finish_job(node, job, False, "error: %s" % exc)


def _objects_complete(node, job):
    if job.get("need_combine"):
        _begin_combine(node, job)
    else:
        job["phase"] = "finalize"
        _finish_success(node, job)


def _poll_engine(node, job):
    plan = job["plan"]
    idx = int(job.get("obj_index", 0))
    objs = plan.get("objects") or []
    if idx < 0 or idx >= len(objs):
        _finish_job(node, job, False, "error: invalid object index")
        return
    obj = objs[idx]
    eng = _inner(node, "Engine")
    if eng is None:
        _finish_job(node, job, False, "error: internal engine node missing")
        return
    try:
        st = str(eng.knob("Status").value() or "")
        pct = float(eng.knob("Progress").value() or 0.0)
    except Exception:
        st, pct = "", 0.0
    if st.startswith("done:"):
        miss = _missing_outputs(job["cache"], obj["engine_output_rel"], job["first"], job["last"])
        if miss:
            _finish_job(node, job, False, "error: %s engine output missing: %s" % (obj.get("label", "object"), ", ".join(miss)))
            return
        states = job.setdefault("obj_states", ["queued"] * len(objs))
        pcts = job.setdefault("obj_pcts", [0.0] * len(objs))
        if idx < len(states):
            states[idx] = "done"
        if idx < len(pcts):
            pcts[idx] = 1.0
        secs = max(0.01, time.time() - float(job.get("obj_t0", time.time())))
        rec = _record_timing(job["cache"], obj, secs, int(job["last"]) - int(job["first"]) + 1)
        if rec:
            job.setdefault("timing_records", []).append(rec)
        # show completed object matte (live preview)
        try:
            rel = obj.get("engine_output_rel") or ""
            if rel:
                pat = job["cache"] + "/" + str(rel).lstrip("/")
                _set_preview_read_pattern(node, pat, int(job["first"]), int(job["last"]), reload=True)
                node["ready"].setValue(1)
        except Exception:
            pass
        _status(node, "object %d/%d (%s): done in %.1fs" % (idx + 1, len(objs), obj.get("label", "object"), secs), log=True)
        nxt = idx + 1
        if nxt < len(objs):
            _start_object(node, job, nxt)
        else:
            _objects_complete(node, job)
        return
    if st.startswith("error:") or st.startswith("cancelled"):
        _finish_job(node, job, False, st if st.startswith("error:") else "cancelled",
                    state=("cancelled" if st.startswith("cancelled") else "error"))
        return
    stage, detail = _parse_engine_status(st)
    job["engine_pct"] = max(0.0, min(1.0, pct))
    job["engine_detail"] = detail or "working"
    job["engine_stage_label"] = _engine_stage_label(stage)
    pcts = job.setdefault("obj_pcts", [0.0] * len(objs))
    if idx < len(pcts):
        pcts[idx] = job["engine_pct"]
    _live_preview_step(node, job)
    _push_progress(node, job)


# ---------------------------------------------------------------- combine / finalize
def _begin_combine(node, job):
    plan, cache = job["plan"], job["cache"]
    cli = _cli_path()
    if not os.path.isfile(cli):
        _finish_job(node, job, False, "error: rotoist_cli.exe not found: %s" % cli)
        return
    inputs = []
    try:
        for o in plan["objects"]:
            rel = o["engine_output_rel"] if plan["outputs"].get("separate") else o["work_output_rel"]
            d = os.path.dirname(os.path.join(cache, rel))
            inputs.append(d)
        out_pat = os.path.join(cache, plan["combined_rel"])
        cmd = [cli, "combine-mattes", "--output", out_pat, "--first", str(int(job["first"])), "--last", str(int(job["last"]))] + inputs
        env = dict(os.environ)
        nd = _nuke_dir()
        if nd:
            env["PATH"] = nd + os.pathsep + env.get("PATH", "")
        os.makedirs(cache + "/logs", exist_ok=True)
        logp = cache + "/logs/combine.log"
        with open(logp, "w", encoding="utf-8") as f:
            f.write(" ".join(cmd) + "\n")
        lf = open(logp, "ab")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, creationflags=flags)
        job["phase"] = "combine"
        job["combine_proc"] = proc
        job["combine_log_file"] = lf
        job["combine_log_path"] = logp
        job["combine_total"] = int(job["last"]) - int(job["first"]) + 1
        job["combine_frac"] = 0.0
        job["combine_out"] = out_pat
        job["combine_t0"] = time.time()
        if job.get("preview_note"):
            job["preview_note"] = "combining mattes"
        _status(node, "combining mattes (union)\u2026", log=True)
        _push_progress(node, job, force=True)
    except Exception as exc:
        _finish_job(node, job, False, "error: %s" % exc)


def _poll_combine(node, job):
    proc = job.get("combine_proc")
    if proc is None:
        _finish_job(node, job, False, "error: combine process missing")
        return
    out_pat = job.get("combine_out", "")
    total = max(1, int(job.get("combine_total", 1)))
    first = int(job["first"])
    cnt = 0
    for i in range(total):
        if out_pat and os.path.isfile(_format_frame_path(out_pat, first + i)):
            cnt += 1
    job["combine_frac"] = max(float(job.get("combine_frac", 0.0) or 0.0), cnt / float(total))
    _push_progress(node, job)
    rc = proc.poll()
    if rc is None:
        return
    lf = job.get("combine_log_file")
    if lf is not None:
        try:
            lf.close()
        except Exception:
            pass
        job["combine_log_file"] = None
    job["combine_proc"] = None
    job["combine_frac"] = 1.0
    if rc != 0:
        tail = _tail_text(job.get("combine_log_path", ""), 8)
        _finish_job(node, job, False, "error: combine-mattes failed (exit %d): %s" % (int(rc), tail.replace("\n", " ")[-300:]))
        return
    job["phase"] = "finalize"
    _push_progress(node, job, force=True)
    _finish_success(node, job)


def _finish_job(node, job, ok, message, state=None):
    name = job.get("node_name", "")
    timer = job.get("timer")
    if timer is not None:
        try:
            timer.stop()
        except Exception:
            pass
    if _JOBS.get(name) is job:
        try:
            _JOBS.pop(name, None)
        except Exception:
            pass
    # stop combine process if still running
    proc = job.get("combine_proc")
    if proc is not None:
        try:
            proc.kill()
        except Exception:
            pass
        lf = job.get("combine_log_file")
        if lf is not None:
            try:
                lf.close()
            except Exception:
                pass
        job["combine_proc"] = None
    try:
        node["job_running"].setValue(0)
    except Exception:
        pass
    try:
        if node.knob("progress_json") is not None:
            node["progress_json"].setValue("")
    except Exception:
        pass
    _clear_graph_badge(node, job)
    job["phase"] = state or ("done" if ok else ("cancelled" if str(message).startswith("cancelled") else "error"))
    job["state"] = "done" if ok else ("cancelled" if (state == "cancelled" or str(message).startswith("cancelled")) else "error")
    job["message"] = message
    job["elapsed_final"] = max(0.0, time.time() - float(job.get("started", time.time())))
    if job["state"] == "error":
        tail = _tail_text(job.get("cache", "") + "/logs/rotoist_simple.log", 4, 400)
        job["error_detail"] = str(message) + (("\n" + tail) if tail else "")
    snap = _progress_snapshot(job)
    job["snap"] = snap
    try:
        if node.knob("progress_json") is not None:
            node["progress_json"].setValue(json.dumps(snap))
    except Exception:
        pass
    if ok:
        try:
            node["ready"].setValue(1)
        except Exception:
            pass
        try:
            plan = job.get("plan") or {}
            plan["timing_estimate"] = rotoist_plan.estimate_plan_seconds(plan, _load_timing_history(job["cache"]))
            _set_json_knob(node, "plan_json", plan)
            with open(job["cache"] + "/analysis/plan.json", "w", encoding="utf-8") as _pf:
                json.dump(plan, _pf, indent=1)
        except Exception:
            pass
        _write_info(node, job["cache"], job.get("selection"), job.get("plan"), status="done", first=job["first"], last=job["last"])
        _status(node, message, log=True)
        _persist_run_state(job["cache"], job, "done")
        _schedule_post_finish_refresh(node)
    else:
        try:
            node["ready"].setValue(0)
        except Exception:
            pass
        _write_info(node, job["cache"], job.get("selection"), job["plan"], status=message, first=job["first"], last=job["last"])
        _status(node, message, log=True)
        try:
            _persist_run_state(job["cache"], job, job["state"])
        except Exception:
            pass


def _finish_success(node, job):
    plan, cache = job["plan"], job["cache"]
    missing = []
    if plan.get("green_screen"):
        missing = _missing_outputs(cache, plan["combined_rel"], job["first"], job["last"])
    else:
        if plan["outputs"].get("combined"):
            m = _missing_outputs(cache, plan["combined_rel"], job["first"], job["last"])
            if m:
                missing.append("combined: " + ",".join(m))
        if plan["outputs"].get("separate"):
            for o in plan["objects"]:
                m = _missing_outputs(cache, o["final_output_rel"], job["first"], job["last"])
                if m:
                    missing.append("%s: %s" % (o["label"], ",".join(m)))
    if missing:
        _finish_job(node, job, False, "error: output files missing: %s" % "; ".join(missing))
        return
    selection = job.get("selection") or {}
    items = _selection_summary_items(node, selection, plan)
    want_key = "combined" if any(it.get("key") == "combined" for it in items) else (items[0].get("key") if items else None)
    if plan.get("green_screen"):
        span_first, span_last = _baked_span(node, cache, selection)
        cur = _keying_plan_item(plan)
        disk = _keying_variant_items_on_disk(cache, span_first, span_last)
        merged, seen = [], set()
        if cur:
            merged.append(cur); seen.add(cur.get("key"))
        for it in disk:
            if it.get("key") not in seen:
                merged.append(it); seen.add(it.get("key"))
        if merged:
            items = merged
            want_key = cur.get("key") if cur else merged[0].get("key")
    _set_json_knob(node, "preview_items", items)
    _set_preview_choices(node, items, current_key=want_key)
    outs = []
    if plan["outputs"].get("combined"):
        outs.append("Combined")
    if plan["outputs"].get("separate"):
        outs.append("Separate")
    msg = "done: %d object%s \u00b7 %s \u00b7 %d frame%s \u00b7 cache %s" % (
        len(plan["objects"]), "" if len(plan["objects"]) == 1 else "s", " + ".join(outs),
        int(job["last"]) - int(job["first"]) + 1, "" if int(job["last"]) == int(job["first"]) else "s", cache)
    kk = job.get("keying") or {}
    if kk and int(kk.get("skipped", 0) or 0) > 0:
        msg += " \u00b7 keying range %d\u2013%d (%d of %d frames)" % (
            int(kk.get("first", 0)), int(kk.get("last", 0)), int(kk.get("frames", 0)),
            int(kk.get("node_last", 0)) - int(kk.get("node_first", 0)) + 1)
    job["done_msg"] = msg
    _finish_job(node, job, True, msg)


def _post_finish_ui_refresh(node):
    try:
        if nuke.toNode(node.fullName()) is None:
            return
    except Exception:
        return
    try:
        _update_preview_read(node)
    except Exception:
        pass
    try:
        make_reads(node, quiet=True)
    except Exception:
        pass


def _schedule_post_finish_refresh(node):
    """Refresh preview/readers after bake completion without nesting Nuke executions inside the poll timer."""
    if not nuke.GUI:
        _post_finish_ui_refresh(node)
        return
    try:
        from PySide6 import QtCore
        QtCore.QTimer.singleShot(0, lambda n=node: _post_finish_ui_refresh(n))
    except Exception:
        _post_finish_ui_refresh(node)


# ---------------------------------------------------------------- cancel / poll / run
def _request_engine_cancel(node, job):
    """Ask the native engine to stop once (cooperative cancel). Keep the job alive until it acknowledges."""
    if job.get("cancel_requested"):
        return
    job["cancel_requested"] = True
    try:
        eng = _inner(node, "Engine")
        if eng is not None and eng.knob("Cancel_bake") is not None:
            eng.knob("Cancel_bake").execute()
    except Exception:
        pass
    _status(node, "cancelling\u2026 (waiting for engine to stop)", log=True)
    try:
        _push_progress(node, job, force=True)
    except Exception:
        pass


def _poll_engine_cancel(node, job):
    """Wait for the engine's bake thread to reach a terminal status before marking the Rotoist job cancelled."""
    if not job.get("cancel_requested"):
        _request_engine_cancel(node, job)
    eng = _inner(node, "Engine")
    st = ""
    if eng is not None:
        try:
            st = str(eng.knob("Status").value() or "")
        except Exception:
            st = ""
    low = st.strip().lower()
    if eng is None or low.startswith(("cancelled", "error:", "done:")):
        _finish_job(node, job, False, "cancelled", state="cancelled")
        return
    try:
        _push_progress(node, job)
    except Exception:
        pass


def _handle_cancel(node, job):
    phase = job.get("phase")
    if phase in ("engine", "autotune"):
        _request_engine_cancel(node, job)
        return
    proc = job.get("combine_proc")
    if proc is not None:
        try:
            proc.kill()
        except Exception:
            pass
        lf = job.get("combine_log_file")
        if lf is not None:
            try:
                lf.close()
            except Exception:
                pass
        job["combine_proc"] = None
    _finish_job(node, job, False, "cancelled", state="cancelled")


def _poll(node_name):
    node = nuke.toNode(node_name)
    job = _JOBS.get(node_name)
    if job is None:
        return
    if node is None:
        timer = job.get("timer")
        if timer is not None:
            try:
                timer.stop()
            except Exception:
                pass
        _JOBS.pop(node_name, None)
        return
    phase = job.get("phase", "")
    if job.get("cancelled"):
        if phase == "plate":
            _push_progress(node, job)
            return          # the chunked plate loop aborts at the next chunk and run() finishes the job
        if phase in ("engine", "autotune"):
            _poll_engine_cancel(node, job)
            return
        _handle_cancel(node, job)
        return
    if phase == "plate":
        _push_progress(node, job)
        return
    if phase == "autotune":
        _poll_autotune(node, job)
        return
    if phase == "engine":
        _poll_engine(node, job)
        return
    if phase == "combine":
        _poll_combine(node, job)
        return
    if phase == "finalize":
        _finish_success(node, job)
        return


def _begin_plate(node, job):
    cache = job["cache"]
    first, last = int(job.get("plate_first", job.get("first", 0))), int(job.get("plate_last", job.get("last", 0)))
    total = last - first + 1
    if job.get("reuse_plate") and _plate_complete(cache, first, last):
        job["plate_done"] = total
        job["plate_pct"] = 1.0
        job["reused_plate"] = True
        _status(node, "plate cache reused: %d frame%s in cache" % (total, "" if total == 1 else "s"), log=True)
        _push_progress(node, job, force=True)
        return
    job["phase"] = "plate"
    job["plate_done"] = 0
    job["plate_pct"] = 0.0
    def prog(done, tot):
        job["plate_done"] = int(done)
        job["plate_pct"] = float(done) / float(max(1, tot))
        _push_progress(node, job)
    def canc():
        return bool(job.get("cancelled")) or (_JOBS.get(job["node_name"]) is not job)
    _render_plate(node, first, last, progress_cb=prog, cancel_cb=canc, chunk=8)
    job["plate_done"] = total
    job["plate_pct"] = 1.0
    _push_progress(node, job, force=True)


def _after_plate(node, job):
    if job.get("cancelled"):
        _finish_job(node, job, False, "cancelled", state="cancelled")
        return
    if job.get("is_keying") and job.get("keying") is None:
        try:
            _scan_keying_range(node, job)
        except _BakeCancelled:
            raise
        except Exception as exc:
            _status(node, "chroma keying range scan failed (%s) \u2014 keying the cached range" % exc, log=True)
        if job.get("cancelled"):
            _finish_job(node, job, False, "cancelled", state="cancelled")
            return
    if job.get("need_autotune") and not job.get("skip_probe"):
        if _probe_setup(node, job):
            _push_progress(node, job, force=True)
            _start_probe_task(node, job)
            return
        job["need_autotune"] = False
    _start_objects(node, job)


def _start_objects(node, job):
    objs = (job.get("plan") or {}).get("objects") or []
    job["obj_states"] = ["queued"] * len(objs)
    job["obj_pcts"] = [0.0] * len(objs)
    if not objs:
        _finish_job(node, job, False, "error: no objects to bake")
        return
    job["phase"] = "engine"
    _start_object(node, job, 0)


def run(node, _after_review=False):
    """Run the planned job. GUI: background engine + QTimer polling; headless: blocking poll loop."""
    if nuke.toNode(node.fullName()) is None:
        return "error: node missing"
    _ensure_runtime_knobs(node)
    if _is_running(node):
        nuke.message("Rotoist is already running for this node.")
        return "running"
    cache = _cache_dir(node)
    if not cache:
        _status(node, "not run - set a cache folder first", log=True)
        nuke.message("Set a cache folder first.\n\nEverything (plate cache, analysis, work, out mattes) is created under that folder.")
        return "error: no cache folder"
    if node.input(0) is None:
        _status(node, "not run - connect a plate first", log=True)
        nuke.message("Connect a plate to the Rotoist node first.")
        return "error: no input"
    first, last = int(node["range_first"].value()), int(node["range_last"].value())
    if last < first:
        _status(node, "not run - frame range: last is before first", log=True)
        nuke.message("Frame range: last is before first.")
        return "error: bad range"
    selection = _json_knob(node, "selection_json", None)
    chroma_mode = _chroma_keyer_mode(node)
    if _is_key_mode(chroma_mode):
        # manual chroma keyer selector: CorridorKey keys the whole frame (no hint / chroma hint / subject hint);
        # build + persist the keying selection automatically so Run works directly without opening the Selector
        hint = _hint_for_mode(chroma_mode)
        key_ok = bool(selection and (selection.get("green_screen") or {}).get("enabled"))
        node_ok = bool(key_ok and _selection_hint(selection) == hint)
        # A Selector save writes both the node knob and analysis/selection/selection.json. If the node
        # string knob is stale/missing right after the modal dialog (or the node somehow lost a confirmed
        # subject-hint seed), prefer the compatible saved selection on disk instead of rebuilding a blank
        # one and looping back into the review gate.
        disk_sel = _read_selection_file(cache)
        if disk_sel is not None:
            try:
                disk_ok = (_selection_hint(disk_sel) == hint
                           and _valid_existing_selection(cache, disk_sel, first, last) is not None)
                if disk_ok and hint == "subject":
                    disk_hinted = bool(disk_sel.get("hint_object")) and _subject_hint_ready(cache, disk_sel)
                    disk_confirmed = disk_hinted and _subject_hint_confirmed(cache, disk_sel)
                    node_hinted = bool(node_ok and selection.get("hint_object")
                                       and _subject_hint_ready(cache, selection))
                    node_confirmed = node_hinted and _subject_hint_confirmed(cache, selection)
                    if not node_ok:
                        disk_ok = disk_hinted
                    elif disk_confirmed and not node_confirmed:
                        disk_ok = True
                    elif disk_hinted and not node_hinted:
                        disk_ok = True
                    else:
                        disk_ok = False
                elif disk_ok and node_ok:
                    disk_ok = False
                if disk_ok:
                    selection = disk_sel
                    _set_json_knob(node, "selection_json", selection)
                    key_ok = node_ok = True
            except Exception:
                pass
        mismatch = not node_ok
        if mismatch:
            selection = _manual_keying_selection(node, first, last, selection if key_ok else None, hint=hint)
            try:
                qsel = rotoist_plan.normalize_quality(node["quality"].value()) or "standard"
            except Exception:
                qsel = "standard"
            psel = rotoist_plan.plan(selection, qsel, _ck_available(), max(1, last - first + 1))
            if psel.get("ok"):
                _apply_selection(node, selection, psel, str(node["quality"].value()))
                _write_selection_files(cache, selection, psel)
                _status(node, _chroma_keyer_status_text(chroma_mode, selection.get("reference_frame", first)), log=True)
    elif chroma_mode == "objects" and selection and (selection.get("green_screen") or {}).get("enabled"):
        selection = None
    if not selection:
        _status(node, "not run - select objects first", log=True)
        nuke.message("Select objects first: press 'Select objects\u2026' and confirm the selection.")
        return "error: no selection"
    try:
        q = rotoist_plan.normalize_quality(node["quality"].value()) or "standard"
    except Exception:
        q = "standard"
    ck_ok = _ck_available()
    plan = rotoist_plan.plan(selection, q, ck_ok, max(1, last - first + 1))
    if not plan.get("ok"):
        _status(node, "error: " + str(plan.get("error")), log=True)
        nuke.message("Cannot plan this job:\n%s" % plan.get("error"))
        return "error: " + str(plan.get("error"))
    if plan.get("ck_passes", 0) > 0 and not ck_ok:
        msg = ("CorridorKey backend not found or incomplete (needed by this plan).\n\n"
               "Use Nodes > Rotoist > Set CorridorKey backend..., or choose another selection/quality.")
        _status(node, "error: CorridorKey backend not available", log=True)
        nuke.message(msg)
        return "error: CorridorKey backend not available"
    # shared cache check (same UX idea as CorridorKey: offer a per-node subfolder)
    try:
        sharers = _cache_sharers(node, cache)
        if sharers:
            names = ", ".join(n.name() for n in sharers)
            own = cache + "/" + node.name()
            if nuke.GUI:
                if not nuke.ask("%s uses the same cache folder:\n%s\n\nRunning %s here would overwrite its outputs.\n\n"
                                "Use a separate folder for %s instead?\n%s" % (names, cache, node.name(), node.name(), own)):
                    _status(node, "not run - cache folder is shared with " + names, log=True)
                    return "error: shared cache folder"
                node["cache_dir"].setValue(own)
                cache = own
            else:
                node["cache_dir"].setValue(own)
                cache = own
    except Exception:
        pass
    ref_frame = int(selection.get("reference_frame", int(node["ref_frame"].value())))
    if ref_frame < first or ref_frame > last:
        ref_frame = first
    # ---- subject hint (CorridorKey + subject hint): rough full-foreground keying hint (character, door, props; blue screen removed)
    is_keying = bool((selection.get("green_screen") or {}).get("enabled"))
    hint_mode = _selection_hint(selection) if is_keying else "none"
    # Subject-hint seed frame is separate from selection.reference_frame; the engine tracker must be seeded on
    # the frame the hint mask was actually drawn/analyzed on.
    engine_ref_frame = ref_frame
    if is_keying and hint_mode == "subject":
        ho0 = selection.get("hint_object") or {}
        if ho0.get("frame") is not None:
            try:
                sf0 = int(ho0.get("frame"))
                if first <= sf0 <= last:
                    engine_ref_frame = sf0
            except Exception:
                pass
    if nuke.GUI and is_keying and hint_mode == "subject" and not _subject_hint_confirmed(cache, selection):
        if _after_review:
            msg = "error: subject hint confirmation was not saved - press Save selection in Selector and try again"
            _status(node, msg, log=True)
            return msg
        _status(node, "subject hint review required before baking - opening Selector to confirm the seed frame/mask", log=True)
        select_objects(node)
        try:
            return str(node["status"].value() or "subject hint review")
        except Exception:
            return "subject hint review"
    if is_keying and hint_mode == "subject" and not _subject_hint_ready(cache, selection):
        selection, hint_ok = _ensure_subject_hint(node, cache, selection, first, last, ref_frame)
        if hint_ok:
            plan = rotoist_plan.plan(selection, q, ck_ok, max(1, last - first + 1))
            _apply_selection(node, selection, plan, str(node["quality"].value()))
            _write_selection_files(cache, selection, plan)
            ho = selection.get("hint_object") or {}
            _status(node, "auto subject hint: %s (%s) full-foreground hint \u2014 CorridorKey keys the screen with this foreground guide" % (
                ho.get("label", "foreground"), ho.get("category", "foreground")), log=True)
        else:
            # fallback: automated chroma hint so the job still runs automatically
            selection = _manual_keying_selection(node, first, last, selection, hint="chroma")
            plan = rotoist_plan.plan(selection, q, ck_ok, max(1, last - first + 1))
            _apply_selection(node, selection, plan, str(node["quality"].value()))
            _write_selection_files(cache, selection, plan)
            hint_mode = "chroma"
            if chroma_mode == "key_subject":
                _set_chroma_keyer_label(node, "CorridorKey + chroma hint")
            _status(node, "auto subject hint: no reliable subject found \u2014 falling back to CorridorKey + chroma hint", log=True)
        ref_frame = int(selection.get("reference_frame", int(node["ref_frame"].value())))
        if ref_frame < first or ref_frame > last:
            ref_frame = first
        if is_keying and hint_mode == "subject":
            ho1 = selection.get("hint_object") or {}
            if ho1.get("frame") is not None:
                try:
                    sf1 = int(ho1.get("frame"))
                    if first <= sf1 <= last:
                        engine_ref_frame = sf1
                except Exception:
                    pass
    # ---- resume / cache reuse decision
    start_fresh = _start_fresh_value(node)
    fp = _fingerprint(node, selection, q, first, last)
    pid = _plate_identity(node, first, last)
    prev = _load_run_state(cache)
    same = (not start_fresh) and prev.get("fingerprint") == fp
    plate_same = (not start_fresh) and prev.get("plate_identity") == pid
    skip_probe = False
    try:
        if start_fresh:
            if is_keying:
                # preserve other keying hint/quality variants; only the current variant + shared caches reset
                kv_id = str(plan.get("keying_variant") or "")
                if kv_id:
                    shutil.rmtree(os.path.join(cache, "out", "keying", kv_id), ignore_errors=True)
                    shutil.rmtree(os.path.join(cache, "work", "green_screen", kv_id), ignore_errors=True)
                for sub in ("plate", os.path.join("work", "engine_cache", "jobs"), os.path.join("work", "engine_cache", "logs")):
                    p = os.path.join(cache, sub)
                    if os.path.isdir(p):
                        shutil.rmtree(p, ignore_errors=True)
            else:
                for sub in ("plate", "work", os.path.join("out", "combined"), os.path.join("out", "objects")):
                    p = os.path.join(cache, sub)
                    if os.path.isdir(p):
                        shutil.rmtree(p, ignore_errors=True)
        else:
            if not plate_same:
                shutil.rmtree(os.path.join(cache, "plate"), ignore_errors=True)
            if not same:
                if is_keying:
                    # different hint/quality variants are preserved; refresh only this variant's own output
                    kv_id = str(plan.get("keying_variant") or "")
                    if kv_id:
                        shutil.rmtree(os.path.join(cache, "out", "keying", kv_id), ignore_errors=True)
                        shutil.rmtree(os.path.join(cache, "work", "green_screen", kv_id), ignore_errors=True)
                else:
                    shutil.rmtree(os.path.join(cache, "work"), ignore_errors=True)
                    shutil.rmtree(os.path.join(cache, "out", "combined"), ignore_errors=True)
                    shutil.rmtree(os.path.join(cache, "out", "objects"), ignore_errors=True)
        os.makedirs(cache, exist_ok=True)
        _ensure_dirs(cache)
    except Exception as exc:
        _status(node, "error: cannot prepare cache folder: %s" % exc, log=True)
        return "error: " + str(exc)
    # ---- automatic keying range (chroma keying): coarse probe -> plate cache window -> exact scan after plate
    keying_prev = None
    plate_first, plate_last = first, last
    probe_info = None
    if is_keying:
        if plate_same and not start_fresh:
            kr = _load_keying_range(cache)
            if (kr and kr.get("plate_identity") == pid
                    and int(kr.get("detector_version", 1) or 1) == KEYING_DETECTOR_VERSION
                    and int(kr.get("node_first", -1)) == first and int(kr.get("node_last", -1)) == last):
                pf, pl = int(kr.get("plate_first", first)), int(kr.get("plate_last", last))
                if pl >= pf and _plate_complete(cache, pf, pl):
                    keying_prev = kr
        if keying_prev is not None:
            plate_first, plate_last = int(keying_prev["plate_first"]), int(keying_prev["plate_last"])
        else:
            plate_first, plate_last, probe_info = _probe_screen_samples(node, cache, first, last)
            if probe_info:
                try:
                    os.makedirs(cache + "/analysis/range_probe", exist_ok=True)
                    with open(cache + "/analysis/range_probe/probe_samples.json", "w", encoding="utf-8") as _pf:
                        json.dump(probe_info, _pf, indent=1)
                except Exception:
                    pass
    if same and prev.get("auto_choices"):
        if _apply_auto_choices(plan, prev["auto_choices"]) and not _plan_needs_probe(plan):
            skip_probe = True
    if skip_probe:
        # mark applied auto-tune as cached
        for o in plan.get("objects") or []:
            at = o.get("auto_tune") or {}
            if at.get("method") == "probe":
                at["method"] = "probe-cached"
    name = node.fullName()
    orig_tile = 0xE08A2EFF
    orig_label = ""
    try:
        orig_tile = int(node["tile_color"].value())
    except Exception:
        pass
    try:
        if node.knob("label"):
            orig_label = str(node["label"].value() or "")
    except Exception:
        pass
    need_autotune = _plan_needs_probe(plan) and not skip_probe
    need_combine = bool((plan.get("objects") or []) and not plan.get("green_screen") and (plan.get("outputs") or {}).get("combined"))
    job = {
        "node_name": name, "cache": cache, "plan": plan, "selection": selection, "quality": q,
        "first": first, "last": last, "node_first": first, "node_last": last,
        "plate_first": plate_first, "plate_last": plate_last,
        "is_keying": is_keying, "keying": keying_prev, "hint_mode": hint_mode,
        "ref_frame": engine_ref_frame, "selection_ref_frame": ref_frame, "phase": "plate", "obj_index": 0,
        "cancelled": False, "timer": None, "started": time.time(), "last_pct": -1,
        "snap": None, "state": "running",
        "plate_done": 0, "plate_total": plate_last - plate_first + 1, "plate_pct": 0.0,
        "probe": None, "need_autotune": need_autotune, "skip_probe": skip_probe, "autotune_done": skip_probe,
        "need_combine": need_combine, "combine_proc": None, "combine_frac": 0.0, "combine_total": last - first + 1,
        "obj_states": ["queued"] * len(plan.get("objects") or []),
        "obj_pcts": [0.0] * len(plan.get("objects") or []),
        "engine_pct": 0.0, "engine_detail": "", "engine_stage_label": "", "preview_note": "",
        "reuse_plate": bool(plate_same), "resume": bool(same and not start_fresh),
        "fingerprint": fp, "plate_identity": pid, "start_fresh": start_fresh,
        "orig_tile": orig_tile, "orig_label": orig_label,
        "last_push": 0.0, "last_badge": 0.0, "last_live": 0.0, "live_count": -1, "live_maxf": -1,
        "timing_records": [],
    }
    if keying_prev is not None:
        kf = max(first, min(last, int(keying_prev.get("first", first))))
        kl = max(kf, min(last, int(keying_prev.get("last", last))))
        job["first"], job["last"] = kf, kl
        job["combine_total"] = kl - kf + 1
        if job["ref_frame"] < kf or job["ref_frame"] > kl:
            job["ref_frame"] = kf
        if ref_frame < kf or ref_frame > kl:
            ref_frame = kf
            job["selection_ref_frame"] = ref_frame
            try:
                selection.setdefault("green_screen", {})
            except Exception:
                pass
        key = str(keying_prev.get("key") or "")
        try:
            gs = selection.setdefault("green_screen", {})
            if key in ("blue", "green") and str(gs.get("key") or "auto") in ("auto", "", "None"):
                gs["key"] = key
                _set_json_knob(node, "selection_json", selection)
            _set_summary(node, rotoist_plan.selection_summary(selection))
        except Exception:
            pass
        plan["keying_range"] = {"first": kf, "last": kl, "frames": kl - kf + 1, "node_first": first,
                                "node_last": last, "skipped": (last - first + 1) - (kl - kf + 1), "key": key}
    plan["timing_estimate"] = rotoist_plan.estimate_plan_seconds(plan, _load_timing_history(cache))
    _set_json_knob(node, "plan_json", plan)
    try:
        with open(cache + "/analysis/plan.json", "w", encoding="utf-8") as f:
            json.dump(plan, f, indent=1)
    except Exception:
        pass
    try:
        node["ready"].setValue(0)
        node["job_running"].setValue(1)
    except Exception:
        pass
    _write_info(node, cache, selection, plan, status="rendering plate")
    _JOBS[name] = job
    # GUI progress timer (embedded Progress tab polls progress_json) before the plate cache / first engine work
    gui_timer_ok = False
    if nuke.GUI:
        try:
            from PySide6 import QtCore
            t = QtCore.QTimer()
            t.setInterval(150)
            t.timeout.connect(lambda nm=name: _poll(nm))
            job["timer"] = t
            t.start()
            gui_timer_ok = True
        except Exception:
            gui_timer_ok = False
    _update_graph_badge(node, job, _progress_snapshot(job), force=True)
    _status(node, ("resuming" if job["resume"] else "rendering plate frames %d..%d to cache\u2026" % (job.get("plate_first", first), job.get("plate_last", last))), log=True)
    _push_progress(node, job, force=True)
    try:
        _begin_plate(node, job)
        _after_plate(node, job)
    except _BakeCancelled:
        if _JOBS.get(name) is job:
            _finish_job(node, job, False, "cancelled", state="cancelled")
        return "cancelled"
    except Exception as exc:
        if _JOBS.get(name) is job:
            _finish_job(node, job, False, "error: %s" % exc)
        else:
            _status(node, "error: %s" % exc, log=True)
        if nuke.GUI and job.get("state") == "error":
            try:
                nuke.message("Rotoist failed:\n%s" % exc)
            except Exception:
                pass
        return "error: " + str(exc)
    if nuke.GUI and gui_timer_ok:
        return str(job.get("snap", {}).get("panel_text", "") or "")
    # headless blocking poll loop (also GUI fallback if Qt timer unavailable)
    t0 = time.time()
    while name in _JOBS and (time.time() - t0) < 6 * 3600:
        _poll(name)
        time.sleep(0.05)
    try:
        return str(node["status"].value())
    except Exception:
        return ""


def cancel(node):
    if node is None:
        return
    job = _JOBS.get(node.fullName())
    if job is None:
        try:
            nuke.message("No Rotoist job is running for this node.")
        except Exception:
            pass
        return
    if job.get("cancelled"):
        return
    job["cancelled"] = True
    _status(node, "cancelling\u2026", log=True)
    try:
        _push_progress(node, job, force=True)
    except Exception:
        pass
    phase = job.get("phase")
    # plate: the chunked loop aborts at the next chunk boundary. engine/autotune: request Cancel_bake and wait for
    # the native bake thread to acknowledge (polled by _poll / blocking loop); do not mark cancelled early.
    if phase == "plate":
        return
    if phase in ("engine", "autotune"):
        _request_engine_cancel(node, job)
        return
    _handle_cancel(node, job)



# ---------------------------------------------------------------- Create Reads (stateless, root-level, repeatable)
def _parent_context(node):
    """Parent context of the Rotoist node: root for top-level nodes, enclosing Group when nested."""
    try:
        parts = str(node.fullName()).split(".")
        if len(parts) > 1:
            p = nuke.toNode(".".join(parts[:-1]))
            if p is not None:
                return p
    except Exception:
        pass
    return nuke.root()


def _parent_children(parent):
    for attr in ("nodes", "children", "allNodes"):
        try:
            fn = getattr(parent, attr, None)
            if fn is None:
                continue
            return list(fn())
        except Exception:
            continue
    return []


def _node_in_parent(parent, name):
    try:
        return parent.node(name)
    except Exception:
        pass
    try:
        full = (parent.fullName().rstrip(".") + "." + name) if parent is not nuke.root() else name
        return nuke.toNode(full)
    except Exception:
        return None


def _unique_name_in_parent(parent, base):
    if _node_in_parent(parent, base) is None:
        return base
    for i in range(2, 200):
        nm = "%s_%d" % (base, i)
        if _node_in_parent(parent, nm) is None:
            return nm
    return base + "_x"


def _is_our_reader(node):
    try:
        return node is not None and node.Class() == "Group" and node.node("Read_matte") is not None and node.node("Output1") is not None
    except Exception:
        return False


def _reader_name(node, label):
    return "Read_%s_%s" % (node.name(), re.sub(r"[^A-Za-z0-9_]+", "_", str(label or "matte")).strip("_")[:30] or "matte")


def _items_from_disk(node, cache):
    """Derive matte items from the current selection/plan and actual baked files (not only ready/preview_items).

    Returns (valid_items, missing_labels, healed). For keying plans every existing hint/quality variant on disk
    is listed (the current plan variant first)."""
    first, last = int(node["range_first"].value()), int(node["range_last"].value())
    cached = _json_knob(node, "preview_items", []) or []
    items = list(cached)
    healed = False
    sel = _json_knob(node, "selection_json", None)
    plan_obj = None
    # For automatic keying range the outputs exist only on the keyed span (e.g. 6-43 inside 1-84):
    # validate first and last frames of that baked span, not the full node range.
    span_first, span_last = _baked_span(node, cache, sel)
    if sel:
        try:
            q = str(node["quality"].value()).lower()
            pl = rotoist_plan.plan(sel, q, _ck_available(), max(1, last - first + 1))
            if pl.get("ok"):
                plan_obj = pl
                if pl.get("green_screen"):
                    cur = _keying_plan_item(pl)
                    disk = _keying_variant_items_on_disk(cache, span_first, span_last)
                    items, seen = [], set()
                    if cur:
                        items.append(cur); seen.add(cur.get("key"))
                    for it in disk:
                        if it.get("key") not in seen:
                            items.append(it); seen.add(it.get("key"))
                else:
                    items = _selection_summary_items(node, sel, pl)
        except Exception:
            pass
    valid, missing = [], []
    for it in items:
        rel = str(it.get("rel") or "").lstrip("/")
        if not rel:
            continue
        pat = cache + "/" + rel
        # check first and last frame (fast, avoids reading a broken/partial series)
        ok = os.path.isfile(_format_frame_path(pat, span_first)) and os.path.isfile(_format_frame_path(pat, span_last))
        if ok:
            valid.append(it)
        else:
            missing.append(it.get("label", "?"))
    if valid:
        try:
            old = _json_knob(node, "preview_items", []) or []
            same = [(x.get("label"), x.get("rel")) for x in old] == [(x.get("label"), x.get("rel")) for x in valid]
            if not same:
                want_key = None
                if plan_obj and plan_obj.get("green_screen"):
                    want_key = "key_" + str(plan_obj.get("keying_variant") or "")
                try:
                    cur_label = str(node["preview_matte"].value())
                except Exception:
                    cur_label = ""
                if not want_key or not any(x.get("key") == want_key for x in valid):
                    for x in valid:
                        if x.get("label") == cur_label:
                            want_key = x.get("key")
                            break
                _set_json_knob(node, "preview_items", valid)
                _set_preview_choices(node, valid, current_key=want_key)
                healed = True
            try:
                if int(node["ready"].value()) != 1:
                    node["ready"].setValue(1)
                    healed = True
            except Exception:
                pass
            if healed:
                _update_preview_read(node)
        except Exception:
            pass
    return valid, missing, healed


def _cleanup_hidden_legacy_reads(node, cache, parent):
    """Remove the old bug's helper nodes created inside the Rotoist Group (Read_<node>_* / backdrop)."""
    removed = 0
    try:
        prefix = "Read_%s_" % node.name()
        bname = "Rotoist_cache_%s" % node.name()
        targets = []
        for ch in _parent_children(node):
            try:
                nm = ch.name()
                if nm == bname and ch.Class() == "BackdropNode":
                    targets.append(ch); continue
                if nm.startswith(prefix) and ch.Class() == "Read":
                    f = str(ch["file"].value() or "").replace("\\", "/") if ch.knob("file") else ""
                    if f.startswith(cache + "/out/"):
                        targets.append(ch)
            except Exception:
                continue
        for ch in targets:
            try:
                nuke.delete(ch)
                removed += 1
            except Exception:
                pass
    except Exception:
        pass
    # root-level legacy standalone Reads (previous implementation when called at root context)
    try:
        prefix = "Read_%s_" % node.name()
        for ch in _parent_children(parent):
            if ch is node:
                continue
            if ch.name().startswith(prefix) and ch.Class() == "Read":
                f = str(ch["file"].value() or "").replace("\\", "/") if ch.knob("file") else ""
                if f.startswith(cache + "/out/"):
                    try:
                        deps = ch.dependent()
                        if deps:
                            # keep referenced legacy Read: rename so the new reader can take the canonical name
                            ch.setName(_unique_name_in_parent(parent, ch.name() + "_legacy"))
                        else:
                            nuke.delete(ch)
                            removed += 1
                    except Exception:
                        pass
    except Exception:
        pass
    return removed


def _aov_layer_slug(it):
    base = str(it.get("layer") or "").strip()
    if not base:
        if it.get("kind") == "keying" or it.get("variant"):
            base = "key_" + str(it.get("variant") or it.get("key") or "keying")
        elif it.get("key") == "combined":
            base = "combined"
        else:
            base = str(it.get("label") or it.get("key") or "matte")
    base = re.sub(r"[^A-Za-z0-9_]", "_", base)
    if not base or base[0].isdigit():
        base = "m_" + base
    return base


def _aov_bundle_spec(cache, valid, first, last, default_key=None):
    entries, used, default_layer = [], set(), None
    for it in valid:
        base = _aov_layer_slug(it)
        lname, n = base, 2
        while lname in used:
            lname = "%s_%d" % (base, n); n += 1
        used.add(lname)
        e = {"layer": lname, "label": str(it.get("label") or lname),
             "rel": str(it.get("rel") or "").lstrip("/"),
             "kind": str(it.get("kind") or ("keying" if it.get("variant") else "object")),
             "key": it.get("key")}
        for k in ("variant", "hint", "quality", "quality_label"):
            if it.get(k) is not None:
                e[k] = it.get(k)
        entries.append(e)
        if default_key and it.get("key") == default_key:
            default_layer = lname
    if entries and not default_layer:
        default_layer = entries[0]["layer"]
    return entries, default_layer


def _aov_signature(cache, entries, first, last):
    h = hashlib.sha1()
    meta = {"first": int(first), "last": int(last),
            "layers": [{k: e.get(k) for k in ("layer", "rel", "label", "kind", "variant", "hint", "quality", "quality_label")} for e in entries]}
    h.update(json.dumps(meta, sort_keys=True).encode("utf-8"))
    for e in entries:
        pat = cache + "/" + e["rel"]
        for f in range(int(first), int(last) + 1):
            p = _format_frame_path(pat, f)
            try:
                st = os.stat(p)
                h.update(("%d:%d:%d;" % (f, st.st_size, st.st_mtime_ns)).encode("ascii"))
            except Exception:
                h.update(b"missing;")
    return h.hexdigest()


def _ensure_aov_bundle(cache, valid, first, last, default_key=None):
    """Build/refresh <cache>/work/aov/mattes.####.exr with one RGBA AOV layer per available matte."""
    entries, default_layer = _aov_bundle_spec(cache, valid, first, last, default_key)
    bundle_rel = "work/aov/mattes.####.exr"
    man_rel = "work/aov/layers.json"
    manifest = {"version": 1, "bundle_rel": bundle_rel, "first": int(first), "last": int(last),
                "default_layer": default_layer, "layers": entries}
    signature = _aov_signature(cache, entries, first, last)
    manifest["signature"] = signature
    man_path = cache + "/" + man_rel
    bundle_pat = cache + "/" + bundle_rel
    ok_existing = False
    old_manifest = None
    try:
        with open(man_path, "r", encoding="utf-8") as f:
            old_manifest = json.load(f)
        if isinstance(old_manifest, dict) and old_manifest.get("signature") == signature:
            ok_existing = all(os.path.isfile(_format_frame_path(bundle_pat, f)) for f in range(int(first), int(last) + 1))
    except Exception:
        ok_existing = False
    if ok_existing:
        if old_manifest.get("default_layer") != default_layer:
            try:
                with open(man_path, "w", encoding="utf-8") as f:
                    json.dump(manifest, f, indent=1)
            except Exception:
                pass
        return manifest
    cli = _cli_path()
    if not cli or not os.path.isfile(cli):
        raise RuntimeError("rotoist_cli.exe not found (needed for AOV bundle: %s)" % cli)
    aov_dir = cache + "/work/aov"
    shutil.rmtree(aov_dir, ignore_errors=True)
    os.makedirs(aov_dir, exist_ok=True)
    cmd = [cli, "pack-aov", "--output", bundle_pat, "--first", str(int(first)), "--last", str(int(last))]
    for e in entries:
        cmd += ["--layer", "%s=%s" % (e["layer"], cache + "/" + e["rel"])]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=_subprocess_env(), timeout=1800)
    if r.returncode != 0:
        raise RuntimeError("pack-aov failed (exit %d): %s" % (r.returncode, ((r.stderr or r.stdout or "").strip())[-300:]))
    with open(man_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1)
    return manifest


def _configure_aov_reader_group(grp, pat, first, last, manifest, cache):
    """One reader Group: multi-layer Read_matte -> Matte_rgba (default layer in RGB/A) -> Output1.

    All AOV layers pass through the Expression and Group output so downstream Shuffle nodes can pick any matte."""
    rd = grp.node("Read_matte")
    if rd is None:
        raise RuntimeError("reader group is missing its internal Read")
    rd["file"].setValue(pat)
    try:
        if rd.knob("file_type"):
            rd["file_type"].setValue("exr")
    except Exception:
        pass
    for k, v in (("first", first), ("last", last), ("origfirst", first), ("origlast", last),
                 ("frame_mode", "start at"), ("frame", str(int(first))), ("before", "black"), ("after", "black"), ("on_error", "black")):
        try:
            if rd.knob(k):
                rd[k].setValue(v)
        except Exception:
            pass
    try:
        if rd.knob("raw"):
            rd["raw"].setValue(True)
    except Exception:
        pass
    _request_read_reload(rd)
    sh = grp.node("Matte_rgba")
    if sh is None:
        raise RuntimeError("reader group is missing its Matte_rgba Shuffle")
    layer = str(manifest.get("default_layer") or "")
    try:
        if sh.Class() == "Expression":
            # migrate an older reader group created with Expression -> replace by Shuffle for layered channels
            with grp:
                new_sh = nuke.nodes.Shuffle(name="Matte_rgba_new", inputs=[rd])
            old_name = sh.name()
            try: nuke.delete(sh)
            except Exception: pass
            new_sh.setName(old_name)
            sh = new_sh
    except Exception:
        pass
    try:
        _ = rd.channels()
    except Exception:
        pass
    def _apply_shuffle_layer():
        try:
            gn = nuke.toNode(grp.fullName())
            if gn is None:
                return
            shn = gn.node("Matte_rgba")
            if shn is None:
                return
            if layer:
                shn["in"].setValue(layer)
            shn["out"].setValue("rgba")
            for ch in ("red", "green", "blue", "alpha"):
                try:
                    if shn.knob(ch): shn[ch].setValue(ch)
                except Exception:
                    pass
        except Exception:
            pass
    if nuke.GUI:
        try:
            from PySide6 import QtCore
            QtCore.QTimer.singleShot(0, lambda: _apply_shuffle_layer())
        except Exception:
            _apply_shuffle_layer()
    else:
        _apply_shuffle_layer()
        try:
            rd["reload"].execute()
        except Exception:
            pass
        _apply_shuffle_layer()
    try:
        grp["tile_color"].setValue(0x1F7A6AFF)
    except Exception:
        pass
    try:
        if grp.knob("label"):
            nlay = len(manifest.get("layers") or [])
            grp["label"].setValue("%d layer%s \u00b7 frames %d-%d" % (nlay, "" if nlay == 1 else "s", int(first), int(last)))
    except Exception:
        pass
    try:
        if grp.knob("note"):
            lines = ["Rotoist AOV bundle: %s" % manifest.get("bundle_rel", "")]
            lines.append("default layer: %s" % layer)
            for e in manifest.get("layers") or []:
                lines.append("  %s  -  %s" % (e.get("layer", ""), e.get("label", "")))
            grp["note"].setValue("\n".join(lines))
    except Exception:
        pass
    return grp


def _create_reader_group(parent, nm, cache, pat=None, first=None, last=None):
    with parent:
        grp = nuke.nodes.Group(name=nm)
    with grp:
        if pat:
            kwargs = {"name": "Read_matte", "file": pat}
            if first is not None: kwargs["first"] = int(first)
            if last is not None: kwargs["last"] = int(last)
            rd = nuke.nodes.Read(**kwargs)
        else:
            rd = nuke.nodes.Read(name="Read_matte")
        ex = nuke.nodes.Shuffle(name="Matte_rgba", inputs=[rd])
        try:
            ex["in"].setValue("rgba"); ex["out"].setValue("rgba")
        except Exception:
            pass
        nuke.nodes.Output(name="Output1", inputs=[ex])
    return grp


def _active_viewer_node():
    try:
        av = nuke.activeViewer()
        if av is not None:
            vn = av.node()
            if vn is not None:
                return vn
    except Exception:
        pass
    try:
        vs = nuke.allNodes("Viewer")
        return vs[-1] if vs else None
    except Exception:
        return None


def show_in_viewer(node, reader=None):
    """Connect a Rotoist reader (or the primary one) to the active Viewer input A."""
    if reader is None:
        parent = _parent_context(node)
        prefix = "Read_%s_" % node.name()
        cands = []
        for ch in _parent_children(parent):
            try:
                if _is_our_reader(ch) and ch.name().startswith(prefix):
                    cands.append(ch)
            except Exception:
                pass
        if not cands:
            return False
        # prefer Combined, else first object reader
        reader = sorted(cands, key=lambda c: (0 if "combined" in c.name().lower() else 1, c.name()))[0]
    vn = _active_viewer_node()
    if vn is None:
        return False
    for fn in ("setInput", "connectInput"):
        try:
            getattr(vn, fn)(0, reader)
            return True
        except Exception:
            continue
    return False


def make_reads(node, quiet=False):
    """Create/update one AOV-bundle reader Group + backdrop in the node's PARENT graph (beside it).

    The reader's multi-layer Read points to <cache>/work/aov/mattes.####.exr containing every available matte as an
    RGBA AOV layer (keying hint/quality variants, or Combined + per-object mattes). The default/current matte is shown
    in RGBA via Matte_rgba; all layers pass through so artists can add a Shuffle node and pick any matte. Stateless and
    repeatable; removes stale readers (including old per-matte reader groups) and migrates hidden legacy nodes.
    """
    cache = _cache_dir(node)
    if not cache:
        if not quiet:
            _status(node, "Create Reads: set a cache folder first", log=True)
            nuke.message("Set a cache folder first.")
        return []
    summary = {"created": 0, "updated": 0, "removed_legacy": 0, "stale": 0, "missing": [], "readers": [], "healed": False,
               "viewer": False, "layers": [], "default_layer": "", "bundle": ""}
    try:
        first, last = _baked_span(node, cache)
        parent = _parent_context(node)
        valid, missing, healed = _items_from_disk(node, cache)
        summary["missing"] = missing
        summary["healed"] = healed
        legacy_removed = _cleanup_hidden_legacy_reads(node, cache, parent)
        summary["removed_legacy"] = legacy_removed
        base_x = int(node.xpos()) if hasattr(node, "xpos") else 0
        base_y = int(node.ypos()) if hasattr(node, "ypos") else 0
        prefix = "Read_%s_" % node.name()
        readers, keep_names = [], set()
        if valid:
            cur_item = _current_preview_item(node)
            default_key = cur_item.get("key") if cur_item else None
            manifest = _ensure_aov_bundle(cache, valid, first, last, default_key)
            summary["layers"] = [e.get("layer", "") for e in (manifest.get("layers") or [])]
            summary["default_layer"] = str(manifest.get("default_layer") or "")
            summary["bundle"] = str(manifest.get("bundle_rel") or "")
            bundle_pat = cache + "/" + str(manifest.get("bundle_rel") or "work/aov/mattes.####.exr").lstrip("/")
            with parent:
                want = "Read_%s_Mattes" % node.name()
                grp = _node_in_parent(parent, want)
                action = "updated"
                if _is_our_reader(grp):
                    pass
                else:
                    if grp is not None:
                        try:
                            grp.setName(_unique_name_in_parent(parent, want + "_legacy"))
                        except Exception:
                            want = _unique_name_in_parent(parent, want)
                            grp = None
                    nm = want if _node_in_parent(parent, want) is None else _unique_name_in_parent(parent, want)
                    grp = _create_reader_group(parent, nm, cache, pat=bundle_pat, first=first, last=last)
                    action = "created"
                _configure_aov_reader_group(grp, bundle_pat, first, last, manifest, cache)
                try:
                    grp.setXYpos(base_x + 300, base_y - 40)
                except Exception:
                    pass
                keep_names.add(grp.name())
                readers.append(grp)
                summary[action] += 1
            # remove stale managed readers (old per-matte reader groups / renamed duplicates) in parent
            for ch in list(_parent_children(parent)):
                try:
                    if ch.name().startswith(prefix) and _is_our_reader(ch) and ch.name() not in keep_names:
                        nuke.delete(ch)
                        summary["stale"] += 1
                except Exception:
                    pass
            # backdrop in parent
            bname = "Rotoist_cache_%s" % node.name()
            with parent:
                bd = _node_in_parent(parent, bname)
                if bd is None or bd.Class() != "BackdropNode":
                    bd = nuke.nodes.BackdropNode(name=_unique_name_in_parent(parent, bname))
                labels = [str(e.get("label") or e.get("layer") or "") for e in (manifest.get("layers") or [])]
                label = "Rotoist AOV bundle\n%s\n%s\nlayers: %s" % (cache, str(manifest.get("bundle_rel") or ""), ", ".join(labels))
                bd["label"].setValue(label)
                try:
                    bd["xpos"].setValue(base_x + 260); bd["ypos"].setValue(base_y - 170)
                    bd["bdwidth"].setValue(520); bd["bdheight"].setValue(230)
                    bd["tile_color"].setValue(0x3A3A3AFF)
                except Exception:
                    pass
            summary["readers"] = readers
            if not quiet:
                summary["viewer"] = show_in_viewer(node, readers[0] if readers else None)
        else:
            # nothing baked: remove stale managed readers/backdrop so the graph doesn't lie
            for ch in list(_parent_children(parent)):
                try:
                    if ch.name().startswith(prefix) and _is_our_reader(ch):
                        nuke.delete(ch); summary["stale"] += 1
                except Exception:
                    pass
            try:
                bd = _node_in_parent(parent, "Rotoist_cache_%s" % node.name())
                if bd is not None and bd.Class() == "BackdropNode":
                    nuke.delete(bd)
            except Exception:
                pass
            try:
                shutil.rmtree(cache + "/work/aov", ignore_errors=True)
            except Exception:
                pass
        if quiet:
            if readers or legacy_removed:
                try:
                    nuke.tprint("[Rotoist] Create Reads: %d reader(s) ready for %s (%d layer%s)%s" % (
                        len(readers), node.name(), len(summary.get("layers") or []),
                        "" if len(summary.get("layers") or []) == 1 else "s",
                        (" (cleaned %d legacy)" % legacy_removed) if legacy_removed else ""))
                except Exception:
                    pass
            return readers
        msg = "Create Reads: created %d, updated %d reader%s (%d layer%s)" % (
            summary["created"], summary["updated"], "" if (summary["created"] + summary["updated"]) == 1 else "s",
            len(summary.get("layers") or []), "" if len(summary.get("layers") or []) == 1 else "s")
        if summary["layers"]:
            msg += ": " + ", ".join(summary["layers"])
        if summary["removed_legacy"]:
            msg += " \u00b7 cleaned %d legacy node%s" % (summary["removed_legacy"], "" if summary["removed_legacy"] == 1 else "s")
        if summary["stale"]:
            msg += " \u00b7 removed %d stale" % summary["stale"]
        if summary["viewer"]:
            msg += " \u00b7 shown in Viewer"
        if missing:
            msg += " \u00b7 missing: " + ", ".join(missing)
        _status(node, msg, log=True)
        if not readers:
            nuke.message("No baked Rotoist mattes found yet under:\n%s/out\n\nPress Run Rotoist first." % cache)
        elif missing:
            nuke.message("Some outputs are missing in the cache and were skipped:\n" + ", ".join(missing) + "\n\nRun Rotoist again.")
        return readers
    except Exception as exc:
        msg = "Create Reads error: %s" % exc
        try:
            _status(node, msg, log=True)
        except Exception:
            pass
        if not quiet:
            try:
                nuke.message(msg)
            except Exception:
                pass
        return []
