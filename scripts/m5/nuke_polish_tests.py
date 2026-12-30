# Rotoist polish tests (headless Nuke 17.1): Create Reads (root-level, repeatable, loads mattes, legacy cleanup),
# resume / start-fresh, quality labels, auto-probe (Rough/Standard/Best), progress knob, timing estimate, labels.
# Run: OFX_PLUGIN_PATH=<bundle dir> Nuke17.1.exe -t scripts\m5\nuke_polish_tests.py
import glob
import json
import os
import shutil
import subprocess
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
POL = M5 + "/polish"
LOG = M5 + "/nuke_polish_tests.log"
RESULT = M5 + "/nuke_polish_tests.result.txt"
PLATE = ROOT + "/cache/Rotoist/m2/inputs/plate_2k_png"
BUS = ROOT + "/cache/Rotoist/m1/text_test/bus_move/bus.%06d.png"
PY = ROOT + "/tools/refenv/Scripts/python.exe"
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
        sys.stdout.write("[polish] " + s + "\n")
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
    r = nuke.nodes.Read(file=path, first=first, last=last)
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


def build_selection(g, image_path, boxes, quality="Rough", combined=True, separate=True, green_screen=False, label_override=None):
    import rotoist_simple, rotoist_selector
    cache = rotoist_simple._cache_dir(g)
    first, last = int(g["range_first"].value()), int(g["range_last"].value())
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
    rotoist_simple._apply_selection(g, saved, pl, quality)
    return pl, saved, init, time.time() - t0, count


def manifests(cache):
    out = []
    for p in glob.glob(cache + "/work/engine_cache/jobs/*/manifest.json"):
        try:
            out.append(json.load(open(p, encoding="utf-8")))
        except Exception:
            pass
    return out


def root_reader_names(g):
    import rotoist_simple
    pre = "Read_%s_" % g.name()
    return sorted(n.name() for n in nuke.root().nodes() if n.name().startswith(pre) and rotoist_simple._is_our_reader(n))


def root_backdrop(g):
    return nuke.root().node("Rotoist_cache_%s" % g.name())


def compare_png(p_reader, p_group):
    code = (
        "import sys, numpy as np\n"
        "from PIL import Image\n"
        "a=np.asarray(Image.open(sys.argv[1]).convert('RGBA'),dtype=np.float32)\n"
        "b=np.asarray(Image.open(sys.argv[2]).convert('RGBA'),dtype=np.float32)\n"
        "d=np.abs(a-b); ra=np.abs(a[...,0]-a[...,3])\n"
        "print('%.5f %.3f %.5f %.3f' % (float(d.mean()), float(d.max()), float(ra.mean()), float(a[...,0].mean())))\n")
    r = subprocess.run([PY, "-c", code, p_reader, p_group], capture_output=True, text=True, timeout=60)
    try:
        vals = [float(x) for x in (r.stdout.strip().splitlines()[-1]).split()]
        return vals
    except Exception:
        return [9.0, 255.0, 9.0, 0.0]


def render_png(source, out_pat, frame=0):
    w = nuke.nodes.Write(inputs=[source])
    w["file"].setValue(out_pat)
    try:
        w["file_type"].setValue("png")
    except Exception:
        pass
    try:
        w["channels"].setValue("rgba")
        w["raw"].setValue(True)
    except Exception:
        pass
    nuke.execute(w, int(frame), int(frame), 1)
    fs = sorted(glob.glob(out_pat.replace("####", "%04d" % int(frame))))
    nuke.delete(w)
    return fs[0] if fs else ""


# ============================================================================================
def test_create_reads():
    import rotoist_simple
    log("== P1. Create Reads: root-level, repeatable, display-ready (RGB+A), ready heal, legacy cleanup, stale ==")
    cache = POL + "/p1_bus"
    r, g = new_node(BUS, 0, 1, cache, "RotoistCR")
    pl, sel, init, secs, nobj = build_selection(g, BUS, [(0.25, 0.3, 0.78, 0.72, "minibus", "vehicle")], quality="Rough", combined=True, separate=True)
    check("CR1 Rough selection plan (no auto-probe) + quality label Rough",
          pl.get("ok") and pl.get("quality_label") == "Rough" and not (pl["objects"][0].get("auto_tune") or {}).get("enabled"),
          "%.1fs %s" % (secs, pl["objects"][0]["pipeline_label"]))
    st = rotoist_simple.run(g)
    check("CR2 Rough run completes", st.startswith("done:") and g["ready"].value() == 1, st[:120])
    check("CR3 auto Create Reads created 1 root AOV reader group + backdrop, none inside the Group",
          root_reader_names(g) == ["Read_RotoistCR_Mattes"]
          and root_backdrop(g) is not None
          and not any(n.name().startswith("Read_RotoistCR_") or n.name() == "Rotoist_cache_RotoistCR" for n in g.nodes()),
          "root=%s inside=%s" % (root_reader_names(g), [n.name() for n in g.nodes()]))
    rd = nuke.root().node("Read_RotoistCR_Mattes")
    inner = rd.node("Read_matte") if rd is not None else None
    r_layers = nuke.layers(rd) if rd is not None else []
    check("CR4 AOV reader Group has Read_matte -> Matte_rgba (Shuffle) -> Output1 with bundle pattern + range + layers",
          rd is not None and inner is not None and rd.node("Matte_rgba") is not None and rd.node("Output1") is not None
          and rd.node("Matte_rgba").Class() == "Shuffle"
          and "work/aov/mattes" in str(inner["file"].value()).replace("\\", "/") and int(inner["first"].value()) == 0 and int(inner["last"].value()) == 1
          and inner["raw"].value() is True and "combined" in r_layers and "obj01_minibus" in r_layers,
          "file=%s layers=%s" % (str(inner["file"].value()) if inner is not None else "", r_layers))
    # --- render reader output vs Rotoist group output at frame 0 (both PNG RGBA) and check RGB==A (matte loads in RGB)
    d = POL + "/p1_render"; fresh_dir(d)
    try:
        rotoist_simple._set_json_knob(g, "preview_items", rotoist_simple._selection_summary_items(g, sel, rotoist_simple._json_knob(g, "plan_json")))
        rotoist_simple._set_preview_choices(g, rotoist_simple._json_knob(g, "preview_items"), current_key="combined")
        rotoist_simple._update_preview_read(g)
        p_reader_pat = d + "/reader.####.png"
        p_group_pat = d + "/group.####.png"
        p_reader = render_png(rd, p_reader_pat, 0)
        p_group = render_png(g, p_group_pat, 0)
        vals = compare_png(p_reader, p_group) if (p_reader and p_group) else [9, 255, 9, 0]
        check("CR5 AOV reader default layer loads baked matte: matches Group output and matte is in RGB and A",
              bool(p_reader and p_group) and vals[0] < 1.0 and vals[1] <= 2.0 and vals[2] < 1.0 and vals[3] > 5.0,
              "mean_diff=%.4f max_diff=%.1f mean|R-A|=%.4f meanR=%.1f" % tuple(vals[:4]))
        # extract the per-object layer with a Shuffle node and compare against the Group's object preview
        sh_obj = nuke.nodes.Shuffle(inputs=[rd], name="TestShuffleObj")
        sh_obj["in"].setValue("obj01_minibus"); sh_obj["out"].setValue("rgba")
        p_shuf = render_png(sh_obj, d + "/shuffle_obj.####.png", 0)
        rotoist_simple._set_preview_choices(g, rotoist_simple._json_knob(g, "preview_items"), current_key="obj1")
        rotoist_simple._update_preview_read(g)
        p_obj = render_png(g, d + "/group_obj.####.png", 0)
        vals2 = compare_png(p_shuf, p_obj) if (p_shuf and p_obj) else [9, 255, 9, 0]
        check("CR5b Shuffle extracts AOV layer obj01_minibus from reader: matches Group object output (RGB+A)",
              bool(p_shuf and p_obj) and vals2[0] < 1.0 and vals2[1] <= 2.0 and vals2[2] < 1.0 and vals2[3] > 5.0,
              "mean_diff=%.4f max_diff=%.1f mean|R-A|=%.4f meanR=%.1f layers=%s" % (tuple(vals2[:4]) + (nuke.layers(rd),)))
        try: nuke.delete(sh_obj)
        except Exception: pass
        rotoist_simple._set_preview_choices(g, rotoist_simple._json_knob(g, "preview_items"), current_key="combined")
        rotoist_simple._update_preview_read(g)
    except Exception:
        log(traceback.format_exc())
        check("CR5 reader render check exception", False, traceback.format_exc().splitlines()[-1][:160])
    # --- delete readers + backdrop, then call from INSIDE the Group context (simulates the Create Reads button)
    for nm in root_reader_names(g):
        n = nuke.root().node(nm)
        if n is not None:
            nuke.delete(n)
    bd = root_backdrop(g)
    if bd is not None:
        nuke.delete(bd)
    check("CR6 deleted all readers + backdrop", not root_reader_names(g) and root_backdrop(g) is None)
    with g:
        readers = rotoist_simple.make_reads(g)
    st1 = str(g["status"].value())
    check("CR7 Create Reads from Group context recreates 1 root AOV reader + backdrop (created 1)",
          len(readers) == 1 and root_reader_names(g) == ["Read_RotoistCR_Mattes"]
          and root_backdrop(g) is not None and st1.startswith("Create Reads: created 1") and not [n for n in g.nodes() if n.name().startswith("Read_RotoistCR_")],
          "%s | %s" % (root_reader_names(g), st1))
    with g:
        readers2 = rotoist_simple.make_reads(g)
    st2 = str(g["status"].value())
    check("CR8 second click updates in place (updated 1, no duplicates)",
          len(readers2) == 1 and len(root_reader_names(g)) == 1 and "created 0" in st2 and "updated 1" in st2, st2)
    # --- ready=0 / stale preview_items heal + creation after deleting readers
    for nm in root_reader_names(g):
        n = nuke.root().node(nm)
        if n is not None:
            nuke.delete(n)
    g["ready"].setValue(0)
    g["preview_items"].setValue("")
    with g:
        readers3 = rotoist_simple.make_reads(g)
    check("CR9 works when ready=0 / preview_items cleared (derives from disk, heals ready + preview choices)",
          len(readers3) == 1 and root_reader_names(g) == ["Read_RotoistCR_Mattes"]
          and g["ready"].value() == 1 and len(json.loads(str(g["preview_items"].value()))) == 2,
          "ready=%s items=%d" % (g["ready"].value(), len(json.loads(str(g["preview_items"].value() or "[]")))))
    # --- legacy hidden nodes cleanup inside Group + legacy root Read rename/free
    try:
        for n in list(root_reader_names(g)):
            nn = nuke.root().node(n)
            if nn is not None:
                nuke.delete(nn)
        bd = root_backdrop(g)
        if bd is not None:
            nuke.delete(bd)
        with g:
            lr = nuke.nodes.Read(name="Read_%s_Old" % g.name())
            lr["file"].setValue(cache + "/out/combined/combined.####.exr")
            lb = nuke.nodes.BackdropNode(name="Rotoist_cache_%s" % g.name())
        # root-level legacy standalone Read too
        leg = nuke.nodes.Read(name="Read_%s_LegacyCombined" % g.name())
        leg["file"].setValue(cache + "/out/combined/combined.####.exr")
        with g:
            readers4 = rotoist_simple.make_reads(g)
        st4 = str(g["status"].value())
        inside_left = [n.name() for n in g.nodes() if n.name().startswith("Read_%s_" % g.name()) or n.name() == "Rotoist_cache_%s" % g.name()]
        check("CR10 legacy hidden helpers inside the Group removed; new root AOV reader created",
              not inside_left and len(readers4) == 1 and "cleaned" in st4, "%s | %s" % (st4, inside_left))
        leg = nuke.root().node("Read_%s_LegacyCombined" % g.name()) or nuke.root().node("Read_%s_LegacyCombined_legacy" % g.name())
        check("CR11 legacy root-level standalone Read freed/renamed", leg is None or "legacy" in leg.name() or not leg.name().startswith("Read_%s_LegacyCombined" % g.name()),
              leg.name() if leg is not None else "deleted")
    except Exception:
        log(traceback.format_exc())
        check("CR10/11 legacy cleanup exception", False, traceback.format_exc().splitlines()[-1][:160])
    # --- stale reader removal when outputs change (combined no longer requested)
    sel2 = json.loads(str(g["selection_json"].value()))
    sel2["outputs"] = {"combined": False, "separate": True}
    rotoist_simple._set_json_knob(g, "selection_json", sel2)
    with g:
        readers5 = rotoist_simple.make_reads(g)
    rd5 = readers5[0] if readers5 else None
    l5 = nuke.layers(rd5) if rd5 is not None else []
    check("CR12 outputs change (separate only): AOV reader updated to only obj01_minibus layer (combined removed)",
          root_reader_names(g) == ["Read_RotoistCR_Mattes"] and len(readers5) == 1
          and "obj01_minibus" in l5 and "combined" not in l5 and "updated 1" in str(g["status"].value()),
          "%s layers=%s status=%s" % (root_reader_names(g), l5, str(g["status"].value())[:120]))
    # --- missing outputs -> no broken readers, clear message (quiet avoids blocking dialog)
    shutil.rmtree(cache + "/out", ignore_errors=True)
    with g:
        readers6 = rotoist_simple.make_reads(g, quiet=True)
    check("CR13 no baked files -> stale readers/backdrop removed, no broken nodes",
          readers6 == [] and not root_reader_names(g) and root_backdrop(g) is None, str(root_reader_names(g)))
    return g


def test_resume_and_labels():
    import rotoist_simple
    log("== P2. Resume / start_fresh / quality labels / progress_json / timing estimate ==")
    cache = POL + "/p2_resume"
    r, g = new_node(PLATE + "/plate.######.png", 0, 1, cache, "RotoistResume")
    vals = list(g.knob("quality").values())
    check("R1 quality knob labels Rough / Standard / Best (default Standard)",
          tuple(vals) == ("Rough", "Standard", "Best") and str(g["quality"].value()) == "Standard", "%s default=%s" % (vals, g["quality"].value()))
    check("R2 start_fresh knob exists and defaults off", g.knob("start_fresh") is not None and g["start_fresh"].value() is False)
    check("R2b Progress tab custom knob exists on the Rotoist node", g.knob("bake_progress") is not None,
          str(g.knob("bake_progress").Class()) if g.knob("bake_progress") is not None else "missing")
    # old saved node: legacy Draft/Standard/Hero labels + missing runtime knobs are migrated by _ensure_runtime_knobs
    try:
        old = nuke.nodes.Group(name="OldRotoistProbe")
        qk = nuke.Enumeration_Knob("quality", "quality", ["Draft", "Standard", "Hero"])
        old.addKnob(qk); qk.setValue("Hero")
        rotoist_simple._ensure_runtime_knobs(old)
        qvals = [str(x) for x in old.knob("quality").values()]
        check("R2c existing old node migrates quality labels (Hero->Best) + gets Progress tab/start_fresh knobs",
              qvals == ["Rough", "Standard", "Best"] and str(old["quality"].value()) == "Best"
              and old.knob("bake_progress") is not None and old.knob("start_fresh") is not None and old.knob("progress_json") is not None,
              "values=%s current=%s tab=%s" % (qvals, old["quality"].value(), old.knob("bake_progress") is not None))
        nuke.delete(old)
    except Exception:
        log(traceback.format_exc())
        check("R2c old node migration exception", False, traceback.format_exc().splitlines()[-1][:160])
    pl, sel, init, secs, nobj = build_selection(g, PLATE + "/plate.######.png", [(0.20, 0.31, 0.40, 0.79, "ball", "ball")], quality="Rough", combined=True, separate=True)
    # old alias via _apply_selection: Draft -> Rough, Hero -> Best
    rotoist_simple._apply_selection(g, sel, pl, "Draft")
    q_alias = str(g["quality"].value())
    rotoist_simple._apply_selection(g, sel, pl, "Hero")
    q_alias2 = str(g["quality"].value())
    rotoist_simple._apply_selection(g, sel, pl, "Rough")
    check("R3 legacy quality labels map (Draft->Rough, Hero->Best)", q_alias == "Rough" and q_alias2 == "Best", "%s / %s" % (q_alias, q_alias2))
    t0 = time.time()
    st = rotoist_simple.run(g)
    t_first = time.time() - t0
    mans1 = [m for m in manifests(cache) if (m.get("refiner") or {}).get("mode") == "vitmatte"]
    res1 = (mans1[-1].get("result") or {}) if mans1 else {}
    plate0 = cache + "/plate/plate.000000.exr"
    mt0 = os.path.getmtime(plate0) if os.path.isfile(plate0) else 0
    check("R4 first Rough run computes 2 frames", st.startswith("done:") and res1.get("frames_computed") == 2 and res1.get("frames_cached") == 0,
          "%.1fs result=%s" % (t_first, {k: res1.get(k) for k in ("frames_computed", "frames_cached")}))
    check("R5 run_state.json + timing history written",
          os.path.isfile(cache + "/run_state.json") and os.path.isfile(cache + "/analysis/timing_history.json")
          and json.load(open(cache + "/run_state.json", encoding="utf-8")).get("status") == "done",
          "ok")
    # progress_json final snapshot + plan estimate
    try:
        pj = json.loads(str(g["progress_json"].value() or "{}"))
    except Exception:
        pj = {}
    pplan = json.loads(str(g["plan_json"].value() or "{}"))
    check("R6 progress_json final snapshot done/100% + timing estimate in plan",
          pj.get("state") == "done" and pj.get("pct") == 1.0 and (pplan.get("timing_estimate") or {}).get("seconds", 0) > 0
          and (pplan.get("timing_estimate") or {}).get("from_history") is True,
          "snap=%s estimate=%s" % (pj.get("state"), pplan.get("timing_estimate")))
    # simulate partial loss: delete last frames, run same plan -> resume reuses plate + cached alpha, exports missing
    for f in (cache + "/out/objects/obj01_ball/obj01_ball.0001.exr", cache + "/out/combined/combined.0001.exr"):
        if os.path.isfile(f):
            os.remove(f)
    time.sleep(0.05)
    t0 = time.time()
    st2 = rotoist_simple.run(g)
    t_second = time.time() - t0
    mans2 = [m for m in manifests(cache) if (m.get("refiner") or {}).get("mode") == "vitmatte"]
    res2 = (mans2[-1].get("result") or {}) if mans2 else {}
    mt1 = os.path.getmtime(plate0) if os.path.isfile(plate0) else 0
    check("R7 same-plan rerun resumes: plate reused, 2 engine frames cached/0 computed, missing outputs restored",
          st2.startswith("done:") and res2.get("frames_cached") == 2 and res2.get("frames_computed") == 0
          and os.path.isfile(cache + "/out/combined/combined.0001.exr") and os.path.isfile(cache + "/out/objects/obj01_ball/obj01_ball.0001.exr")
          and mt0 == mt1, "%.1fs result=%s plate_mtime_same=%s" % (t_second, {k: res2.get(k) for k in ("frames_computed", "frames_cached")}, mt0 == mt1))
    check("R8 resume run faster / still done status", t_second <= t_first + 1.0 and g["ready"].value() == 1, "first %.1fs second %.1fs" % (t_first, t_second))
    # start fresh -> recompute + new plate mtime
    time.sleep(0.05)
    g["start_fresh"].setValue(True)
    st3 = rotoist_simple.run(g)
    mans3 = [m for m in manifests(cache) if (m.get("refiner") or {}).get("mode") == "vitmatte"]
    res3 = (mans3[-1].get("result") or {}) if mans3 else {}
    mt2 = os.path.getmtime(plate0) if os.path.isfile(plate0) else 0
    g["start_fresh"].setValue(False)
    check("R9 start fresh ignores caches: plate re-rendered + 2 frames computed, 0 cached",
          st3.startswith("done:") and res3.get("frames_computed") == 2 and res3.get("frames_cached") == 0 and mt2 > mt1,
          "result=%s plate_newer=%s" % ({k: res3.get(k) for k in ("frames_computed", "frames_cached")}, mt2 > mt1))
    return g


def test_auto_probe():
    import rotoist_simple
    log("== P3. Auto-probe on Standard and Best (bus fixture), state applied + cached on rerun ==")
    cache = POL + "/p3_probe"
    r, g = new_node(BUS, 0, 1, cache, "RotoistProbe")
    pl, sel, init, secs, nobj = build_selection(g, BUS, [(0.25, 0.3, 0.78, 0.72, "minibus", "vehicle")], quality="Standard", combined=True, separate=False)
    check("AP1 Standard complex vehicle plan enables probe with >=2 candidates",
          pl.get("ok") and (pl["objects"][0].get("auto_tune") or {}).get("enabled") and len(pl["objects"][0]["auto_tune"]["candidates"]) >= 2,
          "%s" % pl["objects"][0]["auto_tune"].get("candidate_notes"))
    t0 = time.time()
    st = rotoist_simple.run(g)
    run_s = time.time() - t0
    pj = json.loads(str(g["plan_json"].value() or "{}"))
    at = (pj.get("objects") or [{}])[0].get("auto_tune") or {}
    check("AP2 Standard probe ran, scored candidates and applied the best preset (plan + auto_tune recorded)",
          st.startswith("done:") and at.get("method") == "probe" and at.get("result") and len(at.get("results") or []) >= 2
          and all(r.get("ok") for r in at.get("results") or []) and (at.get("result") or {}).get("score") is not None,
          "%.1fs chosen=%s score=%s results=%s" % (run_s, pj["objects"][0].get("pipeline_label"), (at.get("result") or {}).get("score"),
                                                   [(r.get("cand_index"), r.get("score")) for r in at.get("results") or []]))
    check("AP3 probe temp folder cleaned; run_state stores auto choices",
          not os.path.isdir(cache + "/work/auto_probe") and bool(json.load(open(cache + "/run_state.json", encoding="utf-8")).get("auto_choices")),
          "probe_dir=%s" % os.path.isdir(cache + "/work/auto_probe"))
    n_man = len(manifests(cache))
    t0 = time.time()
    st2 = rotoist_simple.run(g)
    run2_s = time.time() - t0
    pj2 = json.loads(str(g["plan_json"].value() or "{}"))
    at2 = (pj2.get("objects") or [{}])[0].get("auto_tune") or {}
    check("AP4 same-plan rerun skips the probe and uses cached auto choice",
          st2.startswith("done:") and at2.get("method") == "probe-cached" and not os.path.isdir(cache + "/work/auto_probe")
          and run2_s < max(3.0, run_s), "%.1fs vs %.1fs method=%s" % (run2_s, run_s, at2.get("method")))
    # Best quality: fresh cache -> broader probe (>=3 candidates)
    cache_b = POL + "/p3_probe_best"
    rb, gb = new_node(BUS, 0, 1, cache_b, "RotoistProbeBest")
    plb, selb, initb, secsb, nobjb = build_selection(gb, BUS, [(0.25, 0.3, 0.78, 0.72, "minibus", "vehicle")], quality="Best", combined=True, separate=False)
    check("AP5 Best plan has broader probe candidate set (>=3)", plb.get("quality_label") == "Best"
          and len(plb["objects"][0]["auto_tune"]["candidates"]) >= 3,
          "%s" % plb["objects"][0]["auto_tune"].get("candidate_notes"))
    t0 = time.time()
    stb = rotoist_simple.run(gb)
    pjb = json.loads(str(gb["plan_json"].value() or "{}"))
    atb = (pjb.get("objects") or [{}])[0].get("auto_tune") or {}
    check("AP6 Best run probes candidates and records chosen score",
          stb.startswith("done:") and atb.get("method") == "probe" and len(atb.get("results") or []) >= 3
          and (atb.get("result") or {}).get("score") is not None, "%.1fs chosen=%s results=%s" % (
              time.time() - t0, pjb["objects"][0].get("pipeline_label"), [(r.get("cand_index"), r.get("score")) for r in atb.get("results") or []]))


def test_refine_backend():
    # quick headless SelectionSession refine test (also covered in test_selector_backend; here with bus session cache)
    import rotoist_simple, rotoist_selector
    log("== P4. Selector refine points backend (add/subtract) ==")
    cache = POL + "/p4_refine"; fresh_dir(cache)
    os.makedirs(cache + "/analysis", exist_ok=True)
    # use bus PNG directly as reference image copy
    import shutil as _sh
    src = ROOT + "/cache/Rotoist/m1/text_test/bus_move/bus.000000.png"
    ref = cache + "/analysis/reference.png"
    _sh.copyfile(src, ref)
    s = rotoist_selector.SelectionSession(
        cache=cache, analysis_dir=cache + "/analysis", image_path=ref, models_dir=rotoist_simple._models_dir(),
        python_exe=rotoist_simple._python_exe(), helper_script=rotoist_simple._helper_script(),
        ref_frame=0, first=0, last=1, frame_count=2, ck_available=True, nuke_dir=rotoist_simple._nuke_dir(),
        log_path=cache + "/logs/analysis_stderr.log")
    try:
        s.start()
        oc = s.segment_point(0.45, 0.5)
        seeded = len(oc.get("prompt_points") or [])
        before_mask = oc["mask_file"]
        r1 = s.refine_object(oc["id"], 0.5, 0.9, False)
        r2 = s.refine_object(oc["id"], 0.48, 0.45, True)
        pts = r2.get("prompt_points") or []
        check("RF1 click object stores prompt seed; subtract + add refine in place (same id, points accumulated, new mask file)",
              seeded == 1 and r1["id"] == oc["id"] == r2["id"] and len(s.objects) == 1 and len(pts) == 3
              and pts[-2][2] == 0 and pts[-1][2] == 1 and r2["mask_file"] != before_mask and os.path.isfile(r2["mask_file"]),
              "seed=%d pts=%s mask=%s" % (seeded, [(round(p[0], 2), round(p[1], 2), p[2]) for p in pts], os.path.basename(r2["mask_file"])))
        check("RF2 refined mask metrics + friendly label fields present", (r2.get("metrics") or {}).get("area_frac", 0) > 0.01
              and "detected_label" in r2, "%s / %s" % (r2.get("label"), r2.get("detected_label")))
    finally:
        s.close()


def test_manual_chroma_keyer():
    import rotoist_simple
    log("== P5. Manual chroma keyer selector (Auto / CorridorKey key screen / Separate mattes) ==")
    cache = POL + "/p5_keyer"
    r, g = new_node(PLATE + "/plate.######.png", 0, 1, cache, "RotoistKeyer")
    k = g.knob("chroma_keyer")
    vals = [str(x) for x in k.values()] if k is not None else []
    check("CK1 chroma keyer selector on node (Auto / CorridorKey key screen / chroma hint / subject hint / Separate mattes; default Auto)",
          k is not None and vals == ["Auto (detect)", "CorridorKey (key screen)", "CorridorKey + chroma hint",
                                     "CorridorKey + subject hint", "Separate mattes"] and str(k.value()) == "Auto (detect)",
          "values=%s current=%s" % (vals, k.value() if k is not None else None))
    try:
        old = nuke.nodes.Group(name="OldKeyerProbe")
        rotoist_simple._ensure_runtime_knobs(old)
        ok_old = old.knob("chroma_keyer") is not None and [str(x) for x in old.knob("chroma_keyer").values()] == vals
        nuke.delete(old)
    except Exception:
        ok_old = False
    check("CK2 old saved node gains chroma keyer selector via _ensure_runtime_knobs", ok_old)
    k.setValue("CorridorKey (key screen)")
    rotoist_simple.knob_changed(g, g.knob("chroma_keyer"))
    sel = json.loads(str(g["selection_json"].value() or "{}"))
    pj = json.loads(str(g["plan_json"].value() or "{}"))
    o = (pj.get("objects") or [{}])[0]
    pl = o.get("pipeline") or {}
    sel_file = cache + "/analysis/selection/selection.json"
    plan_file = cache + "/analysis/plan.json"
    check("CK3 selector = CorridorKey (key screen) builds keying selection/plan automatically (Combined only, CorridorKey no-hint, files written)",
          (sel.get("green_screen") or {}).get("enabled") is True and (sel.get("green_screen") or {}).get("key") == "auto"
          and (sel.get("outputs") or {}) == {"combined": True, "separate": False} and not sel.get("objects")
          and int(sel.get("reference_frame", -1)) == 0
          and pl.get("prompt") == "none" and pl.get("refiner") == "corridorkey"
          and "green-screen key (blue/green)" in str(g["selection_summary"].value())
          and os.path.isfile(sel_file) and os.path.isfile(plan_file),
          "ref=%s gs=%s outputs=%s pipeline=%s/%s summary=%s files=%s/%s" % (sel.get("reference_frame"), sel.get("green_screen"), sel.get("outputs"), pl.get("prompt"), pl.get("refiner"), g["selection_summary"].value(), os.path.isfile(sel_file), os.path.isfile(plan_file)))
    # one-click Run: selector on CorridorKey, no saved selection -> run builds the keying selection and keys directly
    rotoist_simple._set_json_knob(g, "selection_json", None)
    rotoist_simple._set_json_knob(g, "plan_json", None)
    t0 = time.time()
    st = rotoist_simple.run(g)
    el = time.time() - t0
    sel2 = json.loads(str(g["selection_json"].value() or "{}"))
    files = sorted(os.path.basename(p) for p in glob.glob(cache + "/out/keying/no_hint_standard/no_hint_standard.*.exr"))
    manif = manifests(cache)
    ck_nohint = any(str((m.get("refiner") or {}).get("mode")) == "corridorkey"
                    and str((m.get("prompt") or {}).get("type")) == "none" for m in manif)
    check("CK4 Run with selector = CorridorKey keys directly without Selector (auto keying selection, CorridorKey no-hint, variant EXRs)",
          str(st).startswith("done:") and g["ready"].value() == 1 and files == ["no_hint_standard.0000.exr", "no_hint_standard.0001.exr"] and el < 90
          and (sel2.get("green_screen") or {}).get("enabled") is True and ck_nohint,
          "%.1fs | %s | files=%s | ck_nohint=%s | key=%s" % (el, str(st)[:80], files, ck_nohint, (sel2.get("green_screen") or {}).get("key")))
    k.setValue("Separate mattes")
    rotoist_simple.knob_changed(g, g.knob("chroma_keyer"))
    sel3 = json.loads(str(g["selection_json"].value() or "{}"))
    st_obj = rotoist_simple.run(g) if not nuke.GUI else "n/a"
    check("CK5 selector = Separate mattes clears the keying selection and Run does not auto-key",
          not sel3 and "no objects selected" in str(g["selection_summary"].value())
          and (nuke.GUI or (str(st_obj).startswith("error:") and "no selection" in str(st_obj))),
          "selection=%s summary=%s run=%s" % (bool(sel3), g["selection_summary"].value(), str(st_obj)[:50]))
    k.setValue("Auto (detect)")
    rotoist_simple.knob_changed(g, g.knob("chroma_keyer"))
    check("CK6 selector = Auto (detect) does not auto-create a selection (waits for Select objects / detection question)",
          not json.loads(str(g["selection_json"].value() or "{}")) and "Auto (detect)" in str(g["status"].value()),
          "status=%s" % g["status"].value())
    nuke.delete(g)
    nuke.delete(r)


def _make_seq_png(dirpath, frames_screen, n=6, w=640, h=360):
    """Synthetic PNG sequence: green screen + orange subject on frames_screen, warm wall + subject elsewhere."""
    fresh_dir(dirpath)
    code = (
        "import sys, os\n"
        "from PIL import Image, ImageDraw\n"
        "d=sys.argv[1]; screens=set(int(x) for x in sys.argv[2].split(',') if x!=''); n=int(sys.argv[3]); w=int(sys.argv[4]); h=int(sys.argv[5])\n"
        "for f in range(n):\n"
        "    im=Image.new('RGB',(w,h),(20,190,45) if f in screens else (128,122,116))\n"
        "    dr=ImageDraw.Draw(im)\n"
        "    dr.rectangle([0,h-60,w,h], fill=(112,104,96))\n"
        "    dr.ellipse([int(w*0.3), int(h*0.25), int(w*0.62), int(h*0.95)], fill=(190,110,70), outline=(70,45,30), width=3)\n"
        "    im.save(os.path.join(d, 'f.%04d.png' % f))\n")
    subprocess.run([PY, "-X", "utf8", "-c", code, dirpath.replace("\\", "/"),
                    ",".join(str(x) for x in frames_screen), str(n), str(w), str(h)], check=True, timeout=60)


def _make_pale_seq_png(dirpath, first_screen, last_screen, n=14, w=640, h=360):
    """Synthetic pale-blue backdrop sliver growing from the top edge and shrinking back; a grey-blue
    knit-hat-like object touches the top edge on every frame (must never be detected as chroma)."""
    os.makedirs(dirpath, exist_ok=True)
    code = (
        "import sys, os\n"
        "from PIL import Image, ImageDraw\n"
        "d=sys.argv[1]; a=int(sys.argv[2]); b=int(sys.argv[3]); n=int(sys.argv[4]); w=int(sys.argv[5]); h=int(sys.argv[6])\n"
        "for f in range(n):\n"
        "    im=Image.new('RGB',(w,h),(128,122,116))\n"
        "    dr=ImageDraw.Draw(im)\n"
        "    dr.rectangle([0,h-60,w,h], fill=(112,104,96))\n"
        "    dr.ellipse([int(w*0.28), int(h*0.25), int(w*0.60), int(h*0.95)], fill=(160,105,70), outline=(70,45,30), width=3)\n"
        "    dr.rectangle([int(w*0.34), 0, int(w*0.58), int(h*0.12)], fill=(107,112,120))\n"
        "    if a <= f <= b:\n"
        "        k = min(f - a, b - f)\n"
        "        u = min(1.0, k / 2.0)\n"
        "        pw = max(10, int(w * (0.016 + 0.10 * u)))\n"
        "        ph = max(50, int(h * (0.14 + 0.30 * u)))\n"
        "        x0 = int(w * 0.70)\n"
        "        dr.rectangle([x0, 0, x0 + pw, ph], fill=(148,176,196))\n"
        "    im.save(os.path.join(d, 'f.%04d.png' % f))\n"
    )
    subprocess.run([PY, "-X", "utf8", "-c", code, dirpath.replace("\\", "/"),
                    str(first_screen), str(last_screen), str(n), str(w), str(h)], check=True, timeout=60)


def _keying_range_file(cache):
    try:
        return json.load(open(cache + "/analysis/keying_range.json", encoding="utf-8"))
    except Exception:
        return {}


def test_keying_hints_and_range():
    import rotoist_simple
    log("== P6. CorridorKey + automated hints (chroma / subject) + automatic keying range ==")
    # ---- CK7: chroma hint on a 6-frame sequence with the screen only on frames 2-3 (auto keying range 2..3)
    seq6 = POL + "/p6_seq6"
    _make_seq_png(seq6, [2, 3], n=6)
    cache = POL + "/p6_chroma_hint"
    fresh_dir(cache)
    r = make_read(seq6 + "/f.####.png", 0, 5)
    g = rotoist_simple.create(connect_selected=False)
    g.setName("RotoistChromaHint", uncollide=True)
    g.setInput(0, r)
    rotoist_simple.range_from_input(g)
    g["cache_dir"].setValue(cache)
    g["quality"].setValue("Rough")
    vals = [str(x) for x in g.knob("chroma_keyer").values()]
    check("CK7a node selector offers 5 choices incl. chroma hint / subject hint",
          vals == ["Auto (detect)", "CorridorKey (key screen)", "CorridorKey + chroma hint",
                   "CorridorKey + subject hint", "Separate mattes"], "values=%s" % vals)
    g["chroma_keyer"].setValue("CorridorKey + chroma hint")
    rotoist_simple.knob_changed(g, g.knob("chroma_keyer"))
    sel = json.loads(str(g["selection_json"].value() or "{}"))
    pj = json.loads(str(g["plan_json"].value() or "{}"))
    o = (pj.get("objects") or [{}])[0]
    pl = o.get("pipeline") or {}
    check("CK7b chroma keyer = CorridorKey + chroma hint -> plan CorridorKey (auto chroma hint), prompt autohint, hint_quality 0.6, Combined only",
          (sel.get("green_screen") or {}).get("hint") == "chroma" and pl.get("hint") == "chroma" and pl.get("prompt") == "autohint"
          and pl.get("refiner") == "corridorkey" and abs(float(pl.get("hint_quality", 0.0)) - 0.60) < 1e-6
          and o.get("pipeline_label") == "CorridorKey (auto chroma hint)"
          and (pj.get("outputs") or {}) == {"combined": True, "separate": False},
          "gs=%s pipeline=%s/%s label=%s" % (sel.get("green_screen"), pl.get("prompt"), pl.get("refiner"), o.get("pipeline_label")))
    t0 = time.time()
    st = rotoist_simple.run(g)
    el = time.time() - t0
    files = sorted(os.path.basename(p) for p in glob.glob(cache + "/out/keying/chroma_hint_rough/chroma_hint_rough.*.exr"))
    kr = _keying_range_file(cache)
    pj2 = json.loads(str(g["plan_json"].value() or "{}"))
    manif = manifests(cache)
    ckm = [m for m in manif if (m.get("refiner") or {}).get("mode") == "corridorkey"]
    ck0 = ((ckm[0].get("corridorkey") or {}) if ckm else {})
    hint_dirs = glob.glob(cache + "/work/engine_cache/jobs/*/ck/hint")
    hint_files = glob.glob(hint_dirs[0] + "/hint.*.exr") if hint_dirs else []
    check("CK7c Run auto-detects keying range 2..3 of 0..5, stages auto-chroma hint frames (2), keys only those frames with CorridorKey",
          str(st).startswith("done:") and files == ["chroma_hint_rough.0002.exr", "chroma_hint_rough.0003.exr"]
          and int(kr.get("first", -1)) == 2 and int(kr.get("last", -1)) == 3
          and int(kr.get("node_first", -1)) == 0 and int(kr.get("node_last", -1)) == 5
          and int((pj2.get("keying_range") or {}).get("first", -1)) == 2 and int((pj2.get("keying_range") or {}).get("last", -1)) == 3
          and len(ckm) == 1 and ckm[0].get("frames") == [2, 3] and ck0.get("hint_from") == "auto-chroma"
          and ck0.get("hint_frames") is True and len(hint_files) == 2
          and ("keying range 2\u20133 (2 of 6 frames)" in str(st)),
          "%.1fs | %s | files=%s | kr=%s..%s | hint_from=%s hint_files=%d" % (el, str(st)[:120], files, kr.get("first"), kr.get("last"), ck0.get("hint_from"), len(hint_files)))
    # keying-range readers + preview must use the keyed span 2-3, not the node range 0-5
    def _reader_info(node, label=None):
        grp = nuke.root().node("Read_%s_Mattes" % node.name())
        rd = grp.node("Read_matte") if grp is not None else None
        return grp, rd
    rdg, rdm = _reader_info(g)
    pvr = rotoist_simple._inner(g, "Read_preview")
    check("CK7e automatic keying-range readers: auto reader + node preview use keyed span 2-3 (not black 0-5 range)",
          rdg is not None and rdm is not None
          and int(rdm["first"].value()) == 2 and int(rdm["last"].value()) == 3
          and int(rdm["origfirst"].value()) == 2 and int(rdm["origlast"].value()) == 3
          and str(rdm["frame"].value()) == "2" and str(rdm["frame_mode"].value()) == "start at"
          and "frames 2-3" in str(rdg["label"].value())
          and "key_chroma_hint_rough" in nuke.layers(rdg)
          and pvr is not None and int(pvr["first"].value()) == 2 and int(pvr["last"].value()) == 3,
          "reader=%s preview=%s/%s label=%s" % (
              (rdm["first"].value(), rdm["last"].value(), rdm["frame"].value()) if rdm is not None else None,
              pvr["first"].value() if pvr is not None else None,
              pvr["last"].value() if pvr is not None else None,
              str(rdg["label"].value()) if rdg is not None else None))
    if rdg is not None:
        nuke.delete(rdg)
    readers_cr = rotoist_simple.make_reads(g)
    rdg2, rdm2 = _reader_info(g)
    st_cr = str(g["status"].value())
    check("CK7f Create Reads on keyed cache creates reader with updated frame range 2-3 and no missing mattes",
          len(readers_cr) == 1 and rdg2 is not None and rdm2 is not None
          and int(rdm2["first"].value()) == 2 and int(rdm2["last"].value()) == 3
          and str(rdm2["frame"].value()) == "2"
          and st_cr.startswith("Create Reads: created 1") and "missing" not in st_cr,
          "readers=%d status=%s" % (len(readers_cr), st_cr))
    # rerun same plan: keying range reused (no re-probe / re-scan), outputs intact
    t0 = time.time()
    st2 = rotoist_simple.run(g)
    el2 = time.time() - t0
    kr2 = _keying_range_file(cache)
    check("CK7d same-plan rerun reuses the detected keying range 2..3 and completes quickly",
          str(st2).startswith("done:") and el2 < 15.0 and int(kr2.get("first", -1)) == 2 and int(kr2.get("last", -1)) == 3
          and sorted(os.path.basename(p) for p in glob.glob(cache + "/out/keying/chroma_hint_rough/chroma_hint_rough.*.exr")) == ["chroma_hint_rough.0002.exr", "chroma_hint_rough.0003.exr"],
          "%.1fs | %s" % (el2, str(st2)[:110]))
    # genuinely missing frame inside the keyed span must still be reported as missing
    try:
        os.remove(cache + "/out/keying/chroma_hint_rough/chroma_hint_rough.0003.exr")
    except Exception:
        pass
    valid7, miss7, _heal7 = rotoist_simple._items_from_disk(g, cache)
    readers7g = rotoist_simple.make_reads(g, quiet=True)
    check("CK7g missing frame inside keyed span is still detected (missing current variant, no reader)",
          valid7 == [] and len(miss7) == 1 and "chroma hint" in miss7[0] and readers7g == [],
          "valid=%s missing=%s readers=%s" % ([x.get("label") for x in valid7], miss7, len(readers7g)))
    nuke.delete(g); nuke.delete(r)

    # ---- CK8: 14-frame sequence (coarse probe > 12 frames): screen on frames 4..7 -> probe window 3..9, exact span 4..7
    seq14 = POL + "/p6_seq14"
    _make_seq_png(seq14, [4, 5, 6, 7], n=14)
    cache = POL + "/p6_range14"
    fresh_dir(cache)
    r = make_read(seq14 + "/f.####.png", 0, 13)
    g = rotoist_simple.create(connect_selected=False)
    g.setName("RotoistRange14", uncollide=True)
    g.setInput(0, r)
    rotoist_simple.range_from_input(g)
    g["cache_dir"].setValue(cache)
    g["quality"].setValue("Rough")
    g["chroma_keyer"].setValue("CorridorKey + chroma hint")
    rotoist_simple.knob_changed(g, g.knob("chroma_keyer"))
    t0 = time.time()
    st = rotoist_simple.run(g)
    el = time.time() - t0
    kr = _keying_range_file(cache)
    plates = sorted(os.path.basename(p) for p in glob.glob(cache + "/plate/plate.*.exr"))
    files = sorted(os.path.basename(p) for p in glob.glob(cache + "/out/keying/chroma_hint_rough/chroma_hint_rough.*.exr"))
    psa = {}
    try: psa = json.load(open(cache + "/analysis/range_probe/probe_samples.json", encoding="utf-8"))
    except Exception: pass
    exps = [4, 5, 6, 7]
    files_ok = files == ["chroma_hint_rough.%04d.exr" % f for f in exps]
    plate_ok = plates == ["plate.%06d.exr" % f for f in range(3, 9)]
    check("CK8 14-frame sequence: coarse probe (9 samples) narrows plate cache to 3..8 (6 frames), exact scan narrows keying to 4..7 (4 of 14 frames)",
          str(st).startswith("done:") and plate_ok and files_ok
          and int(kr.get("plate_first", -1)) == 3 and int(kr.get("plate_last", -1)) == 8
          and int(kr.get("first", -1)) == 4 and int(kr.get("last", -1)) == 7
          and len(psa.get("samples") or []) == 9
          and ("keying range 4\u20137 (4 of 14 frames)" in str(st)),
          "%.1fs | %s | plates=%s | files=%s | kr=%s..%s" % (el, str(st)[:120], plates[:2] + ["..."] + plates[-1:] if plates else [], files, kr.get("first"), kr.get("last")))
    rdg8, rdm8 = _reader_info(g)
    readers8 = rotoist_simple.make_reads(g)
    st8 = str(g["status"].value())
    pvr8 = rotoist_simple._inner(g, "Read_preview")
    check("CK8b keyed range 4-7 (of 0-13): auto/manual Create Reads + preview use updated range 4-7, no missing; reader visible-ready",
          rdg8 is not None and rdm8 is not None and len(readers8) == 1
          and int(rdm8["first"].value()) == 4 and int(rdm8["last"].value()) == 7
          and int(rdm8["origfirst"].value()) == 4 and int(rdm8["origlast"].value()) == 7
          and "frames 4-7" in str(rdg8["label"].value())
          and "key_chroma_hint_rough" in nuke.layers(rdg8)
          and pvr8 is not None and int(pvr8["first"].value()) == 4 and int(pvr8["last"].value()) == 7
          and st8.startswith("Create Reads: created 0, updated 1 reader") and "missing" not in st8,
          "reader=%s preview=%s/%s status=%s" % (
              (rdm8["first"].value(), rdm8["last"].value()) if rdm8 is not None else None,
              pvr8["first"].value() if pvr8 is not None else None,
              pvr8["last"].value() if pvr8 is not None else None, st8))
    nuke.delete(g); nuke.delete(r)

    # ---- CK9: subject hint auto-detection: Rough = SAM mask -> CorridorKey (0.75), Standard = ViTMatte -> CorridorKey (0.90)
    cache = POL + "/p6_subject_hint"
    fresh_dir(cache)
    r = make_read(PLATE + "/plate.######.png", 0, 1)
    g = rotoist_simple.create(connect_selected=False)
    g.setName("RotoistSubjHint", uncollide=True)
    g.setInput(0, r)
    rotoist_simple.range_from_input(g)
    g["cache_dir"].setValue(cache)
    g["quality"].setValue("Standard")
    g["chroma_keyer"].setValue("CorridorKey + subject hint")
    rotoist_simple.knob_changed(g, g.knob("chroma_keyer"))
    sel = json.loads(str(g["selection_json"].value() or "{}"))
    pj = json.loads(str(g["plan_json"].value() or "{}"))
    o = (pj.get("objects") or [{}])[0]; pl = o.get("pipeline") or {}
    g["quality"].setValue("Rough")
    rotoist_simple.knob_changed(g, g.knob("quality"))
    pjr = json.loads(str(g["plan_json"].value() or "{}"))
    plr = ((pjr.get("objects") or [{}])[0].get("pipeline") or {})
    g["quality"].setValue("Standard")
    rotoist_simple.knob_changed(g, g.knob("quality"))
    check("CK9a subject hint plans as pure CorridorKey keying (per-frame foreground hint + CorridorKey hint_quality 0.60, carry_hint off, no ViTMatte object matte) for Standard and Rough (Combined only)",
          (sel.get("green_screen") or {}).get("hint") == "subject" and pl.get("hint") == "subject" and pl.get("prompt") == "fg_hint"
          and pl.get("refiner") == "corridorkey" and abs(float(pl.get("hint_quality", 0.0)) - 0.60) < 1e-6
          and pl.get("carry_hint") is False and not pl.get("hair") and not pl.get("guide")
          and o.get("pipeline_label") == "CorridorKey (auto subject hint)"
          and plr.get("refiner") == "corridorkey" and plr.get("prompt") == "fg_hint" and abs(float(plr.get("hint_quality", 0.0)) - 0.60) < 1e-6
          and plr.get("carry_hint") is False,
          "std=%s/%s/%.2f carry=%s | rough=%s/%s/%.2f carry=%s" % (pl.get("prompt"), pl.get("refiner"), float(pl.get("hint_quality", 0)), pl.get("carry_hint"), plr.get("prompt"), plr.get("refiner"), float(plr.get("hint_quality", 0)), plr.get("carry_hint")))
    t0 = time.time()
    st = rotoist_simple.run(g)
    el = time.time() - t0
    sel2 = json.loads(str(g["selection_json"].value() or "{}"))
    ho = sel2.get("hint_object") or {}
    hmask = cache + "/" + str(ho.get("mask_rel") or "analysis/selection/hint_subject.png")
    pj2 = json.loads(str(g["plan_json"].value() or "{}"))
    pl2 = ((pj2.get("objects") or [{}])[0].get("pipeline") or {})
    files = sorted(os.path.basename(p) for p in glob.glob(cache + "/out/keying/subject_hint_standard/subject_hint_standard.*.exr"))
    manif = manifests(cache)
    vck = [m for m in manif if (m.get("refiner") or {}).get("mode") == "corridorkey"]
    ck0 = ((vck[0].get("corridorkey") or {}) if vck else {})
    vlogs = sorted(glob.glob(cache + "/work/engine_cache/jobs/*/log.txt"))
    vlog = open(vlogs[0], encoding="utf-8", errors="replace").read() if vlogs else ""
    check("CK9b Standard run builds rough full-foreground preview hint, saves hint_subject.png, runs CorridorKey keying with per-frame foreground hint frames (no SAM tracking / ViTMatte) and writes combined EXRs",
          str(st).startswith("done:") and os.path.isfile(hmask) and ho.get("label") == "foreground"
          and ho.get("source") == "foreground_hint" and ho.get("category") == "foreground"
          and str((sel2.get("green_screen") or {}).get("key") or "") in ("green", "blue")
          and pl2.get("refiner") == "corridorkey" and pl2.get("prompt") == "fg_hint"
          and str((pj2.get("objects") or [{}])[0].get("mask_rel")) == "analysis/selection/hint_subject.png"
          and files == ["subject_hint_standard.0000.exr", "subject_hint_standard.0001.exr"] and len(vck) == 1
          and ck0.get("hint_from") == "foreground" and ck0.get("hint_frames") is True
          and ck0.get("carry_hint") is False
          and int(ho.get("protection_version", 0)) >= 2
          and abs(float(ck0.get("hint_quality", 0.0)) - 0.60) < 1e-6
          and "foreground hint frame" in vlog
          and "prompt: fg_hint" in vlog
          and "CorridorKey hint (ViTMatte)" not in vlog
          and ho.get("confirmed") is True and int(ho.get("frame", -1)) == int(sel2.get("reference_frame", -2))
          and ("keying range" not in str(st)),   # all frames detected -> no skipped frames note
          "%.1fs | %s | hint=%s (%s) | files=%s | hint_from=%s | fg_hint=%s | seed=%s/%s" % (
              el, str(st)[:100], ho.get("label"), ho.get("category"), files, ck0.get("hint_from"),
              "foreground hint frame" in vlog, ho.get("frame"), ho.get("confirmed")))
    # seed lock: changing the Viewer frame must NOT silently re-detect a new subject hint on rerun
    mask_before = open(hmask, "rb").read() if os.path.isfile(hmask) else b""
    log_path = cache + "/logs/rotoist_simple.log"
    log_before = open(log_path, encoding="utf-8", errors="replace").read() if os.path.isfile(log_path) else ""
    try:
        nuke.frame(1)
    except Exception:
        pass
    st3 = rotoist_simple.run(g)
    sel3 = json.loads(str(g["selection_json"].value() or "{}"))
    ho3 = sel3.get("hint_object") or {}
    log_after = open(log_path, encoding="utf-8", errors="replace").read() if os.path.isfile(log_path) else ""
    new_log = log_after[len(log_before):] if log_after.startswith(log_before) else log_after
    mask_after = open(hmask, "rb").read() if os.path.isfile(hmask) else b""
    check("CK9c confirmed hint seed is locked to its frame on rerun (Viewer frame change does not re-detect or replace hint_subject.png)",
          str(st3).startswith("done:") and bool(mask_before) and mask_after == mask_before
          and int(ho3.get("frame", -1)) == int(ho.get("frame", -2)) and ho3.get("confirmed") is True
          and "building full-foreground hint" not in new_log and "auto subject hint:" not in new_log,
          "seed=%s->%s confirmed=%s mask_same=%s log_new=%r" % (
              ho.get("frame"), ho3.get("frame"), ho3.get("confirmed"), mask_after == mask_before, new_log[-120:]))
    nuke.delete(g); nuke.delete(r)


def test_hint_cancel_resume():
    import rotoist_simple, rotoist_plan
    log("== P9. ViTMatte hint staging (object pipeline): cooperative cancel, resumable hint staging, capped tiles/coarse hair context ==")
    seq = POL + "/p9_cancel_seq"
    fresh_dir(seq)
    src_png = PLATE + "/plate.000000.png"
    for i in range(4):
        shutil.copyfile(src_png, seq + "/f.%04d.png" % i)
    cache = POL + "/p9_cancel_cache"
    fresh_dir(cache)
    os.makedirs(cache + "/analysis/selection", exist_ok=True)
    mask_path = cache + "/analysis/selection/obj01_character.png"
    subprocess.run([PY, "-c",
                    "import sys; from PIL import Image, ImageDraw; "
                    "im=Image.new('L',(2048,1080),0); ImageDraw.Draw(im).ellipse((100,50,1900,1030),fill=255); "
                    "im.save(sys.argv[1])", mask_path], check=True, timeout=60)
    r = make_read(seq + "/f.####.png", 0, 3)
    g = rotoist_simple.create(connect_selected=False)
    g.setName("RotoistHintCancel", uncollide=True)
    g.setInput(0, r)
    rotoist_simple.range_from_input(g)
    g["cache_dir"].setValue(cache)
    g["quality"].setValue("Standard")
    sel = {"version": 1, "reference_frame": 0, "green_screen": {"enabled": False, "key": None},
           "outputs": {"combined": True, "separate": False},
           "objects": [{"id": 1, "label": "character", "category": "character", "detected_category": "character",
                        "detected_label": "person", "confidence": 0.9, "source": "manual",
                        "metrics": {"area_frac": 0.5, "complexity": 4.5, "border_touch": 0.0, "size": [2048, 1080]},
                        "mask_rel": "analysis/selection/obj01_character.png"}]}
    rotoist_simple._set_json_knob(g, "selection_json", sel)
    orig_cfg = rotoist_simple._configure_engine
    orig_poll = rotoist_simple._poll_engine
    orig_at = rotoist_plan._auto_tune_config

    def cfg_no_track(*a, **kw):
        eng = orig_cfg(*a, **kw)
        rotoist_simple._set_eng(eng, "Track", False)   # keep the same object mask on all 4 test frames
        return eng

    state = {"cancel_t0": None, "hints_at_cancel": 0, "saw_hint_status": False}

    def poll_hook(node, job):
        orig_poll(node, job)
        if job.get("cancelled"):
            return
        try:
            st = str(rotoist_simple._inner(node, "Engine").knob("Status").value() or "")
        except Exception:
            st = ""
        if "CorridorKey hint (ViTMatte)" in st:
            state["saw_hint_status"] = True
        if state["cancel_t0"] is None:
            hints = glob.glob(cache + "/work/engine_cache/jobs/*/ck/hint/hint.*.exr")
            if hints:
                state["hints_at_cancel"] = len(hints)
                state["cancel_t0"] = time.time()
                rotoist_simple.cancel(node)

    try:
        rotoist_simple._configure_engine = cfg_no_track
        rotoist_simple._poll_engine = poll_hook
        rotoist_plan._auto_tune_config = lambda *a, **kw: {"method": "heuristic", "enabled": False, "candidates": []}
        t0 = time.time()
        st1 = rotoist_simple.run(g)
        el1 = time.time() - t0
    finally:
        rotoist_simple._poll_engine = orig_poll
    cancel_el = (time.time() - state["cancel_t0"]) if state["cancel_t0"] else 99.0
    hint_files1 = glob.glob(cache + "/work/engine_cache/jobs/*/ck/hint/hint.*.exr")
    hint_dir = os.path.dirname(hint_files1[0]) if hint_files1 else ""
    done1 = bool(hint_dir and os.path.exists(hint_dir + "/.done"))
    out1 = glob.glob(cache + "/out/combined/*.exr") + glob.glob(cache + "/out/objects/*/*.exr")
    snap1 = json.loads(str(g["progress_json"].value() or "{}")) if g.knob("progress_json") else {}
    check("HC1 Cancel during ViTMatte hint stage stops promptly (engine acknowledged; partial hint kept, no .done, no CK/outputs)",
          str(st1).startswith("cancelled") and g["job_running"].value() == 0 and snap1.get("state") == "cancelled"
          and state["saw_hint_status"] and state["cancel_t0"] is not None
          and 1 <= len(hint_files1) < 4 and not done1 and not out1 and cancel_el < 12.0,
          "%.1fs total, %.2fs after cancel | %s | hints=%d done=%s out=%d status=%s" % (
              el1, cancel_el, str(st1)[:80], len(hint_files1), done1, len(out1), snap1.get("state")))
    log_paths = sorted(glob.glob(cache + "/work/engine_cache/jobs/*/log.txt"))
    log1 = open(log_paths[0], encoding="utf-8", errors="replace").read() if log_paths else ""
    h0_path = hint_dir + "/hint.000000.exr" if hint_dir else ""
    h0_bytes = open(h0_path, "rb").read() if h0_path and os.path.isfile(h0_path) else b""
    h0_mtime = os.path.getmtime(h0_path) if h0_path and os.path.isfile(h0_path) else 0.0
    # resume the same plan: completed hint frame(s) must be reused, remaining hints + CorridorKey finish normally
    try:
        t0 = time.time()
        st2 = rotoist_simple.run(g)
        el2 = time.time() - t0
    finally:
        rotoist_simple._configure_engine = orig_cfg
        rotoist_plan._auto_tune_config = orig_at
    log2 = open(log_paths[0], encoding="utf-8", errors="replace").read() if log_paths else ""
    hint_files2 = sorted(hint_dir + "/hint.%06d.exr" % i for i in range(4)) if hint_dir else []
    h0_same = bool(h0_path and os.path.isfile(h0_path) and open(h0_path, "rb").read() == h0_bytes
                   and abs(os.path.getmtime(h0_path) - h0_mtime) < 0.01)
    out2 = sorted(os.path.basename(p) for p in glob.glob(cache + "/out/combined/combined.*.exr"))
    check("HC2 Rerun after cancel resumes staged hint frames (reused, byte-identical) and completes CorridorKey outputs",
          str(st2).startswith("done:") and g["ready"].value() == 1
          and len(hint_files1) >= 1 and all(os.path.isfile(p) for p in hint_files2)
          and ("%d reused" % len(hint_files1)) in log2 and h0_same and len(out2) == 4,
          "%.1fs | %s | reused=%d | h0_same=%s | out=%s" % (el2, str(st2)[:90], len(hint_files1), h0_same, out2))
    # tile cap + coarse context: old hair pass was 5x full grid (45 tiles for this 2K mask); new is <= 15
    import re
    tile_counts = [int(x) for x in re.findall(r"CorridorKey hint \(ViTMatte\): frame \d+ done in [0-9.]+ s \((\d+) tiles?\)", log2)]
    check("HC3 Hint tiling capped + coarse single-window context pass (<= 15 ViTMatte tiles/frame on this mask, not 45)",
          bool(tile_counts) and max(tile_counts) <= 15 and ("job cancelled" in log2) and ("job ERROR" not in log2),
          "tiles=%s | log_cancelled=%s" % (tile_counts, "job cancelled" in log2))
    nuke.delete(g); nuke.delete(r)


def test_variant_preservation_and_aov():
    import rotoist_simple, rotoist_plan
    log("== P8. Keying variants preserved (hint+quality) + AOV bundle layers ==")
    seq = POL + "/p8_var_seq"
    _make_seq_png(seq, [2, 3], n=6)
    cache = POL + "/p8_variants"
    fresh_dir(cache)
    r = make_read(seq + "/f.####.png", 0, 5)
    g = rotoist_simple.create(connect_selected=False)
    g.setName("RotoistVariants", uncollide=True)
    g.setInput(0, r)
    rotoist_simple.range_from_input(g)
    g["cache_dir"].setValue(cache)
    g["quality"].setValue("Rough")
    g["chroma_keyer"].setValue("CorridorKey + chroma hint")
    rotoist_simple.knob_changed(g, g.knob("chroma_keyer"))
    st1 = rotoist_simple.run(g)
    rough_dir = cache + "/out/keying/chroma_hint_rough"
    rough_files = sorted(os.path.basename(p) for p in glob.glob(rough_dir + "/*.exr"))
    def _hashes(paths):
        import hashlib
        out = {}
        for p in paths:
            with open(p, "rb") as f:
                out[os.path.basename(p)] = hashlib.sha1(f.read()).hexdigest()
        return out
    rough_hashes = _hashes([rough_dir + "/" + f for f in rough_files])
    # same hint, different quality -> separate variant; rough files stay untouched
    g["quality"].setValue("Standard")
    rotoist_simple.knob_changed(g, g.knob("quality"))
    st2 = rotoist_simple.run(g)
    std_dir = cache + "/out/keying/chroma_hint_standard"
    std_files = sorted(os.path.basename(p) for p in glob.glob(std_dir + "/*.exr"))
    rough_hashes_after = _hashes([rough_dir + "/" + f for f in rough_files])
    check("CK11a different keying quality writes a separate variant; earlier chroma_hint_rough matte preserved byte-identical",
          str(st1).startswith("done:") and str(st2).startswith("done:")
          and rough_files == ["chroma_hint_rough.0002.exr", "chroma_hint_rough.0003.exr"]
          and std_files == ["chroma_hint_standard.0002.exr", "chroma_hint_standard.0003.exr"]
          and rough_hashes == rough_hashes_after,
          "rough=%s std=%s same=%s" % (rough_files, std_files, rough_hashes == rough_hashes_after))
    # AOV bundle carries both variants as layers; reader exposes both
    man_path = cache + "/work/aov/layers.json"
    try:
        man = json.load(open(man_path, encoding="utf-8"))
    except Exception:
        man = {}
    layers_meta = [e.get("layer") for e in (man.get("layers") or [])]
    grp = nuke.root().node("Read_RotoistVariants_Mattes")
    rdm = grp.node("Read_matte") if grp is not None else None
    r_layers = nuke.layers(grp) if grp is not None else []
    check("CK11b AOV bundle + reader carry both keying variants as layers (old matte layer survives)",
          "key_chroma_hint_rough" in layers_meta and "key_chroma_hint_standard" in layers_meta
          and grp is not None and rdm is not None
          and "key_chroma_hint_rough" in r_layers and "key_chroma_hint_standard" in r_layers
          and "work/aov/mattes" in str(rdm["file"].value()).replace("\\", "/")
          and int(rdm["first"].value()) == 2 and int(rdm["last"].value()) == 3,
          "meta=%s reader_layers=%s" % (layers_meta, r_layers))
    # rerun rough variant: rough replaced, standard untouched
    g["quality"].setValue("Rough")
    rotoist_simple.knob_changed(g, g.knob("quality"))
    std_hashes = _hashes([std_dir + "/" + f for f in std_files])
    st3 = rotoist_simple.run(g)
    std_hashes_after = _hashes([std_dir + "/" + f for f in std_files])
    check("CK11c rerun same hint+quality (Rough) refreshes only that variant; chroma_hint_standard preserved byte-identical",
          str(st3).startswith("done:") and std_hashes == std_hashes_after
          and sorted(os.path.basename(p) for p in glob.glob(rough_dir + "/*.exr")) == rough_files,
          "std_same=%s rough=%s" % (std_hashes == std_hashes_after, sorted(os.path.basename(p) for p in glob.glob(rough_dir + "/*.exr"))))
    # plan variants for all hint modes are distinct
    vids = []
    for h in ("none", "chroma", "subject"):
        selp = {"outputs": {"combined": True, "separate": False}, "green_screen": {"enabled": True, "key": "blue", "hint": h}, "objects": []}
        pv = rotoist_plan.plan(selp, "hero", True, 2)
        vids.append(pv.get("keying_variant"))
    check("CK11d hint modes + quality map to distinct variant ids/layers (no_hint_best, chroma_hint_best, subject_hint_best)",
          vids == ["no_hint_best", "chroma_hint_best", "subject_hint_best"], str(vids))
    nuke.delete(g); nuke.delete(r)


def test_pale_backdrop_range():
    import rotoist_simple
    log("== P7. Pale-blue backdrop: small edge slivers drive the automatic keying range (no hardcoded frames) ==")
    seq = POL + "/p7_pale_seq"
    _make_pale_seq_png(seq, 2, 11, n=14, w=640, h=360)
    cache = POL + "/p7_pale_range"
    fresh_dir(cache)
    r = make_read(seq + "/f.####.png", 0, 13)
    g = rotoist_simple.create(connect_selected=False)
    g.setName("RotoistPaleRange", uncollide=True)
    g.setInput(0, r)
    rotoist_simple.range_from_input(g)
    g["cache_dir"].setValue(cache)
    g["quality"].setValue("Rough")
    g["chroma_keyer"].setValue("CorridorKey + chroma hint")
    rotoist_simple.knob_changed(g, g.knob("chroma_keyer"))
    t0 = time.time()
    st = rotoist_simple.run(g)
    el = time.time() - t0
    kr = _keying_range_file(cache)
    files = sorted(os.path.basename(p) for p in glob.glob(cache + "/out/keying/chroma_hint_rough/chroma_hint_rough.*.exr"))
    plates = sorted(os.path.basename(p) for p in glob.glob(cache + "/plate/plate.*.exr"))
    check("CK10 pale-blue backdrop sliver (frames 2..11 of 0..13) auto-detected: keying range 2..11, grey-blue hat-like object ignored (not 0..13)",
          str(st).startswith("done:") and files == ["chroma_hint_rough.%04d.exr" % f for f in range(2, 12)]
          and int(kr.get("first", -1)) == 2 and int(kr.get("last", -1)) == 11
          and int(kr.get("node_first", -1)) == 0 and int(kr.get("node_last", -1)) == 13
          and int(kr.get("detector_version", 0)) == rotoist_simple.KEYING_DETECTOR_VERSION
          and ("keying range 2\u201311 (10 of 14 frames)" in str(st)),
          "%.1fs | %s | files=%s | plates=%s | kr=%s..%s" % (el, str(st)[:140], files[:2] + ["..."] + files[-1:] if files else [], plates[:2] + ["..."] + plates[-1:] if plates else [], kr.get("first"), kr.get("last")))
    # auto Create Reads / preview use the detected keyed span 2..11
    grp = nuke.root().node("Read_%s_Mattes" % g.name())
    rdm = grp.node("Read_matte") if grp is not None else None
    pvr = rotoist_simple._inner(g, "Read_preview")
    check("CK10b detected keyed span drives reader + preview range 2..11 (not the full 0..13 node range)",
          rdm is not None and int(rdm["first"].value()) == 2 and int(rdm["last"].value()) == 11
          and str(rdm["frame"].value()) == "2" and str(rdm["frame_mode"].value()) == "start at"
          and "key_chroma_hint_rough" in nuke.layers(grp)
          and pvr is not None and int(pvr["first"].value()) == 2 and int(pvr["last"].value()) == 11,
          "reader=%s preview=%s/%s" % ((rdm["first"].value(), rdm["last"].value()) if rdm is not None else None,
                                       pvr["first"].value() if pvr is not None else None, pvr["last"].value() if pvr is not None else None))
    # stale cached keying range (no detector_version, wrong span) must be ignored and recomputed
    kp = cache + "/analysis/keying_range.json"
    try:
        old = json.load(open(kp, encoding="utf-8"))
    except Exception:
        old = {}
    old["first"] = 5; old["last"] = 6; old["frames"] = 2
    old.pop("detector_version", None)
    try:
        with open(kp, "w", encoding="utf-8") as f:
            json.dump(old, f, indent=1)
        t0 = time.time()
        st2 = rotoist_simple.run(g)
        el2 = time.time() - t0
    except Exception as exc:
        st2 = "error: " + str(exc); el2 = 0.0
    kr2 = _keying_range_file(cache)
    check("CK10c stale keying_range.json without detector_version is invalidated and recomputed -> 2..11",
          str(st2).startswith("done:") and int(kr2.get("first", -1)) == 2 and int(kr2.get("last", -1)) == 11
          and int(kr2.get("detector_version", 0)) == rotoist_simple.KEYING_DETECTOR_VERSION,
          "%.1fs | %s | kr=%s..%s ver=%s" % (el2, str(st2)[:120], kr2.get("first"), kr2.get("last"), kr2.get("detector_version")))
    nuke.delete(g); nuke.delete(r)

def main():
    log("Rotoist polish headless tests - Nuke %s" % nuke.NUKE_VERSION_STRING)
    if os.path.isdir(POL):
        shutil.rmtree(POL, ignore_errors=True)
    os.makedirs(POL, exist_ok=True)
    for fn in (test_create_reads, test_resume_and_labels, test_auto_probe, test_refine_backend, test_manual_chroma_keyer, test_keying_hints_and_range, test_hint_cancel_resume, test_variant_preservation_and_aov, test_pale_backdrop_range):
        try:
            fn()
        except Exception:
            log("EXCEPTION in %s\n%s" % (fn.__name__, traceback.format_exc()))
            check(fn.__name__, False, "exception")
    fails = [r for r in results if not r[1]]
    log("== polish headless Nuke suite: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(results) - len(fails), len(results)))
    try:
        with open(RESULT, "w", encoding="utf-8") as f:
            f.write(("PASS" if not fails else "FAIL") + "\n")
            for name, ok, detail in results:
                f.write(("PASS " if ok else "FAIL ") + name + " - " + detail + "\n")
    except Exception:
        pass
    os._exit(0 if not fails else 1)


main()
