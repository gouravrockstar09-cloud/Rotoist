#include "post.h"
#include "trimap.h"

namespace rotoist {

void applyLevels(std::vector<float>& a, float black, float white, float gamma) {
    float d = white - black;
    if (std::fabs(d) < 1e-6f) return;
    for (auto& v : a) {
        float t = (v - black) / d;
        t = clamp01(t);
        if (gamma != 1.0f && gamma > 0.0f) t = std::pow(t, 1.0f / gamma);
        v = t;
    }
}

void binarize(std::vector<float>& a, float threshold) {
    for (auto& v : a) v = (v >= threshold) ? 1.0f : 0.0f;
}

static void boxBlur1d(std::vector<float>& a, int w, int h, int radius, bool horizontal) {
    if (radius <= 0) return;
    std::vector<float> tmp(a.size());
    const int len = horizontal ? w : h;
    const int lines = horizontal ? h : w;
    for (int l = 0; l < lines; ++l) {
        auto idx = [&](int i) -> size_t { return horizontal ? (size_t)l * w + i : (size_t)i * w + l; };
        double sum = 0.0;
        for (int i = -radius; i <= radius; ++i) sum += a[idx(std::clamp(i, 0, len - 1))];
        for (int i = 0; i < len; ++i) {
            tmp[idx(i)] = (float)(sum / (2 * radius + 1));
            int add = std::clamp(i + radius + 1, 0, len - 1), sub = std::clamp(i - radius, 0, len - 1);
            sum += a[idx(add)] - a[idx(sub)];
        }
    }
    a.swap(tmp);
}

void feather(std::vector<float>& a, int w, int h, float radiusPx) {
    if (radiusPx <= 0.1f) return;
    // 3 box passes approximate a Gaussian
    int r = std::max(1, (int)std::lround(radiusPx / 1.7f));
    for (int p = 0; p < 3; ++p) { boxBlur1d(a, w, h, r, true); boxBlur1d(a, w, h, r, false); }
}

void growShrink(std::vector<float>& a, int w, int h, float px) {
    if (std::fabs(px) < 1e-3f) return;
    const size_t n = (size_t)w * h;
    // signed distance to the 0.5 boundary: positive inside
    std::vector<float> fin(n), fout(n);
    for (size_t i = 0; i < n; ++i) { bool fg = a[i] > 0.5f; fin[i] = fg ? 1e12f : 0.0f; fout[i] = fg ? 0.0f : 1e12f; }
    auto din = edt2d(fin, w, h), dout = edt2d(fout, w, h);
    for (size_t i = 0; i < n; ++i) {
        float s = (a[i] > 0.5f) ? din[i] : -dout[i];        // positive inside matte
        a[i] = clamp01(0.5f + (s - px));
    }
}

void cleanComponents(std::vector<float>& a, int w, int h, int sprinkleArea, int holeArea) {
    if (sprinkleArea <= 0 && holeArea <= 0) return;
    const size_t n = (size_t)w * h;
    std::vector<int> label(n, -1);
    std::vector<int> q; q.reserve(1024);
    std::vector<int> comp;
    const int dx[4] = {1, -1, 0, 0}, dy[4] = {0, 0, 1, -1};
    auto bfs = [&](int start, int lab, bool fg) {
        q.clear(); q.push_back(start); label[(size_t)start] = lab; comp.clear();
        for (size_t qi = 0; qi < q.size(); ++qi) {
            int p = q[qi]; comp.push_back(p);
            int x = p % w, y = p / w;
            for (int k = 0; k < 4; ++k) {
                int nx = x + dx[k], ny = y + dy[k];
                if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
                int ni = ny * w + nx;
                if (label[(size_t)ni] == -1 && ((a[(size_t)ni] > 0.5f) == fg)) { label[(size_t)ni] = lab; q.push_back(ni); }
            }
        }
    };
    int lab = 0;
    // 1) remove small FG components (kept components keep their soft values untouched)
    if (sprinkleArea > 0) {
        for (size_t i = 0; i < n; ++i) {
            if (a[i] > 0.5f && label[i] == -1) {
                bfs((int)i, lab++, true);
                if ((int)comp.size() < sprinkleArea) for (int p : comp) a[(size_t)p] = 0.0f;
            }
        }
    }
    // 2) fill small BG holes (BG components not touching the image border)
    if (holeArea > 0) {
        std::fill(label.begin(), label.end(), -1);
        for (size_t i = 0; i < n; ++i) {
            if (a[i] > 0.5f || label[i] != -1) continue;
            q.clear(); q.push_back((int)i); label[i] = 0; comp.clear();
            bool border = false;
            for (size_t qi = 0; qi < q.size(); ++qi) {
                int p = q[qi]; comp.push_back(p);
                int x = p % w, y = p / w;
                if (x == 0 || y == 0 || x == w - 1 || y == h - 1) border = true;
                for (int k = 0; k < 4; ++k) {
                    int nx = x + dx[k], ny = y + dy[k];
                    if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
                    int ni = ny * w + nx;
                    if (a[(size_t)ni] <= 0.5f && label[(size_t)ni] == -1) { label[(size_t)ni] = 0; q.push_back(ni); }
                }
            }
            if (!border && (int)comp.size() < holeArea) for (int p : comp) a[(size_t)p] = 1.0f;
        }
    }
}

// clamped-edge box mean (radius r → window 2r+1), O(N), separable
static void boxMean(const std::vector<float>& src, std::vector<float>& dst, int w, int h, int r) {
    const float inv = 1.0f / (float)(2 * r + 1);
    std::vector<float> tmp((size_t)w * h);
    for (int y = 0; y < h; ++y) {
        const float* s = &src[(size_t)y * w];
        float* d = &tmp[(size_t)y * w];
        double sum = 0.0;
        for (int i = -r; i <= r; ++i) sum += s[std::clamp(i, 0, w - 1)];
        for (int x = 0; x < w; ++x) {
            d[x] = (float)(sum * inv);
            sum += s[std::clamp(x + r + 1, 0, w - 1)] - s[std::clamp(x - r, 0, w - 1)];
        }
    }
    dst.resize((size_t)w * h);
    for (int x = 0; x < w; ++x) {
        double sum = 0.0;
        for (int i = -r; i <= r; ++i) sum += tmp[(size_t)std::clamp(i, 0, h - 1) * w + x];
        for (int y = 0; y < h; ++y) {
            dst[(size_t)y * w + x] = (float)(sum * inv);
            sum += tmp[(size_t)std::clamp(y + r + 1, 0, h - 1) * w + x] - tmp[(size_t)std::clamp(y - r, 0, h - 1) * w + x];
        }
    }
}

void guidedFilter(std::vector<float>& alpha, const ImageF& guideImg, int radius, float eps) {
    if (radius <= 0 || guideImg.w <= 0 || guideImg.h <= 0) return;
    const int w = guideImg.w, h = guideImg.h;
    const size_t n = (size_t)w * h;
    if (alpha.size() != n || guideImg.rgb.size() != n * 3) return;
    std::vector<float> I(n), p(n), Ip(n), II(n), meanI(n), meanP(n), corrI(n), corrIP(n), a(n), b(n), meanA(n), meanB(n);
    for (size_t i = 0; i < n; ++i) {
        const float* c = &guideImg.rgb[i * 3];
        I[i] = 0.2126f * c[0] + 0.7152f * c[1] + 0.0722f * c[2];
        p[i] = alpha[i];
        II[i] = I[i] * I[i];
        Ip[i] = I[i] * p[i];
    }
    boxMean(I, meanI, w, h, radius);
    boxMean(p, meanP, w, h, radius);
    boxMean(II, corrI, w, h, radius);
    boxMean(Ip, corrIP, w, h, radius);
    for (size_t i = 0; i < n; ++i) {
        float varI = corrI[i] - meanI[i] * meanI[i];
        float covIP = corrIP[i] - meanI[i] * meanP[i];
        a[i] = covIP / (varI + eps);
        b[i] = meanP[i] - a[i] * meanI[i];
    }
    boxMean(a, meanA, w, h, radius);
    boxMean(b, meanB, w, h, radius);
    for (size_t i = 0; i < n; ++i) alpha[i] = clamp01(meanA[i] * I[i] + meanB[i]);
}

void temporalBlend(std::vector<float>& a, const std::vector<float>& prev, float strength) {
    if (strength <= 0.0f || prev.size() != a.size()) return;
    const float s = clamp01(strength);
    const float k = 1.0f - s;
    for (size_t i = 0; i < a.size(); ++i) {
        float x = a[i], y = prev[i];
        bool bandX = (x > 0.02f && x < 0.98f), bandY = (y > 0.02f && y < 0.98f);
        if (bandX || bandY) a[i] = clamp01(k * x + s * y);
    }
}

} // namespace rotoist
