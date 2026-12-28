# Rotoist — Image Formats & Colour

Rotoist 1.1.0 uses **OpenImageIO 3.2.1.2** (with its bundled OpenEXR 3.5.5, OpenColorIO 2.6.0, libtiff, libpng,
libjpeg-turbo, WebP, OpenJPEG, GIF, zlib/fmt and friends) for all sequence file reads and matte/cutout writes.

> **M5 simple workflow output:** the primary `Rotoist` Group node writes matte-only cached sequences as EXR
> single-channel `A`, half float, ZIP, linear coverage: Combined → `<cache>/out/combined/combined.####.exr`, Separate →
> `<cache>/out/objects/objNN_<label>/objNN_<label>.####.exr` (only requested outputs; frame numbers follow the connected
> plate). It reads the connected plate through Nuke and caches it to `<cache>/plate/plate.%06d.exr` (raw linear half
> EXR, scene-linear working space). The format matrix, cutout rules, OCIO and CLI sections below describe the underlying
> engine / CLI I/O (hidden engine controls and the retired complex node are not exposed on the simple node).
The exact runtime lists of the loaded build are shown in the node's **Diagnostics ▸ OIIO formats** field and by
`rotoist_cli formats`.

## 1. Formats

`rotoist_cli formats` (OIIO 3.2.1.2 in this build):

```
input : openexr,tiff,jpeg,bmp,cineon,dds,dpx,fits,gif,hdr,ico,iff,jpeg2000,null,png,pnm,psd,rla,sgi,softimage,targa,webp,zfile
output: openexr,tiff,jpeg,bmp,dpx,fits,gif,hdr,ico,iff,jpeg2000,null,png,pnm,rla,sgi,targa,term,webp,zfile
```

| Category | Formats | Read | Write matte | Notes |
|---|---|---|---|---|
| Float HDR | **EXR** half/float (scanline, multi-part/multi-layer, data/display window, ZIP/PIZ/DWA/Zstd), HDR/RGBE | yes | yes — `A` / `Y` / RGB, half or float | flagship path; `Layer` knob selects EXR RGB layer (e.g. `beauty`), empty = auto R/G/B |
| Film | **DPX** (8/10/12/16-bit int), Cineon | yes | yes — RGB (matte replicated), 10/12/16-bit | 10-bit write is covered by the format round-trip test |
| High bit depth | **TIFF** (8/16/32-bit int, 16/32-bit float, tiled, LZW/ZIP/Deflate), BigTIFF | yes | yes — 16-bit gray default, 8/32-bit supported | |
| Web / interchange | **PNG** (8/16-bit gray & RGBA), **JPEG** (8-bit), **TGA** (8-bit), BMP, PNM/PPM/PGM, SGI | yes | yes | JPEG is lossy — kept for previews; use EXR/TIFF/PNG for mattes |
| Modern | **WebP** (lossless), **JPEG 2000 / JP2**, **GIF** | yes | yes (8-bit; single-channel mattes promoted to RGB where needed) | vcpkg features `webp`, `openjpeg`, `gif`, `jpegxl`, `tools`; this OIIO build reports no JPEG XL codec (not in the format list above) |
| Read-only | PSD (flattened), FITS, DDS, ICO, RLA, Softimage, Zfile | yes | no | not valid matte write formats |
| Out of scope (v1) | camera RAW (libraw), HEIF/AVIF (libheif), movie files (ffmpeg) | no | no | optional future OIIO feature build; vendor SDKs (R3D/ARRIRAW/BRAW) are out of scope |

Unknown/unlisted extensions are rejected by OIIO with a clear error in `Status` / the CLI.

## 2. Matte-only output (default, `Output mode = Matte only`)

- `Output pattern`: folder or pattern with `####` / `%04d`; empty = `<sequence folder>/rotoist_matte/<prefix>_matte.####.exr`.
  The extension selects the OIIO format; frame numbers follow the source names, plus optional `Frame offset`.
- `Bit depth`: `Auto` follows the chosen format's typical depth (EXR half, TIFF/PNG/JP2 16-bit, DPX 10-bit, 8-bit
  formats 8-bit); explicit `8 / 10 / 12 / 16 / 32-bit float` overrides. Invalid depth/format pairs fail with an error.
- **EXR matte layout** (`Matte channel (EXR)`): single channel `A` (default), single channel `Y`, or RGB replicated.
  `EXR compression`: `ZIP` (default), `PIZ`, `DWA`, `ZIPS`, `RLE`, `None`. Output keeps the source display window,
  data window, pixel aspect and source frame numbers; values are linear coverage alpha clamped to 0..1 and never
  gamma-encoded (a matte is data).
- Other formats: single-channel gray where the format supports it (PNG, TIFF, JPEG, WebP, JP2, GIF, TGA, PGM, HDR);
  RGB-replicated where the container requires RGB (DPX, BMP). JPEG is lossy.
- `Overwrite` off keeps existing output files (useful for partial re-exports); on (default) replaces them.
- Format round-trip test (`rotoist_cli format-test`) writes/reads 12 formats: `.exr .dpx .tif .png .jpg .tga .webp
  .jp2 .gif .pgm .bmp .hdr` (M1: PASS).

## 3. RGBA cutout output (`Output mode = RGBA cutout`)

Added in M3 and covered by M3 Nuke/verification tests:

| Output format | Layout / depth | Values |
|---|---|---|
| EXR | RGBA, half (Auto/16) or float (32) | Linear (scene-referred, unclamped RGB, alpha clamped 0..1); multi-channel `R,G,B,A` |
| PNG | RGBA, 8 or 16-bit | Display sRGB RGB + linear matte alpha (straight/un-associated) |
| TIFF | RGBA, 8 / 16 / 32-bit float | RGB values for display if 8/16; EXR/TIFF float stays linear |
| TGA, WebP | RGBA 8-bit | Display sRGB RGB + alpha |

- With `Refiner mode = CorridorKey` or `ViTMatte → CorridorKey`, the RGB channels are **CorridorKey's despilled
  linear foreground** (`outputs=["alpha","cutout"]`, `Despill` knob 0..1, default 0.5), cached as
  `fg/fg.<frame>.exr` in the job and merged with Rotoist's final matte in alpha. Format conversions follow the same
  EXR-linear / non-EXR sRGB rule.
- With any other refiner (or mask-file/SAM-only jobs), RGB is the source plate (scene-linear for EXR, display sRGB
  for integer formats).
- Formats without an alpha channel (JPEG, DPX, PNM, …) are rejected with `format has no alpha channel - use Matte only`.
- Alpha is un-associated (straight); composite with `over`.
- **Clip mode** (`Source = Source clip`) with `Output mode = RGBA cutout` returns RGB = the host frame pixels
  (pass-through, decoded by Nuke) and A = the clip-mode matte; default mode keeps RGB = A = matte.

## 4. Sequence discovery & frame numbering

- `Sequence` may be a folder (auto-scans numbered files, derives prefix/padding/frame list) or an explicit pattern
  using `####` (any count), `%04d`, `%d` etc. Explicit patterns need `Range = Custom` with `First`/`Last` (and `Step`).
- `Range = From Input` uses all frames found in the folder; `Custom` selects First..Last with Step.
- Missing/non-contiguous frames are reported by name — fix the sequence or select a contiguous custom range.
- Frame numbers are preserved 1:1 in output names; `Frame offset` adds a constant. Clip mode follows the host frame
  range passed by Nuke.
- `Reference frame` (Prompts tab) is the frame where the prompt is evaluated and tracking starts; default 0 = first
  frame of the resolved range (clamped to the nearest frame in range).

## 5. Colour management

- **Sequence file reads**: `Input colour space` = `Auto` (EXR/float = scene-linear, integer formats = sRGB),
  `sRGB`, or `Linear`.
- **OCIO override**: set `Input OCIO space` to any colour space in the OCIO config (default bundled
  `config\ocio\studio-config-v4.0.0_aces-v2.0_ocio-v2.5.ocio`, 57 spaces, `scene_linear` role = `ACEScg`; override
  with `OCIO config` or `$OCIO`). Stored values are converted through OCIO to scene-linear; the AI models see sRGB
  display values and CorridorKey plate staging stays scene-linear. Unknown spaces/config files are rejected before
  any GPU work. Diagnostics ▸ `OCIO` lists the config, `scene_linear` role and every space name.
- **Model input** (SAM 3.1, SAM 3 text, ViTMatte, BiRefNet guide): sRGB-encoded 8-bit-equivalent floats.
- **Matte writes**: no colour transform (linear coverage data).
- **CLI**: `--input-colorspace auto|srgb|linear`, `--ocio-space <name>`, `--ocio-config <file>`; `ocio list` and
  `ocio convert <in> <out> --from <space|scene_linear> --to <space|scene_linear> [--config F] [--bits 32]`.
  `ocio convert` reads stored values as-is (negatives clamp to 0) and writes EXR float or half.

## 6. Verification references

- M1 `format-test` PASS on 12 formats (`docs\M1_PROGRESS.md`).
- M2 Nuke tests: PNG/DPX/TIFF sequence inputs exported as `.png`/`.dpx`/`.tif` mattes; Nuke Read verification
  (`docs\M2_REPORT.md`).
- M3 tests: RGBA cutout EXR (CK despill + clip mode) and PNG cutout; ACEScct OCIO round-trip mean diff 5.5e-7
  (`docs\M3_REPORT.md`).
