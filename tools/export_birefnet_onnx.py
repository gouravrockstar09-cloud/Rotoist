#!/usr/bin/env python3
"""Exports BiRefNet_HR-matting (HF remote code) to static ONNX for Rotoist's trimap guide.

Contract:
  input  image  : float32 [1, 3, 1024, 1024]  RGB in [0,1], ImageNet-normalised
                  (x - mean) / std with mean=[0.485,0.456,0.406], std=[0.229,0.224,0.225]
  output logits : float32 [1, 1, 1024, 1024]  raw logits (apply sigmoid; >0.5 = foreground)

Run with tools\refenv\Scripts\python.exe
"""
import sys
import time
from pathlib import Path

import numpy as np
import torch
from transformers import AutoModelForImageSegmentation


class Wrapper(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, image):
        return self.model(image)[-1]


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    src = root / "models" / "birefnet"
    out = src / "birefnet_hr_matting_1024.onnx"
    size = 1024
    print("loading BiRefNet ...", flush=True)
    m = AutoModelForImageSegmentation.from_pretrained(str(src), trust_remote_code=True).float().cuda().eval()
    w = Wrapper(m).eval()
    torch.manual_seed(0)
    x = torch.randn(1, 3, size, size, device="cuda")
    with torch.no_grad():
        ref = w(x).cpu().numpy()
    print("torch out", ref.shape, "logit range", float(ref.min()), float(ref.max()), flush=True)

    # BiRefNet uses torchvision::deform_conv2d -> needs the dynamo exporter (onnxscript) + opset 22
    # (ONNX DeformConv op). Static 1024x1024 input.
    t0 = time.time()
    torch.onnx.export(w, (x,), str(out), input_names=["image"], output_names=["logits"],
                      opset_version=22, dynamo=True)
    print(f"exported {out} ({out.stat().st_size / 1e6:.1f} MB) in {time.time() - t0:.1f}s", flush=True)

    import onnxruntime as ort
    so = ort.SessionOptions()
    so.intra_op_num_threads = 8
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    sess = ort.InferenceSession(str(out), so, providers=["CPUExecutionProvider"])
    got = sess.run(None, {"image": x.cpu().numpy()})[0]
    s_ref = 1.0 / (1.0 + np.exp(-ref.clip(-30, 30)))
    s_got = 1.0 / (1.0 + np.exp(-got.clip(-30, 30)))
    ad = np.abs(s_got - s_ref)
    print(f"ORT validation: out {got.shape} sigmoid max-abs-diff={float(ad.max()):.2e} mean={float(ad.mean()):.2e}", flush=True)
    if float(ad.max()) > 1e-2:
        print("parity FAILED"); return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
