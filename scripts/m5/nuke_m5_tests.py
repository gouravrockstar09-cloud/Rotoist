# Rotoist M5 - headless Nuke 17.1 tests: simple Group node, selector backend, planner, cache outputs
# (combined/separate/both), preview/Read+Switch, Create Reads, Standard CorridorKey + green-screen keying, errors.
# Run:  OFX_PLUGIN_PATH=<bundle dir>  Nuke17.1.exe -t scripts\m5\nuke_m5_tests.py
import glob
import json
import os
import shutil
import sys
import time
import traceback

import nuke

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

ROOT = (os.environ.get("ROTOIST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))).replace("\\", "/")
M5 = ROOT + "/cache/Rotoist/m5"
RUN = M5 + "/run"
VER = M5 + "/verify"
LOG = M5 + "/nuke_m5_tests.log"
RESULT = M5 + "/nuke_m5_tests.result.txt"
PLATE = ROOT + "/cache/Rotoist/m2/inputs/plate_2k_png"
DUAL = ROOT + "/cache/Rotoist/m3/dual/dual_2k"
DUAL_BOXES = [(0.19, 0.25, 0.33, 0.65, "ball", "ball"), (0.66, 0.41, 0.78, 0.75, "car", "vehicle")]
lines, results = [], []


def log(s):
    s = str(s)
    lines.append(s)
    try:
        with open(LOG, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass
    try:
        sys.stdout.write("[m5] " + s + "\n")
        sys.stdout.flush()
    except Exception:
        pass


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


def fresh_dir(p):
    if os.path.isdir(p):
        shutil.rmtree(p, ignore_errors=True)
    os.makedirs(p, exist_ok=True)


def make_read(path, first, last):
    r = nuke.createNode("Read", inpanel=False)
    r["file"].setValue(path)
    try:
        r["first"].setValue(first); r["last"].setValue(last)
    except Exception:
        pass
    return r


def new_node(read_path, first, last, cache, name):
    import rotoist_simple
    fresh_dir(cache)
    r = make_read(read_path, first, last)
    g = rotoist_simple.create(connect_selected=False)
    g.setName(name, uncollide=True)
    g.setInput(0, r)
    rotoist_simple.range_from_input(g)
    g["cache_dir"].setValue(cache)
    return r, g


def first_last(g):
    return int(g["range_first"].value()), int(g["range_last"].value())


def build_selection(g, boxes, quality="Rough", combined=True, separate=True, green_screen=False, tag="sess"):
    import rotoist_simple, rotoist_selector
    cache = rotoist_simple._cache_dir(g)
    first, last = first_last(g)
    t0 = time.time()
    png = rotoist_simple.render_reference(g, first)
    sess = rotoist_selector.SelectionSession(
        cache=cache, analysis_dir=cache + "/analysis", image_path=png, models_dir=rotoist_simple._models_dir(),
        python_exe=rotoist_simple._python_exe(), helper_script=rotoist_simple._helper_script(),
        ref_frame=first, first=first, last=last, frame_count=max(1, last - first + 1),
        ck_available=rotoist_simple._ck_available(), existing_selection=None,
        log_path=cache + "/logs/analysis_stderr.log", nuke_dir=rotoist_simple._nuke_dir(),
        render_reference=lambda f: rotoist_simple.render_reference(g, f))
    try:
        init = sess.start()
        if green_screen:
            sess.set_green_screen(True)
            sess.set_outputs(combined=True, separate=False)
        else:
            for (x1, y1, x2, y2, label, cat) in boxes:
                o = sess.segment_box(x1, y1, x2, y2)
                sess.update_object(o["id"], label=label, category=cat)
            sess.set_outputs(combined=combined, separate=separate)
        pl, sel = sess.build_plan(quality, frame_count=max(1, last - first + 1))
        saved = sess.save(plan=pl, quality_label=quality)
        count = len(sess.objects)
    finally:
        sess.close()
    elapsed = time.time() - t0
    rotoist_simple._apply_selection(g, saved, pl, quality)
    return pl, saved, init, elapsed, count


def output_files(cache, sub):
    base = cache + "/out/" + sub
    return sorted(os.path.basename(p) for p in glob.glob(base + "/**/*.exr", recursive=True))


def engine_manifests(cache):
    out = []
    for p in glob.glob(cache + "/work/engine_cache/jobs/*/manifest.json"):
        try:
            out.append(json.load(open(p, encoding="utf-8")))
        except Exception:
            pass
    return out


def copy_outputs(cache, dst):
    if os.path.isdir(dst):
        shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(dst, exist_ok=True)
    for sub in ("out", "work"):
        s = os.path.join(cache, sub)
        if os.path.isdir(s):
            shutil.copytree(s, os.path.join(dst, sub), dirs_exist_ok=True)
    for f in ("analysis/plan.json", "analysis/selection/selection.json", "rotoist_info.json"):
        s = os.path.join(cache, f)
        if os.path.isfile(s):
            d = os.path.join(dst, f)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copyfile(s, d)


# ============================================================================================
def test_node_and_draft_both():
    import rotoist_simple, rotoist_plan
    log("== M5-1. simple node UI + selector backend + Rough run (1 object, Combined + Separate, 2 frames) ==")
    cache = RUN + "/t1_ball"
    r, g = new_node(PLATE + "/plate.######.png", 0, 1, cache, "Rotoist1")
    # public UI is small (no old complex knobs on the Group); hidden state knobs exist
    gk = g.knobs()
    public = [k for k in gk if k in ("cache_dir", "select_objects", "quality", "preview_matte", "run_rotoist", "cancel_rotoist", "create_reads", "start_fresh", "range_first", "range_last", "status", "selection_summary")]
    leaked = [k for k in ("Refiner_mode", "Hair_pass", "Objects", "Prompt", "Output_mode", "OCIO_config", "Guided_filter_radius") if k in gk]
    check("M5-1a simple node panel has core controls only (no old complex knobs)", len(public) >= 10 and not leaked,
          "public=%d leaked=%s" % (len(public), leaked))
    check("M5-1b range from input -> 0..1", first_last(g) == (0, 1), str(first_last(g)))
    eng = rotoist_simple._inner(g, "Engine")
    check("M5-1c hidden engine + render/preview nodes created", eng is not None and all(rotoist_simple._inner(g, n) is not None for n in ("Write_plate", "Write_ref", "Read_preview", "Matte_rgba", "Switch_ready", "Output1")))

    pl, saved, init, sel_s, nobj = build_selection(g, [(0.20, 0.31, 0.40, 0.79, "ball", "ball")], quality="Rough", combined=True, separate=True)
    o = pl["objects"][0]
    check("M5-1d selector backend: CUDA + green-screen detect + 1 object mask/plan saved",
          pl.get("ok") and nobj == 1 and "CUDAExecutionProvider" in (init.get("providers") or [])
          and os.path.isfile(cache + "/analysis/selection/obj01_ball.png") and os.path.isfile(cache + "/analysis/selection/selection.json")
          and os.path.isfile(cache + "/analysis/plan.json") and o["pipeline"]["refiner"] == "vitmatte" and o["pipeline"]["vi_model"] == "small",
          "%.1fs · %s · mask=%s cplx=%.2f area=%.3f" % (sel_s, o["pipeline_label"], os.path.basename(o["mask_rel"]),
                                                          o["metrics"].get("complexity", 0), o["metrics"].get("area_frac", 0)))
    check("M5-1e selector backend fast (<12 s init+box+save)", sel_s < 12.0, "%.2fs" % sel_s)
    check("M5-1f node summary/quality/selection knob set", "ball" in str(g["selection_summary"].value()) and "Combined + Separate" in str(g["selection_summary"].value())
          and str(g["quality"].value()) == "Rough" and g["ready"].value() == 0,
          "%s | q=%s" % (g["selection_summary"].value(), g["quality"].value()))

    t0 = time.time()
    st = rotoist_simple.run(g)
    run_s = time.time() - t0
    files = sorted(os.path.basename(p) for p in glob.glob(cache + "/out/**/*.exr", recursive=True))
    want = ["combined.0000.exr", "combined.0001.exr", "obj01_ball.0000.exr", "obj01_ball.0001.exr"]
    check("M5-1g Run Rotoist (Rough) completes, ready=1, outputs written",
          st.startswith("done:") and g["ready"].value() == 1 and files == sorted(want),
          "%.1fs · %s · files=%s" % (run_s, st, files))
    info = json.load(open(cache + "/rotoist_info.json", encoding="utf-8"))
    check("M5-1h cache metadata (info/plan/selection/engine jobs) written",
          info.get("status") == "done" and info.get("selection", {}).get("outputs") == {"combined": True, "separate": True}
          and len(glob.glob(cache + "/plate/plate.*.exr")) == 2 and len(engine_manifests(cache)) == 1,
          "engine_jobs=%d plate=%d" % (len(engine_manifests(cache)), len(glob.glob(cache + "/plate/plate.*.exr"))))

    vals = list(g.knob("preview_matte").values())
    check("M5-1i preview matte choices Combined + Object 1 — ball", len(vals) == 2 and vals[0] == "Combined" and "Object 1" in vals[1] and "ball" in vals[1], str(vals))
    rd = rotoist_simple._inner(g, "Read_preview")
    try:
        g["preview_matte"].setValue(vals[1]); rotoist_simple._update_preview_read(g)
        f_obj = str(rd["file"].value())
        g["preview_matte"].setValue("Combined"); rotoist_simple._update_preview_read(g)
        f_comb = str(rd["file"].value())
    except Exception:
        f_obj = f_comb = ""
    check("M5-1j preview switch rewires internal Read_preview", "obj01_ball" in f_obj and "combined" in f_comb, "obj=%s comb=%s" % (os.path.basename(f_obj), os.path.basename(f_comb)))

    # Group output render (Write) -> file for pixel comparison in verify_m5
    w = nuke.createNode("Write", inpanel=False)
    w.setInput(0, g)
    vdir = VER + "/t1_ball"; fresh_dir(vdir)
    copy_outputs(cache, vdir)
    gdir = VER + "/t1_group"; fresh_dir(gdir)
    out_pat = gdir + "/group_write.####.exr"
    w["file"].setValue(out_pat); w["file_type"].setValue("exr"); w["channels"].setValue("rgba")
    try:
        nuke.execute(w, 0, 0, 1)
        gr = glob.glob(gdir + "/group_write.*.exr")
    except Exception as exc:
        gr = []
        log("group render exception: %s" % exc)
    check("M5-1k Group output renders cache-backed matte through Write (frame 0)", len(gr) == 1 and os.path.getsize(gr[0]) > 1000,
          "%s" % ([os.path.basename(x) for x in gr]))
    reads = sorted(n.name() for n in nuke.root().nodes() if n.name().startswith("Read_" + g.name() + "_") and rotoist_simple._is_our_reader(n))
    inside = [n.name() for n in g.nodes() if n.name().startswith("Read_" + g.name() + "_") or n.name() == "Rotoist_cache_" + g.name()]
    bds = [n.name() for n in nuke.root().nodes() if n.name() == "Rotoist_cache_" + g.name()]
    reader_node = nuke.root().node("Read_%s_Mattes" % g.name())
    rl = nuke.layers(reader_node) if reader_node is not None else []
    check("M5-1l Create Reads auto-created 1 root-level AOV reader group (combined + object layers) + backdrop (none inside the Group)",
          reads == ["Read_%s_Mattes" % g.name()] and len(bds) == 1 and not inside
          and "combined" in rl and "obj01_ball" in rl,
          "reads=%s backdrop=%s inside=%s layers=%s" % (reads, bds, inside, rl))
    return g, cache, vals


def test_quality_replan(g):
    import rotoist_simple
    log("== M5-2. quality change -> automatic plan update (no compute) ==")
    g["quality"].setValue("Best")
    try:
        rotoist_simple.knob_changed(g, g.knob("quality"))
    except Exception:
        pass
    pj = json.loads(str(g["plan_json"].value() or "{}"))
    o = (pj.get("objects") or [{}])[0]
    hero_ok = pj.get("ok") and o.get("pipeline", {}).get("refiner") == "vitmatte_ck" and pj.get("ck_passes") == 1 and g["ready"].value() == 0
    check("M5-2a Best replan for ball + sequence + CK available -> ViTMatte -> CorridorKey, ready reset", hero_ok,
          "%s · ck_passes=%s · ready=%s · status=%s" % (o.get("pipeline_label"), pj.get("ck_passes"), g["ready"].value(), str(g["status"].value())[:70]))
    g["quality"].setValue("Standard")
    try:
        rotoist_simple.knob_changed(g, g.knob("quality"))
    except Exception:
        pass
    pj = json.loads(str(g["plan_json"].value() or "{}"))
    o = (pj.get("objects") or [{}])[0]
    check("M5-2b Standard replan for ball -> fast ViTMatte Small, no CK", pj.get("ok") and o.get("pipeline", {}).get("refiner") == "vitmatte" and pj.get("ck_passes") == 0,
          o.get("pipeline_label"))
    g["quality"].setValue("Rough")
    try:
        rotoist_simple.knob_changed(g, g.knob("quality"))
    except Exception:
        pass


def test_errors():
    import rotoist_simple
    log("== M5-3. validation errors (cache folder / input / selection) ==")
    cache = RUN + "/t3_err"
    fresh_dir(cache)
    g = rotoist_simple.create(connect_selected=False)
    g.setName("RotoistErr", uncollide=True)
    st = rotoist_simple.run(g)
    check("M5-3a Run without cache folder / input reports error", st.startswith("error:") and g["job_running"].value() == 0, st[:90])
    r = make_read(PLATE + "/plate.######.png", 0, 1)
    g.setInput(0, r)
    rotoist_simple.range_from_input(g)
    g["cache_dir"].setValue(cache)
    st = rotoist_simple.run(g)
    check("M5-3b Run with cache+input but no selection reports error", st.startswith("error:") and "selection" in st.lower(), st[:100])
    check("M5-3c engine not started after validation errors", len(engine_manifests(cache)) == 0 and not os.path.isdir(cache + "/plate"))


def test_dual_outputs():
    import rotoist_simple, rotoist_plan
    log("== M5-4. dual objects: Both / Separate-only / Combined-only layouts (Rough, 2 frames) ==")
    cache = RUN + "/t4_dual"
    r, g = new_node(DUAL + "/dual.######.exr", 0, 1, cache, "RotoistDual")
    pl, saved, init, sel_s, nobj = build_selection(g, DUAL_BOXES, quality="Rough", combined=True, separate=True)
    check("M5-4a selector backend: 2 objects segmented on dual fixture + plan",
          pl.get("ok") and nobj == 2 and len(pl["objects"]) == 2 and all(o["pipeline"]["refiner"] == "vitmatte" for o in pl["objects"]),
          "%.1fs · %s" % (sel_s, " | ".join("%s:%s" % (o["label"], o["pipeline_label"]) for o in pl["objects"])))
    t0 = time.time()
    st = rotoist_simple.run(g)
    files = sorted(os.path.basename(p) for p in glob.glob(cache + "/out/**/*.exr", recursive=True))
    want_both = sorted(["combined.0000.exr", "combined.0001.exr", "obj01_ball.0000.exr", "obj01_ball.0001.exr", "obj02_car.0000.exr", "obj02_car.0001.exr"])
    check("M5-4b dual Both run -> combined + 2 separate matte sequences",
          st.startswith("done:") and files == want_both and g["ready"].value() == 1,
          "%.1fs · %s · files=%s" % (time.time() - t0, st, files))
    vboth = VER + "/t4_both"; copy_outputs(cache, vboth)

    # modify selection to separate-only, replan + run
    sel = json.loads(str(g["selection_json"].value()))
    sel["outputs"] = {"combined": False, "separate": True}
    pl2 = rotoist_plan.plan(sel, "rough", rotoist_simple._ck_available(), 2)
    rotoist_simple._apply_selection(g, sel, pl2, "Rough")
    t0 = time.time()
    st = rotoist_simple.run(g)
    files = sorted(os.path.basename(p) for p in glob.glob(cache + "/out/**/*.exr", recursive=True))
    comb = glob.glob(cache + "/out/combined/*.exr")
    check("M5-4c separate-only run -> out/objects only, no out/combined files",
          st.startswith("done:") and len(files) == 4 and len(comb) == 0 and all(f.startswith(("obj01_ball", "obj02_car")) for f in files)
          and pl2["objects"][0]["engine_output_rel"].startswith("out/objects/"),
          "%.1fs · files=%s" % (time.time() - t0, files))
    vsep = VER + "/t4_sep"; copy_outputs(cache, vsep)

    # combined-only
    sel["outputs"] = {"combined": True, "separate": False}
    pl3 = rotoist_plan.plan(sel, "rough", rotoist_simple._ck_available(), 2)
    rotoist_simple._apply_selection(g, sel, pl3, "Rough")
    t0 = time.time()
    st = rotoist_simple.run(g)
    out_files = sorted(os.path.basename(p) for p in glob.glob(cache + "/out/**/*.exr", recursive=True))
    work_obj = sorted(os.path.basename(p) for p in glob.glob(cache + "/work/objects/**/*.exr", recursive=True))
    check("M5-4d combined-only run -> out/combined only; per-object mattes stay in work/objects",
          st.startswith("done:") and out_files == ["combined.0000.exr", "combined.0001.exr"] and len(work_obj) == 4
          and pl3["objects"][0]["engine_output_rel"].startswith("work/objects/"),
          "%.1fs · out=%s work=%s" % (time.time() - t0, out_files, work_obj))
    vcomb = VER + "/t4_comb"; copy_outputs(cache, vcomb)


def test_ck_and_greenscreen():
    import rotoist_simple
    log("== M5-5. Standard character -> CorridorKey (ViTMatte hint) + green-screen CorridorKey key ==")
    # Standard character on plate_2k: planner picks ViTMatte -> CorridorKey
    cache = RUN + "/t5_ck_char"
    r, g = new_node(PLATE + "/plate.######.png", 0, 1, cache, "RotoistCK")
    pl, saved, init, sel_s, nobj = build_selection(g, [(0.20, 0.31, 0.40, 0.79, "hero", "character")], quality="Standard", combined=True, separate=False)
    o = pl["objects"][0]
    check("M5-5a Standard character plan -> ViTMatte Small + hair + guided -> CorridorKey (1 CK pass)",
          pl.get("ok") and o["pipeline"]["refiner"] == "vitmatte_ck" and o["pipeline"]["vi_model"] == "small" and o["pipeline"]["hair"]
          and o["pipeline"]["guided_radius"] == 4 and o["pipeline"]["hint_quality"] == 0.9 and pl.get("ck_passes") == 1,
          "%s · ck_passes=%s" % (o["pipeline_label"], pl.get("ck_passes")))
    t0 = time.time()
    st = rotoist_simple.run(g)
    run_s = time.time() - t0
    files = output_files(cache, "combined")
    mans = engine_manifests(cache)
    ck_used = any((m.get("corridorkey") or {}).get("used") or (m.get("refiner") or {}).get("mode") == "vitmatte_ck" for m in mans)
    check("M5-5b Standard character run executes CorridorKey and writes combined matte",
          st.startswith("done:") and files == ["combined.0000.exr", "combined.0001.exr"] and ck_used and g["ready"].value() == 1,
          "%.1fs · %s · manifests=%d" % (run_s, st, len(mans)))
    copy_outputs(cache, VER + "/t5_ck_char")

    # green-screen key (no hint, no objects)
    cache = RUN + "/t5_green"
    r, g2 = new_node(PLATE + "/plate.######.png", 0, 1, cache, "RotoistGreen")
    pl, saved, init, sel_s, nobj = build_selection(g2, [], quality="Standard", combined=True, separate=True, green_screen=True)
    gsz = pl["objects"][0]
    check("M5-5c green-screen option -> CorridorKey no-hint plan, combined only",
          pl.get("ok") and pl.get("green_screen") and gsz["pipeline"]["prompt"] == "none" and gsz["pipeline"]["refiner"] == "corridorkey"
          and pl["outputs"] == {"combined": True, "separate": False} and pl.get("ck_passes") == 1,
          "%s · %s" % (gsz["pipeline_label"], gsz["reason"]))
    t0 = time.time()
    st = rotoist_simple.run(g2)
    run_s = time.time() - t0
    files = sorted(os.path.basename(p) for p in glob.glob(cache + "/out/keying/no_hint_standard/no_hint_standard.*.exr"))
    mans = engine_manifests(cache)
    gs_ck = any((m.get("prompt") or {}).get("type") == "none" for m in mans)
    check("M5-5d green-screen run completes with CorridorKey (no SAM hint) and writes combined matte",
          st.startswith("done:") and files == ["no_hint_standard.0000.exr", "no_hint_standard.0001.exr"] and len(mans) == 1 and gs_ck,
          "%.1fs · %s · manifests=%d" % (run_s, st, len(mans)))
    copy_outputs(cache, VER + "/t5_green")


def main():
    log("Rotoist M5 headless tests - Nuke %s" % nuke.NUKE_VERSION_STRING)
    if os.path.isdir(RUN):
        shutil.rmtree(RUN, ignore_errors=True)
    os.makedirs(RUN, exist_ok=True)
    if os.path.isdir(VER):
        shutil.rmtree(VER, ignore_errors=True)
    os.makedirs(VER, exist_ok=True)
    try:
        g, cache, vals = test_node_and_draft_both()
        test_quality_replan(g)
    except Exception:
        log("EXCEPTION test1\n" + traceback.format_exc())
        check("test1 exception", False, traceback.format_exc().splitlines()[-1][:160])
    for fn in (test_errors, test_dual_outputs, test_ck_and_greenscreen):
        try:
            fn()
        except Exception:
            log("EXCEPTION in %s\n%s" % (fn.__name__, traceback.format_exc()))
            check(fn.__name__, False, "exception")
    fails = [r for r in results if not r[1]]
    log("== M5 headless Nuke suite: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(results) - len(fails), len(results)))
    try:
        with open(RESULT, "w", encoding="utf-8") as f:
            f.write(("PASS" if not fails else "FAIL") + "\n")
            for name, ok, detail in results:
                f.write(("PASS " if ok else "FAIL ") + name + " - " + detail + "\n")
    except Exception:
        pass
    os._exit(0 if not fails else 1)


main()
