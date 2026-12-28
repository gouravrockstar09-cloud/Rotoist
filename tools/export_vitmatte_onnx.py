#!/usr/bin/env python3
"""Exports ViTMatte (HF transformers) to static-shape ONNX for Rotoist.

Contract (matches VitMatteImageProcessor):
  input  pixel_values : float32 [1, 4, 1024, 1024]
           ch 0..2 = RGB in [0,1] mapped to (x-0.5)/0.5
           ch 3    = trimap values 0 / 128/255 (=0.50196) / 1.0
  output alpha        : float32 [1, 1, 1024, 1024]   (already sigmoid, 0..1)

Run with tools\refenv\Scripts\python.exe
"""
import argparse
import os
import sys
import time
from pathlib import Path

import numpy as np
import torch
from transformers import VitMatteForImageMatting


class Wrapper(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, pixel_values):
        return self.model(pixel_values=pixel_values).alphas


def export_one(repo: str, out_path: Path, size: int) -> None:
    t0 = time.time()
    print(f"[{repo}] loading ...", flush=True)
    model = VitMatteForImageMatting.from_pretrained(repo).eval().cuda()
    wrapper = Wrapper(model).eval()

    rng = np.random.default_rng(0)
    pv = torch.from_numpy(rng.uniform(-1.0, 1.0, (1, 4, size, size)).astype(np.float32)).cuda()
    with torch.no_grad():
        ref = wrapper(pv).cpu().numpy()
    print(f"[{repo}] torch out {ref.shape} min={ref.min():.4f} max={ref.max():.4f}", flush=True)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(
        wrapper, (pv,), str(out_path),
        input_names=["pixel_values"], output_names=["alpha"],
        opset_version=18, do_constant_folding=True, dynamo=False,
    )
    print(f"[{repo}] exported {out_path} ({out_path.stat().st_size / 1e6:.1f} MB) in {time.time() - t0:.1f}s", flush=True)

    # validate with onnxruntime (CPU EP is enough for parity)
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.intra_op_num_threads = 4
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    sess = ort.InferenceSession(str(out_path), so, providers=["CPUExecutionProvider"])
    got = sess.run(None, {"pixel_values": pv.cpu().numpy()})[0]
    ad = np.abs(got - ref)
    diff = float(ad.max())
    print(f"[{repo}] ORT validation: out {got.shape} max-abs-diff={diff:.2e} mean={float(ad.mean()):.2e} p99.9={float(np.percentile(ad, 99.9)):.2e}", flush=True)
    if diff > 1e-2:          # 1% of alpha range on random-noise inputs; real inputs are smoother
        raise SystemExit(f"parity check failed: {diff}")


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    out_dir = root / "models" / "vitmatte"
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=1024)
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    models = [
        ("hustvl/vitmatte-small-composition-1k", "vitmatte-small.onnx"),
        ("hustvl/vitmatte-base-distinctions-646", "vitmatte-base.onnx"),
    ]
    for repo, name in models:
        if args.only and args.only not in name:
            continue
        export_one(repo, out_dir / name, args.size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
