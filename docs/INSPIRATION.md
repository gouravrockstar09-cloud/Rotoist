# Rotoist — Inspiration & Attribution

Rotoist is an independent implementation (C++17 OFX plugin + core, ONNX Runtime inference, external CorridorKey
worker). The projects below influenced architecture, UX or conventions. Unless explicitly stated, **no source code
was copied**; ideas and patterns are credited here. Full licence texts for adapted MIT/Apache/BSD material are in
`THIRD_PARTY_NOTICES.md` and `licenses\`.

| Project | Licence | What we took | How |
|---|---|---|---|
| **AIMATTE / FreeAiMatte** (`prudhvi7780/AIMATTE`) | MIT | Single-file OFX plugin layout and boilerplate pattern; two-scale hair-consensus pass; mask-seeded local engine staging; reference-only files under `tools\_ref\` | Adapted with MIT attribution in `THIRD_PARTY_NOTICES.md`; comments in `src\ofx\Rotoist.cpp`, `src\core\vitmatte.h`; no AIMATTE code compiled/shipped |
| **AlphaGenSAM** (`dughogan/nuke-alphagen-ofx`) | MIT | Per-user OFX loader concept (`OFX_PLUGIN_PATH` + loader folder), headless selftest harness, cache/progress conventions | Ideas/patterns only |
| **ST-ROTO** (`suryateja963/ST-ROTO`) | Apache-2.0 | Installer discipline: SHA-256 manifest, marked block in `init.py` with backup, uninstall cleanliness, licence/verification registers | Ideas/patterns only |
| **AIFX** (`Dev-Reepost/aifx`) | BSD-3-Clause | OFX ↔ external engine over shared files; per-plugin licence/usage table format | Ideas only |
| **ViTMatte-for-Nuke** (`rafaelperez/ViTMatte-for-Nuke`) | MIT | Trimap erode/dilate defaults, padding/context handling, fast vs hair model split | Ideas/conventions only |
| **Sammie-Roto-Panda** (`lukaszomasta/Sammie-Roto-Panda`) | GPL-3.0 | OCIO-managed EXR I/O, CorridorKey hint-trust values (0.75/0.9), window options, despill concepts | **Ideas only — no GPL code copied or linked** |
| **CorridorKey 2.0 plugin + runtime** (`nikopueringer/CorridorKey2.0`) | Corridor Key Licence (CC BY-NC-SA 4.0 + terms) | CorridorKey refiner behaviour and runtime API usage; cache-based workflow ideas | External program called read-only via its public runtime API in `engine\ck_worker.py`; **no CorridorKey code copied or redistributed** |
| **CorridorKey 2.0 for Nuke** (`C:\CorridorKey\CorridorKey2.0-Nuke`) | Corridor Key Licence (CC BY-NC-SA 4.0 + terms) | M5 UX pattern for the simple workflow: Python Group node with required cache folder, internal Write/hidden state, How-to tab, background Run + progress, cache-backed Read + Switch and Create Reads backdrop | **Ideas/UX only — no code copied**; Rotoist's Group node, selector, planner and helper are independent implementations |
| **MobileNetV3 / torchvision** | BSD-3-Clause code; ImageNet-1K weights (research/benchmark) | Optional object classifier for the Selector (`tools\export_classifier_onnx.py` → `models\classifier\`) | Model export; licence copy in `licenses\classifier-torchvision-LICENSE.txt` |
| **LiveActionAOV** (`lettidude/LiveActionAOV`) | unclear | Trimap rule (sure-inside capped at half local thickness), whole+parts matte ideas (future) | Ideas only |
| **ONYX Ai Matte** / **MAGIC-ROTO** | commercial / MIT | Pipeline ordering and post-processing knob parity; temporal smoothing after per-frame matting | Ideas only |
| **OpenImageIO / OpenEXR / OpenColorIO / OCIO Config ACES** | Apache-2.0 / BSD-3 | Image I/O, OCIO colour management, bundled ACES 2.0 studio config | Linked libraries / bundled data (see `licenses\`) |
| **ONNX Runtime** | MIT | In-process CUDA 12 inference | Linked runtime (renamed `rotoist_ort.dll` to coexist with Nuke's own ORT) |
| **OpenFX (ASWF)** | BSD-3-Clause | OFX headers and API | Vendored build headers |
| **SAM 3 / 3.1 (Meta)** and ONNX export repos (`promc/sam3.1-onnx`, `wkentaro/sam3-onnx-models-v0.7.0`) | SAM License | Prompt detection/tracking models and graph conventions | Models in `models\`, not bundled in OFX binary (see `docs\LICENSES.md`) |
| **ViTMatte (HUST)**, **BiRefNet (ZhengPeng7)** | MIT code; HF model cards declare Apache-2.0 (ViTMatte) / MIT (BiRefNet) weights | Per-frame trimap matting, optional HR-matting guide | Locally exported ONNX models in `models\` (research weights) |
| **PixelMatte (PRX-7B / HiDream-8B)**, **MEMatte**, **MatAnyone-E**, **VideoMaMa++**, **LTX-2.5 Alpha-Gen** | mixed (see `docs\LICENSES.md`) | Evaluated/parked/watchlist only | Not integrated or shipped in v1.0.0 |

## Attribution notes

- The OFX boilerplate pattern in `src\ofx\Rotoist.cpp` follows AIMATTE (MIT, Copyright (c) 2026 PRUDHVIV). The full
  MIT notice is reproduced in `THIRD_PARTY_NOTICES.md`.
- `tools\_ref\` holds reference-only third-party samples (AIMATTE, SAM3 ONNX examples, CLIP tokenizer files) used
  during development; nothing from `tools\_ref\` is compiled into `Rotoist.ofx` or `rotoist_cli.exe`.
- Reference URLs are collected in `BUILD_PLAN.md` §18.
