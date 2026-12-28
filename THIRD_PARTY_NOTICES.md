# Rotoist - Third-Party Notices

Rotoist 1.2.0 is a native C++ OpenFX plugin for Foundry Nuke 17.1 (Windows). Rotoist's own source code
and documentation are licensed under the **Apache License, Version 2.0** (see `LICENSE` and `NOTICE`),
except where a file says otherwise. Third-party components keep their own licences, summarised here.
Full licence texts are in `licenses\` and are copied into
`dist\ofx\Rotoist.ofx.bundle\Contents\Resources\Licenses\` for the bundled runtime libraries; model
licence copies are also included with the exported model package.

Rotoist is an independent project and is not affiliated with, sponsored or endorsed by Foundry
(Nuke), Corridor Digital LLC (CorridorKey), Meta Platforms, Inc. (SAM) or the model authors. All
product and company names are trademarks of their respective owners.

## Bundled runtime libraries

- **OpenImageIO 3.2.1.2** - Apache License 2.0. https://github.com/AcademySoftwareFoundation/OpenImageIO
  Full text: `licenses\vcpkg\openimageio.txt`.
- **OpenColorIO 2.6.0** - Apache License 2.0. https://github.com/AcademySoftwareFoundation/OpenColorIO
  Full text: `licenses\vcpkg\opencolorio.txt`.
- **OpenColorIO-Config-ACES 4.0.0** (`studio-config-v4.0.0_aces-v2.0_ocio-v2.5.ocio`) - Apache License 2.0.
  https://github.com/AcademySoftwareFoundation/OpenColorIO-Config-ACES `licenses\ocio-config-ACES-LICENSE.txt`.
- **OpenEXR 3.5.5 / Imath 3.2.x** - BSD-3-Clause. `licenses\vcpkg\openexr.txt`, `imath.txt`.
- **ONNX Runtime 1.32.0 (win-x64-gpu, CUDA 12)** - MIT. https://github.com/microsoft/onnxruntime
  `licenses\onnxruntime\LICENSE.txt` and `ThirdPartyNotices.txt` (includes CUDA/other component notices).
  No NVIDIA runtime DLLs are bundled; Nuke 17.1 supplies the CUDA/cuDNN runtime DLLs.
- **OpenFX headers (ASWF)** - BSD-3-Clause. https://github.com/AcademySoftwareFoundation/openfx
  `licenses\openfx-LICENSE.md`.
- **Other DLLs bundled with the OpenImageIO plugin set** (vcpkg): libtiff 4.7.2, libpng 1.6.59, libjpeg-turbo,
  libwebp 1.6.0, OpenJPEG 2.5.4, OpenJPH, GIFLIB 6.1.3, libjxl, zlib, libdeflate, zstd, bzip2, liblzma, expat,
  brotli, lcms2, fmt, highway, yaml-cpp, robin-map, pystring, minizip-ng. Each package's copyright/licence file
  is installed in `licenses\vcpkg\<package>.txt`; those files are authoritative.

The build tooling and export-only Python packages (`torch`, `torchvision`, `transformers`, `requests`, listed
in `tools\requirements.txt`) are not redistributed with Rotoist; the runtime helper environment only installs
`numpy`, `pillow` and `onnxruntime-gpu` from PyPI (see `tools\requirements-runtime.txt`).

## Models (not part of the OFX bundle; installed under `models\`)

`models\manifest.json` records source, size, SHA-256 and licence notes for every model file. Model weights are
**not** covered by Rotoist's Apache-2.0 licence. **Review each model licence before commercial use.**

| Model set | Source | Licence | Notes |
|---|---|---|---|
| **SAM 3.1** (`sam31\`) | community ONNX export `promc/sam3.1-onnx`; base model `facebook/sam3.1` | **SAM License** (Meta, 19 Nov 2025); exporter code `muggled_sam` Apache-2.0 | Interactive + mask-seeded tracking graphs; community export is experimental. Redistribution/use must comply with the SAM Agreement (copy provided, trade-control and end-use restrictions, no reverse engineering). Copies: `licenses\models\SAM-LICENSE.txt`, `muggled_sam-LICENSE.txt`. |
| **SAM 3 base** (`sam3\`, optional) | public fp16 ONNX `wkentaro/sam3-onnx-models-v0.7.0`; base model `facebook/sam3` | **SAM License** (Meta) | Legacy text-prompt path (not used by the simple workflow; skipped by default, installer `/Full` adds it). Copy: `licenses\models\SAM3-LICENSE.txt`. |
| **ViTMatte-S / ViTMatte-B** (`vitmatte\`) | `hustvl/vitmatte-small-composition-1k` / `hustvl/vitmatte-base-distinctions-646`, exported to ONNX | **Code MIT** (Hust Vision Lab); HF model cards declare **Apache-2.0** for the weights | Trained on Composition-1k / Distinctions-646, research-oriented matting datasets — check dataset terms before redistribution. Copies: `licenses\models\vitmatte-code-LICENSE.txt`, `vitmatte-weights-LICENSE.txt`. |
| **BiRefNet HR-matting** (`birefnet\`) | `ZhengPeng7/BiRefNet_HR-matting`, exported to ONNX | **MIT** (Copyright 2024 ZhengPeng) | Optional trimap guide only; trained on research matting datasets. Copy: `licenses\models\birefnet-LICENSE.txt`. |
| **Object classifier** (`classifier\`) | MobileNetV3-Small exported from torchvision `MobileNet_V3_Small_Weights.DEFAULT` | **torchvision BSD-3-Clause** | Weights trained on **ImageNet-1K** (research/benchmark dataset terms) — provenance note; used for friendly labels in the Selector. Missing model is harmless: Rotoist falls back to generic `object` + geometry metrics. Copy: `licenses\classifier-torchvision-LICENSE.txt`. |

Model files fetched from Hugging Face or shipped in the exported-model package are redistributed only with the
licence texts above. The optional `sam3` text set is **not** downloaded by default; use `install.cmd /Full`
(or `tools\fetch_models.py --download --set sam3`) to install it.

Not shipped: MEMatte (not integrated), PixelMatte Ultra (parked, not downloaded), watchlist models
(MatAnyone-E, VideoMaMa++, LTX-2.5 Alpha-Gen — not bundled).

## CorridorKey 2.0 (external, read-only, not redistributed)

CorridorKey 2.0 is an independent third-party tool by Corridor Digital LLC. It is **not** included in
Rotoist, this repository or its release assets, and no CorridorKey code or weights are mirrored by Rotoist.
The one-command installer only automates downloading CorridorKey directly from its upstream repositories
(GitHub `nikopueringer/CorridorKey2.0` and Hugging Face `nikopueringer/CorridorKey2.0`) after the user
explicitly accepts the Corridor Key Licence. Rotoist then uses the installed backend **read-only** through
its public runtime API (`engine\ck_worker.py` in the backend's own Python environment); no files are written
inside the backend during normal use.

**Corridor Key Licence 2.0** (Copyright Corridor Digital LLC): CC BY-NC-SA 4.0 plus additional terms, including:

- You may use the tool for any lawful purpose, **including processing images as part of a commercial
  project**; images/video you produce with the tool are yours and may be used commercially.
- You may **not** repackage, redistribute, sublicense or sell the tool or its weights (in whole or in part),
  nor charge for access to its code or model weights.
- You may **not** offer paid API/inference services using the tool.
- Released derivatives/forks must be free of charge and share the same licence, keeping the "CorridorKey"
  name in a reasonably prominent position.
- **Commercial software integration** requires a separate written agreement from Corridor Digital
  (`contact@corridordigital.com`).
- Legal entities with more than **US$20 million** gross revenue in the most recently completed fiscal year
  need a paid CorridorKey plugin seat for each user (`https://corridorkey.com`).
- Attribution: include the name "CorridorKey" in attribution notices.

The full text is distributed with CorridorKey (`LICENSE` in the backend folder) and at
<https://github.com/nikopueringer/CorridorKey2.0>. CorridorKey depends on third-party foundation models with
their own licences (C-RADIOv4-SO400M — NVIDIA Open Model License; MoGe-2 ViT-B — MIT; RVM small — Apache-2.0
code / CC-BY 4.0 weights), fetched by CorridorKey's own `scripts\download_weights.py`; see CorridorKey's
`THIRD_PARTY_NOTICES.md`. Rotoist does not redistribute those components either.

The separate CorridorKey 2.0 Nuke plugin was consulted for UX patterns only (cache-folder Group node,
Read+Switch, Create Reads); no code was copied from it. Rotoist's own CorridorKey worker and Nuke loader are
independent implementations. If you redistribute Rotoist, state clearly that CorridorKey 2.0 is not included
and remains under its own licence.

## Attribution for consulted / adapted code patterns

- **AIMATTE / FreeAiMatte** - Copyright (c) 2026 PRUDHVIV, MIT License, https://github.com/prudhvi7780/AIMATTE.
  Rotoist's single-file OFX plugin layout/boilerplate pattern and two-scale hair-consensus pass are adapted from
  the MIT-licensed AIMATTE project (see comments in `src\ofx\Rotoist.cpp`, `src\core\vitmatte.h`). A reference
  copy lives in `tools\_ref\` and is not compiled into the product.

```
MIT License

Copyright (c) 2026 PRUDHVIV (AIMATTE)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

- **AlphaGenSAM / nuke-alphagen-ofx** (MIT), **ST-ROTO** (Apache-2.0), **AIFX** (BSD-3), **ViTMatte-for-Nuke** (MIT):
  installer discipline, OFX/worker-staging patterns and trimap conventions were studied as references; no code
  copied (credit only). See `docs\INSPIRATION.md`.
- **Sammie-Roto-Panda** (GPL-3.0), **CorridorKey 2.0 Nuke plugin** (Corridor Key Licence), **LiveActionAOV**,
  **ONYX / MAGIC-ROTO**: ideas only — no code copied.
- **tools\_ref\** contains third-party reference files (AIMATTE sample code, SAM3 ONNX inference examples,
  tokenizer reference files) kept for development reference only; they are not compiled, linked, or shipped in the
  OFX bundle, and remain under their respective upstream licences.

## Verification references

- ONNX Runtime CUDA EP docs: https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html
- SAM 3 / 3.1: https://github.com/facebookresearch/sam3 · https://huggingface.co/facebook/sam3.1
- SAM 3.1 ONNX: https://huggingface.co/promc/sam3.1-onnx · SAM 3 ONNX: https://huggingface.co/wkentaro/sam3-onnx-models-v0.7.0
- ViTMatte: https://github.com/hustvl/ViTMatte · BiRefNet: https://github.com/ZhengPeng7/BiRefNet
- CorridorKey 2.0: https://github.com/nikopueringer/CorridorKey2.0
