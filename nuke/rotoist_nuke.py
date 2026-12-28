"""Rotoist for Nuke — helper functions behind the Nodes > Rotoist menu.

All engine logic lives in the native OFX plugin (Rotoist.ofx); this module only creates the node,
triggers the node's push buttons (Bake / Clear cache / Refresh diagnostics) and opens the cache and
log folders.  Every failure is reported with nuke.tprint and never breaks Nuke start-up.
"""
import json
import os
import shutil

import nuke

_HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(_HERE, "rotoist_config.json")
_OFX_PREFIX = "OFXcom.vfxtoolset.rotoist"


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception as exc:
        nuke.tprint("[Rotoist] cannot read %s: %s" % (CONFIG_PATH, exc))
        return {}


def _cfg_path(key, default=""):
    p = str(load_config().get(key, "") or "").replace("\\", "/")
    return p or default


def is_rotoist(node):
    try:
        if node is not None and str(node.Class()).startswith(_OFX_PREFIX):
            return True
        # simple workflow Group node (rotoist_simple) contains the hidden engine node named Engine
        if node is not None and node.knob("run_rotoist") is not None:
            return True
    except Exception:
        pass
    return False


def _selected_rotoist():
    return [n for n in nuke.selectedNodes() if is_rotoist(n)]


def _press(node, param_name):
    """Trigger a push-button knob; for the simple Group node forward to its hidden Engine OFX node."""
    target = node
    try:
        if node.knob(param_name.replace(" ", "_")) is None and node.knob(param_name) is None:
            inner = node.node("Engine") if hasattr(node, "node") else None
            if inner is not None:
                target = inner
    except Exception:
        pass
    knob = target.knob(param_name.replace(" ", "_")) or target.knob(param_name)
    if knob is None or not hasattr(knob, "execute"):
        return False
    knob.execute()
    return True


def create_node():
    try:
        node = nuke.createNode("Rotoist", inpanel=True)
        if node is None:
            raise RuntimeError("Rotoist node was not created")
        return node
    except Exception as exc:
        nuke.message("[Rotoist] could not create the node.\n\nMake sure the OFX bundle is on OFX_PLUGIN_PATH "
                     "(re-run install_rotoist.ps1) and Nuke was restarted.\n\n%s" % exc)
        return None


def bake_selected():
    nodes = _selected_rotoist()
    if not nodes:
        nuke.message("Select a Rotoist node first.")
        return
    for n in nodes:
        _press(n, "Bake")
    nuke.tprint("[Rotoist] bake started for %d node(s)" % len(nodes))


def refresh_diagnostics_selected():
    nodes = _selected_rotoist()
    if not nodes:
        nuke.message("Select a Rotoist node first.")
        return
    for n in nodes:
        _press(n, "Refresh diagnostics")
        nuke.tprint("[Rotoist] %s diagnostics refreshed (see the Diagnostics tab)" % n.name())


def unload_corridorkey():
    """Shut down the persistent CorridorKey worker process (frees its VRAM; reloads on the next CK job)."""
    nodes = _selected_rotoist()
    if not nodes:
        nuke.message("Select a Rotoist node first (then Rotoist > Unload CorridorKey, or the Unload CorridorKey button in the CorridorKey tab).")
        return
    for n in nodes:
        _press(n, "Unload CorridorKey")
    nuke.tprint("[Rotoist] CorridorKey worker unload requested for %d node(s)" % len(nodes))


def _find_ck_python(backend):
    cands = [
        os.path.join(backend, "_conda", "envs", "corridorkey", "python.exe"),
        os.path.join(backend, "_conda", "envs", "corridorkey", "Scripts", "python.exe"),
        os.path.join(backend, "_conda", "python.exe"),
        os.path.join(backend, "_conda", "Scripts", "python.exe"),
        os.path.join(backend, "venv", "Scripts", "python.exe"),
        os.path.join(backend, ".venv", "Scripts", "python.exe"),
    ]
    for c in cands:
        if os.path.isfile(c):
            return c
    envs = os.path.join(backend, "_conda", "envs")
    if os.path.isdir(envs):
        for name in sorted(os.listdir(envs)):
            for rel in ("python.exe", os.path.join("Scripts", "python.exe")):
                p = os.path.join(envs, name, rel)
                if os.path.isfile(p):
                    return p
    return cands[0]


def set_corridorkey_backend():
    """Pick the CorridorKey 2.0 backend folder (read-only), store it in rotoist_config.json."""
    d = None
    try:
        from PySide6 import QtWidgets
        start = _cfg_path("corridorkey_backend") or ""
        d = QtWidgets.QFileDialog.getExistingDirectory(None, "Select CorridorKey 2.0 backend folder (contains corridorkey/runtime.py)", start)
    except Exception:
        try:
            d = nuke.getFilename("Select CorridorKey 2.0 backend folder (corridorkey/runtime.py inside)")
        except Exception:
            d = None
    if not d:
        return
    d = str(d).replace("\\", "/").rstrip("/")
    if not os.path.isfile(os.path.join(d, "corridorkey", "runtime.py")):
        nuke.message("[Rotoist] %s is not a CorridorKey 2.0 backend folder (corridorkey/runtime.py not found)." % d)
        return
    py = _find_ck_python(d).replace("\\", "/")
    cfg = load_config()
    cfg["corridorkey_backend"] = d
    cfg["corridorkey_python"] = py
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception as exc:
        nuke.message("[Rotoist] could not write %s: %s" % (CONFIG_PATH, exc))
        return
    nuke.tprint("[Rotoist] CorridorKey backend set to %s (python %s)" % (d, py))
    for n in _selected_rotoist():
        _press(n, "Unload CorridorKey")
    nuke.message("[Rotoist] CorridorKey backend updated (read-only use):\n%s\npython: %s\n%s\n\nNew CorridorKey jobs use it immediately." %
                 (d, py, "CorridorKey worker unloaded." if _selected_rotoist() else "Existing worker (if any) unloads on its next job or via Rotoist > Unload CorridorKey."))


def clear_cache():
    nodes = _selected_rotoist()
    if nodes:
        for n in nodes:
            _press(n, "Clear cache")
        nuke.tprint("[Rotoist] cache cleared from %d node(s)" % len(nodes))
        return
    jobs = os.path.join(_cfg_path("cache_root"), "jobs")
    if not nuke.ask("[Rotoist] Delete the Rotoist job cache?\n\n%s\n\n(test fixtures and all other folders are left untouched)" % jobs.replace("\\", "/")):
        return
    shutil.rmtree(jobs, ignore_errors=True)
    nuke.tprint("[Rotoist] job cache cleared: %s" % jobs.replace("\\", "/"))


def open_cache():
    jobs = os.path.join(_cfg_path("cache_root"), "jobs")
    os.makedirs(jobs, exist_ok=True)
    os.startfile(jobs)


def open_logs():
    logs = os.path.join(_cfg_path("cache_root"), "logs")
    os.makedirs(logs, exist_ok=True)
    os.startfile(logs)


# ---------------------------------------------------------------- node presets (presets\*.json)
def presets_dir():
    root = _cfg_path("program_root")
    return os.path.join(root, "presets") if root else os.path.join(os.path.dirname(_HERE), "presets")


def list_presets():
    """Return the presets shipped in <program_root>\\presets as dicts (id, name, description, order, values)."""
    out = []
    d = presets_dir()
    try:
        names = sorted(os.listdir(d))
    except Exception:
        return out
    for fn in names:
        if not fn.lower().endswith(".json"):
            continue
        try:
            with open(os.path.join(d, fn), "r", encoding="utf-8-sig") as f:
                cfg = json.load(f)
            values = cfg.get("values") or {}
            if not isinstance(values, dict) or not values:
                continue
            out.append({
                "id": os.path.splitext(fn)[0],
                "name": str(cfg.get("name") or os.path.splitext(fn)[0]),
                "description": str(cfg.get("description") or ""),
                "order": float(cfg.get("order", 100)),
                "values": values,
            })
        except Exception as exc:
            nuke.tprint("[Rotoist] skipping preset %s: %s" % (fn, exc))
    out.sort(key=lambda p: (p["order"], p["name"]))
    return out


def apply_preset(preset_id, nodes=None):
    """Apply a preset (filename stem or display name) to the selected Rotoist node(s) or an explicit node list."""
    if nodes is None:
        nodes = _selected_rotoist()
    if not nodes:
        nuke.message("Select a Rotoist node first, then apply a preset.")
        return
    preset = next((p for p in list_presets() if p["id"] == preset_id or p["name"] == preset_id), None)
    if preset is None:
        nuke.tprint("[Rotoist] preset not found: %s" % preset_id)
        return
    for n in nodes:
        applied = 0
        skipped = []
        for key, value in preset["values"].items():
            knob = n.knob(key) or n.knob(key.replace("_", " "))
            if knob is None:
                skipped.append(key)
                continue
            try:
                knob.setValue(value)
                applied += 1
            except Exception as exc:
                skipped.append("%s (%s)" % (key, exc))
        nuke.tprint("[Rotoist] preset '%s' applied to %s: %d knob(s)%s" %
                    (preset["name"], n.name(), applied, ("; skipped: " + ", ".join(skipped)) if skipped else ""))


def diagnostics():
    cfg = load_config()
    lines = ["Rotoist loader: %s" % _HERE.replace("\\", "/")]
    for k in ("program_root", "models_dir", "cache_root", "ofx_dir", "corridorkey_backend", "corridorkey_python"):
        lines.append("  %-20s %s" % (k, cfg.get(k, "(not set)")))
    models = _cfg_path("models_dir")
    for rel in ("sam31/onnx/encoder-fp16-1008.onnx", "vitmatte/vitmatte-small.onnx", "vitmatte/vitmatte-base.onnx",
                "birefnet/birefnet_hr_matting_1024.onnx"):
        lines.append("  %-4s %s" % ("ok" if os.path.exists(os.path.join(models, rel)) else "MISS", rel))
    for rel in ("classifier/mobilenet_v3_small.onnx", "sam3/sam3_image_encoder_fused_fp16.onnx",
                "sam3/bpe_simple_vocab_16e6.txt"):
        lines.append("  %-4s %s (optional)" % ("ok" if os.path.exists(os.path.join(models, rel)) else "opt", rel))
    bundle = os.path.join(_cfg_path("ofx_dir"), "Rotoist.ofx.bundle", "Contents", "Win64", "Rotoist.ofx")
    lines.append("  %-4s %s" % ("ok" if os.path.exists(bundle) else "MISS", bundle))
    worker = os.path.join(_cfg_path("program_root"), "engine", "ck_worker.py")
    lines.append("  %-4s %s" % ("ok" if os.path.exists(worker) else "MISS", worker))
    ckpy = _cfg_path("corridorkey_python")
    lines.append("  %-4s %s" % ("ok" if ckpy and os.path.exists(ckpy) else "MISS", ckpy or "(not set)"))
    lines.append("  OFX_PLUGIN_PATH = %s" % os.environ.get("OFX_PLUGIN_PATH", "(not set in this process)"))
    lines.append("")
    lines.append("The Rotoist node's Diagnostics tab (Refresh diagnostics) probes ONNX Runtime / CUDA and the CorridorKey worker.")
    text = "\n".join(lines)
    nuke.tprint("[Rotoist] diagnostics:\n" + text)
    nuke.message(text)
