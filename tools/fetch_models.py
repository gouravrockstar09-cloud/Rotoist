#!/usr/bin/env python3
"""Rotoist model manager: verify / download model files listed in models/manifest.json (SHA-256 checked).

Examples (run with tools\\refenv\\Scripts\\python.exe or any Python 3.8+):
  python tools\\fetch_models.py --verify --files required --quick     # fast presence/size check (runtime files)
  python tools\\fetch_models.py --verify --files all                  # full SHA-256 verification (all runtime sets, no optional sam3)
  python tools\\fetch_models.py --download --set sam31               # fetch missing/corrupt hosted SAM 3.1 files
  python tools\\fetch_models.py --download --set sam3                # optional legacy SAM 3 text-prompt set (1.8 GB)
  python tools\\fetch_models.py --set sam3 --verify --files all      # verify the optional sam3 set too

Hosted sets come from Hugging Face repositories recorded in the manifest (sam31, optional sam3). The exported
ONNX files (vitmatte-small/base, birefnet HR-matting ONNX, classifier) are installed from the exported-models
release asset (install.cmd) or built locally; see tools\\export_vitmatte_onnx.py, tools\\export_birefnet_onnx.py
and tools\\export_classifier_onnx.py. The optional legacy sam3 set is skipped unless requested with --set sam3.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# Files actually loaded by the Rotoist runtime (keep in sync with src/cli/main.cpp doctor and src/core/*.cpp).
REQUIRED = {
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
}

# Optional legacy set(s): only processed when explicitly selected with --set (not downloaded by default).
OPTIONAL_SETS = {"sam3"}

# Files built by local export scripts (not hosted upstream with these names/checksums).
LOCAL_EXPORT = {
    "vitmatte": {"vitmatte-small.onnx", "vitmatte-base.onnx"},
    "birefnet": {"birefnet_hr_matting_1024.onnx", "birefnet_hr_matting_1024.onnx.data"},
    "classifier": {"mobilenet_v3_small.onnx", "imagenet_labels.json"},
}
EXPORT_HINT = {
    "vitmatte": "run tools\\export_vitmatte_onnx.py with tools\\refenv\\Scripts\\python.exe",
    "birefnet": "run tools\\export_birefnet_onnx.py with tools\\refenv\\Scripts\\python.exe",
    "classifier": "run tools\\export_classifier_onnx.py with tools\\refenv\\Scripts\\python.exe (optional auto-classifier)",
}

CHUNK = 8 * 1024 * 1024
UA = "Rotoist-model-fetch/1.0 (+local Nuke OFX plugin)"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def human_size(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024.0 or unit == "GB":
            return ("%.0f %s" if unit == "B" else "%.1f %s") % (n, unit)
        n /= 1024.0
    return "%.1f GB" % n


def repo_bases(meta):
    """Return URL prefixes for HF-hosted repositories recorded in a manifest set."""
    bases = []
    for repo in re.split(r"[;\s]+", str(meta.get("repo", ""))):
        repo = repo.strip().rstrip("/")
        if not repo.startswith("http"):
            continue
        if "huggingface.co/" in repo:
            bases.append(repo + "/resolve/main/")
        elif repo.startswith("https://github.com/"):
            bases.append(repo.replace("github.com", "raw.githubusercontent.com") + "/main/")
        elif repo.startswith("http://") or repo.startswith("https://"):
            bases.append(repo.rstrip("/") + "/")   # generic HTTP mirror (used by tests / custom manifests)
    return bases


def target_path(models_dir, set_name, rel):
    return Path(models_dir) / set_name / Path(*rel.split("/"))


def check_file(path, rec, quick=False):
    """Returns (status, detail) where status is one of ok, missing, size, hash."""
    if not path.is_file():
        return "missing", "not found"
    size = int(rec.get("size", 0) or 0)
    actual = path.stat().st_size
    if size and actual != size:
        return "size", "size %d != expected %d" % (actual, size)
    if quick:
        return "ok", ""
    want = str(rec.get("sha256", "")).lower()
    got = sha256_file(path)
    if want and got != want:
        return "hash", "sha256 %s... != expected %s..." % (got[:12], want[:12])
    return "ok", ""


def download_one(rec, bases, dest, timeout, retries):
    """Download rec['path'] from the first working repo base into dest (verified before replace)."""
    rel = rec["path"]
    want_sha = str(rec.get("sha256", "")).lower()
    want_size = int(rec.get("size", 0) or 0)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / (dest.name + ".part")
    errors = []
    for base in bases:
        url = base + urllib.parse.quote(rel, safe="/")
        for attempt in range(retries + 1):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                h = hashlib.sha256()
                got = 0
                with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp, "wb") as f:
                    while True:
                        b = resp.read(CHUNK)
                        if not b:
                            break
                        f.write(b)
                        h.update(b)
                        got += len(b)
                if want_size and got != want_size:
                    raise ValueError("size %d != expected %d" % (got, want_size))
                if want_sha and h.hexdigest().lower() != want_sha:
                    raise ValueError("sha256 %s... != expected %s..." % (h.hexdigest()[:12], want_sha[:12]))
                os.replace(tmp, dest)
                return True, url
            except urllib.error.HTTPError as exc:
                errors.append("%s -> HTTP %s" % (url, exc.code))
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
                if exc.code in (401, 403, 404):
                    break  # try the next repo base (if any), no point retrying
                if attempt < retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                break
            except Exception as exc:
                errors.append("%s -> %s" % (url, exc))
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
                if attempt < retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                break
    return False, "; ".join(errors[-3:]) if errors else "no download URL in manifest"


def select_records(manifest, sets, files_mode, only):
    """Yields (set_name, set_meta, rec) for the selected manifest files."""
    for set_name in sets:
        meta = manifest["sets"][set_name]
        by_path = {f["path"]: f for f in meta.get("files", [])}
        if only:
            rels = [r for r in only if r in by_path]
        elif files_mode == "all":
            rels = [f["path"] for f in meta.get("files", [])]
        else:
            req = REQUIRED.get(set_name, [])
            missing_def = [r for r in req if r not in by_path]
            if missing_def:
                raise RuntimeError("manifest set %s lacks required record(s): %s" % (set_name, ", ".join(missing_def)))
            rels = [r for r in req if r in by_path]
        for rel in rels:
            yield set_name, meta, by_path[rel]


def main(argv=None):
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Verify / download Rotoist models using models/manifest.json (SHA-256).")
    ap.add_argument("--manifest", default=str(root / "models" / "manifest.json"), help="manifest.json path")
    ap.add_argument("--models-dir", default="", help="models folder (default: folder containing manifest.json)")
    ap.add_argument("--set", action="append", default=[], metavar="NAME",
                    help="model set to process (repeatable; default all runtime sets except optional sam3)")
    ap.add_argument("--files", choices=("required", "all"), default="required",
                    help="required runtime files (default) or every file listed in the manifest")
    ap.add_argument("--only", action="append", default=[], metavar="RELPATH",
                    help="limit to manifest path(s) relative to each set folder (repeatable; for tests/tools)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true", help="check files only (default)")
    mode.add_argument("--download", action="store_true", help="download missing / corrupt files, verify, then report")
    ap.add_argument("--quick", action="store_true", help="verify presence and size only (no SHA-256 hashing)")
    ap.add_argument("--verbose", action="store_true", help="print every file status, not just summary + problems")
    ap.add_argument("--timeout", type=float, default=90.0, help="network timeout per attempt in seconds (default 90)")
    ap.add_argument("--retries", type=int, default=2, help="network retries per URL (default 2)")
    args = ap.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    manifest_path = Path(args.manifest)
    try:
        with open(manifest_path, "r", encoding="utf-8-sig") as f:
            manifest = json.load(f)
    except Exception as exc:
        print("ERROR: cannot read manifest %s: %s" % (manifest_path, exc))
        return 2
    sets_meta = manifest.get("sets", {})
    all_sets = list(sets_meta.keys())
    default_sets = [s for s in all_sets if s not in OPTIONAL_SETS]
    sets = args.set or default_sets
    bad = [s for s in sets if s not in sets_meta]
    if bad:
        print("ERROR: unknown model set(s): %s (available: %s)" % (", ".join(bad), ", ".join(all_sets)))
        return 2
    models_dir = Path(args.models_dir) if args.models_dir else manifest_path.parent
    download = bool(args.download)
    t0 = time.time()

    try:
        records = list(select_records(manifest, sets, args.files, args.only))
    except Exception as exc:
        print("ERROR: %s" % exc)
        return 2
    if args.only:
        found = {r["path"] for _, _, r in records}
        missing = [r for r in args.only if r not in found]
        if missing:
            print("ERROR: --only path(s) not in manifest sets %s: %s" % (",".join(sets), ", ".join(missing)))
            return 2

    counts = {"ok": 0, "missing": 0, "bad": 0, "needs_export": 0, "downloaded": 0, "failed": 0}
    problems = []
    noticed_license = set()

    def report(rec, status, detail):
        if args.verbose or status != "ok":
            line = "  [%s] %s/%s" % (status, set_name, rec["path"])
            if detail:
                line += " - " + detail
            print(line)
            sys.stdout.flush()

    for set_name, meta, rec in records:
        rel = rec["path"]
        dest = target_path(models_dir, set_name, rel)
        state, detail = check_file(dest, rec, quick=args.quick)
        if state == "ok":
            counts["ok"] += 1
            report(rec, "ok", human_size(dest.stat().st_size))
            continue

        if not download:
            if state == "missing" and rel in LOCAL_EXPORT.get(set_name, set()):
                counts["needs_export"] += 1
                detail += " (local export: %s)" % EXPORT_HINT.get(set_name, "see docs")
                report(rec, "NEEDS_EXPORT", detail)
            else:
                if state == "missing":
                    counts["missing"] += 1
                else:
                    counts["bad"] += 1
                report(rec, "MISSING" if state == "missing" else "BAD(%s)" % state, detail)
            problems.append((set_name, rel, "missing" if state == "missing" else "bad", detail))
            continue

        # download mode
        if state == "missing" and rel in LOCAL_EXPORT.get(set_name, set()):
            counts["needs_export"] += 1
            detail += " - local export required: %s" % EXPORT_HINT.get(set_name, "see docs")
            print("  [NEEDS_EXPORT] %s/%s - %s" % (set_name, rel, detail))
            problems.append((set_name, rel, "needs_export", detail))
            continue

        bases = repo_bases(meta)
        if not bases:
            counts["failed"] += 1
            msg = "no repository URL for set %s (local export: %s)" % (set_name, EXPORT_HINT.get(set_name, "see docs"))
            print("  [FAIL] %s/%s - %s" % (set_name, rel, msg))
            problems.append((set_name, rel, "failed", msg))
            continue

        if set_name not in noticed_license:
            noticed_license.add(set_name)
            lic = str(meta.get("license") or "")
            if lic:
                print("  [license] %s: %s (copies in licenses/models)" % (set_name, lic))
        label = "re-download" if state in ("hash", "size") else "download"
        print("  [%s] %s/%s (%s)%s" % (label, set_name, rel, human_size(rec.get("size", 0)),
                                       "" if state == "missing" else " - local file %s" % state))
        sys.stdout.flush()
        ok, info = download_one(rec, bases, dest, args.timeout, max(0, args.retries))
        if ok:
            counts["ok"] += 1
            counts["downloaded"] += 1
            report(rec, "ok", "sha256 verified (%s)" % human_size(dest.stat().st_size))
        else:
            counts["failed"] += 1
            print("  [FAIL] %s/%s - %s" % (set_name, rel, info))
            problems.append((set_name, rel, "failed", info))

    elapsed = time.time() - t0
    action = "download" if download else ("verify(quick)" if args.quick else "verify")
    print("Rotoist models %s: sets=%s files=%s -> %d ok, %d downloaded, %d missing, %d bad, %d needs-export, %d failed (%.1fs)" % (
        action, ",".join(sets), args.files if not args.only else "only:%d" % len(args.only),
        counts["ok"], counts["downloaded"], counts["missing"], counts["bad"], counts["needs_export"], counts["failed"], elapsed))
    if download and counts["ok"] == len(records) and not problems:
        print("models: PASS")
        return 0
    if not download and counts["ok"] == len(records):
        print("models: PASS")
        return 0
    print("models: FAIL (%d of %d selected file(s) not ready)" % (len(records) - counts["ok"], len(records)))
    if counts["missing"] or counts["bad"] or counts["failed"]:
        print("hint: run 'tools\\refenv\\Scripts\\python.exe tools\\fetch_models.py --download' to fetch hosted files")
    if counts["needs_export"]:
        print("hint: local-export ONNX files are built by tools\\export_*_onnx.py (see docs\\USER_GUIDE.md)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
