#include "sam3_text.h"

namespace rotoist {

Sam3Text::Sam3Text(OrtRuntime& env, const std::string& d, const std::string& vocab_txt, bool cuda, int threads)
    : tok_(vocab_txt),
      enc_(env, d + "/sam3_image_encoder_fused_fp16.onnx", cuda, threads),
      lang_(env, d + "/sam3_language_encoder_fp16.onnx", cuda, threads),
      dec_(env, d + "/sam3_decoder_fp16.onnx", cuda, threads) {}

std::vector<TextDetection> Sam3Text::detect(const ImageF& img, const std::string& text, float scoreThr, int maxKeep) {
    const int W = img.w, H = img.h;
    // ---- tokens [1,32] int64 (stored as float, cast in OrtSession) ----
    std::vector<int64_t> tk = tok_.tokenize(text, 32);
    NamedTensor tokT; tokT.shape = {1, 32};
    tokT.data.resize(tk.size());
    for (size_t i = 0; i < tk.size(); ++i) tokT.data[i] = (float)tk[i];

    // ---- image: RGB uint8 [3,1008,1008] ----
    const int S = 1008; const size_t plane = (size_t)S * S;
    std::vector<float> res = resizeBilinear(img.rgb.data(), W, H, 3, S, S);
    NamedTensor imgT; imgT.shape = {3, S, S}; imgT.data.resize(plane * 3);
    for (size_t i = 0; i < plane; ++i)
        for (int c = 0; c < 3; ++c)
            imgT.data[c * plane + i] = std::round(clamp01(res[i * 3 + c]) * 255.0f);

    // ---- language encoder ----
    auto L = lang_.run({tokT});     // text_attention_mask [1,32], text_memory [32,1,256], text_embeds [32,1,1024]
    // ---- image encoder ----
    auto E = enc_.run({imgT});      // vis_pos 0..2, fpn 0..2, image_embeddings, hires1, hires2
    // ---- decoder: inputs in graph order ----
    NamedTensor boxCoords, boxLabels, boxMasks;
    boxCoords.shape = {16, 1, 4}; boxCoords.data.assign(64, 0.0f);
    boxLabels.shape = {16, 1}; boxLabels.data.assign(16, 1.0f);
    boxMasks.shape = {1, 16}; boxMasks.data.assign(16, 1.0f);
    auto D = dec_.run({E[2], E[3], E[4], E[5], L[0], L[1], boxCoords, boxLabels, boxMasks});
    // outputs: boxes [N,4] normalized xyxy, scores [N], masks [N,1,288,288] (sigmoid), mask_logits
    if (D.size() < 3) throw std::runtime_error("SAM 3 text decoder returned fewer than 3 outputs");
    const auto& scores = D[1].data;
    const auto& boxes = D[0].data;
    const auto& masks = D[2].data;
    const int N = (int)scores.size();
    std::vector<int> idx;
    for (int i = 0; i < N; ++i) if (scores[i] > scoreThr) idx.push_back(i);
    std::sort(idx.begin(), idx.end(), [&](int a, int b) { return scores[a] > scores[b]; });
    if ((int)idx.size() > maxKeep) idx.resize(maxKeep);

    std::vector<TextDetection> out;
    for (int i : idx) {
        if ((size_t)(i + 1) * 288 * 288 > masks.size() || (size_t)(i + 1) * 4 > boxes.size())
            throw std::runtime_error("SAM 3 text decoder output size mismatch");
        TextDetection d;
        d.score = scores[i];
        for (int k = 0; k < 4; ++k) d.box[k] = boxes[(size_t)i * 4 + k];
        const float* m = masks.data() + (size_t)i * 288 * 288;
        std::vector<float> up = resizeBilinear(m, 288, 288, 1, W, H);
        d.mask.w = W; d.mask.h = H; d.mask.a.resize((size_t)W * H);
        for (size_t k = 0; k < d.mask.a.size(); ++k) d.mask.a[k] = (up[k] > 0.5f) ? 1.0f : 0.0f;
        out.push_back(std::move(d));
    }
    return out;
}

} // namespace rotoist
