# Rotoist — M2.5 Report (CorridorKey 2.0 refiner + green-screen mode)

Date: 24 Dec 2026 · Plan: v1.3.0 · Status: **M2.5 COMPLETE**
Isolation: `verify_isolation.ps1 -AllowPlanned` **PASS** (only Rotoist additions present).
Program: `C:\Rotoist` · bundle `dist\ofx\Rotoist.ofx.bundle` (40 files, 462.4 MB, `Rotoist.ofx` v0.3.0).

Rotoist now drives **CorridorKey 2.0** (existing install under `C:\CorridorKey\CorridorKey2.0`, used
strictly read-only) as its temporal refiner through a persistent Python worker, in two new refiner modes plus a
hint-less **green-screen mode** — all from the same `Rotoist` OFX node.

```
Refiner mode = CorridorKey            prompt: Text / Box / Points / Mask file  -> SAM 3.1 masks+tracking -> hint frames -> CK
                                      prompt: None (CK green screen)          -> no hint at all -> CK picks the subject
Refiner mode = ViTMatte → CorridorKey box/points/text/mask                     -> SAM masks -> ViTMatte alpha per frame -> hint frames -> CK
```

---

## 1. Delivered

| Piece | File(s) | Notes |
|---|---|---|
| Production CK worker | `engine\ck_worker.py` (346 lines, v0.2.0) | JSON-lines protocol `hello / ping / load / run / shutdown`, model loaded once per process, progress events from output-file count, idle auto-shutdown (`--idle-timeout`, default 900 s), `selftest <job.json>`, protocol fd duplicated + fd 1 redirected to stderr so library prints never corrupt JSON |
| C++ worker client | `src\ofx\ck_client.h/.cpp` (742 lines) | Win32 `CreateProcessW` with explicit handle list, sanitised environment, stderr → `<cache>/logs/ck_worker_<stamp>_<pid>.log` (+ tail in errors), persistent process reuse, sync request/response by `id`, progress callback, cancel/unload = terminate, status text |
| Dev console test | `src\ofx\ck_probe.cpp` → `build\core\bin\Release\ck_probe.exe` | spawns the worker from a plain console (not shipped) |
| Engine integration | `src\ofx\engine.h/.cpp` | refiner modes, `Prompt None`, CK staging, VRAM-aware worker unload, merge + post, manifest `corridorkey` block, hash includes worker + weights identity |
| Node UI | `src\ofx\Rotoist.cpp` | new **CorridorKey** tab (8 knobs + button), `Refiner mode` 4 choices, `Prompt` adds `None (CK green screen)`, Diagnostics `CK backend status`, `Worker` state |
| Core I/O | `src\core\oiio_io.h/.cpp` | `readImageLinear` (scene-linear plate read), `writeRgbImage` (EXR RGB half), `writeGray` channel name (`Y` for cv2-readable hints) |
| Nuke loader | `nuke\rotoist_nuke.py`, `nuke\menu.py` | menu `Unload CorridorKey`, `Set CorridorKey backend...` (folder picker → `rotoist_config.json`); diagnostics include worker script/python checks |
| Tests | `scripts\m25\{nuke_m25_tests.py, verify_m25.py, run_acceptance.ps1}` | headless acceptance suite, analytic-GT + A/B verification, orchestrator |

---

## 2. `ck_worker.py` (CorridorKey 2.0 worker, production)

- Runs with CorridorKey's own conda python (`<backend>\_conda\envs\corridorkey\python.exe`), imports
  `corridorkey.runtime` after `sys.path.insert(0, backend)`; `RuntimePaths.from_package(backend)` + `validate()` +
  `load_model(paths, device="cuda")` once per process. Nothing inside the backend folder is written (all outputs/temp
  go to the Rotoist job cache).
- **Protocol** (stdout JSON lines, every event echoes the request `id`):
  `{"cmd":"hello"}` → `hello` (worker/python/torch/gpu/vram); `{"cmd":"load","backend":...}` → `loaded`
  (`load_ms`, `already`, `gpu`) or `error`; `{"cmd":"run","job":{...}}` → `progress` events
  (`stage`, `done`, `total`, `elapsed_s`, emitted from a monitor thread counting `alpha_*.exr` output files) followed
  by `result` (`ok`, `elapsed_s`, `out_dir`, `alpha_dir`, `frame_count`, `first_frame`, `last_frame`,
  effective `hann_chunk`/`hann_stride`/`low_vram` after CK's `auto_vram`, `peak_alloc_mb`, `peak_reserved_mb`);
  `ping` → `pong`; `shutdown` → `bye`. `run` before `load` → `result ok=false`.
- **Job mapping** → `corridorkey.runtime.InferenceConfig`: `hann_chunk` (80), `hann_stride` (40), `auto_vram` (false),
  `low_vram` (false), `carry_hint` (true), `hint_quality` (0.75), `carry_hint_quality` (0.95),
  `outputs=["alpha"]`, `output_format="exr"`, `exr_dtype="half"`, `frame_dir_linear=true`, `frame_dir_fps=24.0`,
  `model_scale`, `num_frames`, `despill_strength=0.5`, `temp_dir`. `run_inference(... hint_video_path=<hint dir> |
  None, initial_hint_path=None)`.
- **Idle auto-shutdown**: `serve --idle-timeout SECONDS`; timer is disarmed during a job and on every command; on
  timeout emits `bye {"reason":"idle"}` and exits. Verified: `--idle-timeout 2` → exit after 2.0 s, `rc 0`.
- **Measured** (`conda python ck_worker.py selftest job.json`, plate_2k 8 frames + hint_2k): hello/load/run events
  clean; **model load 13.0 s**; **run 10.88 s** (progress 0→1→3→6→8); 8 alpha EXRs + settings log written under the
  job cache.
- Worker stdout stays protocol-only; warnings/progress from CorridorKey go to stderr → captured in the worker log file.

## 3. C++ worker client (`ck_client`) and spawn hygiene

- **Spawning** (learned from M0 / AIMATTE): `CreateProcessW` with `STARTUPINFOEXW` + `PROC_THREAD_ATTRIBUTE_HANDLE_LIST`
  so only the 3 stdio pipe handles are inherited, `CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT`, cwd = CK backend.
  Environment block: copy of our env with `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONEXECUTABLE`,
  `PYTHONCASEOK`, `__PYVENV_LAUNCHER__` removed; `PATH` stripped of any entry containing `nuke`/`foundry` and
  prefixed with `<env>, <env>\Library\bin, <env>\Scripts, <env>\bin, <env>\Library\usr\bin`;
  `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `PYTHONNOUSERSITE=1`, `PYTHONUNBUFFERED=1`, `PYTHONUTF8=1`,
  `PYTHONIOENCODING=utf-8`, `CONDA_PREFIX=<env>`.
  Verified from a console with `C:\Program Files\Nuke17.1v2` prepended to `PATH` (`ck_probe`, vcpkg/CLI env):
  worker started, model loaded 12.5 s, 8×2K run **10.13 s**, second run in the same process **9.28 s**
  (`reusing loaded model`), peak **7388 MB alloc / 8178 MB reserved**, unload clean.
- **Lifecycle**: one persistent worker per Rotoist process; `load` only when backend changes; a `run` is one job at a
  time (engine holds the compute mutex). Cancel (knob change / instance destroy) or **Unload CorridorKey** terminates
  the process (`TerminateProcess`) and the next CK job spawns a fresh worker and reloads (~5 s Python/torch import +
  ~13 s weights). stderr goes to `<cacheRoot>/logs/ck_worker_<stamp>_<pid>.log`; errors include the last stderr lines.
- `onUnload` sends `shutdown`; the worker also exits on stdin EOF or idle timeout.

## 4. Engine integration

### 4.1 Refiner modes and green-screen mode

| `Refiner mode` | Mask stage | Hint frames | CK call | Post |
|---|---|---|---|---|
| `CorridorKey` + Text/Box/Points/Mask file/Mask clip(as Mask file) | SAM 3.1 interactive/text + track (as M2) | per-frame SAM masks (0/1) | hint dir, `hint_quality`, `carry_hint` | Rotoist post applied to CK alpha |
| `CorridorKey` + `None (CK green screen)` | **skipped** (no SAM loaded; masks 0.00 s) | none | `hint_video_path=None` | Rotoist post |
| `ViTMatte → CorridorKey` (prompt required) | SAM 3.1 masks | per-frame **ViTMatte alpha** (trimap/hair/guide knobs, no post) | hint dir | Rotoist post |
| `ViTMatte` / `None (SAM mask)` | unchanged M2 | — | — | unchanged |

- `Prompt = None (CK green screen)` is only valid with `Refiner mode = CorridorKey` in sequence mode; any other
  combination (or clip mode) returns a clear error.
- **Source clip mode + CorridorKey / ViTMatte→CorridorKey** is rejected at render with
  `error: CorridorKey refiner needs Source = Image sequence (clip mode only supports in-process ViTMatte)`.

### 4.2 Staging (job cache, `<jobDir>/ck/`)

```
ck/plate/plate.000000.exr …   linear RGB EXR half (channel names R,G,B) — readImageLinear(src, layer, colour space)
                               EXR values kept scene-linear (HDR preserved); PNG/DPX/TIFF sRGB -> linear
ck/hint /hint.000000.exr  …   single-channel EXR half named "Y" (OpenCV-readable) — SAM masks or ViTMatte alphas 0..1
ck/out/                       CorridorKey raw outputs (plate_alpha_exr/alpha_000000.exr …)
ck/tmp/                       CorridorKey temp files (RVM feature memmap etc.)
```
- File names use the **sequence index** (0..N-1 in resolved frame order); CK outputs are mapped back to the real
  source frame numbers when merged into `alpha/alpha.<frame>.exr`.
- Non-full data windows are expanded/cropped to the full frame for staging/merging.
- Each staging folder gets a `.done` marker after all frames are written → an interrupted job reuses complete staging
  (plate/hint) on resume; `ck/out` + `ck/tmp` are wiped before each CK run.
- After a successful job the whole `ck/` folder is deleted unless `Keep intermediates` is on. CK job details are
  written to `manifest.json` (`corridorkey` block: backend, hint quality/carry, hint_from = `sam-mask`/`vitmatte`/`none`,
  elapsed_s, load_ms, peak alloc/reserved, hann_chunk/stride, low_vram, ck_frames).
- **Cache key**: refiner mode + CK knobs (hint quality, carry hint, window, low VRAM, internal resolution) + backend
  path + `ck_worker.py` identity + CK weight files (`weights/corridorkey_v2.safetensors`,
  `weights/foundation_stats.safetensors`, `vfms/moge/model.pt`, `vfms/rvm/...npz`, `vfms/cradio/C-RADIOv4-SO400M`).
- **cv2/EXR findings** (tested with CK's conda python): OpenCV reads multi-channel EXR in BGR order (so OIIO RGB
  files are converted correctly by CK's `COLOR_BGR2RGB` path), but **cannot read single-channel EXR named `A`**
  (`imread` returns None) — hints must be single-channel `Y` (half works, returns float32 2D). Our alpha/mask caches
  keep channel `A` (only read by OIIO internally).
- **Hint quality**: default 0.75 (SAM masks); tooltip suggests 0.9 for clean ViTMatte hints (no automatic change).

### 4.3 Node knobs (new **CorridorKey** tab)

| Knob | Default | Notes |
|---|---|---|
| `Hint quality` | 0.75 | CK `hint_quality` (0..1) |
| `Carry hint` | on | CK `carry_hint` (carry quality fixed 0.95) |
| `Window` | Auto | Auto = CK `auto_vram` picks chunk/stride/low-VRAM from free VRAM; 8/24/48/80 sets chunk (stride = chunk/2) and disables `auto_vram` |
| `Low VRAM` | Auto | Auto / On / Off; used when Window is explicit or with default 80/40 when Window=Auto + Low VRAM On/Off |
| `Internal resolution` | 1.0 | CK `model_scale` (0.25..1) |
| `Backend folder` | empty | empty = `rotoist_config.json` `corridorkey_backend`; read-only backend dir |
| `Unload CorridorKey` (button) | — | terminates the worker process (frees its VRAM); reload on next CK job |
| `Worker` (status) | `not loaded` | live worker state: `loaded (GPU) · pid N` / `not loaded` |

Also: `Refiner mode` adds `CorridorKey` and `ViTMatte → CorridorKey`; `Prompt` adds `None (CK green screen)`;
Diagnostics param renamed `CorridorKey` → **`CK backend status`** (a page and a parameter may not share a name in
Nuke) and shows backend / conda python / worker script detection + worker state + worker log path.
Menu `Nodes > Rotoist` adds **`Unload CorridorKey`** and **`Set CorridorKey backend...`** (PySide6 folder picker →
validates `corridorkey/runtime.py`, finds the conda python, updates `rotoist_config.json`, unloads a running worker
of the previous backend).

---

## 5. VRAM management (16 GB card, Nuke + persistent worker)

Measured problem: the persistent CK worker holds its model (PyTorch reserved ~8.3 GB after the first 2K run) in its
own process while Nuke loads SAM 3 / SAM 3.1 / ViTMatte in-process. Stacking text detection + SAM 3.1 + CK worker
used ~15.5 GB of 16.4 GB and risked WDDM paging/OOM. **`cudaMemGetInfo` inside the Nuke process was misleading on
this WDDM system** (reported 15.1 GB free while the worker held ~7 GB), so the check uses **NVML** (`nvml.dll`,
`nvmlDeviceGetMemoryInfo`, system-wide free/used) with an "unknown → be safe" fallback.

Policy implemented in `runSequenceJob` (`maybeUnloadCkForOrt`, before the mask/model stage of a CK job):
- if no worker is loaded → nothing to do; green-screen `Prompt None` needs no ORT models → worker stays loaded;
- estimated ORT need: 6000 MB (SAM 3.1 box/mask) · 7500 MB (`ViTMatte → CorridorKey`: + ViTMatte) · 10000 MB
  (text prompt: + SAM 3 text detector); margin **2500 MB** reserved for WDDM/desktop apps;
- if `free ≥ need + margin` → keep the worker loaded for a fast CK stage; else log the numbers, unload the idle
  worker, load ORT models, and let the CK stage respawn/reload the worker (≈ 18 s);
- after staging/masks: `ModelSet::releaseAll()` (SAM 3.1 / SAM 3 text / ViTMatte / BiRefNet sessions dropped) before
  the CK job, as before.

Observed in the final suite (NVML, incl. ~1.5 GB desktop apps): 2K text→CK: free 9252 MB < 12500 → worker unloaded
& reloaded; `ViTMatte→CorridorKey`: free 9239 MB < 10000 → unloaded & reloaded; 4K box→CK: free 9239 MB ≥ 8500 →
worker kept. **Whole-suite peak GPU memory dropped from ~15.5 GB to 12.5 GB** (12,510 MiB sampled) and no paging
was observed. A second box+CorridorKey job in the same session reuses the loaded worker (8.1 s for 2×2K).

---

## 6. Acceptance evidence (installed loader, Nuke 17.1v2)

Command: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m25\run_acceptance.ps1`

```
[m25] observed peak GPU memory 12510 MiB at 130.1s (includes desktop apps); suite wall time 184.4s
[m25] Nuke headless suite: PASS (11 checks)
== M2.5 verification: PASS (8/8) ==
RESULT: PASS - no protected content changed.
[m25] acceptance run complete: PASS
```

### 6.1 Headless Nuke suite `scripts\m25\nuke_m25_tests.py` — PASS 11/11

| Test | Result |
|---|---|
| K1 CorridorKey 2K EXR `plate_2k` 8 frames, Box→SAM 3.1 hint, Bake | **30.7 s** total (masks 7.30 s, refine 23.24 s, export 0.15 s; 8 mattes) · CK run **8.88 s**, hann 80/40, low_vram=0, peak 7389 MB alloc / 8300 MB reserved (first job also: worker spawn + **13.3 s** load) |
| K2 worker state | `CorridorKey worker: loaded (RTX 4070 Ti SUPER) · pid …`; status carries `CorridorKey 8.88 s, hann 80/40, peak 7389 MB` |
| K3 Write render from CK cache | frame 0 rendered from the alpha cache in 0.06 s |
| K4 green-screen (`Prompt None`, no hints) 8 frames | **8.4 s** total (masks **0.00 s**, CK **7.65 s** reusing the loaded worker, 8 mattes) |
| K5 `ViTMatte → CorridorKey` 2 frames (box, hair off) | **23.9 s** (masks 5.09 s; refine 17.80 s = ViTMatte hints + worker unload/by-VRAM + reload 12.7 s + CK **3.24 s**; CK peak 6093 MB) |
| K6 text `"bus"` → SAM 3.1 track → CorridorKey, `bus_move` 6 frames | **26.8 s** (SAM 3 text score 0.9526, 6 tracked frames; masks 8.58 s; worker unloaded for VRAM, reload 12.8 s, CK **3.67 s**; 6 mattes) |
| K7 4K `plate_4k` 4 frames, Box hint, Window Auto / Low VRAM Auto | **34.1 s** (masks 6.62 s; CK **25.73 s**, CK `auto_vram` picked **hann 80/40, low_vram=1**, peak 5410 MB alloc / 7082 MB reserved; 4 mattes) |
| K8 clip mode + CorridorKey | rejected: status `error: CorridorKey refiner needs Source = Image sequence (clip mode only supports in-process ViTMatte)…`, render fails cleanly |
| K9 `Unload CorridorKey` button | worker pid 36772 gone (`tasklist` check), `Worker` = `not loaded`, status confirms unloaded |
| K10 reload on next CK job (`plate_2k_png` 2 frames) | **23.3 s** (new worker, load 13.4 s, CK 3.42 s, 2 mattes, `Worker` loaded · new pid) |
| K11 Diagnostics `CK backend status` | `… backend found, conda python found, worker script ok | CorridorKey worker: loaded (…) · pid … | worker log: …` |
| plugin log | `released ONNX Runtime sessions (SAM 3.1 / ViTMatte / BiRefNet) before the CK job`; `unloading the idle CK worker first (free VRAM … < needed …)`; `model loaded in 13.x s`; `reusing loaded model` |

### 6.2 Quality verification `scripts\m25\verify_m25.py` — PASS 8/8

Reference = analytic ground-truth alpha of the synthetic green-screen plates (same formula as
`tools\m0\make_ck_testdata.py`). Metrics: IoU at 0.5, SAD (mean abs diff over all pixels).

| Output | Frames | IoU vs GT | SAD vs GT |
|---|---|---|---|
| **CorridorKey 2K, SAM box hint** (K1) | 8 | **0.9947** (0.9943–0.9952) | **0.0003** |
| CorridorKey 2K green-screen, no hint (K4) | 8 | **0.9935** (0.9932–0.9940) | 0.0003 |
| `ViTMatte → CorridorKey` 2K (K5) | 2 | **0.9939 / 0.9928** | 0.0003 |
| CorridorKey 4K, SAM box hint (K7) | 4 | **0.9950** (0.9944–0.9956) | 0.0003 |
| CorridorKey after Unload→reload, PNG plate (K10) | 2 | 0.9537 / 0.9546 | 0.0020 |
| **A/B:** ViTMatte (hair pass, M2 output) 2K | 8 | 0.9176 | 0.0047 |
| **A/B:** SAM hint masks (M0 synthetic hint) | 8 | 0.9415 | 0.0042 |
| CK on `bus_move` (text→SAM→CK), frame 2 vs `ref_bus_mask.png` | 6 | **0.9692** (areas 0.300–0.302, soft px ≈ 8.8–9.1 k; ViTMatte M2: 0.9658, 19–25 k soft px) | — |

On this fixture CorridorKey (hinted or green-screen) is clearly ahead of ViTMatte (SAD 15× lower, no temporal
flicker, tighter soft edge) and refines well beyond the coarse SAM hint masks.

### 6.3 Regressions

- **M2 acceptance** (`scripts\m2\run_acceptance.ps1`): headless suite **PASS 20/20**, resume **PASS**, `verify_m2.py` **12/12**, isolation PASS (core I/O additions + renamed diagnostics knob `CK backend status` reflected in the M2 diag check).
- **M1 self-test** `scripts\m1_selftest.py`: **PASS 6/6**.
- **GUI launch** `scripts\m2\nuke_gui_installed_test.py`: **PASS 4/4**; `Nodes > Rotoist` now lists
  `Rotoist · Bake selected node(s) · Refresh diagnostics (selected) · Unload CorridorKey · Set CorridorKey backend... ·
  Clear cache... · Open cache folder · Open logs · About Rotoist...`.
- **Isolation**: `verify_isolation.ps1 -AllowPlanned` PASS (`nuke 756/756 + Rotoist loader files, init.py 1 marked
  line, corridorkey 140/140, common-ofx 8/8`); CorridorKey backend untouched (read-only: model/weights/env; worker
  outputs only under `cache\Rotoist\jobs\<hash>\ck` and `cache\Rotoist\logs\ck_worker_*.log`).

---

## 7. Limitations / notes for M3+

- **CorridorKey remains sequence-mode only** (`Source = Image sequence`); clip mode shows a clear error. Read-node
  trace for clip-mode CK is an M3 option.
- Worker state is process-wide: after `Unload CorridorKey` / VRAM-driven unload the next CK job pays ~18 s
  (spawn + import + 13 s load). Keeping the worker loaded is preferred when VRAM allows.
- No explicit "Cancel CK job" button: changing a knob, deleting the node or exiting cancels by terminating the
  worker (partial staging stays for resume; `ck/out`/`ck/tmp` are wiped on the next attempt).
- CK interruption = whole-sequence rerun (CK is all-or-nothing); already-merged alpha frames are kept on resume.
- Hint quality is manual (0.75 default; 0.9 suggested for ViTMatte hints); `carry_hint_quality` fixed at 0.95.
- Only `outputs=["alpha"]`, EXR half. Cutout/despill/foreground outputs remain M3 (despill strength is plumbed in
  the protocol but not exposed as a knob yet).
- `Set CorridorKey backend...` uses a Qt folder dialog (GUI); in headless terminals edit
  `~/.nuke/Rotoist/rotoist_config.json` (`corridorkey_backend`, `corridorkey_python`) or the `Backend folder` knob.
- Nuke's GUI test calls `os._exit(0)` and can leave idle `Nuke17.1.exe --disablesessiontracking` helper processes
  behind (killed manually during development; harmless, they exit with the session).
- 4K auto run: CK `auto_vram` saw ~9.2 GB free (worker loaded) and chose **hann 80/40, low_vram=1** (peak 5410 MB)
  in 25.7 s — consistent with M0 Proof B (29.0 s at the same profile).

---

## 8. Files added / changed in M2.5

```
engine\ck_worker.py                 production CorridorKey worker (v0.2.0)
src\ofx\ck_client.h/.cpp            C++ worker client (spawn/hygiene/protocol/lifecycle)
src\ofx\ck_probe.cpp                dev-only console probe target (ck_probe.exe, not shipped)
src\ofx\engine.h/.cpp               refiner modes, Prompt None, CK staging/merge, NVML VRAM policy, manifest CK block
src\ofx\Rotoist.cpp                 CorridorKey tab, Refiner/Prompt choices, CK backend/worker knobs & buttons, v0.3.0
src\core\oiio_io.h/.cpp             readImageLinear, writeRgbImage, WriteOptions::gray_channel, selectRgbChannels
src\ofx\CMakeLists.txt              ck_client.cpp in Rotoist.ofx + ck_probe target
nuke\menu.py · rotoist_nuke.py      Unload CorridorKey + Set CorridorKey backend..., diagnostics additions
nuke\rotoist_config.json            version 0.3.0
scripts\install_rotoist.ps1         version 0.3.0
scripts\m2\nuke_m2_tests.py         diag knob renamed CK_backend_status + G5 CK status check
scripts\m25\{nuke_m25_tests.py, verify_m25.py, run_acceptance.ps1}
docs\M25_REPORT.md · BUILD_PLAN.md  (v1.3.0, M2.5 complete)
cache\Rotoist\m25\                  outputs (ck_2k, ck_gs, ck_vitck, ck_bus, ck_4k, ck_reload, …), logs, vram_peak.txt
```

Runtime artifacts outside the program folder remain only: `~/.nuke\Rotoist\*`, the marked `init.py` line, the user
`OFX_PLUGIN_PATH` entry, and CorridorKey worker logs/processes (no files in the CorridorKey folder).
