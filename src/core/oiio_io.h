// Rotoist core — image & sequence I/O via OpenImageIO
#pragma once
#include "common.h"

namespace rotoist {

struct ReadOptions {
    std::string layer;                  // empty = auto
    std::string colorspace = "auto";    // auto | srgb | linear
    std::string ocioSpace;              // non-empty: stored values are in this OCIO color space -> convert to scene_linear
    std::string ocioConfig;             // OCIO config path ("" = $OCIO)
};
ImageF readImage(const std::string& path, const ReadOptions& opt = {});
// scene-linear RGB (EXR: values as stored; non-EXR: sRGB -> linear; "srgb"/"linear" override as in readImage).
// Values are not clamped to 1 (HDR preserved), negatives clamped to 0. Used for CorridorKey plate staging.
ImageF readImageLinear(const std::string& path, const ReadOptions& opt = {});
// header only (no pixels): w/h/data window/full window/pixel aspect/path
ImageF readImageInfo(const std::string& path);
// first channel as raw float32, no colour transform (cached alpha / mask data)
std::vector<float> readGrayRaw(const std::string& path, int* w = nullptr, int* h = nullptr);

struct WriteOptions {
    std::string exr_compression = "zip";
    int bits = 0;                       // 0 = per-format default (EXR half=16, TIFF/PNG/JP2 16, DPX 10, 8-bit formats 8)
    std::string matte_channel = "A";    // EXR only: "A" (default) | "Y" | "RGB"
    std::string gray_channel = "A";     // writeGray() EXR single-channel name: "A" (default) | "Y" (cv2-readable)
};
void writeMatte(const std::string& path, const ImageF& src, const std::vector<float>& alpha, const WriteOptions& opt = {});
// generic single-channel image (mask / debug EXR/PNG)
void writeGray(const std::string& path, int w, int h, const std::vector<float>& data, const WriteOptions& opt = {});

// multi-layer matte AOV bundle: one RGBA layer per input (matte replicated into R/G/B/A, named "<layer>.R/G/B/A")
struct AovLayerInput { std::string name; std::string pattern; };
struct AovBundleResult { int width = 0; int height = 0; int frames = 0; std::vector<std::string> layers; };
AovBundleResult writeAovBundle(const std::string& outPattern, const std::vector<AovLayerInput>& layers,
                               int first, int last, const WriteOptions& opt = {});
// write a 3-channel RGB image (EXR half by default / float for bits=32, channel names R,G,B keep cv2 BGR order)
void writeRgbImage(const std::string& path, int w, int h, const std::vector<float>& rgb, const WriteOptions& opt = {});
// RGBA cutout (RGB + alpha). rgb = 3ch interleaved in the output encoding (scene-linear for EXR, display sRGB for
// PNG/TIFF/TGA/WebP); alpha 0..1. Supports .exr (RGBA half/float, unclamped RGB), .png/.tif (RGBA 8/16 bit),
// .tga/.webp (RGBA 8-bit). Other extensions throw (format has no alpha channel).
void writeCutout(const std::string& path, const ImageF& meta, const std::vector<float>& rgb, const std::vector<float>& alpha, const WriteOptions& opt = {});

std::string inputFormatList();
std::string outputFormatList();

struct Sequence {
    std::string pattern;     // either printf-style (%04d) or '#' padded
    bool printf_style = false;
    int pad = 4;
    std::string dir, prefix, ext;
    std::vector<int> frames;
    int first = 0, last = 0, step = 1;
    std::string describe() const;
};
Sequence resolveSequence(const std::string& input, int first = INT32_MIN, int last = INT32_MAX, int step = 1);
std::string framePath(const Sequence& s, int frame);
// formats an output pattern containing '#' runs or printf tokens (or returns it unchanged if none)
std::string formatOutPath(const std::string& pattern, int frame);
// returns an output pattern given a file pattern or directory
std::string outputPattern(const std::string& out, const Sequence& in, const std::string& tag = "matte", const std::string& ext_override = "");

} // namespace rotoist
