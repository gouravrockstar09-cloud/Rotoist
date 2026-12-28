#!/usr/bin/env python3
"""Reference for Rotoist's SAM 3 text-prompt path (Python / onnxruntime).

  ref_sam3_text.py tokenize "<text>"                 -> prints token ids (context 32)
  ref_sam3_text.py detect <image> "<text>" <out.json> <out_mask.png> [--thr 0.5] [--index 0]

Models: models/sam3/{sam3_image_encoder_fused_fp16,sam3_language_encoder_fp16,sam3_decoder_fp16}.onnx
Tokenizers: tools/_ref/simple_tokenizer.py + models/sam3/bpe_simple_vocab_16e6.txt.gz (CLIP BPE)
"""
import json
import os
import sys

import numpy as np
import onnxruntime as ort
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "_ref"))
from simple_tokenizer import SimpleTokenizer  # noqa: E402

SAM3 = os.path.join(ROOT, "models", "sam3")
_tok = SimpleTokenizer(bpe_path=os.path.join(SAM3, "bpe_simple_vocab_16e6.txt.gz"))


def tokenize(text: str, context_length: int = 32):
    sot = _tok.encoder["<|startoftext|>"]
    eot = _tok.encoder["<|endoftext|>"]
    toks = [sot] + _tok.encode(text) + [eot]
    if len(toks) > context_length:
        toks = toks[:context_length]
        toks[-1] = eot
    arr = np.zeros((1, context_length), dtype=np.int64)
    arr[0, : len(toks)] = toks
    return arr


def sess(name):
    so = ort.SessionOptions()
    so.log_severity_level = 3
    so.intra_op_num_threads = 8
    return ort.InferenceSession(os.path.join(SAM3, name), so, providers=["CPUExecutionProvider"])


def detect(image_path, text, thr=0.5):
    enc = sess("sam3_image_encoder_fused_fp16.onnx")
    lang = sess("sam3_language_encoder_fp16.onnx")
    dec = sess("sam3_decoder_fp16.onnx")
    img = Image.open(image_path).convert("RGB")
    w, h = img.size
    pixels = np.asarray(img.resize((1008, 1008), Image.Resampling.BILINEAR), dtype=np.uint8)
    pixels = np.ascontiguousarray(pixels.transpose(2, 0, 1))            # [3,1008,1008] uint8
    tokens = tokenize(text)
    eo = enc.run(None, {"image": pixels})
    en = [o.name for o in enc.get_outputs()]
    E = dict(zip(en, eo))
    lo = lang.run(None, {"tokens": tokens})
    ln = [o.name for o in lang.get_outputs()]
    L = dict(zip(ln, lo))
    feeds = {
        "vision_pos_enc_2": E["vision_pos_enc_2"],
        "backbone_fpn_0": E["backbone_fpn_0"],
        "backbone_fpn_1": E["backbone_fpn_1"],
        "backbone_fpn_2": E["backbone_fpn_2"],
        "language_mask": L["text_attention_mask"],
        "language_features": L["text_memory"],
        "box_coords": np.zeros((16, 1, 4), dtype=np.float32),
        "box_labels": np.ones((16, 1), dtype=np.int64),
        "box_masks": np.ones((1, 16), dtype=bool),
    }
    do = dec.run(None, feeds)
    dn = [o.name for o in dec.get_outputs()]
    D = dict(zip(dn, do))
    boxes, scores, masks, logits = D["boxes"], D["scores"], D["masks"], D["mask_logits"]
    keep = np.where(scores > thr)[0]
    keep = keep[np.argsort(-scores[keep])]
    dets = []
    for i in keep[:16]:
        m288 = masks[i, 0]
        dets.append({
            "score": float(scores[i]),
            "box_norm_xyxy": [float(v) for v in boxes[i]],
            "box_px_xyxy": [float(boxes[i][0]) * w, float(boxes[i][1]) * h, float(boxes[i][2]) * w, float(boxes[i][3]) * h],
            "mask288_area_frac": float((m288 > 0.5).mean()),
        })
    masks_out = None
    if len(keep) > 0:
        m288 = masks[keep[0], 0].astype(np.float32)
        # resize logits-like probability map bilinearly to source size, threshold 0.5
        mimg = Image.fromarray(m288).resize((w, h), Image.Resampling.BILINEAR)
        masks_out = (np.asarray(mimg) > 0.5)
    return {"text": text, "tokens": tokens[0].tolist(), "image_size": [w, h], "all_scores_top": sorted([float(s) for s in scores], reverse=True)[:MAXKEEP] if False else None, "detections": dets}, masks_out


MAXKEEP = 16

if __name__ == "__main__":
    if sys.argv[1] == "tokenize":
        for t in sys.argv[2:]:
            print(json.dumps({"text": t, "tokens": tokenize(t)[0].tolist()}))
    elif sys.argv[1] == "detect":
        image, text, out_json, out_mask = sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
        thr = float(sys.argv[sys.argv.index("--thr") + 1]) if "--thr" in sys.argv else 0.5
        info, mask = detect(image, text, thr)
        info.pop("all_scores_top", None)
        os.makedirs(os.path.dirname(out_json), exist_ok=True)
        with open(out_json, "w") as f:
            json.dump(info, f, indent=1)
        print(json.dumps({"tokens": info["tokens"], "detections": info["detections"][:4], "count": len(info["detections"])}))
        if mask is not None:
            Image.fromarray((mask.astype(np.uint8) * 255)).save(out_mask)
            print("mask area frac:", float(mask.mean()), "->", out_mask)
