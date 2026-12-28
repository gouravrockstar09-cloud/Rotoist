#!/usr/bin/env python3
"""Rotoist M1 self-test / parity harness.

Runs: doctor, format-test, tokenizer parity, SAM 3 text parity vs Python reference,
box-prompt pipeline on the synthetic 2K plate (normal + hair pass) with IoU checks vs the
synthetic hint masks.  Run with tools\\refenv\\Scripts\\python.exe (numpy + PIL needed).

  python scripts/m1_selftest.py [--device cuda|cpu] [--skip-refresh-ref]
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(ROOT, "build", "core", "bin", "Release", "rotoist_cli.exe")
OIIOTOOL = os.path.join(ROOT, "third_party", "vcpkg_installed", "x64-windows", "tools", "openimageio", "oiiotool.exe")
OIIO_BIN = os.path.join(ROOT, "third_party", "vcpkg_installed", "x64-windows", "bin")
NUKE_DIR = r"C:\Program Files\Nuke17.1v2"
M0 = os.path.join(ROOT, "cache", "Rotoist", "m0", "ck_test")
M1 = os.path.join(ROOT, "cache", "Rotoist", "m1")
TEXT = os.path.join(M1, "text_test")
REFS = os.path.join(ROOT, "tools", "_ref")

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (" — " + detail if detail else ""), flush=True)


def run(cmd, env=None, timeout=900):
    e = os.environ.copy()
    if env:
        e.update(env)
    p = subprocess.run(cmd, capture_output=True, text=True, env=e, timeout=timeout, errors="replace")
    return p.returncode, (p.stdout or "") + "\n" + (p.stderr or "")


def cuda_env():
    env = {"PATH": NUKE_DIR + os.pathsep + os.environ.get("PATH", "")}
    return env


def oiiotool_env():
    return {"PATH": OIIO_BIN + os.pathsep + os.environ.get("PATH", "")}


def exr_to_float_png(exr, png, ch="A"):
    rc, out = run([OIIOTOOL, exr, "--ch", ch, "-d", "uint16", "-o", png], env=oiiotool_env())
    if rc != 0 or not os.path.exists(png):
        raise RuntimeError(f"oiiotool convert failed: {exr}: {out[-300:]}")
    return np.asarray(Image.open(png), dtype=np.float32) / 65535.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--skip-refresh-ref", action="store_true")
    args = ap.parse_args()
    dev = args.device
    work = os.path.join(M1, "selftest")
    os.makedirs(work, exist_ok=True)

    print("== Rotoist M1 self-test ==")
    # 1. doctor
    rc, out = run([EXE, "doctor"])
    check("doctor", rc == 0 and "doctor: PASS" in out, "ORT + models")
    # 2. format matrix
    rc, out = run([EXE, "format-test", "--dir", os.path.join(work, "fmt")])
    n_ok = out.count(" ok ")
    check("format-test (12 formats)", rc == 0 and "format-test: PASS" in out, f"{n_ok} formats round-tripped")

    # 3. tokenizer parity
    sys.path.insert(0, REFS)
    from simple_tokenizer import SimpleTokenizer
    tok = SimpleTokenizer(bpe_path=os.path.join(ROOT, "models", "sam3", "bpe_simple_vocab_16e6.txt.gz"))
    def ref_tokens(text, ctx=32):
        sot, eot = tok.encoder["<|startoftext|>"], tok.encoder["<|endoftext|>"]
        t = [sot] + tok.encode(text) + [eot]
        if len(t) > ctx:
            t = t[:ctx]; t[-1] = eot
        return t + [0] * (ctx - len(t))
    cases = ["person", "red car", "a dog wearing sunglasses", "bus", "man's red car, 2 dogs!",
             "A Person in a Red Jacket", "  extra   spaces  here ", "<|endoftext|> cat"]
    rc, out = run([EXE, "tokenize"] + cases)
    got = [json.loads(l)["tokens"] for l in out.strip().splitlines() if l.startswith("{")]
    ok = len(got) == len(cases) and all(g == ref_tokens(c) for g, c in zip(got, cases))
    check("tokenizer parity (CLIP BPE)", ok, f"{len(cases)} cases")

    # 4. SAM 3 text detection parity vs Python reference (bus.jpg)
    ref_json = os.path.join(TEXT, "ref_bus.json")
    ref_mask = os.path.join(TEXT, "ref_bus_mask.png")
    bus_seq = os.path.join(TEXT, "bus_seq")
    if not os.path.exists(bus_seq):
        os.makedirs(bus_seq, exist_ok=True)
        Image.open(os.path.join(TEXT, "bus.jpg")).convert("RGB").save(os.path.join(bus_seq, "bus.000000.png"))
    if not args.skip_refresh_ref or not (os.path.exists(ref_json) and os.path.exists(ref_mask)):
        rc, out = run([sys.executable, os.path.join(ROOT, "tools", "ref_sam3_text.py"), "detect",
                       os.path.join(TEXT, "bus.jpg"), "bus", ref_json, ref_mask], timeout=900)
        if rc != 0:
            print(out[-500:])
    rd = os.path.join(work, "text")
    rc, out = run([EXE, "run", "--input", bus_seq, "--output", os.path.join(rd, "out"), "--text", "bus",
                   "--no-track", "--refiner", "none", "--device", dev, "--dump-masks", os.path.join(rd, "masks")],
                  env=cuda_env() if dev == "cuda" else None)
    m = None
    for line in out.splitlines():
        if "[0] score=" in line:
            parts = line.split("score=")[1].split("box(px)=")
            m = (float(parts[0]), [float(x) for x in parts[1].split(",")])
    ref = json.load(open(ref_json))
    ok = m is not None and len(ref["detections"]) >= 1
    if ok:
        r = ref["detections"][0]
        dscore = abs(m[0] - r["score"])
        dbox = max(abs(a - b) for a, b in zip(m[1], r["box_px_xyxy"]))
        cpp_mask = os.path.join(rd, "mask_cpp.png")
        exr_to_float_png(os.path.join(rd, "masks", "mask.0.exr"), cpp_mask)
        a = np.asarray(Image.open(cpp_mask).convert("L")) > 127
        b = np.asarray(Image.open(ref_mask).convert("L")) > 127
        iou = float((a & b).sum() / max(1, (a | b).sum()))
        ok = dscore < 0.01 and dbox < 2.0 and iou > 0.99
        check("SAM 3 text parity ('bus')", ok, f"score {m[0]:.4f} vs {r['score']:.4f}, box Δ {dbox:.2f}px, mask IoU {iou:.4f}")
    else:
        check("SAM 3 text parity ('bus')", False, "no detection parsed: " + out[-300:])

    # 5. box-prompt pipeline on synthetic 2K plate (8 frames) + hair pass
    def run_plate(tag, extra):
        od = os.path.join(work, tag)
        rc, out = run([EXE, "run", "--input", os.path.join(M0, "plate_2k"), "--output", os.path.join(od, "out"),
                       "--box", "435", "350", "793", "838", "--ref-frame", "0", "--refiner", "vitmatte",
                       "--vitmatte-model", "small", "--device", dev, "--threads", "8"] + extra,
                      env=cuda_env() if dev == "cuda" else None)
        files = sorted(glob.glob(os.path.join(od, "out", "*.exr")))
        ious, softs = [], []
        for i, f in enumerate(files):
            a = exr_to_float_png(f, os.path.join(od, f"png_{i}.png"))
            # hint EXRs were written by OpenCV -> single channel named "Y"
            h = exr_to_float_png(os.path.join(M0, "hint_2k", f"hint.{i:06d}.exr"), os.path.join(od, f"hint_{i}.png"), ch="Y")
            ious.append(float(((a > 0.5) & (h > 0.5)).sum() / max(1, ((a > 0.5) | (h > 0.5)).sum())))
            softs.append(int(((a > 0.02) & (a < 0.98)).sum()))
        done = [l for l in out.splitlines() if l.startswith("done:")]
        return rc, files, ious, softs, (done[-1] if done else out[-200:])

    rc, files, ious, softs, done = run_plate("plate_normal", [])
    ok = rc == 0 and len(files) == 8 and np.mean(ious) > 0.95
    check("2K box → SAM3.1 track → ViTMatte (8 frames)", ok, f"mean IoU {np.mean(ious):.4f} softpx {int(np.mean(softs))} | {done}")

    rc, filesh, ioush, softsh, doneh = run_plate("plate_hair", ["--hair-pass"])
    ok = rc == 0 and len(filesh) == 8 and np.mean(ioush) > 0.95 and np.mean(ioush) >= np.mean(ious) - 0.01
    check("2K hair pass (two-scale consensus)", ok, f"mean IoU {np.mean(ioush):.4f} softpx {int(np.mean(softsh))} | {doneh}")

    fails = [r for r in results if not r[1]]
    print(f"== M1 self-test: {'PASS' if not fails else 'FAIL'} ({len(results) - len(fails)}/{len(results)}) ==")
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
