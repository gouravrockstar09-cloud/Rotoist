#!/usr/bin/env python3
"""Rotoist analysis helper (persistent JSON-lines server for the Selector window).

Runs in tools/refenv Python (numpy, Pillow, onnxruntime). CPU/GPU inference is independent of Nuke:
  - SAM 3.1 interactive ONNX (models/sam31) for automatic grid proposals and click/box masks on ONE reference image
  - optional MobileNetV3-Small ImageNet classifier (models/classifier) mapped to coarse Rotoist categories
  - mask metrics (area, complexity, border touch, edge gradient, texture), green-screen border detection

Protocol: one JSON request per line on stdin, one JSON response per line on stdout.
Commands:
  {"cmd":"init","image":"...png","models_dir":"...","out_dir":"...analysis...","use_cuda":true}
  {"cmd":"propose","grid":5,"max":10}
  {"cmd":"segment","point":[x,y]}            normalized 0..1 (top-left origin)
  {"cmd":"segment","box":[x1,y1,x2,y2]}      normalized 0..1
  {"cmd":"classify","mask_file":"..."}
  {"cmd":"shutdown"}
"""
import json
import math
import os
import sys
import time
import traceback

os.environ.setdefault("ORT_LOG_SEVERITY_LEVEL", "3")

import numpy as np
from PIL import Image, ImageFilter

try:
    import onnxruntime as ort
except Exception as exc:  # pragma: no cover
    ort = None
    _ORT_IMPORT_ERROR = str(exc)
else:
    _ORT_IMPORT_ERROR = ""

MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

# ---------------------------------------------------------------- classifier label mapping
_CAT_KEYWORDS = [
    ("character", [
        "person", "man", "woman", "boy", "girl", "bridegroom", "scuba diver", "ballplayer", "groom",
        "suit", "jersey", "lab coat", "military uniform", "overskirt", "sarong", "poncho", "abaya",
        "academic gown", "gown", "miniskirt", "bikini", "brassiere", "maillot", "swimming trunks",
        "hoopskirt", "gown", "overskirt", "kimono", "cardigan", "sweatshirt", "fur coat", "cloak", "vestment", "wig", "mask", "crash helmet",
        "football helmet", "shower cap", "bonnet", "sombrero", "cowboy boot", "clog", "running shoe",
        "manhole cover",
    ]),
    ("ball", ["ball"]),
    ("vehicle", [
        "car", "truck", "bus", "taxi", "jeep", "van", "minivan", "limousine", "convertible", "racer",
        "sports car", "beach wagon", "station wagon", "cab", "ambulance", "fire engine", "garbage truck",
        "pickup", "trailer truck", "moving van", "police van", "tow truck", "tractor", "harvester",
        "thresher", "locomotive", "passenger car", "electric locomotive", "steam locomotive", "train",
        "airliner", "aircraft", "warplane", "airship", "balloon", "space shuttle", "ship", "boat",
        "liner", "container ship", "fireboat", "gondola", "lifeboat", "motorboat", "speedboat", "yacht",
        "canoe", "catamaran", "sailboat", "schooner", "bicycle", "motor scooter", "moped", "motorcycle",
        "mountain bike", "tricycle", "unicycle", "snowmobile", "tank",
    ]),
    ("animal", [
        "dog", "cat", "wolf", "fox", "coyote", "bear", "lion", "tiger", "leopard", "cheetah", "jaguar",
        "monkey", "ape", "gorilla", "chimpanzee", "orangutan", "baboon", "macaque", "elephant", "horse",
        "zebra", "deer", "elk", "impala", "gazelle", "sheep", "ram", "cow", "ox", "bull", "pig", "hog",
        "boar", "rabbit", "hare", "squirrel", "mouse", "rat", "hamster", "porcupine", "beaver", "bat",
        "bird", "owl", "parrot", "macaw", "cockatoo", "eagle", "vulture", "penguin", "duck", "goose",
        "swan", "chicken", "hen", "rooster", "turkey", "peacock", "ostrich", "flamingo", "heron", "stork",
        "fish", "shark", "ray", "salmon", "goldfish", "snake", "cobra", "python", "lizard", "iguana",
        "frog", "toad", "turtle", "terrapin", "crocodile", "alligator", "insect", "spider", "butterfly",
        "bee", "ant", "dragonfly", "grasshopper", "crab", "lobster", "scorpion", "snail", "slug", "worm",
        "kitten", "puppy", "sheepdog", "retriever", "terrier", "spaniel", "poodle", "collie", "husky",
        "malamute", "pug", "bulldog", "chihuahua", "dingo", "dhole", "hyena", "otter", "weasel", "mink",
        "skunk", "badger", "seal", "walrus", "dolphin", "whale",
    ]),
    ("plant", [
        "tree", "flower", "rose", "daisy", "orchid", "sunflower", "dandelion", "leaf", "fungus",
        "mushroom", "corn", "acorn", "buckeye", "rapeseed", "coral", "sea anemone", "vine", "brush",
        "pot", "pot plant", "bonsai", "cabbage", "broccoli", "cauliflower", "zucchini", "cucumber",
        "artichoke", "bell pepper", "cardoon", "hay",
    ]),
    ("food", [
        "pizza", "hamburger", "hotdog", "hot dog", "sandwich", "banana", "apple", "orange", "lemon",
        "pineapple", "strawberry", "fig", "pomegranate", "pretzel", "bagel", "bread", "dough", "ice cream",
        "cake", "chocolate", "egg", "cheese", "soup", "spaghetti", "burrito", "taco", "rice", "coffee",
        "espresso", "wine", "beer", "cocktail", "plate", "cup", "bowl",
    ]),
    ("furniture", [
        "chair", "table", "desk", "bed", "sofa", "couch", "cabinet", "bookcase", "wardrobe", "chest",
        "bench", "stool", "throne", "crib", "cradle", "rocking chair", "folding chair", "barber chair",
        "lamp", "chandelier", "mirror", "clock", "vase", "pillow", "quilt", "towel", "curtain",
    ]),
    ("instrument", [
        "guitar", "piano", "violin", "cello", "harp", "drum", "flute", "trumpet", "trombone", "horn",
        "saxophone", "oboe", "bassoon", "organ", "accordion", "banjo", "harmonica", "maraca", "marimba",
        "xylophone", "chime", "bell", "gong", "microphone", "loudspeaker",
    ]),
]


def category_for_label(label):
    s = " " + str(label).lower().replace(",", " ").replace("-", " ") + " "
    for cat, words in _CAT_KEYWORDS:
        for w in words:
            if (" " + w + " ") in s or (w in ("ball",) and " ball " in s):
                return cat
    return "object"


_PROP_LABEL_WORDS = (
    "gown", "hoopskirt", "overskirt", "sarong", "poncho", "abaya", "vestment", "kimono", "cardigan", "sweatshirt",
    "jersey", "suit", "cloak", "fur coat", "miniskirt", "bikini", "brassiere", "maillot", "swimming trunks", "wig",
    "mask", "crash helmet", "football helmet", "shower cap", "bonnet", "sombrero", "cowboy boot", "clog", "running shoe",
    "academic gown", "lab coat", "military uniform", "overskirt", "apron", "bib", "buckle", "handkerchief", "towel",
)


def _is_prop_label(label):
    s = " " + str(label).lower().replace(",", " ").replace("-", " ") + " "
    return any((" " + w + " ") in s for w in _PROP_LABEL_WORDS)


CATEGORIES = ["character", "animal", "ball", "vehicle", "plant", "food", "furniture", "instrument", "object"]


# ---------------------------------------------------------------- image helpers
def _resize_bilinear(arr, w, h):
    """arr HxW or HxWxC float32 -> w x h bilinear (PIL)."""
    if arr.ndim == 2:
        return np.asarray(Image.fromarray(arr.astype(np.float32), mode="F").resize((w, h), Image.BILINEAR), dtype=np.float32)
    out = []
    for c in range(arr.shape[2]):
        out.append(np.asarray(Image.fromarray(arr[:, :, c].astype(np.float32), mode="F").resize((w, h), Image.BILINEAR), dtype=np.float32))
    return np.stack(out, axis=2)


def _sigmoid(x):
    x = np.clip(x, -40.0, 40.0)
    return 1.0 / (1.0 + np.exp(-x))


def _row_runs(m):
    """[(y, xstart, xend), ...] foreground runs per row (row-major)."""
    runs = []
    for y in range(m.shape[0]):
        row = m[y]
        if not row.any():
            continue
        d = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        starts = np.nonzero(d == 1)[0]
        ends = np.nonzero(d == -1)[0]
        for s, e in zip(starts, ends):
            runs.append((y, int(s), int(e)))
    return runs


def _clean_mask(m):
    """Keep significant connected components (>=15% of largest, min 30px) and fill interior holes.

    SAM logits on flat/synthetic plates can contain speckles and pinholes; cleaning gives a solid object mask
    and stable perimeter/complexity metrics. Pure numpy + run-length union-find (fast at 2K/4K)."""
    h, w = m.shape
    fg = _row_runs(m)
    if not fg:
        return m
    n = len(fg)
    parent = list(range(n))
    area = [e - s for _, s, e in fg]
    rows = {}
    for i, (y, s, e) in enumerate(fg):
        rows.setdefault(y, []).append(i)

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri
            area[ri] += area[rj]

    for y in sorted(rows):
        if y + 1 not in rows:
            continue
        for i in rows[y]:
            _, s1, e1 = fg[i]
            for j in rows[y + 1]:
                _, s2, e2 = fg[j]
                if s1 < e2 and s2 < e1:
                    union(i, j)
    comps = {}
    for i in range(n):
        comps.setdefault(find(i), []).append(i)
    maxa = max(area[r] for r in comps)
    out = np.zeros((h, w), dtype=bool)
    for r, ids in comps.items():
        # always keep the largest component; keep sizeable secondary components (e.g. held props)
        if area[r] >= max(30, 0.15 * maxa):
            for i in ids:
                y, s, e = fg[i]
                out[y, s:e] = True
    # fill background components not connected to the frame border (holes)
    bg = _row_runs(~out)
    if not bg:
        return out
    m2 = len(bg)
    parent2 = list(range(m2))
    touch = [False] * m2
    rows2 = {}
    for i, (y, s, e) in enumerate(bg):
        rows2.setdefault(y, []).append(i)
        if y == 0 or y == h - 1 or s == 0 or e == w:
            touch[i] = True

    def find2(i):
        while parent2[i] != i:
            parent2[i] = parent2[parent2[i]]
            i = parent2[i]
        return i

    def union2(i, j):
        ri, rj = find2(i), find2(j)
        if ri != rj:
            parent2[rj] = ri

    for y in sorted(rows2):
        if y + 1 not in rows2:
            continue
        for i in rows2[y]:
            _, s1, e1 = bg[i]
            for j in rows2[y + 1]:
                _, s2, e2 = bg[j]
                if s1 < e2 and s2 < e1:
                    union2(i, j)
    touch_root = set()
    for i in range(m2):
        if touch[i]:
            touch_root.add(find2(i))
    for i in range(m2):
        if find2(i) not in touch_root:
            y, s, e = bg[i]
            out[y, s:e] = True
    return out


def _mask_metrics(mask_bool, rgb_u8):
    """mask_bool HxW bool; rgb_u8 HxWx3 uint8. Returns compact planner metrics."""
    h, w = mask_bool.shape
    area = int(mask_bool.sum())
    area_frac = float(area) / float(w * h)
    ys, xs = np.nonzero(mask_bool)
    if area == 0 or len(xs) == 0:
        return {"area_frac": 0.0, "bbox": [0, 0, 0, 0], "complexity": 0.0, "border_touch": 0.0, "edge_grad": 0.0,
                "edge_texture": 0.0, "components_proxy": 0.0, "size": [int(w), int(h)], "thin_score": 0.0,
                "edge_align": 0.0, "soft_edge": 0.0, "hole_count": 0, "hole_frac": 0.0, "speck_count": 0}
    bbox = [float(xs.min()) / w, float(ys.min()) / h, float(xs.max() + 1) / w, float(ys.max() + 1) / h]
    # image border pixels that belong to the mask (fraction) - background masks touch all borders
    border = np.concatenate([mask_bool[0, :], mask_bool[-1, :], mask_bool[:, 0], mask_bool[:, -1]])
    border_touch = float(border.mean())
    # downsample to <= 768 for fast metrics
    scale = min(1.0, 768.0 / float(max(w, h)))
    if scale < 1.0:
        nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
        mi = Image.fromarray((mask_bool.astype(np.uint8) * 255)).resize((nw, nh), Image.NEAREST)
        # median 5 at the working scale removes pixel-level SAM edge roughness before perimeter/complexity metrics
        mi = mi.filter(ImageFilter.MedianFilter(5))
        m = np.asarray(mi) > 127
        img = np.asarray(Image.fromarray(rgb_u8).resize((nw, nh), Image.BILINEAR), dtype=np.float32) / 255.0
    else:
        mi = Image.fromarray((mask_bool.astype(np.uint8) * 255))
        m = np.asarray(mi) > 127
        img = rgb_u8.astype(np.float32) / 255.0
    mh, mw = m.shape
    pad = np.pad(m.astype(np.uint8), 1, mode="constant", constant_values=0)
    up, dn, lf, rt = pad[:-2, 1:-1], pad[2:, 1:-1], pad[1:-1, :-2], pad[1:-1, 2:]
    boundary = (m & ~((up > 0) & (dn > 0) & (lf > 0) & (rt > 0)))
    # exact exposed-edge perimeter (pixel units): transitions between foreground/background incl. frame border
    horiz = int(np.count_nonzero(m[:, 1:] != m[:, :-1]) + int(m[:, 0].sum()) + int(m[:, -1].sum()))
    vert = int(np.count_nonzero(m[1:, :] != m[:-1, :]) + int(m[0, :].sum()) + int(m[-1, :].sum()))
    perim = float(horiz + vert)
    ma = float(max(1, int(m.sum())))
    # perimeter^2 / (4*pi*area): 1.0 for a perfect disk, higher for thin / irregular shapes
    complexity = (perim * perim) / (4.0 * math.pi * ma) if perim > 0 else 0.0
    gray = 0.299 * img[:, :, 0] + 0.587 * img[:, :, 1] + 0.114 * img[:, :, 2]
    gy, gx = np.gradient(gray)
    grad = np.sqrt(gx * gx + gy * gy)
    band = boundary.copy()
    # 2-pixel boundary band (inside + outside)
    bpad = np.pad(boundary.astype(np.uint8), 2, mode="constant", constant_values=0)
    band = np.zeros_like(boundary)
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            if abs(dy) + abs(dx) <= 2:
                band |= bpad[2 + dy:2 + dy + mh, 2 + dx:2 + dx + mw] > 0
    vals = grad[band]
    edge_grad = float(vals.mean()) if vals.size else 0.0
    edge_texture = float(vals.std()) if vals.size else 0.0
    # proxy for many tiny components: fraction of boundary pixels relative to area perimeter at this scale
    tiny_proxy = float(perim / math.sqrt(ma)) if ma > 0 else 0.0
    # --- planner extras (cheap numpy, working scale) ---
    # thin-structure score: fraction of the mask that does not survive 3 binary erosions (wires / hair / foliage)
    er = m
    for _ in range(3):
        p = np.pad(er, 1, mode="constant", constant_values=False)
        er = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    survive = float(er.sum()) / max(1.0, ma)
    thin_score = float(np.clip(1.0 - survive, 0.0, 1.0))
    # edge alignment: boundary gradient vs a nearby ring gradient (matte edge sitting on real image edges)
    edge_band = boundary
    ring = np.zeros_like(boundary)
    pm = np.pad(m, 3, mode="constant", constant_values=False)
    for dy in range(-3, 4):
        for dx in range(-3, 4):
            if abs(dx) <= 1 and abs(dy) <= 1:
                continue
            shifted = pm[3 + dy:3 + dy + mh, 3 + dx:3 + dx + mw]
            ring |= (m != shifted) & ~edge_band
    ring2 = ring & ~edge_band
    g_edge = float(grad[edge_band].mean()) if edge_band.any() else 0.0
    g_ring = float(grad[ring2].mean()) if ring2.any() else 0.0
    edge_align = float(np.clip((g_edge - g_ring) / (g_edge + g_ring + 0.02), -1.0, 1.0))
    soft_edge = float(np.clip(edge_texture * 8.0, 0.0, 1.0))
    # enclosed holes / tiny specks on the working-scale mask (after median)
    hole_count, hole_frac = _hole_stats(m)
    speck_count = _speck_stats(m)
    return {
        "area_frac": round(area_frac, 5),
        "bbox": [round(v, 4) for v in bbox],
        "complexity": round(float(complexity), 3),
        "border_touch": round(border_touch, 4),
        "edge_grad": round(edge_grad, 4),
        "edge_texture": round(edge_texture, 4),
        "perim_sqrt_area": round(tiny_proxy, 3),
        "size": [int(w), int(h)],
        "thin_score": round(thin_score, 4),
        "edge_align": round(edge_align, 4),
        "soft_edge": round(soft_edge, 4),
        "hole_count": int(hole_count),
        "hole_frac": round(float(hole_frac), 5),
        "speck_count": int(speck_count),
    }


def _run_components(mask_bool):
    """Connected-component stats for a 2D bool mask via row-run union-find.

    Returns list of dicts: {area, touch: bool}; touch = component reaches the frame border."""
    h, w = mask_bool.shape
    runs = _row_runs(mask_bool)
    if not runs:
        return []
    n = len(runs)
    parent = list(range(n))
    rows = {}
    touch = [False] * n
    for i, (y, s, e) in enumerate(runs):
        rows.setdefault(y, []).append(i)
        if y == 0 or y == h - 1 or s == 0 or e == w:
            touch[i] = True

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for y in sorted(rows):
        if y + 1 not in rows:
            continue
        for i in rows[y]:
            _, s1, e1 = runs[i]
            for j in rows[y + 1]:
                _, s2, e2 = runs[j]
                if s1 < e2 and s2 < e1:
                    ri, rj = find(i), find(j)
                    if ri != rj:
                        parent[rj] = ri
                        touch[ri] = touch[ri] or touch[rj]
    comps = {}
    for i, (y, s, e) in enumerate(runs):
        r = find(i)
        c = comps.setdefault(r, {"area": 0, "touch": False})
        c["area"] += (e - s)
        c["touch"] = c["touch"] or touch[i]
    return list(comps.values())


def _hole_stats(m):
    """Enclosed background components (holes) in a working-scale bool mask: (count, area fraction)."""
    bg = ~m
    if not bg.any() or bg.all():
        return 0, 0.0
    comps = _run_components(bg)
    holes = [c for c in comps if not c["touch"]]
    if not holes:
        return 0, 0.0
    return len(holes), float(sum(c["area"] for c in holes)) / float(max(1, m.shape[0] * m.shape[1]))


def _speck_stats(m):
    """Count small foreground components (under 0.5% of the mask area, min 4px) on a working-scale mask."""
    comps = _run_components(m)
    if not comps:
        return 0
    total = sum(c["area"] for c in comps)
    lim = max(4.0, 0.005 * max(1, total))
    return int(sum(1 for c in comps if c["area"] < lim))


def _empty_chroma_info(**kw):
    d = {"green_screen": False, "detected": False, "key": None, "fraction": 0.0, "border_fraction": 0.0,
         "largest_component": 0.0, "sides": 0, "confidence": 0.0, "median_rgb": [0.0, 0.0, 0.0],
         "method": "chroma-region"}
    d.update(kw)
    return d


def _detect_green_screen(rgb_u8):
    """Detect a green/blue/cyan chroma-key background region (whole-frame, region based).

    Two colour profiles are evaluated per frame:
      * general: large/saturated green or blue screen regions (existing rules);
      * pale backdrop: a bright, moderately saturated pale blue/green screen (e.g. a painted backdrop
        visible through an opening or behind an actor in flat/log plates). It uses strict colour
        thresholds (sat >= 0.14, excess >= 0.04, val >= 0.35) so grey-blue clothing/hats are ignored,
        and accepts a small coherent component touching the frame border down to ~0.1% coverage.
    The result drives the Selector question and the automatic keying-range scan; the artist always decides.
    """
    try:
        h, w = rgb_u8.shape[:2]
        if h < 8 or w < 8:
            return _empty_chroma_info()
        # work on a <=640px preview: fast on 6K plates
        sc = min(1.0, 640.0 / float(max(h, w)))
        if sc < 0.999:
            im = Image.fromarray(rgb_u8).resize((max(16, int(round(w * sc))), max(16, int(round(h * sc)))), Image.BILINEAR)
            a = np.asarray(im, dtype=np.float32) / 255.0
        else:
            a = rgb_u8.astype(np.float32) / 255.0
        hh, ww = a.shape[:2]
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        mx = a.max(axis=2)
        mn = a.min(axis=2)
        delta = mx - mn
        sat = np.where(mx > 1e-4, delta / (mx + 1e-4), 0.0)
        val = mx
        hue = np.zeros_like(mx)
        nz = delta > 1e-4
        rm = nz & (mx == r)
        gm = nz & (mx == g) & ~rm
        bm = nz & (mx == b) & ~rm & ~gm
        with np.errstate(divide="ignore", invalid="ignore"):
            hue[rm] = ((g[rm] - b[rm]) / delta[rm]) % 6.0
            hue[gm] = ((b[gm] - r[gm]) / delta[gm]) + 2.0
            hue[bm] = ((r[bm] - g[bm]) / delta[bm]) + 4.0
        hue *= 60.0
        # ignore near-black letterbox / crushed shadows
        valid = val > 0.07
        vcount = int(valid.sum())
        if vcount < 0.08 * hh * ww:
            return _empty_chroma_info()
        sv = sat[valid & (val > 0.12)]
        if sv.size == 0:
            return _empty_chroma_info()
        # adaptive saturation floor relative to this image's own saturation (handles washed/log-like plates)
        sat_p85 = float(np.percentile(sv, 85))
        sat_floor = max(0.075, min(0.20, 0.30 * sat_p85))
        g_ex = g - np.maximum(r, b)
        b_ex = b - np.maximum(r, g)
        bw = max(2, int(round(min(hh, ww) * 0.05)))
        border = np.zeros((hh, ww), dtype=bool)
        border[:bw, :] = True; border[-bw:, :] = True; border[:, :bw] = True; border[:, -bw:] = True
        side_slices = [(slice(0, bw), slice(None)), (slice(hh - bw, hh), slice(None)),
                       (slice(None), slice(0, bw)), (slice(None), slice(ww - bw, ww))]
        gray = 0.299 * r + 0.587 * g + 0.114 * b
        gy, gx = np.gradient(gray)
        grad = np.sqrt(gx * gx + gy * gy)
        g_mean_all = float(grad[valid].mean()) if valid.any() else 0.0
        border_valid = int((border & valid).sum())
        med_all = np.median(a[valid], axis=0)

        def _mask_stats(mask, kind):
            try:
                mi = Image.fromarray((mask.astype(np.uint8) * 255))
                mi = mi.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(3))
                mc = np.asarray(mi) > 127
            except Exception:
                mc = mask
            if int(mc.sum()) == 0:
                return None
            comps = _run_components(mc)
            if not comps:
                return None
            big = max(comps, key=lambda c: c["area"])
            largest = big["area"]
            largest_touch = bool(big.get("touch"))
            frac_cov = float(mc.sum()) / float(vcount)
            frac_frame = float(mc.sum()) / float(hh * ww)
            largest_frac = float(largest) / float(vcount)
            border_frac = float((border & mc & valid).sum()) / float(max(1, border_valid))
            sides_hit = 0
            for s in side_slices:
                sb = valid[s]
                nvalid = int(sb.sum())
                if nvalid < 4:
                    continue
                ntot = int(sb.size)
                hit = int((mc[s] & sb).sum())
                if hit / float(max(1, ntot)) >= 0.20:
                    sides_hit += 1
            gm = float(grad[mc].mean()) if mc.any() else g_mean_all
            uniform = 1.0 if g_mean_all <= 1e-5 else float(np.clip(1.0 - (gm / g_mean_all) * 0.35, 0.0, 1.0))
            med = np.median(a[mc], axis=0)
            med_max = float(med.max()); med_min = float(med.min())
            med_sat = (med_max - med_min) / (med_max + 1e-4)
            med_val = med_max
            conf = float(np.clip(
                0.42 * min(1.0, frac_cov / 0.45) +
                0.26 * min(1.0, largest_frac / 0.35) +
                0.22 * min(1.0, border_frac / 0.60) +
                0.10 * uniform, 0.0, 1.0))
            return {"key": kind, "detected": False, "fraction": round(frac_cov, 3),
                    "fraction_frame": round(frac_frame, 3), "border_fraction": round(border_frac, 3),
                    "largest_component": round(largest_frac, 3), "sides": int(sides_hit),
                    "confidence": round(conf, 3), "median_rgb": [round(float(x), 3) for x in med],
                    "_frac": frac_cov, "_largest": largest_frac, "_border": border_frac,
                    "_conf": conf, "_med_sat": med_sat, "_med_val": med_val, "_touch": largest_touch}

        def candidate(kind):
            if kind == "green":
                hm = (hue >= 62.0) & (hue <= 178.0)
                ex_arr = g_ex
            else:
                hm = (hue >= 172.0) & (hue <= 268.0)
                ex_arr = b_ex
            out = []
            # profile 1: general screen detection (large coherent region; existing rules)
            m_gen = valid & hm & (sat >= sat_floor) & (ex_arr >= 0.012)
            if int(m_gen.sum()) >= 0.05 * vcount:
                st = _mask_stats(m_gen, kind)
                if st is not None:
                    detect = ((st["_frac"] >= 0.17 and st["_largest"] >= 0.12 and (st["_border"] >= 0.18 or st["sides"] >= 2)) or
                              (st["_frac"] >= 0.30 and st["_largest"] >= 0.24 and st["_border"] >= 0.08))
                    st["detected"] = bool(detect)
                    st["_profile"] = "general"
                    out.append(st)
            # profile 2: pale backdrop (strict colour signature; small edge-touching region allowed)
            m_pale = valid & hm & (sat >= 0.14) & (ex_arr >= 0.04) & (val >= 0.35)
            if int(m_pale.sum()) > 0:
                sp = _mask_stats(m_pale, kind)
                if sp is not None:
                    pale_ok = (0.12 <= sp["_med_sat"] <= 0.50) and (sp["_med_val"] >= 0.45)
                    ratio_ok = sp["_largest"] >= 0.35 * max(sp["_frac"], 1e-9)
                    detect_p = bool(pale_ok and sp["_touch"] and ratio_ok and
                                    sp["_frac"] >= 0.0008 and sp["_largest"] >= 0.0007)
                    sp["detected"] = detect_p
                    sp["_profile"] = "pale"
                    out.append(sp)
            return out

        cands = candidate("green") + candidate("blue")
        if not cands:
            return _empty_chroma_info(median_rgb=[round(float(x), 3) for x in med_all])
        # prefer a detected pale-backdrop profile (its strict mask excludes grey-blue clothing/hats),
        # then any detected general profile, then the highest-confidence candidate for diagnostics
        def _rank(c):
            return (1 if c["detected"] else 0,
                    1 if (c["detected"] and c.get("_profile") == "pale") else 0,
                    c["_conf"])
        best = max(cands, key=_rank)
        base = {k: v for k, v in best.items() if not k.startswith("_")}
        if best["detected"]:
            base["profile"] = str(best.get("_profile") or "general")
            return _empty_chroma_info(green_screen=True, **base)
        base["key"] = None
        base["detected"] = False
        base["fraction"] = 0.0
        base["candidate_key"] = best["key"]
        return _empty_chroma_info(**base)
    except Exception:
        return _empty_chroma_info()


# ---------------------------------------------------------------- foreground hint
def _label_components_map(mask_bool):
    """4-connected component labels + stats (area, touch border) using row runs (fast in pure numpy)."""
    h, w = mask_bool.shape
    runs = _row_runs(mask_bool)
    n = len(runs)
    if n == 0:
        return np.full((h, w), -1, dtype=np.int32), []
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    rows = {}
    for i, (y, _s, _e) in enumerate(runs):
        rows.setdefault(y, []).append(i)

    def union(i, j):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    for y, ids in rows.items():
        if y + 1 not in rows:
            continue
        for i in ids:
            _, s1, e1 = runs[i]
            for j in rows[y + 1]:
                _, s2, e2 = runs[j]
                if s1 < e2 and s2 < e1:
                    union(i, j)
    root_to_idx = {}
    comps = []
    run_comp = [0] * n
    for i, (y, s, e) in enumerate(runs):
        r = find(i)
        ci = root_to_idx.get(r)
        if ci is None:
            ci = len(comps)
            root_to_idx[r] = ci
            comps.append({"area": 0, "touch": False})
        run_comp[i] = ci
        c = comps[ci]
        c["area"] += int(e - s)
        if y == 0 or y == h - 1 or s == 0 or e == w:
            c["touch"] = True
    lab = np.full((h, w), -1, dtype=np.int32)
    for i, (y, s, e) in enumerate(runs):
        lab[y, s:e] = run_comp[i]
    return lab, comps


def _foreground_hint_mask(rgb_u8, sam_masks=None):
    """Rough full-foreground hint for keying: chroma screen foreground + object-verified reflections.

    Base foreground = the same per-frame chroma screen foreground used by the chroma hint (all coherent screen-coloured
    components are background). A screen-coloured component is added back to foreground ONLY when it lies inside /
    overlaps a foreground object mask (SAM proposal that is not itself mostly screen) - e.g. a blue-screen reflection
    on a door panel. Smaller screen-coloured components with no foreground-object evidence stay background/screen.
    Returns (foreground_bool_fullres, protect_bool_fullres, meta dict).
    """
    h, w = rgb_u8.shape[:2]
    info = _detect_green_screen(rgb_u8)
    empty = np.zeros((h, w), dtype=bool)
    if not info.get("green_screen"):
        return np.ones((h, w), dtype=bool), empty, {
            "foreground_frac": 1.0, "screen_frac": 0.0, "chroma_foreground_frac": 1.0,
            "reflection_fixed_frac": 0.0, "sam_protected_frac": 0.0, "profile": "none",
            "screen_key": None, "components": 0, "screen_components": 0, "sam_masks_used": 0,
            "protected_components": 0,
        }
    sc = min(1.0, 640.0 / float(max(h, w)))
    if sc < 0.999:
        im = Image.fromarray(rgb_u8).resize(
            (max(16, int(round(w * sc))), max(16, int(round(h * sc)))), Image.BILINEAR)
        a = np.asarray(im, dtype=np.float32) / 255.0
    else:
        a = rgb_u8.astype(np.float32) / 255.0
    hh, ww = a.shape[:2]
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    delta = mx - mn
    sat = np.where(mx > 1e-4, delta / (mx + 1e-4), 0.0)
    val = mx
    hue = np.zeros_like(mx)
    nz = delta > 1e-4
    rm = nz & (mx == r)
    gm = nz & (mx == g) & ~rm
    bm = nz & (mx == b) & ~rm & ~gm
    with np.errstate(divide="ignore", invalid="ignore"):
        hue[rm] = ((g[rm] - b[rm]) / delta[rm]) % 6.0
        hue[gm] = ((b[gm] - r[gm]) / delta[gm]) + 2.0
        hue[bm] = ((r[bm] - g[bm]) / delta[bm]) + 4.0
    hue *= 60.0
    valid = val > 0.07
    vcount = int(valid.sum())
    sv = sat[valid & (val > 0.12)]
    sat_p85 = float(np.percentile(sv, 85)) if sv.size else 0.0
    sat_floor = max(0.075, min(0.20, 0.30 * sat_p85))
    kind = str(info.get("key") or info.get("candidate_key") or "blue")
    if kind == "green":
        hm = (hue >= 62.0) & (hue <= 178.0)
        ex = g - np.maximum(r, b)
    else:
        hm = (hue >= 172.0) & (hue <= 268.0)
        ex = b - np.maximum(r, g)
    pale = str(info.get("profile") or "").lower() == "pale"
    if pale:
        mk = valid & hm & (sat >= 0.14) & (ex >= 0.04) & (val >= 0.35)
    else:
        mk = valid & hm & (sat >= sat_floor) & (ex >= 0.012)
    mi = Image.fromarray((mk.astype(np.uint8) * 255))
    mi = mi.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(3))
    mc = np.asarray(mi) > 127
    lab, comps = _label_components_map(mc)
    if not comps:
        return np.ones((h, w), dtype=bool), empty, {
            "foreground_frac": 1.0, "screen_frac": 0.0, "chroma_foreground_frac": 1.0,
            "reflection_fixed_frac": 0.0, "sam_protected_frac": 0.0, "profile": info.get("profile") or "general",
            "screen_key": kind, "components": 0, "screen_components": 0, "sam_masks_used": 0,
            "protected_components": 0,
        }
    keep_chroma = [False] * len(comps)
    for idx, c in enumerate(comps):
        area = int(c["area"])
        touch = bool(c["touch"])
        if pale:
            chroma_cond = (touch and area >= 0.0005 * vcount) or (area >= 0.05 * vcount)
        else:
            chroma_cond = touch or (area >= 0.08 * vcount)
        keep_chroma[idx] = bool(chroma_cond)
    keep_arr = np.array(keep_chroma, dtype=bool)
    chroma_screen_prev = (lab >= 0) & keep_arr[np.maximum(lab, 0)]
    chroma_screen_full = _resize_bilinear(chroma_screen_prev.astype(np.float32), w, h) > 0.5
    base_fg = ~chroma_screen_full
    # foreground objects from SAM proposals: any proposal that is not mostly screen colour (screen-region proposals
    # such as cand_02 in the real shot are 95-100% screen and excluded here).
    largest_idx = max(range(len(comps)), key=lambda i: int(comps[i]["area"]))
    fg_obj_prev = np.zeros((hh, ww), dtype=bool)
    fg_props = []
    used_sam = 0
    for m in (sam_masks or []):
        if m is None or getattr(m, "shape", None) != (h, w):
            continue
        if int(m.sum()) <= 0:
            continue
        mp = np.asarray(Image.fromarray((m.astype(np.uint8) * 255)).resize((ww, hh), Image.NEAREST)) > 127
        area_p = int(mp.sum())
        if area_p < max(8, int(0.0005 * ww * hh)):
            continue
        overlap = float((mp & chroma_screen_prev).sum()) / float(area_p)
        if overlap < 0.85:
            fg_obj_prev |= mp
            fg_props.append((mp, float(area_p) / float(ww * hh)))
            used_sam += 1
    # Never protect the largest screen component (main backdrop). Any smaller screen-coloured component (even one
    # larger than half the main backdrop, e.g. the door reflection on a close shot) is protected only when a
    # foreground-object SAM proposal actually overlaps it (e.g. a reflection on a door); real screen seen through
    # gaps (no foreground-object evidence) stays background.
    protected_prev = np.zeros((hh, ww), dtype=bool)
    protect_obj_prev = np.zeros((hh, ww), dtype=bool)
    protected_comps = 0
    object_added = False
    if used_sam and fg_obj_prev.any():
        for idx in range(len(comps)):
            if idx == largest_idx or not keep_chroma[idx]:
                continue
            cm = (lab == idx) & chroma_screen_prev
            area_c = int(cm.sum())
            if area_c <= 0:
                continue
            cov = float((cm & fg_obj_prev).sum()) / float(area_c)
            if cov >= 0.25:
                protected_prev |= cm
                protected_comps += 1
                # track the covering foreground object (small proposals only) plus the protected component pixels
                # so the engine hint covers the whole reflection region when the object mask has a hole in it.
                for mp, ap in fg_props:
                    if ap <= 0.20 and float((cm & mp).sum()) / float(area_c) >= 0.25:
                        protect_obj_prev |= mp
                        object_added = True
                protect_obj_prev |= cm
    protected_full = _resize_bilinear(protected_prev.astype(np.float32), w, h) > 0.5
    protect_full = _resize_bilinear(protect_obj_prev.astype(np.float32), w, h) > 0.5
    protect_kind = "object" if object_added else ("component" if protected_comps else "none")
    fg = base_fg | protected_full
    meta = {
        "foreground_frac": round(float(fg.mean()), 5),
        "screen_frac": round(float(1.0 - fg.mean()), 5),
        "chroma_foreground_frac": round(float(base_fg.mean()), 5),
        "reflection_fixed_frac": round(float(protected_full.mean()), 5),
        "sam_protected_frac": round(float(protected_full.mean()), 5),
        "protect_mask_frac": round(float(protect_full.mean()), 5),
        "protect_kind": protect_kind,
        "profile": str(info.get("profile") or "general"),
        "screen_key": kind,
        "components": len(comps),
        "screen_components": int(sum(1 for x in keep_chroma if x)),
        "sam_masks_used": int(used_sam),
        "protected_components": int(protected_comps),
    }
    return fg, protect_full, meta


# ---------------------------------------------------------------- helper state
class Analysis:
    def __init__(self):
        self.sessions_ready = False
        self.enc = None
        self.inter = None
        self.cls = None
        self.labels = []
        self.classifier_ok = False
        self.providers = []
        self.image = None          # PIL RGB
        self.rgb_u8 = None         # HxWx3 uint8
        self.w = 0
        self.h = 0
        self.feats = None          # encoder outputs [lowres, hires2, hires4]
        self.models_dir = ""
        self.out_dir = ""
        self.seg_counter = 0
        self.foreground_counter = 0
        self.foreground_mask = None
        self.img_path = ""
        self.load_ms = 0.0
        self.encoder_ms = 0.0
        self._sess_opts = None
        self._cuda_ok = False

    def _session_options(self):
        if self._sess_opts is None:
            so = ort.SessionOptions()
            so.log_severity_level = 3
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._sess_opts = so
        return self._sess_opts

    def _providers(self, use_cuda, want_cuda_primary=True):
        if not use_cuda:
            return ["CPUExecutionProvider"]
        # CUDA first (if the provider DLLs + CUDA runtime are reachable), CPU fallback
        return [("CUDAExecutionProvider", {"device_id": 0}), "CPUExecutionProvider"]

    def _ensure_sessions(self, use_cuda):
        if self.sessions_ready:
            return
        if ort is None:
            raise RuntimeError("onnxruntime is not available: " + _ORT_IMPORT_ERROR)
        sam_dir = os.path.join(self.models_dir, "sam31", "onnx")
        enc_path = os.path.join(sam_dir, "encoder-fp16-1008.onnx")
        int_path = os.path.join(sam_dir, "interactive-1008.onnx")
        if not os.path.isfile(enc_path):
            raise RuntimeError("SAM 3.1 encoder model not found: " + enc_path)
        if not os.path.isfile(int_path):
            raise RuntimeError("SAM 3.1 interactive model not found: " + int_path)
        t0 = time.time()
        so = self._session_options()
        providers = self._providers(use_cuda)
        self.enc = ort.InferenceSession(enc_path, sess_options=so, providers=providers)
        self.inter = ort.InferenceSession(int_path, sess_options=so, providers=providers)
        self.providers = self.enc.get_providers()
        self._cuda_ok = "CUDAExecutionProvider" in self.providers
        self.load_ms = (time.time() - t0) * 1000.0
        self._load_classifier()
        self.sessions_ready = True

    def _load_classifier(self):
        self.cls = None
        self.classifier_ok = False
        cdir = os.path.join(self.models_dir, "classifier")
        mp = os.path.join(cdir, "mobilenet_v3_small.onnx")
        lp = os.path.join(cdir, "imagenet_labels.json")
        if not (os.path.isfile(mp) and os.path.isfile(lp)):
            return
        try:
            with open(lp, "r", encoding="utf-8-sig") as f:
                meta = json.load(f)
            self.labels = list(meta.get("labels", []))
            if not self.labels:
                self.classifier_ok = False
                return
            so = self._session_options()
            self.cls = ort.InferenceSession(mp, sess_options=so, providers=["CPUExecutionProvider"])
            self.classifier_ok = True
        except Exception:
            self.cls = None
            self.classifier_ok = False

    def init_image(self, image_path, models_dir, out_dir, use_cuda=True):
        changed_models = bool(self.models_dir) and os.path.normcase(os.path.abspath(models_dir)) != os.path.normcase(os.path.abspath(self.models_dir))
        self.models_dir = models_dir
        if changed_models and self.sessions_ready:
            self._load_classifier()
        self.out_dir = out_dir
        os.makedirs(self.out_dir, exist_ok=True)
        self._ensure_sessions(use_cuda)
        t0 = time.time()
        im = Image.open(image_path).convert("RGB")
        self.image = im
        self.rgb_u8 = np.asarray(im, dtype=np.uint8)
        self.h, self.w = self.rgb_u8.shape[:2]
        self.img_path = image_path
        # encoder input: bilinear 1008x1008 RGB*255
        x = np.asarray(im.resize((1008, 1008), Image.BILINEAR), dtype=np.float32) / 255.0
        x = np.transpose(x, (2, 0, 1))[None, :, :, :] * 255.0
        x = np.ascontiguousarray(x, dtype=np.float32)
        self.feats = self.enc.run(None, {self.enc.get_inputs()[0].name: x})
        self.encoder_ms = (time.time() - t0) * 1000.0
        gs = _detect_green_screen(self.rgb_u8)
        return {
            "ok": True, "width": self.w, "height": self.h, "green_screen": gs,
            "providers": self.providers, "classifier": self.classifier_ok,
            "load_ms": round(self.load_ms, 1), "encoder_ms": round(self.encoder_ms, 1),
        }

    def _interactive_raw(self, points=None, box=None):
        """Returns the 4 SAM mask candidates [(mask_bool, iou_score), ...] for one prompt."""
        e = []
        for p in (points or []):
            x, y, lab = p
            e.append((float(x), float(y), 1 if lab != 0 else 0))
        if box is not None:
            x1, y1, x2, y2 = [float(v) for v in box]
            e.append((x1, y1, 2))
            e.append((x2, y2, 3))
        e.append((0.0, 0.0, 4))   # terminator
        n = len(e)
        coords = np.zeros((1, n, 2), dtype=np.float32)
        types = np.zeros((1, n, 5), dtype=np.float32)
        for i, (x, y, t) in enumerate(e):
            coords[0, i, 0] = np.clip(x, 0.0, 1.0)
            coords[0, i, 1] = np.clip(y, 0.0, 1.0)
            types[0, i, t] = 1.0
        feeds = {}
        names = [i.name for i in self.inter.get_inputs()]
        vals = list(self.feats) + [coords, types]
        for nm, v in zip(names, vals):
            feeds[nm] = v
        out = self.inter.run(None, feeds)
        masks, ious = out[0], out[1]
        ious = np.asarray(ious).reshape(-1)
        res = []
        for k in range(min(4, masks.shape[1], ious.size)):
            logits = masks[0, k].astype(np.float32)
            up = _resize_bilinear(logits, self.w, self.h)
            m = up > 0.0
            res.append((m, float(ious[k])))
        return res

    def _rank_candidates(self, cands):
        """Filter out whole-frame/background masks and rank SAM's 4 candidates (best first).

        Returns [(rank, mask_bool, iou_score), ...]; empty if every candidate looks like background."""
        wh = float(self.w * self.h)
        ranked = []
        for m, sc in cands:
            area = float(m.sum()) / wh
            border = np.concatenate([m[0, :], m[-1, :], m[:, 0], m[:, -1]])
            bt = float(border.mean())
            if area < 0.001 or area > 0.88 or bt > 0.60:
                continue   # background / whole-frame / border-spanning candidate
            # prefer object-sized masks with a good IoU score; strongly penalise near-whole-frame and border-hugging masks
            rank = float(sc)
            if area > 0.50:
                rank -= (area - 0.50) * 1.8
            if bt > 0.25:
                rank -= (bt - 0.25) * 1.2
            ranked.append((rank, m, float(sc)))
        ranked.sort(key=lambda t: -t[0])
        return ranked

    def _interactive(self, points=None, box=None):
        """Pick the best object-like mask out of SAM's 4 candidates (reject whole-frame/background masks)."""
        cands = self._interactive_raw(points=points, box=box)
        if not cands:
            raise RuntimeError("SAM returned no masks")
        ranked = self._rank_candidates(cands)
        if not ranked:
            m, sc = max(cands, key=lambda t: t[1])
            return _clean_mask(m), float(sc)
        return _clean_mask(ranked[0][1]), ranked[0][2]

    def _interactive_candidates(self, points=None, box=None, max_n=4):
        """All distinct viable SAM mask levels for one prompt (cleaned, best first).

        A single click often yields several levels (part, whole object, ...); the Selector adds the best
        one and offers the rest as alternatives so the artist can swap to the whole object in one click."""
        cands = self._interactive_raw(points=points, box=box)
        if not cands:
            raise RuntimeError("SAM returned no masks")
        ranked = self._rank_candidates(cands)
        picks = [(m, sc) for _rank, m, sc in ranked]
        if not picks:
            m, sc = max(cands, key=lambda t: t[1])
            picks = [(m, float(sc))]
        out = []
        small_prev = []
        ds = 96
        for m_raw, sc in picks:
            m = _clean_mask(m_raw)
            if int(m.sum()) == 0:
                continue
            small = np.asarray(Image.fromarray(m.astype(np.uint8) * 255).resize((ds, ds), Image.NEAREST)) > 127
            dup = False
            for prev in small_prev:
                inter = int(np.logical_and(small, prev).sum())
                union = int(np.logical_or(small, prev).sum())
                if union > 0 and inter / float(union) > 0.85:
                    dup = True
                    break
            if dup:
                continue
            small_prev.append(small)
            out.append((m, sc))
            if len(out) >= int(max_n):
                break
        return out

    def _save_mask(self, mask_bool, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        arr = (mask_bool.astype(np.uint8) * 255)
        Image.fromarray(arr, mode="L").save(path, optimize=False)

    def classify_mask(self, mask_bool):
        if not self.classifier_ok or self.cls is None or self.image is None:
            return {"label": "object", "detected_label": "object", "category": "object", "confidence": 0.0, "top": []}
        ys, xs = np.nonzero(mask_bool)
        if len(xs) == 0:
            return {"label": "object", "detected_label": "empty", "category": "object", "confidence": 0.0, "top": []}
        h, w = mask_bool.shape
        x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
        # small margin around the object, clamped to the frame
        mx, my = int((x1 - x0) * 0.05), int((y1 - y0) * 0.05)
        x0, x1 = max(0, x0 - mx), min(w, x1 + mx)
        y0, y1 = max(0, y0 - my), min(h, y1 + my)
        crop = self.rgb_u8[y0:y1, x0:x1].astype(np.float32).copy()
        mc = mask_bool[y0:y1, x0:x1]
        # black background makes the classifier focus on the masked object (validated: bus crop -> minibus 0.76; median-border fill was poor)
        crop[~mc] = 0.0
        im = Image.fromarray(np.clip(crop, 0, 255).astype(np.uint8), mode="RGB").resize((224, 224), Image.BILINEAR)
        arr = np.asarray(im, dtype=np.float32) / 255.0
        arr = (arr - MEAN) / STD
        x = np.ascontiguousarray(np.transpose(arr, (2, 0, 1))[None, :, :, :], dtype=np.float32)
        logits = self.cls.run(None, {self.cls.get_inputs()[0].name: x})[0].reshape(-1)
        e = np.exp(logits - logits.max())
        probs = e / e.sum()
        top_idx = np.argsort(-probs)[:3]
        top = []
        for idx in top_idx:
            lab = self.labels[int(idx)] if int(idx) < len(self.labels) else str(idx)
            top.append({"label": lab, "confidence": round(float(probs[int(idx)]), 4), "category": category_for_label(lab)})
        best = top[0]
        raw_label = str(best["label"])
        raw_cat = best["category"]
        cat = raw_cat
        if cat == "object":
            # fall back to a top-3 category if the top-1 label is unmapped
            for t in top:
                if t["category"] != "object":
                    cat = t["category"]
                    break
        # very low confidence labels are unreliable (e.g. synthetic/flat plates) -> let geometry metrics drive planning
        low_conf = best["confidence"] < 0.25
        if low_conf:
            cat = "object"
        # Friendly visible label: clothing/accessory ImageNet classes are poor names for a person/animal mask
        friendly = raw_label
        if low_conf:
            friendly = "object"
        elif cat == "character" and _is_prop_label(raw_label):
            friendly = "character"
        elif raw_cat == "object" and cat != "object" and _is_prop_label(raw_label):
            friendly = cat
        return {"label": friendly, "detected_label": raw_label, "category": cat, "confidence": best["confidence"],
                "raw_category": raw_cat, "top": top}

    def _candidate_record(self, mask_bool, score, source):
        metrics = _mask_metrics(mask_bool, self.rgb_u8)
        cls = self.classify_mask(mask_bool)
        return {"score": round(float(score), 4), "source": source, "metrics": metrics, **cls}

    def _proposal_masks(self, grid=5, max_n=10):
        """Raw SAM grid proposals (cleaned bool masks) shared by object proposals and foreground-hint protection."""
        if self.feats is None:
            raise RuntimeError("analysis helper has no image loaded (call init first)")
        grid = max(2, min(8, int(grid)))
        max_n = max(1, min(16, int(max_n)))
        # grid points in the interior 8%..92% (border points mostly produce background masks)
        xs = np.linspace(0.08, 0.92, grid)
        ys = np.linspace(0.08, 0.92, grid)
        pts = [(float(x), float(y)) for y in ys for x in xs]
        # add the image centre and rule-of-thirds points if not present
        pts += [(0.5, 0.5), (0.33, 0.45), (0.67, 0.45), (0.33, 0.7), (0.67, 0.7)]
        raw = []
        seen = []
        for (x, y) in pts:
            try:
                m, sc = self._interactive(points=[(x, y, 1)])
            except Exception:
                continue
            area = int(m.sum())
            if area == 0:
                continue
            mf = float(area) / float(self.w * self.h)
            if mf < 0.002 or mf > 0.85 or sc < 0.55:
                continue
            border = np.concatenate([m[0, :], m[-1, :], m[:, 0], m[:, -1]])
            if float(border.mean()) > 0.45:
                continue
            # dedupe against already accepted masks (fast on downsampled masks)
            dup = False
            ds = 96
            small = np.asarray(Image.fromarray(m.astype(np.uint8) * 255).resize((ds, ds), Image.NEAREST)) > 127
            for (prev_small, _prev_m, prev_sc) in seen:
                inter = int(np.logical_and(small, prev_small).sum())
                union = int(np.logical_or(small, prev_small).sum())
                if union > 0 and inter / float(union) > 0.65:
                    dup = True
                    if sc > prev_sc:
                        # replace lower scoring duplicate below
                        seen = [s for s in seen if s[0] is not prev_small]
                        raw = [r for r in raw if r["small"] is not prev_small]
                    break
            if dup:
                continue
            # centrality / area sanity ranking
            cx, cy = 0.5, 0.5
            b = _mask_metrics(m, self.rgb_u8)
            bx = 0.5 * (b["bbox"][0] + b["bbox"][2])
            by = 0.5 * (b["bbox"][1] + b["bbox"][3])
            dist = math.hypot(bx - cx, by - cy)
            rank = sc * (0.75 + 0.25 * max(0.0, 1.0 - dist * 1.5))
            raw.append({"mask": m, "score": sc, "small": small, "rank": rank, "point": (x, y)})
            seen.append((small, m, sc))
        raw.sort(key=lambda r: -r["rank"])
        raw = raw[:max_n]
        return raw, len(pts)

    def propose(self, grid=5, max_n=10):
        if self.feats is None:
            raise RuntimeError("analysis helper has no image loaded (call init first)")
        t0 = time.time()
        raw, npts = self._proposal_masks(grid, max_n)
        cands = []
        for i, r in enumerate(raw):
            rel = "cand_%02d.png" % (i + 1)
            abs_path = os.path.join(self.out_dir, rel)
            self._save_mask(r["mask"], abs_path)
            rec = self._candidate_record(r["mask"], r["score"], "auto")
            rec.update({"id": i + 1, "mask_file": abs_path.replace("\\", "/"), "mask_rel": rel,
                        "prompt_point": [round(float(r["point"][0]), 4), round(float(r["point"][1]), 4)]})
            cands.append(rec)
        return {"ok": True, "candidates": cands, "proposed_points": npts, "elapsed_ms": round((time.time() - t0) * 1000.0, 1)}

    def _foreground_record(self, fg, path, rel, meta=None, source="foreground_hint", extra=None):
        metrics = _mask_metrics(fg, self.rgb_u8)
        if isinstance(meta, dict):
            for k in ("foreground_frac", "screen_frac", "chroma_foreground_frac", "reflection_fixed_frac"):
                if meta.get(k) is not None:
                    metrics[k] = round(float(meta[k]), 5)
        rec = {"ok": True, "label": "foreground", "detected_label": "foreground",
               "detected_category": "foreground", "category": "foreground", "confidence": 1.0, "top": [],
               "metrics": metrics, "score": 1.0, "source": source,
               "mask_file": str(path).replace("\\", "/"), "mask_rel": rel,
               "prompt_point": None, "prompt_points": [],
               "reflections_fixed_frac": round(float((meta or {}).get("reflection_fixed_frac", 0.0) or 0.0), 5),
               "screen_frac": round(float((meta or {}).get("screen_frac", 0.0) or 0.0), 5),
               "foreground_frac": round(float((meta or {}).get("foreground_frac", 1.0) or 1.0), 5)}
        if extra:
            rec.update(extra)
        return rec

    def foreground_hint(self, grid=6, max_n=16):
        """Build the seed-frame preview of the rough foreground hint + reflection-protection mask.

        Uses SAM proposals to verify which screen-coloured components are reflections on foreground objects; the engine
        tracks the saved protection mask across frames and unions it with the per-frame chroma foreground hint."""
        if self.feats is None:
            raise RuntimeError("analysis helper has no image loaded (call init first)")
        t0 = time.time()
        raw, _npts = self._proposal_masks(grid, max_n)
        fg, protect, meta = _foreground_hint_mask(self.rgb_u8, [r["mask"] for r in raw])
        self.foreground_mask = fg
        rel = "foreground_hint.png"
        abs_path = os.path.join(self.out_dir, rel)
        self._save_mask(fg, abs_path)
        protect_file = ""
        protect_rel = ""
        if bool(protect.any()):
            protect_rel = "foreground_protect.png"
            pf = os.path.join(self.out_dir, protect_rel)
            self._save_mask(protect, pf)
            protect_file = pf.replace("\\", "/")
        rec = self._foreground_record(fg, abs_path, rel, meta, source="foreground_hint",
                                      extra={"sam_proposals": len(raw), "elapsed_ms": round((time.time() - t0) * 1000.0, 1),
                                             "protect_mask_file": protect_file, "protect_mask_rel": protect_rel,
                                             "protected_components": int(meta.get("protected_components", 0)),
                                             "protection_version": 2})
        rec.update({"ok": True, "mask_file": abs_path.replace("\\", "/"), "mask_rel": rel})
        return rec

    def foreground_edit(self, base_mask_file=None, point=None, box=None, points=None, mode="add", tag="foreground_edit",
                        protect_mask_file=None):
        """Add/remove a foreground object region on an existing rough foreground hint (manual correction).

        Added foreground pixels are unioned into the tracked reflection-protection mask (protect_mask_file) so manual
        foreground additions protect those regions across the shot in the bake; removals edit the seed preview only.
        """
        if self.feats is None:
            raise RuntimeError("analysis helper has no image loaded (call init first)")
        t0 = time.time()
        if base_mask_file and os.path.isfile(base_mask_file):
            base_im = Image.open(base_mask_file).convert("L")
            if base_im.size != (self.w, self.h):
                base_im = base_im.resize((self.w, self.h), Image.NEAREST)
            base = np.asarray(base_im) > 127
        elif self.foreground_mask is not None:
            base = self.foreground_mask.copy()
        else:
            raise RuntimeError("No foreground hint mask to edit — generate/analyze the foreground hint first.")
        pts = []
        b = None
        if box is not None:
            if len(box) != 4:
                raise RuntimeError("box needs 4 normalized numbers x1,y1,x2,y2")
            x1, y1, x2, y2 = [float(v) for v in box]
            x1, x2 = sorted([x1, x2]); y1, y2 = sorted([y1, y2])
            if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
                raise RuntimeError("box coordinates must satisfy 0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1")
            b = (x1, y1, x2, y2)
        elif points is not None:
            for p in points:
                if len(p) < 2:
                    raise RuntimeError("each point needs [x, y] or [x, y, label]")
                x, y = float(p[0]), float(p[1])
                if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                    raise RuntimeError("point coordinates must be normalized 0..1")
                lab = p[2] if len(p) > 2 else 1
                pts.append((x, y, 1 if bool(lab) else 0))
        elif point is not None:
            if len(point) != 2:
                raise RuntimeError("point needs [x,y] normalized")
            x, y = float(point[0]), float(point[1])
            if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                raise RuntimeError("point coordinates must be normalized 0..1")
            pts = [(x, y, 1)]
        if not pts and b is None:
            raise RuntimeError("edit needs a point, box or points list")
        # Segment the foreground object at the prompt; in foreground-hint mode default to the LARGEST coherent
        # object mask (whole door/character/prop), not the tight local part under the cursor.
        raw = self._interactive_raw(points=pts if pts else None, box=b)
        wh = float(self.w * self.h)
        viable = []
        for m_raw, sc in raw:
            m = _clean_mask(m_raw)
            area = float(m.sum()) / wh
            if 0.0005 <= area <= 0.92:
                viable.append((area, m, float(sc)))
        if not viable:
            raise RuntimeError("SAM produced no usable foreground region for this prompt - try a box around the object")
        _area, obj_mask, _sc = max(viable, key=lambda t: t[0])
        mode = str(mode or "add").lower()
        if mode == "remove":
            out = base & ~obj_mask
        else:
            out = base | obj_mask
        self.foreground_counter += 1
        rel = "%s_%03d.png" % (tag, self.foreground_counter)
        abs_path = os.path.join(self.out_dir, rel)
        self._save_mask(out, abs_path)
        self.foreground_mask = out
        # Manual Add: union newly added foreground pixels into the tracked reflection-protection mask.
        added = (out & ~base) if mode != "remove" else np.zeros_like(out)
        old_prot = np.zeros((self.h, self.w), dtype=bool)
        if protect_mask_file and os.path.isfile(str(protect_mask_file)):
            try:
                pim = Image.open(str(protect_mask_file)).convert("L")
                if pim.size != (self.w, self.h):
                    pim = pim.resize((self.w, self.h), Image.NEAREST)
                old_prot = np.asarray(pim) > 127
            except Exception:
                old_prot = np.zeros((self.h, self.w), dtype=bool)
        prot = old_prot | added
        protect_file = ""
        protect_rel = ""
        if bool(prot.any()):
            protect_rel = "foreground_protect.png"
            pf = os.path.join(self.out_dir, protect_rel)
            self._save_mask(prot, pf)
            protect_file = pf.replace("\\", "/")
        meta = {"foreground_frac": float(out.mean()), "screen_frac": float(1.0 - out.mean()),
                "protect_mask_frac": float(prot.mean()), "protect_added_frac": float(added.mean())}
        rec = self._foreground_record(out, abs_path, rel, meta, source="foreground_manual",
                                      extra={"edited": True, "edit_mode": mode, "protection_version": 2,
                                             "protect_mask_file": protect_file, "protect_mask_rel": protect_rel,
                                             "add_mask_frac": round(float(added.mean()), 5),
                                             "protect_mask_frac": round(float(prot.mean()), 5)})
        rec.update({"ok": True, "alternatives": [], "mask_file": abs_path.replace("\\", "/"), "mask_rel": rel,
                    "elapsed_ms": round((time.time() - t0) * 1000.0, 1)})
        return rec

    def segment(self, point=None, box=None, points=None, tag="seg"):
        if self.feats is None:
            raise RuntimeError("analysis helper has no image loaded (call init first)")
        t0 = time.time()
        pts = []
        b = None
        if box is not None:
            if len(box) != 4:
                raise RuntimeError("box needs 4 normalized numbers x1,y1,x2,y2")
            x1, y1, x2, y2 = [float(v) for v in box]
            if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
                raise RuntimeError("box coordinates must satisfy 0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1")
            b = (x1, y1, x2, y2)
        if points is not None:
            if not isinstance(points, (list, tuple)) or not points or len(points) > 32:
                raise RuntimeError("points needs a non-empty list of [x, y, label] entries (max 32)")
            for p in points:
                if not isinstance(p, (list, tuple)) or len(p) < 2:
                    raise RuntimeError("each point needs [x, y] or [x, y, label]")
                x, y = float(p[0]), float(p[1])
                if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                    raise RuntimeError("point coordinates must be normalized 0..1")
                lab = p[2] if len(p) > 2 else 1
                if isinstance(lab, str):
                    pos = lab.strip().lower() not in ("0", "-", "-1", "neg", "negative", "sub", "remove", "false")
                else:
                    pos = bool(lab)
                pts.append((x, y, 1 if pos else 0))
        elif point is not None:
            if len(point) != 2:
                raise RuntimeError("point needs [x,y] normalized")
            x, y = float(point[0]), float(point[1])
            if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                raise RuntimeError("point coordinates must be normalized 0..1")
            pts = [(x, y, 1)]
        if not pts and b is None:
            raise RuntimeError("segment needs a point, points list or a box")
        picks = self._interactive_candidates(points=pts, box=b)
        if not picks or int(picks[0][0].sum()) == 0:
            raise RuntimeError("SAM produced an empty mask for this prompt - try a different point or a box")
        self.seg_counter += 1
        source = "box" if b is not None else "click"
        rec, alts = None, []
        for i, (cm, csc) in enumerate(picks):
            if i == 0:
                rel = "%s_%03d.png" % (tag, self.seg_counter)
            else:
                rel = "%s_%03d_alt%d.png" % (tag, self.seg_counter, i)
            abs_path = os.path.join(self.out_dir, rel)
            self._save_mask(cm, abs_path)
            crec = self._candidate_record(cm, csc, source)
            if i == 0:
                rec = crec
                rec.update({"mask_file": abs_path.replace("\\", "/"), "mask_rel": rel})
            else:
                crec.update({"id": i, "mask_file": abs_path.replace("\\", "/"), "mask_rel": rel})
                alts.append(crec)
        rec.update({"ok": True, "alternatives": alts, "elapsed_ms": round((time.time() - t0) * 1000.0, 1)})
        return rec

    def classify_file(self, mask_file):
        im = Image.open(mask_file).convert("L")
        m = np.asarray(im) > 127
        if m.shape != (self.h, self.w):
            raise RuntimeError("mask size does not match reference image")
        return {"ok": True, **self.classify_mask(m), "metrics": _mask_metrics(m, self.rgb_u8)}


# ---------------------------------------------------------------- server loop
def _suppress_console_noise():
    try:
        import warnings
        warnings.filterwarnings("ignore")
    except Exception:
        pass


def serve():
    _suppress_console_noise()
    st = Analysis()
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        resp = {"ok": False, "error": "unknown error"}
        try:
            req = json.loads(line)
            cmd = req.get("cmd", "")
            if cmd == "init":
                resp = st.init_image(req["image"], req["models_dir"], req["out_dir"], bool(req.get("use_cuda", True)))
            elif cmd == "propose":
                resp = st.propose(req.get("grid", 5), req.get("max", 10))
            elif cmd == "foreground_hint":
                resp = st.foreground_hint(req.get("grid", 6), req.get("max", 16))
            elif cmd == "foreground_edit":
                resp = st.foreground_edit(base_mask_file=req.get("base_mask_file"), point=req.get("point"),
                                          box=req.get("box"), points=req.get("points"),
                                          mode=req.get("mode", "add"), tag=req.get("tag", "foreground_edit"),
                                          protect_mask_file=req.get("protect_mask_file"))
            elif cmd == "segment":
                resp = st.segment(point=req.get("point"), box=req.get("box"), points=req.get("points"), tag=req.get("tag", "seg"))
            elif cmd == "classify":
                resp = st.classify_file(req["mask_file"])
            elif cmd == "status":
                resp = {"ok": True, "width": st.w, "height": st.h, "providers": st.providers, "classifier": st.classifier_ok, "image": st.img_path}
            elif cmd == "shutdown":
                resp = {"ok": True, "bye": True}
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
                break
            else:
                resp = {"ok": False, "error": "unknown command: " + str(cmd)}
        except Exception as exc:
            resp = {"ok": False, "error": str(exc), "trace": traceback.format_exc()[-1200:]}
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    serve()
