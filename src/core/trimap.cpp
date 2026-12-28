#include "trimap.h"

namespace rotoist {

static const float kBig = 1e12f;

static void edt1d(const float* f, int n, float* d) {
    std::vector<int> v((size_t)n);
    std::vector<float> z((size_t)n + 1);
    int k = 0; v[0] = 0; z[0] = -kBig; z[1] = kBig;
    for (int q = 1; q < n; ++q) {
        float s;
        while (true) {
            int p = v[k];
            s = ((f[q] + (float)q * q) - (f[p] + (float)p * p)) / (2.0f * (q - p));
            if (s <= z[k]) { --k; } else break;
        }
        ++k; v[k] = q; z[k] = s; z[k + 1] = kBig;
    }
    k = 0;
    for (int q = 0; q < n; ++q) {
        while (z[k + 1] < (float)q) ++k;
        int p = v[k];
        d[q] = (float)(q - p) * (q - p) + f[p];
    }
}

std::vector<float> edt2d(const std::vector<float>& f, int w, int h) {
    std::vector<float> tmp((size_t)w * h), out((size_t)w * h);
    for (int y = 0; y < h; ++y) edt1d(&f[(size_t)y * w], w, &tmp[(size_t)y * w]);
    std::vector<float> col((size_t)h), dcol((size_t)h);
    for (int x = 0; x < w; ++x) {
        for (int y = 0; y < h; ++y) col[y] = tmp[(size_t)y * w + x];
        edt1d(col.data(), h, dcol.data());
        for (int y = 0; y < h; ++y) out[(size_t)y * w + x] = std::sqrt(dcol[y]);
    }
    return out;
}

std::vector<float> makeTrimap(const MaskF& mask, float erode, float dilate, const std::vector<float>* guide) {
    const int w = mask.w, h = mask.h;
    const size_t n = (size_t)w * h;
    std::vector<float> fin(n), fout(n);
    bool any = false;
    for (size_t i = 0; i < n; ++i) {
        bool fg = mask.a[i] > 0.5f;
        fin[i] = fg ? kBig : 0.0f;
        fout[i] = fg ? 0.0f : kBig;
        any = any || fg;
    }
    std::vector<float> tri(n, 0.0f);
    if (!any) return tri;

    std::vector<float> din = edt2d(fin, w, h);    // >0 inside FG: distance to nearest BG
    std::vector<float> dout = edt2d(fout, w, h);  // >0 inside BG: distance to nearest FG

    // per connected FG component: maximum inside distance → erosion cap = ½ thickness
    std::vector<int> comp(n, -1);
    std::vector<float> compMaxIn;
    std::vector<int> stack;
    for (size_t s = 0; s < n; ++s) {
        if (mask.a[s] <= 0.5f || comp[s] != -1) continue;
        int id = (int)compMaxIn.size();
        float mx = 0.0f;
        stack.clear(); stack.push_back((int)s); comp[s] = id;
        while (!stack.empty()) {
            int p = stack.back(); stack.pop_back();
            mx = std::max(mx, din[p]);
            int x = p % w, y = p / w;
            const int dx[4] = {1, -1, 0, 0}, dy[4] = {0, 0, 1, -1};
            for (int k = 0; k < 4; ++k) {
                int nx = x + dx[k], ny = y + dy[k];
                if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
                int ni = ny * w + nx;
                if (mask.a[ni] > 0.5f && comp[ni] == -1) { comp[ni] = id; stack.push_back(ni); }
            }
        }
        compMaxIn.push_back(mx);
    }

    const float di = std::max(0.0f, dilate);
    const bool hasGuide = (guide != nullptr && guide->size() == n);
    for (size_t i = 0; i < n; ++i) {
        bool fg = mask.a[i] > 0.5f;
        if (fg) {
            float cap = 0.5f * compMaxIn[comp[i]];
            float er = std::min(std::max(0.0f, erode), cap);
            bool agree = hasGuide && ((*guide)[i] > 0.6f);
            if (agree) er *= 0.5f;
            tri[i] = (din[i] > er + 0.5f) ? 1.0f : kTrimapUnknown;
        } else {
            float d = di;
            if (hasGuide) {
                bool agree = ((*guide)[i] < 0.4f);
                d = agree ? (di * 0.5f) : (di * 1.25f);
            }
            tri[i] = (dout[i] > d + 0.5f) ? 0.0f : kTrimapUnknown;
        }
    }
    return tri;
}

} // namespace rotoist
