// Rotoist core — OpenColorIO helpers via OpenImageIO's ColorConfig (bundled OCIO 2.6).
#pragma once
#include "common.h"

namespace rotoist {

struct OcioConfigInfo {
    bool ok = false;
    std::string path;            // resolved config path ("" = $OCIO / OIIO default)
    std::string name;            // config name when reported
    std::string sceneLinear;     // name of the "scene_linear" role colour space
    std::string error;
    std::vector<std::string> spaces;
};

// Opens the OCIO config (explicit path; "" = $OCIO) and lists color spaces + scene_linear role.
OcioConfigInfo ocioInspect(const std::string& configPath);

// Converts interleaved RGB float pixels (n pixels) from `srcSpace` to `dstSpace`.
// `dstSpace` may be the keyword "scene_linear" (resolved through the config role). Throws on error.
void ocioConvert(float* rgbInterleaved, size_t pixels, const std::string& srcSpace, const std::string& dstSpace, const std::string& configPath);

// Convert RGB pixels to the config's scene_linear role space (used by the image reader for "Input OCIO space").
void ocioToLinear(float* rgbInterleaved, size_t pixels, const std::string& srcSpace, const std::string& configPath);

} // namespace rotoist
