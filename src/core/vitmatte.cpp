#include "vitmatte.h"
#include "trimap.h"

namespace rotoist {

VitMatte::VitMatte(OrtRuntime& env, const std::string& model_path, bool use_cuda, int threads)
    : sess_(env, model_path, use_cuda, threads) {}

std::vector<float> VitMatte::refineHair(const ImageF& img, const std::vector<float>& trimap, float padFrac, int minPad, float ctxExpand, const CancelFn& cancelled, int maxGrid, int* tilesOut) {
    throwIfCancelled(cancelled);
    std::vector<float> a = refine(img, trimap, padFrac, minPad, 1.0f, cancelled, maxGrid, tilesOut);
    throwIfCancelled(cancelled);
    // Context pass: ONE coarse 1024 window over the expanded crop (the whole 2x crop resized once), not a tiled
    // 2x2/4x4 grid at full per-tile resolution. This is the intended "half-res context" pass and avoids 4x tiles.
    std::vector<float> b = refine(img, trimap, padFrac, minPad, ctxExpand, cancelled, 1, tilesOut);
    throwIfCancelled(cancelled);
    std::vector<float> out(a.size());
    for (size_t i = 0; i < a.size(); ++i) {
        if ((i & 0xFFFFF) == 0) throwIfCancelled(cancelled);
        float tm = trimap[i];
        if (tm > 0.75f) out[i] = 1.0f;
        else if (tm < 0.25f) out[i] = 0.0f;
        else out[i] = std::min(a[i], b[i]);
    }
    return out;
}

std::vector<float> VitMatte::refine(const ImageF& img, const std::vector<float>& trimap, float padFrac, int minPad, float expand, const CancelFn& cancelled, int maxGrid, int* tilesOut) {
    const int w = img.w, h = img.h;
    const size_t n = (size_t)w * h;
    std::vector<float> out(n, 0.0f);
    throwIfCancelled(cancelled);

    // bbox of trimap pixels that are not sure-BG
    int minx = w, miny = h, maxx = -1, maxy = -1;
    for (int y = 0; y < h; ++y) {
        if ((y & 255) == 0) throwIfCancelled(cancelled);
        for (int x = 0; x < w; ++x)
            if (trimap[(size_t)y * w + x] > 0.01f) {
                minx = std::min(minx, x); maxx = std::max(maxx, x);
                miny = std::min(miny, y); maxy = std::max(maxy, y);
            }
    }
    throwIfCancelled(cancelled);
    if (maxx < minx) return out;   // nothing to refine

    const float bw = (float)(maxx - minx + 1), bh = (float)(maxy - miny + 1);
    float sideLen = (std::max(bw, bh) * (1.0f + 2.0f * padFrac) + 2.0f * (float)minPad) * std::max(0.1f, expand);
    float cx = ((float)minx + (float)maxx + 1.0f) * 0.5f, cy = ((float)miny + (float)maxy + 1.0f) * 0.5f;
    float x0 = cx - sideLen * 0.5f, y0 = cy - sideLen * 0.5f;

    const int S = side_;
    const size_t plane = (size_t)S * S;

    // run ViTMatte on a square source window (wx, wy, wlen) resized to S x S; returns alpha [S*S]
    auto runWindow = [&](float wx, float wy, float wlen) -> std::vector<float> {
        throwIfCancelled(cancelled);
        std::vector<float> in(4 * plane);
        float px[3], tv[1];
        for (int v = 0; v < S; ++v) {
            if ((v & 127) == 0) throwIfCancelled(cancelled);
            float fy = wy + ((float)v + 0.5f) * wlen / (float)S - 0.5f;
            for (int u = 0; u < S; ++u) {
                float fx = wx + ((float)u + 0.5f) * wlen / (float)S - 0.5f;
                sampleBilinear(img.rgb.data(), w, h, 3, fx, fy, px);
                sampleBilinear(trimap.data(), w, h, 1, fx, fy, tv);
                size_t i = (size_t)v * S + u;
                for (int c = 0; c < 3; ++c) in[c * plane + i] = (clamp01(px[c]) - 0.5f) / 0.5f;
                in[3 * plane + i] = clamp01(tv[0]);
            }
        }
        throwIfCancelled(cancelled);
        NamedTensor t; t.shape = {1, 4, S, S}; t.data = std::move(in);
        auto res = sess_.run({t});
        throwIfCancelled(cancelled);
        return std::move(res[0].data);
    };

    auto addTiles = [&](int count) { if (tilesOut) *tilesOut += count; };

    const float kSingleThresh = (float)S * 1.02f;
    if (sideLen <= kSingleThresh || maxGrid == 1) {
        std::vector<float> alpha = runWindow(x0, y0, sideLen);
        addTiles(1);
        for (int y = 0; y < h; ++y) {
            if ((y & 255) == 0) throwIfCancelled(cancelled);
            for (int x = 0; x < w; ++x) {
                const size_t i = (size_t)y * w + x;
                const float tm = trimap[i];
                if (tm < 0.25f) { out[i] = 0.0f; continue; }
                if (tm > 0.75f) { out[i] = 1.0f; continue; }
                float fu = ((float)x + 0.5f - x0) * (float)S / sideLen - 0.5f;
                float fv = ((float)y + 0.5f - y0) * (float)S / sideLen - 0.5f;
                if (fu < -1.0f || fv < -1.0f || fu > (float)S || fv > (float)S) { out[i] = clamp01(tm); continue; }
                float a[1];
                sampleBilinear(alpha.data(), S, S, 1, fu, fv, a);
                out[i] = clamp01(a[0]);
            }
        }
        return out;
    }

    // ---- tiled inference: windows of at most S source pixels (1:1 detail), overlapping and blended ----
    int nt = (int)std::ceil(sideLen / (float)S);
    if (maxGrid > 1 && nt > maxGrid) nt = maxGrid;
    if (nt < 1) nt = 1;
    const float tileLen = sideLen / (float)nt * 1.18f;
    const float step = (nt > 1) ? (sideLen - tileLen) / (float)(nt - 1) : 0.0f;
    std::vector<float> acc(n, 0.0f), wsum(n, 0.0f);
    for (int ty = 0; ty < nt; ++ty) {
        for (int tx = 0; tx < nt; ++tx) {
            throwIfCancelled(cancelled);
            const float wx = x0 + tx * step, wy = y0 + ty * step;
            std::vector<float> alpha = runWindow(wx, wy, tileLen);
            addTiles(1);
            const int px0 = std::max(0, (int)std::floor(wx));
            const int px1 = std::min(w - 1, (int)std::ceil(wx + tileLen));
            const int py0 = std::max(0, (int)std::floor(wy));
            const int py1 = std::min(h - 1, (int)std::ceil(wy + tileLen));
            for (int y = py0; y <= py1; ++y) {
                const float v01 = ((float)y + 0.5f - wy) / tileLen;
                if (v01 < 0.0f || v01 > 1.0f) continue;
                const float wv = std::max(1e-3f, 2.0f * std::min(v01, 1.0f - v01));
                const float fv = ((float)y + 0.5f - wy) * (float)S / tileLen - 0.5f;
                for (int x = px0; x <= px1; ++x) {
                    const float u01 = ((float)x + 0.5f - wx) / tileLen;
                    if (u01 < 0.0f || u01 > 1.0f) continue;
                    const float wu = std::max(1e-3f, 2.0f * std::min(u01, 1.0f - u01));
                    const float fu = ((float)x + 0.5f - wx) * (float)S / tileLen - 0.5f;
                    float a[1];
                    sampleBilinear(alpha.data(), S, S, 1, fu, fv, a);
                    const size_t i = (size_t)y * w + x;
                    const float wgt = wu * wv;
                    acc[i] += clamp01(a[0]) * wgt;
                    wsum[i] += wgt;
                }
            }
        }
    }
    for (size_t i = 0; i < n; ++i) {
        if ((i & 0xFFFFF) == 0) throwIfCancelled(cancelled);
        const float tm = trimap[i];
        if (tm > 0.75f) out[i] = 1.0f;
        else if (tm < 0.25f) out[i] = 0.0f;
        else if (wsum[i] > 0.0f) out[i] = clamp01(acc[i] / wsum[i]);
        else out[i] = clamp01(tm);
    }
    return out;
}

} // namespace rotoist
