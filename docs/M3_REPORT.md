# Rotoist — M3 Report (quality, features, polish)

Date: 24 Dec 2026 · Plan: v1.4.0 · Status: **M3 COMPLETE** (v0.4.0)
Isolation: `verify_isolation.ps1 -AllowPlanned` **PASS**. Loader/config `~/.nuke\Rotoist` at 0.4.0.
Program: `C:\Rotoist` · bundle `dist\ofx\Rotoist.ofx.bundle` (40 files, 462.4 MB).

M3 delivered the biggest missing product features from the plan plus a quality bake-off and closure notes on the
external-model pilots:

| Area | Result |
|---|---|
| Multi-object prompts | **up to 16 objects** via `Objects` list (text / box / points / mask lines), SAM 3.1 tracking per object, **union** matte |
| RGBA cutout + despill | **`Output mode`**: `Matte only` (default) / `RGBA cutout` — sequence export (EXR/PNG/TIFF/TGA/WebP) + clip-mode output; **CorridorKey cutout (despilled linear foreground)** + `Despill` knob |
| Post | **Guided filter** (edge-aware, source luma guide), **Remove sprinkles** / **Fill holes** (connected components, soft values kept), **Temporal smooth** (edge-band blend with previous frame) |
| Colour management | **OCIO** via OIIO ColorConfig: bundled OpenColorIO-Config-ACES **ACES 2.0 studio config** (57 spaces), `Input OCIO space` knob, `OCIO config` knob, Diagnostics `OCIO`, CLI `ocio list` / `ocio convert` |
| VRAM policy | idle CorridorKey worker also unloaded before plain ViTMatte jobs when it would not fit (suite peak back to **12.7 GB**) |
| PixelMatte Ultra pilot | **parked** — documented (needs ~16 GB / ~18 GB VRAM per official README on a 16 GB card shared with Nuke/desktop) |
| Watchlist | status recorded: MatAnyone-E not public; VideoMaMa++ not released; **LTX-2.5 Alpha-Gen released** (22B IC-LoRA) — optional worker stays deferred |
| Bake-off | SAM mask vs ViTMatte (hair/guide/guided filter) vs CorridorKey on plate_2k (table below) |

---

## 1. Multi-object prompts (`Objects` knob, ≤ 16)

- New multi-line string knob **`Objects`** (Prompts tab). When non-empty it **overrides the single Prompt controls** and
  switches the job to `promptType = objects`:
  ```
  # one object per line; '#' comments; optional | thr=0.5 | idx=0 for text
  text: bus | thr=0.5 | idx=0
  box: 0.19,0.25,0.33,0.65
  points: 0.3,0.5,+; 0.4,0.6,-
  mask: C:/masks/roto_ref.exr
  ```
  Coordinates are normalized (0..1, top-left origin) like the single Box/Points knobs. Up to 16 objects (17th line is
  rejected with the line number). Bad lines / missing mask files / invalid points fail at resolve time with
  `Objects line N: …` (before any GPU work).
- **Sequence mode** (clip mode + Objects is rejected with a clear status): per object `k` the prompt is evaluated on the
  reference frame, tracked forward/backward with SAM 3.1 (mask-seeded), and stored as
  `masks/mask.<frame>.obj<k>.exr`; after all objects the per-frame **union (max)** is written to the normal
  `masks/mask.<frame>.exr` and flows into ViTMatte / CorridorKey hints / export unchanged. Objects with an all-cached
  mask set are skipped (resume); cached per-object masks re-seed the tracker. With `Keep intermediates` the
  `masks/` folder keeps both the union and the `.obj<k>` masks.
- Manifest: `prompt.object_list[]` (type + params), `result.objects`. Hash includes the parsed object list and mask-file
  identities. The `Objects` spec is hashed, not the raw text (comments/order of spaces don't matter).
- Verified on a new two-subject green-screen fixture (`tools\m3\make_dual_fixture.py`, 4 frames 2048×1080, two moving
  ellipses): `Objects = 2 box lines` → SAM masks + tracker (per-object scores 8.5–9.3), union matte vs analytic GT
  **IoU 0.9177** (SAM-mask level without refiner). With `Refiner = CorridorKey` and `Output mode = RGBA cutout`
  the union-hinted CK matte reaches **IoU 0.9960** vs GT (4 frames, CK 8.92 s).

## 2. RGBA cutout + CorridorKey cutout/despill

- New `Output mode` (Output tab): **`Matte only`** (default, unchanged) or **`RGBA cutout`**.
- **CorridorKey cutout**: when `Output mode = RGBA cutout` and `Refiner = CorridorKey` / `ViTMatte → CorridorKey`, the
  worker is asked for `outputs=["alpha","cutout"]` with `despill_strength` = new **`Despill`** knob (CorridorKey tab,
  default 0.5). CK's cutout EXR (despilled linear foreground + alpha, BGR(A) cv2-written) is read via OIIO by channel
  name, converted to a 3-channel linear half EXR cache `fg/fg.<frame>.exr` (kept as part of the job cache; HDR
  preserved), and the export writes it as RGBA with the Rotoist matte in alpha.
  *Verified* on the dual fixture: cutout alpha **IoU 0.9960**; foreground colour on the subject cores:
  left `(0.81, 0.36, 0.18)` vs true `(0.80, 0.36, 0.18)` (mean abs err **0.005**), right `(0.68, 0.49, 0.23)` vs
  `(0.65, 0.55, 0.20)` (err 0.041) — linear scene values, correct channel order, background removed/despilled.
  Manifest `corridorkey.cutout=true`, `despill`, `hint_from = sam-mask`. Hash includes cutout mode + despill.
- **Non-CK cutout**: RGB = source plate (scene-linear from `readImageLinear` for EXR outputs, display sRGB for
  PNG/TIFF/TGA/WebP outputs, including `Input OCIO space` conversion), A = matte. *Verified*: PNG RGBA cutout of
  `plate_2k` → alpha IoU 0.9732 vs hint, RGB equals sRGB-encoded plate (mean abs diff 0.0197, 8-bit comparison).
- **Clip mode**: `Output mode = RGBA cutout` returns RGB = the exact source pixels from the Nuke input (pass-through)
  and A = the refined matte; default stays RGB = A = matte. *Verified* via Write EXR: R vs source mean abs diff
  3e-5, R vs A mean abs diff 0.11, A IoU 0.9732.
- Export writer `writeCutout` (OIIO): EXR RGBA half / float(32), PNG RGBA 8/16-bit, TIFF RGBA 8/16/float, TGA/WebP
  8-bit; other extensions (DPX/JPG…) throw a clear "format has no alpha channel — use Matte only" error. RGB is
  unclamped linear for EXR; alpha always clamped 0..1. Cutout is unassociated (straight) alpha.
- Matte-only export is unchanged (EXR A/Y/RGB single/3-channel etc.).

## 3. Post-processing additions

Applied in this order: **guided filter → feather → grow/shrink → component cleanup → levels → binarize**; temporal
smooth runs after post (sequence runner / clip frame compute) and before caching.

| Knob | Default | Implementation |
|---|---|---|
| `Guided filter radius` / `Guided filter eps` | 0 (off) / 0.01 | Fast guided filter (He et al.), O(N) clamped box windows, guide = luma of the source frame. Snaps the matte edge to image edges. |
| `Remove sprinkles` | 0 px area | 4-connected foreground components with area < N px are zeroed; kept components keep their soft values (old helper hardened everything to 1.0 — fixed). |
| `Fill holes` | 0 px area | Background components not touching the border with area < N px are filled with 1. Smooth edges around them stay untouched. |
| `Temporal smooth` | 0.0 | `a = (1−s)·a + s·prev` where either frame is in the soft band (0.02..0.98); previous frame = previous frame of the job (cached alpha or in-memory), clip mode = frame − 1 in the session cache. |

Verified:
- Node `Objects`-free mask-file test with injected speckles (2–4 px) + holes (30/36 px): `Remove sprinkles 30`,
  `Fill holes 60` → matte equals the clean mask **exactly (diff px 0)**; CLI run same result (dirty vs clean IoU
  0.99928 → 1.00000).
- Guided filter r=8, eps=0.01 on `plate_2k` ViTMatte output: IoU vs hint **0.9732 → 0.9787**; bake-off IoU vs GT
  0.9168 → 0.9223 (SAD 0.0048 flat), time +0.2 s/frame. A/B vs BiRefNet guide: guide adds little on this smooth
  synthetic plate (IoU/GT 0.9145 vs 0.9168) and costs ~4× time (48.5 s vs 9.6 s) — guide stays optional/off by default.
- Temporal smooth 0.5 (2-frame cycle): frame 0 bit-identical to the plain run, frame 1 mean abs change 0.0065 only in
  the edge band, output stays in [0,1]. CLI `--temporal` verified too.

## 4. OCIO colour management

- Bundled **OpenColorIO-Config-ACES 4.0.0 studio config** (ACES 2.0, OCIO v2.5, Apache-2.0, 71.8 KB, 57 colour
  spaces, `scene_linear` role = **ACEScg**) in `config\ocio\studio-config-v4.0.0_aces-v2.0_ocio-v2.5.ocio`
  (+ upstream LICENSE file). Uses OpenImageIO's `ColorConfig` / `ColorProcessor` (OCIO 2.6 DLL already in the bundle).
- New Input-tab knobs: **`OCIO config`** (file path; empty = bundled studio config) and **`Input OCIO space`**
  (name from the config, e.g. `ACEScct`, `ACEScg`, `ACES2065-1`, `ARRI LogC4`…; see Diagnostics `OCIO`). When
  `Input OCIO space` is non-empty it overrides `Input colour space` for **sequence-mode file reads**: raw stored
  values → OCIO → scene-linear → (display sRGB for the AI models, linear for CorridorKey plate staging and EXR cutout).
  Unknown spaces/config errors are rejected at resolve time (`OCIO: unknown color space '…' (57 spaces; …)`).
- Diagnostics tab: new **`OCIO`** field (config path, `scene_linear` role, all color-space names). Diagnostics `OCIO`
  and `Input OCIO space` tooltips document the workflow.
- CLI: `rotoist_cli ocio list [--config F]`, `rotoist_cli ocio convert <in> <out> --from <space> --to <space|scene_linear> [--config F] [--bits 32]`;
  `run` gains `--ocio-space <name> --ocio-config <file>` (plus the new post/cutout flags below).
- Verified: `scene_linear → ACEScct → scene_linear` roundtrip (float EXR) R-channel mean abs diff **5.5e-7** (max
  1.5e-5); SAM box mask on the ACEScct-encoded plate read with `--ocio-space ACEScct` vs the original plate read
  with Auto: mask IoU **0.99997**; Nuke node with `Input OCIO space = ACEScct` gives matte IoU 0.9522 vs hint
  (same as SAM mask quality). Note: OCIO applies to sequence file reads; clip-mode pixels arrive already decoded by
  Nuke's own colour management.

## 5. VRAM policy refinement

M2.5 only checked VRAM for CorridorKey jobs; a plain ViTMatte job right after a CK job loaded SAM 3.1 + ViTMatte on
top of the idle CK worker (suite peak 15.9 GB). `estimateOrtNeedMB(spec, frames)` now estimates the model need for
**any** job (SAM 3 text 5.5 GB, SAM 3.1 interactive/tracker 5.0 GB, ViTMatte 2.5 GB (+1.5 GB guide), summed as
needed; `none`-prompt jobs skip the check, mask-file+none needs 0) and unloads the idle CK worker before the mask
stage when `free < need + 2.5 GB` (NVML). Verified: after the CK multi-object job, the next ViTMatte job saw free
9482 MB < 7500+2500 → worker unloaded; **M3 suite peak GPU memory 12.7 GB** (was 15.9 GB), no paging.

## 6. External model pilots — decisions

- **PixelMatte Ultra (`WhiteYC/PixelMatte`, Apache-2.0) — PARKED.** Checked 24 Dec 2026: repo
  `github.com/White-YC/pixelmatte` (inference + eval code, weights on HF `WhiteYC/PixelMatte`, subfolders `PRX-7B`
  14.0 GB `model.safetensors` + `HiDream-8B` 15.2 GB, single 1024²/2048² forward pass, no VAE/text encoder).
  Official README: inference in bfloat16 needs **≈16 GB GPU memory for PRX-7B (1024²)** and **≈18 GB for HiDream-8B
  (2048²)**. This machine's card is 16 GB (15.99 GiB total, ~1.4 GB used by the desktop, Nuke + CorridorKey also
  resident) → no usable headroom; no fp8/offload path is provided. Not downloaded/quantised. Revisit on a ≥24 GB card
  (or if an fp8/offload release appears); the planned `model_worker.py` JSON-lines adapter is the integration point.
- **MEMatte ONNX spike** — skipped (deprioritised in the plan; detectron2-style export risk); fallbacks tiled ViTMatte
  (4K) and CorridorKey are in place.
- **Watchlist status (HF API, 24 Dec 2026):**
  - *MatAnyone-E* — not public; only `PeiqingYang/MatAnyone` and `PeiqingYang/MatAnyone2` exist (S-Lab non-commercial).
  - *VideoMaMa++* — not released; only the earlier `SammyLim/VideoMaMa` base model (diffusers, licence "other").
  - *LTX-2.5 Alpha-Gen* — **released 28 Sep 2026**: `Lightricks/LTX-2.5-22b-IC-LoRA-Alpha-Gen` (22B IC-LoRA, LTX-2.x
    Community Licence, video-to-video alpha). Optional generative-alpha worker remains deferred (needs separate env,
    ~22B base with offload on 16 GB, licence acceptance; M4/backlog).

## 7. Quality bake-off (plate_2k, 8 frames, box prompt; GT = analytic alpha)

| Variant | IoU vs GT | SAD vs GT | IoU vs hint | soft px | time |
|---|---|---|---|---|---|
| SAM 3.1 mask (refiner none) | 0.9040 | 0.0069 | 0.9601 | 0 | 7.4 s (CLI incl. load) |
| ViTMatte-S (hair off) | 0.9168 | 0.0048 | 0.9737 | 30 043 | 9.6 s |
| ViTMatte-S + hair pass | 0.9176 | 0.0047 | 0.9745 | 29 786 | 12.5 s |
| ViTMatte-S + BiRefNet guide | 0.9145 | 0.0049 | 0.9712 | 30 068 | 48.5 s |
| ViTMatte-S + guided filter r8/0.01 | 0.9223 | 0.0048 | 0.9796 | 50 580 | 11.4 s |
| **CorridorKey + SAM hint** (M2.5 K1) | **0.9947** | **0.0003** | 0.9367 | 41 462 | 8.9 s CK (+13 s model load once) |
| **CorridorKey green screen (no hint)** (M2.5 K4) | **0.9935** | **0.0003** | 0.9354 | 41 562 | 7.7 s CK |

CLI timings include ~6–8 s model session load per run; CK numbers are the M2.5 node runs. Defaults kept:
ViTMatte-S + hair pass on + guide off for the fast per-frame path; CK hint quality 0.75 for SAM hints (0.9 suggested
for ViTMatte hints); guided filter radius 0 (opt-in, cheap gain on soft edges).

## 8. Acceptance evidence

Command: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m3\run_acceptance.ps1`
(fixtures → Nuke suite → verify_m3 → bake-off → isolation):

```
[m3] observed peak GPU memory 12736 MiB at 80s (includes desktop apps); suite wall time 84.5s
[m3] Nuke headless suite: PASS (14 checks)
== M3 verification: PASS (12/12) ==
RESULT: PASS - no protected content changed.
[m3] acceptance run complete: PASS
```

### 8.1 Nuke headless suite `scripts\m3\nuke_m3_tests.py` — PASS 14/14

| Test | Result |
|---|---|
| M3-1 multi-object 2 boxes on `dual_2k` (Refiner None, Keep intermediates, 4 frames) | 8.2 s (masks 7.76 s incl. SAM31 load + 2 objects × interactive/track; per-object track scores 8.5–9.3); 4 mattes |
| M3-1b/c validation | 17 objects → `error: Objects: at most 16 objects are supported (line 17)`; `box: 0.1,0.2` → `box needs 4 numbers…` |
| M3-1d clip + Objects | `error: Objects (multi-object) needs Source = Image sequence (clip mode supports the single Prompt controls)` |
| M3-2 multi-object + CorridorKey + RGBA cutout + Despill 0.5 (`dual_2k` 4 frames) | **26.0 s** total (masks 2.79 s, refine 22.86 s = staging + worker load 12.9 s + CK 8.92 s + merge; export 0.31 s) · status `CorridorKey 8.92 s, hann 80/40, peak 6517 MB, cutout+despill` · 4 RGBA EXRs |
| M3-3 RGBA cutout PNG (plate_2k frames 0–1, ViTMatte hair off) | 10.9 s (masks 5.02, refine 1.28, export 3.69 s); 2 RGBA PNGs |
| M3-4 clip mode RGBA cutout (box, ViTMatte, Write EXR 0–1) | 1.6 s; 2 RGBA EXRs |
| M3-5a mask file + Remove sprinkles 30 / Fill holes 60 | 0.2 s; restores clean mask exactly |
| M3-5b guided filter r=8/0.01 | 0.8 s |
| M3-5c temporal smooth 0.5 vs plain (2 frames) | 1.3 s / cache-hit 0.8 s |
| M3-6 node `Input OCIO space = ACEScct` + Diagnostics `OCIO` (`scene_linear: ACEScg`, ACEScct listed) + bad-space error | pass |

### 8.2 `verify_m3.py` — PASS 12/12

multi-object union IoU 0.9177 vs GT; per-object mask cache present; CK cutout alpha IoU 0.9960 + despilled FG RGB
err 0.005/0.041; manifest cutout/despill/hint_from checks; PNG cutout alpha IoU 0.9732 & RGB = sRGB(plate) (0.0197);
clip cutout A IoU 0.9732, R = source (3e-5), R≠A; sprinkles/fill holes diff px 0; guided filter IoU 0.9787; temporal
f0 untouched / f1 mean diff 0.0065; OCIO node IoU 0.9522; CLI OCIO roundtrip 5.5e-7.

### 8.3 Regressions (all PASS after M3 changes)

- **M2.5** `scripts\m25\run_acceptance.ps1`: headless 11/11, verify 8/8 (CK 2K 0.9947, green 0.9935, 4K 0.9951, bus
  0.9692 …), isolation PASS; peak 12.3 GB.
- **M2** `scripts\m2\run_acceptance.ps1`: headless 20/20, resume PASS, verify 12/12, isolation PASS.
- **M1** `scripts\m1_selftest.py`: PASS 6/6.
- **GUI launch** `scripts\m2\nuke_gui_installed_test.py`: PASS 4/4 (menu unchanged, node creates & bakes).
- **Isolation**: `verify_isolation.ps1 -AllowPlanned` PASS (only `~/.nuke\Rotoist\*`, the one marked `init.py` line,
  and the user `OFX_PLUGIN_PATH` entry; CorridorKey backend 140/140 untouched). Config/state/loader at 0.4.0.

## 9. Limitations / deferred (backlog for M4 or later)

- **Multi-object** is sequence-mode only, one union matte per node (no per-object output files, no separate
  include/exclude compositing modes; whole+parts mattes not implemented). Clip mode keeps the single-object controls
  (one anchor tracker per node instance).
- **Correction keys / crop mode / Read-node trace for clip-mode CK / optical-flow edge stabilization** are not in M3
  (optical flow and interactive keyframe editing need a different interaction model; Read trace is Nuke-specific).
- **OCIO** applies to sequence file reads via `Input OCIO space` (single space → scene-linear); clip-mode pixels and
  the display-sRGB model input stay on the built-in Auto/sRGB/Linear path; no per-layer OCIO or look/view knobs.
- **Cutout** formats limited to EXR/PNG/TIFF/TGA/WebP (alpha-less formats error in cutout mode). Alpha is
  un-associated. CK cutout/despill only when the CorridorKey refiner runs; other refiners export plate + matte.
- **Temporal smooth** is a simple edge-band EMA against the previous frame (no optical flow, no scene-cut detection);
  default off.
- **PixelMatte Ultra** parked (VRAM, see §6); **MEMatte** skipped; watchlist adapters (`model_worker.py`) not built
  (MatAnyone-E / VideoMaMa++ unavailable; LTX-2.5 Alpha-Gen released but heavy/optional).
- CLI `ocio convert` clamps negative inputs to 0 while reading (scene-linear plates are non-negative in practice).
- Post: guided filter uses display sRGB luma; guided filter eps is absolute (0..1 scale). Sprinkles/fill-holes use
  4-connectivity and threshold 0.5.

## 10. Files added / changed in M3

```
src\core\ocio.h/.cpp                  OCIO ColorConfig wrapper: ocioInspect, ocioConvert, ocioToLinear (OIIO ColorConfig cache)
src\core\oiio_io.h/.cpp               ReadOptions.ocioSpace/ocioConfig (OCIO path in readImage/readImageLinear), writeCutout (RGBA exporter)
src\core\post.h/.cpp                  guidedFilter (O(N) box windows), cleanComponents (soft-preserving), temporalBlend
src\core\CMakeLists.txt               + ocio.cpp
src\ofx\engine.h/.cpp                 ObjectSpec + parseObjects, multi-object mask stage (obj cache + union), post chain w/ guide,
                                      CK cutout/despill staging + fg cache, cutout export, temporal smooth, OCIO validation/hash,
                                      estimateOrtNeedMB VRAM policy, manifest v0.4 (objects/color/post/output/corridorkey)
src\ofx\Rotoist.cpp                   Objects knob; OCIO config/Input OCIO space; Output mode; CorridorKey Despill; post knobs
                                      (Guided filter radius/eps, Remove sprinkles, Fill holes, Temporal smooth); Diagnostics OCIO;
                                      clip-mode cutout output; clip Objects rejection; v0.4.0
src\ofx\ck_client.h/.cpp              CkJobSpec.cutout + outputs ["alpha","cutout"]; CkResult.cutoutDir
engine\ck_worker.py                   cutout output discovery + cutout_dir in result (v0.2.0)
src\cli\main.cpp                      ocio list/convert; --ocio-space/--ocio-config, --guided-radius/--guided-eps, --sprinkles,
                                      --fill-holes, --temporal
src\ofx\CMakeLists.txt                (unchanged target set; ck_client cutout fields)
config\ocio\studio-config-v4.0.0_aces-v2.0_ocio-v2.5.ocio + LICENSE-OpenColorIO-Config-ACES.txt   (bundled data, Apache-2.0)
tools\m3\make_dual_fixture.py         two-subject green-screen fixture generator (cv2/EXR)
scripts\m3\{make_post_fixture.py, nuke_m3_tests.py, verify_m3.py, bakeoff.py, run_acceptance.ps1}
nuke\rotoist_config.json · scripts\install_rotoist.ps1   version 0.4.0
docs\M3_REPORT.md · BUILD_PLAN.md     (v1.4.0, M3 complete)
cache\Rotoist\m3\…                    dual fixture, post/OCIO fixtures, outputs (multi_dual, ck_cutout_dual, cutout_png,
                                      clip_cutout, post_*, ocio_cct), bakeoff.txt, vram_peak.txt, logs
```

Runtime outside the program folder unchanged: `~/.nuke\Rotoist\*`, the marked `init.py` line, the user
`OFX_PLUGIN_PATH` entry (loader regenerated at 0.4.0); CorridorKey backend untouched (worker logs only under
`cache\Rotoist\logs`).
