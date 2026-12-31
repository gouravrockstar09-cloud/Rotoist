#!/usr/bin/env python3
"""M5 selector backend tests (no Nuke / no Qt): SelectionSession with the persistent analysis helper.

Run: tools\\refenv\\Scripts\\python.exe scripts\\m5\\test_selector_backend.py
"""
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "nuke"))
import rotoist_plan
import rotoist_selector as RS

M5 = ROOT / "cache" / "Rotoist" / "m5"
OUT = M5 / "test_backend"
LOG = M5 / "test_selector_backend.log"
RES = M5 / "test_selector_backend.result.txt"
PLATE = ROOT / "cache" / "Rotoist" / "m2" / "inputs" / "plate_2k_png" / "plate.000000.png"
PLATE1 = ROOT / "cache" / "Rotoist" / "m2" / "inputs" / "plate_2k_png" / "plate.000001.png"
BUS = ROOT / "cache" / "Rotoist" / "m1" / "text_test" / "bus_move" / "bus.000000.png"
checks, lines = [], []


def log(s):
    lines.append(str(s))
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    log(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


def make_session(cache, image, existing=None, first=0, last=1, render_cb=None, ref_frame=None, render_hint_cb=None):
    return RS.SelectionSession(
        cache=str(cache), analysis_dir=str(Path(cache) / "analysis"), image_path=str(image),
        models_dir=str(ROOT / "models"), python_exe=sys.executable, helper_script=str(ROOT / "engine" / "rotoist_analysis.py"),
        ref_frame=(first if ref_frame is None else int(ref_frame)), first=first, last=last, frame_count=max(1, last - first + 1), ck_available=True,
        existing_selection=existing, log_path=str(Path(cache) / "logs" / "analysis_stderr.log"),
        nuke_dir=r"C:/Program Files/Nuke17.1v2", render_reference=render_cb, render_hint_reference=render_hint_cb)


def main():
    if OUT.exists():
        shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True, exist_ok=True)
    s = make_session(OUT / "plate", PLATE)
    try:
        init = s.start()
        gs0 = init.get("green_screen") or {}
        check("B1 session start: plate green-screen detected (green, detected/confidence fields) + CUDA + classifier",
              gs0.get("green_screen") is True and gs0.get("detected") is True and gs0.get("key") == "green"
              and gs0.get("confidence", 0) > 0.5 and gs0.get("fraction", 0) > 0.9
              and "CUDAExecutionProvider" in (init.get("providers") or []) and init.get("classifier") is True,
              "providers=%s green=%s" % (init.get("providers"), gs0))
        o = s.segment_box(0.35, 0.3, 0.65, 0.8)
        s.update_object(o["id"], label="ball", category="ball")
        s.set_outputs(combined=True, separate=True)
        pl, sel = s.build_plan("Draft")
        check("B2 box segment + library override + Draft plan", o["id"] == 1 and s.get_object(1)["label"] == "ball"
              and s.get_object(1)["category"] == "ball" and o["detected_category"] != "ball"
              and pl["ok"] and pl["objects"][0]["label"] == "ball" and pl["objects"][0]["pipeline"]["refiner"] == "vitmatte",
              "%s / %s" % (o["label"], o["category"]))
        saved = s.save(plan=pl, quality_label="Draft")
        sel_json = json.load(open(OUT / "plate" / "analysis" / "selection" / "selection.json", encoding="utf-8"))
        check("B3 save(): mask copied + selection.json written, outputs both",
              os.path.isfile(OUT / "plate" / "analysis" / "selection" / "obj01_ball.png") and sel_json["outputs"] == {"combined": True, "separate": True}
              and sel_json["reference_frame"] == 0 and sel_json["objects"][0]["mask_rel"] == "analysis/selection/obj01_ball.png")
        # green-screen mode toggles outputs and planner choice
        s.set_green_screen(True)
        pl_g, sel_g = s.build_plan("Standard")
        check("B4 green-screen mode -> combined only + CorridorKey no-hint", s.combined and not s.separate and pl_g["ok"]
              and pl_g["green_screen"] and pl_g["objects"][0]["pipeline"]["prompt"] == "none" and pl_g["objects"][0]["pipeline"]["refiner"] == "corridorkey",
              pl_g["objects"][0]["pipeline_label"])
        s.set_green_screen(False)
        s.set_outputs(combined=True, separate=True)
        # existing selection reload in a fresh session
        s2 = make_session(OUT / "plate", PLATE, existing=saved)
        check("B5 existing selection loaded into new session (object, outputs, ref frame)", len(s2.objects) == 1 and s2.objects[0]["label"] == "ball"
              and s2.objects[0]["category"] == "ball" and s2.combined and s2.separate and s2.ref_frame == 0,
              "objects=%s" % [(x["id"], x["label"], x["category"]) for x in s2.objects])
        # reference frame change clears objects + updates ref frame (callback returns frame 1 PNG)
        res = s2.change_reference_frame(1, render_callback=lambda f: str(PLATE1))
        init2 = s2.start()
        check("B6 change reference frame clears selection and re-inits helper", s2.ref_frame == 1 and len(s2.objects) == 0 and not s2.candidates
              and s2.use_green_screen is False and "CUDAExecutionProvider" in (init2.get("providers") or []), "ref=%d objects=%d" % (s2.ref_frame, len(s2.objects)))
        # fresh object after frame change
        o2 = s2.segment_point(0.5, 0.55)
        check("B7 click segment after reference frame change adds new object", s2.get_object(o2["id"]) is not None and o2["source"] == "click", o2["label"])
        s2.remove_object(o2["id"])
        check("B8 remove object", len(s2.objects) == 0)
        s2.close()
    except Exception:
        import traceback
        log(traceback.format_exc())
        check("plate backend exception", False, traceback.format_exc().splitlines()[-1][:160])
    finally:
        s.close()

    # bus session: auto-detect proposals + add candidate + click
    s3 = make_session(OUT / "bus", BUS)
    try:
        init = s3.start()
        check("B9 bus init not green screen", not (init.get("green_screen") or {}).get("green_screen"))
        cands = s3.auto_detect(5, 8)
        veh = [c for c in cands if c.get("category") == "vehicle" and 0.15 < (c.get("metrics") or {}).get("area_frac", 0) < 0.5]
        check("B10 auto_detect returns candidates incl. a vehicle", len(cands) >= 3 and len(veh) >= 1, "%d candidates" % len(cands))
        ob = s3.add_candidate(veh[0]) if veh else s3.add_candidate(0)
        check("B11 add_candidate stores auto object with label/category/metrics", ob["source"] == "auto" and ob["category"] == "vehicle"
              and ob["label"] and ob["mask_file"] and ob["metrics"].get("area_frac", 0) > 0.1, "%s / %s" % (ob["label"], ob["category"]))
        oc = s3.segment_point(0.45, 0.5)
        check("B12 click segment adds second object (vehicle)", len(s3.objects) == 2 and oc["category"] == "vehicle" and oc["confidence"] > 0.4,
              "%s / %s %.2f" % (oc["label"], oc["category"], oc["confidence"]))
        alts = list(s3.candidates)
        check("B12b click exposes alternative mask levels linked to the new object",
              len(alts) >= 1 and all(a.get("replace_id") == oc["id"] for a in alts)
              and all(os.path.isfile(a.get("mask_file", "")) for a in alts)
              and all(os.path.normcase(a.get("mask_file", "")) != os.path.normcase(oc["mask_file"]) for a in alts),
              "alts=%d areas=%s" % (len(alts), [round((a.get("metrics") or {}).get("area_frac", 0), 3) for a in alts]))
        if alts:
            ob2 = s3.replace_object_candidate(oc["id"], alts[0])
            check("B12c replace_object_candidate swaps the mask in place (same id, no extra object)",
                  ob2["id"] == oc["id"] and len(s3.objects) == 2 and s3.get_object(oc["id"])["mask_file"] == alts[0]["mask_file"],
                  "label=%s mask=%s" % (ob2["label"], os.path.basename(ob2["mask_file"])))
        before_ref = s3.get_object(oc["id"])["mask_file"]
        rf = s3.refine_object(oc["id"], 0.5, 0.92, False)
        pts = rf.get("prompt_points") or []
        check("B12d refine_object adds a subtract point, re-segments and replaces the object in place",
              rf["id"] == oc["id"] and len(s3.objects) == 2 and len(pts) == 2 and pts[-1][2] == 0
              and os.path.isfile(rf["mask_file"]) and rf["mask_file"] != before_ref and "detected_label" in rf,
              "pts=%s mask=%s label=%s" % (len(pts), os.path.basename(rf["mask_file"]), rf.get("label")))
        # screen-key mode can be chosen even if auto-detection missed (bus plate is not a chroma screen)
        s3.set_green_screen(True)
        plg, _selg = s3.build_plan("Standard")
        gso = (plg.get("objects") or [{}])[0]
        check("B12e forced screen-key mode allowed when auto-detection missed -> CorridorKey no-hint, Combined only",
              s3.use_green_screen and plg.get("ok") and plg.get("green_screen") and plg["outputs"] == {"combined": True, "separate": False}
              and (gso.get("pipeline") or {}).get("prompt") == "none" and (gso.get("pipeline") or {}).get("refiner") == "corridorkey",
              "key=%s outputs=%s pipeline=%s" % (_selg.get("green_screen", {}).get("key"), plg.get("outputs"), gso.get("pipeline_label")))
        s3.set_green_screen(False)
        check("B12f turning screen-key mode off restores Combined + Separate defaults",
              (not s3.use_green_screen) and s3.combined and s3.separate, "combined=%s separate=%s" % (s3.combined, s3.separate))
        bad = None
        try:
            s3.segment_box(0.5, 0.2, 0.5, 0.3)
        except Exception as exc:
            bad = str(exc)
        check("B13 invalid box raises clear backend error", bad is not None and "box" in bad.lower(), str(bad)[:80])
        s3.clear_objects()
        check("B14 clear_objects + outputs", len(s3.objects) == 0 and len(s3.candidates) == 0)
    except Exception:
        import traceback
        log(traceback.format_exc())
        check("bus backend exception", False, traceback.format_exc().splitlines()[-1][:160])
    finally:
        s3.close()

    # ---- hint-review helpers: frame shortlist, warnings, seed separation + persistence
    hr = OUT / "hint_review"
    (hr / "analysis").mkdir(parents=True, exist_ok=True)
    (hr / "analysis" / "keying_range.json").write_text(json.dumps({
        "node_first": 0, "node_last": 9, "first": 2, "last": 8,
        "scan": {"frames": [
            {"frame": 0, "detected": False, "coverage": 0.0}, {"frame": 1, "detected": False, "coverage": 0.0},
            {"frame": 2, "detected": True, "coverage": 0.12}, {"frame": 3, "detected": True, "coverage": 0.31},
            {"frame": 4, "detected": True, "coverage": 0.28}, {"frame": 5, "detected": True, "coverage": 0.09},
            {"frame": 6, "detected": True, "coverage": 0.07}, {"frame": 7, "detected": True, "coverage": 0.05},
            {"frame": 8, "detected": True, "coverage": 0.04}, {"frame": 9, "detected": False, "coverage": 0.0},
        ]}}), encoding="utf-8")
    sugg = RS.suggest_hint_frames(str(hr), 0, 9, 5, max_n=4)
    s_frames = [x.get("frame") for x in sugg]
    check("B15 suggest_hint_frames ranks high screen-visibility frames (3/4) ahead of low-coverage frame 7 and keeps the artist's frame 5",
          3 in s_frames and 5 in s_frames and s_frames.index(3) < s_frames.index(5) if 5 in s_frames else False,
          "frames=%s" % [(x.get("frame"), x.get("coverage")) for x in sugg])
    warns_part = RS.hint_warnings({"metrics": {"area_frac": 0.005, "border_touch": 0.3}, "confidence": 0.2,
                                   "detected_label": "ski mask", "frame": 5}, 5, 0, 9)
    warns_out = RS.hint_warnings({"metrics": {"area_frac": 0.13, "border_touch": 0.05}, "confidence": 0.7,
                                  "detected_label": "character", "frame": 11}, 11, 0, 9)
    check("B16 hint_warnings flags partial/head masks, border clipping, low confidence and out-of-range seed frames",
          any("partial" in w.lower() or "head/hand" in w.lower() for w in warns_part)
          and any("border" in w.lower() for w in warns_part)
          and any("confidence" in w.lower() for w in warns_part)
          and any("outside the node range" in w.lower() for w in warns_out),
          "part=%s out=%s" % (warns_part, warns_out))
    # seed frame (7) stays separate from selection.reference_frame (5); unconfirmed in plan, confirmed on save
    s4 = make_session(hr, PLATE, first=0, last=9, ref_frame=5)
    try:
        s4.set_green_screen(True)
        s4.set_hint_mode("subject")
        s4.hint_frame = 7
        s4.hint_object = {"label": "foreground", "category": "foreground", "detected_label": "foreground", "confidence": 1.0,
                          "metrics": {"area_frac": 0.85, "bbox": [0.0, 0.0, 1.0, 1.0], "border_touch": 0.8,
                                      "foreground_frac": 0.85, "screen_frac": 0.15, "reflection_fixed_frac": 0.04},
                          "mask_file": str(PLATE), "mask_rel": "analysis/selection/hint_subject.png", "source": "foreground_hint",
                          "protection_version": 2}
        s4.hint_warnings = []
        pl4, sel4 = s4.build_plan("Best")
        unsaved_ok = (sel4["reference_frame"] == 5 and sel4["hint_object"]["frame"] == 7
                      and sel4["hint_object"]["confirmed"] is False and pl4.get("hint_frame") == 7
                      and pl4.get("hint_confirmed") is False
                      and (pl4.get("objects") or [{}])[0].get("pipeline", {}).get("prompt") == "fg_hint"
                      and (pl4.get("objects") or [{}])[0].get("pipeline", {}).get("refiner") == "corridorkey"
                      and abs(float((pl4.get("objects") or [{}])[0].get("pipeline", {}).get("hint_quality", 0.0)) - 0.60) < 1e-6)
        saved4 = s4.save(plan=pl4, quality_label="Best")
        sel_json = json.load(open(hr / "analysis" / "selection" / "selection.json", encoding="utf-8"))
        s5 = make_session(hr, PLATE, existing=sel_json, first=0, last=9, ref_frame=5)
        try:
            reload_ok = (s5.hint_mode == "subject" and s5.hint_frame == 7 and s5.hint_confirmed is True
                         and (s5.hint_object or {}).get("frame") == 7 and (s5.hint_object or {}).get("confirmed") is True
                         and (s5.hint_object or {}).get("source") == "foreground_hint")
        finally:
            s5.close()
        check("B17 foreground hint seed persists separately from reference_frame; keying plan is CorridorKey 0.60 (no ViTMatte); save confirms/reloads",
              unsaved_ok and saved4["reference_frame"] == 5 and saved4["hint_object"]["frame"] == 7
              and saved4["hint_object"]["confirmed"] is True and sel_json["hint_object"]["confirmed"] is True
              and sel_json["hint_object"]["source"] == "foreground_hint"
              and os.path.isfile(hr / "analysis" / "selection" / "hint_subject.png") and reload_ok,
              "unsaved=%s saved=%s reload=%s" % (unsaved_ok, saved4.get("hint_object"), reload_ok))
    finally:
        s4.close()
    # re-saving a loaded subject hint whose mask_file already is selection/hint_subject.png must not copy onto itself;
    # hint-frame preview rendering must use the dedicated hint renderer and keep the main reference image separate
    hr2 = OUT / "hint_save_reuse"
    seldir2 = hr2 / "analysis" / "selection"
    seldir2.mkdir(parents=True, exist_ok=True)
    dst_mask = seldir2 / "hint_subject.png"
    shutil.copyfile(str(PLATE), str(dst_mask))
    s6 = make_session(hr2, PLATE, first=0, last=9, ref_frame=5,
                      render_cb=lambda f: str(PLATE), render_hint_cb=lambda f: str(PLATE1))
    try:
        s6.set_green_screen(True)
        s6.set_hint_mode("subject")
        s6.hint_frame = 7
        s6.hint_object = {"label": "foreground", "category": "foreground", "detected_label": "foreground", "confidence": 1.0,
                          "metrics": {"area_frac": 0.85, "bbox": [0.0, 0.0, 1.0, 1.0], "border_touch": 0.8,
                                      "foreground_frac": 0.85, "screen_frac": 0.15, "reflection_fixed_frac": 0.04},
                          "mask_file": str(dst_mask).replace("\\", "/"), "mask_rel": "analysis/selection/hint_subject.png",
                          "source": "foreground_hint", "protection_version": 2, "frame": 7, "confirmed": True}
        s6.hint_warnings = []
        pl6, _ = s6.build_plan("Best")
        saved6 = s6.save(plan=pl6, quality_label="Best")
        s6.hint_confirmed = True
        pl6b, _ = s6.build_plan("Best")
        saved6b = s6.save(plan=pl6b, quality_label="Best")     # loaded mask_file == destination: must not raise SameFileError
        preview = s6.ensure_hint_preview()
        check("B18 re-saving a loaded subject hint is idempotent (mask copy skipped when src == dst) and ensures a distinct hint preview path",
              dst_mask.is_file() and dst_mask.stat().st_size == PLATE.stat().st_size
              and saved6["hint_object"]["confirmed"] is True and saved6b["hint_object"]["frame"] == 7
              and saved6b["hint_object"]["confirmed"] is True
              and os.path.normcase(preview).endswith("plate.000001.png".lower())
              and os.path.normcase(s6.image_path) != os.path.normcase(s6.hint_preview_path),
              "preview=%s main=%s" % (preview, s6.image_path))
    finally:
        s6.close()
    # foreground-hint warnings are about degenerate full-foreground masks, not object-size/border/body-part heuristics
    wf_ok = RS.hint_warnings({"source": "foreground_hint", "label": "foreground", "protection_version": 2,
                              "metrics": {"area_frac": 0.85, "screen_frac": 0.15, "border_touch": 0.85}}, 7, 0, 9)
    wf_small = RS.hint_warnings({"source": "foreground_hint", "label": "foreground", "protection_version": 2,
                                 "metrics": {"area_frac": 0.01, "screen_frac": 0.99}}, 7, 0, 9)
    wf_full = RS.hint_warnings({"source": "foreground_hint", "label": "foreground", "protection_version": 2,
                                "metrics": {"area_frac": 0.995, "screen_frac": 0.0}}, 7, 0, 9)
    check("B19 foreground hint warnings: normal full-foreground mask is clean (no border/area false alarm); degenerate tiny/whole-frame masks warn",
          not wf_ok and any("almost nothing" in w.lower() for w in wf_small)
          and any("whole frame" in w.lower() or "no blue/green screen" in w.lower() for w in wf_full),
          "ok=%s small=%s full=%s" % (wf_ok, wf_small, wf_full))
    # B20: a manual foreground edit on the seed preview must preserve the object-verified reflection protection mask
    # (real regression: foreground_add dropped protect_rel -> subject hint baked identical to chroma hint)
    hr3 = OUT / "hint_edit_protect"
    s7 = make_session(hr3, PLATE, first=0, last=9, ref_frame=5)
    try:
        s7.set_green_screen(True)
        s7.set_hint_mode("subject")
        s7.hint_frame = 7
        s7.hint_object = {"label": "foreground", "category": "foreground", "detected_label": "foreground", "confidence": 1.0,
                          "metrics": {"area_frac": 0.83, "screen_frac": 0.17, "foreground_frac": 0.83, "reflection_fixed_frac": 0.02},
                          "mask_file": str(PLATE).replace("\\", "/"), "mask_rel": "analysis/selection/hint_subject.png",
                          "source": "foreground_hint", "protection_version": 2,
                          "protect_mask_file": str(PLATE1).replace("\\", "/"), "protect_mask_rel": "foreground_protect.png",
                          "protected_components": 1, "frame": 7, "confirmed": False}
        s7.hint_warnings = []

        seen_req = {}

        class _FakeHintClient:
            def call(self, req, timeout=None):
                seen_req.update(req or {})
                return {"ok": True, "label": "foreground", "category": "foreground", "detected_label": "foreground",
                        "confidence": 1.0, "metrics": {"area_frac": 0.84, "screen_frac": 0.16},
                        "mask_file": str(PLATE).replace("\\", "/"), "edited": True, "protection_version": 2}

        s7._ensure_hint_helper = lambda: None
        s7.client = _FakeHintClient()
        rec7 = s7._foreground_edit(str(PLATE), mode="add", point=(0.5, 0.5))
        sel7 = s7.build_selection(save_masks=True)
        ho7 = sel7.get("hint_object") or {}
        p7 = hr3 / "analysis" / "selection" / "hint_subject_protect.png"
        check("B20 manual foreground_add/refine passes+preserves the reflection protection mask on save (protect_rel/protection_version)",
              seen_req.get("protect_mask_file") == str(PLATE1).replace("\\", "/")
              and rec7 is not None and rec7.get("source") == "foreground_manual" and rec7.get("protection_version") == 2
              and rec7.get("protect_mask_file") == str(PLATE1).replace("\\", "/")
              and rec7.get("protect_mask_rel") == "foreground_protect.png"
              and (s7.hint_object or {}).get("protect_mask_file") == str(PLATE1).replace("\\", "/")
              and ho7.get("protection_version") == 2 and ho7.get("protect_rel") == "analysis/selection/hint_subject_protect.png"
              and p7.is_file(),
              "req_protect=%s rec_protect=%s saved_protect=%s version=%s file=%s" % (
                  seen_req.get("protect_mask_file"), rec7.get("protect_mask_file") if rec7 else None,
                  ho7.get("protect_rel"), ho7.get("protection_version"), p7.is_file()))
    finally:
        s7.close()
    fails = [c for c in checks if not c[1]]
    RES.write_text(("PASS" if not fails else "FAIL") + "\n" + "\n".join(
        ("PASS " if ok else "FAIL ") + n + " - " + d for n, ok, d in checks) + "\n", encoding="utf-8")
    log("== M5 selector backend tests: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    print(LOG.read_text(encoding="utf-8"))
    return 0 if not fails else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
