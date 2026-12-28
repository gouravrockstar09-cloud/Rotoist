#include "sam31.h"

namespace rotoist {

static NamedTensor makeTensor(std::vector<int64_t> shape, std::vector<float> data) {
    NamedTensor t; t.shape = std::move(shape); t.data = std::move(data); return t;
}

Sam31::Sam31(OrtRuntime& env, const std::string& d, bool cuda, int threads)
    : enc1008_(env, d + "/onnx/encoder-fp16-1008.onnx", cuda, threads),
      inter1008_(env, d + "/onnx/interactive-1008.onnx", cuda, threads),
      encTrack_(env, d + "/onnx/encoder-fp16-504-tracking.onnx", cuda, threads),
      seedSess_(env, d + "/onnx/tracking-seed.onnx", cuda, threads),
      stepSess_(env, d + "/onnx/tracking-step.onnx", cuda, threads),
      stepFixed_(env, d + "/onnx/tracking-step-fixed.onnx", cuda, threads) {
    // fixed bank size (6) from tracking-step-fixed input "frame_image" shape[1]
    (void)fixedCount_;
}

// RGB 0..255, NCHW float32, bilinear resize to side x side (matches promc example: no normalization)
NamedTensor Sam31::rgbTensor(const ImageF& img, int side) const {
    std::vector<float> res = resizeBilinear(img.rgb.data(), img.w, img.h, 3, side, side);
    const size_t plane = (size_t)side * side;
    NamedTensor t;
    t.shape = {1, 3, side, side};
    t.data.resize(plane * 3);
    for (size_t i = 0; i < plane; ++i)
        for (int c = 0; c < 3; ++c)
            t.data[c * plane + i] = clamp01(res[i * 3 + c]) * 255.0f;
    return t;
}

static MaskF resizeLogitsToMask(const std::vector<float>& logits, int lw, int lh, int w, int h) {
    std::vector<float> up = resizeBilinear(logits.data(), lw, lh, 1, w, h);
    MaskF m; m.w = w; m.h = h; m.a.resize((size_t)w * h);
    for (size_t i = 0; i < m.a.size(); ++i) m.a[i] = (up[i] > 0.0f) ? 1.0f : 0.0f;
    return m;
}

MaskF Sam31::segment(const ImageF& img, const std::vector<PointPrompt>& pts, const float* box) {
    if (pts.empty() && !box) throw std::runtime_error("Sam31::segment: no prompt given");
    // entries: points (label 0/1), optional box corners (2,3), then terminator (4)
    struct E { float x, y; int type; };
    std::vector<E> e;
    for (auto& p : pts) e.push_back({p.x, p.y, p.label == 0 ? 0 : 1});
    if (box) { e.push_back({box[0], box[1], 2}); e.push_back({box[2], box[3], 3}); }
    e.push_back({0.0f, 0.0f, 4});
    const int N = (int)e.size();
    std::vector<float> coords((size_t)N * 2), types((size_t)N * 5, 0.0f);
    for (int i = 0; i < N; ++i) {
        coords[i * 2 + 0] = e[i].x / (float)img.w;
        coords[i * 2 + 1] = e[i].y / (float)img.h;
        types[i * 5 + e[i].type] = 1.0f;
    }

    NamedTensor rgb = rgbTensor(img, 1008);
    auto f = enc1008_.run({rgb});
    auto o = inter1008_.run({f[0], f[1], f[2],
                             makeTensor({1, N, 2}, coords),
                             makeTensor({1, N, 5}, types)});
    // outputs: masks [1,4,288,288], ious [1,4]
    const float* ious = o[1].data.data();
    int best = 0;
    for (int i = 1; i < 4; ++i) if (ious[i] > ious[best]) best = i;
    std::vector<float> logits((size_t)288 * 288);
    std::copy(o[0].data.begin() + (size_t)best * 288 * 288, o[0].data.begin() + (size_t)(best + 1) * 288 * 288, logits.begin());
    MaskF m = resizeLogitsToMask(logits, 288, 288, img.w, img.h);
    return m;
}

NamedTensor Sam31::encTrackRun(const ImageF& img, std::vector<NamedTensor>& outs) {
    NamedTensor rgb = rgbTensor(img, 504);
    outs = encTrack_.run({rgb});   // 0 interactive_lowres,1 interactive_hires2,2 interactive_hires4,3 video_lowres,4 video_hires2,5 video_hires4
    return rgb;
}

void Sam31::seed(const ImageF& img, const std::vector<float>& mask01) {
    std::vector<NamedTensor> f;
    encTrackRun(img, f);
    // seed logits: binary mask (mask>0.5) bilinear resized to 576x576 -> alpha*2048-1024
    std::vector<float> bin(mask01.size());
    for (size_t i = 0; i < bin.size(); ++i) bin[i] = (mask01[i] > 0.5f) ? 1.0f : 0.0f;
    std::vector<float> small = resizeBilinear(bin.data(), img.w, img.h, 1, 576, 576);
    for (auto& v : small) v = v * 2048.0f - 1024.0f;
    auto out = seedSess_.run({f[0], f[3], makeTensor({1, 1, 576, 576}, small)});
    for (int k = 0; k < 3; ++k) { prompt_[k] = out[k]; bank_[k] = out[k]; }
    bootstrapped_ = false;
}

bool Sam31::step(const ImageF& img, MaskF& out, float& score) {
    if (bank_[0].data.empty()) throw std::runtime_error("Sam31::step: seed() must be called first");
    std::vector<NamedTensor> f;
    encTrackRun(img, f);
    bool fixed = !bootstrapped_ && bank_[0].shape.size() >= 2 && bank_[0].shape[1] == fixedCount_;
    std::vector<NamedTensor> feeds = {f[3], f[4], f[5], prompt_[0], prompt_[1], prompt_[2], bank_[0], bank_[1], bank_[2]};
    auto o = (fixed ? stepFixed_ : stepSess_).run(feeds);
    // outputs: masks, scores, next_image, next_memory, next_pointer, frame_image_bank, frame_memory_bank, frame_pointer_bank
    score = o[1].data[0];
    bool present = std::isfinite(score) && score > 0.0f;
    out.w = img.w; out.h = img.h;
    if (present) {
        if (!bootstrapped_) { bank_[0] = o[2]; bank_[1] = o[3]; bank_[2] = o[4]; }
        else { bank_[0] = o[5]; bank_[1] = o[6]; bank_[2] = o[7]; }
        bootstrapped_ = true;
        out = resizeLogitsToMask(o[0].data, 144, 144, img.w, img.h);
    } else {
        out.a.assign((size_t)img.w * img.h, 0.0f);
    }
    return present;
}

} // namespace rotoist
