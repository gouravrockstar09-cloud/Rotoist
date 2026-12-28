#!/usr/bin/env python3
"""Rotoist - CorridorKey 2.0 worker (M2.5).

Runs inside CorridorKey 2.0's own Python environment (the conda env that has torch +
corridorkey). It imports `corridorkey.runtime` from the existing backend READ-ONLY and writes
every output / temp file under the job directories given by Rotoist's cache.
Nothing inside the CorridorKey folder is modified (no weights, config, code or outputs).

Protocol (JSON lines on stdin/stdout; all library output goes to stderr):

  -> {"cmd":"hello"}                                   <- {"event":"hello","worker":"rotoist-ck",...}
  -> {"cmd":"load","id":1,"backend":"<ck backend>"}    <- {"event":"loaded"|"error","id":1,...}
  -> {"cmd":"run","id":2,"job":{...}}                  <- {"event":"progress",...}* then {"event":"result","ok":true|false,"id":2,...}
  -> {"cmd":"ping"}                                    <- {"event":"pong"}
  -> {"cmd":"shutdown"}                                <- {"event":"bye"}

The model is loaded once per worker process (persistent across Rotoist jobs). The worker exits on
stdin EOF, on `shutdown`, or after `--idle-timeout` seconds without a command (default 900).

Job fields (camelCase from the C++ client, all optional except plate_dir/out_dir/temp_dir):
  plate_dir, hint_dir | hint_video, initial_hint, out_dir, temp_dir,
  num_frames (-1 = all), hann_chunk (80), hann_stride (40), auto_vram (false), low_vram (false),
  carry_hint (true), hint_quality (0.75), carry_hint_quality (0.95), outputs (["alpha"]),
  exr_dtype ("half"), frame_dir_linear (true), frame_dir_fps (24.0), model_scale (1.0),
  despill_strength (0.5)

Command line:
  ck_worker.py serve [--idle-timeout SECONDS]
  ck_worker.py selftest <job.json> [--backend DIR]     one-shot: hello -> load -> run
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path

# ---- keep the protocol stream clean: keep a private fd for JSON events, send fd 1 (and sys.stdout) to stderr ----
_PROTO_FD = os.dup(1)
try:
    os.dup2(2, 1)
except Exception:
    pass
sys.stdout = sys.stderr
PROTO = os.fdopen(_PROTO_FD, "w", encoding="utf-8", buffering=1)
_EMIT_LOCK = threading.Lock()

WORKER_NAME = "rotoist-ck"
WORKER_VERSION = "0.2.0"
_IDLE_TIMEOUT = 900.0
_IDLE_TIMER = None
_STATE = {"backend": None, "ck": None, "torch": None, "model": None, "paths": None,
          "gpu": None, "vram_mb": None, "load_ms": 0.0}


def emit(evt: dict) -> None:
    with _EMIT_LOCK:
        try:
            PROTO.write(json.dumps(evt, ensure_ascii=False) + "\n")
            PROTO.flush()
        except Exception:
            pass


def _arm_idle():
    global _IDLE_TIMER
    if _IDLE_TIMEOUT <= 0:
        return
    if _IDLE_TIMER is not None:
        _IDLE_TIMER.cancel()
    _IDLE_TIMER = threading.Timer(_IDLE_TIMEOUT, _idle_exit)
    _IDLE_TIMER.daemon = True
    _IDLE_TIMER.start()


def _disarm_idle():
    global _IDLE_TIMER
    if _IDLE_TIMER is not None:
        _IDLE_TIMER.cancel()
        _IDLE_TIMER = None


def _idle_exit():
    emit({"event": "bye", "reason": "idle", "idle_timeout_s": _IDLE_TIMEOUT})
    os._exit(0)


def cmd_hello(req: dict) -> None:
    info = {"event": "hello", "id": req.get("id"), "worker": WORKER_NAME, "version": WORKER_VERSION,
            "python": sys.version.split()[0], "pid": os.getpid(),
            "loaded": _STATE["model"] is not None, "backend": _STATE["backend"]}
    try:
        import torch
        info["torch"] = torch.__version__
        info["cuda_available"] = bool(torch.cuda.is_available())
        if torch.cuda.is_available():
            info["gpu"] = torch.cuda.get_device_name(0)
            info["vram_mb"] = int(torch.cuda.get_device_properties(0).total_memory / 1048576)
    except Exception as exc:  # pragma: no cover
        info["torch_error"] = repr(exc)
    emit(info)


def cmd_load(req: dict) -> None:
    rid = req.get("id")
    backend = os.path.abspath(str(req.get("backend") or ""))
    if not os.path.isfile(os.path.join(backend, "corridorkey", "runtime.py")):
        emit({"event": "error", "id": rid, "error": "not a CorridorKey 2.0 backend: " + backend})
        return
    if _STATE["backend"] == backend and _STATE["model"] is not None:
        emit({"event": "loaded", "id": rid, "already": True, "load_ms": 0.0,
              "backend": backend, "gpu": _STATE["gpu"], "vram_mb": _STATE["vram_mb"]})
        return
    t0 = time.perf_counter()
    try:
        if _STATE["model"] is not None and _STATE["backend"] != backend:
            _STATE.update(model=None, ck=None, paths=None)
            try:
                import torch
                torch.cuda.empty_cache()
            except Exception:
                pass
        if backend not in sys.path:
            sys.path.insert(0, backend)
        import importlib
        import torch  # noqa: F401  (corridorkey needs it)
        ck = importlib.import_module("corridorkey.runtime")
        paths = ck.RuntimePaths.from_package(backend)
        paths.validate()
        model = ck.load_model(paths, device="cuda")
        gpu = None
        vram_mb = None
        try:
            gpu = torch.cuda.get_device_name(0)
            vram_mb = int(torch.cuda.get_device_properties(0).total_memory / 1048576)
        except Exception:
            pass
        load_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        _STATE.update(backend=backend, ck=ck, torch=torch, model=model, paths=paths,
                      gpu=gpu, vram_mb=vram_mb, load_ms=load_ms)
        emit({"event": "loaded", "id": rid, "already": False, "load_ms": load_ms,
              "backend": backend, "gpu": gpu, "vram_mb": vram_mb,
              "torch": getattr(torch, "__version__", None)})
    except Exception as exc:
        emit({"event": "error", "id": rid, "error": "load failed: " + str(exc),
              "traceback": traceback.format_exc()})


def _build_config(ck, job: dict):
    """Rotoist job spec -> corridorkey.runtime.InferenceConfig (EXR alpha output, linear frame dirs)."""
    return ck.InferenceConfig(
        hann_chunk=int(job.get("hann_chunk", 80)),
        hann_stride=int(job.get("hann_stride", 40)),
        auto_vram=bool(job.get("auto_vram", False)),
        low_vram=bool(job.get("low_vram", False)),
        carry_hint=bool(job.get("carry_hint", True)),
        hint_quality=float(job.get("hint_quality", 0.75)),
        carry_hint_quality=float(job.get("carry_hint_quality", 0.95)),
        outputs=set(job.get("outputs", ["alpha"])),
        output_format="exr",
        exr_dtype=str(job.get("exr_dtype", "half")),
        frame_dir_linear=bool(job.get("frame_dir_linear", True)),
        frame_dir_fps=float(job.get("frame_dir_fps", 24.0)),
        model_scale=float(job.get("model_scale", 1.0)),
        num_frames=int(job.get("num_frames", -1)),
        despill_strength=float(job.get("despill_strength", 0.5)),
        temp_dir=Path(str(job["temp_dir"])),
    )


def _count_outputs(out_dir: str) -> int:
    n = 0
    try:
        for root, _dirs, files in os.walk(out_dir):
            for f in files:
                if f.lower().endswith(".exr") and f.startswith("alpha"):
                    n += 1
    except Exception:
        pass
    return n


def cmd_run(req: dict) -> None:
    rid = req.get("id")
    if _STATE["model"] is None:
        emit({"event": "result", "id": rid, "ok": False, "error": "run before load"})
        return
    job = req.get("job") or {}
    ck, torch = _STATE["ck"], _STATE["torch"]
    t0 = time.perf_counter()
    total = int(job.get("num_frames", -1))
    if total <= 0:
        try:
            total = int(job.get("frame_count", -1))
        except Exception:
            total = -1
    stop_progress = threading.Event()
    out_dir = str(job.get("out_dir", ""))

    def progress_loop():
        last = -1
        while not stop_progress.wait(0.5):
            done = _count_outputs(out_dir)
            if done != last:
                last = done
                emit({"event": "progress", "id": rid, "stage": "corridorkey", "done": done,
                      "total": (total if total > 0 else None),
                      "elapsed_s": round(time.perf_counter() - t0, 2)})

    pt = threading.Thread(target=progress_loop, daemon=True)
    try:
        plate_dir = str(job["plate_dir"])
        hint_dir = job.get("hint_dir") or None
        initial_hint = job.get("initial_hint") or None
        hint_video = job.get("hint_video") or None
        os.makedirs(out_dir, exist_ok=True)
        os.makedirs(str(job["temp_dir"]), exist_ok=True)

        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()

        cfg = _build_config(ck, job)
        wcfg = ck.WriterConfig()
        print("[ck_worker] run: plate=%s hint_dir=%s initial_hint=%s out=%s chunk=%s/%s auto_vram=%s low_vram=%s hint_quality=%s carry=%s scale=%s"
              % (plate_dir, hint_dir, initial_hint, out_dir, cfg.hann_chunk, cfg.hann_stride, cfg.auto_vram,
                 cfg.low_vram, cfg.hint_quality, cfg.carry_hint, cfg.model_scale), file=sys.stderr, flush=True)
        _disarm_idle()                      # no idle shutdown while a job runs
        emit({"event": "progress", "id": rid, "stage": "corridorkey", "done": 0,
              "total": (total if total > 0 else None), "elapsed_s": 0.0})
        pt.start()
        ck.run_inference(_STATE["model"], plate_dir, out_dir, cfg, wcfg,
                         initial_hint_path=initial_hint,
                         hint_video_path=(hint_dir or hint_video))
        stop_progress.set()
        pt.join(timeout=2.0)
        elapsed = time.perf_counter() - t0

        peaks = {}
        if torch.cuda.is_available():
            peaks = {"peak_alloc_mb": round(torch.cuda.max_memory_allocated() / 1048576.0, 1),
                     "peak_reserved_mb": round(torch.cuda.max_memory_reserved() / 1048576.0, 1)}

        alpha_dir, cutout_dir, frames = None, None, []
        for root, _dirs, files in os.walk(out_dir):
            fs = sorted(f for f in files if f.startswith("alpha") and f.lower().endswith(".exr"))
            if fs:
                alpha_dir, frames = root, fs
                break
        for root, _dirs, files in os.walk(out_dir):
            if any(f.startswith("cutout") and f.lower().endswith(".exr") for f in files):
                cutout_dir = root
                break
        done_now = _count_outputs(out_dir)
        emit({"event": "result", "id": rid, "ok": True,
              "elapsed_s": round(elapsed, 2), "out_dir": out_dir,
              "alpha_dir": alpha_dir, "cutout_dir": cutout_dir, "frame_count": len(frames),
              "first_frame": frames[0] if frames else None,
              "last_frame": frames[-1] if frames else None,
              # effective settings after auto_vram (if enabled)
              "hann_chunk": int(cfg.hann_chunk), "hann_stride": int(cfg.hann_stride),
              "low_vram": bool(cfg.low_vram), "auto_vram": bool(cfg.auto_vram),
              "frames_done": done_now, **peaks})
    except Exception as exc:
        stop_progress.set()
        try:
            pt.join(timeout=2.0)
        except Exception:
            pass
        emit({"event": "result", "id": rid, "ok": False, "error": str(exc),
              "elapsed_s": round(time.perf_counter() - t0, 2),
              "traceback": traceback.format_exc()})
    finally:
        _arm_idle()


def serve() -> int:
    _arm_idle()
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        _disarm_idle()
        try:
            req = json.loads(raw)
        except Exception as exc:
            emit({"event": "error", "error": "bad json: " + str(exc)})
            _arm_idle()
            continue
        cmd = req.get("cmd")
        try:
            if cmd == "hello":
                cmd_hello(req)
            elif cmd == "ping":
                emit({"event": "pong", "id": req.get("id")})
            elif cmd == "load":
                cmd_load(req)
            elif cmd == "run":
                cmd_run(req)
            elif cmd == "shutdown":
                emit({"event": "bye", "id": req.get("id"), "reason": "shutdown"})
                break
            else:
                emit({"event": "error", "id": req.get("id"), "error": "unknown cmd: " + str(cmd)})
        except Exception as exc:  # never kill the serve loop on unexpected errors
            emit({"event": "error", "id": req.get("id"), "error": "internal: " + str(exc),
                  "traceback": traceback.format_exc()})
        _arm_idle()
    return 0


def selftest(job_path: str, backend_override: str | None) -> int:
    job = json.loads(Path(job_path).read_text(encoding="utf-8-sig"))   # accept BOM (Windows editors / PowerShell)
    backend = backend_override or job.get("backend") or ""
    cmd_hello({"id": 0})
    cmd_load({"id": 1, "backend": backend})
    if _STATE["model"] is not None:
        cmd_run({"id": 2, "job": job})
    return 0


def main() -> int:
    global _IDLE_TIMEOUT
    args = sys.argv[1:]
    if args and args[0] == "selftest":
        if len(args) < 2:
            print("usage: ck_worker.py selftest <job.json> [--backend DIR]", file=sys.stderr)
            return 2
        backend = None
        if "--backend" in args:
            backend = args[args.index("--backend") + 1]
        return selftest(args[1], backend)
    if args and args[0] == "serve":
        if "--idle-timeout" in args:
            try:
                _IDLE_TIMEOUT = float(args[args.index("--idle-timeout") + 1])
            except Exception:
                pass
        return serve()
    if args and args[0] == "version":
        print(WORKER_VERSION)
        return 0
    print("usage: ck_worker.py serve [--idle-timeout SECONDS] | selftest <job.json> [--backend DIR] | version", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
