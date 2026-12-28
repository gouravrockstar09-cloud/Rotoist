#!/usr/bin/env python3
"""M4 tests for tools/fetch_models.py (checksum verify/download/repair/local-export) using a local HTTP server.

Run: tools\\refenv\\Scripts\\python.exe scripts\\m4\\test_fetch_models.py
Writes cache/Rotoist/m4/fetch_models_test.log and .result.txt (PASS/FAIL + line).
"""
import functools
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
FETCH = ROOT / "tools" / "fetch_models.py"
M4 = ROOT / "cache" / "Rotoist" / "m4"
LOG = M4 / "fetch_models_test.log"
RESULT = M4 / "fetch_models_test.result.txt"
M4.mkdir(parents=True, exist_ok=True)

lines, checks = [], []


def log(s):
    lines.append(str(s))
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    files = {}

    def do_GET(self):
        key = self.path.lstrip("/")
        if key in self.files:
            data = self.files[key]
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


def run(args, **kw):
    return subprocess.run([sys.executable, str(FETCH)] + args, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="rotoist_fetch_", dir=str(M4)))
    srv = None
    try:
        good = bytes((i * 37 + 11) % 256 for i in range(262144))
        good2 = bytes((i * 91 + 5) % 256 for i in range(65536))
        tampered = bytes((i * 13 + 3) % 256 for i in range(4096))
        Handler.files = {
            "repo/model/payload.bin": good,
            "repo/model/repair.bin": good2,
            "repo/model/bad.bin": tampered,          # manifest expects a different hash
          }
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % port

        manifest = {
            "schemaVersion": 1,
            "sets": {
                "custom": {
                    "repo": base + "/repo/",
                    "note": "local test set",
                    "files": [
                        {"path": "model/payload.bin", "size": len(good), "sha256": sha(good)},
                        {"path": "model/repair.bin", "size": len(good2), "sha256": sha(good2)},
                        {"path": "model/bad.bin", "size": len(tampered), "sha256": sha(b"expected-other-bytes")},
                    ],
                },
                "vitmatte": {
                    "repo": base + "/repo/",
                    "note": "local export in real manifest",
                    "files": [
                        {"path": "vitmatte-small.onnx", "size": 1234, "sha256": "0" * 64},
                        {"path": "vitmatte-base.onnx", "size": 4321, "sha256": "1" * 64},
                    ],
                },
            },
        }
        mpath = tmp / "manifest.json"
        mpath.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        models = tmp / "models"
        models.mkdir()
        common = ["--manifest", str(mpath), "--models-dir", str(models), "--retries", "0", "--timeout", "10"]

        # 1. verify fails before download
        r = run(common + ["--verify", "--files", "all", "--set", "custom"])
        check("F1 verify missing -> exit 1, MISSING reported",
              r.returncode == 1 and "MISSING" in r.stdout and "models: FAIL" in r.stdout, "rc=%d" % r.returncode)
        check("F2 nothing downloaded in verify mode", not (models / "custom").exists(), str(models))

        # 2. download all hosted files; bad.bin must fail checksum and not be left behind
        r = run(common + ["--download", "--files", "all", "--set", "custom"])
        p1 = models / "custom" / "model" / "payload.bin"
        p2 = models / "custom" / "model" / "repair.bin"
        pb = models / "custom" / "model" / "bad.bin"
        check("F3 download -> payload + repair saved with exact bytes, bad rejected",
              r.returncode == 1 and p1.read_bytes() == good and p2.read_bytes() == good2 and not pb.exists()
              and not any(models.rglob("*.part")) and "FAIL" in r.stdout,
              "rc=%d files=%s" % (r.returncode, sorted(x.name for x in (models / "custom" / "model").iterdir())))
        check("F4 bad file reports sha256 mismatch from server", "sha256" in r.stdout and "bad.bin" in r.stdout,
              [ln.strip() for ln in r.stdout.splitlines() if "bad.bin" in ln][-1][:150] if "bad.bin" in r.stdout else "")

        # 3. targeted verify of good files passes
        r = run(common + ["--verify", "--files", "all", "--set", "custom", "--only", "model/payload.bin", "--only", "model/repair.bin"])
        check("F5 targeted verify of downloaded files -> PASS", r.returncode == 0 and "models: PASS" in r.stdout, "rc=%d" % r.returncode)

        # 4. corrupt local file same size -> hash failure, download repairs it
        p2.write_bytes(bytes(reversed(good2)))
        r = run(common + ["--verify", "--files", "all", "--set", "custom", "--only", "model/repair.bin"])
        check("F6 corrupted file detected by sha256 (same size)", r.returncode == 1 and "BAD(hash)" in r.stdout, "rc=%d" % r.returncode)
        r = run(common + ["--download", "--files", "all", "--set", "custom", "--only", "model/repair.bin"])
        check("F7 re-download repairs corrupted file", r.returncode == 0 and p2.read_bytes() == good2 and "re-download" in r.stdout,
              "rc=%d" % r.returncode)
        r = run(common + ["--verify", "--files", "all", "--set", "custom", "--only", "model/repair.bin"])
        check("F8 verify after repair -> PASS", r.returncode == 0, "rc=%d" % r.returncode)

        # 5. quick mode checks size only
        p1.write_bytes(b"x" * len(good))   # same size wrong content
        rq = run(common + ["--verify", "--quick", "--files", "all", "--set", "custom", "--only", "model/payload.bin"])
        rs = run(common + ["--verify", "--files", "all", "--set", "custom", "--only", "model/payload.bin"])
        check("F9 --quick passes wrong content of same size, full sha256 catches it", rq.returncode == 0 and rs.returncode == 1,
              "quick rc=%d full rc=%d" % (rq.returncode, rs.returncode))

        # 6. local-export files are never fetched; clear NEEDS_EXPORT hint + non-zero
        r = run(common + ["--download", "--files", "required", "--set", "vitmatte"])
        check("F10 local-export file -> NEEDS_EXPORT, no download attempt, exit 1",
              r.returncode == 1 and "NEEDS_EXPORT" in r.stdout and "export_vitmatte_onnx.py" in r.stdout
              and not (models / "vitmatte" / "vitmatte-small.onnx").exists(), "rc=%d" % r.returncode)
        r = run(common + ["--verify", "--files", "required", "--set", "vitmatte"])
        check("F11 missing local export reported by verify as NEEDS_EXPORT", r.returncode == 1 and "NEEDS_EXPORT" in r.stdout, "rc=%d" % r.returncode)

        # 7. unknown set / path exit 2 with clear message
        r = run(common + ["--verify", "--set", "nope"])
        check("F12 unknown set -> exit 2", r.returncode == 2 and "unknown model set" in r.stdout, "rc=%d" % r.returncode)
        r = run(common + ["--verify", "--files", "all", "--set", "custom", "--only", "missing/file.bin"])
        check("F13 unknown --only path -> exit 2", r.returncode == 2 and "not in manifest" in r.stdout, "rc=%d" % r.returncode)

        fails = [c for c in checks if not c[1]]
        log("== M4 fetch_models tests: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
        RESULT.write_text(("PASS" if not fails else "FAIL") + "\n" + "\n".join(
            ("PASS " if ok else "FAIL ") + name + " - " + detail for name, ok, detail in checks) + "\n", encoding="utf-8")
        return 0 if not fails else 1
    except Exception:
        import traceback
        log(traceback.format_exc())
        RESULT.write_text("FAIL\nexception\n", encoding="utf-8")
        return 1
    finally:
        if srv:
            srv.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    rc = main()
    print(LOG.read_text(encoding="utf-8"))
    sys.exit(rc)
