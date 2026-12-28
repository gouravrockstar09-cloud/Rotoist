#!/usr/bin/env python3
"""Rotoist M4 verification: docs, versions, portable paths, installed loader/config, bundle licence resources,
presets, example script, manifest and test results. Run: tools\\refenv\\Scripts\\python.exe scripts\\m4\\verify_m4.py
"""
import glob
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
M4 = ROOT / "cache" / "Rotoist" / "m4"
HOME = Path(os.environ.get("USERPROFILE") or str(Path.home()))
NUKE_LOADER = HOME / ".nuke" / "Rotoist"
USER_NUKE = HOME / ".nuke"
checks = []


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


def read(p):
    return Path(p).read_text(encoding="utf-8", errors="replace")


def norm(p):
    return str(p).replace("\\", "/").rstrip("/").lower()


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    global ROOT
    root_fwd = str(ROOT).replace("\\", "/")
    print("== Rotoist M4 verification ==")

    # ---- 1. documentation ---------------------------------------------------------------
    docs = ["README.md", "THIRD_PARTY_NOTICES.md", "docs/USER_GUIDE.md", "docs/FORMATS.md", "docs/LICENSES.md",
            "docs/INSPIRATION.md", "docs/M4_REPORT.md", "docs/M3_REPORT.md", "BUILD_PLAN.md"]
    missing = [d for d in docs if not (ROOT / d).is_file() or (ROOT / d).stat().st_size < 1500]
    check("D1 docs present and non-trivial (README, USER_GUIDE, FORMATS, LICENSES, INSPIRATION, notices, M4 report)",
          not missing, "missing/small=%s" % missing if missing else "%d docs" % len(docs))
    rd = read(ROOT / "README.md")
    ug = read(ROOT / "docs/USER_GUIDE.md")
    fm = read(ROOT / "docs/FORMATS.md")
    lic = read(ROOT / "docs/LICENSES.md") + read(ROOT / "THIRD_PARTY_NOTICES.md")
    check("D2 README links docs, names Rotoist 1.0.0 + new root + install/CLI",
          all(s in rd for s in ("Rotoist 1.0.0", "docs\\USER_GUIDE.md", "docs\\FORMATS.md", "docs\\LICENSES.md",
                                "install_rotoist.ps1", "rotoist_cli.exe", "install.cmd")))
    check("D3 USER_GUIDE covers all tabs, Objects syntax, presets, CorridorKey, cutout, OCIO, CLI",
          all(s in ug for s in ("Input", "Prompts", "Refiner", "CorridorKey", "Post", "Output", "Cache / Bake",
                                "Diagnostics", "Objects", "Green screen", "RGBA cutout", "Input OCIO space",
                                "Presets", "rotoist_cli", "fetch_models.py", "Troubleshooting")))
    check("D4 FORMATS covers OIIO lists, matte/cutout/OCIO, LICENSES covers SAM/ViTMatte/BiRefNet/CorridorKey/Apache/MIT",
          all(s in fm for s in ("OpenImageIO 3.2.1.2", "Matte-only output", "RGBA cutout output", "ACEScct", "Matte channel (EXR)"))
          and all(s in lic for s in ("SAM License", "ViTMatte", "BiRefNet", "CorridorKey", "Apache-2.0", "ONNX Runtime", "MIT")))
    check("D5 README layout accurate (src\\cli main.cpp, presets, examples, licenses)",
          "main.cpp (rotoist_cli)" in rd and "presets\\" in rd and "examples\\" in rd and "licenses\\" in rd)

    # ---- 2. versions & portable paths ---------------------------------------------------
    eng = read(ROOT / "src/ofx/engine.h")
    cm = read(ROOT / "CMakeLists.txt")
    inst = read(ROOT / "scripts/install_rotoist.ps1")
    ncfg = json.loads(read(ROOT / "nuke/rotoist_config.json"))
    check("V1 version 1.0.0 consistent (CMake project, engine.h macro, installer, nuke config)",
          'project(Rotoist VERSION 1.0.0' in cm and 'kRotoistVersion = ROTOIST_VERSION' in eng
          and "$Version = '1.0.0'" in inst and ncfg.get("version") == "1.0.0")
    check("V2 nuke config source points at new root", norm(ncfg.get("program_root")) == norm(ROOT)
          and norm(ncfg.get("ofx_dir")) == norm(ROOT / "dist/ofx") and "AI_Matte" not in json.dumps(ncfg))
    cli = read(ROOT / "src/cli/main.cpp")
    check("V3 CLI derives program root from exe (no hardcoded old path)",
          "defaultProgramRoot()" in cli and "AI_Matte" not in cli and "C:/VFX_Toolset" not in cli)

    # ---- 3. installed loader/config/env/init (real user install) -----------------------
    icfg_p = NUKE_LOADER / "rotoist_config.json"
    ist_p = NUKE_LOADER / "install_state.json"
    try:
        icfg = json.loads(read(icfg_p))
        ist = json.loads(read(ist_p))
    except Exception as exc:
        icfg, ist = {}, {}
        check("I0 installed config readable", False, str(exc))
    check("I1 installed loader 1.0.0 + new program root",
          icfg.get("version") == "1.0.0" and ist.get("version") == "1.0.0" and norm(icfg.get("program_root")) == norm(ROOT),
          "cfg=%s state=%s root=%s" % (icfg.get("version"), ist.get("version"), icfg.get("program_root")))
    check("I2 installed paths (models/cache/ofx/bundle/ck) valid",
          Path(icfg.get("models_dir", "")).is_dir() and Path(icfg.get("cache_root", "")).parent.is_dir()
          and Path(icfg.get("ofx_dir", "")).is_dir() and Path(icfg.get("ofx_bundle", "")).is_dir()
          and Path(icfg.get("corridorkey_backend", "")).is_dir() and Path(icfg.get("corridorkey_python", "")).is_file())
    same_loader = all((NUKE_LOADER / f).is_file() and sha(NUKE_LOADER / f) == sha(ROOT / "nuke" / f) for f in ("menu.py", "rotoist_nuke.py"))
    check("I3 installed loader scripts identical to sources (menu.py, rotoist_nuke.py)", same_loader)
    envv = os.environ.get("OFX_PLUGIN_PATH", "")
    # current process may not have refreshed env; read User env from registry for reliability
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            envv = winreg.QueryValueEx(k, "OFX_PLUGIN_PATH")[0]
    except Exception:
        pass
    parts = [p for p in envv.split(";") if p]
    want_ofx = str((ROOT / "dist/ofx")).replace("\\", "/")
    check("I4 user OFX_PLUGIN_PATH contains new root once and no old AI_Matte entry",
          sum(1 for p in parts if norm(p) == norm(want_ofx)) == 1 and not any("ai_matte" in p.lower() for p in parts), envv)
    init_p = USER_NUKE / "init.py"
    init_lines = read(init_p).splitlines() if init_p.is_file() else []
    rl = [l for l in init_lines if "Rotoist" in l and "pluginAddPath" in l]
    check("I5 init.py has one Rotoist marker line to ~/.nuke/Rotoist",
          len(rl) == 1 and ".nuke/rotoist" in rl[0].lower() and rl[0].endswith("# Rotoist"), rl[0] if rl else "none")

    # ---- 4. bundle & licence resources --------------------------------------------------
    bundle = ROOT / "dist/ofx/Rotoist.ofx.bundle"
    win = bundle / "Contents/Win64"
    licdir = bundle / "Contents/Resources/Licenses"
    bfiles = [p for p in bundle.rglob("*") if p.is_file()]
    dlls = list(win.glob("*.dll"))
    cli_env = dict(os.environ)
    cli_env["PATH"] = r"C:\Program Files\Nuke17.1v2;" + cli_env.get("PATH", "")
    doc_out = subprocess.run([str(ROOT / "build/core/bin/Release/rotoist_cli.exe"), "doctor"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", env=cli_env).stdout
    check("B1 bundle built with Rotoist.ofx, 39 DLLs and version 1.0.0",
          (win / "Rotoist.ofx").is_file() and (win / "rotoist_ort.dll").is_file() and len(dlls) == 39
          and "Rotoist CLI 1.0.0 (M4)" in doc_out and "doctor: PASS" in doc_out,
          "%d files, %d DLLs, %.1f MB" % (len(bfiles), len(dlls), sum(p.stat().st_size for p in bfiles) / (1024.0 * 1024.0)))
    lic_ok = ((licdir / "THIRD_PARTY_NOTICES.md").is_file() and (licdir / "LICENSES.md").is_file()
              and (licdir / "onnxruntime/LICENSE.txt").is_file() and (licdir / "vcpkg/openimageio.txt").is_file()
              and (licdir / "vcpkg/opencolorio.txt").is_file() and (licdir / "models/SAM-LICENSE.txt").is_file()
              and (licdir / "ocio-config-ACES-LICENSE.txt").is_file() and (licdir / "openfx-LICENSE.md").is_file())
    nlic = len([p for p in licdir.rglob("*") if p.is_file()]) if licdir.is_dir() else 0
    check("B2 bundle Contents\\Resources\\Licenses has notices + vcpkg/ORT/SAM/OCIO/OpenFX licence texts",
          lic_ok and nlic >= 38, "%d licence files" % nlic)
    src_lic = ROOT / "licenses"
    check("B3 licenses folder in repo matches bundle Resources\\Licenses contents",
          all((licdir / p.relative_to(src_lic)).is_file() for p in src_lic.rglob("*") if p.is_file()))

    # ---- 5. presets & example -----------------------------------------------------------
    preset_files = sorted((ROOT / "presets").glob("*.json"))
    presets_ok, pnames, keys = True, [], set()
    for pf in preset_files:
        try:
            j = json.loads(read(pf))
            if not j.get("name") or not isinstance(j.get("values"), dict) or not j["values"]:
                presets_ok = False
            pnames.append(j.get("name", pf.stem))
            keys.update(j.get("values", {}).keys())
        except Exception:
            presets_ok = False
    check("P1 six valid node presets with values", len(preset_files) == 6 and presets_ok, "; ".join(pnames))
    expected_knobs = {"Refiner_mode", "ViTMatte_model", "Hair_pass", "BiRefNet_guide", "Guided_filter_radius", "Output_mode",
                      "Despill", "Source", "Prompt", "Hint_quality", "Keep_intermediates"}
    check("P2 preset keys use real Nuke/OFX knob names (spaces->underscores)",
          expected_knobs.issubset(keys), "%d unique keys" % len(keys))
    ex = read(ROOT / "examples/Rotoist_example.nk")
    check("E1 example .nk has Read_Plate -> OFX Rotoist1 -> Write_Matte with box prompt",
          all(s in ex for s in ("name Read_Plate", "OFXcom.vfxtoolset.rotoist_v0", "name Rotoist1", "name Write_Matte",
                                "Prompt Box", "C:/path/to/plate/plate.####.exr", "Rotoist 1.0.0 (M4)")))

    # ---- 6. manifest + no stale paths in active files ----------------------------------
    man = json.loads(read(ROOT / "models/manifest.json"))
    roots = [str(v.get("root", "")).replace("\\", "/") for v in man.get("sets", {}).values()]
    total = sum(len(v.get("files", [])) for v in man.get("sets", {}).values())
    check("M1 manifest 5 sets, 17 runtime files, relative roots",
          set(man.get("sets", {}).keys()) == {"sam31", "sam3", "vitmatte", "birefnet", "classifier"} and total == 17
          and all(r == "models/" + k for k, v in man.get("sets", {}).items() for r in [str(v.get("root", "")).replace("\\", "/")]), "%d files; roots=%s" % (total, roots))
    stale = []
    scan_dirs = ["src", "scripts", "nuke", "presets", "examples", "tools/m0", "tools/m3", "tools/m4", "config"]
    scan_files = ["CMakeLists.txt", "CMakePresets.json", "vcpkg.json", "README.md", "THIRD_PARTY_NOTICES.md",
                  "tools/fetch_models.py", "tools/build_model_manifest.py", "engine/ck_worker.py",
                  "docs/USER_GUIDE.md", "docs/FORMATS.md", "docs/LICENSES.md", "docs/INSPIRATION.md"]
    skip_parts = ("tools/refenv", "tools/_ref", "__pycache__")
    cand = [ROOT / f for f in scan_files if (ROOT / f).is_file()]
    for d in scan_dirs:
        p = ROOT / d
        if p.is_dir():
            for f in p.rglob("*"):
                if f.is_file() and f.suffix.lower() in (".py", ".ps1", ".cpp", ".h", ".json", ".nk", ".md", ".txt"):
                    s = str(f).replace("\\", "/")
                    if not any(x in s for x in skip_parts):
                        cand.append(f)
    for f in cand:
        try:
            txt = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if "AI_Matte" in txt and f.name != "verify_m4.py":
            stale.append(str(f.relative_to(ROOT)).replace("\\", "/"))
    check("M2 no stale AI_Matte paths in active source/scripts/loader/presets/example/core docs",
          len(stale) == 0, "stale=%s" % stale if stale else "%d files scanned" % len(cand))

    # ---- 7. test results ----------------------------------------------------------------
    def res_line(name):
        p = M4 / name
        return read(p).splitlines()[0].strip() if p.is_file() else "missing"

    r_fetch = res_line("fetch_models_test.result.txt")
    r_clean = res_line("clean_install_test.result.txt")
    r_nuke = res_line("nuke_m4_tests.result.txt")
    check("T1 fetch_models unit/integration test result PASS", r_fetch == "PASS", r_fetch)
    check("T2 clean install/uninstall test result PASS", r_clean == "PASS", r_clean)
    check("T3 M4 headless Nuke test result PASS", r_nuke == "PASS", r_nuke)
    check("T4 nuke_m4_tests 14 checks and clean install 19 checks recorded",
          (M4 / "nuke_m4_tests.log").is_file() and "PASS (14/14)" in read(M4 / "nuke_m4_tests.log")
          and "PASS (19/19)" in read(M4 / "clean_install_test.log"), "")

    fails = [c for c in checks if not c[1]]
    print("== M4 verification: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    return 0 if not fails else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
