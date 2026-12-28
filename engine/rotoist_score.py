#!/usr/bin/env python3
"""Rotoist probe scoring helper (refenv Python: numpy + Pillow).

Scores a candidate matte (exported by the engine as PNG for the probe frames) against the selected reference mask
and the reference plate, without any ground truth:
  - mask agreement (IoU with the artist-confirmed reference mask)
  - confident-core retention (eroded mask stays matte)
  - edge alignment (matte boundary sits on real plate edges)
  - cleanliness (little alpha outside the dilated mask)
  - temporal stability (optional second probe frame; low weight)

Usage (from Nuke Python - no numpy there):
  python rotoist_score.py "<json request>"
Request: {"plate": "<ref.png>", "mask": "<mask.png>", "pattern": "<matte.####.png>", "frames": [1, 2],
          "ref_frame": 1, "work_max": 1024}
Prints one JSON line: {"ok": true, "score": ..., "components": {...}, "details": {...}}
"""
import json
import os
import sys

import numpy as np
from PIL import Image


def _fmt(pattern, frame):
    p = str(pattern)
    if "####" in p:
        return p.replace("####", "%04d" % int(frame))
    try:
        return p % int(frame)
    except Exception:
        return p


def _load_gray(path, size=None):
    im = Image.open(path).convert("L")
    if size is not None and im.size != size:
        im = im.resize(size, Image.BILINEAR)
    return np.asarray(im, dtype=np.float32) / 255.0


def _load_mask(path, size):
    im = Image.open(path).convert("L")
    if im.size != size:
        im = im.resize(size, Image.NEAREST)
    return np.asarray(im) > 127


def _erode(m, it=1):
    for _ in range(it):
        p = np.pad(m, 1, mode="constant", constant_values=False)
        m = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    return m


def _dilate(m, it=1):
    for _ in range(it):
        p = np.pad(m, 1, mode="constant", constant_values=False)
        m = p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
    return m


def _grad(img):
    gy, gx = np.gradient(img)
    return np.sqrt(gx * gx + gy * gy)


def score_request(req):
    plate_path = str(req["plate"])
    mask_path = str(req["mask"])
    pattern = str(req["pattern"])
    frames = [int(f) for f in (req.get("frames") or [])]
    ref_frame = int(req.get("ref_frame", frames[0] if frames else 0))
    work_max = int(req.get("work_max", 1024))
    plate_im = Image.open(plate_path).convert("L")
    iw, ih = plate_im.size
    sc = min(1.0, float(work_max) / float(max(iw, ih)))
    wk_size = (max(16, int(round(iw * sc))), max(16, int(round(ih * sc))))
    plate = _load_gray(plate_path, wk_size)
    mask = _load_mask(mask_path, wk_size)
    if not mask.any():
        return {"ok": False, "error": "reference mask is empty"}
    ref_matte_path = _fmt(pattern, ref_frame)
    if not os.path.isfile(ref_matte_path):
        return {"ok": False, "error": "reference matte frame missing: " + ref_matte_path}
    a = _load_gray(ref_matte_path, wk_size)
    a_bin = a > 0.5
    # 1. mask agreement
    inter = int(np.logical_and(a_bin, mask).sum())
    union = int(np.logical_or(a_bin, mask).sum())
    iou = float(inter) / float(max(1, union))
    # 2. confident core retention
    core = _erode(mask, 2)
    core_frac = float(np.logical_and(a_bin, core).sum()) / float(max(1, int(core.sum()))) if core.any() else iou
    # 3. edge alignment: plate gradient at the matte boundary vs nearby ring
    edge = a_bin & ~_erode(a_bin, 1)
    b_band = _dilate(edge, 1) & ~_erode(edge, 1) | edge
    ring = _dilate(a_bin, 3) & ~_dilate(a_bin, 1)
    g = _grad(plate)
    ge = float(g[b_band].mean()) if b_band.any() else 0.0
    gr = float(g[ring].mean()) if ring.any() else 0.0
    rel = (ge - gr) / (ge + gr + 0.02)
    align = float(np.clip(0.5 + 0.5 * rel, 0.0, 1.0))
    # 4. cleanliness: little alpha outside the dilated selection mask
    far = ~_dilate(mask, 6)
    spill = float(a[far].mean()) if far.any() else 0.0
    spill_score = float(np.clip(1.0 - spill * 8.0, 0.0, 1.0))
    # 5. optional temporal stability (second probe frame)
    temporal = None
    extra = [f for f in frames if f != ref_frame]
    if extra:
        p2 = _fmt(pattern, extra[0])
        if os.path.isfile(p2):
            a2 = _load_gray(p2, wk_size)
            d = float(np.abs(a2 - a).mean())
            temporal = float(np.clip(1.0 - d * 2.5, 0.0, 1.0))
    w = {"iou": 0.42, "core": 0.16, "align": 0.24, "clean": 0.13, "temporal": 0.05}
    if temporal is None:
        w.pop("temporal")
    tot_w = sum(w.values())
    score = (w["iou"] * iou + w["core"] * core_frac + w["align"] * align + w["clean"] * spill_score +
             (w.get("temporal", 0.0) * (temporal if temporal is not None else 0.0))) / tot_w
    return {"ok": True, "score": round(float(score), 5),
            "components": {"mask_iou": round(iou, 4), "core": round(core_frac, 4), "edge_align": round(align, 4),
                           "cleanliness": round(spill_score, 4),
                           "temporal": None if temporal is None else round(temporal, 4)},
            "details": {"ref_frame": ref_frame, "frames": frames, "spill": round(spill, 5),
                        "plate_grad_edge": round(ge, 5), "plate_grad_ring": round(gr, 5)}}


def main():
    try:
        raw = sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read()
        req = json.loads(raw)
        out = score_request(req)
    except Exception as exc:
        out = {"ok": False, "error": str(exc)}
    sys.stdout.write(json.dumps(out) + "\n")
    sys.stdout.flush()
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
