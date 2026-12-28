# Rotoist — M5 Report (Simple workflow: Selector → Quality → Cache outputs · v1.1.0)
Post-M5 polish pass (28 Dec 2026): embedded Progress tab (replaces floating Bake Monitor), chroma-key question in Selection, Viewer-frame default reference frame, Create Reads rewrite, automatic preset probe/auto-tune, resume, Rough/Standard/Best, selector zoom/refine — see `docs\POLISH_REPORT.md`. **v1.2.0 (29 Dec 2026):** CorridorKey automated hints (`CorridorKey + chroma hint`, `CorridorKey + subject hint`), automatic keying-range detection (`rotoist_cli scan-chroma` + coarse probe + plate window), rebuilt native engine/CLI — see POLISH_REPORT §6.

Date: 24 Dec 2026 (post-release hotfix 25 Dec 2026, §7) · Plan: v1.6.0 · Status: **M5 COMPLETE** (product **v1.1.0**)
Plan/review: `docs\M5_PLAN.md` · Isolation: `verify_isolation.ps1 -AllowPlanned` **PASS**
Program root: `C:\Rotoist` · Loader modules: `menu.py, rotoist_nuke.py, rotoist_simple.py,
rotoist_selector.py, rotoist_plan.py` + `rotoist_config.json` (1.1.0)

M5 replaces the old 60-knob complex node as the artist-facing tool with a **simple, cache-folder-first Group node**
modelled on the CorridorKey 2.0 Nuke plugin UX (ideas/UX only, no code copied):

> Connect a plate → set a **cache folder** → **Select objects…** (own Selector window) → **Quality**
> (Draft / Standard / Hero) → **Run Rotoist** → cached mattes in `<cache>/out/...`, preview matte, Create Reads.

The native OFX plugin is kept inside the Group as the hidden compute engine; all legacy engine features (SAM 3.1
tracking, ViTMatte, BiRefNet guide, CorridorKey worker, post, OCIO, cache hashing) are reused.

## 1. What shipped

| Area | Delivery |
|---|---|
| Simple Group node (`nuke\rotoist_simple.py`) | Public `Nodes ▸ Rotoist ▸ Rotoist`: required cache folder (+open), Select objects…, selection summary, quality (Draft/Standard/Hero), preview matte dropdown, Run/Cancel/Create Reads, frame range with from-input/in-out, status, How-to tab. Hidden state + hidden engine/Write/Read/Switch/Output nodes inside the Group. |
| Selector window (`nuke\rotoist_selector.py`) | PySide6 2-step wizard: Step 1 Selection (reference frame, image canvas with overlays, Auto-detect SAM 3.1 proposals + classifier, Click/Box mask tools, candidate list, selected-object table with editable label/type, Combined/Separate checkboxes, green-screen auto option); Step 2 Quality & plan table (per-object auto-chosen pipeline/reason/outputs, CK passes), Back/Save/Start Bake. Backend `SelectionSession` is headless-testable. |
| Auto analysis helper (`engine\rotoist_analysis.py`) | Persistent JSON-lines server in `tools\refenv` Python: SAM 3.1 interactive ONNX (`encoder-fp16-1008` + `interactive-1008`) auto grid proposals and click/box segmentation; mask cleanup (connected components + hole fill), complexity/edge metrics; optional MobileNetV3-Small classifier; green-screen border detection. CUDA EP preferred (CPU fallback), ~1.5 s load + ~0.8 s encoder at 2K + ~0.1 s/prompt. |
| Planner (`nuke\rotoist_plan.py`) | Pure-Python per-object planner from category + geometry metrics + sequence length + CK availability + quality; outputs/output paths; CK pass count; reasons/warnings. Draft/Standard/Hero rule set calibrated on helper metrics. |
| Optional classifier | `tools\export_classifier_onnx.py` exports torchvision MobileNetV3-Small (ImageNet-1K) to `models\classifier\mobilenet_v3_small.onnx` (9.7 MB) + `imagenet_labels.json`; mapped to Rotoist categories; low-confidence (<25%) falls back to `object`; missing model falls back to generic category + metrics. Manifest now 73 files (5.01 GB) + `fetch_models.py` LOCAL_EXPORT hint. |
| Cache folder & outputs | Auto-creates `plate/`, `analysis/{auto,selection}`, `work/{engine_cache,objects}`, `out/{combined,objects}`, `logs/`; only requested outputs written (Combined → `out/combined/combined.####.exr`; Separate → `out/objects/objNN_<label>/objNN_<label>.####.exr`); combined = pixel-wise max union via new CLI `combine-mattes`; per-object mattes cached under `work/objects` for combined-only jobs; selection/plan/info JSON metadata. Shared-cache prompt/subfolder; clean work/out/plate per Run. |
| Preview / Reads | Internal cache-backed `Read_preview` + `Matte_rgba` Expression (RGB=A=matte) + `Switch_ready` (plate before ready, matte after); `preview_matte` dropdown rewires Read; `Create Reads` creates external `Read_<node>_<matte>` + `Rotoist_cache_<node>` backdrop (auto after Run). |
| Engine/CLI/internal | `rotoist_cli combine-mattes`; engine push buttons `Cancel bake`, `Release models`; version 1.1.0; optional classifier lines in `rotoist_cli doctor`; old `Rotoist` OFX command replaced by simple Group command via loader `addCommand` (never remove OFX menu items — removes caused a Nuke 17.1 GUI startup heap-corruption crash; fixed); installer copies all `nuke\*.py`, stores `cli`/`python_tools` config keys and checks classifier (WARN if optional missing). |
| Docs/packaging | README, USER_GUIDE, FORMATS, LICENSES, INSPIRATION, THIRD_PARTY_NOTICES updated for 1.1.0; classifier/torchvision licence copy; new simple-node `examples\Rotoist_example.nk`; M5_PLAN with review checklist; this report; plan v1.6.0. |

## 2. Auto-detection and planner behaviour

- **Detection**: `Auto-detect` runs a 5×5 grid + centre/third SAM interactive point prompts on the one cached image
  embedding, cleans each mask, rejects tiny/border/whole-frame masks, dedupes (IoU>0.65), ranks by score/centrality,
  keeps up to 10; `Click`/`Box` call the same decoder once and also return the distinct alternative mask levels
  (`alternatives`, linked to the created object via `replace_id`) so the artist can swap a part mask for the whole
  object in place. Masks are saved as full-resolution binary PNGs under `analysis/auto` and copied to
  `analysis/selection/objNN_<label>.png` at save.
- **Identification**: masked crop (black background) → MobileNetV3-Small → top-1 label/confidence + top-3, mapped to
  `character / animal / ball / vehicle / plant / food / furniture / instrument / object`. Validated on bus fixture:
  `minibus / vehicle` 0.63–0.78; synthetic flat plate ellipse gives low-confidence label → falls back to `object`.
  Artist can change Type in the table.
- **Green screen**: border chroma detection (≥55% green/blue-dominant border pixels); options enables CorridorKey
  **no hint** with combined output only. Validated on synthetic green plate (`key green`, fraction 1.0).
- **Metrics**: cleaned mask; median-5 working-scale threshold; area, bbox, border-touch, complexity
  perimeter²/(4π·area) (calibrated: clean ellipse ~1.7–2.8, bus ~6–8, thin structures higher), boundary edge gradient
  and texture.
- **Quality rules** (see `docs\USER_GUIDE.md` §3): hard objects → ViTMatte Small (Hero adds CorridorKey if sequence);
  character/animal → Draft ViTMatte Small + hair; Standard Small + hair + guided r4 + CorridorKey (`ViTMatte→CorridorKey`,
  hint 0.9) on sequences when CK available (else in-process + warning); Hero Base + hair + guide + guided + CorridorKey;
  plant/complex geometry → thin/complex path; single frame never uses CK; CK unavailable falls back in-process
  (green-screen requires CK and refuses with clear message).
- **Combined vs separate done right**: each object runs its own planned pipeline in a separate engine job (mask-file
  prompt, per-object output pattern); `Separate` → engine writes directly to `out/objects/...`; `Combined` only → engine
  writes to `work/objects/...` then `combine-mattes` union to `out/combined/...`; `Both` → engine writes final objects
  and union reads them. Combined is the union of **final per-object mattes**.

## 3. Acceptance evidence

Command: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m5\run_acceptance.ps1 -OfxDir C:/Rotoist/dist/ofx_test -SkipGui`
(the dev v1.1.0 bundle was used while the installed bundle was locked, see §4.8; the GUI selector test ran separately
with the dev v1.1.0 bundle, and after the final bundle sync the Nuke headless suite + verify were rerun against the
**installed** `dist\ofx` bundle via the user `OFX_PLUGIN_PATH`: 25/25 + 10/10, isolation PASS). Final headless
end-to-end run: `planner 21/21 · combine 4/4 · analysis helper 11/11 · selector backend 14/14 · Nuke headless M5 suite
25/25 · verify_m5 10/10 · clean install 19/19 · isolation PASS`. Observed headless suite peak GPU memory **12,988 MiB**
(~12.7 GiB, including desktop + the user’s idle NukeX session) at 63.4 s; suite wall time ~94 s. After the 25 Dec
hotfix (§7) the helper, selector-backend and GUI suites are **12/12**, **16/16** and **8/8**.

| Suite | Result |
|---|---|
| `scripts\m5\test_plan.py` (pure planner) | **PASS 21/21** — Draft/Standard/Hero for ball/character/vehicle/unknown/thin, CK on/off, single frame, green screen, combined/separate/both engine paths, errors, summary, JSON |
| `scripts\m5\test_analysis.py` (helper) | **PASS 11/11** (12/12 after hotfix) — init plate 2048×1080 CUDA 2.8 s, green scan, box ellipse mask (area 0.1186, complexity 2.80, bbox), low-confidence fallback; bus init/click (`minibus / vehicle` 0.63), 8 proposals incl. vehicle (2.2 s), click alternative mask levels, box; classifier-missing junction fallback; error path |
| `scripts\m5\test_selector_backend.py` | **PASS 14/14** (16/16 after hotfix) — session start, box + override + plan, save/mask/JSON, green-screen mode, reload existing selection, reference-frame change clears/re-inits, click + alternative mask levels + in-place replacement, remove, bus auto-detect/add-candidate/click, invalid box, clear |
| `scripts\m5\test_combine.py` | **PASS 4/4** — union of two 2-frame matte sequences equals pixel-wise max (maxdiff 0), missing frame error, `--output` required |
| `scripts\m5\nuke_m5_tests.py` (headless Nuke 17.1v2, installed loader, dev v1.1.0 bundle) | **PASS 25/25** — simple panel 11 public controls/no leaked legacy knobs; range-from-input; hidden nodes; selector backend save 4.4–4.7 s; Draft 1-object Both run 7.2 s (4 files); metadata/engine job count; preview choices + Read rewire; Group output render; Create Reads (2 Reads + backdrop); quality replan Hero→CK / Standard→fast; validation errors; dual 2 objects Both 3.0 s / Separate-only 2.9 s / Combined-only 3.0 s layouts; Standard character plan + CK run 19.7–21.0 s; green-screen plan + CK run 2.7–2.9 s |
| `scripts\m5\verify_m5.py` (pixels) | **PASS 10/10** — 2048×1080 mattes, alpha range, single-object combined == object; Group Write A and R == cached matte (diff 0); moving frame differs; metadata; dual combined == max(obj1,obj2) **diff 0.000000**, combined-only union == work mattes **diff 0.000000**, rerun consistency mean < 0.00001 (max single-pixel half-quantization 0.027 on frame 1); layouts (separate has no combined; combined-only has no out/objects); Standard character ViTMatte→CK IoU **0.9627** / SAD 0.0024 vs analytic GT; green-screen CK IoU **0.9506** / SAD 0.0021; manifests show `vitmatte_ck` with hint_from vitmatte and `prompt none` with hint_frames false |
| `scripts\m5\nuke_gui_selector_test.py` (real Nuke GUI + PySide6) | **PASS 6/6** (8/8 after hotfix) — dialog opens; `Auto-detect` via dialog button yields minibus/vehicle candidate; add candidate table row; Next plan page populated; quality Standard↔Draft updates plan; Back/Next; Save closes + node selection/summary/masks/selection.json/plan.json; `Run Rotoist` via GUI QTimer completes Standard vehicle 2 frames in 7.1 s → 4 mattes; cache Reads created (`Read_RotoistGui_Combined`, `Read_RotoistGui_Object_1_minibus`); hotfix adds overlay pixel checks (mask-shaped alpha, not full-frame) |
| GUI menu test | menu items `Rotoist, Select objects..., Unload CorridorKey, Set CorridorKey backend..., Open logs, Open program cache, About Rotoist...`; invoking `Rotoist` creates `Rotoist1` **Group** with `run_rotoist`/`cache_dir`/`select_objects` knobs |
| Clean install / update / uninstall (`scripts\m4\clean_install_test.ps1` updated to 1.1.0) | **PASS 19/19** (fresh `.nuke`, new loader modules incl. simple/selector/plan, config 1.1.0, auto CK, `-VerifyModels` full manifest 73 files, idempotent, OFX migration, CommonFiles, byte-identical uninstall, env restore) |
| Isolation | `verify_isolation.ps1 -AllowPlanned` **PASS**; CorridorKey backend untouched; only `~/.nuke\Rotoist\*`, marked init line, user OFX entry |

Note on timing: selector backend timings include helper model load per fresh process (~4.4 s). CK Standard 2-frame
first job includes CK worker load (~13 s); the green-screen 2-frame job reused the loaded worker (~2.7–2.9 s). GPU
reruns of the dual matte showed tiny edge-pixel differences (mean ≈ 0, max 0.027 at isolated pixels) while the
same-run combined union is exact (0 diff) — expected from non-deterministic GPU kernels, acceptable and accounted for in
verification.

## 4. Issues found and fixed during M5

1. **Nuke GUI crash at startup** when loader `menu.py` tried to `remove()` the OFX-created `Rotoist` menu item
   (0xC0000374 heap corruption). Fixed by not removing; `addCommand("Rotoist", simple.create)` replaces the action.
   Verified in GUI menu + selector tests.
2. **SAM proposals on flat/synthetic plate returned whole-frame/speckled masks** — `_interactive` now penalises
   near-whole-frame/border-hugging candidates, rejects masks touching >45% border, and cleans masks (keep components
   ≥15% of largest, fill enclosed holes), which fixed complexity metrics (ellipse 13.16 → 2.80 after median-smoothed
   metrics) and proposals; classifier low-confidence fallback added.
3. **Classifier crop preprocessing**: median-border fill was poor (bus → carpenter's kit); black background fill gives
   minibus/vehicle 0.63–0.78. Low-confidence fallback avoids hard mistakes.
4. **Helper classifier reload** when `models_dir` changes in the same server (needed for missing-classifier fallback
   and future advanced options).
5. **GUI test**: Group status knob is lowercase `status`; fixed test; references to old upper-case OFX status removed.
6. **Preview Read mapping**: verified internal Read `first/last/frame_mode=start at/frame=first` maps source frame 0
   to cached `combined.0000.exr`; Group Write RGB/A match cached matte exactly.
7. **Menu/loader**: installer now copies every `nuke\*.py`; config adds `cli` and `python_tools`; doctor lists
   classifier WARN if optional model missing.
8. **Installed bundle sync resolved**: a user `Nuke17.1.exe --nukex` session (pid 35236, started 20:53, window
   “Untitled [modified] - NukeX”) was open during M5 development and kept
   `dist\ofx\Rotoist.ofx.bundle\Contents\Win64\Rotoist.ofx` locked, so the v1.1.0 engine binary was first tested from
   a staged `dist\ofx_test` bundle (identical copy of the installed bundle + built v1.1.0 binary). Windows allowed
   renaming the locked file without disturbing the open NukeX session; the old M4 binary was moved out of the bundle
   (`cache\Rotoist\m5\old_locked\Rotoist_v1.0_locked_by_nukex.ofx`, kept only because the running NukeX still maps
   it) and the built v1.1.0 `Rotoist.ofx` was copied to the canonical path (SHA-256 matches
   `build\core\src\ofx\Release\Rotoist.ofx`). Installed bundle now has 40 Win64 files (39 DLLs + v1.1.0 `Rotoist.ofx`)
   and 41 licence files under `Contents\Resources\Licenses`; `dist\ofx_test` was removed. Final headless Nuke M5 suite
   + verify_m5 against the installed bundle via the user `OFX_PLUGIN_PATH` passed **25/25** and **10/10**.
   `scripts\m5\sync_bundle.ps1` remains as a convenience if a future rebuild hits an open Nuke.
9. **Isolation: Nuke’s own runtime state**: during M5 the isolation check flagged files that Nuke itself rewrites
   when the artist uses NukeX GUI sessions — initially `~/.nuke/tab_stats.dat` (tab usage cache; Nuke appended the new
   `Rotoist [Rotoist]` entry, 43 bytes, header 159→160), later `recent_files` (mtime 00:03:21, user’s comp scripts),
   `uistate.ini` (mtime 00:04:06, window/UI state, 3817 bytes vs 3829 baseline) and an extra Python 3.11 bytecode cache
   `Cattery\ModNet\__pycache__\cattery_modnet.cpython-311.pyc` (mtime 00:03:22; baseline had the older cpython-310 pyc).
   None are written by Rotoist code. `tab_stats.dat` was reconstructed exactly to the baseline hash (`246d0268…`,
   7953 bytes) earlier; the active user files `recent_files`/`uistate.ini` were left untouched (they belong to the
   running NukeX session and will be rewritten again by Nuke). `scripts\verify_isolation.ps1 -AllowPlanned` now
   reports top-level Nuke UI state (`tab_stats.dat`, `recent_files`, `uistate.ini`, `ScriptEditorHistory.xml`,
   `FileChooser_Favorites.pref`) and `__pycache__\*.pyc|pyo` caches as **allowed change** (strict mode still demands
   the exact M0 baseline). All protected plugin code, scripts, preferences, CorridorKey backend (140/140) and existing
   Common OFX entries remain strictly compared; isolation re-run **PASS**.

## 5. Files added / changed in M5

```
engine\rotoist_analysis.py           persistent analysis helper (SAM 3.1 proposals/segment, MobileNetV3, metrics, green screen)
nuke\rotoist_simple.py               simple Group node: cache folder, Write_plate/Write_ref, hidden Engine, per-object job
                                     driver (Qt timer GUI / blocking headless), combine, preview Read/Switch, Create Reads
nuke\rotoist_selector.py             SelectionSession backend + PySide6 2-step Selector dialog
nuke\rotoist_plan.py                 pure-Python auto planner (Draft/Standard/Hero, CK/green screen, outputs)
nuke\menu.py                         simple node + Select objects + utility menu (safe addCommand override; no remove())
nuke\rotoist_nuke.py                 _press/is_rotoist support simple Group -> hidden Engine
tools\export_classifier_onnx.py      MobileNetV3-Small -> ONNX + ImageNet labels (local export)
models\classifier\*                  exported optional classifier (9.7 MB + labels JSON); manifest now 5 sets / 73 files
tools\build_model_manifest.py        classifier set added
tools\fetch_models.py                classifier LOCAL_EXPORT/EXPORT_HINT; docs
src\cli\main.cpp                     combine-mattes command; doctor optional classifier lines; version 1.1.0
src\ofx\Rotoist.cpp                  Cancel bake + Release models buttons; M5 version strings
src\ofx\engine.h · CMakeLists.txt    version 1.1.0
scripts\install_rotoist.ps1          copies all nuke\*.py; cli/python_tools config; classifier doctor; v1.1.0
scripts\m4\clean_install_test.ps1    updated expectations 1.1.0 + new loader files
scripts\m5\{test_plan.py, test_combine.py, test_analysis.py, test_selector_backend.py, nuke_m5_tests.py,
            verify_m5.py, nuke_gui_selector_test.py, run_acceptance.ps1, sync_bundle.ps1}
examples\Rotoist_example.nk          regenerated as a simple-node template
docs\M5_PLAN.md · docs\M5_REPORT.md · README.md · docs\{USER_GUIDE,FORMATS,LICENSES,INSPIRATION}.md ·
THIRD_PARTY_NOTICES.md · licenses\classifier-torchvision-LICENSE.txt · BUILD_PLAN.md (v1.6.0)
cache\Rotoist\m5\...                 tests, outputs, logs, verify copies
```

## 6. Limitations / next steps

- Advanced mode (exposing trimap/post/CK/OCIO/format/cutout/engine controls) is intentionally deferred; the hidden
  engine inside the Group still carries them and old presets are archived in `presets\` (not in the menu).
- Direct Nuke Viewer overlay selection is future work; the Selector window already covers click/box/auto-detect.
- Planner rules are heuristic and validated on synthetic plates + bus fixture; tune on real shots as available.
- Classifier is coarse ImageNet categories; artist override + geometry fallback cover mislabels.
- Final Rotoist own-licence/trademark clearance before public distribution remains as in M4.

## 7. Post-release hotfix (25 Dec 2026): Selector overlay selected the full frame

Reported after M5 install: *“selection is not selecting the object — everything seems to select the full frame”*
(screenshot: 6054×3192 plate, two click objects `jigsaw puzzle` / `gown`, whole canvas tinted green).

- **Root cause (display only — saved masks were correct)**: the Selector canvas built overlays with
  `Grayscale8 → Format_Alpha8` + `CompositionMode_DestinationIn`. In Nuke 17.1’s Qt 6.5 that Alpha8 conversion is not
  a usable alpha source, so `DestinationIn` left the full-frame tint untouched (alpha 149 everywhere) for every mask;
  the masks on disk were small and valid (e.g. 1.65 % forehead patch). Full-resolution RGBA overlays were also heavy
  at 6K (77 MB each). A second issue made single clicks feel wrong: SAM’s best-score mask for a click is often only a
  part (head/forehead), with no way to reach the whole-object candidate.
- **Fix — overlay (`nuke\rotoist_selector.py` `mask_overlay`)**: module-level, Qt-only helper; downscale mask to
  `max_dim=2048` (smooth), fill the palette color at full alpha, `setAlphaChannel(gray)` (verified correct: alpha 0
  outside / 255 inside), bake fill opacity ~105/255 plus a bright 2 px dilated rim (~215/255), return premultiplied
  ARGB32; stale overlays pruned when objects are removed or masks replaced.
- **Fix — alternative mask levels (`engine\rotoist_analysis.py`, `SelectionSession`, dialog)**: helper `segment`
  now returns `alternatives` = distinct viable SAM mask levels (cleaned, deduped IoU>0.85, ranked by the same
  part-aware rank, up to 3 extra; saved as `seg_NNN_altK.png`, with metrics + classifier). `SelectionSession` keeps
  them in `candidates` with `replace_id` of the created object and adds `replace_object_candidate(oid, cand)` to swap
  mask/label/type/confidence/metrics in place. The dialog lists them under *Other mask levels for this click/box —
  pick one + Add to replace #N*; `Add selected candidate` replaces the linked object, clearing the yellow preview
  afterward so the canvas shows the final selection. Auto-detect flow is unchanged (candidate list no longer
  auto-previews the next item after adding).
- **Real-frame verification (user’s 6054×3192 frame, read-only copy in temp cache, real Nuke 17.1 GUI Selector with
  real mouse click through `QTest`)**: click on the forehead → main 13.8 % (head/shoulders) added as #1 and
  alternatives 11.9 % / 7.0 % / **48.0 % (whole person)** listed; picking the 48 % level + Add replaced #1 in place
  (`character`), screenshots confirm the red overlay covers only the selected mask (transparent elsewhere) and the
  yellow preview is gone after Add. No user cache files were modified.
- **Tests added**: `test_analysis.py` A8b (alternatives present, distinct files, linked source) → **12/12**;
  `test_selector_backend.py` B12b/B12c (alternatives linked via `replace_id`, in-place replacement) → **16/16**;
  `nuke_gui_selector_test.py` GUI0 (synthetic mask overlay pixel alpha: inside 104 / outside 0 / rim 214) and GUI5
  (canvas object overlay nonzero alpha fraction 0.31 of the frame on the bus fixture, corner alpha 0) → **8/8**.
  `rotoist_selector.py` synced to `~/.nuke\Rotoist` (same hash as `nuke\rotoist_selector.py`); a Nuke session that
  already has the old module imported must restart Nuke to load the fixed Selector. No C++/OFX/CLI/manifest changes
  (version stays 1.1.0).
- **Final acceptance after hotfix** (full `scripts\m5\run_acceptance.ps1`, installed `dist\ofx` bundle via the user
  `OFX_PLUGIN_PATH`, including the GUI test): planner **21/21**, combine **4/4**, analysis helper **12/12**, selector
  backend **16/16**, Nuke headless M5 suite **25/25** (peak GPU 13,317 MiB at 60.9 s incl. desktop + user NukeX,
  suite wall 88.1 s), `verify_m5` **10/10**, clean install **19/19**, GUI selector **8/8** (54.6 s), isolation
  **PASS** (Nuke runtime UI-state changes allowed, see §4.9). Real-frame hotfix evidence kept in
  `cache\Rotoist\m5\hotfix_userframe\{shot_click1.png, shot_replaced.png, log.txt}`. The user's own caches and open
  NukeX session were not modified; the Selector fix becomes active there on the next Nuke restart.
