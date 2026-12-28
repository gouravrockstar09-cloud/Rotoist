# Rotoist — M4 Report (Packaging · v1.0.0)

Date: 24 Dec 2026 · Plan: v1.5.0 · Status: **M4 COMPLETE** (product **v1.0.0**, plugin version `1.0.0`)
Isolation: `verify_isolation.ps1 -AllowPlanned` **PASS** · Loader/installer/config **1.0.0**
Program root: **`C:\Rotoist`** (renamed from `C:\AI_Matte` in M4)
Bundle: `dist\ofx\Rotoist.ofx.bundle` — **80 files, 463.3 MB** (40 Win64 files: `Rotoist.ofx` + 39 DLLs; 40 licence files under `Contents\Resources\Licenses`).

M4 closes the product packaging milestone: the program folder is renamed, the product is versioned **1.0.0** end to end,
the installer/uninstaller is a complete clean-machine flow with model verification/fetching, CorridorKey auto-detection,
OFX path migration and a doctor, and the product documentation, presets, example Nuke script and bundled licence
notices are shipped.

| Area | Result |
|---|---|
| Folder rename | `C:\AI_Matte` → `C:\Rotoist`; active sources/scripts/configs/docs updated; historical M0–M3 reports re-rooted |
| Version bump | **1.0.0** in `CMakeLists.txt` (`ROTOIST_VERSION`), `engine.h`/`Rotoist.cpp`, CLI doctor, `nuke\rotoist_config.json`, installer/loader state, docs |
| Portable paths | CLI derives program root from executable (`defaultProgramRoot()`); no hardcoded dev root in CLI; node/loader read config; `models\manifest.json` roots updated |
| Installer | version 1.0.0, CorridorKey auto-detect, OFX `OFX_PLUGIN_PATH` migration from previous config, `-DownloadModels`, `-VerifyModels`, built-in **doctor** summary |
| Model manager | `tools\fetch_models.py`: SHA-256 verify/download/repair/quick check, hosted Hugging Face sets, local-export reporting, required-file list synced with CLI doctor; tests **13/13** + real HF smoke |
| Clean install test | **19/19** checks (fresh `.nuke`, custom existing `init.py` + unrelated file, UserEnv + CommonFiles, idempotent re-install, OFX entry migration, byte-identical uninstall, env restore) |
| Docs | `README.md`, `docs\USER_GUIDE.md`, `docs\FORMATS.md`, `docs\LICENSES.md`, `docs\INSPIRATION.md`, `THIRD_PARTY_NOTICES.md`, `licenses\` (38 files) |
| Example `.nk` | `examples\Rotoist_example.nk` (Read_Plate → Rotoist1 → Write_Matte, placeholder paths, Box prompt); loads + renders/exports 2 frames via Write (Auto bake) in 8.4 s |
| Presets | 6 node presets in `presets\*.json` + **Nodes ▸ Rotoist ▸ Presets** menu submenu; apply tested in headless + GUI |
| Build tooling | `CMakePresets.json` (`vs2022-x64`, `release`, `release-ofx`, `release-cli`) + `scripts\build.ps1` (configure/build, `-Clean`, `-Doctor`, `-Targets`) |
| Bundle notices | `Contents\Resources\Licenses\` = `THIRD_PARTY_NOTICES.md`, `LICENSES.md`, vcpkg copyright files, ONNX Runtime LICENSE + ThirdPartyNotices, SAM licence copies, OCIO-Config-ACES + OpenFX licences |
| Headless Nuke M4 suite | **PASS 14/14** (`scripts\m4\nuke_m4_tests.py`) |
| M4 verification | **PASS 25/25** (`scripts\m4\verify_m4.py`) |
| Regressions | M1 6/6 · M2 20/20 (+resume, verify 12/12) · M2.5 11/11 (verify 8/8) · M3 14/14 (verify 12/12) · GUI **5/5** · isolation PASS |

---

## 1. Rename and version 1.0.0

- The folder was renamed on 24 Dec 2026 after freeing the leftover `browse.exe` helper handle (and moving the
  OpenCode session out of the directory); `C:\AI_Matte` no longer exists.
- All active references (`src\`, `scripts\`, `tools\m0|m3|m4`, `nuke\`, `presets\`, `examples\`, core docs,
  `models\manifest.json` roots) use `C:/Rotoist`. Historical M0–M3 reports carry the current program path
  with a note in `BUILD_PLAN.md` §2.1.
- Version string single source: root `CMakeLists.txt` (`project(Rotoist VERSION 1.0.0)`) defines
  `ROTOIST_VERSION="1.0.0"` for all targets; `engine.h` uses it for `kRotoistVersion`; `Rotoist.cpp` diagnostics
  show `Rotoist 1.0.0 (M4) · com.vfxtoolset.rotoist`; CLI `doctor` prints `Rotoist CLI 1.0.0 (M4)`; config/installer/
  state (`nuke\rotoist_config.json`, `scripts\install_rotoist.ps1`) are at 1.0.0.
- Old CMake cache pointed at `AI_Matte`; `build\core` was reconfigured from scratch via the new presets and rebuilt
  cleanly (`Rotoist.ofx`, `rotoist_cli.exe`, `rotoist_core.lib`).
- CLI portability: `defaultProgramRoot()` walks up from the executable until `engine\ck_worker.py` or `config\ocio`
  is found (dev layout `build\core\bin\Release`; packaged layout works too), then uses `<root>/models` and
  `<root>/cache/Rotoist/m1/format_test`. No dev root is compiled into the CLI. The OFX plugin already resolved paths
  from `rotoist_config.json` / module location.

## 2. Installer, doctor and uninstaller

`scripts\install_rotoist.ps1` (v1.0.0) still writes only Rotoist-owned items:

- loader folder `%USERPROFILE%\.nuke\Rotoist` (menu.py, rotoist_nuke.py, rotoist_config.json, install_state.json,
  backups\init.py.bak_*), one marked line in `~/.nuke\init.py`, user `OFX_PLUGIN_PATH` entry (or `-OfxMode
  CommonFiles` copy).
- **CorridorKey auto-detect** (read-only, overridable with `-CKBackend`): `ROTOIST_CK_BACKEND` env → previous config
  → `C:\CorridorKey\CorridorKey2.0` → sibling `CorridorKey\CorridorKey2.0` → `%USERPROFILE%\...` →
  `C:\CorridorKey\...` → shallow parent scan; validates `corridorkey/runtime.py` and locates conda python
  (`_conda\envs\corridorkey\python.exe`, `_conda\python.exe`, or first env). Missing CK is a warning, not a failure.
- **OFX entry migration**: reads the previous config's `ofx_dir`; if different (e.g. after the folder rename),
  removes that stale entry from user `OFX_PLUGIN_PATH`, keeps all unrelated entries and adds the new path once.
  The marked `init.py` line is normalised to the current loader path; other lines untouched, original backed up.
- **`-DownloadModels`** calls `tools\fetch_models.py --download` (fails with clear instructions if local-export files
  are missing); **`-VerifyModels`** calls `--verify --files all` (full SHA-256 audit). Default install runs a fast
  presence+size check.
- **Doctor** at the end: bundle + DLL count, loader files, exact init marker, OFX load path, OCIO config, required
  model files (15/15), CorridorKey backend/python/worker. Core failures exit non-zero; warnings still
  `doctor: PASS (N warning(s))`.
- Real update from the old install migrated the user env
  `...OFX_PLUGIN_PATH migrated C:/AI_Matte/dist/ofx -> C:/Rotoist/dist/ofx`, kept
  `init.py already present`, and reported `doctor: PASS` all 7 items ok.

### 2.1 Clean install / update / uninstall test — PASS 19/19

`scripts\m4\clean_install_test.ps1` uses a temporary `.nuke` + temp CommonFiles folder and snapshots/restores the real
user `OFX_PLUGIN_PATH` in `finally`:

| Group | Checks |
|---|---|
| C1 clean UserEnv install (`-VerifyModels`) | exits 0; doctor PASS + v1.0.0; loader files; config version/root/models/OFX/auto-detected CK+python; `init.py` original 3 lines preserved + exactly 1 marker pointing at temp loader; backup has original bytes; user OFX env gains new path once and keeps baseline entry; unrelated marker file untouched; full manifest verification `71 ok` in 3.8 s |
| C2 idempotent re-install | exits 0; OFX env unchanged; `init.py` unchanged; no extra backup; reports `init.py already present` / `OFX already contains` |
| C3 OFX path migration | temp config `ofx_dir` and user env set to old path + new + baseline → re-install removes old entry, new appears once, baseline kept, output reports `migrated` |
| C4 uninstall | exits 0; loader removed; `init.py` byte-identical to original (76 bytes); unrelated file hash unchanged; user env restored to baseline; second uninstall reports nothing to remove |
| C5 CommonFiles mode | bundle copied to temp CommonFiles folder incl. `Contents\Resources\Licenses\THIRD_PARTY_NOTICES.md`; user env untouched; uninstall removes copied bundle |

## 3. Model verification / download (`tools\fetch_models.py`)

New stdlib-only Python tool (any Python 3.8+; installer prefers `tools\refenv\Scripts\python.exe`):

- Reads `models\manifest.json` (4 sets, 71 files, sizes + SHA-256). **Required runtime files = 15**, kept in sync
  with `src\cli\main.cpp` doctor:
  - sam31 (7): `onnx/encoder-fp16-1008.onnx`, `interactive-1008.onnx`, `encoder-fp16-504-tracking.onnx`,
    `tracking-seed.onnx`, `tracking-step.onnx`, `tracking-step-fixed.onnx`, `weights/backbone-fp16.bin`
  - sam3 (4): `sam3_image_encoder_fused_fp16.onnx`, `sam3_language_encoder_fp16.onnx`, `sam3_decoder_fp16.onnx`,
    `bpe_simple_vocab_16e6.txt`
  - vitmatte (2): `vitmatte-small.onnx`, `vitmatte-base.onnx`
  - birefnet (2): `birefnet_hr_matting_1024.onnx`, `birefnet_hr_matting_1024.onnx.data`
- **Hosted sets** download from Hugging Face `resolve/main` URLs derived from each manifest `repo` (+ generic HTTP
  repo bases for mirrors/tests); `.part` file → size/SHA-256 verification → atomic replace. Corrupt existing files
  (hash or size mismatch) are re-downloaded. Failures remove `.part` and never leave bad files. Network retries.
- **Local exports** (`vitmatte\*.onnx`, `birefnet\*.onnx` + `.data`) are not hosted with matching checksums; tool
  reports `NEEDS_EXPORT` with the export script hint (`tools\export_vitmatte_onnx.py` / `export_birefnet_onnx.py`).
- Flags: `--verify` (default) / `--download`, `--files required|all`, `--set NAME` (repeatable), `--only RELPATH`,
  `--quick` (presence+size), `--manifest/--models-dir`, `--timeout/--retries`, `--verbose`.
- **Tests `scripts\m4\test_fetch_models.py` — PASS 13/13** against a local HTTP server: missing verify fails; verify
  does not write; download saves exact bytes and rejects tampered file (SHA mismatch, no residue); targeted verify;
  same-size corruption detected by hash; re-download repairs; verify after repair; `--quick` vs full hash; local
  export `NEEDS_EXPORT` on verify/download with no download attempt; unknown set/`--only` path exit 2.
- Real manifest verification: `--verify --files all` → **71 ok, 0 missing, 0 bad** (~3.8 s); real Hugging Face
  download smoke test of `promc/sam3.1-onnx` `.gitattributes` (1519 bytes) → SHA-256 verified PASS.

## 4. Documentation and licences

| File | Content |
|---|---|
| `README.md` | product overview, highlights, requirements, quick start (install/Nuke/CLI), model management, build, layout, isolation, verification table, limitations, licences |
| `docs\USER_GUIDE.md` | install/update/uninstall, menu, full 8-tab knob reference with defaults, prompt workflows (single, multi-object `Objects`, CorridorKey hints/green screen, RGBA cutout, clip mode), presets, models/fetch, CLI commands/flags, performance/VRAM notes, troubleshooting, limitations |
| `docs\FORMATS.md` | exact OIIO 3.2.1.2 input/output format lists, format matrix, matte-only rules (`A`/`Y`/RGB, depths, compression, naming), RGBA cutout rules per format, sequence discovery, colour management/OCIO, verification references |
| `docs\LICENSES.md` | Rotoist own-licence note, bundled runtime libraries and licences, models (SAM License, ViTMatte/BiRefNet research weights), parked MEMatte/PixelMatte, watchlist, CorridorKey external read-only notice, compliance checklist |
| `docs\INSPIRATION.md` | attribution table (AIMATTE MIT adapted patterns; AlphaGenSAM/ST-ROTO/AIFX/etc ideas) |
| `THIRD_PARTY_NOTICES.md` | consolidated notices incl. full AIMATTE MIT text, runtime libs, models, CorridorKey, references |
| `licenses\` (38 files → 40 in bundle with notices) | vcpkg copyright files (30), ONNX Runtime LICENSE + ThirdPartyNotices, OpenFX licence, OCIO-Config-ACES licence, SAM/SAM3/muggled_sam licence copies, README |

`src\ofx\CMakeLists.txt` now stages the licence set into the bundle at
`dist\ofx\Rotoist.ofx.bundle\Contents\Resources\Licenses\`; build doctor reports 40 licence files / 80 bundle files /
463.3 MB. `verify_m4.py` verifies every repo licence file exists in the bundle copy.

## 5. Example script, presets and build tooling

- **`examples\Rotoist_example.nk`** (generated by `tools\m4\make_example_nk.py`): `Read_Plate` (placeholder
  `C:/path/to/plate/plate.####.exr`) → `Rotoist1` (Source Image sequence, Sequence `C:/path/to/plate/plate.####.exr`,
  Custom range 1–24, Prompt Box 0.25..0.75, Reference frame 1, ViTMatte Small + Hair pass, Auto bake on) →
  `Write_Matte` (`C:/path/to/render/plate_matte.####.exr`, EXR RGBA). Paths are placeholders the user retargets to
  their plate.
- **Presets** (`presets\*.json`, 6): Fast 2K - ViTMatte Small; Hero hair - ViTMatte Base + guide; CorridorKey - SAM
  mask hint; CorridorKey - ViTMatte hint; Green screen cutout - CorridorKey; Multi-object cutout - CorridorKey.
  Keys are OFX/Nuke knob names (spaces→underscores). Loader adds `Presets` submenu
  (`nuke\menu.py`, `rotoist_nuke.py`: `list_presets`, `apply_preset(id, nodes=None)`); custom JSON files are picked
  up from `<program_root>\presets`.
- **Build**: `CMakePresets.json` (configure `vs2022-x64` Visual Studio 17 2022 x64 → `build/core`; build presets
  `release`, `release-ofx`, `release-cli`) and `scripts\build.ps1` (locate CMake, configure with preset, build
  `Rotoist` + `rotoist_cli`, `-Clean`, `-Targets`, `-SkipConfigure`, `-Doctor`/`-DoctorOnly` printing CLI doctor,
  bundle/DLL/licence counts, OIIO/ORT runtime presence and installed loader version). Verified with a clean build
  and `-Doctor`: `Rotoist CLI 1.0.0 (M4)`, OIIO 3.2.1.2, ORT 1.32.0 (TensorRT/CUDA/CPU providers), doctor PASS,
  bundle 80 files 463.3 MB (39 DLLs, 40 licence files).

## 6. Acceptance evidence

Command: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m4\run_acceptance.ps1`
(clean install test → fetch tests + full manifest SHA-256 → Nuke headless M4 suite → verify_m4 → isolation):

```
[m4] clean install/uninstall: PASS                 (19/19)
== M4 fetch_models tests: PASS (13/13) ==
Rotoist models verify: sets=sam31,sam3,vitmatte,birefnet files=all -> 71 ok, 0 downloaded, 0 missing, 0 bad, 0 needs-export, 0 failed (3.8s)
models: PASS
[m4] Nuke headless M4 suite: PASS (14/14)
== M4 verification: PASS (25/25) ==
RESULT: PASS - no protected content changed.
[m4] acceptance run complete: PASS
```

### 6.1 Nuke headless M4 suite `scripts\m4\nuke_m4_tests.py` — PASS 14/14

| Check | Result |
|---|---|
| M4-1a example loads `Read_Plate → Rotoist1 → Write_Matte`, OFX class `OFXcom.vfxtoolset.rotoist_v0` | pass |
| M4-1b example defaults: Source Image sequence / Sequence placeholder / Prompt Box / ViTMatte | pass |
| M4-1c example retargeted to 2-frame `plate_2k`, rendered via Write (Auto bake) → 2 exported mattes + 2 Write EXRs | **8.4 s** (masks 6.51 s, refine 1.78 s, export 0.06 s; 2 computed) |
| M4-2a 6 presets listed from `presets\*.json` | pass |
| M4-2b every preset knob key exists on the node (20 unique keys) | pass |
| M4-2c `Green screen cutout - CorridorKey` applies (Prompt None, CorridorKey, RGBA cutout, Despill 0.5) | pass |
| M4-2d `Hero hair - ViTMatte Base + guide` applies (Base, hair on, guide on, guided filter radius 4) | pass |
| M4-2e `CorridorKey - ViTMatte hint` applies (Unicode choice label, Hint quality 0.9) | pass |
| M4-3a Diagnostics Version = `Rotoist 1.0.0 (M4) · com.vfxtoolset.rotoist` | pass |
| M4-3b Models summary all sets ok under `C:/Rotoist/models` | pass |
| M4-3c Log file under new root `cache/Rotoist/logs/` | pass |
| M4-3d CK backend detected (backend/python/worker script ok) | pass |
| M4-3e OCIO diagnostics populated (config, scene_linear ACEScg, 57 spaces) | pass |
| M4-3f ORT/CUDA diagnostics populated (1.32.0, TensorRT/CUDA/CPU) | pass |

### 6.2 `verify_m4.py` — PASS 25/25

Checks docs presence/content (D1–D5); versions/portable paths (V1–V3); installed loader/config/OFX env/init marker
(I1–I5); bundle, DLLs, licence resources (B1–B3); presets + example (P1–P2, E1); manifest 71 files/roots + no stale
`AI_Matte` paths in active files (M1–M2); test results fetch/clean/nuke/check counts (T1–T4).

### 6.3 Regressions after rename/version bump (all PASS)

| Suite | Result |
|---|---|
| M1 `scripts\m1_selftest.py` | **6/6** — doctor, format-test 12 formats, tokenizer parity 8 cases, SAM 3 text parity (`bus` score 0.9512 vs 0.9507, box Δ0.53 px, IoU 0.9986), 2K 8f box→SAM3.1→ViTMatte (10.73 s, IoU 0.9737), hair pass (14.00 s, IoU 0.9745) |
| M2 `scripts\m2\run_acceptance.ps1` | headless **20/20**, resume **PASS** (5 computed, 3 cached), `verify_m2.py` **12/12** (EXR 0.9745, text 0.9658, PNG/DPX/TIF 0.9726–0.9767, clip 0.9728, mask clip 0.9901, resume 0.9863), isolation PASS |
| M2.5 `scripts\m25\run_acceptance.ps1` | headless **11/11**, `verify_m25.py` **8/8** (CK 2K IoU 0.9947 / SAD 0.0003, green 0.9935, ViTMatte→CK 0.9939, 4K 0.9950, bus 0.9692, reload 0.9537), observed peak GPU **12.3 GB**, isolation PASS |
| M3 `scripts\m3\run_acceptance.ps1` | headless **14/14**, `verify_m3.py` **12/12** (multi-object union 0.9177, CK multi cutout alpha 0.9960 / FG err 0.005–0.041, PNG cutout RGB 0.0197, clip cutout, sprinkles/fill exact, guided filter 0.9787, temporal, OCIO 0.9522 / roundtrip 5.5e-7), bake-off table regenerated, isolation PASS. Observed peak GPU 14.9 GB during this rerun with three stale idle `Nuke -q` helper processes from earlier M4 test runs present; helpers were killed afterwards (earlier M3 baseline 12.7 GB) |
| GUI `scripts\m2\nuke_gui_installed_test.py` | **5/5** — menu present with new `Presets` submenu; `G2b` applies `Fast 2K - ViTMatte Small` via the menu (6 presets); Bake selected node(s) 2-frame job done in 8.04 s → 2 matte EXRs; Refresh diagnostics populated; isolation PASS |
| Isolation | `verify_isolation.ps1 -AllowPlanned` PASS; CorridorKey backend 140/140 untouched; existing `~/.nuke` files unchanged; only `~/.nuke\Rotoist`, the marked init line and the user OFX entry updated |

Note: broad regressions exercise the same code paths; timings vary ±10–20 % with GPU/desktop load. The **M3 bake-off**
CLI runs include model load per run (see `cache\Rotoist\m3\bakeoff.txt`).

## 7. Notes, limitations and follow-ups

- Model files (4.66 GB) remain outside the OFX bundle in `models\`; `fetch_models.py` can download hosted files with
  checksum verification, while ViTMatte and BiRefNet ONNX files are local exports built by the `tools\export_*_onnx.py`
  scripts (they need `tools\refenv`). The clean-machine test used the populated `models\` folder.
- Tests use synthetic fixtures in `cache\Rotoist\m0|m2|m25|m3` (no user footage); `examples\Rotoist_example.nk` uses
  placeholder paths `C:/path/to/...` that the user retargets to their plate.
- Nuke headless/GUI test runs can leave idle `Nuke17.1.exe` helper processes; after the M4/GUI runs these were killed
  and checked (`nuke procs: 0`, `ck workers: 0`). This is a test-harness cleanup note, not a product issue.
- Product limitations/carry-over backlog remain as documented in `docs\USER_GUIDE.md` §10 and `BUILD_PLAN.md` §17
  (multi-object sequence-only union matte, CorridorKey sequence-only, no optical-flow edge stabilization/correction
  keys/crop mode/Read-node trace, PixelMatte parked, MEMatte skipped, watchlist adapters deferred; public
  distribution/trademark clearance and final licence choice still to do before sharing).
- `LICENSES.md`/`THIRD_PARTY_NOTICES.md` must accompany any binary redistribution (the bundle already carries copies).

## 8. Files added / changed in M4

```
scripts\install_rotoist.ps1          v1.0.0: CK auto-detect, OFX env migration, -DownloadModels/-VerifyModels, doctor
scripts\build.ps1 · CMakePresets.json  build helper + VS 2022 x64 configure/build presets, -Doctor
tools\fetch_models.py                SHA-256 verify/download/repair model manager (required list synced with doctor)
tools\m4\make_example_nk.py          Nuke script that generated examples\Rotoist_example.nk
examples\Rotoist_example.nk          packaged example graph (Read_Plate -> Rotoist1 -> Write_Matte)
presets\*.json (6)                   node presets (fast/hero/CorridorKey SAM+ViTMatte hint/green screen/multi cutout)
nuke\rotoist_nuke.py · nuke\menu.py  presets list/apply API + Nodes > Rotoist > Presets submenu; config v1.0.0
nuke\rotoist_config.json             version 1.0.0 + new program root
CMakeLists.txt · src\ofx\engine.h · src\ofx\Rotoist.cpp · src\cli\main.cpp   version 1.0.0, portable CLI root, doctor files
src\ofx\CMakeLists.txt               bundle Contents\Resources\Licenses staging
licenses\ (38 files) · THIRD_PARTY_NOTICES.md · docs\{LICENSES,INSPIRATION,FORMATS,USER_GUIDE,M4_REPORT}.md · README.md
models\manifest.json                 roots updated to new program root
scripts\m4\{clean_install_test.ps1, test_fetch_models.py, nuke_m4_tests.py, verify_m4.py, run_acceptance.ps1}
scripts\m2\nuke_gui_installed_test.py  G2b Presets submenu check (5/5)
docs\M0..M3 reports · BUILD_PLAN.md  path/version updates (plan v1.5.0, M4 complete)
cache\Rotoist\m4\...                 test logs/results, generated example log, clean install temp fixtures
```

Runtime outside the program folder: `~/.nuke\Rotoist\*` regenerated at 1.0.0; one marked `init.py` line unchanged
(loader path same); user `OFX_PLUGIN_PATH` migrated to `C:/Rotoist/dist/ofx`. CorridorKey backend and all
other protected content untouched.
