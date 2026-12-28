#include "birefnet.h"

namespace rotoist {

BiRefNetGuide::BiRefNetGuide(OrtRuntime& env, const std::string& model_path, bool use_cuda, int threads)
    : sess_(env, model_path, use_cuda, threads) {}

std::vector<float> BiRefNetGuide::predict(const ImageF& img) {
    const int S = side_;
    const size_t plane = (size_t)S * S;
    std::vector<float> res = resizeBilinear(img.rgb.data(), img.w, img.h, 3, S, S);
    static const float mean[3] = {0.485f, 0.456f, 0.406f};
    static const float stdv[3] = {0.229f, 0.224f, 0.225f};
    NamedTensor t; t.shape = {1, 3, S, S}; t.data.resize(plane * 3);
    for (size_t i = 0; i < plane; ++i)
        for (int c = 0; c < 3; ++c)
            t.data[c * plane + i] = (clamp01(res[i * 3 + c]) - mean[c]) / stdv[c];
    auto o = sess_.run({t});
    std::vector<float> prob(plane);
    for (size_t i = 0; i < plane; ++i) {
        float v = std::clamp(o[0].data[i], -30.0f, 30.0f);
        prob[i] = 1.0f / (1.0f + std::exp(-v));
    }
    return resizeBilinear(prob.data(), S, S, 1, img.w, img.h);
}

} // namespace rotoist
