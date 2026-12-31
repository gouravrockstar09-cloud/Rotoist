# Rotoist 1.3.0 — User Guide

Rotoist is a native OFX matte tool for Foundry Nuke 17.1 (Windows). The public workflow is a **simple Group node**:

> **Connect a plate → set a Cache folder → Select objects… → Quality → Run Rotoist.**

Rotoist opens its own **Selector window**, auto-detects objects on open (click/box/refine if needed), and asks what
mattes you need (**Combined**, **Separate per object**, or **both**). You only choose a quality expectation
(**Rough / Standard / Best**); Rotoist automatically chooses the best preset per object — probing candidate presets on
a few frames when useful (Standard targeted, Best broader) — using ViTMatte, hair pass, BiRefNet guide, guided filter,
CorridorKey temporal refinement or green-screen keying, and writes only the requested mattes into the cache folder.
There are no manual fine-tune settings. An embedded **Progress** tab in the node properties shows live progress (Cancel,
resume, keeps the last done/error/cancelled state); the node previews a cached matte and **Create Reads** builds a
display-ready multi-layer AOV reader (`Read_<node>_Mattes`; Shuffle any available matte) beside it.

> **Picture tutorial:** see [`TUTORIAL.md`](TUTORIAL.md) for a step-by-step visual walkthrough with
> screenshots (generated random-shape demo clips, no project footage), including the current
> subject-hint reflection-protection workflow (hint quality 0.60 + CK hole patch with SAM 3.1 confirmed / ViTMatte object matte, tracked protection mask, manual Add edits).

- Program root: `C:\Rotoist`
- Nuke command: **`Nodes ▸ Rotoist ▸ Rotoist`** (creates the simple Group node)
- Loader folder: `%USERPROFILE%\.nuke\Rotoist` (`menu.py`, `rotoist_nuke.py`, `rotoist_simple.py`,
  `rotoist_selector.py`, `rotoist_plan.py`, `rotoist_config.json`, `install_state.json`, `backups/`)
- Hidden engine: the native `Rotoist.ofx` plugin runs inside the Group (node named `Engine`) — the old 60-knob
  complex node is retired from the Nodes menu.
- Cache per node: whatever **cache folder** you set (subfolders created automatically).

---

## 1. Install, update, uninstall

**One-command install (recommended):** run `install.cmd` (double-click in a repo checkout) or the standalone
`Rotoist-Setup.cmd` from the GitHub release. It downloads and configures every dependency except Nuke itself
(engine bundle + `rotoist_cli.exe`, Python helper env, exported models + SAM 3.1, optional CorridorKey 2.0 after
licence acceptance), registers the loader/OFX path and runs the doctors. See [`SETUP.md`](SETUP.md) section 2.

```powershell
# standalone one-liner (downloads Rotoist-Setup.cmd and runs it; default folder %LOCALAPPDATA%\Rotoist)
curl.exe -L -o Rotoist-Setup.cmd https://github.com/gouravrockstar09-cloud/Rotoist/releases/latest/download/Rotoist-Setup.cmd
.\Rotoist-Setup.cmd
# useful installer flags: -Full (optional legacy SAM 3 text set), -SkipCorridorKey, -AcceptLicenses,
# -AcceptCorridorKeyLicense, -Dir <folder>, -OfxMode CommonFiles, -Verify, -NoPause, -Help

# lower-level loader install / update (used by install.cmd; for developers/manual setups):
powershell -NoProfile -ExecutionPolicy Bypass -File C:\Rotoist\scripts\install_rotoist.ps1

# optional model checks / downloads (default manifest = 13 runtime files; optional sam3 = +4)
... install_rotoist.ps1 -VerifyModels      # SHA-256 of all runtime manifest files
... install_rotoist.ps1 -DownloadModels    # fetch missing hosted SAM 3.1 files from Hugging Face
... install_rotoist.ps1 -WithSam3Text      # also include the optional legacy SAM 3 text set
... install_rotoist.ps1 -OfxMode CommonFiles  # copy bundle to Common Files OFX (elevated)
... install_rotoist.ps1 -CKBackend D:\CK\CorridorKey2.0

# update an existing standalone install in place (checks GitHub; -Check only reports; close Nuke first)
.\Rotoist-Update.cmd
.\Rotoist-Update.cmd -Check

# uninstall (keeps cache unless -RemoveCache)
powershell -NoProfile -ExecutionPolicy Bypass -File C:\Rotoist\scripts\uninstall_rotoist.ps1 [-RemoveCache]
```

What the installer writes (and nothing else):

| Item | Location |
|---|---|
| Loader + selector/planner modules + config/state/backups | `%USERPROFILE%\.nuke\Rotoist\` |
| One marked plugin path line | appended to `%USERPROFILE%\.nuke\init.py` (`nuke.pluginAddPath(r'.../Rotoist')  # Rotoist`) |
| OFX load path | `<root>\dist\ofx` in user `OFX_PLUGIN_PATH` (or bundle copied to Common Files) |
| Program cache/logs | `<root>\cache\Rotoist\` (CLI/test data); simple node outputs live in each node's **cache folder** |

- Re-running the installer is idempotent; when the program folder moved, the old Rotoist OFX entry recorded in the
  previous config is replaced by the new one; original `init.py` lines are preserved (backup in `Rotoist\backups`).
- **CorridorKey 2.0 auto-detection** (read-only): `ROTOIST_CK_BACKEND`, previous config,
  `<root>\third_party\CorridorKey2.0` (installed by `install.cmd`), sibling folders, `%USERPROFILE%\CorridorKey\CorridorKey2.0`,
  `C:\CorridorKey\CorridorKey2.0`, shallow scan; `-CKBackend` overrides. Missing CK is a warning - Rough / in-process
  modes still work; green-screen keying and Standard/Best CorridorKey choices need it.
- **Doctor** at the end: bundle + DLL count, loader files, exact init marker, OFX path, OCIO config, required model
  files (11/11: SAM 3.1, ViTMatte S/B, BiRefNet guide), optional `sam3`/classifier, CorridorKey backend/python/worker.
  `scripts\verify_isolation.ps1 -AllowPlanned` checks protected content (`~/.nuke` other files, CorridorKey backend,
  existing Common Files OFX bundles) against the M0 baseline.
- Restart Nuke after installing. The simple node needs the loader modules (`rotoist_simple`, `rotoist_selector`,
  `rotoist_plan`) on Nuke's Python path (installed in `~/.nuke\Rotoist`).
- If Nuke was open while the plugin was rebuilt, Windows may keep `dist\ofx\...\Rotoist.ofx` locked; after closing
  Nuke run `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m5\sync_bundle.ps1` (or `scripts\build.ps1`)
  to copy the latest built engine binary + licence/notice files into the installed bundle. The simple node still works
  with an older engine binary (Cancel/Release buttons are optional), but sync after updating.

---

## 2. The simple workflow

### Node panel (`Rotoist` tab)

| Control | Purpose |
|---|---|
| `cache folder` + `open` | **required**; all subfolders/files are created under it. Run/Select objects refuse to start without it. |
| `Select objects…` | opens the Selector window (2-step wizard). A new selection starts on the **current Viewer frame** (clamped to the node range); an existing saved selection reopens on its saved reference frame. Tooltip/title explains auto-detect, click/box, labels, Combined/Separate and the chroma-key question. |
| `selection` summary | read-only text, e.g. `2 objects · ball, character · Combined + Separate` or `green-screen key (green) · Combined` |
| `chroma keyer` | manual selector (5 choices): **Auto (detect)** (default; the Selector asks when a green/blue screen is detected), **CorridorKey (key screen)** (whole frame keyed with CorridorKey without hints, Combined only; selection/plan built at the current Viewer frame immediately; Run keys directly; Select objects opens in keying mode), **CorridorKey + chroma hint** (CorridorKey guided by an automated rough foreground hint computed per frame from the detected screen colour, hint quality 0.60), **CorridorKey + subject hint** (CorridorKey guided by a per-frame rough full-foreground keying hint: character, door, props, set; screen removed; object-verified blue/green reflections protected by a SAM-tracked mask; hint quality 0.60 + CK hole patch (selection-vs-alpha comparison, SAM 3.1 object confirmation, ViTMatte object matte); no ViTMatte object matte in the base keying pipeline; the seed frame is reviewed/confirmed in the Selector and saved under `analysis/selection/`; manual Add edits on the seed preview feed the tracked protection mask), **Separate mattes** (never ask/key, always select objects). All keying modes auto-detect the frames containing the screen and compute only that keying range. |
| `quality` | `Rough` / `Standard` / `Best` — artist expectation only; changing it replans automatically (outputs become stale until Run again). The tool chooses the preset per object; no manual tuning controls. |
| `preview matte` | `Combined` / `Object 1 — ball` / … — which cached matte the Group outputs. Updated after selection/bake; live preview shows partial/completed objects during a bake. |
| `Run Rotoist` | resumes or renders the connected plate range into `<cache>/plate`, auto-selects presets (probe for Standard/Best), runs the chosen per-object engine jobs, creates the combined union, writes only requested outputs, refreshes cache Reads. |
| `Cancel` | cancels the running job (partial cached frames are kept and resumed on the next Run). |
| `start fresh` | optional checkbox (default off): ignore cached plate / engine frames and bake from scratch. |
| `Create Reads` | creates/updates/reloads one multi-layer AOV reader Group `Read_<node>_Mattes` (`work/aov/mattes.####.exr`: every available matte as an RGBA layer - keying hint/quality variants or Combined + per-object mattes; default layer shown as RGB=A via Shuffle, all layers available for Nuke Shuffle) + `Rotoist_cache_<node>` backdrop beside the node at root. Repeatable (deleted readers are recreated), works whenever baked mattes exist; clicking connects the reader to the active Viewer. Also refreshed automatically after a successful Run. |
| `status` | live multi-line progress (bar, phase, object, stage, elapsed/ETA) while running; final `done: …`, `error: …` or `cancelled`. |
| `frame range` | `first` / `last` + `from input` (connected plate range) and `in/out` (Viewer timeline in/out). Default on creation: connected input range, else root range. |
| `Progress` tab | embedded monitor (next to **How to use**, replaces the old floating window): bar %, phase, object rows, elapsed/ETA, Cancel, Open cache / Open logs / Open in Viewer; keeps the last done/error/cancelled state. |
| `How to use` tab | short workflow, quality and licence notes. |

Hidden state knobs (invisible): `selection_json`, `plan_json`, `preview_items`, `ready`, `rendering`, `rendering_ref`,
`job_running`, `ref_frame`, `progress_json` (live progress snapshot for scripts/tests). The Group contains the internal
nodes `Plate` (input), `Write_plate`, `Write_ref`, `Engine` (native OFX engine, with `Cancel bake` / `Release models`),
`Read_preview`, `Matte_rgba`, `Switch_ready`, `Output1`.

**Progress tab / live status**: while Rotoist caches the plate, auto-selects presets, bakes objects and combines mattes
the embedded **Progress** tab in the node properties (`Rotoist | Progress | How to use`) shows overall %, phase,
active object + pipeline, engine stage + frame detail, elapsed / ETA and per-object rows (`Plate cache`,
`Auto-select preset` when probing, each object, `Combine mattes`). It has `Open cache`, `Open logs`, `Cancel`; on
success it turns green (**Bake complete**, stays visible) and offers `Open in Viewer`; errors stay red with the log
tail; cancelling shows amber **Cancelled**. When idle it shows Ready or the last result. No floating window is opened
anymore. The node panel shows a compact multi-line progress bar in `status`, and the node graph shows a progress badge
(`▰▰▰▰▱▱▱▱ 62% · obj 1/2`) with a pulsing tile colour (restored to orange when finished). The tab is a hidden
`PyCustom_Knob` (`bake_progress`) polling `progress_json`; opening the node properties refreshes it.

- **Plate caching**: `Run Rotoist` renders the connected plate (any Nuke graph: Read, Grade, Roto, …) for the frame
  range to `<cache>/plate/plate.%06d.exr` (linear half EXR, raw working space — use a scene-linear script) and feeds
  that sequence to the hidden engine. This makes sequence-mode tracking and CorridorKey work for any Nuke input.
- **Group output**: before `Run` (or when outputs are stale) the Group passes the connected plate through;
  after a successful Run it outputs the chosen cached matte (RGB = A = linear matte).
- **Reference frame**: stored per selection. A new selection defaults to the **current Viewer/timeline frame** (clamped
  to the node range); an existing saved selection reopens at its saved `reference_frame` (masks belong to that frame).
  Can be changed in the Selector (changing it clears the selection).
- Changing `cache folder` clears the selection (masks live under the chosen cache). Changing the range invalidates the
  selection when the reference frame falls outside the new range.

### The Selector window

Opened from **Select objects…** (or `Nodes ▸ Rotoist ▸ Select objects...`). It starts the analysis helper (loads SAM 3.1
and the optional classifier; ~2–5 s first time on CUDA), renders the reference frame to
`<cache>/analysis/reference.png`, and shows a modal two-step wizard.

#### Step 1 — Selection (no matte compute yet)

- **Reference frame**: spin box + `Load frame` (renders that frame to the reference PNG; warns if objects exist).
- **Image canvas**: fit-to-window reference image with **zoom / pan** for working on 6K plates: mouse wheel zooms
  around the cursor (up to 16×), middle- or right-drag pans, `F` (or double-click middle) resets fit; the bottom line
  shows zoom %. Overlays:
  - semi-transparent colored object masks (one colour per object id, drawn only over the mask with a brighter rim;
    everything outside the mask stays untouched);
  - yellow candidate overlay for the candidate selected in the candidate list;
  - refinement point markers (green `+` add, red `−` subtract) for the selected object;
  - dashed rubber-band box while dragging.
- **Tools**:
  - `Auto-detect` — runs **automatically when the Selector opens** (and again when you press the button): SAM 3.1
    automatic grid proposals (5×5 grid + centre/third points) on the reference image, cleans masks, dedupes, ranks,
    classifies; fills the **Auto-detected candidates** list, e.g. `[1] minibus · vehicle 67% · area 30%`. Select a
    candidate to preview its mask; `Add selected candidate` or double-click adds it to the object list.
  - `Click` — left-click on the image adds an object segmented at that point (SAM interactive). SAM usually returns
    several mask levels for one click (a part, the head, the whole person): the best one is added and the other levels
    appear in the list as *Other mask levels for this click*. Select one (yellow preview) and press
    `Add selected candidate` to **replace** that object's mask/label in place (same `#`).
  - **Refine points:** with an object row selected in the table, **Shift+click adds** a positive point and
    **Alt+click adds a subtract point** on the image; SAM re-segments using all accumulated points and replaces the
    object's mask/metrics in place (new mask file `refine_NNN.png`). Point markers stay visible while the object is
    selected.
  - `Box` — drag a box on the image; segmented inside the dragged region, with the same alternative mask-level list.
  - `Remove selected` / `Clear all` manage the selected objects.
- **Selected objects table** (up to 16): `#` (colour chip), editable **Label** (double-click), **Type** combo
  (`auto`, `character`, `animal`, `ball`, `vehicle`, `plant`, `food`, `furniture`, `instrument`, `object`), confidence
  `%` with detected-category + ImageNet label tooltip. **Friendly labels**: low-confidence or clothing/prop ImageNet
  classes (e.g. `hoopskirt`, `gown`) display the category (`character`, `object`, …) as the label instead; the raw
  detected label stays in the tooltip. `auto` keeps the detected category; choosing a type overrides it for planning.
- **Show mask overlay** toggle.
- **Chroma-key shots (green/blue screen)**: when the reference frame looks like a green or blue screen, the Selection
  phase asks once: **“Key the screen (CorridorKey)”** (default) or **“Separate mattes (select objects)”**. Partial
  pale/desaturated backdrops are detected too (strict pale blue/green colour thresholds; a bright, moderately
  saturated region touching the frame edge is enough down to ~0.1 % of the frame — e.g. a sky-blue screen seen through a narrow opening or behind the actor in flat/log footage); grey-blue clothing/knit hats and dark saturated blue objects such as vehicles or clothing are not flagged. A compact
  banner (`Chroma key detected: green screen · ~77% of frame`) stays visible with both mode buttons so you can switch
  later. **Keying** keys the whole frame with CorridorKey, forces Combined only (checkbox checked and
  locked), hides/disables the object tools and runs no auto-detect. **Separate mattes** keeps the normal SAM object
  workflow (the chroma banner stays as a reminder; auto-detect runs when you pick this mode). Non-chroma plates show
  no question and no banner. **Manual fallback:** if auto-detection does not flag a screen (washed-out, partial or
  custom setup) a small link **“Blue/green screen? Key the whole frame with CorridorKey…”** below *Which mattes do you
  need?* enters keying mode anyway; the banner then reads *Keying mode: whole frame with CorridorKey (no chroma screen
  auto-detected)* and **Separate mattes (select objects)** switches back to the normal object workflow. Whenever the keying bar is visible it has a **CorridorKey hint** row: **No hint** (plain CorridorKey), **Chroma hint** (automated rough foreground hint from the screen colour, quality 0.60) and **Subject hint** (per-frame rough FULL-FOREGROUND keying hint: character, door, props and everything else that is not blue/green screen; screen-colour reflections on foreground surfaces protected; CorridorKey keys the screen at hint quality 0.60, then its alpha is compared with the per-frame selection: partial-alpha holes (not confident-background gaps) trigger a SAM 3.1-confirmed ViTMatte object matte patch around the hole - no ViTMatte object matte in the base keying pipeline; the Selector shows a preview of the per-frame foreground hint at the chosen frame and **Re-detect foreground hint** recomputes that preview). The hint can be added or switched live after choosing Key the screen; clicking a hint button while in Separate mattes enters keying mode with that hint. Saving a Chroma/Subject hint syncs the node's **chroma keyer** preset to the matching hint mode. You can also pick
  the mode up front with the node's **chroma keyer** selector: **CorridorKey (key screen)** opens the Selector directly in
  keying mode (no question, no auto-detect) and **Run Rotoist** on the node keys the whole frame directly;
  **Separate mattes** skips the question and always runs the object workflow.
- **Which mattes do you need?**: `Combined matte (all selected objects)` and `Separate matte for each object`
  (at least one must stay checked; both can be checked). Default: both.
- `Next: Quality →` enabled when at least one object (or keying mode) and one output type are selected.

#### Step 2 — Quality & automatic plan

- **Quality** combo: **Rough / Standard / Best** (initialised from the node knob).
- **Estimated bake** (read-only): rough estimate from previous bakes (timing history in `<cache>/analysis/timing_history.json`)
  or a calibrated heuristic, updated after each bake.
- **Plan table** (live): per object `Object | Type | Auto-chosen pipeline | Reason | Output files`, plus an
  `auto-probe: N presets` note when Standard/Best will probe candidates automatically, CorridorKey pass count and
  warnings/notes. There are no manual tuning controls.
- `← Back` returns to selection (objects/outputs preserved).
- `Save selection` writes `analysis/selection/selection.json`, copies selected masks to
  `analysis/selection/objNN_<label>.png`, writes `analysis/plan.json`, updates the node summary/preview choices, and
  closes the window (press **Run Rotoist** on the node afterwards).
- `Start Bake` does the same and immediately runs the job.
- Closing the window cancels without changing the node.

Analysis helper notes: the window runs SAM 3.1 on GPU via ONNX Runtime CUDA (PATH prepended with the Nuke CUDA runtime
dir + refenv `torch/lib`); if CUDA cannot initialise it falls back to CPU (status shows `SAM CPU (slow)`; the encoder
takes ~20 s on CPU vs ~0.8 s on CUDA). Before opening the Selector, Rotoist presses the engine’s `Release models`
button (drops in-process ORT sessions and unloads the idle CorridorKey worker) so VRAM does not stack; the helper exits
before baking.

---

## 3. Quality and the automatic planner

The artist only chooses an **expectation**: **Rough / Standard / Best**. There are **no manual fine-tune controls**.
The planner (`nuke\rotoist_plan.py`) uses the object category, mask analysis (cleaned mask complexity =
perimeter²/(4π·area), boundary edge gradient/texture, area, hole/speckle counts, thin-structure score, edge alignment,
soft-edge score, mask size), sequence length, CorridorKey availability and outputs to pick a hidden preset per object.

| Object / condition | Rough | Standard | Best |
|---|---|---|---|
| Ball, vehicle, food, furniture, instrument, generic hard/smooth object | ViTMatte Small, hair off | ViTMatte Small, hair off | ViTMatte Base (if complex) / Small + guided filter r2 when needed + **CorridorKey** temporal (sequence + CK) |
| Character / animal (hair/fur) | ViTMatte Small + hair | ViTMatte Small + hair + guided filter r4 + **CorridorKey** (`ViTMatte → CorridorKey`, hint 0.90) on sequences when CK available | ViTMatte Base + hair + BiRefNet guide + guided filter r4 + CorridorKey |
| Plant / complex thin object (geometry complexity above threshold) | ViTMatte Small + hair | ViTMatte Base + hair + guided filter r4 | ViTMatte Base + hair + guide + guided filter r4 + CorridorKey |
| Green-screen selection | CorridorKey no-hint (combined) | CorridorKey no-hint | CorridorKey no-hint |
| Single frame (no sequence) | in-process only (no CorridorKey) | same | same |
| Unknown category, simple geometry | hard-object path | hard-object path | hard-object path |
| Unknown category, complex geometry | thin/complex path | thin/complex path | thin/complex path |

- **Automatic preset selection & probe (no user settings):**
  - `Rough` = heuristic preset only: no auto-probe, no CorridorKey.
  - `Standard` = production default: heuristic preset + **targeted auto-probe** only for detail-sensitive/ambiguous
    objects (characters/animals, plants, complex geometry, high texture/thin structures). A small curated candidate set
    (2 fast presets, e.g. planner preset vs ViTMatte Base + hair + guided — BiRefNet guide is reserved for Best) is rendered on the reference frame +
    one adjacent frame (clamped to range) and scored automatically: mask agreement, confident-core retention, edge
    alignment against plate edges, cleanliness (little alpha outside the dilated mask), temporal stability. The best
    candidate becomes the object's pipeline. Simple hard objects skip the probe.
  - `Best` = broader automatic probe (up to 4–5 candidates incl. Base/hair/guide/guided variants and temporal smoothing
    when the sequence has ≥4 frames), plus CorridorKey on sequences where beneficial.
  - For `ViTMatte → CorridorKey` candidates the probe tests only the ViTMatte stage (fast); the chosen hint preset then
    goes through CorridorKey once on the full range. Probe output lives under `work/auto_probe` (PNG, cleaned after the
    probe) and is not a final output; the probe step appears in the Progress tab as `Auto-select preset`.
  - **Auto cleanup / post:** if mask analysis finds speckles or enclosed holes, hidden automatic thresholds
    (`Remove_sprinkles`, `Fill_holes`) are applied without exposing controls. The auto-tune decision (method, candidate
    scores, chosen preset, components) is recorded read-only in `plan.json` under each object's `auto_tune`.
  - **Resume:** a same-plan rerun reuses the recorded auto-tune choice (`probe-cached`) and skips probing.
- **CorridorKey availability** = config backend folder contains `corridorkey/runtime.py`, conda python exists, and
  `engine\ck_worker.py` exists. If unavailable, character/Plant Standard falls back to in-process ViTMatte + hair
  (warning in plan); green-screen mode requires CK and Run refuses with a clear error.
- **CorridorKey passes**: one per CK-using object (worker reload ~13 s only once per Nuke session; green-screen after a
  CK character job reused the loaded worker in ~3 s for 2 frames).
- **Combined vs Separate**:
  - every selected object is tracked and refined with its own pipeline;
  - `Separate` only → engine writes directly to `out/objects/objNN_<label>/objNN_<label>.####.exr`; no combined file;
  - `Combined` only → engine writes per-object mattes under `work/objects/...`, then
    `rotoist_cli combine-mattes` writes `out/combined/combined.####.exr` as the pixel-wise max union;
  - `Both` → engine writes `out/objects/...` and the combined union is created from the same per-object files;
  - combined is always the union of the **final per-object mattes** (not raw SAM masks), so mixed refiners work.
- Changing `quality` on the node re-runs the planner and updates `analysis/plan.json`/`plan_json`; `ready` resets to 0
  (outputs are stale) until you press **Run Rotoist**.
- The plan is transparent and read-only: check the plan table for the chosen preset, reason and probe candidate count;
  if the automatic Type is wrong, go Back and change the object’s **Type** (e.g. force `character` or `object`).
- Legacy quality labels `Draft`/`Hero` (old scripts/API) are normalized to `Rough`/`Best`; internal plan keys remain
  `draft`/`standard`/`hero`.

---

## 4. Cache folder and outputs

Only the cache folder is needed; Rotoist creates:

```
<cache>/
  rotoist_info.json                       node, script, first/last, reference frame, selection, plan, last status
  plate/plate.000000.exr ...              cached plate range rendered by the internal Write_plate
  analysis/
    reference.png                         selector reference PNG (sRGB)
    auto/cand_XX.png, seg_NNN.png         helper candidate / segmentation masks (binary PNG)
    selection/selection.json              confirmed objects + outputs + green-screen + reference frame
    selection/objNN_<label>.png           full-res binary mask per object (engine Mask file prompt)
    plan.json                             last plan (objects, pipelines, reasons, auto_tune scores, timing estimate, outputs)
    timing_history.json                   per-object bake timings used for plan estimates
  run_state.json                          resume fingerprint + cached auto-tune choices
  work/
    engine_cache/jobs/<hash16>/           hidden engine job cache (masks/alpha EXRs, CK staging, manifest/logs)
    objects/objNN_<label>/...             per-object final mattes when only Combined was requested
    aov/mattes.####.exr + layers.json      multi-layer AOV bundle built by Create Reads (Shuffle layers)
  out/
    combined/combined.####.exr            object workflows: only if Combined requested
    objects/objNN_<label>/objNN_<label>.####.exr    object workflows: only if Separate requested
    keying/<hint>_<quality>/<hint>_<quality>.####.exr  keying: preserved per hint + quality variant
  logs/
    rotoist_simple.log                    status/phase log written by the node
    combine.log                           rotoist_cli combine-mattes stdout/stderr
    analysis_stderr.log                   analysis helper stderr (ONNX Runtime messages)
```

- **Frame numbers** follow the source plate range; **EXR matte** = single-channel `A`, half float, ZIP, linear alpha
  clamped 0..1. (Formats/depth/cutout knobs of the hidden engine are not exposed in the simple node; use the engine/Cli
  formats documented in `docs\FORMATS.md` if you work with the engine directly.)
- **Only requested outputs are created**; `both`/`separate`/`combined` layouts are verified by M5 tests.
- **Re-running / resume**: a Run with the same selection, quality, range and inputs **resumes** — plate cache and
  engine per-frame caches are reused, completed outputs are kept, cached frames are skipped (the monitor/status shows
  resuming). `Cancel` and errors keep partial progress for the next Run. If the plan/inputs changed, `work/` and `out/`
  are cleared and rebuilt (the plate cache is kept when inputs/range are unchanged). `start fresh` forces a clean bake
  (plate/work/out removed). `analysis/` (selection/masks) is always kept.
- **Live preview during bake:** the node preview points at the active object's matte as frames are exported and at
  each completed object; after finalize it switches to the final chosen **preview matte** (Combined if present).
- **Shared cache**: if another Rotoist node points at the same cache folder, the node asks (GUI) to use
  `<cache>/<node name>` instead; headless runs switch automatically to that subfolder.
- **Preview matte** changes rewire the internal `Read_preview` (`first/last/frame_mode=start at`, pattern
  `<cache>/out/...#####.exr`) and the Group output switches from plate (not ready) to the chosen matte.
- **Create Reads (AOV bundle reader)** creates/updates at the node's parent level (root for top-level nodes), beside the node:
  - `Read_<node>_Mattes` - one **display-ready AOV reader Group** backed by `work/aov/mattes.####.exr` (built by `rotoist_cli pack-aov`). Each available matte is an RGBA layer: keying variants are `key_<hint>_<quality>` (`key_no_hint_best`, `key_chroma_hint_best`, `key_subject_hint_best`, ...), object workflows are `combined` plus `objNN_<label>`. `work/aov/layers.json` records labels/hints/quality/source/span/default layer.
  - `Rotoist_cache_<node>` backdrop labelled with the cache/bundle paths and layer labels.
  - Inside the Group: `Read_matte` (multi-layer bundle Read, frame mapping, out-of-range black) → `Matte_rgba` **Shuffle** (maps the default/current layer to RGBA so the Group output is display-ready RGB+A) → `Output1`. All AOV layers pass through the Group output: add a Nuke **Shuffle** node downstream, set `in` to the layer (e.g. `key_chroma_hint_best`), `out` to `rgba`, and extract any matte - or pick the layer directly in the Viewer layer dropdown.
  - Keying hint/quality variants are preserved on disk (`out/keying/<hint>_<quality>/<hint>_<quality>.####.exr`); only the current variant is refreshed. Both chroma-hint and subject-hint variants are CorridorKey keying results: chroma hint derives its rough foreground hint from the screen colour, while subject hint uses a reviewed rough full-foreground mask (all non-screen foreground incl. character/door/props, reflections protected) at hint quality 0.60; the layer names/labels make the hint source explicit.
  - Every call is stateless: rescans the current plan and files on disk (works even when `ready`/`preview_items` were cleared, healing them), rebuilds the AOV bundle only when layers or source files changed, creates missing reader/backdrop (delete and press Create Reads -> they come back), updates/reloads existing reader, removes stale/old-style readers, and cleans old helper nodes that earlier versions placed inside the Rotoist Group. Clicking connects the reader to the active Viewer input A; automatic post-Run refresh is silent. Reader/preview frame range uses the **baked span** (e.g. detected keying span `6-43` of a 1-84 node range). Missing first/last frames are reported and skipped.

---

## 5. Models, analysis helper and classifier

`models\manifest.json` (tracked in git) records path, size, SHA-256, source and licence note for **17 runtime files**
(5 sets: `sam31` 7, `sam3` 4 optional legacy, `vitmatte` 2, `birefnet` 2, `classifier` 2). `install.cmd` installs
`sam31` + the exported sets (ViTMatte, BiRefNet guide, classifier) and skips the optional legacy `sam3` set unless
`/Full` is used.

```powershell
tools\refenv\Scripts\python.exe tools\fetch_models.py --verify --files required --quick   # 11 required runtime files (presence+size)
tools\refenv\Scripts\python.exe tools\fetch_models.py --verify --files all                # full SHA-256 audit (13 files; excludes optional sam3)
tools\refenv\Scripts\python.exe tools\fetch_models.py --download --set sam31              # fetch/repair hosted SAM 3.1 from Hugging Face
tools\refenv\Scripts\python.exe tools\fetch_models.py --download --set sam3               # optional legacy SAM 3 text set (~1.7 GB)
tools\refenv\Scripts\python.exe tools\fetch_models.py --help
```

- Hosted sets: `sam31` (`promc/sam3.1-onnx`: encoder-fp16-1008, interactive-1008, encoder-fp16-504-tracking,
  tracking-seed, tracking-step, tracking-step-fixed, weights/backbone-fp16.bin) and optional `sam3`
  (`wkentaro/sam3-onnx-models-v0.7.0`: image/language/decoder + BPE vocab; legacy text-prompt path, processed only with
  `--set sam3`).
- Exported sets (installed from the release asset `Rotoist-<version>-models-exported.zip`, or built locally with the
  full `tools\requirements.txt` env; reported as `NEEDS_EXPORT` by `fetch_models.py` if missing):
  - `tools\export_vitmatte_onnx.py` -> `models\vitmatte\vitmatte-small.onnx`, `vitmatte-base.onnx`
  - `tools\export_birefnet_onnx.py` -> `models\birefnet\birefnet_hr_matting_1024.onnx` + `.onnx.data`
  - `tools\export_classifier_onnx.py` -> `models\classifier\mobilenet_v3_small.onnx` (9.7 MB) +
    `imagenet_labels.json` (ImageNet-1K labels, from `torchvision MobileNet_V3_Small_Weights.DEFAULT`).
- **Classifier** (included in the exported package for friendly labels): if `models\classifier\mobilenet_v3_small.onnx`
  / labels are missing, the helper reports `classifier=False`; candidates/segments get `label=object`,
  `category=object`, confidence 0, and the planner relies on geometry metrics + green-screen detection. Click/Box/
  Auto-detect still work.
- **Analysis helper** (`engine\rotoist_analysis.py`) runs in `tools\refenv\Scripts\python.exe` (numpy/Pillow/
  onnxruntime-gpu). It is a persistent JSON-lines server while the Selector is open: `init` loads the reference image
  and runs the SAM encoder once; `propose` grid-prompts SAM interactive, cleans masks (significant components >=15%
  of largest + interior hole fill), computes metrics and classifier label per candidate; `segment` does point/box/
  labelled multi-point masks (add/subtract refinement); `shutdown` exits. It prefers CUDA EP (`CUDAExecutionProvider`
  with CPU fallback). Measured on RTX 4070 Ti SUPER: ~1.4-1.6 s session load + ~0.8 s encoder at 2K, ~0.1 s per
  prompt, ~1.3-2.2 s for 5x5 proposals incl. classifier.
- **Metrics** (per cleaned mask, median-5 smoothed at <=768 working scale): area fraction, bbox, complexity
  `perimeter^2/(4*pi*area)` (disk ~1.1-1.6, clean SAM ellipse ~2.8, bus silhouette ~6-8, thin/irregular higher),
  border touch fraction, mean gradient and texture in a 2-px boundary band. **Green screen** = >=55% of border pixels
  strongly green/blue-dominant; reports key + fraction + median border RGB.
- Model licences: see `docs\LICENSES.md` and `THIRD_PARTY_NOTICES.md` (SAM License for SAM 3.1/optional SAM 3;
  ViTMatte code MIT + Apache-2.0 weights declared on HF; BiRefNet MIT; classifier torchvision BSD-3, ImageNet-1K
  trained; CorridorKey external, not redistributed). Licence copies: `licenses\models\`, `models\Licenses\`.

---

## 6. CLI (`rotoist_cli.exe`)

Located at `build\core\bin\Release\rotoist_cli.exe` (DLLs staged beside it). For CUDA runs outside Nuke set:

```powershell
$env:PATH = "C:\Program Files\Nuke17.1v2;$env:PATH"   # CUDA 12 runtime DLLs reused from Nuke 17.1
```

| Command | Notes |
|---|---|
| `doctor [--models-dir D]` | OIIO version + formats, ORT version/providers, 15 required model files, plus optional classifier lines (`[ok]`/`[opt]`) |
| `formats` | OIIO input/output format lists |
| `format-test [--dir D]` | write/read test mattes in 12 formats |
| **`combine-mattes --output <pattern> [--first N --last N] [--bits 16\|32] [--channel A\|Y] <dir\|pattern> ...`** | pixel-wise **max union** of matte sequences (first channel via `readGrayRaw` → `writeMatte`); all inputs must have the same frame list/size; missing frame exits non-zero. Used by the simple node for Combined output. |
| `tokenize "text" ...` | debug CLIP-BPE tokens (context 32) |
| `ocio list [--config F]` / `ocio convert ...` | OCIO spaces and conversion (engine I/O) |
| `run --input ... --output ...` | legacy headless engine run (SAM + ViTMatte/None + post + export; supports `--text`, `--box` pixel coords, `--point`, `--mask-prompt`, `--ref-frame`, `--no-track`, `--refiner none|vitmatte`, `--vitmatte-model small|base`, `--trimap-erode`, `--trimap-dilate`, `--vitmatte-pad`, `--hair-pass`, `--guide`, post flags, `--models-dir`, `--device`, `--threads`, `--input-colorspace`, `--layer`, `--ocio-space/--ocio-config`, `--dump-masks`, `--exr-bits`) |

The CLI is mainly for engine tests, OCIO/format tools, combining mattes and headless pipelines; the simple Nuke node
is the primary workflow.

---

## 7. Performance & VRAM notes (RTX 4070 Ti SUPER 16 GB, Nuke 17.1)

| Case | Observed |
|---|---|
| Selector backend (helper start incl. SAM CUDA + classifier, reference render, box segment, save) | ~4.4–4.7 s; helper load ~1.5 s, encoder ~0.8 s, box mask ~0.1 s |
| Rough one ball object, 2K 2 frames, cold engine (SAM 3.1 load + track + ViTMatte + export + combine) | ~7.2 s |
| Rough two objects (dual fixture), 2 frames, both outputs, sessions warm | ~2.9–3.0 s |
| Standard character (ViTMatte + hair + guided → CorridorKey), 2K 2 frames, CK worker first load | ~20–21 s |
| Green-screen CorridorKey no-hint, 2K 2 frames, worker already loaded | ~2.7–3.2 s |
| CK worker model load | ~13 s once per Nuke session; persistent worker, `Unload CorridorKey` / menu / engine `Release models` / NVML VRAM policy |

- The analysis helper uses GPU only while the Selector is open; opening the Selector releases engine ORT sessions and
  unloads the idle CK worker; the helper exits before baking.
- Engine VRAM policy is unchanged from M3/M4 (releases ORT sessions before CK; NVML unloads idle CK worker if free VRAM
  < ORT need + 2.5 GB; suite peak ~12–13 GB). The helper’s CUDA context (~1–2 GB) is gone before the engine loads.
- Nuke headless/GUI test runs can leave idle `Nuke17.1.exe --disablesessiontracking` helper processes; test harnesses
  clean them up. This is not a product process.

---

## 8. Troubleshooting

| Symptom | Check |
|---|---|
| `Nodes ▸ Rotoist ▸ Rotoist` missing | Re-run `install_rotoist.ps1`, restart Nuke; check `~/.nuke/init.py` marked line and user `OFX_PLUGIN_PATH`; run `About Rotoist...`. |
| “Set a cache folder first” | Click the folder icon / type a path in cache folder. Run/Select objects do not start without it. |
| “Analysis helper failed to start” / selector error | Ensure `tools\refenv\Scripts\python.exe` and `engine\rotoist_analysis.py` exist (program root), and SAM 3.1 models exist (`fetch_models.py --verify --files required`). Check `<cache>/logs/analysis_stderr.log`. |
| Selector status shows `SAM CPU (slow)` | CUDA EP could not initialise in the helper; very slow (~20 s encoder). Check GPU free VRAM / driver; close other GPU apps; restart Nuke. |
| Auto-detect finds nothing | Try Click/Box; some flat/synthetic plates give weak SAM point proposals. On real images proposals list up to ~8–10 candidates. Check `<cache>/logs/analysis_stderr.log`. |
| Classifier labels look odd / low confidence | Low-confidence (<25%) labels fall back to generic `object`; geometry metrics then drive the plan. Change the object **Type** in the selector if needed. |
| CorridorKey backend not available | `Nodes ▸ Rotoist ▸ Set CorridorKey backend...`; ensure CK conda python + `corridorkey/runtime.py`; green-screen requires CK; Rough always works in-process. |
| Run errors “Selected mask file missing” | Re-open **Select objects…** (cache/selection masks were removed or cache folder changed). |
| Shared cache / overwriting outputs | Use one cache folder per node; the node offers `<cache>/<node name>` subfolder when another Rotoist node shares it. |
| Node output shows plate after changing quality | `ready` resets when selection/quality/range/cache change; press **Run Rotoist** to recompute and cache outputs. |
| `Nuke crashed at startup` | Fixed in M5: the loader must not call `remove()` on Nuke OFX menu items; it now replaces the `Rotoist` command with `addCommand` only. Ensure installed `~/.nuke\Rotoist\menu.py` matches `nuke\menu.py` (re-run installer). |
| Cache growing | Delete the cache folder (or old `<cache>` folders); work/out are recreated by Run. `Create Reads` files are tiny. |

Logs: `<cache>/logs/rotoist_simple.log`, `combine.log`, `analysis_stderr.log`; engine job logs/manifests under
`<cache>/work/engine_cache/jobs/<hash>/`; program session logs under `<root>/cache/Rotoist/logs/`.

---

## 9. Limitations (v1.3.0)

- **No manual fine-tune controls** on the simple node: trimap, hair/guide, post, OCIO/per-layer colour, format/
  bit depth, cutout/despill, CK window/low-VRAM/internal-resolution settings live in the hidden engine (previously the
  complex node; retired from the menu). An Advanced mode can expose them later.
- **Auto identification** uses a small ImageNet classifier (coarse categories, confidence, low-confidence fallback) and
  a heuristic planner. The artist can override the type; the plan is shown before computing. Green-screen detection is
  border-colour heuristic (clean green/blue backgrounds).
- **Combined/separate**: one Group output (preview dropdown); separate mattes are files and external Reads, not
  multiple OFX output clips. Jobs run sequentially; each CK-using object runs its own CK pass.
- **Selector window** is Rotoist’s own PySide6 dialog (click/box/auto-detect inside it); direct Nuke Viewer overlay
  picking is not implemented yet. Headless Nuke cannot show the dialog — use the backend/CLI or GUI.
- **Plate caching** renders the full connected range to `<cache>/plate` on every Run; no resume across full reruns of
  the same selection (engine job cache is cleaned per Run). Working space assumed scene-linear.
- **Deferred engine/backlog** (documented in `BUILD_PLAN.md` §17): clip-mode style engine features, correction keys,
  crop mode, optical-flow stabilization, Read-node trace, whole+parts mattes, PixelMatte Ultra (parked), MEMatte,
  watchlist adapters (MatAnyone-E/VideoMaMa++/LTX-2.5 Alpha-Gen); final Rotoist licence/trademark clearance.

---

## 10. Licences

Rotoist's own code is Apache-2.0 (`LICENSE`, `NOTICE`). Model weights keep their own licences (SAM License for
SAM 3.1 / optional SAM 3; ViTMatte code MIT + Apache-2.0 weights declared on HF; BiRefNet MIT; classifier torchvision
BSD-3 with ImageNet-1K training provenance); copies are in `licenses\models\` and `models\Licenses\`. CorridorKey 2.0
is an external tool by Corridor Digital LLC, not included or redistributed with Rotoist; `install.cmd` downloads it
from upstream only after you accept the Corridor Key Licence 2.0 (commercial project use allowed; no repackaging/resale/
paid access; derivatives free + same licence; commercial software integration needs a written agreement; entities over
US$20M revenue need paid seats). The CorridorKey 2.0 Nuke plugin was consulted for cache-folder/Group UX patterns only
- no code copied. Full details: `docs\LICENSES.md`, `THIRD_PARTY_NOTICES.md`, `docs\INSPIRATION.md`, `licenses\`.

---

## Polish pass (auto-tune, Progress tab, chroma prompt, Create Reads)

- **Quality expectations:** Rough / Standard / Best. Old Draft/Hero names are accepted as aliases. No manual fine-tune settings exist.
- **Auto-detect on open:** the Selector runs SAM proposals automatically when opened (unless a chroma-key shot is detected or keying mode is restored); confirm or add objects; the Auto-detect button refreshes.
- **Progress tab:** embedded in the node properties (`Rotoist | Progress | How to use`), replacing the floating Bake Monitor window: live overall %, phase, object rows, engine stage/frame, elapsed/ETA, Cancel, Open cache, Open logs, Open in Viewer (done). Done/error/cancelled states stay visible; errors show the log tail.
- **Chroma-key question:** on a detected green/blue screen the Selection phase asks **Key the screen (CorridorKey)** vs **Separate mattes (select objects)**; the banner keeps the mode switchable, its **CorridorKey hint** row (**No hint** / **Chroma hint** / **Subject hint**) adds or switches a hint live in the Selector, and the node summary shows `green-screen key (green) · Combined` for keying. When detection misses a screen, the small **Blue/green screen? Key the whole frame with CorridorKey…** link forces keying mode manually (summary `green-screen key (blue/green) · Combined`). **Manual chroma keyer selector:** the node's **chroma keyer** knob can be set to **CorridorKey (key screen)** — the keying selection/plan is built immediately at the current Viewer frame, **Run Rotoist** keys the whole frame directly (no Selector needed) and **Select objects…** opens in keying mode; **Separate mattes** disables keying (clears a keying selection, skips the question, always selects objects); **Auto (detect)** is the default behaviour.
- **Viewer-frame start:** a new selection opens on the current Viewer/timeline frame (clamped to the range); an existing valid saved selection reopens at its saved reference frame without asking the chroma question again.
- **Selector navigation:** mouse-wheel zoom around cursor (1??16?), middle/right-drag pan, `F` fit; Shift+click adds a refinement point, Alt+click subtracts one for the object selected in the table (accumulated SAM prompt, mask replaced in place, markers shown).
- **Friendly labels:** clothing/prop or low-confidence ImageNet results display the category label (`character`, `object`, ?); detected ImageNet label stays in the tooltip; artist edits still win.
- **Auto-probe:** Standard probes detail-sensitive objects on 1?2 frames; Best probes a broader candidate set; Rough never probes and never uses CorridorKey. Candidate scores, chosen preset and components are stored in `plan.json` (`auto_tune`).
- **Old floating Bake Monitor:** removed; use the embedded **Progress** tab instead (same rows/buttons; done state stays visible until the next run).
- **Node panel/graph:** multi-line progress bar in `status`; graph label `??? 62% ? obj 1/2` and pulsing tile colour while running; restored to orange when done.
- **Resume:** same selection/quality/range/inputs reuses plate + engine per-frame caches and completed outputs; Cancel/errors keep progress; `start fresh` forces clean bake; changed plan clears work/out but keeps plate cache when inputs/range unchanged.
- **Live preview:** during a bake the node preview switches to the active object's partial/completed matte; final preview choices are restored at the end.
- **Estimates:** plan table shows an estimated bake time from `analysis/timing_history.json` (or a heuristic) and updates after each bake.
- **Keying-range readers:** for automatic keying range, the reader group and preview Read frame range are updated to the detected keying span (not the full node range with black/missing frames).
- **Create Reads (AOV bundle):** one root-level reader Group Read_<node>_Mattes (work/aov/mattes.####.exr; Read_matte -> default-layer Shuffle Matte_rgba RGB=A -> Output1; all RGBA layers pass through for downstream Nuke Shuffle) + backdrop; stateless/rebuildable, rescans disk, cleans legacy nodes inside the Group and old-style readers; button connects the reader to the Viewer.

---

## v1.2.0 — CorridorKey automated hints & automatic keying range

- **Selector choices:** the node's `chroma keyer` selector now offers **Auto (detect)**, **CorridorKey (key screen)**, **CorridorKey + chroma hint**, **CorridorKey + subject hint**, **Separate mattes**. The Selector's keying bar also exposes **No hint** / **Chroma hint** / **Subject hint** buttons, so a hint can be chosen right after **Key the screen (CorridorKey)** (no trip back to the node panel; saving a hint syncs the node selector). Existing labels are kept unchanged so older nodes migrate by label.
- **Chroma hint (`CorridorKey + chroma hint`):** the native engine (`Prompt = Auto chroma hint (CK)`, `Refiner_mode = CorridorKey`) computes a rough foreground hint matte per frame from the staged plate — 1 = keep/foreground, 0 = blue/green screen — using the same colour rules as the detector (hue bands 62–178° green / 172–268° blue; general adaptive saturation floor for large screens, or the strict pale-backdrop profile (sat ≥ 0.14, excess ≥ 0.04, val ≥ 0.35) for pale partial backdrops so a grey-blue knit hat stays foreground; coherent components touching the frame border or ≥ 5–8 % of the frame, soft 3×3 edge, bilinear upsample). Hint frames are staged as `ck/hint/hint.%06d.exr`, `hint_quality = 0.60`, `carry_hint = false` (per-frame hints are authoritative); manifest `corridorkey.hint_from = "auto-chroma"`, `hint_frames = true`. Frames without a detected screen get an all-foreground hint.
- **Subject hint (`CorridorKey + subject hint`):** on Run Rotoist (or when the Selector opens in this mode) the analysis helper runs SAM 3.1 auto-detect on the reference frame, picks the best foreground candidate (character/animal preference, confidence, size, centrality) and saves its mask as `analysis/selection/hint_subject.png` (cached; reruns skip detection). Plan: **Rough** → `Prompt = Mask file` + `Refiner_mode = CorridorKey` (SAM-tracked mask hint, hint quality 0.75); **Standard / Best** → `VitMatte → CorridorKey` (ViTMatte hint frames, hint quality 0.90; Best uses ViTMatte Base + guide). In Selector the hint subject is shown as *Auto hint subject: label (category, NN %)* with **Try next hint candidate** to cycle through the auto-detected candidates. No reliable candidate → automatic fallback to the chroma hint (with a status note).
- **Automatic keying range (compute optimization):** all chroma keying selections auto-detect which frames actually contain the screen:
  1. **Coarse probe** (ranges > 12 frames): up to 9 evenly spaced downscaled probe frames (internal `Reformat_probe` → `Write_probe`, 960 px PNG, stored in `analysis/range_probe/`), detected with the Python chroma detector in one refenv-python call; all/none detected → full range.
  2. **Plate cache window:** the plate is cached only for the candidate window (probe span ± one sample step).
  3. **Exact scan:** `rotoist_cli scan-chroma --sequence <cache>/plate/plate.%06d.exr --first --last` reads the cached EXRs (C++ chroma detector matching `engine/rotoist_analysis.py`) and returns per-frame detection + the exact keying span (contiguous detected frames, gaps ≤ 2 bridged; optional `--hint-out <pattern>` writes the auto-chroma foreground hint frames for inspection). The cached range stores `detector_version`, so an older cached span is ignored and recomputed after detector updates.
  4. **Apply:** engine `First/Last`, SAM tracking, ViTMatte, CorridorKey, combine and output checks all use the keying span; outputs exist only for the span (`out/keying/<hint>_<quality>/<hint>_<quality>.####.exr` in that range; each hint/quality variant is preserved). The result is cached in `analysis/keying_range.json` and `run_state.json` (`keying`), reused by same-plan reruns, and reported in status (`auto keying range A–B (N of M frames; blue/green screen detected; K frames skipped)`) and `plan_json.keying_range`. No screen found → full node range is keyed with a warning; if the reference frame is outside the span it is clamped to the span start.
- **Version 1.2.0:** native `Rotoist.ofx` and `rotoist_cli.exe` rebuilt (new `Prompt` value `Auto chroma hint (CK)`, shared chroma module, `scan-chroma` command); Python loader modules, installer, config and example updated; manifest/planner version bump so stale engine caches are not reused.
- **Verification:** `test_progress.py` CH1–CH7 (general + pale-backdrop profiles; CH7 native `scan-chroma` parity + hint mask keeps a grey-blue hat foreground), `nuke_polish_tests.py` CK1–CK10 (5-choice selector, chroma hint run + auto range 2–3, 14-frame probe window 3–8 → span 4–7, subject hint Standard/Rough plans + run, pale-blue sliver range + stale-cache invalidation), `nuke_gui_chroma_frame_test.py` CF1–CF26 (hint modes UI/plan/subject auto-detect), real `SHOT_A` scan → keying range 6–43 of 1–84 (detected frames 6–43; separate residual run 49–51 ignored as smaller span).
## Update an existing install (`Rotoist-Update.cmd`)

`Rotoist-Update.cmd` (in the install folder, or download/copy it anywhere) checks GitHub and updates an existing standalone install in place:

- Runs `Rotoist-Update.cmd` (double-click) or `Rotoist-Update.cmd -Check` to only report what would change.
- Compares the installed markers (`cache\setup\markers\repo.commit`, `bundle.sha256`, `models.sha256`) with the latest `main` commit and the latest GitHub release `checksums.txt`.
- Updates only what changed:
  - source/scripts/docs from the GitHub main archive (incremental files; preserves `models`, `cache`, `third_party`, `tools\refenv`),
  - engine bundle (`Rotoist-*.ofx-bundle.zip`, SHA-256 verified) only when its checksum changed,
  - helper Python packages only when `tools\requirements-runtime.txt` changed,
  - models only when `models\manifest.json` changed or files are missing (existing model installs only; never downloads CorridorKey).
- Refreshes the Nuke loader/config (`scripts\install_rotoist.ps1`), runs `rotoist_cli doctor`, and writes an update log at `cache\setup\update.log`.
- Refuses to run while Nuke is open (close Nuke first). Interactive runs ask `Update now? [Y/n]`; pass `-Yes` for scripts, `-NoPause` to skip the final prompt, `-Dir <folder>` for a custom install location. A checksum/download/doctor failure rolls back the source snapshot and previous engine bundle.
- Note: dev git checkouts (`.git` present) are not overwritten by the updater; use `git pull`/`scripts\build.ps1` there.

### v1.3.0 changes (subject hint, keying variants, AOV, tutorial)

- **Bake completion Nuke dialog fixed:** post-bake preview/reader refresh is deferred out of the progress timer callback and Read `reload` is queued, avoiding Nuke's modal `I'm already executing something else` after completion when the Viewer shows the Rotoist node.
- **Keying matte variants:** keying output paths include hint + quality (`out/keying/<hint>_<quality>/...`); trying chroma hint / subject hint / other quality writes a separate preserved variant instead of replacing the earlier matte. Same hint+quality reruns update only that variant.
- **Create Reads AOV bundle reader:** one `Read_<node>_Mattes` reader carries every available matte as an RGBA AOV layer in `work/aov/mattes.####.exr`; default/current matte is RGB=A, all layers accessible via Shuffle. `rotoist_cli pack-aov` builds the bundle.
- **Subject hint = per-frame rough full-foreground keying guide:** `CorridorKey + subject hint` uses `Prompt = Foreground hint (CK)` + `Refiner_mode = CorridorKey`, `hint_quality = 0.60`, `carry_hint = false` (same hint quality as chroma hint, so foreground edges stay sharp; no ViTMatte object matte, no full-foreground SAM tracking). Per frame the engine starts from the chroma foreground hint and unions a SAM-tracked reflection-protection mask (object-verified on the seed frame with `grid=6, max=16` proposals; main backdrop never protected; real screen gaps stay background) so blue/green reflections on a door/set stay foreground. After CorridorKey, **CK hole patch** compares raw CK alpha with the per-frame selection foreground hint and detects large alpha-deficit holes deep inside the hint interior (eroded hint > 0.5; `hint - alpha > 0.05`; `alpha < 0.98`; area ≥ 0.15% frame) that are mostly partial-alpha (`0.35 ≤ alpha < 0.98`, ≥ 50% of the component). Confident-background gaps (e.g. the f20 real screen gap with alpha ~0.16) are rejected before any model call. For each accepted hole the engine prompts SAM 3.1 with the hole bbox to confirm the object (coverage ≥ 50%), generates a ViTMatte object matte using the failing selection hole as the mask prompt, requires the object matte to cover ≥ 50% of the hole, and unions it into alpha through a dilated + feathered gate around the hole (interior alpha goes to the object matte, typically 1.0). The CK worker is unloaded while the patch models run (only when holes exist), patch results are written to the raw frame alpha before post/export, and the job hash marker `fg_hint_ck_hole_patch=1` invalidates older caches. Manual **Click/Box/Shift Add** edits on the seed preview are unioned into the tracked protection mask; legacy v1 foreground seeds are invalidated and rebuilt.
- **Subject-hint seed review:** suggested seed frames + any-frame **Analyze frame**, mask overlay preview, **Re-detect foreground hint**, and confirmation before bake; the seed frame (`hint_object.frame`) is stored separately from the reference frame and reused on reruns. Unconfirmed seeds open the Selector in GUI; headless runs auto-detect. Completed plate/hint frames are checkpointed and reused after Cancel/restart.
- **Picture tutorial + release notes:** see [`TUTORIAL.md`](TUTORIAL.md) for the visual walkthrough (random-shape demo screenshots, no project footage) and [`RELEASE_NOTES_v1.3.0.md`](RELEASE_NOTES_v1.3.0.md).
- **Updater:** `Rotoist-Update.cmd` + `scripts\bootstrap_rotoist.ps1 -Update / -Check`; bootstrap incremental fixes (requirements changes trigger `pip install`, engine bundle marker uses SHA-256 instead of version string).
