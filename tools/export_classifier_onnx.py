#!/usr/bin/env python3
"""Exports MobileNetV3-Small (ImageNet-1K, torchvision BSD-3-Clause weights) to ONNX for Rotoist's optional
object classifier (models/classifier/mobilenet_v3_small.onnx + imagenet_labels.json).

Run with tools\\refenv\\Scripts\\python.exe tools\\export_classifier_onnx.py
The classifier is optional: the selector/planner falls back to generic object category + geometry metrics
when the model is absent.
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    outdir = ROOT / "models" / "classifier"
    outdir.mkdir(parents=True, exist_ok=True)
    onnx_path = outdir / "mobilenet_v3_small.onnx"
    labels_path = outdir / "imagenet_labels.json"
    t0 = time.time()
    import torch
    from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small

    weights = MobileNet_V3_Small_Weights.DEFAULT
    model = mobilenet_v3_small(weights=weights).eval()
    categories = list(weights.meta["categories"])
    dummy = torch.randn(1, 3, 224, 224)
    export_kwargs = dict(
        input_names=["input"],
        output_names=["logits"],
        opset_version=17,
        do_constant_folding=True,
        dynamo=False,
    )
    with torch.no_grad():
        torch.onnx.export(model, dummy, str(onnx_path), **export_kwargs)
    meta = {
        "schema": 1,
        "model": "MobileNetV3-Small",
        "source": "torchvision.models.MobileNet_V3_Small_Weights.DEFAULT (ImageNet-1K)",
        "license": "torchvision BSD-3-Clause; weights trained on ImageNet (research/benchmark use)",
        "input": "float32 [1,3,224,224], RGB normalized mean=[0.485,0.456,0.406] std=[0.229,0.224,0.225]",
        "output": "float32 [1,1000] ImageNet-1K logits",
        "labels": categories,
    }
    labels_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print("wrote %s (%.1f MB) and %s (%d labels) in %.1fs" % (
        onnx_path, onnx_path.stat().st_size / 1e6, labels_path, len(categories), time.time() - t0))
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
