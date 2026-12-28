# Bundled licence files

This folder collects the third-party licence/notice texts that ship with Rotoist. It is copied into the OFX
bundle at `dist\ofx\Rotoist.ofx.bundle\Contents\Resources\Licenses\` by the build (`src\ofx\CMakeLists.txt`);
the Rotoist `LICENSE` (Apache-2.0), `NOTICE` and `THIRD_PARTY_NOTICES.md` are copied there as well.

```
ocio-config-ACES-LICENSE.txt        OpenColorIO-Config-ACES 4.0.0 (Apache-2.0)
openfx-LICENSE.md                   ASWF OpenFX headers (BSD-3-Clause)
classifier-torchvision-LICENSE.txt  torchvision BSD-3-Clause (classifier export / analysis helper env)
models\                             SAM License copies and community export notice
  SAM-LICENSE.txt                   Meta SAM License (19 Nov 2025) - SAM 3.1 weights/ONNX
  SAM3-LICENSE.txt                  Meta SAM License (19 Nov 2025) - SAM 3 text set (optional)
  muggled_sam-LICENSE.txt           Apache-2.0 code licence of the promc/sam3.1-onnx exporter
  vitmatte-code-LICENSE.txt         MIT - Hust Vision Lab ViTMatte code
  vitmatte-weights-LICENSE.txt      Apache-2.0 - declared licence of the ViTMatte HF model cards
  birefnet-LICENSE.txt              MIT - ZhengPeng BiRefNet code/weights card
onnxruntime\                        ONNX Runtime 1.32.0 LICENSE.txt + ThirdPartyNotices.txt
vcpkg\                              copyright/licence files of the vcpkg-installed packages (runtime DLLs + OIIO deps)
```

The authoritative texts are `vcpkg\*` from the installed vcpkg packages and the upstream files in `onnxruntime\`
and `models\`. Summaries and model/external-project notes are in `docs\LICENSES.md` and
`THIRD_PARTY_NOTICES.md`. Model licence copies are also placed under `models\Licenses\` when the exported models
package is installed.
