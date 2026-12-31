# Rotoist 1.3.0

**Rotoist** is a native OpenFX matte tool for Foundry Nuke 17.1 (Windows) with a deliberately simple, cache-folder-first
workflow:

> **Connect a plate → set a Cache folder → Select objects… → Quality expectation (Rough / Standard / Best) → Run Rotoist.**

Rotoist opens its own **Selector window**, auto-detects candidate objects on open (or lets you click/box/refine them),
labels them, and lets you choose the mattes you need — **one Combined matte**, **Separate matte per object**, or
**both**. You only pick a **quality expectation**; Rotoist automatically chooses the best preset per object, probes
candidate presets on a few frames when useful (Standard/Best), runs the chosen refiners (ViTMatte, hair pass, BiRefNet
guide, guided filter, CorridorKey temporal refinement on sequences, green-screen keying) and writes only the requested
mattes into the cache folder. There are **no manual tuning controls** — only the expectation.

While baking, a **Progress tab** in the Rotoist node properties (next to **How to use**) shows live progress, per-object state, elapsed/ETA, log tail and Cancel; an interrupted bake
**resumes** from cached frames (optional `start fresh` ignores caches). The node previews the matte and **Create Reads**
builds display-ready matte reader nodes beside it at the root graph — every click creates/updates/reloads them
(repeatable even after deleting them).

The old 60-knob native OFX node is retired from the Nodes menu — the native plugin now runs **inside** the simple Group
node as the hidden compute engine (SAM 3.1, SAM 3 text, ViTMatte, BiRefNet, CorridorKey, post, OCIO, cache).

- Program root: `C:\Rotoist`
- Version: **1.3.0** · plan `BUILD_PLAN.md` v1.6.0 · M0–M5 complete
- Bundle: `dist\ofx\Rotoist.ofx.bundle` (`Rotoist.ofx` + runtime DLLs + `Contents\Resources\Licenses`)

## What you see (simple node)

| Control | Purpose |
|---|---|
| **cache folder** + `open` | **required** — everything is created under it (`plate/`, `analysis/`, `work/`, `out/`, `logs/`); no output pattern/format knobs |
| **Select objects…** | opens the Rotoist Selector window; shows a summary like `2 objects · ball, character · Combined + Separate` or `green-screen key (blue/green) · Combined` |
| **chroma keyer** | manual selector (5 choices): **Auto (detect)** asks when a green/blue screen is detected; **CorridorKey (key screen)** keys the whole frame with CorridorKey without hints (Combined only); **CorridorKey + chroma hint** guides CorridorKey with an automated rough foreground hint computed per frame from the detected screen colour (hint quality 0.60); **CorridorKey + subject hint** guides CorridorKey with a per-frame rough **full-foreground** keying hint (character, door, props, set; screen removed; object-verified blue/green reflections on foreground surfaces protected by a SAM-tracked mask; hint quality 0.60 + CK hole patch: compares CK alpha with the selection, confirms holes with SAM 3.1 and patches with a ViTMatte object matte; no ViTMatte object matte in the base keying pipeline; manual Add edits on the seed preview feed the tracked protection mask); **Separate mattes** never asks/keys and always selects objects. Keying modes build the keying selection/plan at the current Viewer frame immediately; **Run Rotoist** keys directly (subject hint opens the Selector to review/confirm the seed frame and caches `analysis/selection/hint_subject.png`; headless runs auto-detect; chroma hint frames are computed by the engine) and **Select objects…** opens already in keying mode. The Selector keying bar also shows a **CorridorKey hint** row (**No hint** / **Chroma hint** / **Subject hint**), so a hint can be added or switched live after choosing **Key the screen (CorridorKey)** (saving a Chroma/Subject hint there also syncs the node's **chroma keyer** preset). All keying modes auto-detect the frames containing the screen (coarse probe with the internal downscaled probe writer → plate cache for the candidate window → fast `rotoist_cli scan-chroma` over the cached plate EXRs) and compute/key only that keying range (e.g. a 38-frame blue-backdrop segment inside an 84-frame shot). Each hint + quality combination writes its own preserved keying variant (`out/keying/<hint>_<quality>/<hint>_<quality>.####.exr`); trying another hint or quality never replaces an earlier keying matte. |
| **quality** | `Rough` / `Standard` / `Best` — artist expectation only; the tool auto-selects the preset per object (no manual tuning controls) |
| **preview matte** | `Combined` / `Object 1 — ball` / … — which cached matte the node outputs to Viewer/Write |
| **Run Rotoist** / **Cancel** | caches/resumes the connected plate range, auto-selects presets, runs per-object jobs, unions combined output; live **Progress** tab + node badge/panel progress; **start fresh** checkbox ignores caches |
| **Create Reads** | creates/updates/reloads one multi-layer AOV reader Group `Read_<node>_Mattes` (`work/aov/mattes.####.exr`: every available matte as an RGBA layer - keying hint/quality variants or Combined + per-object mattes; `Read_matte` → default-layer Shuffle `Matte_rgba` (RGB=A) → `Output1`, all AOV layers pass through for Nuke Shuffle) + backdrop beside the node at root; works whenever baked mattes exist |
| **frame range** | first/last with `from input` and `in/out` (Viewer) buttons, like CorridorKey |
| **Progress** tab | embedded Bake Monitor: live bar %, phase, object rows, elapsed/ETA, Cancel, Open cache/logs/viewer; keeps the last done/error/cancelled state. Replaces the old floating window. |
| **How to use** tab | short workflow, quality and licence notes |

### Selector window (2 steps)

**1. Selection** (no matte compute yet): opens on the **current Viewer frame** for a new selection (saved selections reopen on their saved reference frame), reference frame preview, **auto-detect runs on open** (SAM 3.1 proposals +
MobileNetV3 classifier; button re-runs it), `Click` / `Box` tools, **mouse-wheel zoom / pan / F fit** for 6K plates,
**Shift+click add / Alt+click subtract** refinement points on the selected object, candidate list, selected-object
table with editable label/type (friendly category labels; ImageNet detection in tooltip), mask overlay, **Combined**
and/or **Separate matte per object** checkboxes, reference-frame selector.

**Chroma-key shots:** when the reference frame looks like a green or blue screen, the Selection phase asks **“Key the screen (CorridorKey)”** or **“Separate mattes (select objects)”**; a compact banner keeps the choice switchable (Keying = whole frame with CorridorKey, Combined only, no object auto-detect; Separate = current SAM object workflow). The keying bar has a **CorridorKey hint** row - **No hint**, **Chroma hint** or **Subject hint** - so you can add or switch a hint right in the Selector after choosing Key the screen (picking Chroma/Subject hint and saving syncs the node's **chroma keyer** preset; **Try next hint candidate** cycles subject hints). Detection also catches a **partial pale/desaturated blue-green backdrop** with strict pale colour thresholds (bright, moderately saturated blue/green) down to ~0.1 % of the frame when a small coherent region touches the frame edge (e.g. a sky-blue screen seen through a narrow opening or behind the actor in flat/log plates); grey-blue clothing/knit hats and dark saturated blue objects (vehicles, clothing) are not flagged. If auto-detection misses a washed/partial/custom screen, a small link **“Blue/green screen? Key the whole frame with CorridorKey…”** below the matte options enters keying mode manually (the banner then says no chroma screen was auto-detected; **Separate mattes** switches back), or set the node's **chroma keyer** selector to **CorridorKey (key screen)** (whole-frame keying without objects; **Run Rotoist** keys directly, **Select objects…** opens in keying mode). Additional explicit keying modes on the node: **CorridorKey + chroma hint** (automated chroma hint) and **CorridorKey + subject hint** (per-frame rough full-foreground keying hint with reviewed seed frame, reflection protection and manual Add edits; the Selector shows suggested seed frames and a *Try next hint candidate* button).

**2. Quality & plan**: choose **Rough / Standard / Best**; the plan table shows each object's auto-chosen pipeline +
reason, whether an automatic preset probe will run, estimated bake time (from previous bakes), output files and
CorridorKey passes. `Save selection` or `Start Bake`.

### Auto planner (quality = artist expectation)

| Object / condition | Rough | Standard | Best |
|---|---|---|---|
| Ball, car, product, hard/smooth object | Auto preset, no probe, no CorridorKey | Auto preset; targeted probe when complex; CorridorKey not used for simple hard objects | Broader automatic probe; ViTMatte Base/Small + guided + CorridorKey temporal (sequence) |
| Character / animal / hair / fur | ViTMatte Small + hair | ViTMatte Small + hair + guided filter; targeted auto-probe; **CorridorKey (ViTMatte hint) on sequences when available** | Broader automatic probe; ViTMatte Base + hair + BiRefNet guide + guided filter + CorridorKey |
| Thin / complex / foliage | ViTMatte Small + hair | ViTMatte Base + hair + guided filter (auto-probed) | Broader automatic probe; ViTMatte Base + hair + guide + CorridorKey |
| Green-screen background detected | CorridorKey no-hint (combined) | CorridorKey no-hint | CorridorKey no-hint |
| Single frame / no CorridorKey | in-process only | in-process (+ targeted probe) | in-process (+ automatic probe) |

Automatic preset selection: the planner reads the object's category, geometry/complexity, thin structures, edge
alignment and detail metrics and chooses per-object presets; for Standard (targeted) and Best (broader) the tool
automatically probes a small curated set of presets on 1–2 frames, scores them without ground truth (mask agreement,
core retention, edge alignment, cleanliness, temporal stability) and applies the winner (recorded in `plan.json`
`auto_tune`). Probes of `ViTMatte → CorridorKey` candidates test the ViTMatte stage only; CorridorKey runs once on the
final chosen pipeline. Auto cleanup thresholds (fill holes / remove speckles) are derived from mask analysis.

Combined output = pixel-wise max union of the final per-object mattes; Separate = one matte sequence per object;
Both reuses the same per-object results. Outputs are EXR single-channel `A`, half, ZIP, linear coverage.

### Running, resume and readers

- **Progress tab** (embedded in the node properties next to **How to use**, replacing the floating window): overall bar %,
  phase, current object/pipeline, engine stage + frame detail, elapsed/ETA, per-object rows, `Open cache` / `Open logs` /
  `Cancel`; green **Bake complete** state with `Open in Viewer`; red error state with log tail; amber Cancelled; idle
  shows Ready/last result. Driven by the hidden `progress_json` snapshot. The node panel shows a compact multi-line
  progress bar in `status`; node graph shows a `▰▰▰▰▱▱▱▱ 62% · obj 1/2` badge and tile-colour pulse.
- **Automatic keying range (since v1.2.0):** chroma keying selections (all CorridorKey keying modes) first probe ~9 evenly spaced downscaled frames (internal `Reformat_probe` → `Write_probe` PNGs; short ranges of 12 frames or fewer skip the probe), cache the plate only for the candidate window, then run `rotoist_cli scan-chroma` over the cached plate EXRs (C++ detector matching the Python one) to find the exact keying span. Engine, SAM tracking, ViTMatte and CorridorKey run only on that span; outputs exist only for the span (`out/keying/<hint>_<quality>/<hint>_<quality>.####.exr` inside the keying range); the range is cached in `analysis/keying_range.json` (with a `detector_version`; older cached spans are recomputed after detector updates) + `run_state.json` so same-plan reruns skip probe/scan and resume. No screen found → full node range is cached/keyed with a warning; if the reference frame falls outside the span it is clamped to the span start. Status/plan report `keying range A–B (N of M frames)`.
- **CorridorKey automated hints (since v1.2.0):** selectable from the Selector keying bar (**No hint** / **Chroma hint** / **Subject hint**) or the node's **chroma keyer** preset. *chroma hint* – native engine `Prompt = Auto chroma hint (CK)` computes a rough foreground hint matte per frame (1 = keep, 0 = screen; adaptive blue/green threshold on staged plates, or the strict pale-backdrop colour profile when the screen is a pale partial backdrop, coherent components – grey-blue hats/clothing stay foreground – soft edge) and stages it as `ck/hint/hint.%06d.exr`; manifest `corridorkey.hint_from = "auto-chroma"` / `hint_frames = true`. *subject hint* - **keying only, no object matte**: Rough/Standard/Best all use `Prompt = Foreground hint (CK)` + `Refiner_mode = CorridorKey` (hint quality 0.60, `carry_hint = false`); manifest `hint_from = "foreground"`. Per frame the engine uses the chroma screen foreground as base and unions a SAM-tracked reflection-protection mask (object-verified on the seed frame; main backdrop never protected; manual foreground Add edits on the seed preview are unioned into the protection mask) so blue/green reflections on a door/set stay foreground while real screen gaps stay background. After CorridorKey, the engine compares its raw alpha with the per-frame foreground selection hint: where the selection says foreground but CorridorKey only produced a partial-alpha hole (not a confident-background gap), it prompts SAM 3.1 on the hole bbox to confirm/identify the object, generates a ViTMatte object matte from the failing selection region, and patches alpha through a feathered gate around the hole (object matte union). Confident-background gaps (real screen gaps), normal edges and other keying modes stay untouched. Frames without a screen get an all-foreground hint (never empty). The seed preview/protection mask are saved under `analysis/selection/` for review. See `docs/TUTORIAL.md` for the picture walkthrough.
- **Artist-assisted subject-hint review:** Before a CorridorKey + subject hint bake, the Selector opens/reviews the hint seed: suggested frames ranked by visible-screen coverage, any-frame Analyze spinbox, mask overlay preview, `Re-detect foreground hint`, and warnings only for degenerate foreground masks or frames outside the keyed span. **Click / Box / Shift+Add** edits on the seed preview are unioned into the tracked reflection-protection mask used by the bake. Clicking a suggested frame renders and analyzes that frame in the Selector on its own preview path (`analysis/hint_frames/`) without overwriting the main reference image; the seed frame is stored separately from the Viewer/reference frame (`hint_object.frame`, `confirmed`) and reused on reruns (reopening or re-saving a confirmed seed is idempotent, and a stale node selection recovers the confirmed on-disk selection instead of looping back into review); in the GUI, Run Rotoist on an unconfirmed subject hint opens the Selector instead of baking immediately (headless runs still auto-detect with the same warnings in the log).
- **Subject-hint staging + cooperative Cancel:** foreground hint frames are staged per frame with checkpoints (completed plate/hint frames are reused after Cancel/restart); Cancel is cooperative in the hint staging loop and CorridorKey worker, and the node shows Cancelling until the bake thread acknowledges and exits.
- **Resume:** same selection/quality/range/inputs reuses the cached plate, engine per-frame caches and completed
  outputs (cancel/error keep progress); changed object plans refresh object outputs and keep the plate cache when inputs
  are unchanged. Keying hint/quality variants are preserved; only the current variant is rewritten. `start fresh`
  forces a clean bake of the current variant.
- **Create Reads (AOV bundle):** creates/updates one root-level **reader Group** `Read_<node>_Mattes` plus a `Rotoist_cache_<node>` backdrop. `rotoist_cli pack-aov` merges every available matte into `work/aov/mattes.####.exr` (one RGBA layer per matte: keying variants `key_<hint>_<quality>` or object layers `combined` + `objNN_<label>`; metadata in `work/aov/layers.json`). The reader contains raw `Read_matte` → `Matte_rgba` **Shuffle** (shows the default/current layer as RGB=A) → `Output1`; all AOV layers pass through the Group output so artists can add a **Shuffle** node and extract any matte (e.g. compare chroma-hint vs subject-hint keying mattes). Stateless and repeatable: rescans disk, rebuilds the bundle only when layers/data change, removes stale/old-style readers, cleans legacy nodes inside the Group. Clicking connects the reader to the Viewer input A; the automatic post-Run refresh is silent. For keying, the reader frame range uses the detected keyed span (e.g. 6-43 of 1-84).

### Cache layout (created automatically)

```
<cache folder>/
  rotoist_info.json
  plate/plate.000000.exr ...              connected plate range cached (raw half EXR)
  analysis/reference.png                  selector reference frame
  analysis/range_probe/                   downscaled probe frames + probe_samples.json (coarse keying-range probe)
  analysis/keying_range.json              auto-detected keying span + plate window (per plate identity)
  analysis/auto/                          SAM proposals / segmentation masks
  analysis/selection/selection.json + objNN_<label>.png + hint_subject.png (rough full-foreground subject/keying hint)
  analysis/plan.json                      chosen pipelines + reasons + outputs
  work/engine_cache/jobs/<hash>/...       engine masks/alpha caches, CK staging, manifests
  work/objects/...                        per-object mattes for combined-only jobs
  work/aov/mattes.####.exr + layers.json  multi-layer AOV bundle built by Create Reads for Shuffle
  out/combined/combined.####.exr          object workflows: only if Combined requested
  out/objects/obj01_<label>/obj01_<label>.####.exr ...   object workflows: only if Separate requested
  out/keying/<hint>_<quality>/<hint>_<quality>.####.exr  keying: one preserved variant per hint + quality
  logs/                                   rotoist_simple.log, combine.log, analysis_stderr.log
```

## Highlights under the hood

| Area | Detail |
|---|---|
| Prompts | Selection opens on the current Viewer frame for a new selection (saved selections reopen on their saved frame). On a detected green/blue screen it asks **Key the screen (CorridorKey)** vs **Separate mattes (select objects)**; keying mode keys the whole frame (Combined only, no object auto-detect). Otherwise: auto proposals (run automatically on open) / click / box / Shift+click add · Alt+click subtract refinement points → full-resolution reference masks; friendly labels + confidence + editable category; up to 16 objects. |
| Tracking & refinement | SAM 3.1 mask-seeded forward/backward tracking per object; automatic preset selection + probe scoring (`engine\rotoist_score.py`); ViTMatte-S/B (trimap crop/tiling, two-pass hair consensus, optional BiRefNet HR guide, guided filter); CorridorKey 2.0 temporal refiner (`ViTMatte → CorridorKey` or no-hint green screen) via persistent external worker. |
| Engine | Same native `Rotoist.ofx` engine (hidden inside the Group): in-process ONNX Runtime 1.32 CUDA 12, cache hash/resume, CorridorKey worker client, VRAM policy (releases ORT sessions before CK, NVML-driven idle worker unload). The next local update adds the `pack-aov` native CLI command for Create Reads. |
| Analysis helper | `engine\rotoist_analysis.py` (persistent JSON-lines process in `tools\refenv` Python): SAM 3.1 ONNX proposals/click/box/labelled points with CUDA EP (CPU fallback), MobileNetV3-Small optional classifier (friendly labels), mask cleaning + richer metrics (holes, specks, thin structures, edge alignment, soft edge, size), green-screen detection. CRITICAL: never runs concurrently with the matte bake. |
| Outputs | Cache-backed preview (Switch + Expression matte; live preview during bake), one root-level AOV reader Group `Read_<node>_Mattes` via `Create Reads` (default matte shown as RGB=A, every available matte as an RGBA AOV layer for Shuffle) + backdrop; no format/output-pattern knobs in the simple node (Nuke Write handles delivery downstream). |
| CLI | `rotoist_cli doctor / formats / format-test / combine-mattes / scan-chroma / pack-aov / tokenize / ocio / run`. `combine-mattes` does the combined-output union; `scan-chroma` detects the keying range; `pack-aov` builds the multi-layer AOV bundle for Create Reads; `ocio list/convert` and `run` remain for headless/engine work. |

## Requirements

> **One-command install:** see [Install (one command)](#install-one-command) or [`docs\SETUP.md`](docs/SETUP.md) -
> prerequisites, helper Python env, model download/verify, build, Nuke loader install, CorridorKey backend and
> troubleshooting.

- Windows 10/11 x64, Foundry **Nuke 17.1** (verified on Nuke17.1v2).
- NVIDIA GPU (RTX 4070 Ti SUPER 16 GB tested) - CUDA runtime DLLs come from Nuke 17.1; selector helper prefers CUDA
  (loads in ~1.4 s, encodes 1008² in ~0.8 s, split prompt ~0.1 s). CPU fallback is very slow (~20 s encoder) and
  reported as `SAM CPU (slow)` in the Selector status.
- **CorridorKey 2.0** optional, external, used **read-only**. `install.cmd` downloads it from Corridor Digital's
  upstream repositories into `<install folder>\third_party\CorridorKey2.0` after you accept the Corridor Key Licence
  (or detects an existing backend). Standard/Best on sequences and green-screen keying use it when available; object
  modes work without it.
- `models\` (~3.8 GB for all 17 manifest files; ~2.1 GB default install; checksummed in `models\manifest.json`): **SAM 3.1** (7 files, ~0.85 GB),
  **ViTMatte-S/B** (`vitmatte\`), **BiRefNet HR guide** (`birefnet\`) and the **classifier**
  (`models\classifier\mobilenet_v3_small.onnx` + `imagenet_labels.json`; if absent, auto-detect still works via
  click/box and the planner uses generic object category + geometry metrics). The legacy **SAM 3 text-prompt** set
  (`models\sam3`, ~1.7 GB) is optional, not used by the simple workflow and skipped by default (`install.cmd /Full`
  adds it). `tools\refenv` Python (Python 3.12; numpy/pillow/onnxruntime-gpu) runs the analysis helper.
- Model licences: see `docs\LICENSES.md` - SAM 3.1 under the **SAM License** (Meta), ViTMatte (MIT code, Apache-2.0
  weights declared on HF; Composition-1k/Distinctions-646 research-dataset provenance note), BiRefNet (MIT),
  classifier (torchvision BSD-3, ImageNet-1K trained). Model weights are not covered by Rotoist's Apache-2.0 licence.

## Install (one command)

Everything except Nuke 17.1 is downloaded and configured by **one file**. No admin rights, Visual Studio, CMake,
vcpkg or PyTorch are needed for tryers.

**Option A - standalone (no git, no build tools):** download `Rotoist-Setup.cmd` from the
[latest release](https://github.com/gouravrockstar09-cloud/Rotoist/releases/latest) (or with `curl`) and run it:

```powershell
curl.exe -L -o Rotoist-Setup.cmd https://github.com/gouravrockstar09-cloud/Rotoist/releases/latest/download/Rotoist-Setup.cmd
.\Rotoist-Setup.cmd
```

**Option B - double-click `install.cmd`** inside a copy of this repository (it installs in place).

The installer will:

1. Check Nuke 17.1, an NVIDIA GPU and disk space, and ensure Python 3.12 is available (installs it per-user with
   `winget` if missing).
2. Download the Rotoist source (standalone mode) and the SHA-256-verified release assets:
   `Rotoist-1.3.0-ofx-bundle.zip` (OFX plugin + DLLs + `rotoist_cli.exe` + licences) and
   `Rotoist-1.3.0-models-exported.zip` (ViTMatte, BiRefNet guide, classifier + `models\Licenses\`).
3. Create the Python helper environment `tools\refenv` and install `tools\requirements-runtime.txt`.
4. Download **SAM 3.1** from Hugging Face (`promc/sam3.1-onnx`, SHA-256 verified) and show model licence notices for
   acceptance. Default install skips the optional legacy `sam3` text set (use `-Full` to include it).
5. Offer **CorridorKey 2.0** (optional): after you explicitly type `Y` to accept the Corridor Key Licence it is
   fetched from upstream GitHub/Hugging Face and configured read-only; existing CorridorKey backends are detected and
   reused. Decline/`-SkipCorridorKey` leaves Rotoist usable in object modes.
6. Register the loader (`%USERPROFILE%\.nuke\Rotoist`), add one marked `pluginAddPath` line to `init.py` (backed up),
   add `<install folder>\dist\ofx` to user `OFX_PLUGIN_PATH`, run the installer doctor and `rotoist_cli doctor`.
7. Print a summary; **restart Nuke 17.1 -> Nodes > Rotoist > Rotoist**.

Default install folder for standalone setup: `%LOCALAPPDATA%\Rotoist` (override with `-Dir <folder>`). Flags work
with `-` or `/` prefixes: `-Full`, `-NoModels`, `-SkipCorridorKey`, `-CKBackend <folder>`,
`-AcceptCorridorKeyLicense`, `-AcceptLicenses`, `-OfxMode CommonFiles`, `-Verify`, `-NoPause`, `-Help` (run
`install.cmd -Help` for the full list and the offline testing options). Re-running is idempotent and updates in place.
Log: `<install folder>\install.log`.

**Updating an existing install:** run `Rotoist-Update.cmd` (in the install folder; or download/copy it anywhere). It
checks the latest `main` commit and release checksums, reports what changed, asks `Update now? [Y/n]`, and updates only
the changed pieces (source/scripts, engine bundle when its SHA-256 changed, helper packages when
`requirements-runtime.txt` changed, models only when their manifest changed) while preserving `models`, `cache` and
CorridorKey and refreshing the Nuke loader. Use `Rotoist-Update.cmd -Check` to only report, `-Yes` for non-interactive
updates, `-NoPause` to skip the final prompt and `-Dir <folder>` for custom installs. Close Nuke before updating
(engine DLLs are locked while Nuke is open); checksum/download/doctor failures roll back the update. Git checkouts
(`.git` present) are left for `git pull`/`scripts\build.ps1`.

Notes:

- **CorridorKey is not redistributed with Rotoist.** Its Corridor Key Licence permits commercial project use and you
  own your output, but forbids repackaging/resale/paid access, requires released derivatives to stay free and under the
  same licence, requires a written agreement for commercial software integration, and requires paid seats for legal
  entities over US$20M revenue. See `docs\LICENSES.md` and the `LICENSE` distributed with the CorridorKey backend.
- Disk: ~15 GB total for a full install including CorridorKey (engine ~0.3 GB compressed / ~0.5 GB extracted, models
  ~0.94 GB compressed exported + ~0.85 GB SAM 3.1 (~2.1 GB installed; optional `sam3` adds ~1.7 GB uncompressed), helper
  env ~0.3 GB, CorridorKey ~10 GB).
- Manual/developer setup (build from source, custom environments): see [`docs\SETUP.md`](docs\SETUP.md).

## Quick start in Nuke

After `install.cmd` completes, restart Nuke 17.1 and use **Nodes > Rotoist > Rotoist**.

### Picture tutorial

A step-by-step visual walkthrough with screenshots is in **[docs/TUTORIAL.md](docs/TUTORIAL.md)**.
It covers adding the node, object selection, the automatic quality plan, green/blue-screen keying
(including the subject-hint reflection protection review), baking, and Create Reads. All tutorial
screenshots use generated random-shape demo clips - no project footage.

What changed in this version: **[docs/RELEASE_NOTES_v1.3.0.md](docs/RELEASE_NOTES_v1.3.0.md)**.

![Rotoist Selector window with random demo shapes](docs/images/tutorial/02-selector-objects.png)

### CLI examples

After `install.cmd`, `rotoist_cli.exe` is in the engine bundle (no build folder needed):

```powershell
$env:PATH = "C:\Program Files\Nuke17.1v2;$env:PATH"
$cli = "$env:LOCALAPPDATA\Rotoist\dist\ofx\Rotoist.ofx.bundle\Contents\Win64\rotoist_cli.exe"   # or <repo>\dist\... if installed in-repo
& $cli doctor
& $cli combine-mattes --output out\combined.####.exr --first 0 --last 1 work\obj01_ball work\obj02_car
& $cli ocio list
& $cli run --input cache\Rotoist\m0\ck_test\plate_2k --output cache\Rotoist\out_demo `
    --box 435 350 793 838 --refiner vitmatte --vitmatte-model small --hair-pass --device cuda --threads 8
# developers: build\core\bin\Release\rotoist_cli.exe is equivalent after scripts\build.ps1
```

## Model files

`models\manifest.json` (tracked in git) lists every runtime model file with size, SHA-256, source and licence note:
**17 files** in 5 sets - `sam31` (7), `sam3` (4, optional legacy text prompt), `vitmatte` (2), `birefnet` (2),
`classifier` (2).

```powershell
tools\refenv\Scripts\python.exe tools\fetch_models.py --verify --files required --quick   # required runtime files presence/size (11)
tools\refenv\Scripts\python.exe tools\fetch_models.py --verify --files all                # SHA-256 audit (13 files, excludes optional sam3)
tools\refenv\Scripts\python.exe tools\fetch_models.py --download --set sam31              # fetch/repair hosted SAM 3.1 from HF
tools\refenv\Scripts\python.exe tools\fetch_models.py --download --set sam3               # optional legacy SAM 3 text set (1.7 GB)
tools\refenv\Scripts\python.exe tools\fetch_models.py --help
```

- **Hosted sets** (downloaded from Hugging Face with SHA-256 verification): `sam31` (`promc/sam3.1-onnx`) and
  optional `sam3` (`wkentaro/sam3-onnx-models-v0.7.0`); `sam3` is only processed when selected with `--set sam3`
  (or `install.cmd /Full`).
- **Exported sets** (installed from the release asset `Rotoist-<version>-models-exported.zip`, or built locally with
  `tools\export_*.py` and `tools\requirements.txt`): ViTMatte ONNX, BiRefNet ONNX (`.onnx` + `.data`), classifier
  (`mobilenet_v3_small.onnx` + `imagenet_labels.json`). `models\Licenses\` carries licence copies for every set.

## Build from source

VS 2022 Build Tools (MSVC 14.44), CMake ≥ 3.24, OpenImageIO 3.2.1.2 under `third_party\vcpkg_installed\x64-windows`,
ONNX Runtime 1.32.0 CUDA 12 under `third_party\onnxruntime`, OpenFX headers, Python env under `tools\refenv`.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1              # configure + build Rotoist.ofx + rotoist_cli
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1 -Doctor      # CLI doctor + bundle/DLL/licence counts
cmake --preset vs2022-x64
cmake --build --preset release --target Rotoist rotoist_cli
```

## Layout

Tracked in git: source, loader modules, helper scripts, docs, examples, presets, config, licences and
`models\manifest.json`. Not tracked (see `.gitignore`; created/fetched locally by `install.cmd` or `docs\SETUP.md`):
`build\`, `dist\`, `cache\`, `models\*` (except `manifest.json`), `third_party\`, `release\`, `tools\refenv\` and the
other `tools\` subfolders.

```
install.cmd         one-command installer launcher (repo or standalone Rotoist-Setup.cmd)
LICENSE, NOTICE     Rotoist Apache-2.0 licence + notice; THIRD_PARTY_NOTICES.md third-party notices
BUILD_PLAN.md, README.md, CMakeLists.txt, CMakePresets.json, vcpkg.json
config\ocio\        bundled ACES 2.0 studio OCIO config (+ licence)
docs\               SETUP.md - USER_GUIDE.md - POLISH_REPORT.md - M5_PLAN.md - M5_REPORT.md - FORMATS.md - LICENSES.md - INSPIRATION.md - M0..M4 reports
examples\           Rotoist_example.nk (simple node template)
nuke\               loader sources: menu.py - rotoist_nuke.py - rotoist_simple.py (Group node) - rotoist_selector.py - rotoist_plan.py - rotoist_config.json (template)
engine\             rotoist_analysis.py (selector helper) - ck_worker.py (CorridorKey worker)
presets\            archived presets for the retired complex engine node (not exposed in the simple menu)
scripts\            bootstrap_rotoist.ps1 - make_release.ps1 - install_rotoist.ps1 - uninstall_rotoist.ps1 - verify_isolation.ps1 - build.ps1 - dev test suites (m0..m5)
src\core\           I/O, OCIO, ORT sessions, SAM 3.1, SAM 3 text, ViTMatte, BiRefNet, trimap, post, tokenizer
src\ofx\            Rotoist.ofx engine: Rotoist.cpp (hidden engine node), engine.cpp (jobs), ck_client.cpp (CK worker client)
src\cli\            main.cpp (rotoist_cli)
models\             installed model sets + manifest.json (tracked) + Licenses\
tools\              fetch_models.py - export_*_onnx.py - build_model_manifest.py - requirements-runtime.txt - requirements.txt
licenses\           third-party licence texts (also copied into the OFX bundle and models\Licenses\)
dist\ofx\           Rotoist.ofx.bundle (installed/extracted)
release\            local release assets built by scripts\make_release.ps1 (not tracked)
```

## Install / uninstall / isolation

- `install.cmd` (or `scripts\bootstrap_rotoist.ps1`): the one-command installer described above.
- `scripts\install_rotoist.ps1`: lower-level Nuke integration used by the bootstrap - copies all loader modules to
  `%USERPROFILE%\.nuke\Rotoist`, adds one marked `pluginAddPath` line to `init.py` (backup in `Rotoist\backups`), adds
  `<root>\dist\ofx` to user `OFX_PLUGIN_PATH` (or `-OfxMode CommonFiles`), migrates the old ofx entry if the folder
  moved, auto-detects CorridorKey (`<root>\third_party\CorridorKey2.0`, sibling/user folders, shallow scan), runs
  doctor. Optional `-DownloadModels`, `-VerifyModels`, `-WithSam3Text`.

- `scripts\uninstall_rotoist.ps1 [-RemoveCache]`: removes only Rotoist-owned files/marker/OFX entry.
- `scripts\verify_isolation.ps1 -AllowPlanned`: protected content (`~/.nuke` plugin/script/preference files, CorridorKey
  backend, existing Common Files OFX bundles) unchanged; passes on M0–M5 runs. Under `-AllowPlanned` it reports as
  allowed changes the Rotoist loader/init line/OFX bundle plus Nuke's own volatile runtime state (`tab_stats.dat`,
  `recent_files`, `uistate.ini`, `ScriptEditorHistory.xml`, `FileChooser_Favorites.pref`) and Python `__pycache__`
  bytecode caches that Nuke itself rewrites/creates when an artist uses Nuke; strict mode (no switch) still demands
  the exact M0 baseline.

## Verification

| Milestone | Evidence (report) |
|---|---|
| M0 | Toolchain + ORT-in-Nuke proof, isolation baseline (`docs\M0_REPORT.md`) |
| M1 | Core + CLI, 12-format round-trip, SAM 3.1/SAM 3 text parity, selftest 6/6 (`docs\M1_PROGRESS.md`) |
| M2 | OFX engine node + loader, suite 20/20, verify 12/12, resume, GUI (`docs\M2_REPORT.md`) |
| M2.5 | CorridorKey 2.0 refiner + green screen, suite 11/11, verify 8/8 (`docs\M25_REPORT.md`) |
| M3 | Multi-object, cutout/despill, post ops, OCIO, suite 14/14, verify 12/12, bake-off (`docs\M3_REPORT.md`) |
| M4 | Packaging, model fetcher, installer/doctor, clean install 19/19, suite 14/14, verify 25/25 (`docs\M4_REPORT.md`) |
| **M5** | **Simple workflow**: planner 21/21, analysis helper 11/11, selector backend 14/14, combine 4/4, Nuke headless **25/25**, pixel verification **10/10**, GUI selector test (`docs\M5_REPORT.md`) |

## Limitations / deferred (v1.3.0)

- **Advanced UI**: the simple node has no on-panel refiner/post/OCIO/format controls; the old complex OFX node is not
  in the menu (internals are hidden inside the Group). An Advanced mode can expose them later.
- **Auto identification** is a coarse MobileNetV3 label/confidence mapped to categories, optionally overridden by the
  artist; low-confidence labels fall back to generic object + geometry metrics. Planner rules are heuristic, not a
  guarantee of the best refiner; the plan is shown before computing.
- **Combined/separate**: one Group output; separate mattes are files + external Reads + preview dropdown, not multiple
  output clips on the node. Per-object jobs run sequentially; a CK object triggers its own CK pass.
- **Selector** is Rotoist's own PySide6 window (click/box/auto-detect inside it); direct Nuke Viewer overlay picking is
  not implemented yet. Auto-detect needs the analysis helper (`tools\refenv` Python) and works best with CUDA.
- **Clip-mode/legacy engine features** (text prompts, cutout/despill export, old presets, clip-mode CK restrictions,
  PixelMatte parked, watchlist adapters) remain engine/internal or deferred as documented in previous reports.

## Licences

Rotoist's own source code and documentation are licensed under the **Apache License, Version 2.0** (`LICENSE`,
`NOTICE`). Third-party components keep their own licences:

- **Bundled runtime libraries:** OpenImageIO/OpenColorIO/ONNX Runtime (Apache-2.0/MIT), OpenEXR/Imath/BSD-3 libs and
  other permissive libraries; notices in `licenses\` and the bundle `Contents\Resources\Licenses\` (which also carries
  Rotoist's `LICENSE.txt`). Adapted AIMATTE code (MIT) is attributed in `THIRD_PARTY_NOTICES.md`.
- **Models:** SAM 3.1 / optional SAM 3 under the **SAM License** (Meta, 19 Nov 2025 - commercial use allowed;
  redistribution requires the licence copy and compliance with end-use/trade-control terms; no reverse engineering).
  ViTMatte: code MIT (Hust Vision Lab), HF model cards declare Apache-2.0 for the weights; trained on Composition-1k /
  Distinctions-646 research datasets. BiRefNet HR-matting: MIT. Classifier: torchvision BSD-3-Clause, trained on
  ImageNet-1K (research/benchmark dataset terms). Licence copies: `licenses\models\`, `models\Licenses\`.
- **CorridorKey 2.0:** external tool by Corridor Digital LLC, **not included or redistributed** with Rotoist. It is
  downloaded directly from upstream by `install.cmd` only after you accept the **Corridor Key Licence 2.0**
  (CC BY-NC-SA 4.0 + additional terms: commercial project use allowed and you own the output; no repackaging/resale/
  paid access; derivatives must be free and share the same licence; commercial software integration needs a written
  agreement; entities over US$20M revenue need paid seats). See `docs\LICENSES.md`.
- **Consulted projects:** AlphaGenSAM, ST-ROTO, AIFX, ViTMatte-for-Nuke and the CorridorKey 2.0 Nuke plugin were
  studied for patterns/UX only; no code copied. Full details: `docs\LICENSES.md`, `THIRD_PARTY_NOTICES.md`,
  `docs\INSPIRATION.md`, `licenses\`.

Rotoist is an independent project and is not affiliated with, sponsored or endorsed by Foundry (Nuke), Corridor
Digital LLC (CorridorKey), Meta Platforms, Inc. (SAM) or the model authors.
