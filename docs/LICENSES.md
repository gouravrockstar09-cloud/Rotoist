# Rotoist - Licences & Compliance

Rotoist 1.2.0's own source code and documentation are licensed under the **Apache License, Version 2.0**
(`LICENSE`, `NOTICE`, SPDX: `Apache-2.0`). Third-party components keep their own licences, listed below.
Full notice texts are in `licenses\` and are copied into
`dist\ofx\Rotoist.ofx.bundle\Contents\Resources\Licenses\` for the bundled runtime libraries; model
licence copies ship with the exported model package (`models\Licenses\`).

Rotoist is an independent project and is not affiliated with, sponsored or endorsed by Foundry (Nuke),
Corridor Digital LLC (CorridorKey), Meta Platforms, Inc. (SAM) or the model authors. All product and
company names are trademarks of their respective owners.

## 1. Bundled runtime libraries (shipped in the OFX bundle / CLI)

| Component | Version | Licence | Notice file |
|---|---|---|---|
| **OpenImageIO** | 3.2.1.2 | Apache-2.0 | `licenses\vcpkg\openimageio.txt` |
| **OpenColorIO** | 2.6.0 | Apache-2.0 | `licenses\vcpkg\opencolorio.txt` |
| **OpenColorIO-Config-ACES** (studio config v4.0.0, ACES 2.0, OCIO v2.5) | 4.0.0 | Apache-2.0 | `licenses\ocio-config-ACES-LICENSE.txt` |
| **OpenEXR** | 3.5.5 | BSD-3-Clause (see file) | `licenses\vcpkg\openexr.txt` |
| **Imath** | 3.2.x | BSD-3-Clause | `licenses\vcpkg\imath.txt` |
| **libtiff** | 4.7.2 | libtiff licence (BSD-like) | `licenses\vcpkg\tiff.txt` |
| **libpng** | 1.6.59 | libpng licence | `licenses\vcpkg\libpng.txt` |
| **libjpeg-turbo** | 3.x | BSD-3-Clause / IJG / zlib (see file) | `licenses\vcpkg\libjpeg-turbo.txt` |
| **libwebp** | 1.6.0 | BSD-3-Clause | `licenses\vcpkg\libwebp.txt` |
| **OpenJPEG** | 2.5.4 | BSD-2-Clause | `licenses\vcpkg\openjpeg.txt` |
| **OpenJPH** | 0.32.x | BSD-2-Clause (see file) | `licenses\vcpkg\openjph.txt` |
| **GIFLIB** | 6.1.3 | MIT | `licenses\vcpkg\giflib.txt` |
| **libjxl** (bundled DLLs; this OIIO build reports no JPEG XL codec) | 0.11.x | BSD-3-Clause | `licenses\vcpkg\libjxl.txt` |
| **zlib**, **libdeflate**, **zstd**, **bzip2**, **liblzma**, **expat**, **brotli**, **lcms2**, **fmt**, **highway**, **yaml-cpp**, **robin-map**, **pystring**, **minizip-ng** | vcpkg pinned | permissive (see files) | `licenses\vcpkg\<package>.txt` |
| **ONNX Runtime** (CUDA 12 build; `rotoist_ort.dll` + CUDA/shared providers) | 1.32.0 | MIT + ThirdPartyNotices | `licenses\onnxruntime\LICENSE.txt`, `ThirdPartyNotices.txt` |
| **OpenFX headers** (vendored at build time) | ASWF OpenFX | BSD-3-Clause | `licenses\openfx-LICENSE.md` |
| **AIMATTE / FreeAiMatte** (adapted OFX layout/boilerplate + hair-consensus pattern) | MIT | `THIRD_PARTY_NOTICES.md`, `licenses\THIRD_PARTY_NOTICES.md` |
| **torchvision** (analysis helper / classifier export; fetched from PyPI into `tools\refenv`, not in the OFX bundle) | `tools\refenv` Python env | BSD-3-Clause | `licenses\classifier-torchvision-LICENSE.txt` |

`licenses\vcpkg\` contains the copyright/licence file installed by vcpkg for each package (including build-only
helper ports that are not shipped; the authoritative text is the named file). No GPL/AGPL or CC BY-NC-SA code
is linked or copied into Rotoist. The runtime helper environment installs `numpy`, `pillow` and
`onnxruntime-gpu` from PyPI (their licences remain with the packages); export tooling (`torch`, `torchvision`,
`transformers`, `requests`) is optional and not redistributed.

## 2. Models (`models\` - not part of the OFX bundle; installed separately or from the exported-model release asset)

`models\manifest.json` records source, licence note, size and SHA-256 for every file (runtime files only).
**Review each model licence before commercial use.** Model weights are not covered by Rotoist's Apache-2.0 licence.

| Model set | Source | Code / weights licence | Notes |
|---|---|---|---|
| **SAM 3.1** (`sam31\`) | community ONNX export `promc/sam3.1-onnx`; base model `facebook/sam3.1` | **SAM License** (Meta, 19 Nov 2025); exporter code Apache-2.0 (`muggled_sam`) | Interactive + mask-seeded tracking graphs; community export is experimental. Redistribution/use under the SAM Agreement: provide the licence copy, comply with trade-control and end-use restrictions (no ITAR/military/nuclear/espionage/guns), no reverse engineering. Copies: `licenses\models\SAM-LICENSE.txt`, `muggled_sam-LICENSE.txt` |
| **SAM 3 base** (`sam3\`) | public fp16 ONNX `wkentaro/sam3-onnx-models-v0.7.0`; base model `facebook/sam3` | **SAM License** (Meta) | Legacy text-prompt path; **not used by the simple workflow**. Skipped by default installer (optional; `/Full` or `fetch_models.py --download --set sam3` adds it). Copy: `licenses\models\SAM3-LICENSE.txt` |
| **ViTMatte-S / ViTMatte-B** (`vitmatte\`) | exported locally from `hustvl/vitmatte-small-composition-1k` / `hustvl/vitmatte-base-distinctions-646` | **Code MIT** (Hust Vision Lab); HF model cards declare **Apache-2.0** for the weights | Trained on Composition-1k / Distinctions-646, research-oriented matting datasets — dataset terms have not been independently verified; review before commercial redistribution. Copies: `licenses\models\vitmatte-code-LICENSE.txt`, `vitmatte-weights-LICENSE.txt` |
| **BiRefNet HR-matting** (`birefnet\`) | `ZhengPeng7/BiRefNet_HR-matting`; local ONNX export | **MIT** (Copyright 2024 ZhengPeng) | Optional trimap guide only; trained on research matting datasets. Copy: `licenses\models\birefnet-LICENSE.txt` |
| **Classifier** (`classifier\mobilenet_v3_small.onnx` + `imagenet_labels.json`) | local export `tools\export_classifier_onnx.py` from `torchvision.models.MobileNet_V3_Small_Weights.DEFAULT` | torchvision **BSD-3-Clause**; weights trained on **ImageNet-1K** (research/benchmark dataset terms) | Optional auto-label model for the simple node, included in the exported-model package for friendly labels; if missing, labels fall back to generic `object` + geometry metrics. Licence copy: `licenses\classifier-torchvision-LICENSE.txt` |

What the one-command installer downloads:

- **Exported models zip** (`Rotoist-1.2.0-models-exported.zip`): ViTMatte S/B ONNX, BiRefNet HR-matting ONNX
  (+ `.data`), classifier ONNX + labels, `manifest.json`, and `models\Licenses\` copies of the model licences.
- **Hosted SAM 3.1** via `tools\fetch_models.py --download --set sam31` directly from Hugging Face
  (`promc/sam3.1-onnx`) with SHA-256 verification; `models\Licenses\` carries the SAM License copy.
- **Optional SAM 3** via `--set sam3` (`/Full`).

## 3. CorridorKey 2.0 (external, read-only, not redistributed)

CorridorKey 2.0 is developed by Corridor Digital LLC and is **not** included in Rotoist, this repository or
its release assets. Rotoist starts its runtime API (`corridorkey/runtime.py`) through `engine\ck_worker.py` in
CK's own Python environment, read-only: no files are written inside the CK backend during normal use; staging and
output go to Rotoist's cache.

The one-command installer (`install.cmd`) only automates fetching CorridorKey **directly from upstream**
(GitHub `nikopueringer/CorridorKey2.0`, then its official `scripts\download_weights.py` from Hugging Face and
publisher URLs) after the user explicitly accepts the Corridor Key Licence. Declining leaves Rotoist usable in
object modes (ViTMatte/SAM); CorridorKey keying and CorridorKey refinements need the backend.

**Corridor Key Licence 2.0** (Copyright Corridor Digital LLC) = CC BY-NC-SA 4.0 + additional terms:

- **Permitted:** any lawful use, **including processing images/video as part of a commercial project**; the
  footage/images you produce with CorridorKey are yours and may be used commercially.
- **No repackaging/resale:** may not repackage, redistribute, sublicense or sell CorridorKey or its weights, in
  whole or in part, as a standalone or competing product; may not charge for access to its code or weights.
- **No paid API/inference services.**
- **Derivatives:** released forks/derivatives/modified versions must be publicly available free of charge
  (donations/pay-what-you-want with a free option allowed) and distributed under the same licence, retaining
  the "CorridorKey" name in a reasonably prominent position.
- **Commercial software integration:** operating a commercial software package or inference service and
  incorporating CorridorKey requires a separate written agreement (`contact@corridordigital.com`).
- **Large organisations:** legal entities with more than US$20,000,000 gross revenue in the most recently
  completed fiscal year need a paid CorridorKey plugin seat for each individual user (`https://corridorkey.com`).
- **Attribution:** include "CorridorKey" in attribution notices.

Rotoist does not redistribute CorridorKey, so Rotoist's Apache-2.0 licence does not change CorridorKey's terms.
If you later monetise Rotoist or host an inference service that uses CorridorKey, obtain written agreement from
Corridor Digital first. CorridorKey's own third-party foundation models (C-RADIOv4-SO400M — NVIDIA Open Model
License; MoGe-2 ViT-B — MIT; RVM small — Apache-2.0 code / CC-BY 4.0 weights) are fetched by CorridorKey's
`download_weights.py` under their own licences; see CorridorKey's `THIRD_PARTY_NOTICES.md`. The separate
CorridorKey 2.0 Nuke plugin was consulted read-only for UX patterns (cache-folder-first Group node, internal
Write + hidden state, Read + Switch/backdrop, Create Reads) — ideas/UX only, no code copied.

## 4. Attribution & ideas

See `docs\INSPIRATION.md` for the full list of projects consulted and what was taken (ideas, installer patterns,
boilerplate patterns, MIT/Apache/BSD references). `THIRD_PARTY_NOTICES.md` contains the consolidated notices.

## 5. Compliance checklist

1. Rotoist code is Apache-2.0; keep `LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md`, `licenses\` and bundle
   `Contents\Resources\Licenses` with every binary/source distribution.
2. Model files stay under their own licences: SAM License (copy included), ViTMatte (MIT code + Apache-2.0
   weights declared; dataset provenance note), BiRefNet (MIT), classifier (torchvision BSD-3 + ImageNet
   provenance note). Do not strip licence copies from `models\Licenses\`.
3. Do not bundle, mirror or charge for CorridorKey 2.0 or its weights; the installer fetches it from upstream
   only after explicit licence acceptance. Make clear that CorridorKey is not included in Rotoist release assets.
4. Label models/CorridorKey where the UI exposes them (tooltip/How-to/README); keep the non-affiliation and
   trademark notices.
5. Do not copy code from GPL (e.g. Sammie-Roto-Panda) or CC BY-NC-SA (CorridorKey) projects into Rotoist.
