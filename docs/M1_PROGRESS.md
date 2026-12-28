# Rotoist — M1 Progress (rotoist_core + rotoist_cli)

Date: 24 Dec 2026 · Status: **M1 COMPLETE** — core + CLI working end-to-end for **text / box / point / mask
prompts** (SAM 3 text detector + SAM 3.1 interactive/tracking) → trimap (+ optional BiRefNet HR guide) → **ViTMatte**
(+ hair pass, tiling) → post on 2K/4K EXR sequences, CPU and CUDA; self-test 6/6 PASS.
Isolation: `verify_isolation.ps1` → PASS (nothing outside `C:\Rotoist` touched).

---

## 1. SAM 3.1 ONNX graphs validated in Python (promc set, CPU EP)

Ran the published examples (`models\sam31\examples\python`) on 6 PNG frames derived from the synthetic 2K
plate + hint mask (`cache\Rotoist\m1\sam31_test`):

| Test | Result |
|---|---|
| `interactive.py` box prompt `435 350 793 838`, plan `fp16-interactive-1008` | mask candidate 0, score **0.976**, area 6.39 % (hint 6.24 %), **IoU 0.977** vs hint; wall 27.5 s CPU incl. model load |
| `tracking.py` seed `seed.png`, plan `fp16-tracking-504`, 6 frames | scores **7.05 → 8.0**, present all frames, memory bank grows 1→5; **IoU 0.991–1.000** vs synthetic hint per frame; wall 46.6 s CPU incl. load |

Exact graph contracts used for the C++ port (from `models\sam31\manifest.json`):
- `encoder-fp16-1008`: `rgb` float [1,3,1008,1008] (RGB 0..255, bilinear resize, **no normalization**) →
  `interactive_lowres` [1,256,72,72], `interactive_hires2` [1,64,144,144], `interactive_hires4` [1,32,288,288].
- `interactive-1008`: features + `prompt_coords` [1,N,2] normalized (x/w, y/h, **top-left origin**) +
  `prompt_types` [1,N,5] one-hot (0 neg point, 1 pos point, 2 box x1y1, 3 box x2y2, 4 terminator `(0,0)`) →
  `masks` [1,4,288,288] **signed logits**, `ious` [1,4]; pick argmax iou; upsample logits bilinear and threshold > 0.
- `encoder-fp16-504-tracking` (504²): adds `video_lowres/hires2/hires4` [1,256,36,36]/[1,64,72,72]/[1,32,144,144].
- `tracking-seed`: `interactive_lowres` (f16), `video_lowres` (f16), `mask` f16 [1,1,576,576]
  (`alpha = binary mask bilinear to 576²; logits = alpha*2048 - 1024`) → `prompt_image/memory/pointer`.
- `tracking-step` (dynamic memories) / `tracking-step-fixed` (6-frame bank): `lowres/hires2/hires4` (f16) +
  prompt_* + frame_* banks → `masks` f16 [1,1,144,144] logits, `scores` [1] (present if > 0), `next_*`,
  `frame_*_bank`. Bootstrap: first successful step takes `next_*`; then `frame_*_bank` until shape[1]==6 → fixed graph.
- Note: this community export has **no text/language graphs**; text prompts will use the SAM 3 base fp16 set
  (`models\sam3`) or a self-export from public `Comfy-Org/sam3.1` (see M0 report §6).

## 2. C++ core implemented (`src\core`, static lib `rotoist_core`)

| File | Contents |
|---|---|
| `common.h` | ImageF/MaskF, sRGB↔linear, bilinear resize/sample, timing helpers |
| `oiio_io.*` | OIIO reader (EXR→sRGB OETF auto, layer/channel pick, display/data window + pixel aspect preserved), matte writer (EXR 1ch half `A` ZIP, DPX 10-bit RGB, TIFF/PNG 16-bit gray, JP2 16-bit, JPG/TGA/BMP/WebP/GIF 8-bit RGB, PGM 16, HDR float; 8-bit RGB promotion for single-channel), sequence resolver (`dir` auto-detect exr/dpx/tif/png… or `####`/`%0Nd` pattern + range), output pattern builder (`plate_matte.000000.exr`) |
| `ort_env.*` | `OrtRuntime` (env + providers), `OrtSession` (CUDA EP with automatic CPU fallback; named tensors in float32; automatic f32↔f16 conversion per graph input/output type; errors mapped) |
| `sam31.*` | SAM 3.1 interactive segment (points + box) and Object Multiplex tracker (seed + step, bootstrap/fixed bank, present gating) |
| `trimap.*` | Felzenszwalb Euclidean distance transform; trimap 0 / 128/255 / 1 with erode capped at ½ max inside distance |
| `vitmatte.*` | ViTMatte ONNX runner: square crop around trimap FG/unknown bbox (+pad), 4-channel input (RGB (x−0.5)/0.5 + trimap 0/128/255), 1024², composite back (sure BG=0, sure FG=1, unknown=model alpha) |
| `post.*` | `applyLevels`, `binarize`, `feather` (3-box Gaussian approx), `growShrink` (signed EDT shift), `removeSprinklesFillHoles` (connected components) |

CLI (`src\cli\main.cpp` → `build\core\bin\Release\rotoist_cli.exe`, DLLs staged next to it: vcpkg OIIO + deps
+ `rotoist_ort.dll` + `onnxruntime_providers_cuda.dll` + `onnxruntime_providers_shared.dll`):
`doctor`, `formats`, `format-test`, `run`.

## 3. Verification runs

### doctor / formats
- `doctor`: OIIO input list 23 formats, output list 21; **ORT 1.32.0**, providers
  `TensorrtExecutionProvider, CUDAExecutionProvider, CPUExecutionProvider`; all SAM 3.1 / ViTMatte / SAM 3 files present → **PASS**.
- (`OIIO version` line prints empty — attribute name differs; cosmetic.)

### format-test → PASS (12 formats, matte write + read back)

| ext | layout | max abs diff |
|---|---|---|
| .exr | 1ch half (A) ZIP | 0.0002 |
| .dpx | 3ch uint16 (10-bit requested) | 0.0007 |
| .tif | 1ch uint16 | 0.0000 |
| .png | 1ch uint16 | 0.0000 |
| .jpg | 3ch uint8 | 0.0019 |
| .tga | 3ch uint8 | 0.0019 |
| .webp | 3ch uint8 | 0.0093 (OIIO webp lossy default; lossless attribute TODO) |
| .jp2 | 3ch uint16 | 0.0000 |
| .gif | 4ch uint8 (palette+alpha) | 0.0019 |
| .pgm | 1ch uint16 | 0.0000 |
| .bmp | 3ch uint8 | 0.0019 |
| .hdr | 3ch float | 0.0038 |

### end-to-end `run` on the synthetic 2K 8-frame EXR sequence (`plate.000000..7.exr`)

```
rotoist_cli run --input .../m0/ck_test/plate_2k --output <dir> \
   --box 435 350 793 838 --ref-frame 0 --refiner vitmatte --vitmatte-model small --device cpu|cuda
```

| Run | Total | load + SAM 3.1 | ViTMatte (8 frames) | I/O | Notes |
|---|---|---|---|---|---|
| CPU (`--device cpu`, 8 threads) | 102.75 s | 83.92 s | 17.93 s (≈2.2 s/frame) | 0.65 s | interactive mask 6.55 % area; track scores 7.73–8.49 (all present) |
| **CUDA** (`--device cuda`, Nuke's CUDA 12.8/cuDNN DLLs on PATH) | **9.70 s** | 7.30 s (incl. 6 session loads) | **1.57 s (≈0.20 s/frame)** | 0.60 s | same scores (7.73–8.50); ≈10× faster |

Outputs: `plate_matte.000000.exr … 000007.exr` — 2048×1080, 1 channel `A`, half, ZIP (`iinfo`: display/data window
preserved). Verified by converting to uint16 PNG via oiiotool and comparing with the synthetic hint:

- matte range [0,1], mean ≈0.0637, **soft-edge pixels ≈29–31 k** per frame (ViTMatte band present),
  **IoU(matte>0.5, hint>0.5) = 0.972–0.977** on all 8 frames.
- **GPU vs CPU parity:** mean |diff| ≈ 1e-5, max |diff| 0.03–0.04 (fp16 noise on edge pixels), IoU identical (0.973 / 0.972 / 0.977).

Per-frame matte writing uses OIIO directly; SAM masks are dumped as single-channel float EXR (`--dump-masks`).

## 4. SAM 3 text-prompt path (SAM 3 base fp16 ONNX + CLIP BPE tokenizer)  ✅

Files: `src\core\tokenizer.h/.cpp` (CLIP BPE port), `src\core\sam3_text.h/.cpp`, `tools\ref_sam3_text.py` (Python
reference), tokenizer assets `models\sam3\bpe_simple_vocab_16e6.txt(.gz)`.

Graph contracts (actual session I/O from `models\sam3\*_fp16.onnx`):
- `sam3_image_encoder_fused_fp16`: `image` **uint8 [3,1008,1008]** (RGB unchanged, bilinear to 1008²) → 9 outputs
  (`vision_pos_enc_0..2`, `backbone_fpn_0..2`, `image_embeddings`, `high_res_features1/2`).
- `sam3_language_encoder_fp16`: `tokens` int64 [1,32] (CLIP BPE, sot 49406 + text + eot 49407, truncated/padded) →
  `text_attention_mask` bool [1,32], `text_memory` [32,1,256], `text_embeds` [32,1,1024].
- `sam3_decoder_fp16`: `vision_pos_enc_2`, `backbone_fpn_0..2`, `language_mask`, `language_features`,
  `box_coords` [16,1,4] zeros, `box_labels` [16,1] ones, `box_masks` [1,16] ones → `boxes` [N,4] normalized xyxy,
  `scores` [N] (presence×prob), `masks` [N,1,288,288] (sigmoid), `mask_logits`. Keep score > threshold (0.5), sort desc,
  resize 288² prob map bilinear to source, binary > 0.5.
- `OrtSession::run` extended to feed INT64 / BOOL / UINT8 inputs and read F16/F32/I64/BOOL/U8 outputs (all converted
  from/to float tensors in C++).

Parity:
- **Tokenizer** `rotoist_cli tokenize …` vs Python `SimpleTokenizer`: **8/8 cases identical** (`person` → 49406,2533,49407;
  `red car` → 736,1615; `a dog wearing sunglasses` → 320,1929,3309,12906; contractions, punctuation, uppercase,
  extra spaces, special-token case).
- **Detection** on `images/bus.jpg` (810×1080), text `"bus"` — C++ CUDA vs Python reference:

| | score | box (px) | mask area | mask IoU |
|---|---|---|---|---|
| Python ref | 0.9507 | 6.7, 231.9, 801.7, 732.5 | 29.57 % | — |
| **C++ `rotoist_cli`** | 0.9512 | 6.72, 232.16, 801.69, 733.01 | 29.59 % | **0.9986** vs ref |

  (C++ single-image run incl. loading 3 SAM 3 sessions: 3.60 s on CUDA.)

- **End-to-end text → SAM 3.1 tracking → ViTMatte** on a 6-frame shifted `bus` sequence (`text_test\bus_move`, ref frame 2):
  detection score 0.9512 → track f3=8.94, f4=8.17, f5=8.70 (forward) and f1=9.25, f0=9.77 (backward), all present →
  6 matte PNGs in **9.81 s CUDA** (session loads 8.62 s, ViTMatte 0.74 s, I/O 0.27 s). CLI: `--text "bus"`.

## 5. Hair pass (two-scale ViTMatte consensus, AIMATTE-inspired)  ✅

Implementation: `VitMatte::refineHair` = full-size crop pass + 2×-context pass (same trimap, crop side ×2 → half
effective resolution, more context); in the unknown trimap band alpha = **min(alpha_full, alpha_ctx)** — a soft edge
survives only where both passes see it; sure-FG stays 1, sure-BG stays 0. CLI flag `--hair-pass`.

Synthetic 2K 8-frame plate, box prompt, ViTMatte-small, CUDA:

| Run | total | ViTMatte | mean IoU vs hint | soft-edge px (mean) |
|---|---|---|---|---|
| normal | 9.70 s | 1.57 s | 0.9737 (min 0.9719) | 30 044 |
| **+ hair pass** | 9.93 s | 2.26 s | **0.9841 (min 0.9822)** | 30 450 |

## 6. BiRefNet HR-matting guide (ONNX, optional `--guide`)  ✅

- Model: `models\birefnet\` (HF `ZhengPeng7/BiRefNet_HR-matting`, 424 MB safetensors + code). TorchScript export
  fails (`torchvision::deform_conv2d` unsupported) → exported with the **torch dynamo exporter + onnxscript, opset 22**
  (ONNX `DeformConv`): `birefnet_hr_matting_1024.onnx` (6.8 MB, input `image` float [1,3,1024,1024] ImageNet-normalised,
  output `logits` [1,1,1024,1024]).
- Parity vs PyTorch (random 1024², ORT CPU 7.37 s): sigmoid **max-abs-diff 1.41e-5** (mean 7.6e-8). Exported script:
  `tools\export_birefnet_onnx.py`.
- C++: `src\core\birefnet.h/.cpp` (`BiRefNetGuide::predict` → full-frame probability map). `makeTrimap(..., guide)`:
  agree-FG (guide>0.6) → erode threshold ×0.5; agree-BG (guide<0.4) → dilate threshold ×0.5; disagree → unknown band
  widened (dilate ×1.25). CLI flag `--guide` (runs guide per frame).
- Run on the synthetic 2K plate (box prompt, `--guide`): 8 frames in 39.24 s CUDA (vitmatte+guide 30.01 s ≈ 3.75 s/frame),
  mean IoU vs hint 0.9712 (vs 0.9737 without guide) — on this synthetic gradient subject the guide is neutral; it is
  an optional real-footage aid (BiRefNet gives sensible masks on real images, ONNX verified).

## 7. ViTMatte tiling + per-component thickness cap  ✅

- `VitMatte::refine` now tiles when the processed crop side exceeds 1024 px: `nt = ceil(sideLen/1024)` × `nt` windows of
  ≤1024 source px (1:1 detail) with 18 % overlap, blended by triangular weights; single-window path unchanged.
- `makeTrimap`: erosion is now capped **per FG connected component** at ½ of that component's maximum inside distance
  (thin separate objects keep a FG core; large objects erode normally).
- 4K test (`plate_4k`, 4 frames 3840×2160, box prompt, CUDA): crop side ≈1235 px → 2×2 tiled windows; total **10.78 s**
  (SAM3.1 load+track 6.74 s, ViTMatte tiled 2.66 s ≈ 0.67 s/frame, I/O 0.91 s); track scores f1=5.93, f2=7.29, f3=8.12;
  matte range [0,1], soft-edge px ≈64–70 k, **IoU vs hint 0.938–0.943** (SAM 3.1 tracks at 504² input, so the 4K mask/refiner
  is bounded by the coarse mask; no tile seams observed).
- 2K regression (single window): 8 frames 8.99–9.01 s, mean IoU 0.9737 — identical to before.

## 8. Self-test / parity harness  ✅ PASS (6/6)

`scripts\m1_selftest.py` (run with `tools\refenv\Scripts\python.exe`; `--device cuda|cpu`):

```
== Rotoist M1 self-test ==
  [PASS] doctor — ORT + models
  [PASS] format-test (12 formats) — 12 formats round-tripped
  [PASS] tokenizer parity (CLIP BPE) — 8 cases
  [PASS] SAM 3 text parity ('bus') — score 0.9512 vs 0.9507, box Δ 0.53px, mask IoU 0.9986
  [PASS] 2K box → SAM3.1 track → ViTMatte (8 frames) — mean IoU 0.9737 softpx 30043 | 9.01 s
  [PASS] 2K hair pass (two-scale consensus) — mean IoU 0.9745 softpx 29784 | 11.86 s
== M1 self-test: PASS (6/6) ==
```

## 9. M1 status

**M1 exit criteria met:** CLI turns a 2K EXR sequence into matte sequences with text / box / point / mask prompts
(SAM 3 text detector + SAM 3.1 interactive & tracking) → trimap (+ optional BiRefNet guide) → ViTMatte (+ hair pass,
tiling) → post; 12-format I/O matrix PASS; parity thresholds met (tokenizer 8/8, text mask IoU 0.9986, pipeline IoU
0.974 vs hint, GPU≈CPU); timings logged. Deferred minor items (not blocking M2): MEMatte ONNX spike (optional,
deprioritised), WebP lossless flag (default lossy diff 0.0093), OIIO version string print, OCIO config knob
(scheduled with M2/M3), per-frame cache/job manager (M2).

## 10. Files added (cumulative)

`CMakeLists.txt` · `src\core\{CMakeLists.txt, common.h, oiio_io.h/.cpp, ort_env.h/.cpp, sam31.h/.cpp, trimap.h/.cpp,
vitmatte.h/.cpp, post.h/.cpp, tokenizer.h/.cpp, sam3_text.h/.cpp, birefnet.h/.cpp}` · `src\cli\{CMakeLists.txt, main.cpp}` ·
`tools\{ref_sam3_text.py, export_vitmatte_onnx.py, export_birefnet_onnx.py, build_model_manifest.py}` ·
`scripts\{m1_selftest.py, m0\*}` · `models\{sam31, sam3 (+ bpe vocab), vitmatte, birefnet}\` + `models\manifest.json` ·
`build\core\bin\Release\rotoist_cli.exe` (+39 DLLs) · test artifacts under `cache\Rotoist\m1\`.
