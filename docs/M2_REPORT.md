# Rotoist — M2 Report (OFX node + Nuke 17.1 access)

Date: 24 Dec 2026 · Plan: v1.2.0 · Status: **M2 COMPLETE**
Isolation: `verify_isolation.ps1` **PASS** (`-AllowPlanned` while installed; strict PASS after uninstall/reinstall cycle).
Workspace: `C:\Rotoist` (rename planned at M4).

M2 delivers the real **`Rotoist.ofx`** node wrapping `rotoist_core`, the CorridorKey-style Nuke access layer
(`~/.nuke/Rotoist` + one marked `init.py` line + `OFX_PLUGIN_PATH`), installer/uninstaller scripts, and acceptance
inside Nuke 17.1v2 (headless + GUI launch):

```
Nodes > Rotoist > Rotoist        -> OFXcom.vfxtoolset.rotoist_v0
```

---

## 1. What shipped

| Item | Detail |
|---|---|
| OFX bundle | `dist\ofx\Rotoist.ofx.bundle\Contents\Win64\`: **40 files, 462.3 MB** — `Rotoist.ofx` (535 KB) + 36 OIIO/OCIO/EXR/… vcpkg DLLs + `rotoist_ort.dll` (20.1 MB) + `onnxruntime_providers_cuda.dll` (419.8 MB) + `onnxruntime_providers_shared.dll` |
| Plugin identity | id `com.vfxtoolset.rotoist`, label/name **`Rotoist`** (Nuke command name = OFX label), class `OFXcom.vfxtoolset.rotoist_v0`, grouping `Rotoist` |
| Loader folder | `%USERPROFILE%\.nuke\Rotoist\` ← `nuke\{menu.py, rotoist_nuke.py}` + generated `rotoist_config.json`, `install_state.json`, `backups\init.py.bak_*` |
| `init.py` | one appended marked line: `nuke.pluginAddPath(r'C:/Users/<user>/.nuke/Rotoist')  # Rotoist` (original backed up into `~/.nuke/Rotoist/backups/`) |
| OFX load path | per-user env `OFX_PLUGIN_PATH` += `<program>\dist\ofx` (default); `-OfxMode CommonFiles` copies the bundle to `C:\Program Files\Common Files\OFX\Plugins\Rotoist.ofx.bundle` instead |
| Scripts | `scripts\install_rotoist.ps1` · `scripts\uninstall_rotoist.ps1` (idempotent install, heals duplicate marker lines; uninstall removes only Rotoist items; `-RemoveCache` optional) |
| Look dev: `nuke\menu.py` | Nodes ▸ Rotoist: `Rotoist`, `Bake selected node(s)`, `Refresh diagnostics (selected)`, `Clear cache...`, `Open cache folder`, `Open logs`, `About Rotoist...` — all wrapped in try/except + `nuke.tprint("[Rotoist] …")` |

### Nuke 17.1 loading findings (new, compared with M0)
- **Static imports from the bundle dir are not resolved by Nuke's process.** Every bundle DLL is therefore
  **delay-loaded** (`/DELAYLOAD:<name>` for all 36 vcpkg DLLs + `rotoist_ort.dll`). `onLoad` explicitly preloads
  `OpenImageIO.dll`, `OpenImageIO_Util.dll` and `rotoist_ort.dll` from the bundle directory.
- **`LOAD_WITH_ALTERED_SEARCH_PATH` needs native backslashes.** A forward-slash path failed with error 126 inside Nuke
  (dependencies of OpenImageIO.dll were not found); with `\` the preload succeeds. (In a bare process both work.)
- **Do not preload the CUDA provider DLL manually** (`onnxruntime_providers_cuda.dll` standalone init fails 1114);
  ORT loads its providers lazily from `rotoist_ort.dll`'s directory as in M0.
- Nuke calls `DescribeInContext` while creating the node and `CreateInstance` / `DestroyInstance` around the node's
  life (instance map keyed by effect handle).
- **Parameter names**: spaces become underscores in Nuke's Python knob names (`Input_colour_space`, `Bake`,
  `Clear_cache`); the UI shows the human name. A **page and a parameter must not share a name** — a page `"Refiner"`
  plus a choice `"Refiner"` silently aborted every later parameter definition; the knob is now `Refiner mode`
  (knob `Refiner_mode`). OFX pages work as Nuke tabs (7 tabs, 59 OFX knobs + 30 standard Nuke knobs = 89).
- **Push buttons** (`kOfxParamTypePushButton`) appear as `Script_Knob`; `knob.execute()` (and the GUI click) triggers
  `kOfxActionInstanceChanged` with the param name and `kOfxChangeUserEdited`.
- `paramSetValue` from the bake worker thread (Status / Progress) **works** in Nuke 17.1 headless and GUI.
- A **0-input filter node is never rendered by Nuke** (Write silently produces an empty project-format frame; no
  render call reaches the plugin). Sequence mode therefore needs *any* connected input for Viewer/Write output
  (e.g. the plate Read); the **Bake** button works with no input connected at all and writes the matte sequence.

---

## 2. Node interface (`Rotoist.ofx`)

Tabs / knobs (Python knob name = name with spaces → underscores):

| Tab | Knobs (default) |
|---|---|
| **Input** | `Source` [Image sequence · Source clip] (0) · `Sequence` (folder / `####` / `%04d` pattern) · `Range` [From Input · Custom] (0) · `First` 0 · `Last` 0 · `Step` 1 · `Layer` · `Input colour space` [Auto · sRGB · Linear] (0) · `Device` [CUDA (GPU) · CPU] (0) · `Threads` 8 |
| **Prompts** | `Prompt` [Text · Box · Points · Mask file · Mask clip] (0) · `Text prompt` · `Text index` 0 (0–15) · `Text score threshold` 0.5 · `Box x1/y1/x2/y2` (normalized 0..1, top-left) · `Points` (`x,y,+; x,y,-` normalized) · `Mask file` (path) · `Reference frame` 0 (= first frame) · `Track` on |
| **Refiner** | `Refiner mode` [ViTMatte · None (SAM mask)] (0) · `ViTMatte model` [Small · Base] (0) · `Trimap erode` 15 · `Trimap dilate` 40 · `ViTMatte pad` 0.10 · `Hair pass` **on** · `BiRefNet guide` off |
| **Post** | `Feather` 0 px · `Grow / shrink` 0 px · `Black` 0 · `White` 1 · `Gamma` 1 · `Binarize` off · `Binarize threshold` 0.5 |
| **Output** | `Output pattern` (folder or pattern; empty = `<sequence dir>/rotoist_matte/<prefix>_matte.####.exr`) · `Bit depth` [Auto · 8 · 10 · 12 · 16 · 32-bit float] · `EXR compression` [ZIP · PIZ · DWA · ZIPS · RLE · None] · `Matte channel (EXR)` [A · Y · RGB] · `Frame offset` 0 · `Overwrite` on |
| **Cache / Bake** | `Cache folder` (default from config) · `Models folder` (default from config) · `Auto bake` on · **`Bake`** button · **`Clear cache`** button · `Keep intermediates` off · `Status` (multi-line) · `Progress` 0..1 |
| **Diagnostics** | `Version` · `Models` (per-set ok/MISSING) · `ORT / CUDA` (ORT version + execution providers) · `OIIO formats` (read/write lists) · `CorridorKey` (backend / conda python detection; refiner in M2.5) · `Log file` · **`Refresh diagnostics`** · **`Open logs`** · **`Open cache`** buttons |

All knobs are non-animated, with OFX tooltips (`kOfxParamPropHint`) documenting semantics/defaults. Defaults: text
detector threshold 0.5, box/points coordinates normalized to the frame with **top-left origin** (resolution
independent), reference frame 0 = first frame of the resolved range, tracking forward + backward from the reference.

### Frame modes

**Source = Image sequence (default, batch / Bake)**
1. `Sequence` → `resolveSequence` (folder scan or pattern + custom range); missing frames are reported by name.
   Reference frame is clamped to the nearest frame in the range.
2. **Job hash** = SHA-256 over tool version, resolved sequence pattern/range/frame list, **source file identity per
   frame** (path + size + mtime), prompt set (type/text/index/threshold/box/points/mask file identity), reference
   frame, track flag, refiner & trimap settings, post settings and **model folder identities** (sam31/sam3/vitmatte/
   birefnet file sizes + mtimes). Output settings are excluded so changing format/pattern reuses the alpha cache.
3. **Cache layout** `<cacheRoot>/jobs/<hash16>/`:
   `manifest.json` (job parameters + status + result/timings), `log.txt`, `masks/mask.<frame>.exr` (SAM masks,
   float32 EXR `A`), `alpha/alpha.<frame>.exr` (post-applied matte, float32 EXR `A`). All cache writes are
   tmp + rename. Global session log: `<cacheRoot>/logs/rotoist_<yyyymmdd_HHMMSS>_<pid>.log`.
4. **Masks**: ref mask from prompt (text detector → picked detection; box/points → SAM 3.1 interactive; mask file →
   image > 0.5 at ref size; text/box/points first run on the reference image only), then SAM 3.1 mask-seeded tracker
   forward and backward. **Resume**: cached masks are loaded and used to re-seed the tracker at that frame; cached
   alpha frames are skipped. `Track` off = run the prompt independently on every frame.
5. **Refine + post**: trimap (EDT erosion capped per FG component, dilation; optional BiRefNet guide) → ViTMatte
   (crop, tiling >1024 px, optional two-scale hair pass) or SAM mask if `Refiner mode = None` → post → alpha cache.
   Alpha cache files become the render-time cache (`frameReady`).
6. **Export**: reads alpha cache + source spec and writes the final matte sequence via OIIO (`writeMatte`) with the
   selected bit depth / EXR compression / EXR channel layout and `frame offset` / `overwrite`. Intermediates
   (`masks/`) are deleted after a fully successful job unless `Keep intermediates` is on.
7. **Bake thread**: pressing **Bake** or rendering an uncached frame with `Auto bake` starts a background thread
   (global compute mutex → one heavy GPU job at a time). The thread publishes `Status` (phase + frame + %) and
   `Progress` through the knobs. In sequence mode **render waits on a condition variable for the requested frame's
   alpha** (then reads it from disk and returns RGB = A = matte), so `nuke.execute(w, first, last)` with Auto bake
   on computes and writes correct frames in one pass (the export stage finishes just after the last alpha is ready).
   Changing any real knob cancels a running bake (the next render/Bake restarts with the new hash); destroying the
   instance cancels and joins the thread. `Clear cache` deletes `<cacheRoot>/jobs/*` only.

**Source = Source clip (per-frame matte in Nuke)**
- Reads the host frame (float RGBA) from the Source input, builds a top-down sRGB image (flip from OFX rows;
  `Input colour space = Linear` applies linear→sRGB, Auto/sRGB use pixels as they are — choose Linear for scene-linear
  EXR plates), keeps a per-instance session cache keyed by a hash of the prompt/refiner/post settings + frame size and
  a content fingerprint per frame.
- First computed frame = anchor: runs the prompt (or `Mask clip` input) → mask; following frames adjacent to the
  anchor / last tracked frame are **tracked by SAM 3.1** (forward and backward), re-seeding at the anchor when the
  direction changes; non-adjacent jumps re-prompt on that frame and make it the new anchor (logged in `log.txt` /
  session log). Each frame is refined by ViTMatte (+ hair pass / guide) + post and cached.
- Output: float RGBA, unpremultiplied, RGB = matte and A = matte. `Write` handles the final format.
- `Prompt = Mask clip` uses the optional second input (`Mask`, OFX mask clip) at the current frame; any channel > 0.5
  counts (works with a Roto alpha clip or a plain RGB/gray matte image). Mask clip is clip-mode only; sequence mode
  uses `Mask file` (single image at the reference frame size) or an EXR sequence via the node's `Sequence` + prompts.
- CorridorKey refiner is **not available in clip mode** and arrives with M2.5 (sequence mode only).

### Diagnostics tab
`Version` = `Rotoist 0.2.0 (M2) · com.vfxtoolset.rotoist`; `Models` shows `C:/…/models · birefnet ok · sam3 ok ·
sam31 ok · vitmatte ok`; `ORT / CUDA` after **Refresh diagnostics** = `ONNX Runtime 1.32.0 · providers:
TensorrtExecutionProvider, CUDAExecutionProvider, CPUExecutionProvider`; `OIIO formats` = `OIIO 3.2.1.2` + read/write
lists; `CorridorKey` = backend found / conda python found (M2.5 note); `Log file` = current session log. **Open logs** /
**Open cache** open Explorer at `<cacheRoot>/logs` / `<cacheRoot>/jobs`.

---

## 3. Bugs found and fixed while testing M2 (in `rotoist_core`)

1. **Access violation when SAM 3 text finds nothing** (`0xC0000005`, reproduced from the CLI and in Nuke with
   `"xyzzynothing"`): the decoder returns zero-length outputs (shape `[0, …]`); `OrtSession::run` computed element
   counts with `max(1, d)` and copied `288×288` floats from a null pointer. Fixed: outputs use
   `GetElementCount()` with an early-out for `n == 0`; `NamedTensor::count()` no longer clamps dims up;
   `Sam3Text::detect` checks output sizes. Result: clean error `SAM 3 text prompt … produced no detection above
   threshold 0.5` (CLI exit 2; Nuke Status shows the error).
2. **VRAM over-allocation / WDDM paging inside Nuke**: ORT's default CUDA arena strategy (next power of two) grew
   each of the 8+ sessions; after a text job (SAM 3 text + SAM 3.1 + ViTMatte) a following box job pushed the card to
   **15.7 / 16 GB** and everything slowed 8–15× (one track step 12 s instead of 0.15 s). Fixed in two places:
   `OrtCUDAProviderOptions.arena_extend_strategy = 1` (`SAME_AS_REQUEST`), and `ModelSet` **releases the SAM 3 text
   sessions** when a job does not need them (before box/points/mask jobs, after a job's mask stage, and after a clip
   anchor prompt when tracking is on). Re-measured in one Nuke process: text job 10.5 s then fresh box job **5.0 s**
   (was 36.1 s), peak ≈ 11.4 GB.
3. `doctor` now prints the real OIIO version (`OIIO_VERSION_STRING` → `3.2.1.2`, previously empty from an attribute
   query); `WriteOptions.matte_channel` added for EXR `A`/`Y`/`RGB`; new core helpers `readImageInfo`, `readGrayRaw`.

M1 self-test after these changes: **PASS 6/6** (`scripts\m1_selftest.py`).

---

## 4. Install / uninstall / isolation

```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_rotoist.ps1            # UserEnv OFX path (default)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_rotoist.ps1 -OfxMode CommonFiles
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\uninstall_rotoist.ps1 [-RemoveCache]
```

- Install: copies `menu.py`, `rotoist_nuke.py` to `~/.nuke/Rotoist/`; writes `rotoist_config.json` (program_root,
  models_dir, cache_root, ofx_dir, ofx_bundle, corridorkey_backend, corridorkey_python — auto-detects the existing
  CorridorKey backend read-only); appends the single marked `init.py` line after copying the original to
  `~/.nuke/Rotoist/backups/init.py.bak_<timestamp>`; registers the OFX folder in the **user** `OFX_PLUGIN_PATH`
  (broadcast `WM_SETTINGCHANGE`) or copies the bundle to Common Files; writes `install_state.json`. Running it again
  is a no-op ("already present"); duplicate marker lines are normalised to one.
- Uninstall: removes the `OFX_PLUGIN_PATH` entry (or copied bundle), removes Rotoist-marked `pluginAddPath` lines from
  `init.py` (all other lines byte-identical), deletes `~/.nuke/Rotoist`, optionally `cache\Rotoist\jobs` + `logs`.
- `verify_isolation.ps1` was fixed for a latent M0 bug in `Test-InitPyPlannedChange` (snapshot lines are
  `{value, …}` objects; it compared against the object instead of `.value`).
- Verified sequence: strict check PASS → install → `-AllowPlanned` PASS (`[nuke] expected=756 present=761/762
  modified=0 missing=0 unexpected-extra=0`, 1 Rotoist-marked `init.py` line, CorridorKey 140/140, common OFX 8/8) →
  uninstall → strict PASS (`RESULT: PASS - no protected content changed.`) → reinstall → `-AllowPlanned` PASS.
  `-OfxMode CommonFiles` exercised against a temporary directory (bundle copied and removed, env untouched).

---

## 5. Acceptance evidence (Nuke 17.1v2, installed loader/config, `OFX_PLUGIN_PATH` from the user environment)

Commands (after `install_rotoist.ps1`):

```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m2\run_acceptance.ps1 -Gui
rem  or individually:
Nuke17.1.exe -t scripts\m2\nuke_m2_tests.py        (then nuke_m2_resume.py phase 1 and 2, verify_m2.py)
Nuke17.1.exe scripts\m2\nuke_gui_installed_test.py  (GUI launch)
```

**Headless suite `scripts\m2\nuke_m2_tests.py` — PASS 20/20** (~80 s incl. Nuke start-up):

| Check | Result |
|---|---|
| A sequence EXR (plate_2k, box 435,350–793,838, 8 frames, hair pass on, Auto bake via render 0–7) | 8 render + 8 exported mattes in **14.0 s** (masks 7.44, refine 6.39, export 0.19); cache-hit Write 0.06 s |
| B sequence PNG (bus_move 6 frames, Text `"bus"`, `Hair pass` off, **Bake push button**, Auto bake off) | done in **5.6 s** (SAM 3 text score 0.9526, 1 detection; track scores 9.9–10.7); 6 mattes; progress 1.0; Write render from cache |
| C input formats PNG / DPX / TIFF sequences (2 frames each, exported as `.png` / `.dpx` / `.tif` mattes) | done 1.45 s / 1.47 s / 1.21 s; 2 mattes each + Nuke render |
| D1 clip mode: Read EXR plate → Rotoist (Source clip, Linear, box, Track) → Write EXR 0–3 | 4 files, 2.2 s, "clip: track f1…f3" logged, status `frame 3 tracked · 4 frame(s) in session cache` |
| D2 clip mode text `"bus"` PNG 0–2 | 3 files, status `frame 2 tracked` |
| D3 clip mode `Mask clip` (2nd input = hint EXR read) 0–1 | 2 files (second-input route) |
| F sequence node **without any input connected**: Bake button, Custom range 0–1 | 2 exported mattes, done |
| G Diagnostics: Refresh → Models/ORT/CUDA/OIIO formats/Log file | all populated (see §2) |
| H error path: Text `"xyzzynothing"` | Status `error: SAM 3 text prompt "xyzzynothing" produced no detection above threshold 0.500000` |
| I Clear cache button | `cache cleared (6 job folders)`, `cache\Rotoist\jobs` gone |

**Resume (`scripts\m2\nuke_m2_resume.py`, Mask file prompt = hint frame 1, ref frame 1)** — PASS:
phase 1 rendered frame 1 (9.3 s) and exited while the background bake continued → cache left with masks 0–7 and
alpha 0–2; phase 2 rendered 0–7 in **5.1 s** → `done: 8 frames in 4.94 s (masks 0.00 s, refine 4.75 s, export 0.17 s;
5 computed, 3 cached)` → `RESUME_TEST: PASS`.

**Output verification `scripts\m2\verify_m2.py` — PASS 12/12** (oiiotool → 16-bit PNG → numpy IoU against the
synthetic hints / Python reference mask):

| Output | Metric |
|---|---|
| A exported matte EXR (8 frames) | mean IoU **0.9745** (0.9728–0.9777), 29 006 soft-edge px |
| A Nuke Write render EXR (8 frames) | mean IoU **0.9745** (identical matte) |
| B text `"bus"`: frame 2 (= bus.jpg) vs `ref_bus_mask.png` | IoU **0.9658** (ViTMatte refined, hair off); tracked area 0.303–0.304 across the 6 warped frames, 19–25 k soft px/frame |
| C PNG / DPX / TIFF matte mattes vs hints | IoU **0.9767/0.9725** · **0.9766/0.9728** · **0.9765/0.9729** |
| D1 clip-mode box tracking 4 frames | IoU 0.9732, 0.9732, 0.9730, 0.9719 (mean **0.9728**) |
| D2 clip-mode text 3 frames | frame 2 vs reference **0.9628**, areas 0.300–0.303 |
| D3 clip-mode Mask clip 2 frames | IoU **0.9903 / 0.9901** |
| Resume job (mask file @ ref 1, 8 frames) | mean IoU **0.9863** (0.9839–0.9919) |
| F no-input Bake (2 frames) | IoU **0.9732 / 0.9732** |

**GUI launch test `scripts\m2\nuke_gui_installed_test.py` — PASS 4/4** (real Nuke GUI startup, loader via
`init.py` → `menu.py`):
`Nodes > Rotoist` items = `Rotoist · — · Bake selected node(s) · Refresh diagnostics (selected) · — · Clear cache... ·
Open cache folder · Open logs · — · About Rotoist...`; menu `Rotoist` created `Rotoist1
OFXcom.vfxtoolset.rotoist_v0`; menu `Bake selected node(s)` ran a 2-frame PNG job (`done: 2 frames in 6.90 s`) and
wrote 2 matte EXRs; `Refresh diagnostics (selected)` filled the ORT/CUDA string. Existing `CorridorKey` menu still
present; `~/.nuke` isolation PASS.

---

## 6. Limitations / deferred (next milestones)

- **M2.5**: CorridorKey 2.0 refiner via `ck_worker.py` (production protocol), CK knobs (`Hint quality`, `Carry hint`,
  `Window`, `Low VRAM`, `Internal resolution`, `Outputs`, `Despill`), green-screen mode, auto-unload of ORT sessions
  before CK, `Unload CorridorKey` / `Set CorridorKey backend…` menu entries, `Refiner mode` popup entries for
  CorridorKey and `ViTMatte → CorridorKey`; staging of plate/hint frames.
- **M3**: multi-object prompts (up to 16 per node; M2 = one object per node instance, combine mattes in Nuke),
  MEMatte / PixelMatte Ultra worker, remaining post ops (guided filter, sprinkles/fill holes, edge smooth, temporal
  smooth, edge stabilization), richer OCIO config/spaces, RGBA cutout/cutout+despill outputs, correction keys,
  crop mode, Read-node trace for clip-mode CK.
- **No explicit Cancel bake button** in M2 (editing a knob or destroying the instance cancels/joins the bake).
- Sequence-mode Viewer/Write render needs a connected input clip (any clip provides the canvas; pixels are ignored);
  Bake works with no input. Sequence mode exports the matte sequence even without any input.
- Clip mode is sequential-friendly: random-access jumps re-prompt on that frame (works, but tracking is lost for
  that frame) and the clip cache is per instance/process.
- GUI interactive speed was verified for correctness (GUI launch test) but not benchmarked with a Viewer; headless
  timings above are the M2 numbers (GPU timings vary ±10–20 % with desktop GPU load).

---

## 7. Files added / changed in M2

```
src\ofx\CMakeLists.txt        Rotoist.ofx target + bundle staging (delay-load list, DLL copy) + probe targets
src\ofx\Rotoist.cpp           1263 lines: OFX plugin (params/pages, render seq+clip, bake thread, diagnostics, preload)
src\ofx\engine.h / engine.cpp 759 lines: JobSpec, model pool + VRAM release, job hash, cache, sequence job runner
src\ofx\sha256.h              header-only SHA-256 (job cache key)
src\core\ort_env.h/.cpp       GetElementCount() zero-element output fix; CUDA arena_extend_strategy = SAME_AS_REQUEST
src\core\sam3_text.cpp        output size guards; zero-detection handled cleanly
src\core\oiio_io.h/.cpp       readImageInfo, readGrayRaw, WriteOptions::matte_channel (EXR A/Y/RGB)
src\cli\main.cpp              doctor prints OIIO_VERSION_STRING
CMakeLists.txt                add_subdirectory(src/ofx)
nuke\menu.py · rotoist_nuke.py · rotoist_config.json      loader sources copied to ~/.nuke/Rotoist
scripts\install_rotoist.ps1 · uninstall_rotoist.ps1        installer / uninstaller
scripts\verify_isolation.ps1                              initPyLines {value} fix
scripts\m2\nuke_m2_tests.py · nuke_m2_resume.py · nuke_gui_installed_test.py · verify_m2.py · run_acceptance.ps1
dist\ofx\Rotoist.ofx.bundle\Contents\Win64\Rotoist.ofx + 39 DLLs   (40 files, 462.3 MB)
cache\Rotoist\m2\…            input format fixtures (plate_2k_png/dpx/tif), test outputs, logs, result files
```

Runtime additions outside the program folder (only after `install_rotoist.ps1`): `~/.nuke/Rotoist/*`, the single
marked `init.py` line, and the user `OFX_PLUGIN_PATH` entry — all removable by `uninstall_rotoist.ps1`.
