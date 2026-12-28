# Rotoist — Build Plan (Plan of Record)

Version 1.6.0 · 24 Dec 2026 · Status: **M0 · M1 · M2 · M2.5 · M3 · M4 · M5 COMPLETE** → product **v1.1.0** (`docs\M0_REPORT.md`, `docs\M1_PROGRESS.md`, `docs\M2_REPORT.md`, `docs\M25_REPORT.md`, `docs\M3_REPORT.md`, `docs\M4_REPORT.md`, `docs\M5_PLAN.md`, `docs\M5_REPORT.md`)
Workspace: `C:\Rotoist` (renamed from `AI_Matte` in M4; see §2.1)
Product name everywhere: **Rotoist**

> **Revision history** — v1.0: initial plan of record. **v1.1 (model refresh, 24 Dec 2026):**
> SAM 3.1 Object Multiplex promoted to primary (SAM 3 base = fallback); PixelMatte added as optional
> "Ultra" per-frame refiner (external worker, Apache-2.0); BiRefNet HR guide added as optional trimap
> helper; MEMatte deprioritised to an optional spike; temporal watchlist added (MatAnyone-E,
> VideoMaMa++, LTX-2.5 Alpha-Gen). CorridorKey 2.0 remains the default temporal refiner (no successor).
> **v1.1.1 (M0 findings, 24 Dec 2026):** in-process ORT core must be renamed `rotoist_ort.dll`
> (delay-loaded; Nuke 17.1 preloads onnxruntime 1.17.1); OFX node command name = OFX label; bundle
> and binary base names must match; SAM 3.1 community ONNX (promc) has no text graphs → text path =
> SAM 3 fp16 set or self-export from public `Comfy-Org/sam3.1`; JPEG XL is not linked in the current
> OIIO build (dropped from v1 matrix); results in `docs\M0_REPORT.md`.
> **v1.1.2 (M1 progress, 24 Dec 2026):** `rotoist_core` + `rotoist_cli` built — SAM 3.1 interactive +
> Object Multiplex tracking (promc graphs validated: box IoU 0.977, tracking IoU 0.991–1.000, CPU),
> trimap (EDT) + ViTMatte ONNX, 12-format matte write/read test PASS, end-to-end 2K 8-frame run
> **102.75 s CPU / 9.70 s CUDA** (ViTMatte 0.20 s/frame GPU; matte IoU 0.972–0.977 vs hint; GPU≈CPU).
> Still open in M1: SAM 3 text-prompt path (tokenizer + language encoder/decoder), hair pass,
> BiRefNet guide, ViTMatte tiling, formal parity harness — `docs\M1_PROGRESS.md`.
> **v1.1.3 (M1 text path + hair pass, 24 Dec 2026):** SAM 3 base text detector ported to C++ (CLIP BPE tokenizer
> 8/8 parity; `"bus"` detection score 0.9512 vs ref 0.9507, mask IoU 0.9986; text → SAM 3.1 track → ViTMatte on
> 6-frame sequence 9.81 s CUDA) and two-scale hair pass added (`--hair-pass`: IoU vs hint 0.9737 → 0.9841).
> Remaining M1: BiRefNet guide, ViTMatte tiling + local thickness cap, formal parity harness, MEMatte spike.
> **v1.1.4 (M1 COMPLETE, 24 Dec 2026):** BiRefNet HR-matting guide exported to ONNX (dynamo exporter, opset 22
> DeformConv; parity 1.4e-5) + `--guide` trimap rule; ViTMatte tiling (>1024 px crops, 18 % overlap blending) +
> per-component thickness cap (4K 4-frame run 10.78 s CUDA, IoU 0.938–0.943); `scripts\m1_selftest.py` **PASS 6/6**;
> models 71 files / 5.00 GB. Deferred minor (not blocking M2): MEMatte spike, WebP-lossless flag, OCIO knob,
> cache/job manager (M2). Next: **M2 — Rotoist.ofx + `~/.nuke\Rotoist` access**.
> **v1.2.0 (M2 COMPLETE, 24 Dec 2026):** `Rotoist.ofx` (59 OFX knobs on 7 tabs, 462.3 MB bundle) executes both
> modes inside Nuke 17.1v2: sequence batch (SHA-256 job-hash cache, per-frame masks/alpha EXR cache, resumable,
> background Bake thread + Auto bake on render, matte export via OIIO) and Source clip (per-frame tracking,
> content-fingerprinted session cache, RGB+A matte, Mask clip input). Text/Box/Mask-file prompts work end-to-end
> (SAM 3 text → SAM 3.1 track → ViTMatte + hair pass/BiRefNet guide → post); CorridorKey knobs/refiner still M2.5.
> Access: `~/.nuke\Rotoist\{menu.py,rotoist_nuke.py,rotoist_config.json}` + one marked `init.py` line (backup) +
> user `OFX_PLUGIN_PATH` (or CommonFiles copy); `install_rotoist.ps1` / `uninstall_rotoist.ps1`; GUI-verified
> **Nodes ▸ Rotoist ▸ Rotoist**. Fixed in core: SAM 3 text zero-detection crash (`GetElementCount`), CUDA arena
> over-allocation + SAM 3 text VRAM release (15.7 GB paging → ≈11.4 GB; 36 s → 5 s follow-up job). Tests: Nuke
> headless 20/20, resume PASS, IoU verify 12/12 (EXR 0.9745, text 0.9658, PNG/DPX/TIFF 0.973–0.977, clip 0.9728,
> mask clip 0.9901, resume 0.9863), GUI 4/4, M1 selftest 6/6, isolation PASS. Details: `docs\M2_REPORT.md`.
> **v1.3.0 (M2.5 COMPLETE, 24 Dec 2026):** CorridorKey 2.0 refiner + green-screen mode. Production worker
> `engine\ck_worker.py` (JSON-lines protocol with ids, progress monitor, idle shutdown, selftest) driven by C++
> `ck_client` (sanitised spawn env: Nuke dir stripped from PATH, handle-list pipes, cwd=backend, stderr log/ring
> tail; persistent process; unload kills; reload ~18 s). Node: `Refiner mode` adds **CorridorKey** and
> **ViTMatte → CorridorKey**; `Prompt` adds **None (CK green screen)**; new **CorridorKey tab** (Hint quality 0.75,
> Carry hint, Window Auto/8/24/48/80, Low VRAM Auto/On/Off, Internal resolution 1.0, Backend folder, Unload
> CorridorKey, Worker state); menu `Unload CorridorKey` + `Set CorridorKey backend...`; Diagnostics
> `CK backend status`. Staging under `<job>/ck/` (linear half EXR RGB plate, single-channel Y half EXR hints from
> SAM masks or ViTMatte alphas; `.done` markers for resume; deleted after success unless Keep intermediates);
> CK results merged + post into the normal alpha cache; manifest `corridorkey` block; hash includes worker +
> weights identity. VRAM: ORT sessions released before CK; NVML check unloads the idle CK worker before ORT stages
> when free VRAM < need+2.5 GB (cudaMemGetInfo was misleading on WDDM) — suite peak 15.5 → 12.5 GB. Tests:
> M2.5 headless 11/11, analytic-GT verify 8/8 (CK 2K 0.9947 IoU / 0.0003 SAD vs ViTMatte 0.9176 / 0.0047; green
> screen 0.9935; 4K 0.9950; bus text 0.9692; resume-reload 0.954), M2 regression 20/20 + resume + 12/12, M1 6/6,
> GUI 4/4, isolation PASS. Timings: 2K 8f SAM→CK 30.7 s fresh (CK 8.88 s), green-screen 8f 8.4 s, 4K 4f 34.1 s
> (CK 25.7 s auto picked 80/40 low-VRAM). Details: `docs\M25_REPORT.md`.
> **v1.4.0 (M3 COMPLETE, 24 Dec 2026):** multi-object prompts up to 16 (`Objects` list: text/box/points/mask lines,
> per-object SAM 3.1 tracking, union matte, per-object mask cache); `Output mode = RGBA cutout` for sequence export
> (EXR/PNG/TIFF/TGA/WebP) and clip mode, with **CorridorKey cutout (despilled linear foreground) + `Despill`** knob;
> post ops **Guided filter**, **Remove sprinkles**, **Fill holes** (soft-preserving), **Temporal smooth**; **OCIO**
> colour management (bundled OpenColorIO-Config-ACES 4.0.0 studio config 57 spaces, `INPUT OCIO space`/`OCIO config`,
> Diagnostics `OCIO`, CLI `ocio list/convert`); VRAM policy now also unloads an idle CK worker before ViTMatte jobs
> (suite peak 15.9 → 12.7 GB). PixelMatte Ultra **parked** (official VRAM need 16/18 GB vs 16 GB card); MEMatte
> skipped; watchlist: MatAnyone-E & VideoMaMa++ not public, LTX-2.5 Alpha-Gen released (deferred). Tests: M3 suite
> 14/14, verify 12/12 (CK multi cutout alpha 0.9960, FG RGB err 0.005–0.041, sprinkles/fill exact, guided filter
> 0.9787, OCIO roundtrip 5.5e-7), bake-off table, regressions M2.5/M2/M1/GUI PASS, isolation PASS. Details:
> `docs\M3_REPORT.md`.
> **v1.5.0 (M4 COMPLETE, 24 Dec 2026 · Rotoist 1.0.0):** packaging closed out. Folder renamed `C:\AI_Matte`
> → `C:\Rotoist`; code/CLI/loader/config versions bumped to **1.0.0**; CLI derives the program root from
> its executable; loader/config/OFX env migrated automatically by the installer. New `tools\fetch_models.py`
> (SHA-256 verify / download / repair / local-export reporting; 13/13 tests + real HF smoke), installer adds
> CorridorKey auto-detect, OFX-entry migration, optional `-DownloadModels`/`-VerifyModels`, and doctor (19/19 clean
> install/update/uninstall tests incl. CommonFiles); bundle now ships `Contents\Resources\Licenses` (40 files,
> 80-file bundle, 463.3 MB). Docs: README, USER_GUIDE, FORMATS, LICENSES, INSPIRATION, THIRD_PARTY_NOTICES,
> examples\Rotoist_example.nk (renders + exports, M4 Nuke suite 14/14), 6 node presets + menu submenu (GUI 5/5),
> CMakePresets.json + scripts\build.ps1 -Doctor. Regressions: M1 6/6, M2 20/20+12/12, M2.5 11/11+8/8,
> M3 14/14+12/12; isolation PASS. Details: `docs\M4_REPORT.md`.
> **v1.6.0 (M5 COMPLETE, 24 Dec 2026 · Rotoist 1.1.0):** simple workflow replaces the old 60-knob node as the
> artist-facing tool. New `Rotoist` **Python Group node** (required cache folder, Select objects…, quality
> Draft/Standard/Hero, preview matte, Run/Cancel/Create Reads, range from input/in-out, status, How-to tab) with the
> native OFX plugin hidden inside as the compute engine. **Selector window** (PySide6 2-step wizard: Selection →
> Quality & auto plan): SAM 3.1 auto proposals/click/box via persistent analysis helper (`engine\rotoist_analysis.py`,
> CUDA-first), optional MobileNetV3-Small classifier (`tools\export_classifier_onnx.py`, manifest 73 files), green-screen
> border detection, labels/categories editable, Combined/Separate/Both matte needs. Pure-Python planner chooses per-object
> refiners (Draft/Standard/Hero; ViTMatte/hair/guide/guided filter; CorridorKey temporal on sequences when available;
> green-screen no-hint). Cache layout auto-created under cache folder (`plate/`, `analysis/`, `work/`, `out/`, `logs/`);
> outputs only as requested (`out/combined/combined.####.exr`, `out/objects/objNN_<label>/...`), combined via new CLI
> `combine-mattes` union; cache-backed preview Read/Switch + `Create Reads`/backdrop. Loader `menu.py` uses safe
> addCommand override (removing OFX menu items crashed Nuke GUI). Tests: planner 21/21, analysis helper 11/11, selector
> backend 14/14, combine 4/4, Nuke headless **25/25**, verify_m5 **10/10** (union diff 0; Standard CK character IoU
> 0.9627; green-screen CK IoU 0.9506), GUI selector test **6/6**, clean install 19/19 at 1.1.0, isolation PASS.
> Details: `docs\M5_REPORT.md`.

---

## 0. Summary

**Rotoist** is a native C++ OpenFX node for Foundry Nuke (17.1 on Windows first) that turns a
"what do you want" prompt into a tracked, temporally stable, hair-detailed matte for an image
sequence.

- **Find / track** — **SAM 3.1 (Object Multiplex)** ONNX, in-process ONNX Runtime, detects objects
  from text, box, point or mask prompts and tracks them through the shot (16-object buckets; SAM 3
  base kept as fallback).
- **Refine** — CorridorKey 2.0 (already installed on this machine; used read-only as an external
  engine) turns Rotoist's tracked masks into a temporally coherent alpha matte; **ViTMatte** (ONNX,
  in-process) gives fast per-frame edge refinement, with optional **PixelMatte "Ultra"** (external
  worker, Apache-2.0) and an optional **BiRefNet HR guide** for smarter trimaps; a hair pass, tiled
  inference and overlap blending are built in.
- **I/O** — OpenImageIO + OpenColorIO: read/write image sequences in EXR, DPX, TIFF, PNG, JPEG,
  TGA, WebP, JP2, and the rest of the studio set; matte-only by default, any format by extension.
- **Modes** — *direct sequence* (batch: pattern/folder in → matte sequence out) and *source clip*
  (Nuke Read → Rotoist node → matte out).
- **Access** — installed the same way CorridorKey is: `~/.nuke\Rotoist\` + one marked line in
  `init.py` + **Nodes ▸ Rotoist ▸ Rotoist**. Nothing already installed is modified.

---

## 1. Locked decisions

| # | Decision | Choice |
|---|---|---|
| 1 | Tool name | **Rotoist** everywhere (bundle, plugin id, menu, folders, exe, cache, docs) |
| 2 | Host | Foundry Nuke **17.1v2**, Windows 11, NVIDIA RTX 4070 Ti SUPER 16 GB (primary). Nuke 15.1 secondary; Linux/macOS later |
| 3 | Plugin type | **Native OFX plugin, C++17**, one node (`Rotoist`) |
| 4 | Detection/tracking + in-process refiners runtime | **SAM 3.1 (Object Multiplex)**, ViTMatte and MEMatte = **in-process ONNX Runtime** (CUDA 12.x EP matching Nuke's CUDA 12.8 / cuDNN 9.7.1, CPU EP fallback). Proof test in M0 |
| 5 | External model workers | **CorridorKey 2.0** (`ck_worker.py`) in CorridorKey's existing conda env, importing `corridorkey.runtime` read-only. Optional M3+: `model_worker.py` (own uv env) for PixelMatte "Ultra", MatAnyone-E, VideoMaMa++, LTX Alpha-Gen |
| 6 | Frame modes | **Both**: direct sequence mode (primary, batch) + Source clip mode |
| 7 | Prompts | Text · Box · Point (+/−) · Mask (EXR sequence path or connected Roto clip); multi-object, max 16 (SAM 3.1 multiplex buckets of 16) |
| 8 | Refiner modes | `ViTMatte` · `MEMatte` · `CorridorKey` · `ViTMatte → CorridorKey`; M3 optional: `PixelMatte (Ultra)` · `BiRefNet HR guide` toggle |
| 9 | Output | **Matte-only** default; any OIIO format chosen by output extension (EXR default: single channel `A`, half float, ZIP). Optional RGBA/cutout/FG outputs deferred to M3 |
| 10 | Workflow | Batch/offline first (`Bake`), cache-driven, order-independent; clip-mode rendering for per-frame refiners |
| 11 | Licence scope | Personal / research (CorridorKey use fine; MatAnyone-E / MatAnyone 2 / VideoMaMa / VideoMaMa++ flagged non-commercial; PixelMatte Apache-2.0; LTX Alpha-Gen under LTX-2.x Community Licence) |
| 12 | Isolation | Never modify existing `~/.nuke` content, the CorridorKey backend/plugin, Cattery, NST, comfyui2nuke, or other OFX bundles |
| 13 | Nuke access | CorridorKey-style: new folder `%USERPROFILE%\.nuke\Rotoist\` + **one marked line** in `~/.nuke\init.py` (with backup) + Nodes menu. OFX bundle loaded via per-user `OFX_PLUGIN_PATH` (verified additive) or, as fallback, copied to `C:\Program Files\Common Files\OFX\Plugins\Rotoist.ofx.bundle` |
| 14 | Image I/O | **OpenImageIO 3.2.x** (via vcpkg) for reading/writing + **OpenColorIO** (bundled with OIIO) for input colour management |
| 15 | Toolchain | VS 2022 Build Tools (MSVC 14.44), VS-bundled CMake 3.31 + Ninja, VS-bundled vcpkg; `uv` Python only for reference/export scripts |

---

## 2. Naming & identity (Rotoist everywhere)

| Item | Value |
|---|---|
| Product / node | **Rotoist** |
| OFX bundle | `Rotoist.ofx.bundle` (`Contents\Win64\Rotoist.ofx` + DLLs) |
| Plugin identifier | `com.vfxtoolset.rotoist` |
| OFX effect name | `Rotoist` |
| Nuke menu | **Nodes ▸ Rotoist ▸ Rotoist** (`nuke.menu("Nodes").addMenu("Rotoist", …)`) |
| Tab search | `Rotoist` |
| Loader folder | `%USERPROFILE%\.nuke\Rotoist\` → `menu.py`, `rotoist_nuke.py`, `rotoist_config.json` |
| `init.py` line | `nuke.pluginAddPath(r'C:/Users/<user>/.nuke/Rotoist')  # Rotoist` |
| Program / engine root | Rotoist program folder: `C:\Rotoist` (renamed from `AI_Matte` in M4 — see 2.1) |
| Core library / CLI | `rotoist_core` (static lib) · `rotoist_cli.exe` |
| CorridorKey worker | `engine\ck_worker.py` (launched by `Rotoist` from CK's conda env) |
| Optional model worker (M3+) | `engine\model_worker.py` (own uv env: PixelMatte Ultra, MatAnyone-E, VideoMaMa++, LTX Alpha-Gen) |
| Cache | `<cacheRoot>\Rotoist\<job-hash>\...` (default `C:\VFX_Toolset\...\cache\Rotoist`) |
| Logs | `<cacheRoot>\Rotoist\logs\rotoist_YYYYMMDD_HHMMSS.log` |
| Install / uninstall | `scripts\install_rotoist.ps1` / `scripts\uninstall_rotoist.ps1` |
| Vendor prefix | `com.vfxtoolset` (change before M2 if a different handle is preferred) |

### 2.1 Workspace folder note
M4 completed the folder rename:

```
C:\AI_Matte  →  C:\Rotoist   (24 Dec 2026)
```

All active code, scripts, configs, current docs and report headers use `C:\Rotoist`; the M0–M3 reports
remain historical evidence from before the M4 rename (their measured results are unchanged). `rotoist_config.json`
holds the program root as data; the 1.0.0
installer migrates the old `ofx_dir` entry in the user `OFX_PLUGIN_PATH` to the new path automatically and the CLI
derives the root from its executable location.

---

## 3. Verified environment (checked 24 Dec 2026)

| Item | Finding | Implication |
|---|---|---|
| OS / CPU / RAM | Windows 11 Pro 26200 · Ryzen 7 5800X (8C/16T) · 64 GB RAM (≈48 GB free) | Comfortable for 4K and vcpkg builds |
| Disk | C: ≈52 GB free · F: ≈73 GB free | F: holds program, cache, models; mind staging size (2K EXR half ≈13 MB/frame, 4K ≈50 MB/frame) |
| GPU | **RTX 4070 Ti SUPER 16 GB**, driver 610.88, compute 8.9 | SAM 3.1 fp16 + ViTMatte fit comfortably; CorridorKey runs its low-VRAM profiles at 1440p/4K; PixelMatte 7–8B is borderline on 16 GB (needs offload/fp8 or a 24 GB card) |
| Nuke | **17.1v2** (Python 3.11) · 15.1v2 (Py 3.10, CUDA 11.8/cuDNN 8) · 13.0v5 | Target 17.1 only for v1 |
| Nuke 17.1 CUDA stack | bundles `cudart64_12.dll` **12.8**, cuBLAS 12.8, **cuDNN 9.7.1**, `torch_cuda.dll`, cuFFT/curand/cusolver/cusparse/nvrtc | In-process ORT must be a **CUDA 12.x (≥12.8) + cuDNN 9** build, e.g. ORT 1.26.x or the CUDA-12 package of 1.27+; never the CUDA-13 default build |
| Compiler | VS 2022 Build Tools 17.14 · MSVC 14.44.35207 · Win SDK 10.0.26100 | Ready |
| CMake/Ninja/vcpkg | VS-bundled: CMake 3.31.6, Ninja, vcpkg 2025-11-19 | Not on PATH; use `Launch-VsDevShell.ps1` / `vcvars64.bat` |
| CUDA toolkit | 13.2 (`nvcc`) — not needed for kernels | Irrelevant to ORT build choice |
| Python | 3.13 default, 3.12 at `C:\Python312`, `uv`, `ffmpeg`, `git` | `uv` envs for reference/export tools |
| CorridorKey 2.0 backend | `C:\CorridorKey\CorridorKey2.0` · conda env `_conda\envs\corridorkey\python.exe` · weights `corridorkey_v2.safetensors` (2.5 GB) + C-RADIOv4-SO400M (1.6 GB) + MoGe-2 ViT-B (0.4 GB) + RVM-small (0.26 GB) · commit pinned `485f5e9` | Read-only reuse; test at 2K/4K in M0 |
| Installed Nuke customisations | `~/.nuke\init.py` loads NukeSurvivalToolkit + `CorridorKey`; Cattery, comfyui2nuke, ToolSets, NST present | Baseline hash snapshot first; only append the Rotoist line |
| OFX dirs | `C:\Program Files\Common Files\OFX\Plugins` (NeatVideo, RSMB, Monsters, BorisFX) | Existing bundles must keep loading after our install |
| `.nuke\OFX` | does not exist yet | Loader folder `~/.nuke\Rotoist` is what we create |

---

## 4. Architecture

```
┌─────────────────────────────────── Foundry Nuke 17.1 (Windows) ──────────────────────────────────┐
│  Read (EXR/DPX/…) ──►  Rotoist (OFX, C++)  ──►  matte (A / RGB)  ──►  Write / Viewer               │
│  Roto / RotoPaint ──►  (Mask Prompt input)                                                        │
│        │                                                                                          │
│        ├─ in-process: rotoist_core (C++17)                                                        │
│        │     ├─ I/O        OpenImageIO 3.2 + OpenColorIO  (any image sequence format)              │
│        │     ├─ SAM 3.1    ONNX Runtime CUDA 12.x  →  Object Multiplex detect + track → masks      │
│        │     ├─ Refiner    ViTMatte ONNX · MEMatte ONNX · BiRefNet HR guide (trimap → alpha)       │
│        │     ├─ Post       guided filter · feather · grow/shrink · levels · binarize · temporal    │
│        │     └─ Cache/jobs per-frame cache EXR · param-hash manifest · background Bake thread      │
│        │                                                                                          │
│        ├─ external: ck_worker.py  (stdin/stdout JSON-lines, runs in CK's conda python)             │
│        │     imports corridorkey.runtime read-only (load_model once, run_inference per job)        │
│        │     job: plate frame dir + hint frame dir → alpha EXR dir    (writes only under our cache)│
│        └─ external (M3+, optional): model_worker.py in its own uv env                              │
│              PixelMatte (Ultra) · MatAnyone-E · VideoMaMa++ · LTX-2.5 Alpha-Gen refiners           │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘
   ~/.nuke\Rotoist\menu.py + rotoist_nuke.py + rotoist_config.json   (Nodes ▸ Rotoist ▸ Rotoist)
   dist\ofx\Rotoist.ofx.bundle → OFX_PLUGIN_PATH (or Common Files OFX dir)
```

### 4.1 Components

| Component | Language | Role |
|---|---|---|
| `Rotoist.ofx` | C++17 | OFX node: knobs, render, Source-clip/Source-sequence handling, Bake, cache lookups, progress, status |
| `rotoist_core` | C++17 | All engine code: I/O, colour, ORT sessions, SAM 3.1 pipeline + multiplex tracker, trimap (+ BiRefNet guide), ViTMatte, MEMatte, post, cache, job manager, worker IPC |
| `rotoist_cli.exe` | C++17 | Headless batch runner + self-test / `doctor` / format-matrix test (no Nuke needed) |
| `ck_worker.py` | Python 3.12 | CorridorKey 2.0 worker (CK's conda env); JSON-lines protocol; progress + errors |
| `model_worker.py` (M3+) | Python (uv env) | Optional refiners outside the ONNX path: PixelMatte Ultra, MatAnyone-E, VideoMaMa++, LTX Alpha-Gen; same JSON-lines protocol |
| `~/.nuke\Rotoist\*` | Python 3.11 | Menu registration, diagnostics, open cache, set CK backend; no engine logic |
| `tools/` | Python (uv) | ONNX export/validation scripts, format-matrix generator, parity tests |

### 4.2 The three workflows (same node)

1. **Any object, any footage (default):**
   prompt(s) → SAM 3.1 masks + tracking → hint frames → **CorridorKey 2.0** (`hint_quality` 0.75) →
   temporally coherent alpha → optional post → matte sequence. (`ViTMatte → CorridorKey` for a tighter hint.)
2. **Green / blue screen:** CorridorKey direct — no hint (CK picks subject) or SAM 3.1 first-frame /
   per-frame hint → alpha (+ optional cutout/despill in M3).
3. **Fast / per-frame:** SAM 3.1 → **ViTMatte** (default; MEMatte optional for 4K; **PixelMatte
   Ultra** optional in M3) → post. No CorridorKey; works in both frame modes.

### 4.3 Why a separate CK worker
CorridorKey 2.0 is a PyTorch bfloat16 two-stage transformer with C-RADIO/MoGe/RVM backbones and
dynamic Hann windows — not practical as ONNX in-process. Its runtime API is already installed and
runs in its own conda env, isolated from Nuke's bundled PyTorch/CUDA DLLs. Rotoist calls it
read-only; no CK file is modified.

---

## 5. Engine detail

### 5.1 ONNX model assets

| Asset | Source | Notes |
|---|---|---|
| **SAM 3.1 ONNX set (primary)** | Self-export from gated `facebook/sam3.1` (`sam3.1_multiplex.pt`) with export logic adapted from `wkentaro/sam3-onnx`; for M0 may start from community exports: `promc/sam3.1-onnx` (fp16/q4f16 interactive + 4-graph tracking plans), `RamRom/sam3-onnx` (SAM 3.1 multiplex video tracking bundle), Comfy-Org `sam3.1_multiplex_fp16.safetensors` | Detector graphs (`image_encoder`, `language_encoder`, `decoder`), interactive prompt encoder / decoder, tracker graphs (`memory_encoder`, `memory_attention`, `mask_downsampler` / prompt encoder, multiplex decoder). 1008×1008 input; BPE tokenizer (`vocab.json`, `merges.txt`, ctx 32) in C++. Object Multiplex buckets of 16 (matches our 16-object cap); ~2× faster at medium object counts, ~7× at 128 objects; better YT-Temporal and MOSEv2 scores than SAM 3. **M0 note:** the promc export covers interactive (point/box/mask) + mask-seeded tracking only — **no text/language graphs**; the text-prompt path uses the SAM 3 base fp16 set already downloaded (`models\sam3`) or a self-export from the public `Comfy-Org/sam3.1` fp16 repackage / gated `facebook/sam3.1` (M1) |
| SAM 3 base (fallback only) | `facebook/sam3` or `wkentaro/sam3-onnx-models-v0.7.0` | Kept only if a 3.1 export surprises us; same graph family (`point_decoder`, etc.) |
| ViTMatte (default per-frame refiner) | Export from HF `hustvl/vitmatte-small-composition-1k` and `hustvl/vitmatte-base-distinctions-646` via `tools\export_vitmatte_onnx.py` (transformers + `torch.onnx`, opset 18) | **Exported (M0):** `models\vitmatte\vitmatte-small.onnx` (103.9 MB) and `vitmatte-base.onnx` (387.4 MB); input `pixel_values` float `[1,4,1024,1024]` (RGB `(x−0.5)/0.5` + trimap `0/0.50196/1.0`), output `alpha` `[1,1,1024,1024]`; ORT parity max-abs-diff 5.5e-3 (small) / 1.3e-3 (base) on random-noise inputs; fp16 copy pending M1 |
| **PixelMatte (Ultra, M3 optional)** | `White-YC/pixelmatte` (Apache-2.0) · HF `WhiteYC/PixelMatte` — PRX-7B (14 GB, 1024²) and HiDream-8B (~15 GB, 2048²) | Trimap → alpha, 7–8B pixel-space diffusion transformer, **single forward pass**, no VAE. Benchmarks: P3M-500-NP SAD 4.3–4.7 vs ViTMatte 7.1; AIM-500 12.6 vs 17.8. External `model_worker.py` (not ONNX); 16 GB VRAM is borderline → benchmark before promising |
| **BiRefNet HR guide (optional, M3)** | `ZhengPeng7/BiRefNet` (MIT code; `BiRefNet_HR-matting` weights — research datasets) | No-prompt high-res matting used only as a "sure-region" guide to tighten/loosen the trimap for thin/hard objects (LiveActionAOV pattern). BiRefNet-V2 (Nov/Dec 2026) not usable yet — general/matting weights not trained |
| MEMatte (optional spike, deprioritised) | `linyiheng123/MEMatte` weights (`MEMatte_ViTS_DIM.pth`, `MEMatte_ViTB_DIM.pth`, AIM-500 ViT-S) | **Export spike only** (detectron2-based, custom token routing/top-k); off the v1 critical path; fallbacks: tiled ViTMatte, or worker mode |
| CorridorKey 2.0 (default temporal refiner) | Existing `C:\CorridorKey\CorridorKey2.0` | Not copied, not modified; located via `rotoist_config.json` (default = existing path). No successor model exists (checked 24 Dec 2026) |
| Temporal watchlist (M3+, external workers, non-commercial) | **MatAnyone-E** (ICLR 2027; ~120 MB weights; ≈ MatAnyone 2 quality at 14× speed / 25× less VRAM — 3.2 GB at 4K; S-Lab NC) · **VideoMaMa++** (NeurIPS 2026; SOTA on every video-matting benchmark; CC BY-NC; **code + weights still under review** → add when released) · **LTX-2.5 Alpha-Gen IC-LoRA** (generative alpha; LTX-2.x Community Licence; 22B fp8 fused, needs offload on 16 GB) | Optional modes behind `model_worker.py`; licence badges shown in UI |

`models\manifest.json` records path, source URL, licence, SHA-256 for every model file.
Model licence labels shown in the node Diagnostics tab: SAM License (SAM 3.1) · MIT code / research-dataset weights (ViTMatte, MEMatte, BiRefNet HR) · Apache-2.0 (PixelMatte) · non-commercial (MatAnyone-E, VideoMaMa++, CorridorKey) · LTX-2.x Community (LTX Alpha-Gen).

### 5.2 SAM 3.1 (Object Multiplex): detect + track

- **Model choice:** SAM 3.1 multiplex checkpoint (`sam3.1_multiplex.pt`) is the primary target; SAM 3
  base graphs stay as a fallback for M0/M1 if an export blocks progress. 3.1 is a drop-in step up:
  same image detector + interactive head, multiplexed video tracker, 16-object buckets.
- **Text prompt:** `image_encoder` → `language_encoder` (BPE tokens) → `decoder` → boxes + scores +
  mask logits. Score threshold (default 0.3) and IoU merge threshold (default 0.3) are knobs.
- **Box / point prompt:** `image_encoder` → prompt/point decoder (positive/negative points, box, optional low-res mask input).
- **Mask prompt:** Roto clip (alpha) or mask EXR frames at the reference frame → `mask_downsampler` path.
- **Tracking (Object Multiplex):** port of the SAM 3.1 video predictor semantics — tracker prompt
  encoder, `memory_encoder`, `memory_attention` (+fused), multiplex decoder, mask downsampler;
  objects grouped in 16-slot buckets and decoded jointly; forward/backward propagation from the
  reference frame; correction points / moved box on a tracked frame re-track from that frame
  (keyframe). C++ port validated against a Python reference (community ONNX exports or the
  official `sam3` package) on fixtures before C++ work.
- **Video text mode:** detector runs on frames (per reference/interval) and the tracker links
  instances; for box/point/mask prompts the tracker propagates from the prompted frame.
- **Crop mode:** optional per-object/uniform crop around the object's union bbox (padding default
  50% like AIMATTE's tuning) resized to 1008² — improves small-object quality and 4K speed.
- **Combine:** union (max), or single object selection; matte combined with mask-composite modes.

### 5.3 Trimap → per-frame refiners (tiered)

**Trimap generator (shared by all per-frame refiners):**

- **sure FG** = erode by `Trimap Erode` px, capped at half the object's local thickness so thin
  objects/poles are not eaten (LiveActionAOV's rule); **sure BG** = dilate by `Trimap Dilate` px;
  unknown band in between. Defaults start ~erode 15 / dilate 40 at 2K, scaled by resolution.
- **BiRefNet HR guide (optional `Guide` knob, M3):** BiRefNet HR-matting runs on the same
  crop/ROI frame and only adjusts confidence: where BiRefNet agrees with the SAM 3.1 mask, mark
  sure FG/BG earlier and widen the unknown band across disagreement (thin/hard objects gain
  detail without being eaten). Never replaces the SAM mask; guide only.

**Refiner tiers (all take the same trimap):**

| Tier | Model | Runtime | Status |
|---|---|---|---|
| Default | **ViTMatte-S/B** (ONNX, fp16, 1024², crop + tiling + overlap blend) | in-process ORT | v1 |
| Hair pass | ViTMatte two-scale consensus (AIMATTE-inspired): where the mask boundary is hair/fur, re-solve the outer band at full size and half size; keep as hair only where both agree; face/solid interiors never made translucent | in-process ORT | v1 (toggle, default on with ViTMatte / ViTMatte→CorridorKey; optional post on CK alpha) |
| High-res (optional) | **MEMatte** (`max_number_token`) | ONNX export spike or worker | optional, deprioritised |
| Ultra (M3 pilot) | **PixelMatte (PRX-7B / HiDream-8B)** — Apache-2.0, single forward pass | external `model_worker.py` (PyTorch) | benchmark on 16 GB first; 14 GB checkpoint → likely needs offload/fp8 or 24 GB card |

- Inference on the mask bbox + padding, resized to 1024² (ViTMatte) / model-native (PixelMatte),
  result upsampled and composited into the full-frame alpha (outside band: trimap values).
- **Tiling:** large regions processed in overlapping tiles, blended (no seams).

### 5.4 CorridorKey 2.0 worker (`ck_worker.py`)

- Runs with `C:\CorridorKey\CorridorKey2.0\_conda\envs\corridorkey\python.exe`,
  `sys.path.insert(0, backend)`, `import corridorkey.runtime as ck`.
- `RuntimePaths.from_package(backend)` · `load_model(paths, device="cuda")` once ·
  `run_inference(model, plate_dir, out_dir, cfg, writer_cfg, initial_hint_path=None, hint_video_path=hint_dir)`.
- `InferenceConfig`: `frame_dir_linear=True`, `output_format="exr"`, `exr_dtype="half"`,
  `outputs={"alpha"}` (later optionally `cutout`/`fg`), `hint_quality` default **0.75**
  (0.9 for clean/no-motion-blur hints), `carry_hint=True`, `carry_hint_quality=0.95`,
  `hann_chunk/stride` from knob or `auto_vram=True`, `low_vram`, `model_scale` (internal
  resolution), `temp_dir=<job>/tmp`, `frame_dir_fps` as needed.
- **Plate staging:** worker reads frame dirs in sorted filename order (EXR/PNG/JPG). Rotoist stages
  a normalised working sequence under the job cache: `plate/plate.000000.exr …` (linear half RGB,
  produced via OIIO/OCIO from the source sequence) and `hint/hint.000000.exr …` (single-channel
  half, white = subject, from the SAM 3.1 masks). Staged frames are deleted after the job unless
  “Keep intermediates” is on.
- **Output:** CK writes `<out>/<clip>_alpha_exr/alpha_000000.exr …`; worker maps by index back to
  the job's source frame numbers; Rotoist reads alpha via OIIO into the per-frame cache and
  applies any Rotoist post.
- **Protocol (stdin/stdout JSON-lines):** `hello`, `load`, `run` (job spec), `progress`
  (frame count / stage), `result`, `error` (with log tail), `shutdown`. Non-blocking: `run`
  returns immediately; events stream until `result`/`error`.
- **Spawn hygiene (must-have, learned from AIMATTE):** when Nuke launches the worker, strip Nuke's
  directory from `PATH` / DLL search env, set `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`,
  `PYTHONNOUSERSITE=1`, working dir = CK backend, `CREATE_NO_WINDOW`; otherwise Nuke's bundled
  older torch DLLs get picked up (`c10.dll` error 1114).
- **Lifetime:** persistent per Nuke session (~20 s model load once); idle auto-shutdown option;
  explicit “Unload CorridorKey” menu command.
- **VRAM staging:** before starting a CK job, unload SAM 3.1 / ViTMatte / MEMatte ORT sessions
  (freeing ~4–6 GB); they reload lazily when SAM 3.1 is next needed. Don't run the installed
  CorridorKey Nuke node at the same time.

### 5.4.1 Optional external model workers (`model_worker.py`, M3+)

Same JSON-lines protocol and spawn-hygiene rules as `ck_worker.py`, but in Rotoist's own uv env(s)
(never inside Nuke's Python, never sharing CorridorKey's env):

| Worker mode | Model | Licence flag | Notes |
|---|---|---|---|
| `pixelmatte` (Ultra refiner) | PixelMatte PRX-7B (1024², 14 GB) or HiDream-8B (2048², ~15 GB) | Apache-2.0 | Single forward pass, trimap → alpha; benchmark on 16 GB first; bf16 may need offload/fp8 |
| `matanyone_e` (fast temporal, people) | MatAnyone-E (ICLR 2027) | S-Lab NC (non-commercial) | First-frame mask → full-video alpha; ≈ MatAnyone 2 quality, 3.2 GB VRAM at 4K; alternative to CK for fast people shots |
| `videomama_pp` (max-quality temporal) | VideoMaMa++ (NeurIPS 2026) | CC BY-NC 4.0 | **Code + weights still under review — watchlist; wire in when released**; chunk-consistent; heavy (11.3 GB peak @1024², 1.17 FPS on H100) |
| `ltx_alpha` (generative alpha) | LTX-2.5 Alpha-Gen IC-LoRA (fp8 fused) | LTX-2.x Community Licence | Whole-frame generative alpha (hair/glass/motion blur); no hint or first-frame hint; needs RAM offload on 16 GB; optional |

### 5.5 Post-processing (C++)

Input levels (black/white/gamma) · binarize threshold · remove sprinkles (area) · fill holes
(area) · binary edge smooth · shrink/grow · guided filter (guide = source luma) · feather ·
mask offset · output levels · temporal smoothing (edge-band EMA) · edge stabilization
(motion-following optical flow warp + blend; M3) · composite mode with source alpha.
All CPU, float32, deterministic.

### 5.6 VRAM & scheduling

- Estimated resident VRAM: SAM 3.1 fp16 set ≈ 4–5 GB (encoder + decoder + tracker graphs), ViTMatte
  fp16 ≈ 1–2 GB at 1024², MEMatte variable, BiRefNet HR guide ≈ 2–3 GB transient. 16 GB card is
  comfortable when refiner stages are sequential. PixelMatte Ultra runs as a separate worker stage
  (unload ORT sessions first; PRX-7B 14 GB checkpoint is borderline at 16 GB — offload/fp8 needed).
- One active job per node/process; global model mutex; ORT sessions created lazily with
  `kSameAsRequested`/bounded arena; `CUDA EP` with CPU fallback and a `Device` knob (CUDA index /
  CPU).
- Clip mode + CorridorKey: **not supported in v1** (CK needs the whole range; clip mode only gives
  the current host frame). Sequence mode is required for CorridorKey. (M3 option: trace the Source
  input back to a Read node and use its on-disk sequence, like CorridorKey's Nuke plugin.)

### 5.7 Cache & job manager

- Cache key = hash(source identity per frame: path/size/mtime; prompt set; all tracking/refiner/post
  params; model manifest hashes; Rotoist version).
- Layout: `cache\Rotoist\<jobHash>\manifest.json`, `masks\<frame>.exr` (SAM 3.1 masks, half/full res
  per object or union), `hint\<frame>.exr`, `plate\<frame>.exr` (CK staging), `alpha\<frame>.exr`
  (post result), `ck\...` / `worker\...` (worker outputs), `logs\`.
- Resumable: per-frame cache files; an interrupted job continues where it stopped.
- Bake modes: `Bake` pushbutton (async background thread, status in a string knob + log), or
  auto-bake on first render (`Auto Bake` default on in sequence mode), or Nuke Write renders in
  clip mode.
- Frame ranges: default = detected sequence range, or `In/Out` / custom first–last–step.

---

## 6. Node interface (knobs, outline)

| Group | Knobs |
|---|---|
| **Input** | `Source`: `Image sequence` (pattern/folder) or `Source clip`; `Sequence` pattern or folder; `Range` first/last/step (or From Input); `Layer / channels` (auto / e.g. `beauty`, `rgba`); `Input colour space` (Auto / sRGB / Linear / OCIO spaces); `OCIO config` (studio-config-latest default / cg-config / $OCIO / file) |
| **Prompts / Objects** | Object table equivalent: `Object 1..N` group (Text prompt, Box x1 y1 x2 y2 normalized, Points `x,y,+/-;…`, Mask source `None / Clip / EXR pattern`, Reference frame, Enabled, Include/Exclude), `Add object by text` string, `Mask prompt clip` (second input), `Score threshold` 0.3, `IoU threshold` 0.3, `Max objects` 16 |
| **Tracking** | `Direction` Forward + Backward (default), `Crop mode` Off / Per-object / Union, `Crop padding` 50%, `Correction key` button (current frame), `Keyframe` per object |
| **Refiner** | `Refiner mode` [ViTMatte · MEMatte · CorridorKey · ViTMatte → CorridorKey · (M3) PixelMatte (Ultra)]; ViTMatte: `Model` S/B, `Trimap erode` 15, `Trimap dilate` 40, `Hair pass` on, `Tile size`/`overlap`; `Guide (BiRefNet HR)` auto/off/on (M3); MEMatte: `Model` ViTS/ViTB/RealWorld, `Max tokens`; PixelMatte: `Model` PRX-7B/HiDream-8B (M3); shared `Crop to mask` on |
| **CorridorKey** | `Hint quality` 0.75, `Carry hint` on, `Window` auto/8/24/48/80, `Low VRAM` auto/on/off, `Internal resolution` 1.0, `Outputs` alpha (default) / +cutout (M3), `Despill` 0.5 (M3), `Backend folder`, `Unload CorridorKey` button |
| **Post** | Levels (in), binarize, remove sprinkles px, fill holes px, edge smooth, shrink/grow px, guided filter radius/eps, feather px, offset, output levels, temporal smooth, edge stabilize, composite mode |
| **Output** | `Output pattern` (`…/matte.####.exr` or folder); format inferred from extension; `Bit depth` Auto/8/10/12/16/half/float; `EXR compression` ZIP/PIZ/DWA; `Matte channel` A / Y / RGB; `Frame offset`; `Overwrite` |
| **Cache / Bake** | `Cache folder` (default `<program>\cache\Rotoist`), `Auto Bake` on, `Bake` button, `Clear cache`, `Keep intermediates` off, `Status` (string, e.g. “SAM 3.1 43/100 · CK 12/100 · done”), progress bars via OFX progress suite when the host exposes it + console log |
| **Diagnostics** | Version, model manifest status, ORT/CUDA device info, OIIO format list (read/write), OCIO config, CK backend + worker state, `Open logs`, `Open cache` |

---

## 7. Frame modes in detail

### 7.1 Direct sequence mode (primary, batch)
1. Parse sequence (pattern `####`/`%04d`/`%d`/`#` or folder+extension auto-detect) → frame list.
2. Stage what workers need (plate working frames in linear EXR half for CK; hints).
3. Run SAM 3.1 over the range (order-independent; masks cached per frame; write hint frames).
4. Run refiner (ViTMatte / MEMatte per frame with cache; optional PixelMatte via `model_worker.py`;
   or CK worker over the hint+plate dirs).
5. Post → per-frame alpha cache.
6. Write final matte sequence with OIIO directly to `Output pattern` (format/bit depth per knobs),
   frame numbers identical to source unless `Frame offset`.
7. Node render for the current frame returns the cached matte (A = matte; RGB = matte or knob) so a
   Nuke Write or Viewer works too.

### 7.2 Source clip mode
- Nuke Read feeds the node; each render call gets the current frame's float RGBA.
- SAM 3.1 + ViTMatte/MEMatte compute per frame synchronously and cache; sequential renders from the
  reference frame track forward/backward (like ONYX); random access before tracking warns
  “frame not tracked yet”.
- Output: matte in alpha (RGB = matte). Nuke Write handles the final format.
- CorridorKey refiner not available in clip mode (see 5.6).

### 7.3 Output spec (matte-only, default)
- Values: linear coverage alpha clamped [0,1]; the matte is data — never gamma-encoded on write.
- EXR: single channel `A` (or `Y` / 3-channel RGB by knob), half or float, ZIP (default), same
  display window, data window, pixel aspect and frame numbers as source; written via OIIO with
  source-display-window metadata.
- Other formats: single-channel gray where the format supports it (TIFF 16-bit, PNG 16-bit, JPEG,
  WebP, JP2, TGA, PNM), RGB-replicated where required (DPX 10/12/16, BMP). Bit depth Auto follows
  the source container's typical depth; explicit overrides validated against the format.
- (M3 optional output modes: `RGBA cutout` = plate/foreground + alpha; `RGB colour matte`.)

---

## 8. Image I/O — any image sequence format

**Library:** OpenImageIO 3.2.x (Apache-2.0; same family Nuke itself uses — Nuke's copies carry a
`_Foundry` suffix so they coexist). vcpkg manifest features: `webp`, `openjpeg`, `gif`, `jpegxl`,
`tools` (plus defaults: OpenEXR, libtiff, libpng, libjpeg-turbo, OpenColorIO, zlib, fmt, robin-map).

### 8.1 Format matrix (planned v1)

| Category | Formats | Read | Write matte | Notes |
|---|---|---|---|---|
| Float HDR | **EXR** half/float (scanline, multi-part, multi-layer, data/display window, ZIP/PIZ/DWA/Zstd), HDR/RGBE | ✅ | ✅ `A`/`Y`/RGB, half or float | flagship path; layer knob (`beauty`, `rgba`, auto) |
| Film | **DPX** (8/10/12/16-bit int, 32/64 f), Cineon | ✅ | ✅ RGB 10/12/16 (matte replicated) | verified per build; 10-bit write is part of the format test |
| High bit depth | **TIFF** (8/16/32 int, 16/32 float, tiled, LZW/ZIP/Deflate), BigTIFF | ✅ | ✅ 16-bit gray default (8/32f supported) | |
| Web / interchange | **PNG** (8/16 gray & RGBA), **JPEG** (8), **TGA** (8), BMP, PNM/PPM/PGM, SGI | ✅ | ✅ | JPEG is lossy → warning in tooltip + log |
| Modern | **WebP** (lossless), **JPEG 2000 / JP2**, **GIF** | ✅ | ✅ (8-bit RGB; writer promotes single-channel mattes) | vcpkg features `webp,openjpeg,gif`. **JPEG XL: not linked in the current vcpkg OIIO build (`JXL NONE`) → optional later** |
| Read-only | PSD (flattened) | ✅ | — | write not supported by OIIO |
| Optional later | camera RAW (libraw), HEIF/AVIF (libheif), movies MP4/MOV/MXF frames (ffmpeg feature) | ✅ | — | different vcpkg feature set; not v1 |
| Out of scope | R3D, ARRIRAW, BRAW (vendor SDKs) | — | — | |

The Diagnostics tab prints the exact read/write extension lists of the loaded OIIO build.

### 8.2 Sequence discovery & frame numbering
- Pattern tokens: `####` (4 digits, any count of `#`), `%04d`, `%d`, printf-style; or a folder +
  extension: scan, strip trailing digits, derive prefix/suffix/padding/number list and range.
- Frame numbers preserved 1:1 in output names (`plate.1001.exr` → `plate_matte.1001.exr`);
  `Frame offset` optional; gaps: default error naming the missing frames, optional `Skip`.
- Output pattern auto-suggestion from the input when left empty.

### 8.3 Colour management
- `Input colour space`: `Auto` → float EXR = scene-linear; integer formats (PNG/JPEG/TGA/TIFF/
  BMP/DPX) = sRGB unless overridden; or any OCIO space from the selected config (studio-config-
  latest by default; includes camera logs, ACEScct, Rec.709, sRGB, Linear …).
- Model input for SAM 3.1 / ViTMatte / MEMatte / BiRefNet guide / PixelMatte: sRGB-encoded 8-bit
  (OCIO transform to sRGB display → clamp). Matte output is linear data; no transform on write.
- CorridorKey plate staging: source → scene-linear EXR half frames (identity for linear EXR;
  OCIO conversion otherwise) fed with `frame_dir_linear=True`.
- OCIO config knob: `studio-config-latest` (default) / `cg-config-latest` / `$OCIO` / custom path.

### 8.4 Format test matrix (M1 acceptance)
Synthetic test shot (2–4 frames, 2K: gradients, hard edges, soft edges, an alpha channel, frame
number stamp) written by our own OIIO code and round-tripped:

`EXR-half RGB` · `EXR-half RGBA` · `EXR-float` · `multilayer EXR (beauty.RGB + depth.Z)` ·
`DPX-10` · `TIFF-16` · `TIFF-32f` · `PNG-16` · `PNG-8` · `JPEG` · `TGA` · `WebP-lossless` ·
`JP2` · `PGM` · `GIF`

Checks per format: names/frame numbers, dimensions + display window, pixel type, matte parity
(after normalising bit depth) against the EXR reference, metadata sanity, and reading every
output back into Nuke 17.1. Run via `rotoist_cli selftest --formats`.

---

## 9. Nuke access, install, isolation, uninstall

### 9.1 What gets created (and nothing else)

| Path | Content | Created by |
|---|---|---|
| `%USERPROFILE%\.nuke\Rotoist\menu.py` | Nodes ▸ Rotoist menu: `Rotoist`, `Bake selected node(s)`, `Refresh diagnostics (selected)`, `Unload CorridorKey`, `Set CorridorKey backend…`, `Presets ▸`, `Clear cache…`, `Open cache folder`, `Open logs`, `About Rotoist…`; all wrapped in try/except + `nuke.tprint("[Rotoist] …")` | installer |
| `%USERPROFILE%\.nuke\Rotoist\rotoist_nuke.py` | helper functions for menu actions only | installer |
| `%USERPROFILE%\.nuke\Rotoist\rotoist_config.json` | program root, cache root, CK backend + python (read-only paths) | installer |
| `~/.nuke/init.py` | one appended marked line: `nuke.pluginAddPath(r'C:/Users/<user>/.nuke/Rotoist')  # Rotoist` (backup `init.py.bak_<timestamp>` first) | installer |
| OFX load path | Option A (preferred): per-user env `OFX_PLUGIN_PATH` pointing at `<program>\dist\ofx` (verified in M0 to be additive — NeatVideo/RSMB/Monsters/Boris still load). Option B (fallback): copy `Rotoist.ofx.bundle` to `C:\Program Files\Common Files\OFX\Plugins\` (UAC) | installer |
| `<program>\dist\ofx\Rotoist.ofx.bundle` | `Contents\Win64\Rotoist.ofx` + required DLLs | build |
| `<program>\engine\ck_worker.py` | CorridorKey worker | repo |
| `<program>\cache\Rotoist\` | job caches, logs (ours only) | runtime |

### 9.2 What is never touched
- `~/.nuke\CorridorKey\` (plugin, config), `~/.nuke\init.py` lines other than our appended marked
  line, `menu.py`, `Cattery`, `NukeSurvivalToolkit`, `comfyui2nuke`, `ToolSets`, preferences.
- `C:\CorridorKey\CorridorKey2.0\` — never written (no weight, env, config or output
  file inside it). All worker outputs/temp go to Rotoist cache dirs.
- Existing OFX bundles in `C:\Program Files\Common Files\OFX\Plugins\` (NeatVideo, RSMB, Monsters,
  BorisFX).
- Guardrail: `scripts\verify_isolation.ps1` compares SHA-256 + mtime of protected files against
  `docs\baseline\snapshot.json`; run at every milestone exit. Baseline captured as first M0 action.

### 9.3 Uninstall
`uninstall_rotoist.ps1` / uninstall menu: remove `~/.nuke\Rotoist`, remove only the marked Rotoist
block from `init.py` (or restore the backup if unchanged since), remove the OFX bundle and the
`OFX_PLUGIN_PATH` entry, optionally the cache folder. CorridorKey and everything else untouched.

---

## 10. Workspace layout

```
<program root>  (C:\Rotoist, renamed from AI_Matte at M4)
├─ BUILD_PLAN.md                 ← this file
├─ docs\
│  ├─ baseline\snapshot.json     ← isolation baseline (hashes of protected files)
│  ├─ FORMATS.md · LICENSES.md · USER_GUIDE.md · INSPIRATION.md (built up during M1–M4)
├─ vcpkg.json · vcpkg-configuration.json (optional) · CMakeLists.txt · CMakePresets.json
├─ third_party\
│  ├─ openfx\include\            ← ASWF OpenFX headers (BSD-3)
│  └─ onnxruntime\               ← pinned ORT C++ SDK (CUDA 12.x build)
├─ src\
│  ├─ core\   io\ (sequence, oiio, ocio) · models\ (ort_env, sam31, sam3, vitmatte, mematte, birefnet, tokenizer)
│  │          refine\ (trimap, hairpass, guide) · post\ · cache\ · jobs\ · worker_ipc\ · util\
│  ├─ cli\    main.cpp (run · selftest · formats · doctor · export-parity)
│  └─ ofx\    Rotoist.cpp · params · render · bake · cache_bridge · CMake target → Rotoist.ofx
├─ engine\ck_worker.py · model_worker.py (M3+)
├─ models\    (downloaded/exported: sam31\, sam3\, vitmatte\, mematte\, birefnet\, pixelmatte\ ; manifest.json ; NOT in git)
├─ nuke\      menu.py · rotoist_nuke.py · rotoist_config.json  (source of the ~/.nuke\Rotoist files)
├─ tools\     refenv\ (uv: torch cu128, transformers, sam3, onnx, onnxruntime-gpu) · export_sam31_onnx.py
│             export_vitmatte_onnx.py · export_mematte_onnx.py · ref_pixelmatte.py · ref_matanyone_e.py
│             gen_format_suite.py · parity_*.py · workerenv\ (uv, M3+: PixelMatte / MatAnyone-E / VideoMaMa++ / LTX)
├─ scripts\   build.ps1 · install_rotoist.ps1 · uninstall_rotoist.ps1 · verify_isolation.ps1 · launch_nuke_rotoist.bat
├─ tests\     format_matrix\ · parity\ · fixtures\ (synthetic EXR test seqs; no user footage)
├─ dist\ofx\Rotoist.ofx.bundle
└─ cache\Rotoist\               (runtime jobs, logs; disposable)
```

---

## 11. Dependencies & build

| Dependency | Version / source | Licence | Use |
|---|---|---|---|
| OpenImageIO | vcpkg `openimageio 3.2.1.2` features `webp,openjpeg,gif,jpegxl,tools` (+ defaults: openexr, opencolorio, tiff, libpng, libjpeg-turbo, zlib, fmt, robin-map). **Installed (M0)** in 13 min → `third_party\vcpkg_installed\x64-windows`: OpenEXR 3.5.5, OCIO 2.6.0, TIFF 4.7.2, PNG 1.6.59, WebP 1.6.0, OpenJPEG 2.5.4, openjph 0.32.0, GIF 6.1.3, fmt 12.2.1; **JXL NONE** (no JPEG XL) | Apache-2.0 | all image I/O + OCIO |
| ONNX Runtime C++ | **1.32.0 win-x64-gpu CUDA 12** (`third_party\onnxruntime\onnxruntime-win-x64-gpu_cuda12-1.32.0`); verified in Nuke 17.1 (providers: TensorRT, CUDA, CPU). **Nuke 17.1 preloads its own `onnxruntime.dll` 1.17.1 → our core is renamed `rotoist_ort.dll` (import lib generated from the DLL exports), delay-loaded and explicitly loaded from the bundle directory by the plugin** (M0 Proof A) | MIT | in-process inference |
| OpenFX headers | ASWF `openfx` (BSD-3), vendored in `third_party\openfx` | BSD-3 | OFX API |
| MSVC / CMake / Ninja / vcpkg | VS 2022 Build Tools 17.14 · CMake 3.31.6 · Ninja · vcpkg 2025-11-19 | — | build |
| Python (uv env, reference only) | 3.12 · torch cu128 · transformers · sam3 · onnx · onnxruntime-gpu | various | ONNX exports, parity references |
| Models (in-process ONNX) | **SAM 3.1** (`facebook/sam3.1`, gated) · SAM 3 base fallback · ViTMatte (`hustvl/…`) · optional MEMatte · optional BiRefNet HR guide | SAM License · MIT code / research weights | in-process inference |
| Models (external workers, M3+) | PixelMatte (`WhiteYC/PixelMatte`, Apache-2.0) · MatAnyone-E (S-Lab NC) · VideoMaMa++ (CC BY-NC, watchlist) · LTX-2.5 Alpha-Gen (LTX-2.x Community) · CorridorKey 2.0 (installed) | mixed — badges in UI | `model_worker.py` / `ck_worker.py` |

Build entry: `scripts\build.ps1` → configures with `CMakePresets.json` (`vs2022-x64`, VS 2022 x64) into
`build\core`, builds targets `Rotoist`, `rotoist_cli` (and dev `ck_probe`) and stages
`dist\ofx\Rotoist.ofx.bundle` with required DLLs (OIIO/OCIO/OpenEXR/Imath/onnxruntime/tiff/png/jpeg/webp/
openjpeg/gif/jxl/zlib/fmt) + `Contents\Resources\Licenses` (vcpkg/ORT/SAM/OCIO/OpenFX licence texts +
`THIRD_PARTY_NOTICES.md`/`LICENSES.md`). `vcpkg_installed` is presupplied under `third_party\`;
`scripts\build.ps1 -Doctor` prints CLI doctor (OIIO/ORT/models), bundle file/DLL/licence counts and installed
loader version.

---

## 12. Inspiration & attribution

| Source | Licence | Take | How |
|---|---|---|---|
| **AIMATTE** (`prudhvi7780/AIMATTE`) | MIT | OFX single-file layout + vendored OFX headers; C++ OFX ↔ local server pattern; Nuke-spawned worker DLL-env sanitisation; SAM 3.1 tracker usage reference; Init-frame + forward/back tracking, correction keys, union crop, 50 % crop padding, per-object colours; **hair two-scale consensus pass**; overlap-blended tiled refiner; optical-flow edge stabilization; Detail Mask (Roto) input; bake cache; pre/post knob set; User Guide tab; installer/notices structure | adapt/copy with MIT attribution |
| **AlphaGenSAM** (`dughogan/nuke-alphagen-ofx`) | MIT | per-user OFX install via `%LOCALAPPDATA%` + `OFX_PLUGIN_PATH`; headless selftest exe for engine round-trip; long-shot chunking; cache beside script; progress + cancel; viewer click/box interaction code (for M3 on-canvas prompts) | adapt/copy with attribution |
| **ST-ROTO** (`suryateja963/ST-ROTO`) | Apache-2.0 | installer discipline: SHA-256 manifest, `%LOCALAPPDATA%`, **marked block in init.py with backup**, repair/rollback/uninstall; proof ORT runs on Nuke's shipped CUDA libs; acceptance/defect/licence registers; native Roto-shape export (future); model export scripts | adapt/copy with attribution |
| **AIFX** (`Dev-Reepost/aifx`) | BSD-3 | OFX ↔ external engine over HTTP + shared EXR staging; per-plugin commercial-use licence table format; sequence-plugin concept | ideas + BSD-3 reuse |
| **Sammie-Roto-Panda** (`lukaszomasta/Sammie-Roto-Panda`) | GPL-3.0 | **ideas only:** OCIO-managed EXR/DPX I/O, EXR export layers, CorridorKey hint-trust guidance (0.75 default, 0.9 clean), window options (8/24/48/80), carry matte, despill, internal resolution, grouping models by licence in UI | no code |
| **CorridorKey 2.0 Nuke plugin + runtime** (installed; `nikopueringer/CorridorKey2.0`) | CC BY-NC-SA 4.0 + terms | **ideas only:** cache-required workflow, Run → progress → Read/Switch, "key starts at", output switching without re-run, Read-node trace to on-disk sequence; runtime API called read-only | no code copied |
| **LiveActionAOV** (`lettidude/LiveActionAOV`) | unclear → ideas only | trimap rule: sure-inside capped at half local thickness; wide unsure band → ViTMatte; whole+parts mattes; Cryptomatte from track IDs (future) | ideas only |
| **ViTMatte-for-Nuke** (`rafaelperez/ViTMatte-for-Nuke`) | MIT | trimap erode/dilate defaults, overscan + bbox handling, fp16 memory tricks, fast vs hair model split | ideas/MIT |
| **ONYX docs** · **MAGIC-ROTO** | commercial / MIT | pipeline order & knob parity; temporal smoothing pass after per-frame matting | ideas only |

`docs\INSPIRATION.md` + `THIRD_PARTY_NOTICES.md` will list every reused file, author and licence.

---

## 13. Milestones & acceptance criteria

### M0 — Baseline, toolchain, de-risking ✅ COMPLETE (24 Dec 2026 · `docs\M0_REPORT.md`)
1. **Baseline snapshot** (`docs\baseline\snapshot.json`): hashes + mtimes of `~/.nuke` protected
   items and CorridorKey backend top level; `verify_isolation.ps1`.
2. vcpkg manifest install (OIIO features above) + ORT C++ SDK (CUDA 12.x) + OpenFX headers; verify
   DLL name coexistence with Nuke 17.1's bundled `*_Foundry` libs (dependency scan).
3. uv `refenv`; download/export ONNX assets into `models\` + `manifest.json`: **SAM 3.1 multiplex set**
   (start from community exports `promc/sam3.1-onnx` / `RamRom/sam3-onnx`, then self-export parity
   from gated `facebook/sam3.1`), SAM 3 base fallback set, ViTMatte S/B export; notes on
   MEMatte / BiRefNet / PixelMatte availability (no integration yet).
4. **Proof A:** minimal `Rotoist.ofx.bundle` test node loads in Nuke 17.1 via `OFX_PLUGIN_PATH`
   and runs an ONNX Runtime **CUDA** session in-process (SAM 3.1 image encoder on one 1008² image);
   record init time, VRAM, and confirm existing OFX plugins still load (NeatVideo/RSMB/Monsters/Boris).
5. **Proof B:** `ck_worker.py` prototype in CK's conda env runs a 4–8 frame linear EXR sequence
   with hint dir through `corridorkey.runtime`; record time + VRAM at 2K and 4K; confirm it writes
   only under our cache and CK backend files unchanged.
6. OIIO capability probe: read/write format list + OCIO config probe.
**Exit:** proofs A+B pass, baseline intact, models in place, no protected file changed.
**Result (24 Dec 2026): ✅ all met — Proof A (SAM 3.1 encoder on CUDA EP in Nuke 17.1: 1.7 s session, 150–235 ms steady-state runs), Proof B (CK worker 2K 8 frames 9.84 s @ 80/40, 4K 4 frames 29.03 s low-VRAM; alpha verified), OIIO 3.2.1.2 + OCIO 2.6.0 probed, models 57 files / 3.66 GB hashed, isolation PASS before & after. Details: `docs\M0_REPORT.md`.**

### M1 — `rotoist_core` + `rotoist_cli` ✅ COMPLETE (24 Dec 2026 · `docs\M1_PROGRESS.md`)
1. I/O module: sequence parser (patterns/folder auto-detect, frame lists, gaps), OIIO reader/writer,
   layer/channel selection, pixel-type handling, metadata/window preservation, OCIO transforms.
2. ORT wrapper: env/session manager (CUDA 12 EP + CPU fallback, fp16, arena limits, error mapping),
   tensor helpers, preprocess (crop/resize/sRGB/normalise), postprocess (mask upsample/hole fill).
3. SAM 3.1: BPE tokenizer (C++), image/language encoder, decoder, interactive prompt decoder,
   **Object Multiplex tracker** (prompt encoder, memory encoder/attention, multiplex decoder, mask
   downsampler; 16-object buckets), prompts (text/box/point/mask), tracking forward/backward,
   keyframe re-track, union crop. SAM 3 base kept as fallback path.
   *M0 finding:* the public SAM 3.1 ONNX set (promc) covers interactive + mask-seeded tracking only
   (no text/language graphs) → build the text-prompt path on the already-downloaded SAM 3 base fp16
   set, and add SAM 3.1 text graphs via self-export from public `Comfy-Org/sam3.1` fp16 or gated
   `facebook/sam3.1` when convenient.
4. Trimap generator (+ thickness rule; BiRefNet guide hook), ViTMatte runner (crop/tiling/overlap/fp16), hair pass.
5. Post ops (guided filter, feather, grow/shrink, levels, binarize, sprinkle/hole cleanup, temporal
   smooth), matte combine.
6. `rotoist_cli run | selftest | formats | doctor`; **format matrix test** (§8.4); **parity tests**
   vs Python reference (SAM 3.1 masks IoU ≥ 0.98 on fixtures; ViTMatte alpha max-abs-diff ≤ 1/255).
**Exit:** CLI turns synthetic 2K EXR sequence + text/box/point prompt into matte sequences in all
test formats; parity thresholds met; timings logged.
**Result (24 Dec 2026): ✅ all met — `scripts\m1_selftest.py` PASS 6/6 (doctor · 12-format matrix · tokenizer 8/8 ·
SAM 3 text mask IoU 0.9986 · 2K pipeline IoU 0.9737 @ 9.0 s CUDA · hair pass IoU 0.9745 @ 11.9 s); 4K tiled run
10.78 s (IoU 0.938–0.943); details in `docs\M1_PROGRESS.md`.**

### M2 — Rotoist OFX node + Nuke access ✅ COMPLETE (24 Dec 2026 · `docs\M2_REPORT.md`)
1. `Rotoist.ofx`: knobs (§6: 59 OFX knobs on 7 tabs), render (sequence + clip modes), async Bake + Auto
   bake, in-process refiner paths (ViTMatte incl. hair pass + BiRefNet guide; MEMatte deferred), job-hash cache,
   status/progress, logs, diagnostics tab.  *M2 note: Refiner mode popup has ViTMatte / None; CorridorKey
   entries arrive with M2.5.*
2. Sequence mode writes final matte via OIIO directly (EXR A/Y/RGB, bit depth, compression, offset); clip mode
   returns matte in node output (RGBA, RGB=A=matte); Mask clip on the optional 2nd input (clip mode).
3. Install pieces: `dist\ofx\Rotoist.ofx.bundle` (40 files, 462.3 MB), `~/.nuke\Rotoist\{menu.py,
   rotoist_nuke.py, rotoist_config.json}`, init.py marked line + backup, `install_rotoist.ps1` /
   `uninstall_rotoist.ps1` / `verify_isolation.ps1`; OFX_PLUGIN_PATH additive works (CommonFiles fallback option).
4. **Acceptance in Nuke 17.1:** ✅ Nodes ▸ Rotoist ▸ Rotoist appears (GUI launch verified); text prompt tracks and
   bakes matte EXR in sequence mode; clip mode renders matte via Write; existing tools unchanged (snapshot clean);
   one EXR, PNG, DPX, TIFF sequence tested in and out.
**Result (24 Dec 2026): ✅ all met — Nuke headless suite 20/20 (`scripts\m2\nuke_m2_tests.py`), resume PASS
(5 computed, 3 cached), `verify_m2.py` 12/12 (EXR 0.9745, text 0.9658, PNG/DPX/TIFF 0.973–0.977, clip 0.973,
mask clip 0.990, resume 0.986), GUI installed test 4/4 (`nuke_gui_installed_test.py`), isolation PASS; core fixes:
SAM 3 text zero-detection crash, CUDA arena strategy + SAM 3 text VRAM release. Details: `docs\M2_REPORT.md`.**

### M2.5 — CorridorKey 2.0 refiner + green-screen mode ✅ COMPLETE (24 Dec 2026 · `docs\M25_REPORT.md`)
1. `ck_worker.py` production version: JSON-lines protocol with ids, persistent model load, progress monitor
   (output-file count), effective-config + VRAM stats in results, idle shutdown, `selftest`; stdout hygiene.
2. Staging module: `<job>/ck/{plate (linear EXR half RGB), hint (single-channel Y half EXR), out, tmp}` with
   `.done` markers, index→frame mapping, merge + post into the alpha cache, cleanup (Keep intermediates keeps it).
3. Node `Refiner = CorridorKey` / `ViTMatte → CorridorKey`; CK tab (`Hint quality` 0.75, `Carry hint`,
   `Window` Auto/8/24/48/80, `Low VRAM` Auto/On/Off, `Internal resolution`, `Backend folder`, `Unload CorridorKey`,
   `Worker`); `Unload CorridorKey` / `Set CorridorKey backend...` menu; auto-unload ORT sessions before CK and
   NVML-based idle-worker unload before ORT stages (reload lazily).  *M2.5 note: CorridorKey modes are sequence
   mode only; clip mode rejects them with a clear status.*
4. Green-screen mode: `Prompt = None (CK green screen)` → CK without hints (mask stage skipped); SAM 3.1
   first-frame/per-frame hint via any normal prompt as before.
5. **Acceptance:** ✅ synthetic green-screen shot + `bus_move`: text prompt → SAM 3.1 → CK hint → alpha matte EXR
   (+cache); A/B vs ViTMatte; 2K and 4K timing/VRAM recorded; snapshot clean.
**Result (24 Dec 2026): ✅ all met — M2.5 headless suite 11/11 (`scripts\m25\nuke_m25_tests.py`), verify_m25.py 8/8
(CK 2K hint IoU 0.9947/SAD 0.0003 vs ViTMatte 0.9176/0.0047; green-screen 0.9935; ViTMatte→CK 0.9939/0.9928; 4K
0.9950; bus text→SAM→CK 0.9692; unload/reload 0.954); 2K 8f SAM→CK 30.7 s fresh (CK 8.88 s; M0 9.84 s), green-screen
8f 8.4 s (CK 7.65 s), 4K 4f 34.1 s (CK 25.7 s, auto_vram → 80/40 low_vram=True, peak 5410 MB); suite peak GPU
12.5 GB; M2 regressions all PASS; isolation PASS. Details: `docs\M25_REPORT.md`.**

### M3 — Quality, features, polish ✅ COMPLETE (24 Dec 2026 · `docs\M3_REPORT.md`)
- **Ultra refiner pilot:** `model_worker.py` + PixelMatte (PRX-7B / HiDream-8B, Apache-2.0) behind
  `Refiner mode = PixelMatte (Ultra)`; benchmark quality, time and VRAM on the 16 GB card
  (bf16 / offload / fp8); ship only if it is usable, otherwise document as parked.
  *Result: **parked** — official README requires ≈16 GB VRAM (PRX-7B 1024²) / ≈18 GB (HiDream-8B 2048²); weights
  14.0 / 15.2 GB bf16; no headroom on this 16 GB card alongside desktop/Nuke/CK; no fp8/offload path provided.
  `model_worker.py` adapter is the revisit point on ≥24 GB.*
- **Guide:** optional BiRefNet HR-matting "sure-region" guide for the trimap (thin/hard objects);
  toggle in Refiner group; benchmark A/B on hair/pole fixtures.
  *Result: toggle already shipped (M1/M2); bake-off: neutral on the smooth synthetic plate (IoU/GT 0.9145 vs 0.9168)
  and ~4× slower (48.5 s vs 9.6 s); stays optional/off.*
- **Temporal options (watchlist, external workers):** `model_worker.py` adapters for MatAnyone-E
  (fast people temporal mode, non-commercial) and VideoMaMa++ (wire in as soon as code + weights
  are released, non-commercial); optional LTX-2.5 Alpha-Gen generative alpha mode. All with
  licence badges and off by default.
  *Result (HF check 24 Dec 2026): MatAnyone-E not public (only MatAnyone/MatAnyone2); VideoMaMa++ not released
  (only VideoMaMa base); LTX-2.5 Alpha-Gen released 28 Sep 2026 (`Lightricks/LTX-2.5-22b-IC-LoRA-Alpha-Gen`).
  Adapters deferred (backlog/M4+); licence badges documented.*
- MEMatte ONNX spike only if cheap (documented fallback: tiled ViTMatte / PixelMatte); deprioritised.
  *Result: skipped (deprioritised; fallbacks tiled ViTMatte / CorridorKey in place).*
- box/point/mask prompts incl. Roto clip input · correction keys · Detail Mask · optical-flow edge
  stabilization · optional RGBA/cutout + despill outputs · optional Read-node trace for clip mode CK ·
  optional whole+parts mattes · more OIIO features (ffmpeg movies, libraw/heif) if wanted.
  *Result: delivered **multi-object prompts up to 16 (`Objects` list, union matte)**, **RGBA cutout output** (sequence
  + clip mode, EXR/PNG/TIFF/TGA/WebP) with **CorridorKey cutout + `Despill`**, **post ops** (Guided filter,
  Remove sprinkles, Fill holes, Temporal smooth), **OCIO** (bundled ACES 2.0 studio config, `Input OCIO space`,
  `OCIO config`, Diagnostics `OCIO`, CLI `ocio list/convert`), VRAM-aware CK worker unload for ViTMatte jobs.
  Deferred backlog: correction keys, crop mode, optical-flow edge stabilization, Read-node trace, whole+parts
  mattes, clip-mode multi-object, ffmpeg/libraw/heif OIIO features.*
- Quality bake-off on a real shot: `SAM3.1→CK` vs `SAM3.1→ViTMatte` vs `SAM3.1→PixelMatte (Ultra)` vs
  ONYX-style baseline; tune defaults (hint quality, trimap erode/dilate, hair pass on/off).
  *Result: bake-off on synthetic 2K plate vs analytic GT (no user footage available): CK+hint IoU 0.9947 / SAD 0.0003,
  CK green 0.9935, ViTMatte 0.9176, ViTMatte+guided filter 0.9223, SAM mask 0.9040; defaults kept / documented.*
**Result (24 Dec 2026): ✅ delivered — M3 headless suite 14/14, verify_m3 12/12 (multi-object union 0.9177 / CK
multi cutout alpha 0.9960 / despilled FG RGB err 0.005–0.041 / PNG+clip cutout / sprinkles+fill holes exact /
guided filter 0.9787 / temporal / OCIO ACEScct roundtrip 5.5e-7), suite peak GPU 12.7 GB; regressions M2.5 11/11+8/8,
M2 20/20+12/12, M1 6/6, GUI 4/4, isolation PASS. Details: `docs\M3_REPORT.md`.**

### M4 — Packaging ✅ COMPLETE (24 Dec 2026 · `docs\M4_REPORT.md`, Rotoist 1.0.0)
`install_rotoist.ps1` (bundle placement, loader folder, init.py marked line, model download with
checksums, CK backend auto-detect, doctor), uninstall, README, USER_GUIDE, FORMATS, LICENSES,
example `.nk`, presets; folder rename `AI_Matte → Rotoist`; clean-machine install/uninstall test.
**Result: ✅ delivered (v1.0.0)** — folder renamed to `C:\Rotoist`; version 1.0.0 across CMake/ofx/CLI/
loader/installer/config; portable CLI program-root discovery; `tools\fetch_models.py` (SHA-256 verify/download/
repair, local-export hints; 13/13 tests + real HF download); installer `-DownloadModels`/`-VerifyModels`/CK
auto-detect/OFX path migration/doctor; clean install/update/migrate/uninstall + CommonFiles test 19/19; bundle 80
files / 463.3 MB with `Contents\Resources\Licenses` (40 licence files); README + docs (USER_GUIDE, FORMATS,
LICENSES, INSPIRATION, THIRD_PARTY_NOTICES) + 6 node presets/menu submenu + `examples\Rotoist_example.nk` +
`CMakePresets.json`/`scripts\build.ps1 -Doctor`; M4 Nuke suite 14/14, verify_m4 PASS, GUI 5/5, full regressions
M1/M2/M2.5/M3 PASS, isolation PASS.

### M5 — Simple workflow ✅ COMPLETE (24 Dec 2026 · `docs\M5_REPORT.md` · Rotoist 1.1.0)
User-driven redesign: retire the complex node UI; simple cache-folder-first workflow (CorridorKey 2.0 Nuke UX pattern
studied for ideas only). Deliverables: Python Group node `nuke\rotoist_simple.py` with hidden OFX engine; PySide6
Selector `nuke\rotoist_selector.py` (auto-detect/click/box, labels/types, Combined/Separate/Both, green-screen
detection, Step 2 quality + auto plan); analysis helper `engine\rotoist_analysis.py` (SAM 3.1 CUDA proposals/segments,
mask cleanup/metrics, optional MobileNetV3-Small classifier, green-screen); planner `nuke\rotoist_plan.py`
(Draft/Standard/Hero rules per category/metrics/sequence/CK availability); cache outputs and `combine-mattes` CLI;
preview Read/Switch + Create Reads; engine `Cancel bake`/`Release models`; classifier model + export + manifest/fetch;
loader/installer updates (all `nuke\*.py`, cli/python_tools config, classifier doctor).
**Result: ✅ delivered (v1.1.0)** — planner **21/21**, analysis helper **11/11**, selector backend **14/14**, CLI
combine **4/4**, Nuke headless M5 suite **25/25**, verify_m5 **10/10**, GUI selector test **6/6**, menu test pass,
clean install **19/19** (1.1.0, 73-file manifest), isolation PASS. Dev bundle `dist\ofx_test` carries v1.1.0 binary;
installed bundle sync is pending only because a user NukeX session kept `dist\ofx` locked during the build (see M5
report §4.8). Full detail: `docs\M5_REPORT.md`, plan/review `docs\M5_PLAN.md`.

---

## 14. Risks & mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| ORT CUDA 12 EP DLL/version clash inside Nuke 17.1 | In-process inference fails | Pin CUDA 12.8/cuDNN 9 ORT build; reuse Nuke's loaded CUDA DLLs; M0 proof A before C++ work; fallback = helper engine process (`rotoist_engine.exe`) via IPC (architecture already isolates core code) |
| OIIO/OCIO/OpenEXR DLL name clash with Nuke | Load failure | Foundry DLLs carry `_Foundry` suffix; scan imports in M0; load our DLLs from bundle dir with explicit search path / delay-load |
| SAM 3.1 multiplex tracker C++ port / ONNX export gaps | Schedule | Community exports (`promc/sam3.1-onnx` tracking plan, `RamRom/sam3-onnx` bundle) + self-export parity; **SAM 3 base 8-graph fallback** (wkentaro reference) keeps M1 moving; parity tests; CLI-first; text+box/point before mask prompt |
| PixelMatte (Ultra) 14 GB checkpoint on 16 GB VRAM | OOM / too slow → not shippable on this card | External worker, benchmark in M3 before promising; bf16/fp8/offload options; ViTMatte stays default; park if unusable (24 GB+ card or offload needed) |
| VideoMaMa++ code+weights still under review; MatAnyone-E / LTX Alpha non-commercial and heavy | Watchlist items can't ship in v1 | Adapter-only planning; add when released; licence badges; never default |
| MEMatte ONNX export fails (detectron2 custom ops) | Feature gap | **Deprioritised** — optional spike only; fallback = tiled ViTMatte (4K) / PixelMatte pilot / worker mode |
| CorridorKey worker spawn from Nuke inherits Nuke DLL dir (`c10.dll` 1114) | CK won't start | Strip PATH/DLL env, cwd = CK backend, offline env, per M0 test |
| Clip mode + external workers not possible in v1 | UX limit | CK (and PixelMatte/other workers) require sequence mode (or M3 Read-node trace); clip mode covers in-process ViTMatte (and MEMatte if present) |
| 16 GB VRAM contention (SAM 3.1 + CK + Nuke) | OOM | Sequential stages; unload ORT sessions before CK / workers; CK `auto_vram`/low-VRAM windows; 4K chunking; single job at a time |
| 4K / long-shot stage disk usage | Disk full | Staging cleanup by default, cache size cap/clear, disk space pre-check |
| Time: C++ SAM 3.1 + tracker + CK integration is a large build | Slip | M0 proofs tiny; CLI-first; SAM 3 base fallback if 3.1 export blocks; borrow MIT/Apache scaffolds; phase features; stop at each milestone with working deliverable |
| Model licence confusion | Legal | Licence labels in UI; `docs\LICENSES.md`; personal/research scope; no GPL/CC-BY-NC-SA code copied |
| OFX_PLUGIN_PATH not additive in Nuke 17.1 | Existing OFX plugins lost | M0 test with env only; fallback copy to Common Files OFX dir (adds only our bundle) |
| vcpkg OIIO build time/failure | M0 delay | Use VS-bundled vcpkg, start build early; OIIO is in vcpkg main port with Windows support |

---

## 15. Testing strategy

- **Unit**: sequence parser, tokenizer, trimap, post ops, colour transforms, cache hashing.
- **Parity**: SAM 3.1 masks & ViTMatte alpha vs Python reference on fixed fixtures (thresholds in M1; SAM 3 base fallback checked against the same fixtures).
- **Format matrix**: §8.4 via `rotoist_cli selftest --formats`; Nuke Read verification of outputs.
- **End-to-end fixtures** (`tests\fixtures\`): synthetic 2K 8-frame EXR sequences (textured subject,
  soft edge, thin elements) + generated matte references; no user footage committed.
- **Nuke acceptance**: manual checklist per milestone (menu presence, render, bake, viewer, Write).
- **Isolation**: `verify_isolation.ps1` at every milestone exit vs `docs\baseline\snapshot.json`.
- **Performance log**: per-stage timings (SAM 3.1 detect, track per frame, ViTMatte per frame, CK job,
  optional worker jobs, I/O) written to the job manifest; reported at M1/M2.5/M3.

---

## 16. Licensing & compliance

- **Rotoist code**: personal/research project (own licence to be chosen later if shared).
- **SAM 3.1 (primary) / SAM 3 (fallback) weights & code**: SAM License — free, royalty-free,
  commercial use allowed with conditions (no military/ITAR/surveillance, notice kept); HF gated
  (`facebook/sam3.1`, `facebook/sam3` — request access + `hf auth login`); redistribution carries
  the SAM License. Community ONNX exports inherit the same licence, experimental.
- **ViTMatte**: MIT code; checkpoints trained on Composition-1k / Distinctions-646 (research-only
  datasets reported) → label “Research weights”.
- **MEMatte**: MIT code; trained on Composition-1k / AIM-500 → “Research weights”.
- **PixelMatte (Ultra, M3 optional)**: code **and weights Apache-2.0** (PRX-7B / HiDream-8B;
  backbones MIT / Apache-2.0) — commercial-friendly, but heavy; external worker only.
- **BiRefNet HR guide (M3 optional)**: MIT code; matting weights trained on research datasets →
  “Research weights”; guide only.
- **MatAnyone-E (M3 optional)**: S-Lab License 1.0 — non-commercial only; badge in UI.
- **VideoMaMa++ (watchlist)**: CC BY-NC 4.0 — non-commercial; not yet released (code + weights
  under review).
- **LTX-2.5 Alpha-Gen (M3+ optional)**: LTX-2.x Community Licence (commercial under the revenue
  threshold; larger orgs need a Lightricks licence); not bundled.
- **CorridorKey 2.0**: Corridor Key Licence (CC BY-NC-SA 4.0 + terms) — OK for personal/research,
  output footage is the user's; not redistributed with Rotoist; only called read-only.
- **OIIO / OCIO / OpenEXR / ONNX Runtime / OpenFX headers**: Apache-2.0 / BSD-3 / MIT — bundle
  notices in `THIRD_PARTY_NOTICES.md` and OFX bundle `Contents\Resources\Licenses\`.
- **GPL (Sammie family) and CC BY-NC-SA (CorridorKey) code**: never copied into Rotoist.
- **Other projects' ideas**: credited in `docs\INSPIRATION.md`.

---

## 17. Deferred / out of scope for v1

- Interactive on-canvas prompt drawing (viewer overlays) — M3+ (AlphaGenSAM-style click/box code
  available as MIT reference); v1 = numeric knobs + Roto/mask clip + text.
- Resolve / Fusion / Flame / Natron; macOS/Linux builds (core/OFX portable, Windows first).
- Optional external-worker refiners beyond the v1 critical path: **PixelMatte Ultra** (M3 pilot),
  **MatAnyone-E**, **VideoMaMa++** (when code + weights are released), **LTX-2.5 Alpha-Gen**
  generative mattes — all non-default, licence-badged, behind `model_worker.py`.
- MatAnyone 2 / VideoMaMa (v1) refiners (non-commercial; possible future options).
- Video-file input (OIIO ffmpeg feature) and camera RAW/HEIF (optional later).
- Native Nuke Roto-shape export, Cryptomatte output, whole+parts mattes (later ideas).
- Public distribution / trademark & name clearance before any release.

---

## 18. References

- ONYX Ai Matte (commercial parity target): https://onyxofx.com · docs https://onyxofx.com/docs/
- SAM 3 / 3.1: https://github.com/facebookresearch/sam3 · https://huggingface.co/facebook/sam3 ·
  **SAM 3.1**: https://huggingface.co/facebook/sam3.1 · release notes
  https://github.com/facebookresearch/sam3/blob/main/RELEASE_SAM3p1.md (Object Multiplex, 27 Mar 2026)
- SAM 3 / 3.1 ONNX exports & runtime references: https://github.com/wkentaro/sam3-onnx ·
  https://huggingface.co/wkentaro/sam3-onnx-models-v0.7.0 · https://huggingface.co/RamRom/sam3-onnx ·
  **SAM 3.1 ONNX**: https://huggingface.co/promc/sam3.1-onnx (interactive + tracking plans),
  https://huggingface.co/Comfy-Org/sam3.1 · TensorRT/ONNX decomposition writeup:
  https://github.com/pfmephisto/ReUseX/blob/main/docs/sam3.1-tensorrt.md
- ViTMatte: https://github.com/hustvl/ViTMatte · https://huggingface.co/hustvl/vitmatte-small-composition-1k
- **PixelMatte (Ultra, Apache-2.0)**: https://github.com/White-YC/pixelmatte ·
  https://huggingface.co/WhiteYC/PixelMatte · https://arxiv.org/abs/2611.34929
- **BiRefNet (guide)**: https://github.com/ZhengPeng7/BiRefNet · https://huggingface.co/ZhengPeng7/BiRefNet_HR-matting ·
  BiRefNet-V2 (weights pending general training): https://github.com/ZhengPeng7/BiRefNet-V2
- **MatAnyone-E (fast temporal, NC)**: https://github.com/Shuyun-Wang/MatAnyone-E · https://arxiv.org/abs/2610.35724
- **VideoMaMa++ (watchlist, CC BY-NC)**: https://github.com/cvlab-kaist/VideoMaMa-PlusPlus · https://arxiv.org/abs/2610.26857
- **LTX-2.5 Alpha-Gen IC-LoRA**: https://huggingface.co/Lightricks/LTX-2.5-22b-IC-LoRA-Alpha-Gen ·
  https://huggingface.co/Lightricks/LTX-2.5
- MEMatte: https://github.com/linyiheng123/MEMatte
- CorridorKey 2.0: https://github.com/nikopueringer/CorridorKey2.0 · installed at
  `C:\CorridorKey\CorridorKey2.0` (commit `485f5e9`)
- AIMATTE (MIT): https://github.com/prudhvi7780/AIMATTE
- AlphaGenSAM (MIT): https://github.com/dughogan/nuke-alphagen-ofx
- ST-ROTO (Apache-2.0): https://github.com/suryateja963/ST-ROTO
- AIFX (BSD-3): https://github.com/Dev-Reepost/aifx
- Sammie-Roto-Panda (GPL-3.0, ideas only): https://github.com/lukaszomasta/Sammie-Roto-Panda
- ViTMatte-for-Nuke (MIT): https://github.com/rafaelperez/ViTMatte-for-Nuke
- LiveActionAOV (ideas only): https://github.com/lettidude/LiveActionAOV
- OpenImageIO: https://github.com/AcademySoftwareFoundation/OpenImageIO (vcpkg 3.2.1.2)
- ONNX Runtime CUDA EP requirements: https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html
- OpenFX headers: https://github.com/AcademySoftwareFoundation/openfx

---

*End of plan. Next action: M0 step 1 — baseline snapshot, then toolchain + the two proofs.*
