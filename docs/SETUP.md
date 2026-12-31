# Rotoist 1.3.0 - Setup Guide

End-to-end setup for **Rotoist**, a native OpenFX matte tool for Foundry **Nuke 17.1** on Windows.
For the daily workflow see [`USER_GUIDE.md`](USER_GUIDE.md); for the overview see [`../README.md`](../README.md).

## 1. What you need

| Requirement | Notes |
|---|---|
| Windows 10/11 x64 | Tested on Windows 11 with Nuke 17.1v2 |
| Foundry **Nuke 17.1** | **Not downloaded by the installer.** Verified on Nuke 17.1v2 (`C:\Program Files\Nuke17.1v2`); the OFX bundle uses Nuke's CUDA/cuDNN runtime DLLs |
| NVIDIA GPU (CUDA 12) | RTX 4070 Ti SUPER 16 GB tested. CorridorKey needs an NVIDIA GPU (4 GB VRAM for 1440p, 6 GB for 4K); SAM 3.1 / ViTMatte fall back to CPU very slowly |
| Internet | First install downloads ~3 GB (objects-only) or ~10-11 GB (with CorridorKey) |
| Disk space | ~15 GB for a full install with CorridorKey (engine ~0.5 GB, models ~2.1 GB default / ~3.8 GB with optional SAM 3 text set, helper env ~0.3 GB, CorridorKey ~10 GB) |
| Python 3.12 | Auto-detected, or installed per-user with `winget` by `install.cmd` |
| **CorridorKey 2.0** (optional) | External, read-only backend fetched from Corridor Digital's upstream repos by `install.cmd` (after licence acceptance). Needed for CorridorKey keying / `CorridorKey + chroma hint` / `CorridorKey + subject hint` and CorridorKey temporal refinement; object modes (SAM 3.1 + ViTMatte/BiRefNet) work without it |
| Admin rights | **Not required** (per-user loader folder, user `OFX_PLUGIN_PATH`). Only `-OfxMode CommonFiles` needs write access to `C:\Program Files\Common Files\OFX\Plugins` |

## 2. One-command install (recommended)

Everything except Nuke 17.1 is downloaded and configured by **one file**.

### Option A - standalone `Rotoist-Setup.cmd` (no git, no build tools)

Download `Rotoist-Setup.cmd` from the [latest release](https://github.com/gouravrockstar09-cloud/Rotoist/releases/latest)
(or with `curl`) and run it:

```powershell
curl.exe -L -o Rotoist-Setup.cmd https://github.com/gouravrockstar09-cloud/Rotoist/releases/latest/download/Rotoist-Setup.cmd
.\Rotoist-Setup.cmd
```

It downloads the `main` source archive into `%LOCALAPPDATA%\Rotoist` (override with `-Dir <folder>`), then runs the
bootstrap from there. You can also double-click the `.cmd` in Explorer.

### Option B - `install.cmd` in a repo checkout

Download the repository (ZIP or `git clone`) and double-click **`install.cmd`** in its root (or run it from a terminal).
It installs in place into the repo folder.

### What the installer does

1. **Checks** Nuke 17.1 (`C:\Program Files\Nuke17.1v2\Nuke17.1.exe`, or `-NukeDir`), NVIDIA GPU and free disk space;
   finds Python 3.12 (`py -3.12`, `%LOCALAPPDATA%\Programs\Python\Python312`, `C:\Python312`, ...) and installs it per-user
   with `winget` if missing.
2. **Source** (standalone only): downloads `https://github.com/gouravrockstar09-cloud/Rotoist/archive/refs/heads/main.zip`
   and copies the tracked files into the install folder (re-running updates them in place, keeping models/envs/dist).
3. **Licences**: displays the third-party model licence summary (SAM License, ViTMatte, BiRefNet, classifier) and asks
   you to type `Y` to accept before downloading models (`-AcceptLicenses` for unattended runs).
4. **Engine bundle**: downloads `Rotoist-1.3.0-ofx-bundle.zip` from the GitHub release, verifies its SHA-256 against
   `checksums.txt`, extracts it to `<install folder>\dist\ofx\Rotoist.ofx.bundle` (OFX plugin, runtime DLLs,
   `rotoist_cli.exe` in `Contents\Win64`, licences in `Contents\Resources\Licenses`).
5. **Python 3.12 helper env**: creates `tools\refenv` and installs `tools\requirements-runtime.txt`
   (`numpy`, `pillow`, `onnxruntime-gpu`).
6. **Models**: downloads `Rotoist-1.3.0-models-exported.zip` (SHA-256 verified) for ViTMatte S/B ONNX, BiRefNet guide
   ONNX and the classifier; fetches **SAM 3.1** from Hugging Face (`promc/sam3.1-onnx`) with SHA-256 verification;
   copies model licence texts to `models\Licenses\`. The optional legacy `sam3` text set (~1.7 GB) is skipped unless
   `-Full` / `-WithSam3Text` is passed. `-Verify` runs a full SHA-256 audit at the end.
7. **CorridorKey 2.0** (optional): if no existing backend is found, shows the **Corridor Key Licence 2.0** summary
   (CC BY-NC-SA 4.0 + additional terms) and asks you to type `Y` to accept and install it from upstream
   (`nikopueringer/CorridorKey2.0` GitHub + its official `scripts\download_weights.py`), into
   `<install folder>\third_party\CorridorKey2.0` with a Python 3.12 venv at `_conda\envs\corridorkey`.
   `-SkipCorridorKey` skips it; `-AcceptCorridorKeyLicense` accepts non-interactively; `-CKBackend <folder>` points at an
   existing backend (used read-only) or a target folder.
8. **Nuke integration** (`scripts\install_rotoist.ps1`): copies the loader modules (`menu.py`, `rotoist_nuke.py`,
   `rotoist_simple.py`, `rotoist_selector.py`, `rotoist_plan.py`, `rotoist_monitor.py`) to `%USERPROFILE%\.nuke\Rotoist`,
   appends one marked `pluginAddPath` line to `init.py` (original backed up in `Rotoist\backups`), adds
   `<install folder>\dist\ofx` to the per-user `OFX_PLUGIN_PATH`, writes `rotoist_config.json` / `install_state.json`,
   and prints a doctor summary. It never modifies other plugins or existing CorridorKey content.
9. **Doctor**: runs `rotoist_cli.exe doctor` from the bundle (with Nuke's folder on `PATH`) and prints a summary:
   **restart Nuke 17.1 -> Nodes > Rotoist > Rotoist**.

Log file: `<install folder>\install.log`. Re-running `install.cmd` is idempotent: source, assets, models, envs and
CorridorKey are skipped/reused when already up to date.

### Flags

Flags work with `-` or `/` prefixes (e.g. `-Full` or `/Full`); run `install.cmd -Help` for the full list.

| Flag | Meaning |
|---|---|
| `-Dir <folder>` | Install folder for standalone setup (default `%LOCALAPPDATA%\Rotoist`); in a repo checkout the repo folder is used |
| `-Full` | Also install the optional legacy SAM 3 text-prompt set (`models\sam3`, ~1.7 GB) |
| `-NoModels` | Skip model downloads/verification (advanced; Rotoist will not be fully usable) |
| `-SkipCorridorKey` | Do not download/install CorridorKey 2.0 |
| `-AcceptCorridorKeyLicense` | Non-interactive acceptance of the Corridor Key Licence for the CorridorKey download |
| `-AcceptLicenses` | Non-interactive acceptance of the third-party model licences |
| `-CKBackend <folder>` | Existing CorridorKey backend (read-only) or target folder for installation |
| `-OfxMode UserEnv\|CommonFiles` | OFX load path (default `UserEnv`; `CommonFiles` copies the bundle to Common Files and needs write access) |
| `-Verify` | Full SHA-256 verification of the installed models at the end |
| `-NoPause` | Do not wait for Enter at the end (scripts/CI) |
| `-Help` | Show help and exit |

Advanced/offline testing options: `-NukeUserDir <folder>`, `-NukeDir <folder>`, `-PythonExe <exe>`,
`-ReleaseDir <folder>` (use local release assets), `-ReleaseBase <url>`, `-RepoZip <path|url>`, `-RepoUrl <url>`.

### CorridorKey 2.0 licence note

CorridorKey is **not** redistributed with Rotoist; the installer only automates downloading it directly from upstream
after you accept the Corridor Key Licence. Summary (full text in the backend `LICENSE`):

- commercial project use **is** allowed and the images/video you produce are yours;
- no repackaging, redistribution, sublicense or resale of the tool/weights; no charging for access; no paid API or
  inference services;
- released derivatives/forks must be free of charge and use the same licence, keeping the "CorridorKey" name;
- commercial software integration requires a separate written agreement (`contact@corridordigital.com`);
- legal entities with more than US$20M gross revenue in the last fiscal year need a paid CorridorKey plugin seat per
  user (`https://corridorkey.com`).

CorridorKey's own foundation models (C-RADIOv4-SO400M - NVIDIA Open Model License, MoGe-2 ViT-B - MIT, RVM small -
Apache-2.0 code / CC-BY 4.0 weights) are fetched by CorridorKey's `download_weights.py` under their own licences; see
the backend `THIRD_PARTY_NOTICES.md`.

## 3. Manual / developer setup

Use this if you want to build from source, customize the Python environment (e.g. model export tooling), or avoid
the bootstrap. Any program folder works; examples use `C:\Rotoist`.

### 3.1 Get the repository

```powershell
git clone https://github.com/gouravrockstar09-cloud/Rotoist.git C:\Rotoist
cd C:\Rotoist
```

### 3.2 Python helper environment (`tools\refenv`)

```powershell
py -3.12 -m venv C:\Rotoist\tools\refenv
C:\Rotoist\tools\refenv\Scripts\python.exe -m pip install --upgrade pip
# runtime only (same as install.cmd):
C:\Rotoist\tools\refenv\Scripts\python.exe -m pip install -r C:\Rotoist\tools\requirements-runtime.txt
# optional full set with model export tooling (torch, torchvision, transformers, requests):
# C:\Rotoist\tools\refenv\Scripts\python.exe -m pip install -r C:\Rotoist\tools\requirements.txt
```

`tools\requirements-runtime.txt` installs `numpy`, `pillow`, `onnxruntime-gpu` (CUDA 12 build). ONNX Runtime's CUDA
DLLs come from Nuke 17.1 (and `torch\lib` if the full/export env is installed); the selector helper puts them on `PATH`
automatically.

### 3.3 Models (`models\`)

`models\manifest.json` is tracked in git and lists every runtime file with size, SHA-256, source and licence note
(17 files in 5 sets: `sam31` 7, `sam3` 4 optional, `vitmatte` 2, `birefnet` 2, `classifier` 2; default install = 13 files ~2.1 GB). Model files themselves
are not tracked. Either run `install.cmd -NoModels`-style asset extraction or fetch/build them manually:

```powershell
# hosted SAM 3.1 (required) and optional legacy SAM 3 text prompt set (1.7 GB)
tools\refenv\Scripts\python.exe tools\fetch_models.py --download --set sam31
tools\refenv\Scripts\python.exe tools\fetch_models.py --download --set sam3
# optional verification
tools\refenv\Scripts\python.exe tools\fetch_models.py --verify --files all
# exported sets: either extract Rotoist-1.3.0-models-exported.zip from the release into the repo root,
# or export locally with the full requirements env:
$env:PYTHONPATH = "C:\Rotoist\tools\_ref"
tools\refenv\Scripts\python.exe tools\export_vitmatte_onnx.py
tools\refenv\Scripts\python.exe tools\export_birefnet_onnx.py
tools\refenv\Scripts\python.exe tools\export_classifier_onnx.py
tools\refenv\Scripts\python.exe tools\build_model_manifest.py   # refresh manifest hashes after local exports
```

Model licences: see [`LICENSES.md`](LICENSES.md) and [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md);
licence copies are in `licenses\models\`.

### 3.4 Build the native engine and CLI

Prerequisites: Visual Studio 2022 Build Tools (MSVC 14.44 C++ CMake tools), CMake >= 3.24, OpenImageIO 3.2.1.2 + DLLs
under `third_party\vcpkg_installed\x64-windows` (`vcpkg.json`), ONNX Runtime 1.32.0 CUDA 12 under
`third_party\onnxruntime\onnxruntime-win-x64-gpu_cuda12-1.32.0`, OpenFX headers under `third_party\openfx\include`.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1 -Doctor
```

Outputs:

- `build\core\bin\Release\rotoist_cli.exe` (headless CLI: `doctor`, `combine-mattes`, `scan-chroma`, `ocio`, `run`, ...)
- `dist\ofx\Rotoist.ofx.bundle\Contents\Win64\Rotoist.ofx` (+ runtime DLLs staged by the build; licences in
  `Contents\Resources\Licenses`)

Manual CMake equivalent: `cmake --preset vs2022-x64` then `cmake --build build\core --config Release --target Rotoist rotoist_cli`.

### 3.5 Install the Nuke loader directly

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_rotoist.ps1
# optional:
#   -OfxMode CommonFiles     copy the bundle to C:\Program Files\Common Files\OFX\Plugins (needs write access)
#   -CKBackend <folder>      CorridorKey 2.0 backend folder (default: auto-detect)
#   -DownloadModels          fetch missing hosted model files (SAM 3.1)
#   -VerifyModels            full SHA-256 verification after install
#   -WithSam3Text            also treat the optional SAM 3 text set as installed/required
```

The installer auto-detects CorridorKey 2.0 (`ROTOIST_CK_BACKEND`, existing config, `<root>\third_party\CorridorKey2.0`,
sibling folders, `%USERPROFILE%\CorridorKey\CorridorKey2.0`, `C:\CorridorKey\CorridorKey2.0`, shallow scan), registers
the loader and prints a **doctor** summary (bundle, loader, `init.py` marker, OFX path, OCIO config, required models,
optional `sam3`/classifier, CorridorKey backend).

## 4. CorridorKey 2.0 backend (optional, read-only)

Rotoist never modifies CorridorKey 2.0 during normal use. To use CorridorKey keying (`CorridorKey (key screen)`,
`CorridorKey + chroma hint`, `CorridorKey + subject hint`) and CorridorKey temporal refinement, you need a CorridorKey 2.0
backend with its Python environment (`torch` CUDA, `corridorkey\runtime.py`, `weights\` and `vfms\`):

1. Easiest: let `install.cmd` install it (accept the licence) into `<install folder>\third_party\CorridorKey2.0`.
2. Or use an existing install (conda env or venv at `_conda\envs\corridorkey`, `venv\Scripts`, `.venv\Scripts` or
   system Python with the requirements) and pass `scripts\install_rotoist.ps1 -CKBackend <folder>` or set it later in
   Nuke via **Nodes > Rotoist > Set CorridorKey backend.**
3. Check with the CLI: `& "<bundle>\Contents\Win64\rotoist_cli.exe" doctor` (with Nuke's folder on `PATH`) or the
   installer doctor output.

Without CorridorKey, ViTMatte / SAM-mask / separate-matte workflows still work; CorridorKey plans show a warning and
Run reports `CorridorKey backend not available`.

## 5. First run in Nuke

1. Restart Nuke 17.1.
2. **Nodes > Rotoist > Rotoist** creates the simple Group node.
3. Connect a plate -> set **cache folder** -> go to the frame you want in the Viewer -> **Select objects.**
   (opens on the current Viewer frame; on a green/blue screen it asks **Key the screen (CorridorKey)** vs
   **Separate mattes**).
4. Pick **Quality** (`Rough` / `Standard` / `Best`) -> **Run Rotoist** (or **Start Bake** from the Selector).
5. Watch the embedded **Progress** tab; results land in `<cache>\out\...`; **Create Reads** builds display-ready
   reader nodes beside the Rotoist node.

For chroma-key shots, the `chroma keyer` selector offers `CorridorKey (key screen)`, `CorridorKey + chroma hint`
(automated rough foreground hint per frame) and `CorridorKey + subject hint` (per-frame rough full-foreground keying hint with reviewed seed frame, reflection protection, hint quality 0.60 + CK hole patch: selection-vs-alpha hole detection, SAM 3.1 confirmation and ViTMatte object matte). All keying modes auto-detect the frames containing the
screen and compute only that keying range (probe -> plate window -> `rotoist_cli scan-chroma`). See
[`USER_GUIDE.md`](USER_GUIDE.md) and [`POLISH_REPORT.md`](POLISH_REPORT.md) section 6.

## 6. Verify the installation

```powershell
# installed standalone:
$root = "$env:LOCALAPPDATA\Rotoist"
$env:PATH = "C:\Program Files\Nuke17.1v2;$env:PATH"
& "$root\dist\ofx\Rotoist.ofx.bundle\Contents\Win64\rotoist_cli.exe" doctor
# or for an in-repo install: build\core\bin\Release\rotoist_cli.exe doctor

powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_rotoist.ps1 -VerifyModels
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify_isolation.ps1 -AllowPlanned
```

Automated test suites (require Nuke 17.1 + built CLI/OFX bundle + models + test fixtures generated by the scripts):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m5\run_acceptance.ps1
# add -SkipGui to skip the three real-Nuke GUI tests
```

Unit-only suites without Nuke: `scripts\m5\test_plan.py`, `test_combine.py`, `test_analysis.py`,
`test_selector_backend.py`, `test_progress.py`, `scripts\m4\test_fetch_models.py` (run with
`tools\refenv\Scripts\python.exe`).

## 7. Update / move / uninstall

- **Update:** re-run `install.cmd` (standalone downloads the latest `main` source; assets/models/envs already present
  are reused; a new release version updates the engine bundle). For a source checkout: `git pull` -> rebuild if C++
  changed (`scripts\build.ps1`) -> re-run `install.cmd` or `scripts\install_rotoist.ps1`.
- **Move:** moving a standalone folder is not recommended (configs/venvs encode paths); re-run `install.cmd -Dir <new>`
  instead. For an in-repo checkout moved to another path, re-run `scripts\install_rotoist.ps1` (it migrates the old
  `OFX_PLUGIN_PATH` entry recorded in `rotoist_config.json`).
- **Uninstall:** `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\uninstall_rotoist.ps1 [-RemoveCache]`
  removes only Rotoist-owned loader files, the marked `init.py` line and the Rotoist OFX entry. Existing `init.py`
  content, other plugins and any CorridorKey backend are left untouched. For a standalone install, delete the install
  folder afterwards if you also want to remove downloaded models/envs/CorridorKey.

## 8. Publishing a release (maintainers)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\make_release.ps1
```

`make_release.ps1` creates in `release\`:

- `Rotoist-1.3.0-ofx-bundle.zip` - `dist\ofx\Rotoist.ofx.bundle` (Rotoist.ofx, runtime DLLs, `rotoist_cli.exe`,
  `Contents\Resources\Licenses` including `LICENSE.txt`)
- `Rotoist-1.3.0-models-exported.zip` - `models\{vitmatte,birefnet,classifier,Licenses}` + `manifest.json`
- `Rotoist-Setup.cmd` - copy of `install.cmd` (standalone launcher)
- `checksums.txt` - SHA-256 lines for the three files above

Upload all four as GitHub Release assets for tag `v1.3.0` (the bootstrap downloads from
`https://github.com/gouravrockstar09-cloud/Rotoist/releases/download/v1.3.0/...` and verifies `checksums.txt`).

## 9. Troubleshooting

| Symptom | Fix |
|---|---|
| `Foundry Nuke 17.1 was not found` | Install Nuke 17.1 (default `C:\Program Files\Nuke17.1v2`), or pass `-NukeDir <folder>` / set `ROTOIST_NUKE_DIR` |
| `Nodes > Rotoist` menu missing | Re-run `install.cmd` (or `scripts\install_rotoist.ps1`), check the marked line in `%USERPROFILE%\.nuke\init.py` and that `%USERPROFILE%\.nuke\Rotoist\menu.py` exists, then restart Nuke |
| Release asset SHA-256 mismatch | Delete `<install folder>\cache\setup\<asset>.zip` and re-run; check your download/proxy is not modifying the file |
| `Model licence acceptance is required in a non-interactive session` | Re-run with `-AcceptLicenses` (and `-AcceptCorridorKeyLicense` for CorridorKey) |
| `Rotoist tools Python not found` | Re-run `install.cmd` (creates `tools\refenv`), or create the venv manually (section 3.2) |
| `Analysis helper failed to start` / models missing | Run `tools\refenv\Scripts\python.exe tools\fetch_models.py --verify --files all`, then re-run `install.cmd` (or `--download --set sam31`); exported sets come from `Rotoist-1.3.0-models-exported.zip` or `tools\export_*_onnx.py` |
| Selector shows `SAM CPU (slow)` | CUDA provider could not initialise (check NVIDIA driver + CUDA/cuDNN DLLs from Nuke 17.1); CPU works but is slow |
| `CorridorKey backend not found or incomplete` | Re-run `install.cmd -AcceptCorridorKeyLicense` (installs into `<install folder>\third_party\CorridorKey2.0`) or use `-CKBackend <folder>` / **Nodes > Rotoist > Set CorridorKey backend.**; verify `corridorkey\runtime.py`, `weights\`, `vfms\` and the Python env exist |
| CorridorKey weights download failed | Re-run `install.cmd -AcceptCorridorKeyLicense` (resumes; CorridorKey's `download_weights.py` skips existing files); check Hugging Face / GCS access and disk space (~5 GB) |
| Chroma question does not appear on a screen shot | The prompt appears when the reference frame is detected as a green/blue screen; you can always choose **CorridorKey (key screen)** / **CorridorKey + chroma hint** / **CorridorKey + subject hint** in the node's `chroma keyer` selector, or use the Selector's *Blue/green screen? Key the whole frame with CorridorKey.* link |
| Keying runs on too many / too few frames | The automatic keying range is computed at Run time (coarse probe + `scan-chroma` over the plate cache); see `analysis\keying_range.json` and `logs\rotoist_simple.log`. Adjust the node frame range if you want a manual sub-range |
| Build fails: OIIO / ORT / OpenFX not found | Check `third_party\vcpkg_installed\x64-windows`, `third_party\onnxruntime\onnxruntime-win-x64-gpu_cuda12-1.32.0`, `third_party\openfx\include`; run `scripts\build.ps1 -Doctor` |

## 10. Documentation map

| Document | Contents |
|---|---|
| [`../README.md`](../README.md) | Overview, install, controls, selector, auto planner, cache layout, build & verification summary |
| [`USER_GUIDE.md`](USER_GUIDE.md) | Artist user guide: node panel, Selector wizard, quality/auto plan, hints & keying range, CLI, troubleshooting |
| [`TUTORIAL.md`](TUTORIAL.md) | Picture walkthrough with generated random-shape demo screenshots (no project frames) |
| [`SETUP.md`](SETUP.md) | This setup guide (requirements, one-command install, manual/developer setup, CorridorKey, verify, uninstall, release) |
| [`FORMATS.md`](FORMATS.md) | Input/output formats, colour handling, EXR details |
| [`POLISH_REPORT.md`](POLISH_REPORT.md) | Polish pass + v1.2.0/v1.3.0 automated hints, subject-hint reflection protection & auto keying range report |
| [`RELEASE_NOTES_v1.3.0.md`](RELEASE_NOTES_v1.3.0.md) | v1.3.0 release notes and asset list |
| [`M5_REPORT.md`](M5_REPORT.md), [`M5_PLAN.md`](M5_PLAN.md) | Simple-workflow milestone report and plan |
| [`M0_REPORT.md`](M0_REPORT.md) ... [`M4_REPORT.md`](M4_REPORT.md), [`M25_REPORT.md`](M25_REPORT.md) | Earlier milestone reports |
| [`LICENSES.md`](LICENSES.md), [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md), [`INSPIRATION.md`](INSPIRATION.md) | Licences, notices, consulted projects |
| [`../examples/Rotoist_example.nk`](../examples/Rotoist_example.nk) | Example Nuke script with the simple Rotoist node |
