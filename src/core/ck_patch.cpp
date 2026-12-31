#include "ck_patch.h"
#include "trimap.h"
#include <limits>

namespace rotoist {

static int holeErosionRadius(int w, int h) {
    return std::max(2, (int)std::lround(0.002 * (double)std::max(w, h)));
}

// Erode hint > 0.5 by radius r (square window, clipped at image border -> border treated as foreground,
// matching the previous reflection-repair core mask). Separable horizontal/vertical pass with prefix sums.
static std::vector<uint8_t> erodeHintCore(const std::vector<float>& hint, int w, int h, int r) {
    const size_t n = (size_t)w * (size_t)h;
    std::vector<uint8_t> tmp(n, 0), core(n, 0);
    std::vector<int> pref((size_t)std::max(w, h) + 1, 0);
    for (int y = 0; y < h; ++y) {
        const size_t row = (size_t)y * (size_t)w;
        pref[0] = 0;
        for (int x = 0; x < w; ++x) pref[(size_t)x + 1] = pref[(size_t)x] + (hint[row + (size_t)x] > 0.5f ? 1 : 0);
        for (int x = 0; x < w; ++x) {
            const int x0 = std::max(0, x - r), x1 = std::min(w - 1, x + r);
            if (pref[(size_t)x1 + 1] - pref[(size_t)x0] == x1 - x0 + 1) tmp[row + (size_t)x] = 1;
        }
    }
    for (int x = 0; x < w; ++x) {
        pref[0] = 0;
        for (int y = 0; y < h; ++y) pref[(size_t)y + 1] = pref[(size_t)y] + (tmp[(size_t)y * (size_t)w + (size_t)x] ? 1 : 0);
        for (int y = 0; y < h; ++y) {
            const int y0 = std::max(0, y - r), y1 = std::min(h - 1, y + r);
            if (pref[(size_t)y1 + 1] - pref[(size_t)y0] == y1 - y0 + 1) core[(size_t)y * (size_t)w + (size_t)x] = 1;
        }
    }
    return core;
}

CkHoleAnalysis detectCkHoleComponents(const std::vector<float>& hint, const std::vector<float>& alpha,
                                      int w, int h, const CkHoleParams& params) {
    CkHoleAnalysis out;
    out.w = w; out.h = h;
    if (w <= 0 || h <= 0) return out;
    const size_t n = (size_t)w * (size_t)h;
    if (hint.size() != n || alpha.size() != n) return out;

    const int r = holeErosionRadius(w, h);
    std::vector<uint8_t> core = erodeHintCore(hint, w, h, r);

    std::vector<uint8_t> cand(n, 0);
    for (size_t i = 0; i < n; ++i) {
        if (!core[i]) continue;
        if (alpha[i] >= params.deficitAlpha) continue;
        if ((hint[i] - alpha[i]) <= params.mismatch) continue;
        cand[i] = 1;
    }

    const int minArea = std::max(1, (int)std::lround((double)params.minAreaFrac * (double)n));
    std::vector<uint8_t> vis(n, 0);
    std::vector<size_t> stack, comp;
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
        int x0 = w, y0 = h, x1 = 0, y1 = 0;
        for (size_t p : comp) {
            if (alpha[p] >= params.partialAlpha) ++partial;
            const int x = (int)(p % (size_t)w), y = (int)(p / (size_t)w);
            x0 = std::min(x0, x); y0 = std::min(y0, y); x1 = std::max(x1, x + 1); y1 = std::max(y1, y + 1);
        }
        const float partialFrac = (float)partial / (float)comp.size();
        if (partialFrac < params.minPartialFrac) continue;
        CkHoleComponent c;
        c.x0 = x0; c.y0 = y0; c.x1 = x1; c.y1 = y1;
        c.area = (int)comp.size();
        c.partialCount = partial;
        c.partialFrac = partialFrac;
        c.mask.assign((size_t)(x1 - x0) * (size_t)(y1 - y0), 0);
        const int bw = x1 - x0;
        for (size_t p : comp) {
            const int x = (int)(p % (size_t)w), y = (int)(p / (size_t)w);
            c.mask[(size_t)(y - y0) * (size_t)bw + (size_t)(x - x0)] = 1;
        }
        out.components.push_back(std::move(c));
    }
    std::sort(out.components.begin(), out.components.end(),
              [](const CkHoleComponent& a, const CkHoleComponent& b) { return a.area > b.area; });
    return out;
}

// Apply one object matte to one hole component: confirm coverage, build a dilated + feathered gate around
// the hole, and union (max) the object matte through the gate. Interior hole pixels get alpha = matte (1.0
// where the object matte is sure foreground).
static int applyMatteToComponent(const CkHoleComponent& c, const std::vector<float>& objectMatte,
                                 std::vector<float>& alpha, int w, int h, const CkHoleParams& params,
                                 int& confirmed, int& skipped, std::vector<std::string>& logs) {
    const int bw = c.x1 - c.x0, bh = c.y1 - c.y0;
    if (bw <= 0 || bh <= 0 || c.mask.size() != (size_t)bw * (size_t)bh) return 0;
    // Object-matte confirmation inside the hole: fraction of hole pixels where object matte >= 0.5.
    int covered = 0;
    for (int y = 0; y < bh; ++y) {
        const size_t row = (size_t)(c.y0 + y) * (size_t)w + (size_t)c.x0;
        for (int x = 0; x < bw; ++x) {
            if (!c.mask[(size_t)y * (size_t)bw + (size_t)x]) continue;
            if (objectMatte[row + (size_t)x] >= 0.5f) ++covered;
        }
    }
    const float coverage = (float)covered / (float)std::max(1, c.area);
    char b[360];
    if (coverage < params.confirmCoverage) {
        ++skipped;
        std::snprintf(b, sizeof b, "hole patch: skip bbox x %d-%d y %d-%d area %d - object matte coverage %.1f%% < %.0f%%",
                      c.x0, c.x1, c.y0, c.y1, c.area, coverage * 100.0f, params.confirmCoverage * 100.0f);
        logs.push_back(b);
        return 0;
    }
    ++confirmed;

    const int r = holeErosionRadius(w, h);
    const int dilate = params.patchDilatePx > 0 ? params.patchDilatePx : 2 * r;
    const int feather = params.patchFeatherPx > 0 ? params.patchFeatherPx : r;
    const int rx0 = std::max(0, c.x0 - dilate - feather);
    const int ry0 = std::max(0, c.y0 - dilate - feather);
    const int rx1 = std::min(w, c.x1 + dilate + feather);
    const int ry1 = std::min(h, c.y1 + dilate + feather);
    const int lw = rx1 - rx0, lh = ry1 - ry0;
    if (lw <= 0 || lh <= 0) return 0;

    // Local component mask.
    std::vector<uint8_t> m((size_t)lw * (size_t)lh, 0);
    for (int y = 0; y < bh; ++y) {
        const int ly = c.y0 + y - ry0;
        const int lx0 = c.x0 - rx0;
        for (int x = 0; x < bw; ++x)
            if (c.mask[(size_t)y * (size_t)bw + (size_t)x]) m[(size_t)ly * (size_t)lw + (size_t)(lx0 + x)] = 1;
    }

    // Separable binary dilation by `dilate`.
    std::vector<uint8_t> t((size_t)lw * (size_t)lh, 0), dil((size_t)lw * (size_t)lh, 0);
    std::vector<int> pref((size_t)std::max(lw, lh) + 1, 0);
    for (int y = 0; y < lh; ++y) {
        pref[0] = 0;
        for (int x = 0; x < lw; ++x) pref[(size_t)x + 1] = pref[(size_t)x] + (m[(size_t)y * (size_t)lw + (size_t)x] ? 1 : 0);
        for (int x = 0; x < lw; ++x) {
            const int xa = std::max(0, x - dilate), xb = std::min(lw - 1, x + dilate);
            if (pref[(size_t)xb + 1] - pref[(size_t)xa] > 0) t[(size_t)y * (size_t)lw + (size_t)x] = 1;
        }
    }
    for (int x = 0; x < lw; ++x) {
        pref[0] = 0;
        for (int y = 0; y < lh; ++y) pref[(size_t)y + 1] = pref[(size_t)y] + (t[(size_t)y * (size_t)lw + (size_t)x] ? 1 : 0);
        for (int y = 0; y < lh; ++y) {
            const int ya = std::max(0, y - dilate), yb = std::min(lh - 1, y + dilate);
            if (pref[(size_t)yb + 1] - pref[(size_t)ya] > 0) dil[(size_t)y * (size_t)lw + (size_t)x] = 1;
        }
    }

    // Box-blur the dilated mask by `feather` -> smooth gate (1 inside the hole, ramps to 0 outside the margin).
    std::vector<float> g1((size_t)lw * (size_t)lh, 0.0f), gate((size_t)lw * (size_t)lh, 0.0f);
    for (int y = 0; y < lh; ++y) {
        pref[0] = 0;
        for (int x = 0; x < lw; ++x) pref[(size_t)x + 1] = pref[(size_t)x] + (dil[(size_t)y * (size_t)lw + (size_t)x] ? 1 : 0);
        for (int x = 0; x < lw; ++x) {
            const int xa = std::max(0, x - feather), xb = std::min(lw - 1, x + feather);
            g1[(size_t)y * (size_t)lw + (size_t)x] = (float)(pref[(size_t)xb + 1] - pref[(size_t)xa]) / (float)(xb - xa + 1);
        }
    }
    for (int x = 0; x < lw; ++x) {
        std::vector<float> fp((size_t)lh + 1, 0.0f);
        for (int y = 0; y < lh; ++y) fp[(size_t)y + 1] = fp[(size_t)y] + g1[(size_t)y * (size_t)lw + (size_t)x];
        for (int y = 0; y < lh; ++y) {
            const int ya = std::max(0, y - feather), yb = std::min(lh - 1, y + feather);
            gate[(size_t)y * (size_t)lw + (size_t)x] = (fp[(size_t)yb + 1] - fp[(size_t)ya]) / (float)(yb - ya + 1);
        }
    }

    int patched = 0;
    for (int y = 0; y < lh; ++y) {
        const size_t row = (size_t)(ry0 + y) * (size_t)w + (size_t)rx0;
        for (int x = 0; x < lw; ++x) {
            const float g = gate[(size_t)y * (size_t)lw + (size_t)x];
            if (g <= 0.0f) continue;
            const size_t idx = row + (size_t)x;
            const float v = clamp01(objectMatte[idx]) * g;
            if (v > alpha[idx] + 1e-5f) {
                alpha[idx] = v;
                ++patched;
            }
        }
    }
    std::snprintf(b, sizeof b, "hole patch: bbox x %d-%d y %d-%d area %d - object matte coverage %.1f%%, patched %d px",
                  c.x0, c.x1, c.y0, c.y1, c.area, coverage * 100.0f, patched);
    logs.push_back(b);
    return patched;
}

CkPatchResult applyCkHoleMatte(const std::vector<float>& hint, std::vector<float>& alpha,
                               const std::vector<float>& objectMatte, int w, int h,
                               const CkHoleParams& params) {
    CkPatchResult res;
    if (w <= 0 || h <= 0) return res;
    const size_t n = (size_t)w * (size_t)h;
    if (hint.size() != n || alpha.size() != n || objectMatte.size() != n) return res;
    CkHoleAnalysis ha = detectCkHoleComponents(hint, alpha, w, h, params);
    res.holeComponents = (int)ha.components.size();
    for (const auto& c : ha.components) {
        const int px = applyMatteToComponent(c, objectMatte, alpha, w, h, params, res.confirmedComponents, res.skippedComponents, res.logs);
        res.patchedPixels += px;
    }
    return res;
}

CkPatchResult patchCkHoleFrame(const ImageF& img, const std::vector<float>& hint, std::vector<float>& alpha,
                               Sam31& sam, VitMatte& vit, const CkHoleParams& params,
                               const CancelFn& cancelled) {
    CkPatchResult res;
    const int w = img.w, h = img.h;
    if (w <= 0 || h <= 0) return res;
    const size_t n = (size_t)w * (size_t)h;
    if (hint.size() != n || alpha.size() != n || img.rgb.size() != n * 3) return res;
    CkHoleAnalysis ha = detectCkHoleComponents(hint, alpha, w, h, params);
    res.holeComponents = (int)ha.components.size();
    if (ha.components.empty()) return res;

    const int margin = params.samMarginPx > 0 ? params.samMarginPx
                                              : std::max(8, (int)std::lround(0.0015 * (double)std::max(w, h)));
    for (const auto& c : ha.components) {
        throwIfCancelled(cancelled);
        const float box[4] = {
            (float)std::max(0, c.x0 - margin),
            (float)std::max(0, c.y0 - margin),
            (float)std::min(w, c.x1 + margin),
            (float)std::min(h, c.y1 + margin)
        };
        MaskF samMask;
        std::vector<float> matte;
        try {
            const double ts = nowMs();
            samMask = sam.segment(img, {}, box);
            res.samMs += nowMs() - ts;
            if (samMask.w != w || samMask.h != h || samMask.a.size() != n)
                throw std::runtime_error("SAM mask size mismatch");
            throwIfCancelled(cancelled);
            // Object confirmation: SAM must actually cover the selection/CorridorKey mismatch area; if SAM
            // segments something else (or nothing) skip this patch instead of trusting the selection blindly.
            const int bw = c.x1 - c.x0, bh = c.y1 - c.y0;
            int samCovered = 0;
            for (int y = 0; y < bh; ++y) {
                const size_t row = (size_t)(c.y0 + y) * (size_t)w + (size_t)c.x0;
                for (int x = 0; x < bw; ++x) {
                    if (!c.mask[(size_t)y * (size_t)bw + (size_t)x]) continue;
                    if (samMask.a[row + (size_t)x] >= 0.5f) ++samCovered;
                }
            }
            const float samCov = (float)samCovered / (float)std::max(1, c.area);
            if (samCov < params.confirmCoverage) {
                ++res.skippedComponents;
                char b[360];
                std::snprintf(b, sizeof b, "hole patch: skip bbox x %d-%d y %d-%d area %d - SAM object coverage %.1f%% < %.0f%%",
                              c.x0, c.x1, c.y0, c.y1, c.area, samCov * 100.0f, params.confirmCoverage * 100.0f);
                res.logs.push_back(b);
                continue;
            }
            // Generate the object matte with ViTMatte using the failing selection hole as the mask prompt
            // (sure-FG interior = hole component, unknown band around it refined against the plate). This
            // covers the full failing object area, including embedded low-alpha cores and soft rim edges.
            MaskF promptMask;
            promptMask.w = w; promptMask.h = h;
            promptMask.a.assign(n, 0.0f);
            for (int y = 0; y < bh; ++y) {
                const size_t row = (size_t)(c.y0 + y) * (size_t)w + (size_t)c.x0;
                for (int x = 0; x < bw; ++x)
                    if (c.mask[(size_t)y * (size_t)bw + (size_t)x]) promptMask.a[row + (size_t)x] = 1.0f;
            }
            const double tm = nowMs();
            std::vector<float> tri = makeTrimap(promptMask, params.trimapErode, params.trimapDilate);
            int tiles = 0;
            matte = vit.refine(img, tri, params.vitmattePad, 32, 1.0f, cancelled, 0, &tiles);
            res.samTiles += tiles;
            res.matteMs += nowMs() - tm;
            throwIfCancelled(cancelled);
            if (matte.size() != n) throw std::runtime_error("ViTMatte output size mismatch");
            { char lb[200]; std::snprintf(lb, sizeof lb, "hole patch: SAM confirmed object on bbox x %d-%d y %d-%d (coverage %.1f%%); generating ViTMatte object matte", c.x0, c.x1, c.y0, c.y1, samCov * 100.0f); res.logs.push_back(lb); }
        } catch (const JobCancelled&) {
            throw;
        } catch (const std::exception& e) {
            ++res.skippedComponents;
            char b[420];
            std::snprintf(b, sizeof b, "hole patch: skip bbox x %d-%d y %d-%d area %d - object matte failed: %s",
                          c.x0, c.x1, c.y0, c.y1, c.area, e.what());
            res.logs.push_back(b);
            continue;
        }
        const int px = applyMatteToComponent(c, matte, alpha, w, h, params, res.confirmedComponents, res.skippedComponents, res.logs);
        res.patchedPixels += px;
    }
    return res;
}

} // namespace rotoist
