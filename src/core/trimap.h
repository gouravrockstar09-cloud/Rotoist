// Rotoist core — distance transform trimap generation
#pragma once
#include "common.h"

namespace rotoist {

// Euclidean distance transform helpers (squared distances in input, returns euclidean distances)
std::vector<float> edt2d(const std::vector<float>& f, int w, int h);

// trimap values: 0 = sure BG, 128/255 = unknown, 1 = sure FG (matches ViTMatte training/processor)
inline constexpr float kTrimapUnknown = 128.0f / 255.0f;

// mask: binary/soft matte (values > 0.5 = FG). erode/dilate in pixels.
// Erosion is capped per FG connected component at half its maximum inside distance (thin objects keep a FG core).
// guide (optional, full-frame foreground probability 0..1 from BiRefNet HR-matting):
//   agree FG (guide > 0.6)  -> erode threshold halved
//   agree BG (guide < 0.4)  -> dilate threshold halved
//   disagree                -> unknown band widened (dilate * 1.25), FG erosion unchanged
std::vector<float> makeTrimap(const MaskF& mask, float erode, float dilate, const std::vector<float>* guide = nullptr);

} // namespace rotoist
