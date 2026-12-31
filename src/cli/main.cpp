// rotoist_cli - headless engine CLI: doctor / formats / format-test / tokenize / ocio / run
#include "oiio_io.h"
#include "ort_env.h"
#include "sam31.h"
#include "trimap.h"
#include "vitmatte.h"
#include "post.h"
#include "tokenizer.h"
#include "sam3_text.h"
#include "birefnet.h"
#include "ocio.h"
#include "chroma.h"
#include "ck_patch.h"
#include <OpenImageIO/imageio.h>
#include <cctype>
#include <cstdlib>
#include <filesystem>
#include <iomanip>
#include <map>
#include <set>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#endif

using namespace rotoist;

#ifndef ROTOIST_VERSION
#define ROTOIST_VERSION "1.3.0"
#endif

// Locate the program root from the executable location: walk up until a folder with engine/ck_worker.py or
// config/ocio is found (dev layout: <root>/build/core/bin/Release/rotoist_cli.exe; packaged: <root>/bin/...).
static std::string defaultProgramRoot() {
#ifdef _WIN32
    char buf[MAX_PATH] = {0};
    DWORD n = GetModuleFileNameA(nullptr, buf, MAX_PATH);
    if (n > 0 && n < MAX_PATH) {
        std::filesystem::path d = std::filesystem::path(std::string(buf, n)).parent_path();
        for (std::filesystem::path p = d; !p.empty(); p = p.parent_path()) {
            if (std::filesystem::exists(p / "engine" / "ck_worker.py") || std::filesystem::exists(p / "config" / "ocio"))
                return p.generic_string();
            if (p == p.root_path()) break;
        }
        std::filesystem::path p = d;
        for (int i = 0; i < 4 && p.has_relative_path(); ++i) p = p.parent_path();
        return p.generic_string();
    }
#endif
    return std::filesystem::current_path().generic_string();
}
static std::string defaultModelsDir() { return defaultProgramRoot() + "/models"; }

static std::string opt1(const std::map<std::string, std::vector<std::string>>& o, const std::string& k, const std::string& def = "") {
    auto it = o.find(k);
    return (it == o.end() || it->second.empty()) ? def : it->second.back();
}
static bool flag(const std::map<std::string, std::vector<std::string>>& o, const std::string& k) { return o.count(k) > 0; }
static double optd(const std::map<std::string, std::vector<std::string>>& o, const std::string& k, double def) {
    auto it = o.find(k); return (it == o.end() || it->second.empty()) ? def : std::stod(it->second.back());
}
static int opti(const std::map<std::string, std::vector<std::string>>& o, const std::string& k, int def) {
    auto it = o.find(k); return (it == o.end() || it->second.empty()) ? def : std::stoi(it->second.back());
}

static void usage() {
    std::cout <<
        "rotoist_cli <command> [options]\n"
        "  doctor [--models-dir D]        report OIIO / ORT / model availability\n"
        "  formats                        list OIIO input/output formats\n"
        "  format-test [--dir D]          write/read matte in every supported format\n"
        "  combine-mattes --output <pattern> [--first N --last N] [--bits 16|32] [--channel A|Y] <dir|pattern> ...\n"
        "                                 pixel-wise max union of matte sequences (first channel, EXR)\n"
        "  scan-chroma --sequence <dir|pattern> [--first N --last N --step N] [--hint-out <pattern>]\n"
        "                                 per-frame blue/green chroma screen scan + suggested keying range (JSON);\n"
        "                                 --hint-out writes the auto-chroma foreground hint frames (EXR/PNG)\n"
        "                                 --foreground-hint-out writes per-frame rough full-foreground keying hints (EXR/PNG)\n"
        "                                 --foreground-protect-mask <pattern> unions a tracked reflection-protection mask\n"
        "  detect-ck-holes --hint <file> --alpha <file> [--output <mask>] [--mismatch 0.05] [--min-area-frac 0.0015]\n"
        "                                 compare selection hint vs CorridorKey alpha; print hole regions as JSON\n"
        "  patch-ck-holes --plate <file> --hint <file> --alpha <file> --output <file> [--models-dir D]\n"
        "                                 [--device cpu|cuda] [--object-matte <file>] [--trimap-erode N --trimap-dilate N]\n"
        "                                 detect selection/alpha holes, generate a confirmed object matte (SAM 3.1 +\n"
        "                                 ViTMatte; or supplied --object-matte test hook) and patch the alpha\n"
        "  pack-aov --output <pattern> --first N --last N --layer <name>=<matte pattern> [--layer ...] [--bits 16|32]\n"
        "                                 merge matte sequences into one multi-layer EXR AOV bundle (RGBA per layer)\n"
        "  tokenize \"text\" ...            print CLIP-BPE token ids (context 32) - debug/parity\n"
        "  run --input <dir|pattern> --output <dir|pattern> [--first N --last N --step N]\n"
        "      prompts : --text \"person, red car\" [--text-threshold 0.5] [--text-index 0]\n"
        "                | --box x1 y1 x2 y2 | --point x,y,label ... | --mask-prompt <image>\n"
        "                --ref-frame N (default first frame)\n"
        "      refiner : --refiner none|vitmatte   --vitmatte-model small|base\n"
        "                --trimap-erode 15 --trimap-dilate 40 --vitmatte-pad 0.10  --hair-pass  --guide\n"
        "      post    : --feather px  --black 0 --white 1  --binarize thr\n"
        "                --guided-radius px --guided-eps 0.01  --sprinkles areaPx  --fill-holes areaPx  --temporal 0..1\n"
        "      misc    : --models-dir D  --device cpu|cuda  --threads N\n"
        "                --input-colorspace auto|srgb|linear  --layer NAME  --no-track\n"
        "                --ocio-space <name>  --ocio-config <ocio file>\n"
        "                --dump-masks <dir>   --exr-bits 16|32\n"
        "  ocio list [--config <ocio file>]                       list OCIO color spaces + scene_linear role\n"
        "  ocio convert <in> <out> --from <space|scene_linear> --to <space|scene_linear> [--config F] [--bits 32]\n";
}

// ------------------------------------------------------------------ doctor
static int cmdDoctor(const std::map<std::string, std::vector<std::string>>& o) {
    std::string models = opt1(o, "models-dir", defaultModelsDir());
    std::cout << "Rotoist CLI " << ROTOIST_VERSION << "\n";
    std::cout << "OIIO version : " << OIIO_VERSION_STRING << "\n";
    std::cout << "OIIO inputs  : " << inputFormatList() << "\n";
    std::cout << "OIIO outputs : " << outputFormatList() << "\n";
    try {
        auto& env = OrtRuntime::get();
        (void)env;
        std::cout << "ORT version  : " << OrtGetApiBase()->GetVersionString() << "\n";
        auto prov = OrtRuntime::availableProviders();
        std::cout << "ORT providers: ";
        for (size_t i = 0; i < prov.size(); ++i) std::cout << (i ? "," : "") << prov[i];
        std::cout << "\n";
    } catch (const std::exception& e) {
        std::cout << "ORT error    : " << e.what() << "\n";
    }
    std::vector<std::string> need = {
        "/sam31/onnx/encoder-fp16-1008.onnx", "/sam31/onnx/interactive-1008.onnx",
        "/sam31/onnx/encoder-fp16-504-tracking.onnx", "/sam31/onnx/tracking-seed.onnx",
        "/sam31/onnx/tracking-step.onnx", "/sam31/onnx/tracking-step-fixed.onnx",
        "/sam31/onnx/weights/backbone-fp16.bin",
        "/vitmatte/vitmatte-small.onnx", "/vitmatte/vitmatte-base.onnx",
        "/birefnet/birefnet_hr_matting_1024.onnx", "/birefnet/birefnet_hr_matting_1024.onnx.data",
    };
    // optional: legacy SAM 3 text-prompt set (not used by the simple workflow; skipped by default) + auto-classifier
    const std::vector<std::string> optional = {
        "/sam3/sam3_image_encoder_fused_fp16.onnx", "/sam3/sam3_language_encoder_fp16.onnx",
        "/sam3/sam3_decoder_fp16.onnx", "/sam3/bpe_simple_vocab_16e6.txt",
        "/classifier/mobilenet_v3_small.onnx", "/classifier/imagenet_labels.json",
    };
    bool allok = true;
    for (auto& r : need) {
        bool ok = std::filesystem::exists(models + r);
        allok = allok && ok;
        std::cout << (ok ? "  [ok]   " : "  [MISS] ") << models << r << "\n";
    }
    for (auto& r : optional) {
        bool ok = std::filesystem::exists(models + r);
        bool isSam3 = r.rfind("/sam3/", 0) == 0;
        std::cout << (ok ? "  [ok]   " : "  [opt]  ") << models << r
                  << (ok ? "" : (isSam3 ? "  (optional legacy SAM 3 text-prompt set; install with /Full)" : "  (optional auto-classifier export)"))
                  << "\n";
    }
    std::cout << (allok ? "doctor: PASS\n" : "doctor: FAIL (missing files)\n");
    return allok ? 0 : 1;
}

// ------------------------------------------------------------------ formats
static int cmdFormats() {
    std::cout << "input : " << inputFormatList() << "\n";
    std::cout << "output: " << outputFormatList() << "\n";
    return 0;
}

// ------------------------------------------------------------------ format-test
static int cmdFormatTest(const std::map<std::string, std::vector<std::string>>& o) {
    std::string dir = opt1(o, "dir", defaultProgramRoot() + "/cache/Rotoist/m1/format_test");
    std::filesystem::create_directories(dir);
    const int w = 64, h = 48;
    ImageF src; src.w = w; src.h = h; src.full_w = w; src.full_h = h; src.rgb.assign((size_t)w * h * 3, 0.5f);
    std::vector<float> alpha((size_t)w * h);
    for (int y = 0; y < h; ++y) for (int x = 0; x < w; ++x) alpha[(size_t)y * w + x] = (float)x / (float)(w - 1);
    const std::vector<std::string> exts = {".exr", ".dpx", ".tif", ".png", ".jpg", ".tga", ".webp", ".jp2", ".gif", ".pgm", ".bmp", ".hdr"};
    int fails = 0;
    std::cout << std::left << std::setw(6) << "ext" << std::setw(22) << "status" << "channels/type  maxdiff\n";
    for (auto& e : exts) {
        std::string path = (std::filesystem::path(dir) / ("matte" + e)).generic_string();
        try {
            WriteOptions wo;
            writeMatte(path, src, alpha, wo);
            auto in = OIIO::ImageInput::open(path);
            if (!in) throw std::runtime_error("reopen failed: " + OIIO::geterror());
            const OIIO::ImageSpec& sp = in->spec();
            std::vector<float> buf((size_t)sp.width * sp.height * sp.nchannels);
            in->read_image(0, 0, 0, sp.nchannels, OIIO::TypeDesc::FLOAT, buf.data());
            in->close();
            float maxd = 0.0f;
            if (sp.width == w && sp.height == h) {
                int nc = sp.nchannels;
                for (size_t i = 0; i < (size_t)w * h; ++i) {
                    float ref = alpha[i];
                    maxd = std::max(maxd, std::fabs(clamp01(buf[i * nc]) - ref));
                }
            }
            std::string st = (sp.width == w && sp.height == h) ? "ok" : "size-mismatch";
            if (st != "ok") fails++;
            std::cout << std::left << std::setw(6) << e << std::setw(22) << st
                      << sp.nchannels << "ch " << std::setw(10) << sp.format << "  " << std::fixed << std::setprecision(4) << maxd
                      << "  (" << std::filesystem::file_size(path) << " B)\n";
        } catch (const std::exception& ex) {
            fails++;
            std::cout << std::left << std::setw(6) << e << "FAIL: " << ex.what() << "\n";
        }
    }
    std::cout << (fails ? "format-test: FAIL\n" : "format-test: PASS\n");
    return fails ? 1 : 0;
}

// ------------------------------------------------------------------ combine-mattes (union of matte sequences)
static int cmdCombine(const std::map<std::string, std::vector<std::string>>& o, const std::vector<std::string>& pos) {
    const std::string outPat = opt1(o, "output");
    if (outPat.empty()) throw std::runtime_error("combine-mattes: --output <pattern> is required");
    if (pos.empty()) throw std::runtime_error("combine-mattes: at least one input folder/pattern is required");
    const bool hasFirst = o.count("first") > 0, hasLast = o.count("last") > 0;
    const int first = hasFirst ? opti(o, "first", INT32_MIN) : INT32_MIN;
    const int last = hasLast ? opti(o, "last", INT32_MAX) : INT32_MAX;
    std::vector<Sequence> seqs;
    for (const auto& p : pos) seqs.push_back(resolveSequence(p, first, last, 1));
    WriteOptions wo;
    wo.bits = opti(o, "bits", 0);                       // 0/16 -> half EXR, 32 -> float EXR
    wo.matte_channel = opt1(o, "channel", "A");
    wo.exr_compression = opt1(o, "compression", "zip");
    const auto frames = seqs[0].frames;
    // every input must contain the same frame numbers
    for (size_t k = 1; k < seqs.size(); ++k) {
        if (seqs[k].frames != frames)
            throw std::runtime_error("combine-mattes: input " + std::to_string(k + 1) + " (" + pos[k] + ") has a different frame list");
    }
    int written = 0;
    for (int f : frames) {
        int w = 0, h = 0;
        std::vector<float> acc;
        for (size_t k = 0; k < seqs.size(); ++k) {
            const std::string p = framePath(seqs[k], f);
            if (!std::filesystem::exists(p))
                throw std::runtime_error("combine-mattes: frame " + std::to_string(f) + " missing: " + p);
            int ww = 0, hh = 0;
            std::vector<float> a = readGrayRaw(p, &ww, &hh);
            if (k == 0) { w = ww; h = hh; acc = std::move(a); }
            else {
                if (ww != w || hh != h)
                    throw std::runtime_error("combine-mattes: size mismatch at frame " + std::to_string(f) + " in " + p);
                for (size_t i = 0; i < acc.size(); ++i) acc[i] = std::max(acc[i], a[i]);
            }
        }
        const std::string outPath = formatOutPath(outPat, f);
        const auto parent = std::filesystem::path(outPath).parent_path();
        if (!parent.empty()) std::filesystem::create_directories(parent);
        ImageF meta = readImageInfo(framePath(seqs[0], f));
        if (meta.w != w || meta.h != h) throw std::runtime_error("combine-mattes: input size differs from header at frame " + std::to_string(f));
        for (auto& v : acc) v = std::min(1.0f, std::max(0.0f, v));
        writeMatte(outPath, meta, acc, wo);
        written++;
    }
    std::cout << "combine-mattes: " << written << " frame(s) from " << seqs.size() << " input(s) -> " << outPat << "\n";
    return 0;
}

// ------------------------------------------------------------------ detect-ck-holes / patch-ck-holes
static CkHoleParams ckHoleParamsFromOpts(const std::map<std::string, std::vector<std::string>>& o) {
    CkHoleParams p;
    p.mismatch = (float)optd(o, "mismatch", p.mismatch);
    p.deficitAlpha = (float)optd(o, "deficit-alpha", p.deficitAlpha);
    p.partialAlpha = (float)optd(o, "partial-alpha", p.partialAlpha);
    p.minPartialFrac = (float)optd(o, "min-partial-frac", p.minPartialFrac);
    p.minAreaFrac = (float)optd(o, "min-area-frac", p.minAreaFrac);
    p.confirmCoverage = (float)optd(o, "confirm-coverage", p.confirmCoverage);
    p.samMarginPx = opti(o, "sam-margin", p.samMarginPx);
    p.patchDilatePx = opti(o, "patch-dilate", p.patchDilatePx);
    p.patchFeatherPx = opti(o, "patch-feather", p.patchFeatherPx);
    p.trimapErode = (float)optd(o, "trimap-erode", p.trimapErode);
    p.trimapDilate = (float)optd(o, "trimap-dilate", p.trimapDilate);
    p.vitmattePad = (float)optd(o, "vitmatte-pad", p.vitmattePad);
    return p;
}

static int cmdDetectCkHoles(const std::map<std::string, std::vector<std::string>>& o) {
    const std::string hintPath = opt1(o, "hint");
    const std::string alphaPath = opt1(o, "alpha");
    const std::string outPath = opt1(o, "output", "");
    if (hintPath.empty() || alphaPath.empty())
        throw std::runtime_error("detect-ck-holes: --hint and --alpha are required");
    int hw = 0, hh = 0, aw = 0, ah = 0;
    std::vector<float> hint = readGrayRaw(hintPath, &hw, &hh);
    std::vector<float> alpha = readGrayRaw(alphaPath, &aw, &ah);
    if (hw != aw || hh != ah) throw std::runtime_error("detect-ck-holes: hint/alpha size mismatch");
    CkHoleParams p = ckHoleParamsFromOpts(o);
    CkHoleAnalysis ha = detectCkHoleComponents(hint, alpha, hw, hh, p);
    if (!outPath.empty()) {
        std::vector<float> mask((size_t)hw * hh, 0.0f);
        for (const auto& c : ha.components) {
            for (int y = c.y0; y < c.y1; ++y)
                for (int x = c.x0; x < c.x1; ++x)
                    if (c.mask[(size_t)(y - c.y0) * (size_t)(c.x1 - c.x0) + (size_t)(x - c.x0)])
                        mask[(size_t)y * (size_t)hw + (size_t)x] = 1.0f;
        }
        const auto parent = std::filesystem::path(outPath).parent_path();
        if (!parent.empty()) std::filesystem::create_directories(parent);
        WriteOptions wo; wo.bits = 16; wo.gray_channel = "Y";
        writeGray(outPath, hw, hh, mask, wo);
    }
    std::ostringstream js;
    js << "{\"ok\":true,\"width\":" << hw << ",\"height\":" << hh << ",\"components\":[";
    long long totalPx = 0;
    for (size_t k = 0; k < ha.components.size(); ++k) {
        const auto& c = ha.components[k];
        totalPx += c.area;
        if (k) js << ",";
        js << "{\"x0\":" << c.x0 << ",\"y0\":" << c.y0 << ",\"x1\":" << c.x1 << ",\"y1\":" << c.y1
           << ",\"area\":" << c.area << ",\"partial_frac\":" << std::fixed << std::setprecision(4) << c.partialFrac << "}";
    }
    js << "],\"hole_pixels\":" << totalPx << "}";
    std::cout << "detect-ck-holes: " << js.str() << "\n";
    return 0;
}

static int cmdPatchCkHoles(const std::map<std::string, std::vector<std::string>>& o) {
    const std::string hintPath = opt1(o, "hint");
    const std::string alphaPath = opt1(o, "alpha");
    const std::string outPath = opt1(o, "output");
    const std::string platePath = opt1(o, "plate", "");
    const std::string mattePath = opt1(o, "object-matte", "");
    if (hintPath.empty() || alphaPath.empty() || outPath.empty())
        throw std::runtime_error("patch-ck-holes: --hint, --alpha and --output are required");
    int hw = 0, hh = 0, aw = 0, ah = 0;
    std::vector<float> hint = readGrayRaw(hintPath, &hw, &hh);
    std::vector<float> alpha = readGrayRaw(alphaPath, &aw, &ah);
    if (hw != aw || hh != ah) throw std::runtime_error("patch-ck-holes: hint/alpha size mismatch");
    CkHoleParams params = ckHoleParamsFromOpts(o);
    CkPatchResult res;
    if (!mattePath.empty()) {
        int mw = 0, mh = 0;
        std::vector<float> om = readGrayRaw(mattePath, &mw, &mh);
        if (mw != hw || mh != hh) throw std::runtime_error("patch-ck-holes: object matte size mismatch");
        res = applyCkHoleMatte(hint, alpha, om, hw, hh, params);
    } else {
        if (platePath.empty()) throw std::runtime_error("patch-ck-holes: --plate is required unless --object-matte is supplied");
        ImageF img = readImage(platePath, ReadOptions{});
        if (img.w != hw || img.h != hh) throw std::runtime_error("patch-ck-holes: plate size does not match hint/alpha");
        const std::string models = opt1(o, "models-dir", defaultModelsDir());
        const bool use_cuda = opt1(o, "device", "cpu") == "cuda";
        const int threads = opti(o, "threads", 6);
        auto& env = OrtRuntime::get();
        Sam31 sam(env, models + "/sam31", use_cuda, threads);
        VitMatte vit(env, models + "/vitmatte/vitmatte-small.onnx", use_cuda, threads);
        res = patchCkHoleFrame(img, hint, alpha, sam, vit, params, CancelFn{});
    }
    for (const auto& l : res.logs) std::cout << l << "\n";
    const auto parent = std::filesystem::path(outPath).parent_path();
    if (!parent.empty()) std::filesystem::create_directories(parent);
    WriteOptions wo;
    wo.bits = std::filesystem::path(outPath).extension() == ".exr" ? 32 : 0;
    wo.gray_channel = "Y";
    writeGray(outPath, hw, hh, alpha, wo);
    std::cout << "patch-ck-holes: {\"ok\":true,\"hole_components\":" << res.holeComponents
              << ",\"confirmed\":" << res.confirmedComponents << ",\"skipped\":" << res.skippedComponents
              << ",\"patched_pixels\":" << res.patchedPixels << ",\"sam_ms\":" << std::fixed << std::setprecision(1) << res.samMs
              << ",\"matte_ms\":" << res.matteMs << ",\"sam_tiles\":" << res.samTiles << "}\n";
    return 0;
}

// ------------------------------------------------------------------ scan-chroma (auto keying range)
static int cmdScanChroma(const std::map<std::string, std::vector<std::string>>& o, const std::vector<std::string>& pos) {
    std::string seqArg = opt1(o, "sequence", "");
    if (seqArg.empty() && !pos.empty()) seqArg = pos[0];
    if (seqArg.empty()) throw std::runtime_error("scan-chroma: --sequence <folder|pattern> is required");
    const bool hasFirst = o.count("first") > 0, hasLast = o.count("last") > 0;
    const int first = hasFirst ? opti(o, "first", INT32_MIN) : INT32_MIN;
    const int last = hasLast ? opti(o, "last", INT32_MAX) : INT32_MAX;
    const int step = std::max(1, opti(o, "step", 1));
    const std::string hintOut = opt1(o, "hint-out", "");
    const std::string fgHintOut = opt1(o, "foreground-hint-out", "");
    const std::string fgProtect = opt1(o, "foreground-protect-mask", "");
    Sequence seq = resolveSequence(seqArg, first, last, step);
    if (seq.frames.empty()) throw std::runtime_error("scan-chroma: no frames found for " + seqArg);
    struct Row { int f; ChromaInfo ci; };
    std::vector<Row> rows;
    int nDet = 0;
    std::map<std::string, int> keyCount;
    for (int f : seq.frames) {
        ImageF img = readImage(framePath(seq, f), ReadOptions{});
        ChromaInfo ci;
        if (!fgHintOut.empty()) {
            std::vector<float> hint, protect;
            if (!fgProtect.empty()) {
                const std::string pp = formatOutPath(fgProtect, f);
                if (std::filesystem::exists(pp)) {
                    int pw = 0, ph = 0;
                    protect = readGrayRaw(pp, &pw, &ph);
                    if (pw != img.w || ph != img.h) protect.clear();
                }
            }
            ci = buildForegroundHint(img.rgb.data(), img.w, img.h, hint, protect.empty() ? nullptr : &protect);
            const std::string hp = formatOutPath(fgHintOut, f);
            const auto parent = std::filesystem::path(hp).parent_path();
            if (!parent.empty()) std::filesystem::create_directories(parent);
            WriteOptions wo; wo.bits = 16; wo.gray_channel = "Y";
            writeGray(hp, img.w, img.h, hint, wo);
        } else if (!hintOut.empty()) {
            std::vector<float> hint;
            ci = buildChromaHint(img.rgb.data(), img.w, img.h, hint);
            const std::string hp = formatOutPath(hintOut, f);
            const auto parent = std::filesystem::path(hp).parent_path();
            if (!parent.empty()) std::filesystem::create_directories(parent);
            WriteOptions wo; wo.bits = 16; wo.gray_channel = "Y";
            writeGray(hp, img.w, img.h, hint, wo);
        } else {
            ci = detectChromaScreen(img.rgb.data(), img.w, img.h);
        }
        if (ci.detected) { ++nDet; keyCount[ci.key]++; }
        rows.push_back(Row{f, ci});
    }
    std::vector<int> det;
    for (const auto& r : rows) if (r.ci.detected) det.push_back(r.f);
    int rgFirst = 0, rgLast = 0;
    if (!det.empty()) {
        int s = det.front(), e = det.front();
        int bs = s, be = e;
        for (size_t i = 1; i < det.size(); ++i) {
            if (det[i] - e - 1 <= 2) { e = det[i]; }
            else {
                if (e - s > be - bs) { bs = s; be = e; }
                s = e = det[i];
            }
        }
        if (e - s > be - bs) { bs = s; be = e; }
        rgFirst = bs; rgLast = be;
    }
    std::string key;
    int bestN = -1;
    for (const auto& kv : keyCount) if (kv.second > bestN) { bestN = kv.second; key = kv.first; }
    auto esc = [](const std::string& s) { std::string r; for (char c : s) { if (c == '"' || c == '\\') r += '\\'; r += c; } return r; };
    std::ostringstream js;
    js << "{\"ok\": true, \"sequence\": \"" << esc(seq.pattern) << "\", \"first\": " << seq.first << ", \"last\": " << seq.last
       << ", \"step\": " << seq.step << ", \"frames_scanned\": " << rows.size() << ", \"detected_count\": " << nDet
       << ", \"key\": \"" << esc(key) << "\", \"detected_frames\": [";
    for (size_t i = 0; i < det.size(); ++i) js << (i ? ", " : "") << det[i];
    js << "], \"keying_range\": ";
    if (det.empty()) js << "null";
    else js << "{\"first\": " << rgFirst << ", \"last\": " << rgLast << ", \"frames\": " << (rgLast - rgFirst + 1) << "}";
    js << ", \"frames\": [";
    for (size_t i = 0; i < rows.size(); ++i) {
        const auto& r = rows[i];
        js << (i ? ", " : "") << "{\"frame\": " << r.f << ", \"detected\": " << (r.ci.detected ? "true" : "false")
           << ", \"key\": \"" << esc(r.ci.key) << "\", \"candidate_key\": \"" << esc(r.ci.candidateKey) << "\""
           << ", \"coverage\": " << std::fixed << std::setprecision(4) << r.ci.fraction
           << ", \"candidate_coverage\": " << r.ci.candidateCoverage
           << ", \"confidence\": " << r.ci.confidence << ", \"border\": " << r.ci.borderFraction << "}";
    }
    js << "]}";
    std::cout << js.str() << "\n";
    return 0;
}

// ------------------------------------------------------------------ pack-aov (multi-layer matte bundle)
static int cmdPackAov(const std::map<std::string, std::vector<std::string>>& o, const std::vector<std::string>& pos) {
    (void)pos;
    const std::string outPat = opt1(o, "output");
    if (outPat.empty()) throw std::runtime_error("pack-aov: --output <pattern> is required");
    if (!o.count("first") || !o.count("last")) throw std::runtime_error("pack-aov: --first and --last are required");
    const int first = opti(o, "first", 0), last = opti(o, "last", -1);
    auto it = o.find("layer");
    if (it == o.end() || it->second.empty()) throw std::runtime_error("pack-aov: at least one --layer <name>=<pattern> is required");
    std::vector<AovLayerInput> layers;
    std::vector<std::string> names;
    for (const auto& spec : it->second) {
        const auto eq = spec.find('=');
        if (eq == std::string::npos || eq == 0 || eq + 1 >= spec.size())
            throw std::runtime_error("pack-aov: invalid --layer (expected name=pattern): " + spec);
        AovLayerInput ly;
        ly.name = spec.substr(0, eq);
        ly.pattern = spec.substr(eq + 1);
        for (char c : ly.name) {
            if (!(std::isalnum((unsigned char)c) || c == '_'))
                throw std::runtime_error("pack-aov: invalid layer name '" + ly.name + "' (use A-Z a-z 0-9 _)");
        }
        for (const auto& prev : names) if (prev == ly.name) throw std::runtime_error("pack-aov: duplicate layer name: " + ly.name);
        names.push_back(ly.name);
        layers.push_back(ly);
    }
    WriteOptions wo;
    wo.bits = opti(o, "bits", 16);
    wo.exr_compression = "zip";
    AovBundleResult r = writeAovBundle(outPat, layers, first, last, wo);
    auto esc = [](const std::string& s) { std::string q; for (char c : s) { if (c == '"' || c == '\\') q += '\\'; q += c; } return q; };
    std::ostringstream js;
    js << "{\"ok\": true, \"output\": \"" << esc(outPat) << "\", \"width\": " << r.width << ", \"height\": " << r.height
       << ", \"first\": " << first << ", \"last\": " << last << ", \"frames\": " << r.frames << ", \"layers\": [";
    for (size_t i = 0; i < r.layers.size(); ++i) js << (i ? ", " : "") << "\"" << esc(r.layers[i]) << "\"";
    js << "]}";
    std::cout << js.str() << "\n";
    return 0;
}

// ------------------------------------------------------------------ tokenize (debug / parity)
static int cmdTokenize(const std::map<std::string, std::vector<std::string>>& o, const std::vector<std::string>& pos) {
    const std::string models = opt1(o, "models-dir", defaultModelsDir());
    ClipTokenizer tok(models + "/sam3/bpe_simple_vocab_16e6.txt");
    for (auto& t : pos) {
        auto ids = tok.tokenize(t, 32);
        std::cout << "{\"text\":\"" << t << "\",\"tokens\":[";
        for (size_t i = 0; i < ids.size(); ++i) std::cout << (i ? "," : "") << ids[i];
        std::cout << "]}\n";
    }
    return 0;
}

// ------------------------------------------------------------------ ocio (list / convert)
static int cmdOcio(const std::map<std::string, std::vector<std::string>>& o, const std::vector<std::string>& pos) {
    const std::string sub = pos.empty() ? "list" : pos[0];
    const std::string cfg = opt1(o, "config", "");
    if (sub == "list") {
        OcioConfigInfo info = ocioInspect(cfg);
        if (!info.ok) { std::cerr << "OCIO error: " << info.error << "\n"; return 1; }
        std::cout << "OCIO config: " << (cfg.empty() ? std::string("$OCIO") : cfg) << "\n";
        std::cout << "scene_linear role: " << info.sceneLinear << "\n";
        std::cout << "color spaces (" << info.spaces.size() << "):\n";
        for (auto& s : info.spaces) std::cout << "  " << s << "\n";
        return 0;
    }
    if (sub == "convert") {
        if (pos.size() < 3) throw std::runtime_error("ocio convert <in> <out> --from <space> --to <space|scene_linear> [--config cfg] [--bits 32]");
        const std::string in = pos[1], out = pos[2];
        const std::string from = opt1(o, "from", "scene_linear"), to = opt1(o, "to", "scene_linear");
        ImageF img = readImageLinear(in, ReadOptions{"", "linear", "", ""});   // stored values as-is (negatives clamp to 0)
        std::vector<float> rgb = img.rgb;
        ocioConvert(rgb.data(), (size_t)img.w * img.h, from, to, cfg);
        WriteOptions wo; wo.bits = opti(o, "bits", 32) == 16 ? 16 : 32;
        writeRgbImage(out, img.w, img.h, rgb, wo);
        std::cout << "ocio converted " << img.w << "x" << img.h << "  " << from << " -> " << to << " : " << out << "\n";
        return 0;
    }
    throw std::runtime_error("unknown ocio subcommand: " + sub);
}

// ------------------------------------------------------------------ run
static std::vector<float> readGrayMask(const std::string& path, int w, int h) {
    ImageF m = readImage(path, ReadOptions{"", "srgb"});
    if (m.w != w || m.h != h) throw std::runtime_error("mask prompt size mismatch");
    std::vector<float> r((size_t)w * h);
    for (size_t i = 0; i < r.size(); ++i) r[i] = (m.rgb[i * 3] > 0.5f) ? 1.0f : 0.0f;
    return r;
}

static int cmdRun(const std::map<std::string, std::vector<std::string>>& o) {
    const std::string input = opt1(o, "input");
    const std::string output = opt1(o, "output");
    if (input.empty() || output.empty()) { usage(); return 1; }
    const std::string models = opt1(o, "models-dir", defaultModelsDir());
    const bool use_cuda = opt1(o, "device", "cpu") == "cuda";
    const int threads = opti(o, "threads", 6);
    const int first = opti(o, "first", INT32_MIN), last = opti(o, "last", INT32_MAX);
    const int step = std::max(1, opti(o, "step", 1));
    ReadOptions ro; ro.colorspace = opt1(o, "input-colorspace", "auto"); ro.layer = opt1(o, "layer", "");

    Sequence seq = resolveSequence(input, first, last, step);
    std::string outPat = outputPattern(output, seq, "matte", "");
    std::string masksDir = opt1(o, "dump-masks", "");
    if (!masksDir.empty()) std::filesystem::create_directories(masksDir);

    const int refFrame = opti(o, "ref-frame", seq.frames.front());
    int refIdx = -1;
    for (size_t i = 0; i < seq.frames.size(); ++i) if (seq.frames[i] == refFrame) refIdx = (int)i;
    if (refIdx < 0) throw std::runtime_error("ref-frame not inside the resolved frame range");

    // prompts
    std::vector<PointPrompt> pts;
    if (o.count("point")) for (auto& s : o.at("point")) {
        float x = 0, y = 0; int lab = 1;
        if (std::sscanf(s.c_str(), "%f,%f,%d", &x, &y, &lab) < 2) throw std::runtime_error("bad --point (want x,y,label): " + s);
        pts.push_back({x, y, lab});
    }
    float box[4] = {0, 0, 0, 0}; bool hasBox = false;
    if (o.count("box")) {
        auto& b = o.at("box");
        if (b.size() != 4) throw std::runtime_error("--box needs 4 numbers x1 y1 x2 y2");
        for (int i = 0; i < 4; ++i) box[i] = std::stof(b[i]);
        hasBox = true;
    }
    const std::string maskPrompt = opt1(o, "mask-prompt", "");
    const std::string textPrompt = opt1(o, "text", "");
    const float textThr = (float)optd(o, "text-threshold", 0.5);
    const int textIndex = opti(o, "text-index", 0);
    const bool hairPass = flag(o, "hair-pass");
    const bool useGuide = flag(o, "guide");
    const bool doTrack = !flag(o, "no-track") && seq.frames.size() > 1;
    const std::string refiner = opt1(o, "refiner", "vitmatte");
    const std::string vmModel = opt1(o, "vitmatte-model", "small");
    const float erode = (float)optd(o, "trimap-erode", 15.0);
    const float dilate = (float)optd(o, "trimap-dilate", 40.0);
    const float padFrac = (float)optd(o, "vitmatte-pad", 0.10);
    const float featherPx = (float)optd(o, "feather", 0.0);
    const float black = (float)optd(o, "black", 0.0), white = (float)optd(o, "white", 1.0);
    const float binThr = (float)optd(o, "binarize", -1.0);
    const int guidedRadius = opti(o, "guided-radius", 0);
    const float guidedEps = (float)optd(o, "guided-eps", 0.01);
    const int sprinkles = opti(o, "sprinkles", 0);
    const int fillHoleArea = opti(o, "fill-holes", 0);
    const float temporal = (float)optd(o, "temporal", 0.0);
    if (!opt1(o, "ocio-space", "").empty()) {
        ro.ocioSpace = opt1(o, "ocio-space", "");
        ro.ocioConfig = opt1(o, "ocio-config", "");
    }
    WriteOptions wo;
    if (opti(o, "exr-bits", 16) == 32) wo.bits = 32;

    std::cout << "sequence: " << seq.describe() << "\nref frame: " << refFrame << "  device: " << (use_cuda ? "cuda" : "cpu")
              << "  refiner: " << refiner << (refiner == "vitmatte" ? ("/" + vmModel + (hairPass ? "+hair" : "") + (useGuide ? "+guide" : "")) : "") << "\n";

    const double t0 = nowMs();
    auto& env = OrtRuntime::get();

    ImageF ref = readImage(framePath(seq, refFrame), ro);
    std::cout << "ref image: " << ref.w << "x" << ref.h << (ref.from_exr ? " (exr->sRGB)" : "") << "\n";

    MaskF refMask;
    double samMs = 0.0;
    const bool textMode = !textPrompt.empty();
    const bool interactiveMode = !textMode && maskPrompt.empty();
    if (!maskPrompt.empty() && !textMode) {
        refMask.w = ref.w; refMask.h = ref.h; refMask.a = readGrayMask(maskPrompt, ref.w, ref.h);
    }
    if (textMode) {
        const double ts = nowMs();
        Sam3Text st(env, models + "/sam3", models + "/sam3/bpe_simple_vocab_16e6.txt", use_cuda, threads);
        auto dets = st.detect(ref, textPrompt, textThr, 16);
        std::cout << "SAM 3 text \"" << textPrompt << "\": " << dets.size() << " detection(s) above " << textThr << "\n";
        for (size_t k = 0; k < dets.size(); ++k) {
            std::cout << "  [" << k << "] score=" << std::fixed << std::setprecision(4) << dets[k].score
                      << " box(px)=" << dets[k].box[0] * ref.w << "," << dets[k].box[1] * ref.h << ","
                      << dets[k].box[2] * ref.w << "," << dets[k].box[3] * ref.h << "\n";
        }
        if (dets.empty()) throw std::runtime_error("SAM 3 text prompt produced no detection above threshold");
        int pick = std::min(std::max(0, textIndex), (int)dets.size() - 1);
        refMask = std::move(dets[pick].mask);
        samMs += nowMs() - ts;
        size_t area = 0; for (auto v : refMask.a) area += (v > 0.5f);
        std::cout << "  picked [" << pick << "], mask " << 100.0 * area / refMask.a.size() << "% area\n";
    }

    // SAM 3.1 sessions (interactive for box/point prompts; tracker whenever tracking is enabled)
    std::unique_ptr<Sam31> sam;
    if (interactiveMode || doTrack) {
        const double ts = nowMs();
        sam = std::make_unique<Sam31>(env, models + "/sam31", use_cuda, threads);
        samMs += nowMs() - ts;
    }
    if (interactiveMode) {
        const double ts = nowMs();
        refMask = sam->segment(ref, pts, hasBox ? box : nullptr);
        samMs += nowMs() - ts;
        size_t area = 0; for (auto v : refMask.a) area += (v > 0.5f);
        std::cout << "SAM 3.1 interactive: mask " << 100.0 * area / refMask.a.size() << "% area\n";
    }

    // tracking (forward + backward from reference frame)
    std::map<int, MaskF> masks;
    masks[refFrame] = refMask;
    int notPresent = 0;
    if (doTrack) {
        const double ts = nowMs();
        sam->seed(ref, refMask.a);
        for (size_t i = (size_t)refIdx + 1; i < seq.frames.size(); ++i) {
            ImageF im = readImage(framePath(seq, seq.frames[i]), ro);
            MaskF m; float score = 0.0f;
            bool present = sam->step(im, m, score);
            if (!present) notPresent++;
            masks[seq.frames[i]] = std::move(m);
            std::cout << "  track f" << seq.frames[i] << " score=" << std::fixed << std::setprecision(2) << score << (present ? "" : " (absent)") << "\n";
        }
        sam->seed(ref, refMask.a);
        for (int i = refIdx - 1; i >= 0; --i) {
            ImageF im = readImage(framePath(seq, seq.frames[i]), ro);
            MaskF m; float score = 0.0f;
            bool present = sam->step(im, m, score);
            if (!present) notPresent++;
            masks[seq.frames[i]] = std::move(m);
            std::cout << "  track f" << seq.frames[i] << " score=" << std::fixed << std::setprecision(2) << score << (present ? "" : " (absent)") << "\n";
        }
        samMs += nowMs() - ts;
    }

    if (!masksDir.empty()) {
        for (auto& kv : masks) {
            std::string mp = (std::filesystem::path(masksDir) / ("mask." + std::to_string(kv.first) + ".exr")).generic_string();
            writeGray(mp, kv.second.w, kv.second.h, kv.second.a, WriteOptions{});
        }
    }

    // refiner (+ optional BiRefNet HR guide for the trimap)
    std::unique_ptr<VitMatte> vm;
    std::unique_ptr<BiRefNetGuide> guide;
    if (refiner == "vitmatte") {
        const double ts = nowMs();
        std::string mp = models + (vmModel == "base" ? "/vitmatte/vitmatte-base.onnx" : "/vitmatte/vitmatte-small.onnx");
        vm = std::make_unique<VitMatte>(env, mp, use_cuda, threads);
        if (useGuide) guide = std::make_unique<BiRefNetGuide>(env, models + "/birefnet/birefnet_hr_matting_1024.onnx", use_cuda, threads);
        samMs += nowMs() - ts;
    }

    double vmMs = 0.0, ioMs = 0.0;
    std::vector<float> prevAlpha;
    for (int f : seq.frames) {
        const double tf0 = nowMs();
        ImageF img = (f == refFrame) ? ref : readImage(framePath(seq, f), ro);
        ioMs += nowMs() - tf0;
        MaskF& m = masks[f];
        std::vector<float> alpha;
        if (refiner == "vitmatte") {
            const double tv = nowMs();
            std::vector<float> tri;
            if (guide) {
                std::vector<float> gm = guide->predict(img);
                tri = makeTrimap(m, erode, dilate, &gm);
            } else {
                tri = makeTrimap(m, erode, dilate);
            }
            alpha = hairPass ? vm->refineHair(img, tri, padFrac, 32) : vm->refine(img, tri, padFrac, 32);
            vmMs += nowMs() - tv;
        } else {
            alpha = m.a;
        }
        if (guidedRadius > 0) guidedFilter(alpha, img, guidedRadius, guidedEps);
        if (featherPx > 0.1f) feather(alpha, img.w, img.h, featherPx);
        if (sprinkles > 0 || fillHoleArea > 0) cleanComponents(alpha, img.w, img.h, sprinkles, fillHoleArea);
        if (black != 0.0f || white != 1.0f) applyLevels(alpha, black, white);
        if (binThr >= 0.0f) binarize(alpha, binThr);
        if (temporal > 0.0f && !prevAlpha.empty() && prevAlpha.size() == alpha.size()) temporalBlend(alpha, prevAlpha, temporal);
        prevAlpha = alpha;
        const double tw = nowMs();
        const std::string outPath = formatOutPath(outPat, f);
        writeMatte(outPath, img, alpha, wo);
        ioMs += nowMs() - tw;
        std::cout << "  wrote frame " << f << " -> " << outPath << "\n";
    }

    std::cout << std::fixed << std::setprecision(2)
              << "done: " << seq.frames.size() << " frames in " << (nowMs() - t0) / 1000.0 << " s"
              << "  (load+sam3.1 " << samMs / 1000.0 << " s, vitmatte " << vmMs / 1000.0 << " s, io " << ioMs / 1000.0 << " s"
              << (notPresent ? (", absent frames " + std::to_string(notPresent)).c_str() : "") << ")\n";
    return 0;
}

int main(int argc, char** argv) {
    try {
        if (argc < 2) { usage(); return 1; }
        std::string cmd = argv[1];
        std::map<std::string, std::vector<std::string>> o;
        std::vector<std::string> pos;
        for (int i = 2; i < argc; ++i) {
            std::string s = argv[i];
            if (s.rfind("--", 0) != 0) { pos.push_back(s); continue; }
            if (s.rfind("--", 0) == 0) {
                std::string k = s.substr(2);
                if (k == "box") {                      // --box x1 y1 x2 y2 (or comma separated single token)
                    if (i + 4 < argc && std::string(argv[i + 1]).rfind("--", 0) != 0) { for (int j = 0; j < 4; ++j) o[k].push_back(argv[++i]); }
                    else if (i + 1 < argc) { std::string csv = argv[++i]; for (auto& ch : csv) if (ch == ',') ch = ' '; std::istringstream is(csv); std::string t; while (is >> t) o[k].push_back(t); }
                    continue;
                }
                bool isFlag = (k == "no-track");
                if (!isFlag && i + 1 < argc && std::string(argv[i + 1]).rfind("--", 0) != 0) o[k].push_back(argv[++i]);
                else o[k].push_back("1");
            }
        }
        if (cmd == "doctor") return cmdDoctor(o);
        if (cmd == "formats") return cmdFormats();
        if (cmd == "format-test") return cmdFormatTest(o);
        if (cmd == "combine-mattes") return cmdCombine(o, pos);
        if (cmd == "scan-chroma") return cmdScanChroma(o, pos);
        if (cmd == "detect-ck-holes") return cmdDetectCkHoles(o);
        if (cmd == "patch-ck-holes") return cmdPatchCkHoles(o);
        if (cmd == "pack-aov") return cmdPackAov(o, pos);
        if (cmd == "ocio") return cmdOcio(o, pos);
        if (cmd == "tokenize") return cmdTokenize(o, pos);
        if (cmd == "run") return cmdRun(o);
        usage(); return 1;
    } catch (const std::exception& e) {
        std::cerr << "ERROR: " << e.what() << "\n";
        return 2;
    }
}
