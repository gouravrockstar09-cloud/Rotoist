// Rotoist core — matte post-processing
#pragma once
#include "common.h"

namespace rotoist {

void applyLevels(std::vector<float>& a, float black, float white, float gamma = 1.0f);
void binarize(std::vector<float>& a, float threshold);
void feather(std::vector<float>& a, int w, int h, float radiusPx);
// grow (>0) or shrink (<0) the matte by px (via distance transform on the thresholded matte, soft edge preserved)
void growShrink(std::vector<float>& a, int w, int h, float px);
// Connected-component cleanup (M3): FG components with area < sprinkleArea px are zeroed; BG holes not touching the
// border with area < holeArea px are filled with 1. Small components inside kept objects are not hardened.
// 0 disables the respective pass.
void cleanComponents(std::vector<float>& a, int w, int h, int sprinkleArea, int holeArea);
// Edge-aware guided filter (He et al., O(N) box windows). Guide = luma of guideImg (display sRGB RGB). radius px, eps.
void guidedFilter(std::vector<float>& alpha, const ImageF& guideImg, int radius, float eps);
// Edge-band temporal blend: a = (1-strength)*a + strength*prev where a or prev is in the soft band (0.02..0.98).
void temporalBlend(std::vector<float>& a, const std::vector<float>& prev, float strength);

} // namespace rotoist
