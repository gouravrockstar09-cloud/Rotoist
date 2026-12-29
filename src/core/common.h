// Rotoist core — common types & helpers
#pragma once
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iostream>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace rotoist {

// Cooperative cancellation for long GPU tile loops. Callers pass a callback that polls an atomic flag;
// long-running loops call throwIfCancelled() between tiles/inferences so cancel responds in seconds.
using CancelFn = std::function<bool()>;
struct JobCancelled : std::runtime_error {
    JobCancelled() : std::runtime_error("cancelled") {}
};
inline void throwIfCancelled(const CancelFn& cancelled) {
    if (cancelled && cancelled()) throw JobCancelled();
}

struct ImageF {
    int w = 0, h = 0;
    std::vector<float> rgb;      // 3ch interleaved, display-referred sRGB [0,1]
    int data_x = 0, data_y = 0;
    int full_x = 0, full_y = 0, full_w = 0, full_h = 0;
    float pixel_aspect = 1.0f;
    bool from_exr = false;
    std::string path;
    float& at(int x, int y, int c) { return rgb[((size_t)y * w + x) * 3 + c]; }
    float at(int x, int y, int c) const { return rgb[((size_t)y * w + x) * 3 + c]; }
};

struct MaskF {
    int w = 0, h = 0;
    std::vector<float> a;        // [w*h], 0..1 (or binary 0/1)
    float& at(int x, int y) { return a[(size_t)y * w + x]; }
    float at(int x, int y) const { return a[(size_t)y * w + x]; }
};

inline float clamp01(float v) { return v < 0.0f ? 0.0f : (v > 1.0f ? 1.0f : v); }

inline float linearToSrgb(float c) {
    if (!(c > 0.0f)) return 0.0f;
    if (c > 1.0f) c = 1.0f;
    return c <= 0.0031308f ? 12.92f * c : 1.055f * std::pow(c, 1.0f / 2.4f) - 0.055f;
}
inline float srgbToLinear(float c) {
    if (!(c > 0.0f)) return 0.0f;
    if (c > 1.0f) c = 1.0f;
    return c <= 0.04045f ? c / 12.92f : std::pow((c + 0.055f) / 1.055f, 2.4f);
}

// Bilinear sample of an interleaved float image (clamp-to-edge). c = channels.
inline void sampleBilinear(const float* src, int w, int h, int c, float fx, float fy, float* out) {
    fx = std::max(0.0f, std::min((float)w - 1.0f, fx));
    fy = std::max(0.0f, std::min((float)h - 1.0f, fy));
    int x0 = (int)std::floor(fx), y0 = (int)std::floor(fy);
    int x1 = std::min(x0 + 1, w - 1), y1 = std::min(y0 + 1, h - 1);
    float ax = fx - x0, ay = fy - y0;
    const float* p00 = src + ((size_t)y0 * w + x0) * c;
    const float* p10 = src + ((size_t)y0 * w + x1) * c;
    const float* p01 = src + ((size_t)y1 * w + x0) * c;
    const float* p11 = src + ((size_t)y1 * w + x1) * c;
    for (int k = 0; k < c; ++k) {
        float top = p00[k] * (1 - ax) + p10[k] * ax;
        float bot = p01[k] * (1 - ax) + p11[k] * ax;
        out[k] = top * (1 - ay) + bot * ay;
    }
}

// Resize interleaved image (any channels) bilinear.
inline std::vector<float> resizeBilinear(const float* src, int sw, int sh, int c, int dw, int dh) {
    std::vector<float> dst((size_t)dw * dh * c);
    std::vector<float> tmp(c);
    const float sx = (float)sw / (float)dw, sy = (float)sh / (float)dh;
    for (int y = 0; y < dh; ++y) {
        float fy = (y + 0.5f) * sy - 0.5f;
        for (int x = 0; x < dw; ++x) {
            float fx = (x + 0.5f) * sx - 0.5f;
            sampleBilinear(src, sw, sh, c, fx, fy, tmp.data());
            float* d = dst.data() + ((size_t)y * dw + x) * c;
            for (int k = 0; k < c; ++k) d[k] = tmp[k];
        }
    }
    return dst;
}

inline double nowMs() {
    using namespace std::chrono;
    return duration<double, std::milli>(steady_clock::now().time_since_epoch()).count();
}

inline void logInfo(const std::string& s) {
    std::cout << s << std::endl;
}

} // namespace rotoist
