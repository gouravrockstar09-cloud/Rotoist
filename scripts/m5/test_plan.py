#!/usr/bin/env python3
"""M5 planner unit tests (pure Python; no Nuke import). Run with tools\\refenv\\Scripts\\python.exe scripts\\m5\\test_plan.py"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "nuke"))
import rotoist_plan as P

M5 = os.path.join(ROOT, "cache", "Rotoist", "m5")
os.makedirs(M5, exist_ok=True)
LOG = os.path.join(M5, "test_plan.log")
checks = []


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (" - " + detail if detail else ""))


def sel(objs, combined=True, separate=False, gs=False):
    return {"outputs": {"combined": combined, "separate": separate},
            "green_screen": {"enabled": gs, "key": "green" if gs else None},
            "objects": objs}


def obj(label, cat, cplx=1.2, grad=0.08, tex=0.02, oid=1):
    return {"id": oid, "label": label, "category": cat, "confidence": 0.9, "source": "auto",
            "mask_rel": "analysis/selection/obj%02d_%s.png" % (oid, label),
            "metrics": {"area_frac": 0.2, "complexity": cplx, "border_touch": 0.0, "edge_grad": grad, "edge_texture": tex}}


def main():
    ball = obj("ball", "ball", 1.1, 0.09)
    p = P.plan(sel([ball]), "standard", ck_available=True, frame_count=8)
    o = p["objects"][0]
    check("P1 ball Standard -> ViTMatte Small, no hair, no CK", p["ok"] and o["pipeline"]["refiner"] == "vitmatte"
          and o["pipeline"]["vi_model"] == "small" and not o["pipeline"]["hair"] and o["uses_ck"] is False and p["ck_passes"] == 0,
          "%s | %s" % (o["pipeline_label"], o["reason"]))
    p = P.plan(sel([ball]), "hero", ck_available=True, frame_count=8)
    o = p["objects"][0]
    check("P2 ball Hero + sequence + CK -> ViTMatte -> CorridorKey", o["pipeline"]["refiner"] == "vitmatte_ck" and p["ck_passes"] == 1,
          o["pipeline_label"])
    p = P.plan(sel([ball]), "hero", ck_available=True, frame_count=1)
    check("P3 single frame never uses CorridorKey", p["objects"][0]["pipeline"]["refiner"] == "vitmatte" and p["ck_passes"] == 0,
          p["objects"][0]["pipeline_label"])

    ch = obj("hero_character", "character", 2.9, 0.04, 0.03)
    p = P.plan(sel([ch]), "draft", ck_available=True, frame_count=8)
    o = p["objects"][0]
    check("P4 character Draft -> ViTMatte Small + hair, no CK", o["pipeline"]["refiner"] == "vitmatte" and o["pipeline"]["hair"] and o["pipeline"]["vi_model"] == "small" and p["ck_passes"] == 0, o["pipeline_label"])
    p = P.plan(sel([ch]), "standard", ck_available=True, frame_count=8)
    o = p["objects"][0]
    check("P5 character Standard + sequence + CK -> ViTMatte Small + hair + CK (hint 0.9)", o["pipeline"]["refiner"] == "vitmatte_ck" and o["pipeline"]["hair"] and o["pipeline"]["hint_quality"] == 0.9 and o["pipeline"]["guided_radius"] == 4 and p["ck_passes"] == 1, o["pipeline_label"])
    p = P.plan(sel([ch]), "standard", ck_available=False, frame_count=8)
    o = p["objects"][0]
    check("P6 character Standard without CK -> in-process ViTMatte + hair + guided", o["pipeline"]["refiner"] == "vitmatte" and o["pipeline"]["hair"] and o["pipeline"]["guided_radius"] == 4 and p["ck_passes"] == 0 and p["warnings"], o["pipeline_label"])
    p = P.plan(sel([ch]), "hero", ck_available=True, frame_count=8)
    o = p["objects"][0]
    check("P7 character Hero -> ViTMatte Base + hair + guide + guided + CK", o["pipeline"]["refiner"] == "vitmatte_ck" and o["pipeline"]["vi_model"] == "base" and o["pipeline"]["guide"] and o["pipeline"]["hair"] and o["pipeline"]["guided_radius"] == 4, o["pipeline_label"])

    bus = obj("bus", "vehicle", 8.2, 0.07)
    p = P.plan(sel([bus]), "standard", ck_available=True, frame_count=8)
    o = p["objects"][0]
    check("P8 complex vehicle stays hard-object path on Standard (no hair/CK)", o["pipeline"]["refiner"] == "vitmatte" and not o["pipeline"]["hair"] and o["pipeline"]["vi_model"] == "small" and p["ck_passes"] == 0, o["pipeline_label"] + " | " + o["reason"])
    p = P.plan(sel([bus]), "hero", ck_available=True, frame_count=8)
    o = p["objects"][0]
    check("P9 complex vehicle Hero -> ViTMatte Base + CK", o["pipeline"]["refiner"] == "vitmatte_ck" and o["pipeline"]["vi_model"] == "base", o["pipeline_label"])

    unknown = obj("thing", "object", 4.8, 0.02, 0.08)
    p = P.plan(sel([unknown]), "standard", ck_available=True, frame_count=8)
    o = p["objects"][0]
    check("P10 unknown complex object Standard -> ViTMatte Base + hair + guided (no CK)", o["pipeline"]["refiner"] == "vitmatte" and o["pipeline"]["vi_model"] == "base" and o["pipeline"]["hair"] and o["pipeline"]["guided_radius"] == 4, o["pipeline_label"])
    p = P.plan(sel([unknown]), "hero", ck_available=True, frame_count=8)
    o = p["objects"][0]
    check("P11 unknown complex object Hero -> Base + hair + guide + CK", o["pipeline"]["refiner"] == "vitmatte_ck" and o["pipeline"]["guide"] and o["pipeline"]["hair"], o["pipeline_label"])

    p = P.plan(sel([], combined=True, separate=True, gs=True), "standard", ck_available=True, frame_count=8)
    o = p["objects"][0]
    check("P12 green screen -> CorridorKey no hint, combined only (variant path no_hint_standard)",
          p["ok"] and o["green_screen"] and o["pipeline"]["prompt"] == "none" and o["pipeline"]["refiner"] == "corridorkey"
          and p["outputs"] == {"combined": True, "separate": False}
          and p.get("keying_variant") == "no_hint_standard"
          and o["engine_output_rel"] == "out/keying/no_hint_standard/no_hint_standard.####.exr"
          and o.get("keying_layer") == "key_no_hint_standard", o["reason"])
    kv_ids = []
    for h in ("none", "chroma", "subject"):
        for qy in ("draft", "standard", "hero"):
            k1 = P.keying_variant(h, qy)
            k2 = P.keying_variant_from_id(k1["id"])
            kv_ids.append((k1["id"], k1["layer"], bool(k2 and k2["id"] == k1["id"])))
    check("P12b keying variant ids/layers are unique per hint+quality and parse round-trip",
          len(set(x[0] for x in kv_ids)) == 9 and all(x[2] for x in kv_ids)
          and any(x[0] == "chroma_hint_best" and x[1] == "key_chroma_hint_best" for x in kv_ids)
          and any(x[0] == "subject_hint_rough" and x[1] == "key_subject_hint_rough" for x in kv_ids),
          str([x[0] for x in kv_ids]))
    p = P.plan(sel([], gs=True), "draft", ck_available=True, frame_count=4)
    check("P13 green screen Draft still CorridorKey no hint", p["objects"][0]["pipeline"]["refiner"] == "corridorkey" and p["ck_passes"] == 1, p["objects"][0]["pipeline_label"])

    # outputs + engine output paths
    p = P.plan(sel([ball], combined=True, separate=False), "standard", True, 4)
    o = p["objects"][0]
    check("P14 combined only -> engine writes under work/ (no per-object out)", o["engine_output_rel"].startswith("work/objects/") and p["combined_rel"] == "out/combined/combined.####.exr" and p["outputs"] == {"combined": True, "separate": False}, o["engine_output_rel"])
    p = P.plan(sel([ball], combined=False, separate=True), "standard", True, 4)
    o = p["objects"][0]
    check("P15 separate only -> engine writes final out/objects path", o["engine_output_rel"] == o["final_output_rel"] and o["final_output_rel"].startswith("out/objects/obj01_ball/") and p["combined_rel"] == "", o["engine_output_rel"])
    p = P.plan(sel([ball, ch], combined=True, separate=True), "standard", True, 4)
    check("P16 both -> object engine output final, combined reuses them, CK pass count 1", p["outputs"] == {"combined": True, "separate": True} and p["objects"][0]["engine_output_rel"].startswith("out/objects/") and p["ck_passes"] == 1 and p["objects"][0]["id"] == 1 and p["objects"][1]["id"] == 2, "ck=%d" % p["ck_passes"])

    # errors
    check("P17 no objects -> ok False", P.plan(sel([]), "standard", True, 4).get("ok") is False)
    check("P18 no outputs -> ok False", P.plan(sel([ball], combined=False, separate=False), "standard", True, 4).get("ok") is False)
    check("P19 bad quality -> ok False", P.plan(sel([ball]), "ultra", True, 4).get("ok") is False)
    s = P.selection_summary({"outputs": {"combined": True, "separate": True}, "objects": [ball, ch], "green_screen": {"enabled": False}})
    check("P20 selection summary text", s == "2 objects · ball, hero_character · Combined + Separate", s)
    # JSON serialisable
    try:
        json.dumps(P.plan(sel([ball, ch]), "standard", True, 4))
        ser = True
    except Exception:
        ser = False
    check("P21 plan is JSON serialisable with pipeline labels", ser and bool(P.plan(sel([ball, ch]), "standard", True, 4)["objects"][0]["pipeline_label"]))

    fails = [c for c in checks if not c[1]]
    with open(LOG, "w", encoding="utf-8") as f:
        f.write("\n".join(("PASS " if ok else "FAIL ") + n + (" - " + d if d else "") for n, ok, d in checks) + "\n")
        f.write("== M5 planner tests: %s (%d/%d) ==\n" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    print("== M5 planner tests: %s (%d/%d) ==" % ("PASS" if not fails else "FAIL", len(checks) - len(fails), len(checks)))
    return 0 if not fails else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
