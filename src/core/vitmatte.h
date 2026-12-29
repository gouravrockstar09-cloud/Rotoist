// Rotoist core — ViTMatte ONNX trimap-based refinement
#pragma once
#include "ort_env.h"

namespace rotoist {

class VitMatte {
public:
    // model_path: vitmatte-small.onnx or vitmatte-base.onnx (static 1024x1024, 4ch input)
    VitMatte(OrtRuntime& env, const std::string& model_path, bool use_cuda, int threads = 4);
    // img: display-referred RGB; trimap: full frame (0 / 128/255 / 1). Returns full-frame alpha.
    // expand > 1 enlarges the processed crop (centred on the trimap bbox) → lower effective resolution, more context.
    // maxGrid > 1 caps tiled inference to maxGrid x maxGrid (coarser tiles); 1 forces one full-window pass.
    // cancelled is polled between tiles; tilesOut (optional) receives the number of model windows run.
    std::vector<float> refine(const ImageF& img, const std::vector<float>& trimap, float padFrac = 0.10f, int minPad = 32,
                              float expand = 1.0f, const CancelFn& cancelled = {}, int maxGrid = 0, int* tilesOut = nullptr);
    // Hair pass (AIMATTE-inspired two-scale consensus): run a full-size pass and a 2x-context (half-res) pass;
    // in the unknown trimap band keep min(alpha_full, alpha_ctx) — a soft edge survives only where both passes
    // see it; sure-FG interiors stay 1, sure-BG stays 0.
    std::vector<float> refineHair(const ImageF& img, const std::vector<float>& trimap, float padFrac = 0.10f, int minPad = 32,
                                  float ctxExpand = 2.0f, const CancelFn& cancelled = {}, int maxGrid = 0, int* tilesOut = nullptr);
private:
    OrtSession sess_;
    int side_ = 1024;
};

} // namespace rotoist
