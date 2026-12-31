"""Pure-Python Rotoist planner: selection + quality + availability -> per-object refiner plan.

No Nuke imports — unit-testable outside Nuke. The simple Rotoist node / Selector window uses this to decide
what to run for every selected object and which output files to write.
"""
import re

VERSION = 1
QUALITIES = ("draft", "standard", "hero")
QUALITY_LABELS = {"draft": "Rough", "standard": "Standard", "hero": "Best"}
QUALITY_ALIASES = {"draft": "draft", "rough": "draft", "standard": "standard", "hero": "hero", "best": "hero"}


def normalize_quality(quality):
    """Accept internal keys (draft/standard/hero) and display labels (Rough/Standard/Best)."""
    q = str(quality or "standard").strip().lower()
    return QUALITY_ALIASES.get(q)


def quality_label(quality):
    q = normalize_quality(quality)
    return QUALITY_LABELS.get(q, str(quality))


KEYING_HINTS = ("none", "chroma", "subject")
KEYING_HINT_SLUGS = {"none": "no_hint", "chroma": "chroma_hint", "subject": "subject_hint"}
KEYING_HINT_LABELS = {"none": "no hint", "chroma": "chroma hint", "subject": "subject hint"}
KEYING_QUALITY_SLUGS = {"draft": "rough", "standard": "standard", "hero": "best"}


def keying_variant(hint, quality="standard"):
    """Variant id + labels for a keying matte (hint mode + quality).

    Each hint/quality combination writes its own output sequence so trying a different hint or quality never
    replaces an earlier keying matte. Returns dict: id, hint, quality, quality_label, hint_label, label, layer.
    """
    h = str(hint or "none").strip().lower()
    if h not in KEYING_HINTS:
        h = "none"
    q = normalize_quality(quality) or "standard"
    qs = KEYING_QUALITY_SLUGS[q]
    ql = QUALITY_LABELS[q]
    hl = KEYING_HINT_LABELS[h]
    vid = "%s_%s" % (KEYING_HINT_SLUGS[h], qs)
    label = "%s \u00b7 %s" % (hl, ql)
    return {"id": vid, "hint": h, "quality": q, "quality_label": ql, "hint_label": hl,
            "label": label, "layer": "key_" + vid}


def keying_variant_from_id(vid):
    """Parse a variant id like 'chroma_hint_best' back into keying_variant() metadata (or None)."""
    s = str(vid or "").strip().lower()
    for hslug, hint in (("no_hint", "none"), ("chroma_hint", "chroma"), ("subject_hint", "subject")):
        if s.startswith(hslug + "_"):
            qslug = s[len(hslug) + 1:]
            for q, qs in KEYING_QUALITY_SLUGS.items():
                if qslug == qs:
                    return keying_variant(hint, q)
    return None


def _safe_label(label, fallback="object"):
    s = re.sub(r"[^a-z0-9]+", "_", str(label or "").lower()).strip("_")
    s = s[:20].strip("_")
    return s or fallback


def _norm_category(obj):
    c = str(obj.get("category") or "object").lower().strip()
    if c in ("person", "people", "human", "character"):
        return "character"
    if c in ("fur", "hair", "creature"):
        return "animal"
    if c in ("sports ball", "ball"):
        return "ball"
    if c in ("car", "truck", "bus", "vehicle"):
        return "vehicle"
    if c in ("plant", "foliage", "tree"):
        return "plant"
    if c in ("hard", "hard object", "product", "prop"):
        return "object"
    return c or "object"


def _metrics(obj):
    m = obj.get("metrics") or {}
    def f(k, d):
        try:
            return float(m.get(k, d))
        except Exception:
            return float(d)
    size = m.get("size") or [2048, 1080]
    try:
        sw, sh = int(size[0]), int(size[1])
    except Exception:
        sw, sh = 2048, 1080
    return {
        "area_frac": f("area_frac", 0.1),
        "complexity": f("complexity", 1.2),
        "border_touch": f("border_touch", 0.0),
        "edge_grad": f("edge_grad", 0.05),
        "edge_texture": f("edge_texture", 0.02),
        "hole_count": f("hole_count", 0.0),
        "hole_frac": f("hole_frac", 0.0),
        "speck_count": f("speck_count", 0.0),
        "thin_score": f("thin_score", 0.0),
        "edge_align": f("edge_align", 0.0),
        "soft_edge": f("soft_edge", 0.0),
        "width": float(sw),
        "height": float(sh),
    }


def _engine_refiner(refiner):
    return {
        "vitmatte": "ViTMatte",
        "vitmatte_ck": "ViTMatte → CorridorKey",
        "corridorkey": "CorridorKey",
        "none": "None (SAM mask)",
    }.get(refiner, "ViTMatte")


def pipeline_label(p):
    """Short human description of a planned pipeline."""
    if p.get("hint") == "chroma" or p.get("prompt") == "autohint":
        return "CorridorKey (auto chroma hint)"
    if p.get("hint") == "subject":
        return "CorridorKey (auto subject hint)"
    if p.get("prompt") == "none":
        return "CorridorKey (no hint)"
    names = ["None (SAM mask)"]
    if p["refiner"] in ("vitmatte", "vitmatte_ck"):
        names = ["ViTMatte " + ("Base" if p.get("vi_model") == "base" else "Small")]
        extras = []
        if p.get("hair"):
            extras.append("hair")
        if p.get("guide"):
            extras.append("guide")
        if int(p.get("guided_radius", 0) or 0) > 0:
            extras.append("guided r%d" % int(p["guided_radius"]))
        if extras:
            names.append("+ " + " + ".join(extras))
    if p["refiner"] == "corridorkey":
        names.append("→ CorridorKey (SAM hint)")
    elif p["refiner"] == "vitmatte_ck":
        names.append("→ CorridorKey")
    return " ".join(names)


def _base_pipeline():
    return {
        "prompt": "maskfile",
        "refiner": "vitmatte",
        "vi_model": "small",
        "hair": False,
        "guide": False,
        "guided_radius": 0,
        "guided_eps": 0.01,
        "trimap_erode": 15.0,
        "trimap_dilate": 40.0,
        "vitmatte_pad": 0.10,
        "hint_quality": 0.75,
        "carry_hint": True,
        "ck_window": 0,          # Auto
        "ck_low_vram": 0,        # Auto
        "ck_internal": 1.0,
        "temporal_smooth": 0.0,
        "feather": 0.0,
        "grow_shrink": 0.0,
        "black": 0.0,
        "white": 1.0,
        "gamma": 1.0,
        "binarize": False,
        "binarize_threshold": 0.5,
        "sprinkles": 0,
        "fill_holes": 0,
        "cleanup": True,          # auto cleanup from mask analysis (internal)
    }


def _auto_polish(p, quality, cat, metrics):
    """Automatic hidden post/cleanup parameters derived from mask analysis (no user controls)."""
    if quality == "draft":
        return p
    px = max(1.0, metrics.get("width", 2048.0) * metrics.get("height", 1080.0))
    scale = px / (2048.0 * 1080.0)
    spk = int(round(metrics.get("speck_count", 0.0)))
    hl = int(round(metrics.get("hole_count", 0.0)))
    hf = float(metrics.get("hole_frac", 0.0))
    # only clean when the mask analysis actually found stray components / enclosed holes
    if spk >= 2 or (spk >= 1 and quality != "draft"):
        p["sprinkles"] = max(16, int(round(40 * scale)))
    if hl >= 1 and hf > 0.0002:
        p["fill_holes"] = max(64, int(round(500 * scale)))
    return p


def _auto_tune_config(quality, can_ck, frame_count, p, cat, metrics):
    """Internal candidate presets for the automatic probe. Never shown as user settings."""
    cfg = {"method": "heuristic", "enabled": False, "candidates": []}
    if quality == "draft" or cat == "green_screen" or p.get("prompt") == "none":
        return cfg
    m = metrics
    cplx = m.get("complexity", 1.2)
    grad = m.get("edge_grad", 0.05)
    tex = m.get("edge_texture", 0.02)
    thin = m.get("thin_score", 0.0)
    complex_geo = (cplx > 4.2) or (cplx > 3.4 and grad < 0.03) or (tex > 0.075 and cplx > 3.0) or (thin > 0.55)
    soft = cat in ("character", "animal")
    p_soft = cat == "plant" or (cat == "object" and complex_geo)
    cands = []
    keys = set()

    def add(pp, note):
        key = (pp.get("refiner"), pp.get("vi_model"), bool(pp.get("hair")), bool(pp.get("guide")),
               int(pp.get("guided_radius", 0) or 0), bool(pp.get("carry_hint", True)),
               round(float(pp.get("temporal_smooth", 0.0) or 0.0), 2))
        if key in keys:
            return
        keys.add(key)
        cp = dict(pp)
        cp["_note"] = note
        cands.append(cp)

    def var(**kw):
        pp = dict(p)
        pp.update(kw)
        return pp

    add(dict(p), "planner preset")
    if quality == "standard":
        # targeted probe only where detail/geometry suggests it can help
        if soft or p_soft:
            # targeted Standard probe stays fast: no BiRefNet guide (Best uses it); compare Base + hair + guided vs planner preset
            add(var(vi_model="base", hair=True, guide=False, guided_radius=4, guided_eps=0.01),
                "ViTMatte Base + hair + guided")
        elif cplx > 4.2 or tex > 0.06 or thin > 0.45:
            add(var(vi_model="base", guided_radius=4, guided_eps=0.01), "ViTMatte Base + guided")
    else:  # best
        if soft or p_soft or complex_geo or cat == "object":
            add(var(vi_model="base", hair=True, guide=True, guided_radius=4, guided_eps=0.01),
                "Base + hair + guide + guided")
            add(var(vi_model="base", hair=True, guide=False, guided_radius=4, guided_eps=0.01),
                "Base + hair + guided (no guide)")
            add(var(vi_model="small", hair=True, guide=False, guided_radius=4, guided_eps=0.01),
                "Small + hair + guided (fast)")
        else:
            add(var(vi_model="base", hair=False, guide=False, guided_radius=2), "Base + guided r2")
            add(var(vi_model="small", hair=False, guide=False, guided_radius=2), "Small + guided r2")
        if int(frame_count) >= 4 and (soft or p_soft or complex_geo):
            add(var(temporal_smooth=0.25), "temporal smoothing 0.25")
    if len(cands) <= 1:
        return cfg
    # strip helper note key from actual candidate pipelines; keep notes separately
    notes = [c.pop("_note", "") for c in cands]
    cfg.update({"method": "probe", "enabled": True, "candidates": cands, "candidate_notes": notes})
    return cfg


def _decide_object(obj, quality, ck_available, frame_count):
    """Return (pipeline, reason) for one object."""
    cat = _norm_category(obj)
    m = _metrics(obj)
    cplx = m["complexity"]
    grad = m["edge_grad"]
    tex = m["edge_texture"]
    can_ck = bool(ck_available and int(frame_count) >= 2)
    p = _base_pipeline()
    lab = str(obj.get("label") or "object")

    # geometry-driven flags (category is the main semantic hint; geometry catches unknown/complex objects)
    # complexity = perimeter^2 / (4*pi*area) on the median-5 smoothed working mask: disk ~1.1, clean SAM ellipse ~2.8,
    # bus silhouette ~6, thin/irregular ~5-10. Thresholds are calibrated on the helper metrics.
    complex_geometry = (cplx > 4.2) or (cplx > 3.4 and grad < 0.03) or (tex > 0.075 and cplx > 3.0)
    very_complex = (cplx > 6.5) or (cplx > 5.0 and grad < 0.025)
    soft_category = cat in ("character", "animal")
    hard_category = ("ball", "vehicle", "food", "furniture", "instrument", "object")

    if cat == "green_screen":
        p["prompt"] = "none"
        p["refiner"] = "corridorkey"
        return p, "green-screen background detected → CorridorKey without hint"

    # ---- category + geometry policy ------------------------------------------------------------
    if soft_category or (cat not in hard_category and cat != "plant" and complex_geometry):
        # character / animal / foliage / complex fine edges
        if quality == "draft":
            p.update(vi_model="small", hair=True, guide=False, guided_radius=0, refiner="vitmatte")
            reason = "%s (%s) → fast ViTMatte Small + hair" % (lab, cat)
        elif quality == "standard":
            p.update(vi_model="small", hair=True, guide=False,
                     guided_radius=4 if (complex_geometry or cat in ("character", "animal")) else 0)
            if can_ck:
                p.update(refiner="vitmatte_ck", hint_quality=0.90)
                reason = "%s (%s), sequence → ViTMatte Small + hair + CorridorKey temporal" % (lab, cat)
            else:
                p.update(refiner="vitmatte")
                reason = "%s (%s) → ViTMatte Small + hair%s" % (lab, cat, " + guided filter" if p["guided_radius"] else "")
        else:  # hero
            p.update(vi_model="base", hair=True, guide=True, guided_radius=4, guided_eps=0.01)
            if can_ck:
                p.update(refiner="vitmatte_ck", hint_quality=0.90)
                reason = "%s (%s), sequence → ViTMatte Base + hair + guide + guided filter + CorridorKey" % (lab, cat)
            else:
                p.update(refiner="vitmatte")
                reason = "%s (%s) → ViTMatte Base + hair + guide + guided filter" % (lab, cat)
        return p, reason

    if cat == "plant" or (cat == "object" and complex_geometry):
        # thin structures / wires / rigging / foliage / complex outlines
        if quality == "draft":
            p.update(vi_model="small", hair=True, refiner="vitmatte")
            reason = "%s (%s, complex edges) → fast ViTMatte Small + hair" % (lab, cat)
        elif quality == "standard":
            p.update(vi_model="base", hair=True, guide=False, guided_radius=4, refiner="vitmatte")
            reason = "%s (%s, complex edges) → ViTMatte Base + hair + guided filter" % (lab, cat)
        else:
            p.update(vi_model="base", hair=True, guide=True, guided_radius=4, guided_eps=0.01)
            if can_ck:
                p.update(refiner="vitmatte_ck", hint_quality=0.90)
                reason = "%s (%s, complex edges), sequence → ViTMatte Base + hair + guide + CorridorKey" % (lab, cat)
            else:
                p.update(refiner="vitmatte")
                reason = "%s (%s, complex edges) → ViTMatte Base + hair + guide + guided filter" % (lab, cat)
        return p, reason

    # ---- hard / smooth objects (ball, vehicle, product, food, furniture, instrument, generic smooth) ----
    if quality == "draft":
        p.update(vi_model="small", hair=False, refiner="vitmatte")
        reason = "%s (%s, hard/smooth edge) → fast ViTMatte Small" % (lab, cat)
    elif quality == "standard":
        p.update(vi_model="small", hair=False, refiner="vitmatte")
        reason = "%s (%s, hard/smooth edge) → ViTMatte Small" % (lab, cat)
    else:  # hero
        p.update(vi_model="base" if very_complex or cplx > 1.8 else "small", hair=False, guide=False,
                 guided_radius=2 if cplx > 1.5 else 0)
        if can_ck:
            p.update(refiner="vitmatte_ck", hint_quality=0.90)
            reason = "%s (%s), sequence → ViTMatte %s + CorridorKey temporal" % (lab, cat, "Base" if p["vi_model"] == "base" else "Small")
        else:
            p.update(refiner="vitmatte")
            reason = "%s (%s, hard/smooth edge) → ViTMatte %s" % (lab, cat, "Base" if p["vi_model"] == "base" else "Small")
    return p, reason


def plan(selection, quality="standard", ck_available=False, frame_count=1):
    """Build the execution plan.

    selection: {"outputs":{"combined":bool,"separate":bool}, "green_screen":{"enabled":bool,"key":...},
                "objects":[{"id":1,"label":"ball","category":"ball","confidence":..,"mask_rel":"selection/obj01_ball.png",
                            "metrics":{...},"source":"auto"}], ...}
    quality: draft | standard | hero
    Returns plan dict (always has "ok"; on invalid input ok=False + "error").
    """
    q = normalize_quality(quality)
    if q not in QUALITIES:
        return {"ok": False, "error": "unknown quality: %s" % quality, "version": VERSION}
    outputs = selection.get("outputs") or {}
    want_combined = bool(outputs.get("combined", False))
    want_separate = bool(outputs.get("separate", False))
    gs = selection.get("green_screen") or {}
    gs_on = bool(gs.get("enabled", False))
    warnings, notes = [], []

    if gs_on:
        if not want_combined and not want_separate:
            return {"ok": False, "error": "Select at least one matte output (Combined or Separate).", "version": VERSION}
        if not ck_available:
            warnings.append("CorridorKey backend is not available; green-screen keying needs CorridorKey.")
        hint = str(gs.get("hint") or "none").strip().lower()
        if hint not in ("none", "chroma", "subject"):
            hint = "none"
        mask_rel = ""
        if hint == "chroma":
            p = _base_pipeline()
            p["prompt"] = "autohint"
            p["refiner"] = "corridorkey"
            p["hint"] = "chroma"
            p["hint_quality"] = 0.60
            # per-frame hints are authoritative: no carried model-hint feedback (it drifts / punches reflection holes)
            p["carry_hint"] = False
            reason = "chroma screen keying → CorridorKey with automated chroma hint (rough foreground hint per frame)"
        elif hint == "subject":
            ho = gs.get("hint_object") or selection.get("hint_object") or {}
            mask_rel = str(ho.get("mask_rel") or "analysis/selection/hint_subject.png").replace("\\", "/")
            # Subject hint is a keying guide (rough full-foreground mask), not an object matte: CorridorKey keys the
            # screen at the same 0.60 hint quality as chroma hint (keeps sharp edges), then the engine repairs large
            # partial-alpha reflection holes deep inside the foreground hint interior. No ViTMatte object-matte stage.
            p = _base_pipeline()
            p["prompt"] = "fg_hint"
            p["hint"] = "subject"
            p["refiner"] = "corridorkey"
            p["hint_quality"] = 0.60
            # per-frame hints are authoritative: no carried model-hint feedback (it drifts / punches reflection holes)
            p["carry_hint"] = False
            reason = "chroma screen keying → CorridorKey with per-frame rough full-foreground hint (reflections kept foreground)"
        else:
            p, reason = _decide_object({"label": gs.get("key", "green_screen"), "category": "green_screen"}, q, ck_available, frame_count)
            p["hint"] = "none"
        if int(frame_count) < 2:
            warnings.append("Green-screen keying works best on a sequence; a single-frame job uses the same CorridorKey keying path.")
        if want_separate:
            warnings.append("Green-screen keying produces one matte; separate per-object outputs are not used.")
            want_separate = False
        kv = keying_variant(hint, q)
        vid = kv["id"]
        outrel = "out/keying/%s/%s.####.exr" % (vid, vid)
        workrel = "work/green_screen/%s/%s.####.exr" % (vid, vid)
        combined_label = "Combined (%s)" % kv["label"]
        obj_plan = {
            "id": 0, "label": "green_screen", "category": "green_screen", "confidence": 1.0, "source": "green_screen",
            "mask_rel": mask_rel, "metrics": {}, "pipeline": p, "pipeline_label": pipeline_label(p),
            "reason": reason, "engine_output_rel": outrel, "work_output_rel": workrel,
            "safe_label": "green_screen", "uses_ck": True, "green_screen": True, "hint": hint,
            "keying_variant": vid, "keying_variant_label": kv["label"], "keying_layer": kv["layer"],
            "auto_tune": {"method": "heuristic", "enabled": False, "candidates": []},
        }
        if hint == "subject":
            ho = gs.get("hint_object") or selection.get("hint_object") or {}
            if ho.get("frame") is not None:
                try:
                    obj_plan["hint_frame"] = int(ho.get("frame"))
                except Exception:
                    pass
            obj_plan["hint_confirmed"] = bool(ho.get("confirmed", False))
            obj_plan["hint_protect_rel"] = str(ho.get("protect_rel") or "").replace("\\", "/")
        out_plan = {
            "ok": True, "version": VERSION, "quality": q, "quality_label": QUALITY_LABELS[q],
            "outputs": {"combined": True, "separate": False}, "frame_count": int(frame_count),
            "combined_rel": outrel, "green_screen": True, "hint": hint,
            "keying_variant": vid, "keying_variant_label": kv["label"], "keying_layer": kv["layer"],
            "combined_label": combined_label, "objects": [obj_plan],
            "ck_passes": 1 if ck_available else 0, "warnings": warnings, "notes": notes,
        }
        if hint == "subject":
            ho = gs.get("hint_object") or selection.get("hint_object") or {}
            if ho.get("frame") is not None:
                try:
                    out_plan["hint_frame"] = int(ho.get("frame"))
                except Exception:
                    pass
            out_plan["hint_confirmed"] = bool(ho.get("confirmed", False))
            out_plan["hint_protect_rel"] = str(ho.get("protect_rel") or "").replace("\\", "/")
        return out_plan

    objs = list(selection.get("objects") or [])
    if not objs:
        return {"ok": False, "error": "No objects selected. Add an object or use the green-screen option.", "version": VERSION}
    if not want_combined and not want_separate:
        return {"ok": False, "error": "Select at least one matte output (Combined or Separate).", "version": VERSION}
    seen_ids = set()
    plan_objs = []
    ck_passes = 0
    for i, o in enumerate(objs):
        oid = o.get("id", i + 1)
        try:
            oid = int(oid)
        except Exception:
            oid = i + 1
        if oid <= 0 or oid in seen_ids:
            oid = i + 1
        seen_ids.add(oid)
        label = str(o.get("label") or "object")
        safe = _safe_label(label)
        mask_rel = str(o.get("mask_rel") or ("analysis/selection/obj%02d_%s.png" % (oid, safe)))
        # mask_rel is cache-relative (analysis/selection/objNN_label.png; helper paths may also be passed)
        mask_rel = mask_rel.replace("\\", "/")
        o_metrics = _metrics(o)
        o_cat = _norm_category(o)
        p, reason = _decide_object(o, q, ck_available, frame_count)
        p = _auto_polish(p, q, o_cat, o_metrics)
        auto_tune = _auto_tune_config(q, bool(ck_available and int(frame_count) >= 2), frame_count, p, o_cat, o_metrics)
        uses_ck = p["refiner"] in ("corridorkey", "vitmatte_ck")
        if uses_ck:
            ck_passes += 1
        folder = "obj%02d_%s" % (oid, safe)
        work_rel = "work/objects/%s/%s.####.exr" % (folder, folder)
        final_rel = "out/objects/%s/%s.####.exr" % (folder, folder)
        # if separate mattes are requested, the engine writes straight to the final output (and combined reuses them);
        # when only combined is requested the engine writes into work/ and only the union is exported to out/combined/
        engine_rel = final_rel if want_separate else work_rel
        plan_objs.append({
            "id": oid, "label": label, "category": o_cat, "confidence": o.get("confidence", 0.0),
            "source": o.get("source", "manual"), "mask_rel": mask_rel.replace("\\", "/"),
            "metrics": o_metrics, "pipeline": p, "pipeline_label": pipeline_label(p), "reason": reason,
            "engine_output_rel": engine_rel, "work_output_rel": work_rel, "final_output_rel": final_rel,
            "safe_label": safe, "uses_ck": uses_ck, "green_screen": False, "auto_tune": auto_tune,
        })
    if ck_passes > 0:
        notes.append("CorridorKey will run %d time%s (about 13 s model load once per Nuke session; worker stays loaded)." %
                     (ck_passes, "" if ck_passes == 1 else "s"))
        if want_combined and not want_separate and len(objs) > 1:
            notes.append("Combined only: per-object mattes are cached under work/objects and unioned into out/combined.")
    if q == "standard" and ck_passes == 0 and not ck_available and any(o["category"] in ("character", "animal", "plant") for o in plan_objs):
        warnings.append("CorridorKey backend not available: character/hair objects use in-process ViTMatte + hair only.")
    return {
        "ok": True, "version": VERSION, "quality": q, "quality_label": QUALITY_LABELS[q],
        "outputs": {"combined": want_combined, "separate": want_separate}, "frame_count": int(frame_count),
        "combined_rel": "out/combined/combined.####.exr" if want_combined else "",
        "green_screen": False, "objects": plan_objs, "ck_passes": ck_passes,
        "warnings": warnings, "notes": notes,
    }


def estimate_plan_seconds(plan, history=None):
    """Rough bake-time estimate (seconds) from previous per-object timings or calibrated defaults.

    history: list of {"refiner","vi_model","frames","seconds"} records (newest last).
    Returns {"seconds": total, "from_history": bool, "objects":[{"estimate":..,"source":..}]} or None."""
    if not plan or not plan.get("ok"):
        return None
    frames = max(1, int(plan.get("frame_count", 1)))
    hist = list(history or [])
    defaults = {"corridorkey": 18.0, "vitmatte_ck": 20.0, "vitmatte": 3.0, "none": 0.5}
    total = 0.0
    used = False
    out = []
    for o in plan.get("objects") or []:
        p = o.get("pipeline") or {}
        ref = str(p.get("refiner") or "vitmatte")
        per_frame = None
        src = "heuristic"
        # newest matching record first
        for rec in reversed(hist):
            try:
                if str(rec.get("refiner")) == ref and int(rec.get("frames", 0)) > 0 and float(rec.get("seconds", 0)) > 0:
                    per_frame = float(rec["seconds"]) / float(rec["frames"])
                    src = "history"
                    break
            except Exception:
                continue
        if per_frame is None:
            per_frame = float(defaults.get(ref, 3.0))
            # one-off model/worker load roughly
            extra = 12.0 if ref in ("vitmatte_ck", "corridorkey") else 1.0
            est = frames * per_frame + extra
        else:
            est = frames * per_frame
            used = True
        out.append({"label": o.get("label", "object"), "estimate": round(est, 1), "source": src, "refiner": ref})
        total += est
    return {"seconds": round(total, 1), "from_history": used, "objects": out}


def format_estimate(est):
    if not est:
        return ""
    try:
        sec = float(est.get("seconds", 0))
    except Exception:
        return ""
    if sec < 90:
        t = "~%d s" % int(round(sec / 5.0) * 5)
    elif sec < 3600:
        t = "~%d min" % int(round(sec / 60.0))
    else:
        t = "~%.1f h" % (sec / 3600.0)
    return "%s (%s)" % (t, "from previous bakes" if est.get("from_history") else "rough heuristic — updated after your first bake")


def selection_summary(selection):
    """Short one-line summary for the simple node panel."""
    if not selection:
        return "no objects selected — press Select objects…"
    outs = selection.get("outputs") or {}
    o = []
    if outs.get("combined"):
        o.append("Combined")
    if outs.get("separate"):
        o.append("Separate")
    gs = (selection.get("green_screen") or {})
    if gs.get("enabled"):
        key = str(gs.get("key") or "green")
        if key in ("auto", "none", "green_screen"):
            key = "blue/green"
        return "green-screen key (%s) · %s" % (key, " + ".join(o) if o else "no output")
    objs = selection.get("objects") or []
    names = []
    for x in objs[:4]:
        lab = str(x.get("label") or "object")
        names.append(lab)
    if len(objs) > 4:
        names.append("+%d more" % (len(objs) - 4))
    return "%d object%s · %s · %s" % (len(objs), "" if len(objs) == 1 else "s", ", ".join(names), " + ".join(o) if o else "no output")
