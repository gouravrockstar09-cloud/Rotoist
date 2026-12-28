#!/usr/bin/env python3
"""Builds models/manifest.json: path, size, sha256, source, licence for every runtime model file.

Only files actually used by the runtime are listed (REQUIRED sets):
  sam31 (7), sam3 (4, optional legacy text prompt), vitmatte (2), birefnet (2), classifier (2).
The manifest stores relative roots ("models/<set>") so it can be committed and shared publicly.
"""
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"

SOURCES = {
    "sam31": {
        "repo": "https://huggingface.co/promc/sam3.1-onnx",
        "base_model": "https://huggingface.co/facebook/sam3.1",
        "note": "Community ONNX export of Meta SAM 3.1 Object Multiplex (interactive + mask-seeded tracking plans).",
        "license": "SAM License (Meta, 19 Nov 2025) - community ONNX export by promc/sam3.1-onnx (exporter code Apache-2.0); experimental",
    },
    "sam3": {
        "repo": "https://huggingface.co/wkentaro/sam3-onnx-models-v0.7.0",
        "base_model": "https://huggingface.co/facebook/sam3",
        "note": "Public fp16 ONNX export of SAM 3 (text prompt path) - legacy/optional; not used by the simple workflow and skipped by the default installer (/Full adds it).",
        "license": "SAM License (Meta, 19 Nov 2025)",
        "optional": True,
    },
    "vitmatte": {
        "repo": "https://huggingface.co/hustvl/vitmatte-small-composition-1k ; https://huggingface.co/hustvl/vitmatte-base-distinctions-646",
        "source": "exported locally by tools/export_vitmatte_onnx.py (transformers VitMatteForImageMatting -> ONNX opset 18)",
        "note": "vitmatte-small.onnx / vitmatte-base.onnx; input pixel_values float[1,4,1024,1024] (RGB (x-0.5)/0.5 + trimap 0/0.50196/1.0), output alpha float[1,1,1024,1024] (sigmoid).",
        "license": "Code MIT (Hust Vision Lab); HF model cards declare Apache-2.0 for the weights; trained on Composition-1k / Distinctions-646 research datasets",
    },
    "birefnet": {
        "repo": "https://huggingface.co/ZhengPeng7/BiRefNet_HR-matting",
        "source": "exported locally by tools/export_birefnet_onnx.py (torch dynamo exporter + onnxscript, opset 22 / ONNX DeformConv)",
        "note": "birefnet_hr_matting_1024.onnx + .onnx.data; input image float[1,3,1024,1024] RGB [0,1] ImageNet-normalised; output logits [1,1,1024,1024] (sigmoid). Optional trimap guide only.",
        "license": "MIT (Copyright 2024 ZhengPeng/BiRefNet); HR-matting weights trained on research matting datasets",
    },
    "classifier": {
        "source": "exported locally by tools/export_classifier_onnx.py (torchvision MobileNet_V3_Small_Weights DEFAULT, ImageNet-1K -> ONNX opset 17)",
        "note": "Optional object identification for Rotoist's simple node (friendly Selector labels). mobilenet_v3_small.onnx input float[1,3,224,224] RGB ImageNet-normalised; 1000 logits; imagenet_labels.json has labels + licence. Missing model -> generic object category + geometry metrics.",
        "license": "torchvision BSD-3-Clause; weights trained on ImageNet-1K (research/benchmark dataset terms)",
    },
}

# Runtime files only (keep in sync with tools/fetch_models.py REQUIRED and src/cli/main.cpp doctor).
RUNTIME_FILES = {
    "sam31": [
        "onnx/encoder-fp16-1008.onnx",
        "onnx/interactive-1008.onnx",
        "onnx/encoder-fp16-504-tracking.onnx",
        "onnx/tracking-seed.onnx",
        "onnx/tracking-step.onnx",
        "onnx/tracking-step-fixed.onnx",
        "onnx/weights/backbone-fp16.bin",
    ],
    "sam3": [
        "sam3_image_encoder_fused_fp16.onnx",
        "sam3_language_encoder_fp16.onnx",
        "sam3_decoder_fp16.onnx",
        "bpe_simple_vocab_16e6.txt",
    ],
    "vitmatte": ["vitmatte-small.onnx", "vitmatte-base.onnx"],
    "birefnet": ["birefnet_hr_matting_1024.onnx", "birefnet_hr_matting_1024.onnx.data"],
    "classifier": ["mobilenet_v3_small.onnx", "imagenet_labels.json"],
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    t0 = time.time()
    out = {"schemaVersion": 1, "createdUtc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "sets": {}}
    total_files = 0
    total_bytes = 0
    missing = []
    for set_name, meta in SOURCES.items():
        d = MODELS / set_name
        files = []
        for rel in RUNTIME_FILES[set_name]:
            p = d / Path(*rel.split("/"))
            if not p.is_file():
                missing.append("%s/%s" % (set_name, rel))
                continue
            size = p.stat().st_size
            files.append({"path": rel, "size": size, "sha256": sha256(p)})
            total_files += 1
            total_bytes += size
        out["sets"][set_name] = {**meta, "root": "models/" + set_name, "fileCount": len(files), "files": files}
    if missing:
        print("ERROR: missing runtime model file(s):\n  " + "\n  ".join(missing), file=sys.stderr)
        print("hint: install the exported models package or fetch hosted sets first (see tools\\fetch_models.py).", file=sys.stderr)
        return 1
    (MODELS / "manifest.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("wrote %s: %d files, %.2f GB, %.1fs" % (MODELS / "manifest.json", total_files, total_bytes / 1e9, time.time() - t0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
