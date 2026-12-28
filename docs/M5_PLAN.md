# Rotoist M5 — Plan: Simple Workflow (Selector → Quality → Cache Outputs)

Status: **COMPLETE** (plan written, reviewed and built 24 Dec 2026) · Product version **1.1.0** · Evidence: `docs\M5_REPORT.md`
Reference UX inspected (read-only): `C:\CorridorKey\CorridorKey2.0-Nuke` (Group node, required cache folder,
auto Read + Switch, background run, hidden state, How-to-use tab). **UX ideas only; no CorridorKey code is copied.**

## 1. User-approved scope

The old 60-knob native OFX node is retired as the public interface. The new primary node is a simple, cache-folder-first
Group node like the CorridorKey 2.0 Nuke plugin:

1. **Stage 1 — Selection** (before any matte computation): own PySide6 **Selector window** with auto-detect candidates
   or click/box in the window, object labels + confidence (artist can override), preview overlay, and matte needs
   (`Combined`, `Separate per object`, or `Both`). Artist confirms.
2. **Stage 2 — Quality**: artist picks `Draft` / `Standard` / `Hero` (expectation only). The tool plans refiners per
   object and shows a readable plan (object, chosen pipeline, reason, outputs, CK passes); then computes.
3. **Stage 3 — Compute**: per-object tracking + planned refinement; combined matte = union of final per-object mattes;
   separate mattes written per object; `Both` reuses the same per-object cache.
4. **Cache folder is the only path input**: artist supplies one `cache folder`; the node creates plate cache, analysis,
   work, outputs, logs, and cache-backed Read + Switch/backdrop (`Create Reads`) automatically.
5. **Auto mode**: auto-detect + identify objects and auto-choose refiners using object type + edge/thinness metrics +
   green-screen detection + sequence length + CorridorKey availability + quality. Classifier model is an optional
   open-licensed download; click/box and generic planner fallback always work without it.
6. Connected plate input is required (any Nuke upstream); range from plate input (with simple from-input/in-out
   options). Working space assumed scene-linear (ACEScg or linear); plate frames cached as raw half EXR and fed to the
   engine as scene-linear EXR.

## 2. Architecture

```
Nodes ▸ Rotoist ▸ Rotoist                       Python Group node (new primary UI): nuke/rotoist_simple.py
 ├─ Input (Plate)                               artist connects plate (Read / Grade / Roto / ...)
 ├─ Write_plate (hidden)                        renders plate range to <cache>/plate/plate.%06d.exr (linear half EXR)
 ├─ Write_ref (hidden)                          renders reference frame PNG for selector/window preview
 ├─ Rotoist Engine (hidden OFX node)            existing native plugin, driven by Python; per-object jobs
 ├─ Read_preview + Switch + Output (hidden)     cache-backed matte output; preview dropdown switches matte
 └─ Create Reads → external Read(s) + backdrop  one Read per requested matte (+ preview convenience)

nuke/rotoist_selector.py     PySide6 Step 1/2 wizard (own window, zoom/pan, click/box, candidates, plan, run)
nuke/rotoist_plan.py         pure-Python planner (unit-testable outside Nuke)
engine/rotoist_analysis.py   persistent JSON-lines helper (refenv Python + ONNX Runtime CPU): SAM 3.1 proposals and
                             click/box mask segmentation, MobileNetV3 classifier, edge/thinness metrics, green screen
models/classifier/           optional open-licensed MobileNetV3-Small ONNX + ImageNet labels (exported locally)
src/cli/main.cpp             new `combine-mattes` command (union per-object matte EXRs → combined sequence)
```

Why this split:
- **Group + Python UI** gives a truly simple panel, cache-folder-driven outputs, Read+Switch creation, and the selector
  window — the same UX pattern the user liked in CorridorKey 2.0 Nuke. Native OFX cannot hide 60 knobs or build Nuke
  nodes.
- **Existing native OFX plugin stays as hidden engine** (inside the Group): no rewrite of SAM 3.1 tracking, ViTMatte,
  BiRefNet, CorridorKey worker, post-processing, OCIO, or the alpha cache. Python configures one single-object job per
  selected object (`Prompt = Mask file`, mask produced by the selector helper) with the planned refiner settings and
  output pattern; engine bakes in its background thread and exports the matte sequence.
- **Analysis helper runs in `tools\refenv` Python** (numpy/onnxruntime 1.32.0/PIL/torchvision available), persistent
  while the Selector is open (encoder run once, then click/box masks reuse the embedding). **Review finding:**
  CPU SAM encoder took ~20.6 s on this machine (too slow for interactive selection), while CUDA EP loads in ~1.4 s,
  encodes 1008² in ~0.8 s and answers a prompt in ~0.1 s. Helper therefore prefers CUDA (PATH prepended with the Nuke
  CUDA runtime dir + refenv `torch/lib`) with CPU fallback; the Selector calls the engine's `Release models`
  (releases ORT sessions + unloads idle CK worker) before opening, and the helper exits before baking, so VRAM never
  stacks with the engine.
- **Classifier** = MobileNetV3-Small ImageNet ONNX (~10 MB) exported locally from torchvision; labels mapped to Rotoist
  categories. Optional: if absent, planner uses generic category + geometry metrics. Downloaded/exported via model
  manager (alternative permissive upstream ONNX URL if available at implementation time).

## 3. Simple node UI (`rotoist_simple.py`)

Public tab **Rotoist**:
- `cache folder` (File_Knob, required) + `open` button + `Select objects…` button.
- `selection` summary text: `2 objects · ball, character · Combined + Separate`.
- `quality` Enumeration: `Draft` / `Standard` / `Hero`.
- `preview matte` Enumeration (updated after selection/bake): `Combined`, `Object 1 — ball`, `Object 2 — character`.
- `Run Rotoist` / `Cancel` / `Create Reads` buttons.
- `status` text (updates from plate caching, per-object engine progress, combine, done/error).
- Frame range row: `first`, `last`, `from input`, `in/out` (defaults from connected plate input like CorridorKey).
- Hidden state knobs (`INVISIBLE`): `selection_json`, `plan_json`, `ready`, `rendering`, `range_first/last`,
  `reference_frame`, `preview_items`, `last_error`.
- **How to use** tab: concise steps, cache folder description, output layout, quality expectations, licence note.
- `knobChanged` updates preview Read/file expression and rebuilds `preview matte` choices when selection changes.

Cache folder required: Run / Selector blocked with clear message when unset. Folder shared with another Rotoist node
→ ask to use `<cache>/<node name>` subfolder (CorridorKey-like), ownership metadata `rotoist_info.json`. Cache subdirs
are created automatically; before a new full compute, stale plate/work/out of *this* node are cleaned (optionally keep
plate if same source/range hash; simple: clean `work`, `out`; rewrite `plate` if source/range changed).

## 4. Cache layout and outputs

```
<cache>/
  rotoist_info.json                          {version, node, script, first, last, source_range, selection, quality}
  plate/plate.000000.exr ...                 cached plate range (raw half EXR, linear working space)
  analysis/
    reference.png                            reference frame preview (sRGB 8-bit PNG)
    candidates.json / cand_XX.png            auto-detect proposals + masks (for selector)
    selection/selection.json                 objects: id, label/category/confidence, source (auto/click/box),
                                             mask file, planned quality snapshot
    selection/obj01_<label>.png              full-res binary mask per selected object (engine Mask file prompt)
    plan.json                                per-object chosen refiner/settings/reason + outputs + estimates
  work/
    engine_cache/jobs/<hash16>/...           engine masks/alpha caches, CK staging, manifest/logs
  out/
    combined/combined.####.exr               only if Combined requested
    objects/obj01_<label>/obj01_<label>.####.exr
    objects/obj02_<label>/obj02_<label>.####.exr    only requested object mattes
  logs/
    rotoist_simple.log, combine.log
```

- Output frames follow source frame numbers (no renumbering), format EXR single-channel `A`, half, ZIP, linear.
- Only requested outputs created. Per-object mattes always computed internally for selected objects; final copy
  exported to requested `out/` paths. `Combined` = pixel-wise max union of final per-object mattes via new CLI
  `combine-mattes`.
- Group output: before ready, passes plate; after ready, Read_preview reads chosen matte pattern; `preview matte`
  switches between Combined/Object k. External `Create Reads` creates/refreshes cache-backed Read node(s) (one per
  requested output) in a backdrop next to the node, like CorridorKey; automatic after successful Run in GUI.

## 5. Selector window (`rotoist_selector.py`)

- Opens from node **Select objects…** (also menu `Nodes ▸ Rotoist ▸ Select objects…` for selected node).
- Validates cache folder + input; renders reference frame PNG (default: first frame; frame control to pick reference
  frame), starts analysis helper with that image + models dir.
- **Step 1 — Selection**
  - Image canvas (zoom/pan); reference frame spinbox with "load frame".
  - Tools: `Auto-detect` (runs proposals; shows candidate overlays + list; click candidate to add), `Click` (add object
    at point via SAM segment), `Box` (drag box via SAM segment), `Remove selected`, `Clear all`.
  - Object list: color, id, label + confidence, category (editable combo: auto/character/animal/ball/vehicle/plant/
    product/thin/other), mask preview; artist can change label text.
  - Overlay/quick-mask toggle.
  - Matte needs checkboxes: `Combined matte`, `Separate matte per object` (at least one required; both allowed).
  - Green-screen hint: if helper detects green/blue background, show "Green-screen background detected — CorridorKey
    can key without a hint" and offer `Use green-screen key (no object needed)` option (selection objects = special
    `green_screen` marker; combined matte = CK no-hint; separate disabled/explained). Implement as an alternative
    selection mode when green screen detected; artist confirms.
  - `Next` enabled with ≥1 object (or green-screen option) and ≥1 matte need.
- **Step 2 — Quality & Plan**
  - Quality radio (Draft/Standard/Hero) init from node knob.
  - Plan table rebuilt live via planner: Object | detected type | planned pipeline | reason | output files; CK pass
    count/time note.
  - `Back`, `Save`, `Start Bake` (saves selection + masks to cache/analysis/selection, writes hidden node knobs,
    closes window after launching run). In headless/test mode the same save functions are callable without Qt.
- Helper protocol (JSON lines over stdin/stdout, persistent):
  - `init(image, models_dir, classifier_dir)` → image size, green_screen detection; loads SAM encoder + classifier on CPU
  - `propose(grid=6, max=10)` → candidates [{id, mask_file, score, bbox, area, metrics, label, category, confidence}]
  - `segment(point=[x,y])` / `segment(box=[x1,y1,x2,y2], points=[...])` → mask_file, score, metrics, label/category
  - `classify(mask_file)` → label/category/confidence
  - `shutdown`
- Masks: full-resolution binary PNG (white = subject) at reference frame size; overlay drawn in Qt from contour/mask.
- Helper crash/missing model → clear message; click/box can fallback to a simple center/threshold mask? No: if SAM model
  missing, selector reports the missing model (installer doctor models) and cannot segment; auto-detect disabled.

## 6. Auto-detect, classify, planner

### Analysis helper (`engine/rotoist_analysis.py`)
- SAM 3.1 ONNX graphs from `models/sam31/onnx/` (`encoder-fp16-1008.onnx` + `interactive-1008.onnx`) mirrored from
  `src/core/sam31.cpp` preprocessing: RGB 0..255 bilinear 1008², prompts normalized; 4 masks + IoUs; best mask
  sigmoid/threshold > 0.5 resized to image.
- Auto proposals: grid points (default 6×6 over image, plus center-weighted points) in one encoder session; for each
  point run interactive decoder; filter (IoU score ≥ 0.35, area 0.3%..85%, reject >65% border-touching background),
  NMS IoU > 0.7, keep top 10 by score×centrality×area sanity; save mask PNGs + metrics + classifier label.
- Manual click/box: one interactive prompt (`+` point; box corners types 2/3) on cached image embedding; return best mask
  (if click mask empty or tiny, return clear error; artist can box).
- Classifier: MobileNetV3-Small ONNX (1×3×224×224 normalized ImageNet); input = masked object crop with background set
  to neutral gray (or mean border colour); top-1 label + probability + top-3; map ImageNet class names to Rotoist
  categories via keyword table (person/character, animal, ball/sports, vehicle, plant, food, clothing, furniture,
  instrument, product/hard, other). Missing classifier file → label "object", category "unknown", confidence 0.
- Metrics per mask: area fraction, bbox, perimeter²/area (complexity/thinness), boundary-band mean edge magnitude
  (softness/detail), number of connected components / hole ratio, border touch. Green screen: border median RGB chroma
  (G dominant or B dominant ratio > threshold), saved in init result.
- CUDAExecutionProvider preferred (benchmark above), CPU fallback if CUDA EP cannot initialise (reported in Selector
  status as `SAM CPU (slow)`). Session load once; auto-detect uses the cached image embedding (measured 5×5 proposals
  ~1.3–1.8 s including classifier). Masks are cleaned (significant connected components + interior hole fill) before
  metrics/classification to avoid SAM speckles on flat/synthetic plates.
- Classifier review: MobileNetV3-Small exported locally (`tools\export_classifier_onnx.py`, 9.7 MB + 1000 labels);
  validated on the bus fixture (full/cropped/masked-black crop -> minibus / vehicle 0.64–0.78). Low-confidence
  (<0.25) labels fall back to category `object` so geometry metrics drive planning on synthetic/flat plates.
  Green screen detection validated on the synthetic green plate (key green, border fraction 1.0).

### Planner (`nuke/rotoist_plan.py`)
Pure function `plan(selection, quality, green_screen, ck_available, frame_count, has_ck_backend, is_clip)` →
`{outputs, objects:[{id,label,category,pipeline:{refiner, model, hair, guide, trimap..., guided_radius}, reason,
output_dir, output_pattern}], ck_passes, notes, estimates}`.

Rules (category + metrics override + quality):
- Green screen selection → CK no-hint (`Prompt=None`, refiner CorridorKey) for Standard/Hero (sequence, CK available);
  Draft → ViTMatte Small + SAM? For green screen without SAM hint in Draft, fallback: CorridorKey only available
  no-hint; if CK unavailable, selector warns and asks for object selection. Approved mapping: Draft/Standard/Hero green
  screen = CK no-hint if CK available; else warn and use manual object selection.
- Ball/vehicle/product/hard smooth object (low edge complexity, low detail):
  - Draft: ViTMatte Small, hair off, guide off
  - Standard: ViTMatte Small, hair off; CK temporal only for sequences if object category character/animal or high
    flicker metric (not for simple hard objects unless `Best`? Approved table: Standard ball → ViTMatte Small; Hero →
    ViTMatte Small + CK temporal if sequence helps)
  - Hero: ViTMatte Small (or Base if edge metric high) + CorridorKey temporal (sequence + CK available) using
    ViTMatte→CorridorKey with hint quality 0.9; hard objects can keep hint 0.75? planner chooses 0.9 for ViTMatte hints.
- Character/animal/hair/fur or high detail/soft edge:
  - Draft: ViTMatte Small + Hair pass, guide off, trimap 15/40; no CK
  - Standard: ViTMatte Small + Hair + Guided filter (r 4, eps 0.01) if edge complexity high; sequence + CK available →
    `ViTMatte → CorridorKey` (hint 0.9) or `CorridorKey` from SAM mask hint (0.75)? Planner chooses `ViTMatte → CK`
    for characters if time allows (quality best); else ViTMatte+post. Approved Standard allows CK on sequences when it
    helps. Use `ViTMatte → CorridorKey` for character/hair Standard/Hero; CK load time noted.
  - Hero: ViTMatte Base + Hair + BiRefNet guide + Guided filter r 4/eps 0.01 + CorridorKey (`ViTMatte → CorridorKey`,
    hint 0.9).
- Thin/complex (high perimeter²/area, multiple components, thin detail):
  - Draft: ViTMatte Small + Hair
  - Standard: ViTMatte Base + Hair + Guided filter; no guide unless metrics very thin? (Hero guide). Could use Base.
  - Hero: ViTMatte Base + Hair + guide + guided filter + CK sequence.
- Unknown/other with low metrics: like hard object; high metrics: like character.
- Multiple objects:
  - Per-object plans independent.
  - Separate: each object output `out/objects/objNN_label/...`.
  - Combined only: per-object alphas computed via engine jobs; union via CLI combine. If >1 objects choose CK, each
    CK object gets its own CK job for alpha (or if both requested too) — CK passes counted; planner groups non-CK jobs
    normally. (Simple, correct; optimization of grouped CK union can come later.)
  - Both: same per-object outputs plus combined.
  - Green screen + other objects: disallow mixing? Allow green_screen only as whole-selection option (no other
    objects), simplest and clear.
- `ck_available`: node config CK backend/python/worker exists; sequence length >= 2 for CK? CK can handle 1 frame but
  temporal benefit only ≥2; planner may allow CK for ≥2 frames, otherwise in-process ViTMatte.
- Planner result stored in `plan.json`; UI shows plan table; hidden engine jobs get exact knob settings.

## 7. Engine / CLI / model changes

- **CLI `combine-mattes`**: `rotoist_cli combine-mattes --output <pattern> --first N --last N <input pattern 1> <input
  pattern 2> ...` (or `--input-dir` list); reads each input matte via `readGrayRaw` (first channel), checks size, writes
  max union with `writeMatte` (`WriteOptions` default EXR half ZIP `A`; optionally `--bits 16|32`, `--channel A|Y`).
  Exit non-zero on missing frame/size mismatch. Used by simple node for Combined output; tested in CLI + Nuke.
- **Engine plugin internal label**: rename OFX label/plugin description to `Rotoist Engine` (internal) and grouping
  `Rotoist` (or keep hidden via menu manipulation) so the public `Rotoist` command creates the simple Group. Verify
  old tests/tools referencing plugin class `OFXcom.vfxtoolset.rotoist_v0` still work (class id unchanged; label
  changes only menu/tab display). Update `menu.py` to provide simple node command as `Nodes ▸ Rotoist ▸ Rotoist` and
  remove/replace the old OFX menu item if present.
- **Engine control**: add engine push buttons `Cancel` (sets running bake cancel) and `Release models` (ModelSet
  releaseAll + unload idle CK worker optionally) for Python Group/Cancel/cleanup; keep old knobs/tests working.
  Engine `Bake` already background + status/progress; Python polls Status. Verify setting knobs and pressing Bake from
  Nuke Python (headless and GUI) works.
- **Model manager**: add optional `classifier` set (`models/classifier/mobilenet_v3_small.onnx` +
  `imagenet_labels.json`) with SHA-256 in manifest; `tools/export_classifier_onnx.py` (torchvision export, ImageNet
  labels); extend `tools/fetch_models.py` `LOCAL_EXPORT`/hosted handling + manifest builder; installer doctor optional
  info (not required for engine; planner fallback). Document licence (torchvision BSD-3, ImageNet weights) in
  `LICENSES.md`/`THIRD_PARTY_NOTICES.md`.
- `engine/rotoist_analysis.py`: stdlib + numpy/PIL/onnxruntime (refenv Python). No Nuke import; test standalone.
- Loader: `nuke\rotoist_simple.py` (Group creation + cache/render + engine driver + planner glue + reads),
  `nuke\rotoist_selector.py` (Qt), `nuke\rotoist_plan.py`. Installer copies all `nuke\*.py` to `~/.nuke\Rotoist`.
  Config gains `python_tools` (`program_root/tools/refenv/Scripts/python.exe`) and `cli` path; resolve dynamically if
  absent. Keep `rotoist_nuke.py` utility functions (CK backend, open logs/cache, diagnostics) for menu/presets etc.

## 8. Tests & acceptance (new M5 suite)

- **Planner unit tests** (`scripts/m5/test_plan.py`, refenv Python): categories × metrics × quality × CK availability ×
  frame count; combined/separate/both outputs; green screen; fallback classifier; plan JSON schema; CK pass counts.
- **Analysis helper tests** (`scripts/m5/test_analysis.py`): launch helper with existing fixtures (`plate_2k_png` frame,
  `bus_move` frame): init/green-screen detection on synthetic green plate; proposals return valid masks; click/box
  segmentation returns mask covering subject; classifier runs on bus crop (expect vehicle/bus category) and synthetic
  ball fixture if available/fallback if classifier missing; missing classifier fallback label `object`; helper times
  recorded (CPU).
- **CLI combine test**: union two matte sequences → expected max per pixel; missing frame error; half A EXR verified by
  reading raw.
- **Nuke headless M5 suite** (`scripts/m5/nuke_m5_tests.py`): create simple Group node on `plate_2k` (connected Read),
  set cache folder (temp under cache/Rotoist/m5), inject selection JSON + masks (one ball-like and one character-like
  from helper or fixture masks) and run:
  - Cache folders created; plate cached; outputs only requested (Combined, Separate, Both);
  - per-object files frame names/values; combined = max of per-object mattes; manifest/info/plan written;
  - quality Draft vs Standard/Hero plan and at least one real CK sequence job (2-frame) verifies CK auto-use, VRAM peak;
  - preview dropdown switches Read_preview; `Create Reads` builds external Reads in backdrop; output clip shows matte
    after ready and plate before ready (or black/plate semantics tested);
  - missing cache folder / missing input errors; shared cache warning/subfolder; classifier missing fallback;
  - selector helper launched headless via backend functions (no Qt window) for auto proposals/click/box and selection
    saving; green-screen flow (Prompt None CK) tested with green-screen fixture.
- **Selector GUI test** (Nuke GUI script, PySide6): open Selector on node with fixture, load reference, auto-detect
  populates candidates, click candidate adds object, set output Combined+Separate, Next → plan visible, Back/Next,
  Start/Save; verify node knobs updated and window closes; cleanup helper process. Keep lightweight (no full bake or
  use 2-frame job).
- **Regressions**: M1 selftest (core/CLI) must pass; old native engine OFX smoke tests still pass for engine knobs
  (optional subset/new M5 covers engine bake); installer clean install test updated for new loader files; M4 verify/
  docs checks updated for M5; isolation PASS. Add `docs/M5_REPORT.md` with evidence, update README/USER_GUIDE/FORMATS/
  LICENSES/INSPIRATION, BUILD_PLAN v1.6.0.

## 9. Risks & mitigations

| Risk | Mitigation |
|---|---|
| SAM 3.1 CPU proposal latency | Benchmark first; cache encoder; default grid 6×6; optional CUDA provider for helper when CUDA available and no bake running; click/box always single decoder pass; status in selector. |
| Classifier labels coarse/odd on synthetic plates | Categories mapped broadly; artist override; planner largely driven by edge/thinness metrics + green screen; fallback generic category. |
| Driving hidden OFX engine from Python Group | Prepare plate with Nuke Write; configure engine knobs via Nuke Python; press Bake push button, poll Status from main thread with timer (GUI) / blocking loop (headless); add engine Cancel/Release buttons; test in Nuke 17.1 first. |
| Group output / Read pattern with arbitrary frame numbers | Use explicit `%06d`/`####` pattern + Read `first/last/start at` per source frames; test with frames starting 0 and 1001. |
| CK worker/VRAM with per-object jobs | Engine already releases ORT sessions before CK and unloads idle worker by NVML policy; helper is CPU and exits before bake; planner counts CK passes/time; sequence only. |
| Large cache/disk use | Cache folder user-chosen; plate/work/out regenerated; document size; clear cache per node; stale work cleanup before recompute; `Create Reads` reads cache. |
| Nuke GUI vs headless event loops | Share same backend functions; `run` uses QTimer state machine in GUI and blocking loop in headless tests; selector backend callable without Qt. |
| Old node/preset/menu conflicts | Rename OFX engine label to internal, menu creates Group; update loader/installer/tests/docs; old UI not in Nodes menu. |
| Colour management of cached plate | Write raw half EXR from Nuke working space (scene-linear assumption); engine reads EXR scene-linear → sRGB models; document; optional OCIO working-space conversion later advanced. |

## 10. Build phases (order)

1. Plan doc + engine/CLI foundation: `combine-mattes` CLI, engine `Cancel`/`Release models` buttons + internal label;
   rebuild and smoke-test engine change.
2. Model/analysis foundation: export MobileNetV3-Small ONNX + labels; manifest/fetch support; `rotoist_analysis.py`
   helper with proposals/segment/classify/metrics/green-screen + tests (benchmark CPU).
3. Planner (`rotoist_plan.py`) + unit tests.
4. Selector backend + PySide6 window (`rotoist_selector.py`).
5. Simple Group node (`rotoist_simple.py`), cache/outputs/Reads/engine driver, menu/loader/installer updates.
6. Nuke headless M5 suite + selector GUI test; fix issues; VRAM check.
7. Docs/M5 report/plan update, M1 regression, installer clean test/M4 verify updates, isolation, cleanup processes.

## 11. Plan review (pre-build checklist)

- [x] Existing engine supports per-object engine jobs via `Prompt = Mask file` + mask PNG at ref frame size and
      `Refiner mode` choices (`ViTMatte`, `CorridorKey`, `ViTMatte → CorridorKey`, `None`) in **sequence mode**:
      verified in `engine.cpp` (`readMaskFile`, `promptMask`, `resolveJob`, export stage).
- [x] Engine exports matte EXRs via `writeMatte` with `Output_pattern`/`Output_mode=Matte only`/`Bit depth=Auto` and
      supports custom `Cache_folder` (verified `readSpec`/`resolveJob`).
- [x] New CLI combine needs only `readGrayRaw` + `writeMatte` + `formatOutPath` (already in core `oiio_io`); no new
      library dependency.
- [x] `Input OCIO space = "scene_linear"` allowed in `resolveJob` and `ocioConvert` resolves scene_linear role →
      ACEScg; raw linear EXR cached plate can be treated scene-linear → sRGB for models. Verify in helper tests.
- [x] `tools\refenv` Python has numpy 2.5.5, PIL 13, onnxruntime 1.32.0 (TensorRT/CUDA/CPU providers), torchvision
      0.26.0, torch 2.11 for classifier export; CK conda env not needed for helper.
- [x] CorridorKey 2.0 Nuke reference UX studied: simple Group + required cache folder + internal Write plate + hidden
      state knobs + Read/Switch + background progress + Create Reads; mirror UX with own code.
- [x] Existing loader/menu/installer copy only menu.py/rotoist_nuke.py; must extend installer to copy all
      `nuke\*.py` and update config (`cli`, `python_tools`); include in phase 5.
- [x] Existing M4 tests depend on old node knobs (`nuke_m4_tests.py`, GUI test, verify_m4); update/retire old UI tests
      and document M5 changes; core M1 selftest stays.
- [x] SAM proposal benchmark: CPU encoder 20.6 s (rejected); CUDA EP 1.4 s load + 0.8 s encoder + 0.1 s/prompt;
      helper uses CUDA-first with CPU fallback; classifier exported (MobileNetV3-Small, 9.7 MB) and validated.
- [x] Helper mask cleanup added after metrics review (SAM speckles inflated perimeter/complexity on flat plates;
      run-length connected components + hole fill gives clean object masks and stable complexity).
- [x] Engine/CLI phase 1 built: `combine-mattes` CLI tested (pixel-wise max = 0 diff on half EXR pair), engine
      `Cancel bake` / `Release models` push buttons compiled into dev bundle (`dist\ofx_test` while the user's open
      NukeX session holds the installed bundle; to be synced when Nuke closes).
- [x] Nuke 17.1 Group node creation + `Write_ref` + `Write_plate` render verified (smoke1/2); hidden engine driving,
      per-object jobs, combined/separate/both outputs, preview Read/Switch, Create Reads, Standard CK and green-screen
      keying verified in Nuke headless M5 suite **25/25**, pixel verification **10/10**, GUI selector test **8/8**
      (includes post-release mask-overlay pixel checks, see M5_REPORT §7).
- [x] Menu replacement review: removing/mutating the OFX menu item crashed Nuke 17.1 GUI at startup (heap corruption);
      fixed by NOT removing it — `addCommand("Rotoist", simple.create)` replaces the command action safely. Verified by
      GUI menu test (menu items list + Group creation) and GUI selector test.
- [x] Final build/verification: planner 21/21, helper 12/12, selector backend 16/16, CLI combine 4/4, headless Nuke
      25/25, verify_m5 10/10, GUI selector 8/8, clean install 19/19, isolation PASS; version 1.1.0 built and installed
      bundle synced (v1.1.0 Rotoist.ofx + 41 licence files; installed-bundle headless suite 25/25 + verify 10/10).
      Post-release hotfix (Selector overlay + alternative mask levels) documented in M5_REPORT §7.
      See `docs\M5_REPORT.md`.

Post-M5 polish pass (28 Dec 2026): see `docs\POLISH_REPORT.md` (embedded Progress tab, chroma-key question, Viewer-frame start, Create Reads rewrite, auto-tune, resume, Rough/Standard/Best, selector zoom/refine). v1.2.0 (29 Dec 2026): CorridorKey automated hints (chroma / subject) + automatic keying range + rebuilt engine/CLI (POLISH_REPORT §6).

*End of M5 plan.*
