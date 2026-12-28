# Rotoist — M0 Report (Baseline, toolchain, de-risking)

Date: 24 Dec 2026 · Status: **M0 COMPLETE** (all exit criteria met)
Machine: Windows 11 Pro 26200 · Ryzen 7 5800X · 64 GB RAM · RTX 4070 Ti SUPER 16 GB · Nuke 17.1v2

---

## 1. Baseline & isolation

- `scripts\baseline_snapshot.ps1` → `docs\baseline\snapshot.json` (4.36 MB, 58.4 s):
  - `~/.nuke`: **756 files** hashed (SHA-256 + mtime), `init.py` content stored (4 lines).
  - CorridorKey 2.0 backend (`C:\CorridorKey\CorridorKey2.0`, `_conda`/`__pycache__`/`.git` skipped): **140 files** hashed, conda python recorded.
  - `C:\Program Files\Common Files\OFX\Plugins`: 8 entries recorded (names only).
- `scripts\verify_isolation.ps1` (strict and `-AllowPlanned` modes; the latter permits only
  `~/.nuke\Rotoist\*`, Rotoist-marked `init.py` lines, `Rotoist.ofx.bundle`):
  - Before work: **PASS**.
  - After Proof A + Proof B (CK runs included): **PASS** — `nuke 756/756, corridorkey 140/140, common-ofx 8/8, no modification`.
- Backup of Nuke's OFX scan cache (temp, regenerates): `cache\Rotoist\m0\ofxplugincache_before.xml`.

## 2. Toolchain

| Component | Result |
|---|---|
| vcpkg | Cloned `third_party\vcpkg` (tool 2026-11-30, baseline `86ca3af`), manifest `vcpkg.json` (openimageio 3.2.1.2#2 with `webp,openjpeg,gif,jpegxl,tools`) → installed in **13 min** to `third_party\vcpkg_installed\x64-windows` (30 packages) |
| OpenImageIO | **3.2.1.2** (MSVC 1944, C++17), tools `oiiotool.exe` etc. in `third_party\vcpkg_installed\x64-windows\tools\openimageio`, DLLs in `...\bin` (OpenImageIO.dll, OpenEXR-3_5.dll, OpenColorIO_2_6.dll, TIFF 4.7.2, PNG 1.6.59, libjpeg-turbo 3.2.1, WebP 1.6.0, OpenJPEG 2.5.4, openjph 0.32.0, GIF 6.1.3, zstd 1.6.0, fmt 12.2.1) |
| ONNX Runtime C++ SDK | **1.32.0 win-x64-gpu CUDA 12** (441.8 MB zip) → `third_party\onnxruntime\onnxruntime-win-x64-gpu_cuda12-1.32.0` |
| OpenFX headers | ASWF openfx (20 headers, BSD-3) → `third_party\openfx\include`, `LICENSE.md` |
| Build | VS 2022 Build Tools MSVC 19.44 (14.44.35207), CMake 3.31.6 (VS-bundled), CMake target `RotoistProbe` builds |
| Python refenv | `tools\refenv` (uv, Python 3.12.16): torch **2.11.0+cu128** (CUDA available), torchvision 0.26.0+cu128, transformers **5.27.1**, onnxruntime-gpu **1.32.0**, onnx, huggingface_hub, pillow, numpy |

### OIIO capability probe (`cache\Rotoist\m0\oiiotool_help.txt`)

- **Input:** bmp, cineon, dds, dpx, fits, gif, hdr, ico, iff, jpeg, jpeg2000, null, openexr, png, pnm, psd, rla, sgi, softimage, targa, tiff, webp, zfile
- **Output:** bmp, dpx, fits, gif, hdr, ico, iff, jpeg, jpeg2000, null, openexr, png, pnm, rla, sgi, targa, term, tiff, webp, zfile
- OCIO **2.6.0**, default config `ocio://default` (ACES / sRGB display spaces listed by `oiiotool --colorconfiginfo`).
- Round-trip from CK's real 2K alpha EXR → png, tif, jpg, jp2, dpx, tga, exr: OK.
  webp / gif: the writer needs RGB 8-bit input (oiiotool does not auto-promote a 1-channel float
  EXR); with explicit RGB/uint8 conversion they write fine → handled in our writer.
- **JPEG XL is NOT in this build** (`Dependencies: ... JXL NONE` — the vcpkg `jpegxl` feature did not
  link into OIIO). Plan updated: JP2/WebP/GIF are in v1; JXL optional later.
- PSD / Cineon / Softimage / DDS read-only (as planned).

## 3. Model assets (`models\manifest.json` — 57 files, 3.66 GB, hashes recorded)

| Set | Source | Contents | Notes |
|---|---|---|---|
| `models\sam31` | `promc/sam3.1-onnx` (public, 44 files, 1.24 GB) | `encoder-fp16-1008/504/504-tracking.onnx`, q4f16 variants, weights bins; `interactive-1008/504(.compact).onnx`; `tracking-seed.onnx`, `tracking-step(.fixed).onnx`; manifest.json with per-graph I/O | SAM 3.1 Object Multiplex **interactive + mask-seeded tracking**. **No text/language graphs** → text prompts need SAM 3 (below) or self-export from SAM 3.1 weights |
| `models\sam3` | `wkentaro/sam3-onnx-models-v0.7.0` (public, fp16 subset, 11 files, 1.76 GB) | `sam3_image_encoder_fused_fp16`, `sam3_language_encoder_fp16`, `sam3_decoder_fp16`, `sam3_point_decoder_fp16`, `sam3_memory_encoder_fp16`, `sam3_memory_attention(_fused/_fixed)_fp16`, `sam3_mask_downsampler_fp16` | SAM 3 base **text + point/box + video tracker** (fallback and text-prompt path until 3.1 text graphs exist) |
| `models\vitmatte` | Export from HF `hustvl/vitmatte-small-composition-1k` + `hustvl/vitmatte-base-distinctions-646` via `tools\export_vitmatte_onnx.py` (transformers → ONNX opset 18, static 1024²) | `vitmatte-small.onnx` (103.9 MB) · `vitmatte-base.onnx` (387.4 MB) | Contract: input `pixel_values` float32 `[1,4,1024,1024]` — ch0..2 RGB mapped `(x−0.5)/0.5`, ch3 trimap `0 / 0.50196 (=128/255) / 1.0`; output `alpha` `[1,1,1024,1024]` sigmoid 0..1. ORT parity (random-noise input): small max-abs-diff 5.46e-3 (mean 3.9e-6, p99.9 1.0e-3); base max-abs-diff 1.30e-3 (mean 9.4e-6, p99.9 1.8e-4) |
| SAM 3.1 text path (M1) | `facebook/sam3.1` (gated; HF not logged in) · **`Comfy-Org/sam3.1`** (public, `checkpoints/sam3.1_multiplex_fp16.safetensors` + LICENSE) | — | self-export from the public Comfy-Org repackage or gated repo; optional user `hf auth login` for provenance |
| Checked (not downloaded) | PixelMatte `WhiteYC/PixelMatte` (PRX-7B 13.4 GB, HiDream-8B 14.5 GB, Apache-2.0); BiRefNet_HR-matting 424 MB | — | available for M3 pilot |

`encoder-fp16-1008` signature (from promc manifest): input `rgb` float `[1,3,1008,1008]` → outputs
`interactive_lowres [1,256,72,72]`, `interactive_hires2 [1,64,144,144]`, `interactive_hires4 [1,32,288,288]`.

## 4. Proof A — OFX + ONNX Runtime CUDA in-process inside Nuke 17.1  ✅ PASS

Artifacts: `src\ofx\probe\rotoist_probe.cpp`, `src\ofx\CMakeLists.txt`, `scripts\m0\proof_a_nuke.py`,
`dist\ofx_probe\RotoistProbe.ofx.bundle`, log `cache\Rotoist\logs\m0_proof_a.log`.

### Findings that shaped the design
1. **Nuke command name = OFX label** (`kOfxPropLabel`). `nuke.createNode("Rotoist Probe")` →
   class `OFXcom.vfxtoolset.rotoist.probe_v0`. (Final plugin label = `Rotoist` → `createNode("Rotoist")`.)
2. **Bundle dir base name must match the binary base name** (`RotoistProbe.ofx.bundle\Contents\Win64\RotoistProbe.ofx`).
3. **Nuke 17.1 already has `onnxruntime.dll` 1.17.1 loaded in-process** — our ORT 1.32 import was
   silently bound to it (`requested API version [32] ... Current ORT Version is 1.17.1`).
   Fix (kept for the real plugin):
   - rename our ORT core to **`rotoist_ort.dll`** and generate a matching import lib
     `rotoist_ort.lib` from the DLL's exports (`dumpbin /exports` → `.def` → `lib /def`);
   - **delay-load** it (`/DELAYLOAD:rotoist_ort.dll`) and explicitly `LoadLibraryW` it from our own
     bundle directory before the first ORT call (Nuke does not add the bundle dir to the DLL search
     path for dependencies);
   - provider DLL names stay `onnxruntime_providers_cuda.dll` / `onnxruntime_providers_shared.dll`
     (ORT loads them by name from the core DLL's directory).
4. **`OFX_PLUGIN_PATH` works** (single dir, Nuke scans recursively). Nuke's scan cache
   `%LOCALAPPDATA%\Temp\nuke\ofxplugincache` refreshes automatically when bundle/binary mtime changes.
5. Nuke 17 headless Write needs `views = "main"` (default is `0.25, 0.75, main` → "cannot be
   executed for multiple views").
6. Existing OFX still load (RSMB created fine in terminal mode; NeatVideo registers under another name).

### Result log (`m0_proof_a.log`)
```
[ofx] onLoad ok
[ort] preload rotoist_ort.dll: OK err=0
[ort] available providers: TensorrtExecutionProvider,CUDAExecutionProvider,CPUExecutionProvider
[ort] AppendExecutionProvider_CUDA ok
[ort] session created in 1735.3 ms
[ort] inputs: rgb (count 1), outputs: 3
[ort] run 1: 904.1 ms  outputs: interactive_lowres=[1x256x72x72] interactive_hires2=[1x64x144x144] interactive_hires4=[1x32x288x288]
[ort] run 2: 235.5 ms
[ort] run 3: 150.1 ms
[ort] RESULT: OK
```
Nuke Write (1920×1080 PNG pass-through, first frame includes probe) finished in 3.96 s, output 8130 bytes.
(ORT constant-folding warnings on the fp16 graph are harmless.)

## 5. Proof B — CorridorKey 2.0 worker prototype  ✅ PASS

Artifacts: `engine\ck_worker.py` (JSON-lines protocol + `selftest` mode), `tools\m0\make_ck_testdata.py`,
test data `cache\Rotoist\m0\ck_test\{plate_2k,hint_2k,plate_4k,hint_4k}` (synthetic green-screen-like
linear EXR plates with a moving soft subject + single-channel hint EXRs), job specs & events in the same folder.
Run with CK's conda python `C:\CorridorKey\CorridorKey2.0\_conda\envs\corridorkey\python.exe`
(Python 3.12.16, torch 2.9.1+cu128, CUDA available).

| Run | Frames | Model load | Inference | Auto VRAM | Peak alloc / reserved | Output |
|---|---|---|---|---|---|---|
| 2K (2048×1080) | 8 | 10.6 s | **9.84 s** (≈1.2 s/frame) | 80/40, low_vram=False (est 7.6 GB) | 7388 MB / 8178 MB | `out_2k\plate_2k_alpha_exr\alpha_000000..7.exr` |
| 4K (3840×2160) | 4 | 9.6 s | **29.03 s** (≈7.3 s/frame incl. warm-up) | 80/40, low_vram=True (est 5.3 GB) | 5410 MB / 7096 MB | `out_4k\plate_4k_alpha_exr\alpha_000000..3.exr` |

- Worker protocol: `hello` (python/torch/gpu/vram), `load` (backend path → model loaded once),
  `run` (job spec → CK `InferenceConfig(frame_dir_linear=True, output_format="exr", outputs={"alpha"},
  hint_quality=0.75, carry_hint=True, auto_vram=True, temp_dir=<job>)` + `run_inference` with
  `hint_video_path=hint_dir`), `result` (elapsed, alpha dir, frames, CUDA peaks) / `error`.
- Alpha sanity (frame 3, both 2K & 4K): float32, min 0, max 1, mean 0.059, fg(>0.9)=5.1 %,
  bg(<0.1)=93.3 % — matches the synthetic subject area; CK wrote all files under our cache.
- `verify_isolation.ps1` PASS after the runs → CK backend untouched.
- Note: CK's console still prints "wrote 1 output video(s)" for EXR output (cosmetic, CK wording).

## 6. Notes for M1

- SAM 3.1 **text-prompt** graphs: either self-export from `Comfy-Org/sam3.1`
  (`sam3.1_multiplex_fp16.safetensors`, public) / gated `facebook/sam3.1`, or use the already-downloaded
  SAM 3 base fp16 set for the text path in M1 while the 3.1 tracker handles propagation.
- JPEG XL stays out unless we rebuild OIIO with a working JXL link.
- ORT constant-folding warnings: can be quieted with `so.SetLogSeverityLevel(ORT_LOGGING_LEVEL_ERROR)`.
- OFX cache: installer should not need to delete it (mtime-based refresh worked), but the installer's
  doctor can clear `%TEMP%\nuke\ofxplugincache` as a repair step.

## 7. Exit criteria status

| M0 item | Status |
|---|---|
| 1. Baseline snapshot + verify script | ✅ PASS (before & after, no protected change) |
| 2. vcpkg OIIO + ORT CUDA12 SDK + OpenFX headers + DLL coexistence scan | ✅ done (coexistence proven in Proof A; JXL unavailable note) |
| 3. refenv + ONNX assets + manifest (SAM 3.1, SAM 3, ViTMatte) | ✅ refenv (torch 2.11.0+cu128 · transformers 5.27.1 · ORT 1.32.0); SAM 3.1 (promc) + SAM 3 (wkentaro) + ViTMatte S/B ONNX exported & ORT-validated; manifest 57 files / 3.66 GB |
| 4. Proof A (OFX + ORT CUDA in Nuke 17.1) | ✅ PASS (150 ms warm SAM 3.1 encoder run) |
| 5. Proof B (CK worker 2K/4K) | ✅ PASS (numbers above; isolation clean) |
| 6. OIIO capability + OCIO probe | ✅ done (`oiiotool --help` / `--colorconfiginfo` / round-trip test) |
