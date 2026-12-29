#include "oiio_io.h"
#include "ocio.h"
#include <OpenImageIO/imageio.h>
#include <regex>
#include <set>
#include <map>

namespace fs = std::filesystem;

namespace rotoist {

static std::string lower(std::string s) { for (auto& c : s) c = (char)std::tolower((unsigned char)c); return s; }
static std::string upper(std::string s) { for (auto& c : s) c = (char)std::toupper((unsigned char)c); return s; }

// ------------------------------------------------------------------ reader
// Pick R/G/B (and A) channel indices from an ImageSpec honouring an optional layer prefix.
static void selectRgbChannels(const OIIO::ImageSpec& spec, const std::string& layer, int& ri, int& gi, int& bi, int& ai) {
    const int n = spec.nchannels;
    const std::vector<std::string>& names = spec.channelnames;
    auto findExact = [&](const std::string& nm) -> int {
        for (int i = 0; i < n; ++i) if (names[i] == nm) return i;
        return -1;
    };
    ri = -1; gi = -1; bi = -1; ai = -1;
    if (!layer.empty()) {
        std::string L = layer;
        ri = findExact(L + ".R"); gi = findExact(L + ".G"); bi = findExact(L + ".B");
        if (ri < 0) { ri = findExact(L + ".red"); gi = findExact(L + ".green"); bi = findExact(L + ".blue"); }
        ai = findExact(L + ".A");
    }
    if (ri < 0) { // exact R/G/B
        ri = findExact("R"); gi = findExact("G"); bi = findExact("B");
    }
    if (ri < 0 || gi < 0 || bi < 0) { // layered auto: find any prefix with .R/.G/.B
        std::vector<std::string> prefOrder = {"", "rgba.", "RGB.", "beauty.", "beauty_linear.", "primary.", "rgb."};
        auto tryPrefix = [&](const std::string& p) {
            int r = findExact(p + "R"), g = findExact(p + "G"), b = findExact(p + "B");
            if (r >= 0 && g >= 0 && b >= 0) { ri = r; gi = g; bi = b; return true; }
            return false;
        };
        bool ok = false;
        for (auto& p : prefOrder) if (!p.empty() && tryPrefix(p)) { ok = true; break; }
        if (!ok) {
            // scan for first "<prefix>.R"
            for (int i = 0; i < n && !ok; ++i) {
                const std::string& nm = names[i];
                auto pos = nm.rfind(".R");
                if (pos != std::string::npos && pos + 2 == nm.size()) {
                    std::string pre = nm.substr(0, pos + 1);
                    if (findExact(pre + "G") >= 0 && findExact(pre + "B") >= 0) { ri = i; gi = findExact(pre + "G"); bi = findExact(pre + "B"); ok = true; }
                }
            }
        }
        if (!ok) { ri = findExact("r"); gi = findExact("g"); bi = findExact("b"); }
    }
    if (ai < 0) ai = findExact("A");
}

ImageF readImage(const std::string& path, const ReadOptions& opt) {
    auto in = OIIO::ImageInput::open(path);
    if (!in) throw std::runtime_error("cannot open image: " + path + " (" + OIIO::geterror() + ")");
    const OIIO::ImageSpec& spec = in->spec();
    const int w = spec.width, h = spec.height, n = spec.nchannels;
    if (w <= 0 || h <= 0 || n <= 0) { in->close(); throw std::runtime_error("empty image: " + path); }
    std::vector<float> buf((size_t)w * h * n);
    if (!in->read_image(0, 0, 0, n, OIIO::TypeDesc::FLOAT, buf.data())) {
        std::string e = in->geterror(); in->close();
        throw std::runtime_error("read failed: " + path + " (" + e + ")");
    }
    in->close();

    int ri = -1, gi = -1, bi = -1, ai = -1;
    selectRgbChannels(spec, opt.layer, ri, gi, bi, ai);

    ImageF img;
    img.w = w; img.h = h;
    img.rgb.resize((size_t)w * h * 3);
    img.data_x = spec.x; img.data_y = spec.y;
    img.full_x = spec.full_x; img.full_y = spec.full_y;
    img.full_w = spec.full_width; img.full_h = spec.full_height;
    img.pixel_aspect = spec.get_float_attribute("pixelAspectRatio", 1.0f);
    img.from_exr = (lower(fs::path(path).extension().string()) == ".exr");
    img.path = path;

    if (!opt.ocioSpace.empty()) {
        // stored values are in opt.ocioSpace -> scene-linear (OCIO) -> display sRGB for the models
        std::vector<float> lin((size_t)w * h * 3);
        const bool rgb3 = (ri >= 0 && gi >= 0 && bi >= 0);
        for (size_t i = 0; i < (size_t)w * h; ++i) {
            float c[3];
            if (rgb3) { c[0] = buf[i * n + ri]; c[1] = buf[i * n + gi]; c[2] = buf[i * n + bi]; }
            else if (n == 1) { c[0] = c[1] = c[2] = buf[i * n]; }
            else { c[0] = buf[i * n]; c[1] = buf[i * n + std::min(1, n - 1)]; c[2] = buf[i * n + std::min(2, n - 1)]; }
            for (int k = 0; k < 3; ++k) lin[i * 3 + k] = c[k];
        }
        ocioToLinear(lin.data(), (size_t)w * h, opt.ocioSpace, opt.ocioConfig);
        for (size_t i = 0; i < lin.size(); ++i) img.rgb[i] = clamp01(linearToSrgb(clamp01(lin[i])));
        return img;
    }

    bool is_linear;
    if (opt.colorspace == "linear") is_linear = true;
    else if (opt.colorspace == "srgb") is_linear = false;
    else is_linear = img.from_exr;                   // Auto: EXR = scene-linear, integer formats = display sRGB

    const bool gray = (ri < 0 || gi < 0 || bi < 0);
    for (size_t i = 0; i < (size_t)w * h; ++i) {
        float c[3];
        if (ri >= 0 && gi >= 0 && bi >= 0) { c[0] = buf[i * n + ri]; c[1] = buf[i * n + gi]; c[2] = buf[i * n + bi]; }
        else if (n == 1) { c[0] = c[1] = c[2] = buf[i * n]; }
        else { c[0] = buf[i * n]; c[1] = buf[i * n + std::min(1, n - 1)]; c[2] = buf[i * n + std::min(2, n - 1)]; }
        for (int k = 0; k < 3; ++k) {
            float v = c[k];
            if (is_linear) v = linearToSrgb(v);
            img.rgb[i * 3 + k] = clamp01(v);
        }
    }
    (void)gray; (void)ai;
    return img;
}

ImageF readImageLinear(const std::string& path, const ReadOptions& opt) {
    auto in = OIIO::ImageInput::open(path);
    if (!in) throw std::runtime_error("cannot open image: " + path + " (" + OIIO::geterror() + ")");
    const OIIO::ImageSpec& spec = in->spec();
    const int w = spec.width, h = spec.height, n = spec.nchannels;
    if (w <= 0 || h <= 0 || n <= 0) { in->close(); throw std::runtime_error("empty image: " + path); }
    std::vector<float> buf((size_t)w * h * n);
    if (!in->read_image(0, 0, 0, n, OIIO::TypeDesc::FLOAT, buf.data())) {
        std::string e = in->geterror(); in->close();
        throw std::runtime_error("read failed: " + path + " (" + e + ")");
    }
    in->close();
    int ri = -1, gi = -1, bi = -1, ai = -1;
    selectRgbChannels(spec, opt.layer, ri, gi, bi, ai);

    ImageF img;
    img.w = w; img.h = h;
    img.rgb.resize((size_t)w * h * 3);
    img.data_x = spec.x; img.data_y = spec.y;
    img.full_x = spec.full_x; img.full_y = spec.full_y;
    img.full_w = spec.full_width; img.full_h = spec.full_height;
    img.pixel_aspect = spec.get_float_attribute("pixelAspectRatio", 1.0f);
    img.from_exr = (lower(fs::path(path).extension().string()) == ".exr");
    img.path = path;

    if (!opt.ocioSpace.empty()) {
        // stored values are in opt.ocioSpace -> scene-linear (OCIO), unclamped above 1 (HDR preserved)
        std::vector<float> lin((size_t)w * h * 3);
        const bool rgb3 = (ri >= 0 && gi >= 0 && bi >= 0);
        for (size_t i = 0; i < (size_t)w * h; ++i) {
            float c[3];
            if (rgb3) { c[0] = buf[i * n + ri]; c[1] = buf[i * n + gi]; c[2] = buf[i * n + bi]; }
            else if (n == 1) { c[0] = c[1] = c[2] = buf[i * n]; }
            else { c[0] = buf[i * n]; c[1] = buf[i * n + std::min(1, n - 1)]; c[2] = buf[i * n + std::min(2, n - 1)]; }
            for (int k = 0; k < 3; ++k) lin[i * 3 + k] = c[k];
        }
        ocioToLinear(lin.data(), (size_t)w * h, opt.ocioSpace, opt.ocioConfig);
        for (size_t i = 0; i < lin.size(); ++i) img.rgb[i] = std::max(0.0f, lin[i]);
        return img;
    }

    // scene-linear output: EXR values are already linear; other formats are display sRGB unless opt.colorspace says otherwise
    bool linearize;
    if (opt.colorspace == "srgb") linearize = true;
    else if (opt.colorspace == "linear") linearize = false;
    else linearize = !img.from_exr;                 // Auto
    const bool rgb = (ri >= 0 && gi >= 0 && bi >= 0);
    for (size_t i = 0; i < (size_t)w * h; ++i) {
        float c[3];
        if (rgb) { c[0] = buf[i * n + ri]; c[1] = buf[i * n + gi]; c[2] = buf[i * n + bi]; }
        else if (n == 1) { c[0] = c[1] = c[2] = buf[i * n]; }
        else { c[0] = buf[i * n]; c[1] = buf[i * n + std::min(1, n - 1)]; c[2] = buf[i * n + std::min(2, n - 1)]; }
        for (int k = 0; k < 3; ++k) {
            float v = c[k];
            if (linearize) v = srgbToLinear(clamp01(v));
            img.rgb[i * 3 + k] = std::max(0.0f, v);
        }
    }
    return img;
}

ImageF readImageInfo(const std::string& path) {
    auto in = OIIO::ImageInput::open(path);
    if (!in) throw std::runtime_error("cannot open image: " + path + " (" + OIIO::geterror() + ")");
    const OIIO::ImageSpec& spec = in->spec();
    ImageF img;
    img.w = spec.width; img.h = spec.height;
    img.data_x = spec.x; img.data_y = spec.y;
    img.full_x = spec.full_x; img.full_y = spec.full_y;
    img.full_w = spec.full_width; img.full_h = spec.full_height;
    img.pixel_aspect = spec.get_float_attribute("pixelAspectRatio", 1.0f);
    img.from_exr = (lower(fs::path(path).extension().string()) == ".exr");
    img.path = path;
    in->close();
    if (img.w <= 0 || img.h <= 0) throw std::runtime_error("empty image: " + path);
    return img;
}

std::vector<float> readGrayRaw(const std::string& path, int* wOut, int* hOut) {
    auto in = OIIO::ImageInput::open(path);
    if (!in) throw std::runtime_error("cannot open image: " + path + " (" + OIIO::geterror() + ")");
    const OIIO::ImageSpec& spec = in->spec();
    const int w = spec.width, h = spec.height, n = spec.nchannels;
    if (w <= 0 || h <= 0 || n <= 0) { in->close(); throw std::runtime_error("empty image: " + path); }
    std::vector<float> buf((size_t)w * h * n);
    if (!in->read_image(0, 0, 0, n, OIIO::TypeDesc::FLOAT, buf.data())) {
        std::string e = in->geterror(); in->close();
        throw std::runtime_error("read failed: " + path + " (" + e + ")");
    }
    in->close();
    std::vector<float> out((size_t)w * h);
    for (size_t i = 0; i < out.size(); ++i) out[i] = buf[i * n];
    if (wOut) *wOut = w;
    if (hOut) *hOut = h;
    return out;
}

// ------------------------------------------------------------------ writer
struct OutLayout { int nch; OIIO::TypeDesc type; std::vector<std::string> names; int mode; };
// mode: 0 = single gray, 1 = RGB replicate

static OutLayout layoutFor(const std::string& ext, int bits, const std::string& exrChannel = "A") {
    OutLayout L;
    std::string e = lower(ext);
    if (e == ".exr") {
        L.type = (bits == 32) ? OIIO::TypeDesc::FLOAT : OIIO::TypeDesc::HALF;
        std::string ch = upper(exrChannel);
        if (ch == "RGB") { L.nch = 3; L.mode = 1; L.names = {"R", "G", "B"}; }
        else if (ch == "Y") { L.nch = 1; L.mode = 0; L.names = {"Y"}; }
        else { L.nch = 1; L.mode = 0; L.names = {"A"}; }
    } else if (e == ".dpx") {
        L.nch = 3; L.mode = 1; L.names = {"R", "G", "B"}; L.type = OIIO::TypeDesc::UINT16;
    } else if (e == ".tif" || e == ".tiff") {
        if (bits == 8) { L.nch = 1; L.mode = 0; L.names = {"Y"}; L.type = OIIO::TypeDesc::UINT8; }
        else if (bits == 32) { L.nch = 1; L.mode = 0; L.names = {"Y"}; L.type = OIIO::TypeDesc::FLOAT; }
        else { L.nch = 1; L.mode = 0; L.names = {"Y"}; L.type = OIIO::TypeDesc::UINT16; }
    } else if (e == ".png") {
        L.nch = 1; L.mode = 0; L.names = {"Y"};
        L.type = (bits == 8) ? OIIO::TypeDesc::UINT8 : OIIO::TypeDesc::UINT16;
    } else if (e == ".jp2" || e == ".j2k" || e == ".jpeg2000") {
        L.nch = 3; L.mode = 1; L.names = {"R", "G", "B"}; L.type = (bits == 8) ? OIIO::TypeDesc::UINT8 : OIIO::TypeDesc::UINT16;
    } else if (e == ".hdr") {
        L.nch = 3; L.mode = 1; L.names = {"R", "G", "B"}; L.type = OIIO::TypeDesc::FLOAT;
    } else if (e == ".pgm" || e == ".pnm" || e == ".ppm" || e == ".pbm") {
        L.nch = 1; L.mode = 0; L.names = {"Y"}; L.type = OIIO::TypeDesc::UINT16;
    } else if (e == ".jpg" || e == ".jpeg" || e == ".tga" || e == ".bmp" || e == ".webp" || e == ".gif" || e == ".sgi" || e == ".ico") {
        L.nch = 3; L.mode = 1; L.names = {"R", "G", "B"}; L.type = OIIO::TypeDesc::UINT8;
    } else {
        L.nch = 1; L.mode = 0; L.names = {"A"}; L.type = OIIO::TypeDesc::HALF;
    }
    return L;
}

static void writeSpec(const std::string& path, const OutLayout& L, const OIIO::ImageSpec& base, int w, int h,
                      const float* srcInterleaved, int srcC, int replicateMode, const WriteOptions& opt) {
    OIIO::ImageSpec spec(w, h, L.nch, L.type);
    spec.x = base.x; spec.y = base.y; spec.width = w; spec.height = h;
    spec.full_x = base.full_x; spec.full_y = base.full_y; spec.full_width = base.full_width; spec.full_height = base.full_height;
    spec.attribute("pixelAspectRatio", base.get_float_attribute("pixelAspectRatio", 1.0f));
    spec.channelnames = L.names;
    std::string e = lower(fs::path(path).extension().string());
    if (e == ".exr") {
        spec.attribute("compression", opt.exr_compression);
    }
    if (e == ".dpx") {
        int bits = opt.bits > 0 ? opt.bits : 10;
        spec.attribute("oiio:BitsPerSample", bits);
        spec.attribute("oiio:ColorSpace", "linear");
    }
    if (e == ".webp") spec.attribute("lossless", 1);
    std::string err;
    std::vector<float> data((size_t)w * h * L.nch);
    for (size_t i = 0; i < (size_t)w * h; ++i) {
        if (replicateMode == 0) data[i] = clamp01(srcInterleaved[i * srcC]);
        else { data[i * 3] = clamp01(srcInterleaved[i * srcC]); data[i * 3 + 1] = data[i * 3]; data[i * 3 + 2] = data[i * 3]; }
    }
    fs::path p(path);
    if (p.has_parent_path()) fs::create_directories(p.parent_path());
    auto out = OIIO::ImageOutput::create(path);
    if (!out) throw std::runtime_error("no OIIO writer for " + path + " (" + OIIO::geterror() + ")");
    if (!out->open(path, spec)) { err = out->geterror(); throw std::runtime_error("cannot open output " + path + ": " + err); }
    if (!out->write_image(OIIO::TypeDesc::FLOAT, data.data())) { err = out->geterror(); out->close(); throw std::runtime_error("write failed " + path + ": " + err); }
    out->close();
}

void writeMatte(const std::string& path, const ImageF& src, const std::vector<float>& alpha, const WriteOptions& opt) {
    if ((int)alpha.size() != src.w * src.h) throw std::runtime_error("writeMatte: alpha size mismatch");
    OutLayout L = layoutFor(fs::path(path).extension().string(), opt.bits, opt.matte_channel);
    OIIO::ImageSpec base(src.w, src.h, 3, OIIO::TypeDesc::FLOAT);
    base.x = src.data_x; base.y = src.data_y; base.width = src.w; base.height = src.h;
    base.full_x = src.full_x; base.full_y = src.full_y; base.full_width = src.full_w; base.full_height = src.full_h;
    base.attribute("pixelAspectRatio", src.pixel_aspect);
    writeSpec(path, L, base, src.w, src.h, alpha.data(), 1, L.mode, opt);
}

void writeGray(const std::string& path, int w, int h, const std::vector<float>& data, const WriteOptions& opt) {
    if ((int)data.size() != w * h) throw std::runtime_error("writeGray: size mismatch");
    const std::string e = lower(fs::path(path).extension().string());
    OutLayout L = layoutFor(e, opt.bits ? opt.bits : 32, e == ".exr" ? opt.gray_channel : "A");
    if (L.mode == 1) { // keep gray for debug masks
        L.nch = 1; L.mode = 0; L.names = {opt.gray_channel.empty() ? "Y" : opt.gray_channel};
    }
    OIIO::ImageSpec base(w, h, 1, OIIO::TypeDesc::FLOAT);
    base.full_x = 0; base.full_y = 0; base.full_width = w; base.full_height = h;
    WriteOptions o = opt; if (!o.bits) o.bits = 32;
    writeSpec(path, L, base, w, h, data.data(), 1, 0, o);
}

void writeRgbImage(const std::string& path, int w, int h, const std::vector<float>& rgb, const WriteOptions& opt) {
    if (rgb.size() != (size_t)w * h * 3) throw std::runtime_error("writeRgbImage: rgb size mismatch");
    const std::string e = lower(fs::path(path).extension().string());
    OIIO::ImageSpec spec(w, h, 3, OIIO::TypeDesc::FLOAT);
    spec.channelnames = {"R", "G", "B"};
    spec.full_x = 0; spec.full_y = 0; spec.full_width = w; spec.full_height = h;
    if (e == ".exr") {
        spec.format = (opt.bits == 32) ? OIIO::TypeDesc::FLOAT : OIIO::TypeDesc::HALF;
        spec.attribute("compression", opt.exr_compression);
    }
    fs::path p(path);
    if (p.has_parent_path()) fs::create_directories(p.parent_path());
    auto out = OIIO::ImageOutput::create(path);
    if (!out) throw std::runtime_error("no OIIO writer for " + path + " (" + OIIO::geterror() + ")");
    std::string err;
    if (!out->open(path, spec)) { err = out->geterror(); throw std::runtime_error("cannot open output " + path + ": " + err); }
    if (!out->write_image(OIIO::TypeDesc::FLOAT, rgb.data())) { err = out->geterror(); out->close(); throw std::runtime_error("write failed " + path + ": " + err); }
    out->close();
}

AovBundleResult writeAovBundle(const std::string& outPattern, const std::vector<AovLayerInput>& layers,
                               int first, int last, const WriteOptions& opt) {
    if (layers.empty()) throw std::runtime_error("writeAovBundle: no layers");
    if (last < first) throw std::runtime_error("writeAovBundle: empty frame range");
    AovBundleResult res;
    const int L = (int)layers.size();
    for (const auto& ly : layers) {
        if (ly.name.empty() || ly.pattern.empty()) throw std::runtime_error("writeAovBundle: empty layer name/pattern");
        res.layers.push_back(ly.name);
    }
    // locate first existing layer frame for dimensions + full-frame metadata
    ImageF meta; bool haveMeta = false;
    for (int f = first; f <= last && !haveMeta; ++f) {
        for (const auto& ly : layers) {
            const std::string p = formatOutPath(ly.pattern, f);
            if (!fs::exists(p)) continue;
            int w = 0, h = 0;
            (void)readGrayRaw(p, &w, &h);
            meta = readImageInfo(p);
            meta.w = w; meta.h = h;
            haveMeta = true;
            break;
        }
    }
    if (!haveMeta) throw std::runtime_error("writeAovBundle: no input matte frames found for layers");
    const int w = meta.w, h = meta.h;
    res.width = w; res.height = h; res.frames = last - first + 1;
    const int nch = L * 4;
    const bool halfF = (opt.bits != 32);
    for (int f = first; f <= last; ++f) {
        std::vector<float> buf((size_t)w * h * nch, 0.0f);
        for (int k = 0; k < L; ++k) {
            const std::string p = formatOutPath(layers[(size_t)k].pattern, f);
            if (!fs::exists(p)) continue;
            int lw = 0, lh = 0;
            std::vector<float> a = readGrayRaw(p, &lw, &lh);
            if (lw != w || lh != h)
                throw std::runtime_error("writeAovBundle: layer " + layers[(size_t)k].name + " frame " + std::to_string(f) +
                                         " size mismatch (" + std::to_string(lw) + "x" + std::to_string(lh) + " vs " +
                                         std::to_string(w) + "x" + std::to_string(h) + ")");
            for (size_t i = 0; i < (size_t)w * h; ++i) {
                float v = std::min(1.0f, std::max(0.0f, a[i]));
                size_t base = i * (size_t)nch + (size_t)k * 4;
                buf[base + 0] = v; buf[base + 1] = v; buf[base + 2] = v; buf[base + 3] = v;
            }
        }
        const std::string outPath = formatOutPath(outPattern, f);
        fs::path op(outPath);
        if (op.has_parent_path()) fs::create_directories(op.parent_path());
        OIIO::ImageSpec spec(w, h, nch, halfF ? OIIO::TypeDesc::HALF : OIIO::TypeDesc::FLOAT);
        spec.x = 0; spec.y = 0; spec.width = w; spec.height = h;
        spec.full_x = 0; spec.full_y = 0; spec.full_width = w; spec.full_height = h;
        spec.attribute("pixelAspectRatio", meta.pixel_aspect > 0 ? meta.pixel_aspect : 1.0f);
        spec.attribute("compression", opt.exr_compression.empty() ? "zip" : opt.exr_compression);
        spec.channelnames.clear();
        for (const auto& ly : layers) {
            spec.channelnames.push_back(ly.name + ".R");
            spec.channelnames.push_back(ly.name + ".G");
            spec.channelnames.push_back(ly.name + ".B");
            spec.channelnames.push_back(ly.name + ".A");
        }
        auto out = OIIO::ImageOutput::create(outPath);
        if (!out) throw std::runtime_error("writeAovBundle: no OIIO writer for " + outPath + " (" + OIIO::geterror() + ")");
        std::string err;
        if (!out->open(outPath, spec)) { err = out->geterror(); throw std::runtime_error("cannot open output " + outPath + ": " + err); }
        if (!out->write_image(OIIO::TypeDesc::FLOAT, buf.data())) {
            err = out->geterror(); out->close();
            throw std::runtime_error("writeAovBundle failed " + outPath + ": " + err);
        }
        out->close();
    }
    return res;
}

void writeCutout(const std::string& path, const ImageF& meta, const std::vector<float>& rgb, const std::vector<float>& alpha, const WriteOptions& opt) {
    const int w = meta.w, h = meta.h;
    if (rgb.size() != (size_t)w * h * 3) throw std::runtime_error("writeCutout: rgb size mismatch");
    if (alpha.size() != (size_t)w * h) throw std::runtime_error("writeCutout: alpha size mismatch");
    const std::string e = lower(fs::path(path).extension().string());
    const int nch = 4;
    OIIO::TypeDesc type = OIIO::TypeDesc::HALF;
    bool clampAll = false;
    if (e == ".exr") { type = (opt.bits == 32) ? OIIO::TypeDesc::FLOAT : OIIO::TypeDesc::HALF; clampAll = false; }
    else if (e == ".png") { type = (opt.bits == 8) ? OIIO::TypeDesc::UINT8 : OIIO::TypeDesc::UINT16; clampAll = true; }
    else if (e == ".tif" || e == ".tiff") {
        if (opt.bits == 8) type = OIIO::TypeDesc::UINT8;
        else if (opt.bits == 32) type = OIIO::TypeDesc::FLOAT;
        else type = OIIO::TypeDesc::UINT16;
        clampAll = (opt.bits != 32);
    } else if (e == ".tga" || e == ".webp") { type = OIIO::TypeDesc::UINT8; clampAll = true; }
    else throw std::runtime_error("RGBA cutout export supports .exr .png .tif .tga .webp — format '" + e + "' has no alpha channel (use Matte only for this format)");
    OIIO::ImageSpec spec(w, h, nch, type);
    spec.x = meta.data_x; spec.y = meta.data_y; spec.width = w; spec.height = h;
    spec.full_x = meta.full_x; spec.full_y = meta.full_y; spec.full_width = meta.full_w; spec.full_height = meta.full_h;
    spec.channelnames = {"R", "G", "B", "A"};
    spec.attribute("pixelAspectRatio", meta.pixel_aspect);
    if (e == ".exr") spec.attribute("compression", opt.exr_compression);
    std::vector<float> data((size_t)w * h * 4);
    for (size_t i = 0; i < (size_t)w * h; ++i) {
        for (int c = 0; c < 3; ++c) { float v = rgb[i * 3 + c]; if (clampAll) v = clamp01(v); data[i * 4 + c] = v; }
        data[i * 4 + 3] = clamp01(alpha[i]);
    }
    fs::path p(path);
    if (p.has_parent_path()) fs::create_directories(p.parent_path());
    auto out = OIIO::ImageOutput::create(path);
    if (!out) throw std::runtime_error("no OIIO writer for " + path + " (" + OIIO::geterror() + ")");
    std::string err;
    if (!out->open(path, spec)) { err = out->geterror(); throw std::runtime_error("cannot open output " + path + ": " + err); }
    if (!out->write_image(OIIO::TypeDesc::FLOAT, data.data())) { err = out->geterror(); out->close(); throw std::runtime_error("write failed " + path + ": " + err); }
    out->close();
}

std::string inputFormatList() { return std::string(OIIO::get_string_attribute("input_format_list")); }
std::string outputFormatList() { return std::string(OIIO::get_string_attribute("output_format_list")); }

// ------------------------------------------------------------------ sequences
std::string Sequence::describe() const {
    return pattern + "  frames[" + std::to_string(first) + ".." + std::to_string(last) + " step " + std::to_string(step) + ", count " + std::to_string(frames.size()) + "]";
}

Sequence resolveSequence(const std::string& input, int first, int last, int step) {
    Sequence s; s.step = std::max(1, step);
    if (fs::is_directory(input)) {
        std::map<std::string, std::vector<std::pair<int, std::string>>> groups;
        std::regex re(R"(^(.*?)(\d+)(\.[A-Za-z0-9]+)$)");
        for (auto& de : fs::directory_iterator(input)) {
            if (!de.is_regular_file()) continue;
            std::string fn = de.path().filename().string();
            std::smatch m;
            if (!std::regex_match(fn, m, re)) continue;
            std::string ext = lower(m[3].str());
            int num = 0; try { num = std::stoi(m[2].str()); } catch (...) { continue; }
            groups[ext].push_back({num, fn});
        }
        if (groups.empty()) throw std::runtime_error("no numbered image files in directory: " + input);
        const std::vector<std::string> prio = {".exr", ".dpx", ".tif", ".tiff", ".png", ".jpg", ".jpeg", ".tga", ".webp", ".jp2", ".gif", ".bmp", ".hdr", ".pgm", ".ppm"};
        std::string bestExt; size_t bestCount = 0;
        for (auto& p : prio) { auto it = groups.find(p); if (it != groups.end() && it->second.size() > bestCount) { bestExt = p; bestCount = it->second.size(); } }
        if (bestExt.empty()) { bestExt = groups.begin()->first; bestCount = groups.begin()->second.size(); }
        auto& vec = groups[bestExt];
        std::sort(vec.begin(), vec.end());
        // prefix from filename of the first entry (digits at the end before ext)
        std::string fn = vec.front().second;
        std::smatch m; std::regex_match(fn, m, re);
        std::string prefix = m[1].str();
        int pad = (int)m[2].str().size();
        // keep only same prefix
        std::vector<int> frames;
        for (auto& p : vec) {
            std::smatch mm; std::regex_match(p.second, mm, re);
            if (mm[1].str() == prefix) frames.push_back(p.first);
        }
        std::sort(frames.begin(), frames.end());
        frames.erase(std::unique(frames.begin(), frames.end()), frames.end());
        s.dir = input; s.prefix = prefix; s.ext = bestExt; s.pad = pad;
        s.pattern = (fs::path(input) / (prefix + std::string(pad, '#') + bestExt)).generic_string();
        if (first == INT32_MIN) first = frames.front();
        if (last == INT32_MAX) last = frames.back();
        s.first = first; s.last = last;
        for (int f : frames) if (f >= first && f <= last && ((f - first) % s.step == 0 || s.step == 1)) s.frames.push_back(f);
        if (s.frames.empty()) throw std::runtime_error("no frames in range for " + input);
        return s;
    }

    // explicit pattern
    std::string pat = input;
    // convert '#' run to printf
    std::regex hashRe("(#+)");
    std::smatch hm;
    if (std::regex_search(pat, hm, hashRe)) {
        int len = (int)hm[1].str().size(); s.pad = len;
        pat = std::regex_replace(pat, hashRe, "%0" + std::to_string(len) + "d");
    } else if (pat.find('%') == std::string::npos) {
        throw std::runtime_error("input is neither a directory nor a frame pattern: " + input);
    } else {
        std::smatch pm; std::regex pr(R"(%0?(\d*)d)");
        if (std::regex_search(pat, pm, pr) && pm[1].length() > 0) s.pad = std::stoi(pm[1].str());
    }
    s.printf_style = true; s.pattern = pat;
    if (first == INT32_MIN || last == INT32_MAX) throw std::runtime_error("explicit frame pattern requires --first and --last");
    if (last < first) throw std::runtime_error("--last < --first");
    s.first = first; s.last = last;
    for (int f = first; f <= last; f += s.step) s.frames.push_back(f);
    return s;
}

std::string framePath(const Sequence& s, int frame) {
    if (s.printf_style) {
        char buf[2048];
        std::snprintf(buf, sizeof(buf), s.pattern.c_str(), frame);
        return std::string(buf);
    }
    return formatOutPath(s.pattern, frame);   // '#' run -> zero-padded frame
}

std::string formatOutPath(const std::string& pattern, int frame) {
    std::string p = pattern;
    std::regex hashRe("(#+)");
    std::smatch hm;
    if (std::regex_search(p, hm, hashRe)) {
        int len = (int)hm[1].str().size();
        p = std::regex_replace(p, hashRe, "%0" + std::to_string(len) + "d");
    }
    if (p.find('%') != std::string::npos) {
        char buf[2048];
        std::snprintf(buf, sizeof(buf), p.c_str(), frame);
        return std::string(buf);
    }
    return p;
}

std::string outputPattern(const std::string& out, const Sequence& in, const std::string& tag, const std::string& ext_override) {
    std::string o = out;
    std::replace(o.begin(), o.end(), '\\', '/');
    bool has_token = (o.find('#') != std::string::npos || o.find('%') != std::string::npos);
    bool looks_dir = has_token ? false : (o.back() == '/' || fs::is_directory(out) || fs::path(out).extension().empty());
    if (looks_dir) {
        fs::create_directories(out);
        std::string ext = ext_override.empty() ? (in.ext.empty() ? ".exr" : in.ext) : ext_override;
        std::string pre = in.prefix.empty() ? "frame" : in.prefix;
        while (!pre.empty() && (pre.back() == '.' || pre.back() == '_' || pre.back() == '-' || pre.back() == ' ')) pre.pop_back();
        if (pre.empty()) pre = "frame";
        int pad = in.pad > 0 ? in.pad : 4;
        return (fs::path(out) / (pre + "_" + tag + "." + std::string(pad, '#') + ext)).generic_string();
    }
    return o;
}

} // namespace rotoist
