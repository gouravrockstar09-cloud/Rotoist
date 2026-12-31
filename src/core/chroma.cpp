#include "chroma.h"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <functional>
#include <numeric>
#include <tuple>

namespace rotoist {
namespace {

inline void hueSatVal(float r, float g, float b, float& hue, float& sat, float& val) {
    float mx = std::max(r, std::max(g, b));
    float mn = std::min(r, std::min(g, b));
    float d = mx - mn;
    val = mx;
    sat = mx > 1e-4f ? d / (mx + 1e-4f) : 0.0f;
    hue = 0.0f;
    if (d > 1e-4f) {
        if (mx == r) {
            float h = std::fmod((g - b) / d, 6.0f);
            if (h < 0.0f) h += 6.0f;
            hue = h * 60.0f;
        } else if (mx == g) {
            hue = ((b - r) / d + 2.0f) * 60.0f;
        } else {
            hue = ((r - g) / d + 4.0f) * 60.0f;
        }
    }
}

float percentileLinear(const std::vector<float>& sorted, float p) {
    if (sorted.empty()) return 0.0f;
    double idx = (double)(sorted.size() - 1) * (p / 100.0);
    size_t lo = (size_t)std::floor(idx), hi = (size_t)std::ceil(idx);
    double w = idx - (double)lo;
    return (float)((double)sorted[lo] * (1.0 - w) + (double)sorted[hi] * w);
}

float medianOf(std::vector<float> v) {
    if (v.empty()) return 0.0f;
    size_t n = v.size();
    size_t mid = n / 2;
    std::nth_element(v.begin(), v.begin() + mid, v.end());
    float hi = v[mid];
    if (n % 2) return hi;
    float lo = *std::max_element(v.begin(), v.begin() + mid);
    return 0.5f * (lo + hi);
}

struct Comp {
    int area = 0;
    bool touch = false;
};

// 4-connected components over row runs; optional per-pixel label map (component index or -1).
std::vector<Comp> labelComponents(const std::vector<uint8_t>& mask, int w, int h, std::vector<int>* outLabel) {
    struct Run { int y, s, e; };
    std::vector<Run> runs;
    std::vector<std::vector<int>> rowRuns((size_t)h);
    for (int y = 0; y < h; ++y) {
        int x = 0;
        while (x < w) {
            if (!mask[(size_t)y * w + x]) { ++x; continue; }
            int s = x;
            while (x < w && mask[(size_t)y * w + x]) ++x;
            int e = x - 1;
            rowRuns[(size_t)y].push_back((int)runs.size());
            runs.push_back({y, s, e});
        }
    }
    int n = (int)runs.size();
    std::vector<Comp> comps;
    if (outLabel) outLabel->assign((size_t)w * h, -1);
    if (n == 0) return comps;
    std::vector<int> parent((size_t)n);
    std::iota(parent.begin(), parent.end(), 0);
    std::function<int(int)> find = [&](int a) {
        while (parent[(size_t)a] != a) {
            parent[(size_t)a] = parent[(size_t)parent[(size_t)a]];
            a = parent[(size_t)a];
        }
        return a;
    };
    for (int y = 0; y + 1 < h; ++y) {
        for (int i : rowRuns[(size_t)y]) {
            for (int j : rowRuns[(size_t)y + 1]) {
                const Run& a = runs[(size_t)i];
                const Run& b = runs[(size_t)j];
                if (a.s <= b.e && b.s <= a.e) {
                    int ra = find(i), rb = find(j);
                    if (ra != rb) parent[(size_t)rb] = ra;
                }
            }
        }
    }
    std::vector<int> rootToComp((size_t)n, -1);
    for (int i = 0; i < n; ++i) {
        int r = find(i);
        int ci = rootToComp[(size_t)r];
        if (ci < 0) {
            ci = (int)comps.size();
            rootToComp[(size_t)r] = ci;
            comps.push_back(Comp{});
        }
        Comp& c = comps[(size_t)ci];
        const Run& rn = runs[(size_t)i];
        c.area += rn.e - rn.s + 1;
        if (rn.y == 0 || rn.y == h - 1 || rn.s == 0 || rn.e == w - 1) c.touch = true;
        if (outLabel) {
            for (int x = rn.s; x <= rn.e; ++x) (*outLabel)[(size_t)rn.y * w + x] = ci;
        }
    }
    return comps;
}

// Edge-clamped 3x3 erosion (matches PIL ImageFilter.MinFilter edge replication).
void erode3(const std::vector<uint8_t>& src, std::vector<uint8_t>& dst, int w, int h) {
    dst.assign((size_t)w * h, 0);
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            bool all = true;
            for (int dy = -1; dy <= 1 && all; ++dy) {
                int yy = std::max(0, std::min(h - 1, y + dy));
                for (int dx = -1; dx <= 1; ++dx) {
                    int xx = std::max(0, std::min(w - 1, x + dx));
                    if (!src[(size_t)yy * w + xx]) { all = false; break; }
                }
            }
            dst[(size_t)y * w + x] = all ? 1 : 0;
        }
    }
}

// Edge-clamped 5x5 dilation (matches PIL ImageFilter.MaxFilter edge replication).
void dilate5(const std::vector<uint8_t>& src, std::vector<uint8_t>& dst, int w, int h) {
    dst.assign((size_t)w * h, 0);
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            bool any = false;
            for (int dy = -2; dy <= 2 && !any; ++dy) {
                int yy = std::max(0, std::min(h - 1, y + dy));
                for (int dx = -2; dx <= 2; ++dx) {
                    int xx = std::max(0, std::min(w - 1, x + dx));
                    if (src[(size_t)yy * w + xx]) { any = true; break; }
                }
            }
            dst[(size_t)y * w + x] = any ? 1 : 0;
        }
    }
}

void morphMask(const std::vector<uint8_t>& m, std::vector<uint8_t>& mc, int w, int h) {
    std::vector<uint8_t> a, b2;
    erode3(m, a, w, h);
    dilate5(a, b2, w, h);
    erode3(b2, mc, w, h);
}

struct FrameAnalysis {
    int pw = 0, ph = 0;
    std::vector<float> r, g, b, hue, sat, val, gray;
    std::vector<uint8_t> valid;
    int vcount = 0;
    float satFloor = 0.075f;
    float satP85 = 0.0f;
    ChromaInfo info;
    bool hintPale = false;
};

struct Candidate {
    bool ok = false;
    std::string kind;
    std::string profile;       // "general" | "pale"
    bool detected = false;
    bool largestTouch = false;
    float fracCov = 0.0f, fracFrame = 0.0f, borderFrac = 0.0f, largestFrac = 0.0f, conf = 0.0f, uniform = 0.0f;
    int sides = 0;
    float med[3] = {0, 0, 0};
};

FrameAnalysis analyzeFrame(const float* rgb, int w, int h) {
    FrameAnalysis fa;
    ChromaInfo& out = fa.info;
    if (w < 8 || h < 8 || !rgb) return fa;
    // <= 640 px preview (bilinear)
    std::vector<float> prev;
    int m = std::max(w, h);
    if (m > 640) {
        float sc = 640.0f / (float)m;
        fa.pw = std::max(16, (int)std::lround((double)w * sc));
        fa.ph = std::max(16, (int)std::lround((double)h * sc));
        prev = resizeBilinear(rgb, w, h, 3, fa.pw, fa.ph);
    } else {
        fa.pw = w; fa.ph = h;
        prev.assign(rgb, rgb + (size_t)w * h * 3);
    }
    const int hh = fa.ph, ww = fa.pw;
    const size_t n = (size_t)hh * ww;
    fa.r.resize(n); fa.g.resize(n); fa.b.resize(n); fa.hue.resize(n); fa.sat.resize(n); fa.val.resize(n);
    fa.gray.resize(n); fa.valid.assign(n, 0);
    int vcount = 0;
    std::vector<float> sv;
    sv.reserve(n);
    for (size_t i = 0; i < n; ++i) {
        float r = clamp01(prev[i * 3 + 0]), g = clamp01(prev[i * 3 + 1]), b = clamp01(prev[i * 3 + 2]);
        fa.r[i] = r; fa.g[i] = g; fa.b[i] = b;
        float hue, sat, val;
        hueSatVal(r, g, b, hue, sat, val);
        fa.hue[i] = hue; fa.sat[i] = sat; fa.val[i] = val;
        fa.gray[i] = 0.299f * r + 0.587f * g + 0.114f * b;
        if (val > 0.07f) {
            fa.valid[i] = 1;
            ++vcount;
            if (val > 0.12f) sv.push_back(sat);
        }
    }
    fa.vcount = vcount;
    if ((double)vcount < 0.08 * (double)n) return fa;
    if (sv.empty()) return fa;
    std::sort(sv.begin(), sv.end());
    float satP85 = percentileLinear(sv, 85.0f);
    float satFloor = std::max(0.075f, std::min(0.20f, 0.30f * satP85));
    fa.satFloor = satFloor; fa.satP85 = satP85;
    out.satFloor = satFloor; out.satP85 = satP85;

    // median colour overall
    {
        std::vector<float> vr, vg, vb;
        vr.reserve(vcount); vg.reserve(vcount); vb.reserve(vcount);
        for (size_t i = 0; i < n; ++i) if (fa.valid[i]) { vr.push_back(fa.r[i]); vg.push_back(fa.g[i]); vb.push_back(fa.b[i]); }
        out.medianRgb[0] = medianOf(vr); out.medianRgb[1] = medianOf(vg); out.medianRgb[2] = medianOf(vb);
    }

    // gradient (numpy.gradient equivalent: central inside, one-sided at edges)
    std::vector<float> grad(n, 0.0f);
    for (int y = 0; y < hh; ++y) {
        for (int x = 0; x < ww; ++x) {
            float gx, gy;
            if (ww <= 1) gx = 0.0f;
            else if (x == 0) gx = fa.gray[(size_t)y * ww + 1] - fa.gray[(size_t)y * ww + 0];
            else if (x == ww - 1) gx = fa.gray[(size_t)y * ww + ww - 1] - fa.gray[(size_t)y * ww + ww - 2];
            else gx = 0.5f * (fa.gray[(size_t)y * ww + x + 1] - fa.gray[(size_t)y * ww + x - 1]);
            if (hh <= 1) gy = 0.0f;
            else if (y == 0) gy = fa.gray[(size_t)1 * ww + x] - fa.gray[(size_t)0 * ww + x];
            else if (y == hh - 1) gy = fa.gray[(size_t)(hh - 1) * ww + x] - fa.gray[(size_t)(hh - 2) * ww + x];
            else gy = 0.5f * (fa.gray[(size_t)(y + 1) * ww + x] - fa.gray[(size_t)(y - 1) * ww + x]);
            grad[(size_t)y * ww + x] = std::sqrt(gx * gx + gy * gy);
        }
    }
    double gSum = 0.0;
    for (size_t i = 0; i < n; ++i) if (fa.valid[i]) gSum += grad[i];
    const float gAll = vcount > 0 ? (float)(gSum / (double)vcount) : 0.0f;

    const int bw = std::max(2, (int)std::lround((double)std::min(hh, ww) * 0.05));
    auto inBorder = [&](int x, int y) { return x < bw || y < bw || x >= ww - bw || y >= hh - bw; };
    int borderValid = 0;
    for (int y = 0; y < hh; ++y) for (int x = 0; x < ww; ++x)
        if (fa.valid[(size_t)y * ww + x] && inBorder(x, y)) ++borderValid;

    // pale == false: general saturated screen profile (existing rules)
    // pale == true : bright pale-backdrop profile (strict colour thresholds, small edge-touching region allowed)
    auto buildCandidate = [&](const std::string& kind, bool pale) -> Candidate {
        Candidate c; c.kind = kind; c.profile = pale ? "pale" : "general";
        std::vector<uint8_t> mk(n, 0);
        int mcnt = 0;
        for (size_t i = 0; i < n; ++i) {
            if (!fa.valid[i]) continue;
            float hue = fa.hue[i];
            bool hm; float ex;
            if (kind == "green") { hm = (hue >= 62.0f && hue <= 178.0f); ex = fa.g[i] - std::max(fa.r[i], fa.b[i]); }
            else { hm = (hue >= 172.0f && hue <= 268.0f); ex = fa.b[i] - std::max(fa.r[i], fa.g[i]); }
            if (pale) {
                if (hm && fa.sat[i] >= 0.14f && ex >= 0.04f && fa.val[i] >= 0.35f) { mk[i] = 1; ++mcnt; }
            } else {
                if (hm && fa.sat[i] >= satFloor && ex >= 0.012f) { mk[i] = 1; ++mcnt; }
            }
        }
        if (pale) {
            if (mcnt == 0) return c;
        } else {
            if ((double)mcnt < 0.05 * (double)vcount) return c;
        }
        std::vector<uint8_t> mc;
        morphMask(mk, mc, ww, hh);
        int mcCount = 0;
        for (size_t i = 0; i < n; ++i) mcCount += mc[i] ? 1 : 0;
        if (mcCount == 0) return c;
        std::vector<Comp> comps = labelComponents(mc, ww, hh, nullptr);
        if (comps.empty()) return c;
        int largest = 0;
        bool largestTouch = false;
        for (const Comp& cp : comps) {
            if (cp.area > largest) { largest = cp.area; largestTouch = cp.touch; }
        }
        c.ok = true;
        c.largestTouch = largestTouch;
        c.fracCov = (float)mcCount / (float)vcount;
        c.fracFrame = (float)mcCount / (float)n;
        c.largestFrac = (float)largest / (float)vcount;
        int borderHit = 0;
        for (int y = 0; y < hh; ++y) for (int x = 0; x < ww; ++x) {
            size_t i = (size_t)y * ww + x;
            if (fa.valid[i] && mc[i] && inBorder(x, y)) ++borderHit;
        }
        c.borderFrac = (float)borderHit / (float)std::max(1, borderValid);
        int sidesHit = 0;
        struct Side { int x0, y0, x1, y1; };
        Side sidesArr[4] = {
            {0, 0, ww, std::min(bw, hh)},
            {0, std::max(0, hh - bw), ww, hh},
            {0, 0, std::min(bw, ww), hh},
            {std::max(0, ww - bw), 0, ww, hh},
        };
        for (const Side& s : sidesArr) {
            int nvalid = 0, hit = 0;
            for (int y = s.y0; y < s.y1; ++y) for (int x = s.x0; x < s.x1; ++x) {
                size_t i = (size_t)y * ww + x;
                if (fa.valid[i]) { ++nvalid; if (mc[i]) ++hit; }
            }
            if (nvalid < 4) continue;
            int ntot = (s.x1 - s.x0) * (s.y1 - s.y0);
            if ((double)hit / (double)std::max(1, ntot) >= 0.20) ++sidesHit;
        }
        c.sides = sidesHit;
        double gm = 0.0;
        for (size_t i = 0; i < n; ++i) if (mc[i]) gm += grad[i];
        gm /= (double)mcCount;
        float uniform = gAll <= 1e-5f ? 1.0f : clamp01(1.0f - (float)(gm / (double)gAll) * 0.35f);
        c.uniform = uniform;
        std::vector<float> vr, vg, vb;
        vr.reserve(mcCount); vg.reserve(mcCount); vb.reserve(mcCount);
        for (size_t i = 0; i < n; ++i) if (mc[i]) { vr.push_back(fa.r[i]); vg.push_back(fa.g[i]); vb.push_back(fa.b[i]); }
        c.med[0] = medianOf(vr); c.med[1] = medianOf(vg); c.med[2] = medianOf(vb);
        float medMax = std::max(c.med[0], std::max(c.med[1], c.med[2]));
        float medMin = std::min(c.med[0], std::min(c.med[1], c.med[2]));
        float medSat = (medMax - medMin) / (medMax + 1e-4f);
        float medVal = medMax;
        bool detect = false;
        if (!pale) {
            detect = (c.fracCov >= 0.17f && c.largestFrac >= 0.12f && (c.borderFrac >= 0.18f || c.sides >= 2)) ||
                     (c.fracCov >= 0.30f && c.largestFrac >= 0.24f && c.borderFrac >= 0.08f);
        } else {
            bool paleOk = (medSat >= 0.12f && medSat <= 0.50f && medVal >= 0.45f);
            bool ratioOk = c.largestFrac >= 0.35f * std::max(c.fracCov, 1e-9f);
            detect = paleOk && largestTouch && ratioOk && c.fracCov >= 0.0008f && c.largestFrac >= 0.0007f;
        }
        c.detected = detect;
        c.conf = clamp01(0.42f * std::min(1.0f, c.fracCov / 0.45f) + 0.26f * std::min(1.0f, c.largestFrac / 0.35f) +
                         0.22f * std::min(1.0f, c.borderFrac / 0.60f) + 0.10f * uniform);
        return c;
    };

    std::vector<Candidate> cands;
    const char* kinds[2] = {"green", "blue"};
    for (int ki = 0; ki < 2; ++ki) {
        for (int pi = 0; pi < 2; ++pi) {
            Candidate c = buildCandidate(kinds[ki], pi == 1);
            if (c.ok) cands.push_back(c);
        }
    }
    if (cands.empty()) return fa;
    auto rank = [](const Candidate& c) {
        return std::make_tuple(c.detected ? 1 : 0, (c.detected && c.profile == "pale") ? 1 : 0, c.conf);
    };
    Candidate best = cands[0];
    for (size_t i = 1; i < cands.size(); ++i) {
        if (rank(cands[i]) > rank(best)) best = cands[i];
    }
    fa.hintPale = best.detected && best.profile == "pale";
    out.candidateCoverage = best.fracCov;
    out.fractionFrame = best.fracFrame;
    out.borderFraction = best.borderFrac;
    out.largestComponent = best.largestFrac;
    out.sides = best.sides;
    out.confidence = best.conf;
    out.medianRgb[0] = best.med[0]; out.medianRgb[1] = best.med[1]; out.medianRgb[2] = best.med[2];
    if (best.detected) {
        out.detected = true;
        out.key = best.kind;
        out.candidateKey = best.kind;
        out.fraction = best.fracCov;
    } else {
        out.detected = false;
        out.key.clear();
        out.candidateKey = best.kind;
        out.fraction = 0.0f;
    }
    return fa;
}

} // namespace

ChromaInfo detectChromaScreen(const float* rgb, int w, int h) {
    return analyzeFrame(rgb, w, h).info;
}

ChromaInfo buildChromaHint(const float* rgb, int w, int h, std::vector<float>& hint) {
    FrameAnalysis fa = analyzeFrame(rgb, w, h);
    const ChromaInfo& info = fa.info;
    hint.assign((size_t)w * h, 1.0f);
    if (!info.detected) return info;
    const int ww = fa.pw, hh = fa.ph;
    const size_t n = (size_t)ww * hh;
    const std::string& kind = info.key;
    const bool pale = fa.hintPale;
    std::vector<uint8_t> mk(n, 0);
    for (size_t i = 0; i < n; ++i) {
        if (!fa.valid[i]) continue;
        float hue = fa.hue[i];
        bool hm; float ex;
        if (kind == "green") { hm = (hue >= 62.0f && hue <= 178.0f); ex = fa.g[i] - std::max(fa.r[i], fa.b[i]); }
        else { hm = (hue >= 172.0f && hue <= 268.0f); ex = fa.b[i] - std::max(fa.r[i], fa.g[i]); }
        if (pale) {
            if (hm && fa.sat[i] >= 0.14f && ex >= 0.04f && fa.val[i] >= 0.35f) mk[i] = 1;
        } else {
            if (hm && fa.sat[i] >= fa.satFloor && ex >= 0.012f) mk[i] = 1;
        }
    }
    std::vector<uint8_t> mc;
    morphMask(mk, mc, ww, hh);
    std::vector<int> label;
    std::vector<Comp> comps = labelComponents(mc, ww, hh, &label);
    if (comps.empty()) return info;
    std::vector<uint8_t> keepComp(comps.size(), 0);
    for (size_t k = 0; k < comps.size(); ++k) {
        const Comp& cp = comps[k];
        if (pale) {
            if ((cp.touch && (double)cp.area >= 0.0005 * (double)fa.vcount) ||
                (double)cp.area >= 0.05 * (double)fa.vcount) keepComp[k] = 1;
        } else {
            if (cp.touch || (double)cp.area >= 0.08 * (double)fa.vcount) keepComp[k] = 1;
        }
    }
    std::vector<float> sm(n, 0.0f);
    for (size_t i = 0; i < n; ++i) {
        if (mc[i] && label[i] >= 0 && keepComp[(size_t)label[i]]) sm[i] = 1.0f;
    }
    // 3x3 box blur of the screen mask (soft edge)
    std::vector<float> soft(n, 0.0f);
    for (int y = 0; y < hh; ++y) {
        for (int x = 0; x < ww; ++x) {
            float sum = 0.0f; int cnt = 0;
            for (int dy = -1; dy <= 1; ++dy) {
                int yy = y + dy; if (yy < 0 || yy >= hh) continue;
                for (int dx = -1; dx <= 1; ++dx) {
                    int xx = x + dx; if (xx < 0 || xx >= ww) continue;
                    sum += sm[(size_t)yy * ww + xx]; ++cnt;
                }
            }
            soft[(size_t)y * ww + x] = clamp01(sum / (float)std::max(1, cnt));
        }
    }
    std::vector<float> fg(n);
    for (size_t i = 0; i < n; ++i) fg[i] = clamp01(1.0f - soft[i]);
    std::vector<float> up = resizeBilinear(fg.data(), ww, hh, 1, w, h);
    hint.swap(up);
    for (float& v : hint) v = clamp01(v);
    return info;
}

ChromaInfo buildForegroundHint(const float* rgb, int w, int h, std::vector<float>& hint,
                               const std::vector<float>* protectMask) {
    // Base foreground = chroma screen foreground (all coherent screen-coloured components removed as background).
    ChromaInfo info = buildChromaHint(rgb, w, h, hint);
    if (protectMask && protectMask->size() == (size_t)w * h) {
        for (size_t i = 0; i < hint.size(); ++i) {
            float p = clamp01((*protectMask)[i]);
            if (p > hint[i]) hint[i] = p;
        }
    }
    return info;
}

HintRepairInfo repairHintReflectionHoles(const std::vector<float>& hint, int w, int h, std::vector<float>& alpha) {
    HintRepairInfo out;
    if (w <= 0 || h <= 0) return out;
    const size_t n = (size_t)w * (size_t)h;
    if (hint.size() != n || alpha.size() != n) return out;
    // Alpha-deficit threshold: include subtle near-opaque under-trust (e.g. 0.93-0.95 rim pixels) so the
    // repaired reflection area does not keep a faint semi-transparent outline; >=0.98 is effectively opaque.
    constexpr float kDeficitAlpha = 0.98f;
    constexpr float kPartialAlpha = 0.35f;
    const int r = std::max(2, (int)std::lround(0.002 * (double)std::max(w, h)));
    // Horizontal erosion of the foreground hint (hint > 0.5) with clipped window (image border treated as
    // foreground, matching the offline validation with OpenCV erode default border).
    std::vector<uint8_t> hcore(n, 0);
    std::vector<int> pref((size_t)w + 1, 0);
    for (int y = 0; y < h; ++y) {
        pref[0] = 0;
        const size_t row = (size_t)y * (size_t)w;
        for (int x = 0; x < w; ++x) pref[(size_t)x + 1] = pref[(size_t)x] + (hint[row + (size_t)x] > 0.5f ? 1 : 0);
        for (int x = 0; x < w; ++x) {
            const int x0 = std::max(0, x - r), x1 = std::min(w - 1, x + r);
            if (pref[(size_t)x1 + 1] - pref[(size_t)x0] == x1 - x0 + 1) hcore[row + (size_t)x] = 1;
        }
    }
    // Vertical erosion + alpha-deficit candidates (alpha < kDeficitAlpha). Low-alpha holes embedded in a partial-alpha
    // reflection region and near-opaque under-trusted rim pixels are included; component acceptance below rejects
    // components that are mostly confident background (alpha < 0.35), so real screen gaps stay background.
    std::vector<uint8_t> cand(n, 0);
    std::vector<int> vpref((size_t)h + 1, 0);
    for (int x = 0; x < w; ++x) {
        vpref[0] = 0;
        for (int y = 0; y < h; ++y) vpref[(size_t)y + 1] = vpref[(size_t)y] + (hcore[(size_t)y * (size_t)w + (size_t)x] ? 1 : 0);
        for (int y = 0; y < h; ++y) {
            const int y0 = std::max(0, y - r), y1 = std::min(h - 1, y + r);
            if (vpref[(size_t)y1 + 1] - vpref[(size_t)y0] != y1 - y0 + 1) continue;
            const size_t i = (size_t)y * (size_t)w + (size_t)x;
            if (alpha[i] < kDeficitAlpha) cand[i] = 1;
        }
    }
    // Connected components (4-neighbour); keep large alpha-deficit reflection holes only. A component qualifies
    // when at least half of its pixels are partial-or-low alpha (0.35 <= alpha < kDeficitAlpha): a reflection hole
    // with embedded low-alpha core is repaired as one region, while a mostly confident-background gap (e.g. real
    // screen gap inside the hint) is left untouched.
    const int minArea = std::max(1, (int)std::lround(0.0015 * (double)n));
    std::vector<uint8_t> vis(n, 0);
    std::vector<uint8_t> fillMask(n, 0);
    std::vector<size_t> stack, comp, seeds;
    int acceptedComponents = 0;
    for (size_t s = 0; s < n; ++s) {
        if (!cand[s] || vis[s]) continue;
        stack.clear();
        comp.clear();
        stack.push_back(s);
        vis[s] = 1;
        while (!stack.empty()) {
            const size_t p = stack.back();
            stack.pop_back();
            comp.push_back(p);
            const int x = (int)(p % (size_t)w), y = (int)(p / (size_t)w);
            if (x > 0) { const size_t q = p - 1; if (cand[q] && !vis[q]) { vis[q] = 1; stack.push_back(q); } }
            if (x + 1 < w) { const size_t q = p + 1; if (cand[q] && !vis[q]) { vis[q] = 1; stack.push_back(q); } }
            if (y > 0) { const size_t q = p - (size_t)w; if (cand[q] && !vis[q]) { vis[q] = 1; stack.push_back(q); } }
            if (y + 1 < h) { const size_t q = p + (size_t)w; if (cand[q] && !vis[q]) { vis[q] = 1; stack.push_back(q); } }
        }
        if ((int)comp.size() < minArea) continue;
        int partial = 0;
        for (size_t p : comp) if (alpha[p] >= kPartialAlpha) ++partial;
        if (partial * 2 < (int)comp.size()) continue;   // mostly confident background -> real screen gap
        ++acceptedComponents;
        for (size_t p : comp) {
            fillMask[p] = 1;
            seeds.push_back(p);
        }
    }
    if (!seeds.empty()) {
        // Geodesic expansion from the accepted hole through the remaining alpha-deficit pixels inside the hint
        // foreground (up to 2*r steps), so the under-trusted rim between the eroded core and the hint boundary is
        // repaired too and no semi-transparent outline/halo remains around the reflection area.
        std::vector<size_t> frontier = std::move(seeds), next;
        const int maxSteps = 2 * r;
        for (int step = 0; step < maxSteps && !frontier.empty(); ++step) {
            next.clear();
            for (size_t p : frontier) {
                const int x = (int)(p % (size_t)w), y = (int)(p / (size_t)w);
                auto tryAdd = [&](size_t q) {
                    if (!fillMask[q] && hint[q] > 0.5f && alpha[q] < kDeficitAlpha) {
                        fillMask[q] = 1;
                        next.push_back(q);
                    }
                };
                if (x > 0) tryAdd(p - 1);
                if (x + 1 < w) tryAdd(p + 1);
                if (y > 0) tryAdd(p - (size_t)w);
                if (y + 1 < h) tryAdd(p + (size_t)w);
            }
            frontier.swap(next);
        }
        for (size_t p = 0; p < n; ++p) {
            if (!fillMask[p]) continue;
            const float v = std::max(alpha[p], clamp01(hint[p]));
            if (v > alpha[p] + 1e-4f) {
                alpha[p] = v;
                out.repairedPixels++;
            }
        }
        out.components = acceptedComponents;
    }
    return out;
}

} // namespace rotoist
