// Rotoist — OFX node for Foundry Nuke 17.1 (M2)
//
// com.vfxtoolset.rotoist · label "Rotoist"
//   * sequence mode : reads an image sequence itself (OIIO), runs SAM 3.1 / SAM 3 text -> ViTMatte (+ hair pass,
//                     optional BiRefNet guide) -> post, caches per-frame masks + alpha, exports the matte sequence,
//                     and returns the cached matte for the host frame.
//   * source clip   : takes the host frame (float RGBA), refines per frame (SAM 3.1/tracker + ViTMatte/MEMatte-free),
//                     tracking forward/backward from the anchor frame; CorridorKey is not available in clip mode.
//   * Bake          : background thread; Auto bake waits for the requested frame on render.
//   * cache         : <cacheRoot>/jobs/<hash16>/{manifest.json,masks/,alpha/,log.txt}, resumable per frame.
//
// OFX boilerplate pattern follows AIMATTE (MIT, (c) 2026 PRUDHVIV) — see THIRD_PARTY_NOTICES.

#include "ofxImageEffect.h"
#include "engine.h"
#include "sha256.h"
#include <OpenImageIO/imageio.h>

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <string>
#include <thread>
#include <vector>
#ifdef _WIN32
#include <windows.h>
#include <shellapi.h>
#endif

using namespace rotoist;

#define ROTOIST_PLUGIN_ID "com.vfxtoolset.rotoist"
#define ROTOIST_PLUGIN_NAME "Rotoist"
#define ROTOIST_PLUGIN_LABEL "Rotoist"

// ---------------------------------------------------------------- OFX globals
static OfxHost* gHost = nullptr;
static OfxPropertySuiteV1* gProp = nullptr;
static OfxImageEffectSuiteV1* gEffect = nullptr;
static OfxParameterSuiteV1* gParam = nullptr;

// ---------------------------------------------------------------- small helpers
static std::string envStr(const char* n) {
    const char* v = std::getenv(n);
    return (v && *v) ? std::string(v) : "";
}
static std::string normSlashes(std::string s) {
    for (auto& c : s) if (c == '\\') c = '/';
    while (s.size() > 1 && s.back() == '/') s.pop_back();
    return s;
}
static std::string trimStr(const std::string& s) {
    size_t a = s.find_first_not_of(" \t\r\n"), b = s.find_last_not_of(" \t\r\n");
    return a == std::string::npos ? std::string() : s.substr(a, b - a + 1);
}
static bool dirExists(const std::string& p) {
    std::error_code ec;
    return std::filesystem::exists(p, ec) && std::filesystem::is_directory(p, ec);
}

struct AppPaths {
    std::string programRoot, modelsDir, cacheRoot, ckBackend, ckPython, configFile, ofxDir, ocioConfigDefault;
};

static std::map<std::string, std::string> parseFlatJson(const std::string& text) {
    std::map<std::string, std::string> out;
    size_t i = 0, n = text.size();
    auto skipWs = [&]() { while (i < n && (text[i] == ' ' || text[i] == '\t' || text[i] == '\r' || text[i] == '\n')) ++i; };
    while (i < n) {
        skipWs();
        if (i >= n || text[i] != '"') { ++i; continue; }
        ++i;
        std::string key;
        while (i < n && text[i] != '"') { if (text[i] == '\\' && i + 1 < n) ++i; key += text[i++]; }
        if (i >= n) break;
        ++i;
        skipWs();
        if (i >= n || text[i] != ':') continue;
        ++i; skipWs();
        if (i >= n || text[i] != '"') { while (i < n && text[i] != ',' && text[i] != '}') ++i; continue; }
        ++i;
        std::string val;
        while (i < n && text[i] != '"') {
            if (text[i] == '\\' && i + 1 < n) { ++i; val += (text[i] == 'n' ? '\n' : text[i]); }
            else val += text[i];
            ++i;
        }
        if (i < n) ++i;
        out[key] = val;
    }
    return out;
}

static AppPaths resolvePaths() {
    AppPaths p;
    std::string home = envStr("USERPROFILE");
    p.configFile = envStr("ROTOIST_CONFIG");
    if (p.configFile.empty() && !home.empty()) p.configFile = normSlashes(home) + "/.nuke/Rotoist/rotoist_config.json";
    std::map<std::string, std::string> cfg;
    if (!p.configFile.empty()) {
        std::ifstream f(p.configFile);
        if (f) { std::stringstream ss; ss << f.rdbuf(); cfg = parseFlatJson(ss.str()); }
    }
    auto get = [&](const char* k) -> std::string { auto it = cfg.find(k); return it == cfg.end() ? std::string() : trimStr(it->second); };
    p.programRoot = envStr("ROTOIST_PROGRAM_ROOT");
    if (p.programRoot.empty()) p.programRoot = get("program_root");
    if (p.programRoot.empty()) {
        // <root>/dist/ofx/Rotoist.ofx.bundle/Contents/Win64 -> up 5 = <root>
        std::string md = normSlashes(moduleDirOf(reinterpret_cast<const void*>(&resolvePaths)));
        std::filesystem::path d(md);
        for (int i = 0; i < 5 && d.has_relative_path(); ++i) d = d.parent_path();
        p.programRoot = d.generic_string();
    }
    p.programRoot = normSlashes(p.programRoot);
    p.modelsDir = envStr("ROTOIST_MODELS_DIR");
    if (p.modelsDir.empty()) p.modelsDir = get("models_dir");
    if (p.modelsDir.empty()) p.modelsDir = p.programRoot + "/models";
    p.cacheRoot = envStr("ROTOIST_CACHE_ROOT");
    if (p.cacheRoot.empty()) p.cacheRoot = get("cache_root");
    if (p.cacheRoot.empty()) p.cacheRoot = p.programRoot + "/cache/Rotoist";
    p.ckBackend = get("corridorkey_backend");
    if (p.ckBackend.empty()) {
        std::string cand = p.programRoot + "/third_party/CorridorKey2.0";
        if (!fileExists(cand + "/corridorkey/runtime.py")) {
            std::filesystem::path sib = std::filesystem::path(p.programRoot).parent_path() / "CorridorKey" / "CorridorKey2.0";
            if (fileExists(sib.generic_string() + "/corridorkey/runtime.py")) cand = sib.generic_string();
        }
        p.ckBackend = cand;
    }
    p.ckPython = get("corridorkey_python");
    if (p.ckPython.empty()) p.ckPython = p.ckBackend + "/_conda/envs/corridorkey/python.exe";
    p.modelsDir = normSlashes(p.modelsDir); p.cacheRoot = normSlashes(p.cacheRoot); p.programRoot = normSlashes(p.programRoot);
    p.ckBackend = normSlashes(p.ckBackend); p.ckPython = normSlashes(p.ckPython);
    p.ofxDir = normSlashes(moduleDirOf(reinterpret_cast<const void*>(&resolvePaths)));
    std::string ocioDef = p.programRoot + "/config/ocio/studio-config-v4.0.0_aces-v2.0_ocio-v2.5.ocio";
    p.ocioConfigDefault = fileExists(ocioDef) ? ocioDef : "";
    return p;
}

// ---------------------------------------------------------------- plugin log file
static std::string stampNow() {
    std::time_t t = std::time(nullptr);
    std::tm tm{};
#ifdef _WIN32
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    char b[32]; std::strftime(b, sizeof b, "%Y-%m-%d %H:%M:%S", &tm);
    return b;
}

class PluginLog {
public:
    void line(const std::string& s) {
        std::call_once(once_, [this]() { open(); });
        std::lock_guard<std::mutex> lk(mu_);
        if (f_.is_open()) {
            f_ << stampNow() << "  [" << std::this_thread::get_id() << "]  " << s << "\n";
            f_.flush();
        }
    }
    std::string path() {
        std::call_once(once_, [this]() { open(); });
        return path_;
    }
private:
    void open() {
        AppPaths p = resolvePaths();
        std::string dir = p.cacheRoot + "/logs";
        std::error_code ec; std::filesystem::create_directories(dir, ec);
        std::time_t t = std::time(nullptr);
        std::tm tm{};
#ifdef _WIN32
        localtime_s(&tm, &t);
#else
        localtime_r(&t, &tm);
#endif
        char b[64]; std::strftime(b, sizeof b, "%Y%m%d_%H%M%S", &tm);
#ifdef _WIN32
        unsigned long pid = GetCurrentProcessId();
#else
        unsigned long pid = 0;
#endif
        path_ = dir + "/rotoist_" + b + "_" + std::to_string(pid) + ".log";
        f_.open(path_, std::ios::out | std::ios::app);
    }
    std::once_flag once_;
    std::mutex mu_;
    std::ofstream f_;
    std::string path_;
};
static PluginLog gLog;

// ---------------------------------------------------------------- bundle DLL preload (delay-loaded OIIO + ORT core)
static void preloadBundle() {
    static std::once_flag once;
    std::call_once(once, []() {
#ifdef _WIN32
        // NOTE: keep native backslashes here — LOAD_WITH_ALTERED_SEARCH_PATH needs to derive the bundle directory
        // from the path to find the sibling DLLs (forward slashes made it fail with error 126 inside Nuke).
        std::string dir = moduleDirOf(reinterpret_cast<const void*>(&preloadBundle));
        if (dir.empty()) { gLog.line("[dll] cannot determine bundle dir"); return; }
        std::wstring wdir(dir.begin(), dir.end());
        auto load = [&](const wchar_t* dll) -> bool {
            std::wstring p = wdir + L"\\" + dll;
            HMODULE h = LoadLibraryExW(p.c_str(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
            gLog.line(std::string("[dll] preload ") + std::string(dll, dll + wcslen(dll)) + (h ? " OK" : (" FAILED err=" + std::to_string((int)GetLastError()))));
            return h != nullptr;
        };
        load(L"OpenImageIO.dll");
        load(L"OpenImageIO_Util.dll");
        // renamed ORT core; the CUDA/shared providers are loaded lazily by ORT itself from this directory
        load(L"rotoist_ort.dll");
#endif
    });
}

// ---------------------------------------------------------------- param access helpers
static OfxParamHandle getParam(OfxParamSetHandle ps, const char* name) {
    if (!gParam || !ps) return nullptr;
    OfxParamHandle h = nullptr;
    if (gParam->paramGetHandle(ps, name, &h, nullptr) != kOfxStatOK) return nullptr;
    return h;
}
static std::string getStr(OfxParamSetHandle ps, const char* name, const char* def = "") {
    OfxParamHandle h = getParam(ps, name);
    if (!h) return def;
    char* v = nullptr;
    if (gParam->paramGetValue(h, &v) == kOfxStatOK && v) return v;
    return def;
}
static int getInt(OfxParamSetHandle ps, const char* name, int def = 0) {
    OfxParamHandle h = getParam(ps, name);
    if (!h) return def;
    int v = def;
    gParam->paramGetValue(h, &v);
    return v;
}
static double getDbl(OfxParamSetHandle ps, const char* name, double def = 0.0) {
    OfxParamHandle h = getParam(ps, name);
    if (!h) return def;
    double v = def;
    gParam->paramGetValue(h, &v);
    return v;
}
static void setKnobStr(OfxParamSetHandle ps, const char* name, const std::string& v) {
    OfxParamHandle h = getParam(ps, name);
    if (h) gParam->paramSetValue(h, v.c_str());
}
static void setKnobDbl(OfxParamSetHandle ps, const char* name, double v) {
    OfxParamHandle h = getParam(ps, name);
    if (h) gParam->paramSetValue(h, v);
}

// reads all knobs into a JobSpec (paths resolved from knobs / config / env)
static JobSpec readSpec(OfxParamSetHandle ps) {
    JobSpec s;
    AppPaths paths = resolvePaths();
    s.mode = getInt(ps, "Source", 0) == 1 ? "clip" : "sequence";
    s.sequence = normSlashes(trimStr(getStr(ps, "Sequence")));
    s.customRange = getInt(ps, "Range", 0) == 1;
    s.first = getInt(ps, "First", 0);
    s.last = getInt(ps, "Last", 0);
    s.step = std::max(1, getInt(ps, "Step", 1));
    s.layer = trimStr(getStr(ps, "Layer"));
    static const char* cs[] = {"auto", "srgb", "linear"};
    s.inputColorspace = cs[std::clamp(getInt(ps, "Input colour space", 0), 0, 2)];
    {
        std::string oc = normSlashes(trimStr(getStr(ps, "OCIO config")));
        s.ocioConfig = oc.empty() ? paths.ocioConfigDefault : oc;
        s.inputOcioSpace = trimStr(getStr(ps, "Input OCIO space"));
    }

    static const char* prompt[] = {"text", "box", "points", "maskfile", "maskclip", "none", "autohint", "fg_hint"};
    s.promptType = prompt[std::clamp(getInt(ps, "Prompt", 0), 0, 7)];
    s.text = trimStr(getStr(ps, "Text prompt"));
    s.textIndex = std::clamp(getInt(ps, "Text index", 0), 0, 15);
    s.textThreshold = (float)getDbl(ps, "Text score threshold", 0.5);
    s.box[0] = (float)getDbl(ps, "Box x1", 0.0); s.box[1] = (float)getDbl(ps, "Box y1", 0.0);
    s.box[2] = (float)getDbl(ps, "Box x2", 0.0); s.box[3] = (float)getDbl(ps, "Box y2", 0.0);
    s.points = trimStr(getStr(ps, "Points"));
    s.maskFile = normSlashes(trimStr(getStr(ps, "Mask file")));
    s.refFrame = getInt(ps, "Reference frame", 0);
    s.track = getInt(ps, "Track", 1) != 0;
    s.objectsSpec = trimStr(getStr(ps, "Objects")).empty() ? std::string() : getStr(ps, "Objects");

    static const char* refiners[] = {"vitmatte", "none", "corridorkey", "vitmatte_ck"};
    s.refiner = refiners[std::clamp(getInt(ps, "Refiner mode", 0), 0, 3)];
    s.vitmatteModel = getInt(ps, "ViTMatte model", 0) == 1 ? "base" : "small";
    s.trimapErode = (float)getDbl(ps, "Trimap erode", 15.0);
    s.trimapDilate = (float)getDbl(ps, "Trimap dilate", 40.0);
    s.vitmattePad = (float)getDbl(ps, "ViTMatte pad", 0.10);
    s.hairPass = getInt(ps, "Hair pass", 1) != 0;
    s.guide = getInt(ps, "BiRefNet guide", 0) != 0;

    // CorridorKey 2.0 refiner
    s.ckHintQuality = (float)getDbl(ps, "Hint quality", 0.75);
    s.ckCarryHint = getInt(ps, "Carry hint", 1) != 0;
    static const int ckWin[] = {0, 8, 24, 48, 80};
    s.ckWindow = ckWin[std::clamp(getInt(ps, "Window", 0), 0, 4)];
    s.ckLowVram = std::clamp(getInt(ps, "Low VRAM", 0), 0, 2);          // 0 auto | 1 on | 2 off
    s.ckModelScale = (float)getDbl(ps, "Internal resolution", 1.0);
    s.ckDespill = (float)getDbl(ps, "Despill", 0.5);
    s.ckCarryQuality = 0.95f;
    std::string bf = normSlashes(trimStr(getStr(ps, "Backend folder")));
    s.ckBackend = bf.empty() ? paths.ckBackend : bf;
    s.ckPython = paths.ckPython;
    if (!bf.empty() && normSlashes(paths.ckBackend) != bf) {
        std::string guess = bf + "/_conda/envs/corridorkey/python.exe";
        s.ckPython = fileExists(guess) ? guess : paths.ckPython;
    }
    s.ckWorker = paths.programRoot + "/engine/ck_worker.py";

    s.feather = (float)getDbl(ps, "Feather", 0.0);
    s.growShrinkPx = (float)getDbl(ps, "Grow / shrink", 0.0);
    s.black = (float)getDbl(ps, "Black", 0.0);
    s.white = (float)getDbl(ps, "White", 1.0);
    s.gamma = (float)getDbl(ps, "Gamma", 1.0);
    s.binarize = getInt(ps, "Binarize", 0) != 0;
    s.binarizeThr = (float)getDbl(ps, "Binarize threshold", 0.5);
    s.guidedRadius = std::max(0, getInt(ps, "Guided filter radius", 0));
    s.guidedEps = (float)getDbl(ps, "Guided filter eps", 0.01);
    s.sprinkles = std::max(0, getInt(ps, "Remove sprinkles", 0));
    s.fillHoles = std::max(0, getInt(ps, "Fill holes", 0));
    s.temporalSmooth = (float)getDbl(ps, "Temporal smooth", 0.0);

    s.outputPattern = trimStr(getStr(ps, "Output pattern"));
    s.outputMode = getInt(ps, "Output mode", 0) == 1 ? "cutout" : "matte";
    static const int depths[] = {0, 8, 10, 12, 16, 32};
    s.bitDepth = depths[std::clamp(getInt(ps, "Bit depth", 0), 0, 5)];
    static const char* comp[] = {"zip", "piz", "dwa", "zips", "rle", "none"};
    s.exrCompression = comp[std::clamp(getInt(ps, "EXR compression", 0), 0, 5)];
    static const char* ch[] = {"A", "Y", "RGB"};
    s.matteChannel = ch[std::clamp(getInt(ps, "Matte channel (EXR)", 0), 0, 2)];
    s.frameOffset = getInt(ps, "Frame offset", 0);
    s.overwrite = getInt(ps, "Overwrite", 1) != 0;

    std::string cf = normSlashes(trimStr(getStr(ps, "Cache folder")));
    std::string mf = normSlashes(trimStr(getStr(ps, "Models folder")));
    s.cacheRoot = cf.empty() ? paths.cacheRoot : cf;
    s.modelsDir = mf.empty() ? paths.modelsDir : mf;
    s.keepIntermediates = getInt(ps, "Keep intermediates", 0) != 0;
    s.useCuda = getInt(ps, "Device", 0) == 0;
    s.threads = std::clamp(getInt(ps, "Threads", 8), 1, 64);

    // clip-mode "auto" = pixels as-is (display-referred), matching the sequence rule only for non-EXR reads
    if (s.mode == "clip" && s.inputColorspace == "auto") s.inputColorspace = "srgb";
    return s;
}

// ---------------------------------------------------------------- OFX image fetch
struct ImageRef {
    OfxPropertySetHandle handle = nullptr;
    void* data = nullptr;
    int rowBytes = 0, comps = 4;
    int bounds[4] = {0, 0, 0, 0};   // x1, y1, x2, y2
    ~ImageRef() { if (handle) gEffect->clipReleaseImage(handle); }
    float* row(int y) const { return reinterpret_cast<float*>(static_cast<char*>(data) + static_cast<ptrdiff_t>(y - bounds[1]) * rowBytes); }
};

static OfxStatus fetchImage(OfxImageEffectHandle effect, const char* clipName, OfxTime t, ImageRef& img) {
    OfxImageClipHandle clip = nullptr;
    if (gEffect->clipGetHandle(effect, clipName, &clip, nullptr) != kOfxStatOK || !clip) return kOfxStatFailed;
    if (gEffect->clipGetImage(clip, t, nullptr, &img.handle) != kOfxStatOK || !img.handle) { img.handle = nullptr; return kOfxStatFailed; }
    char* depth = nullptr; char* comps = nullptr;
    gProp->propGetString(img.handle, kOfxImageEffectPropPixelDepth, 0, &depth);
    gProp->propGetString(img.handle, kOfxImageEffectPropComponents, 0, &comps);
    if (!depth || !comps || std::strcmp(depth, kOfxBitDepthFloat) != 0) return kOfxStatErrImageFormat;
    if (!std::strcmp(comps, kOfxImageComponentRGBA)) img.comps = 4;
    else if (!std::strcmp(comps, kOfxImageComponentRGB)) img.comps = 3;
    else return kOfxStatErrImageFormat;
    gProp->propGetPointer(img.handle, kOfxImagePropData, 0, &img.data);
    gProp->propGetInt(img.handle, kOfxImagePropRowBytes, 0, &img.rowBytes);
    gProp->propGetIntN(img.handle, kOfxImagePropBounds, 4, img.bounds);
    return img.data ? kOfxStatOK : kOfxStatFailed;
}

static void zeroImage(ImageRef& dst) {
    const int n = dst.bounds[2] - dst.bounds[0];
    if (n <= 0) return;
    std::vector<float> z((size_t)n * dst.comps, 0.0f);
    for (int y = dst.bounds[1]; y < dst.bounds[3]; ++y) std::memcpy(dst.row(y), z.data(), z.size() * sizeof(float));
}

// ---------------------------------------------------------------- instance / bake state
struct BakeJob {
    std::mutex mu;
    std::condition_variable cv;
    std::thread th;
    std::atomic<bool> cancel{false};
    bool finished = false;
    bool ok = false;
    std::string err;
    std::string statusText = "queued";
    double progress = 0.0;
    ResolvedJob rj;
    std::string hash, jobDir;
    std::set<int> ready;
    OfxParamSetHandle paramSet = nullptr;

    ~BakeJob() {
        if (th.joinable()) {
            if (th.get_id() == std::this_thread::get_id()) th.detach();
            else th.join();
        }
    }
    bool isFinished() {
        std::lock_guard<std::mutex> lk(mu);
        return finished;
    }
    // updates job fields + Status/Progress knobs (thread-safe; serialized on mu)
    void updateStatus(const std::string& text, double prog) {
        std::lock_guard<std::mutex> lk(mu);
        statusText = text;
        if (prog >= 0.0) progress = prog;
        if (paramSet) {
            setKnobStr(paramSet, "Status", statusText);
            setKnobDbl(paramSet, "Progress", progress);
        }
    }
};

struct ClipFrame {
    uint64_t fp = 0;
    std::vector<float> alpha;
};
struct ClipState {
    std::string key;
    int w = 0, h = 0;
    std::map<int, ClipFrame> frames;
    bool hasAnchor = false;
    int anchorFrame = 0;
    ImageF anchorImg;
    MaskF anchorMask;
    bool seedValid = false;
    int stateFrame = 0, stateDir = 0;
};

struct Instance {
    OfxImageEffectHandle effect = nullptr;
    OfxParamSetHandle paramSet = nullptr;
    std::mutex mu;
    std::shared_ptr<BakeJob> bake;
    ClipState clip;
    bool dead = false;
};

static std::mutex gInstMu;
static std::map<OfxImageEffectHandle, std::shared_ptr<Instance>> gInstances;

static std::shared_ptr<Instance> getInstance(OfxImageEffectHandle effect) {
    std::lock_guard<std::mutex> lk(gInstMu);
    auto it = gInstances.find(effect);
    return it == gInstances.end() ? nullptr : it->second;
}

// content fingerprint (FNV-1a over every 61st byte) — clip-mode cache guard
static uint64_t contentFp(const ImageF& img) {
    const uint8_t* b = reinterpret_cast<const uint8_t*>(img.rgb.data());
    const size_t n = img.rgb.size() * sizeof(float);
    uint64_t h = 1469598103934665603ull;
    h ^= (uint64_t)img.w; h *= 1099511628211ull;
    h ^= (uint64_t)img.h; h *= 1099511628211ull;
    for (size_t i = 0; i < n; i += 61) { h ^= b[i]; h *= 1099511628211ull; }
    return h;
}

static std::string f2str(float v) { char b[64]; std::snprintf(b, sizeof b, "%.6g", (double)v); return b; }

static std::string clipParamKey(const JobSpec& s, int w, int h) {
    Sha256 hs;
    hs.update(std::string("clip-v1|") + kRotoistVersion + "|" + std::to_string(w) + "x" + std::to_string(h) + "\n");
    hs.update("prompt=" + s.promptType + "|" + s.text + "|" + std::to_string(s.textIndex) + "|" + f2str(s.textThreshold) + "\n");
    hs.update("box=" + f2str(s.box[0]) + "," + f2str(s.box[1]) + "," + f2str(s.box[2]) + "," + f2str(s.box[3]) + "|points=" + s.points + "|mask=" + s.maskFile + "\n");
    if (!s.maskFile.empty()) {
        std::error_code ec; auto sz = std::filesystem::file_size(s.maskFile, ec); auto mt = std::filesystem::last_write_time(s.maskFile, ec);
        hs.update("maskid=" + std::to_string((unsigned long long)sz) + "|" + std::to_string((long long)mt.time_since_epoch().count()) + "\n");
    }
    hs.update("ref=" + std::to_string(s.refFrame) + "|track=" + (s.track ? "1" : "0") + "\n");
    hs.update("refiner=" + s.refiner + "|" + s.vitmatteModel + "|" + f2str(s.trimapErode) + "|" + f2str(s.trimapDilate) + "|" + f2str(s.vitmattePad) + "|hair=" + (s.hairPass ? "1" : "0") + "|guide=" + (s.guide ? "1" : "0") + "\n");
    hs.update("post=" + f2str(s.feather) + "|" + f2str(s.growShrinkPx) + "|" + f2str(s.black) + "|" + f2str(s.white) + "|" + f2str(s.gamma) + "|" + (s.binarize ? "1" : "0") + "|" + f2str(s.binarizeThr) + "\n");
    hs.update("cs=" + s.inputColorspace + "|models=" + s.modelsDir + "|dev=" + (s.useCuda ? "cuda" : "cpu") + "|thr=" + std::to_string(s.threads) + "\n");
    return hs.hex().substr(0, 24);
}

static std::string ckBackendSummary();

// ---------------------------------------------------------------- bake thread management (caller holds inst.mu)
static void bakeThreadMain(std::shared_ptr<BakeJob> job) {
    std::unique_lock<std::mutex> g(computeMutex());
    JobCallbacks cb;
    cb.cancel = &job->cancel;
    cb.log = [](const std::string& line) { gLog.line(line); };
    cb.status = [job](const std::string& status, double prog) { job->updateStatus(status, prog); };
    cb.frameReady = [job](int f) {
        std::lock_guard<std::mutex> lk(job->mu);
        job->ready.insert(f);
        job->cv.notify_all();
    };
    JobResult r = runSequenceJob(job->rj, cb);
    {
        std::lock_guard<std::mutex> lk(job->mu);
        job->ok = r.ok;
        job->err = r.error;
        job->finished = true;
        if (r.cancelled) {
            job->statusText = "cancelled after " + std::to_string(r.framesComputed + r.framesCached) + "/" + std::to_string(job->rj.seq.frames.size()) + " frames";
            job->progress = 0.0;
            if (job->paramSet) { setKnobStr(job->paramSet, "Status", job->statusText); setKnobDbl(job->paramSet, "Progress", 0.0); }
        } else if (!r.ok) {
            job->statusText = "error: " + r.error;
            if (job->paramSet) setKnobStr(job->paramSet, "Status", job->statusText);
        }
        // refresh the CorridorKey worker state knob (model may now be loaded / worker may have been killed)
        if (job->paramSet) {
            setKnobStr(job->paramSet, "Worker", CkWorker::get().statusText());
            setKnobStr(job->paramSet, "CK backend status", ckBackendSummary());
        }
        job->cv.notify_all();
    }
}

static std::shared_ptr<BakeJob> startBakeLocked(Instance& inst, const ResolvedJob& rj, std::string& errOut) {
    // stop + join a previous bake of this instance
    if (inst.bake) {
        inst.bake->cancel = true;
        if (inst.bake->th.joinable()) {
            if (inst.bake->th.get_id() == std::this_thread::get_id()) inst.bake->th.detach();
            else inst.bake->th.join();
        }
        inst.bake.reset();
    }
    std::error_code ec;
    std::filesystem::create_directories(rj.jobDir + "/alpha", ec);
    std::filesystem::create_directories(rj.jobDir + "/masks", ec);
    if (!dirExists(rj.jobDir)) { errOut = "cannot create cache folder " + rj.jobDir + " (" + ec.message() + ")"; return nullptr; }

    auto job = std::make_shared<BakeJob>();
    job->rj = rj;
    job->hash = rj.jobHash;
    job->jobDir = rj.jobDir;
    job->paramSet = inst.paramSet;
    job->statusText = "starting: " + std::to_string(rj.seq.frames.size()) + " frames, job " + rj.jobHash.substr(0, 16);
    setKnobStr(inst.paramSet, "Status", job->statusText);
    setKnobDbl(inst.paramSet, "Progress", 0.0);
    inst.bake = job;
    gLog.line("bake start: hash " + rj.jobHash.substr(0, 16) + " frames " + std::to_string(rj.seq.frames.size()) + " ref " + std::to_string(rj.refFrame) +
              " -> " + rj.jobDir);
    job->th = std::thread([job]() { bakeThreadMain(job); });
    return job;
}

static void cancelBakeAsync(Instance& inst) {
    std::lock_guard<std::mutex> lk(inst.mu);
    if (inst.bake && !inst.bake->isFinished()) inst.bake->cancel = true;
}

// ---------------------------------------------------------------- diagnostics
static std::string modelsSummary(const std::string& modelsDir) {
    struct M { const char* rel; const char* label; bool required; };
    static const M need[] = {
        {"/sam31/onnx/encoder-fp16-1008.onnx", "sam31", true},
        {"/sam31/onnx/tracking-step-fixed.onnx", "sam31", true},
        {"/sam3/sam3_image_encoder_fused_fp16.onnx", "sam3", false},
        {"/sam3/bpe_simple_vocab_16e6.txt", "sam3", false},
        {"/vitmatte/vitmatte-small.onnx", "vitmatte", true},
        {"/vitmatte/vitmatte-base.onnx", "vitmatte", true},
        {"/birefnet/birefnet_hr_matting_1024.onnx", "birefnet", true},
    };
    std::map<std::string, bool> ok;
    std::map<std::string, bool> req;
    std::string missing;
    for (auto& m : need) {
        bool e = fileExists(modelsDir + m.rel);
        if (ok.find(m.label) == ok.end()) { ok[m.label] = true; req[m.label] = m.required; }
        ok[m.label] = ok[m.label] && e;
        if (!e && m.required) missing += std::string(missing.empty() ? "" : ", ") + m.label + ":" + m.rel;
    }
    std::string s = modelsDir + "  |  ";
    bool first = true;
    for (auto& kv : ok) {
        s += std::string(first ? "" : " | ") + kv.first + (kv.second ? " ok" : (req[kv.first] ? " MISSING" : " optional"));
        first = false;
    }
    if (!missing.empty()) s += "  |  missing: " + missing;
    return s;
}

static std::string oiioFormatsSummary() {
    try {
        return std::string("OIIO ") + OIIO_VERSION_STRING +
               "\nread  : " + inputFormatList() + "\nwrite : " + outputFormatList();
    } catch (const std::exception& e) {
        return std::string("OIIO query failed: ") + e.what();
    }
}

static std::string ortSummary() {
    try {
        preloadBundle();
        (void)OrtRuntime::get();
        auto prov = OrtRuntime::availableProviders();
        std::string pl;
        for (size_t i = 0; i < prov.size(); ++i) pl += (i ? ", " : "") + prov[i];
        return "ONNX Runtime " + std::string(OrtGetApiBase()->GetVersionString()) + "  ·  providers: " + pl + "  ·  resident sessions load lazily on first bake";
    } catch (const std::exception& e) {
        return std::string("ORT error: ") + e.what();
    }
}

static std::string ckBackendSummary() {
    AppPaths paths = resolvePaths();
    std::string s = paths.ckBackend + (dirExists(paths.ckBackend) ? "  ·  backend found" : "  ·  backend MISSING") +
                    (fileExists(paths.ckPython) ? ", conda python found" : ", conda python MISSING") +
                    (fileExists(paths.programRoot + "/engine/ck_worker.py") ? ", worker script ok" : ", worker script MISSING");
    std::string wst = CkWorker::get().statusText();
    s += "\n" + wst;
    std::string wl = CkWorker::get().lastStderrLog();
    if (!wl.empty()) s += "\nworker log: " + wl;
    return s;
}

static std::string ocioSummary(const std::string& configPath) {
    OcioConfigInfo info = ocioInspect(configPath);
    if (!info.ok)
        return std::string("OCIO error: ") + info.error + (configPath.empty() ? " (no OCIO config path — set 'OCIO config' or $OCIO)" : "");
    std::string s = "config: " + (configPath.empty() ? std::string("$OCIO") : configPath) + "\nscene_linear: " + info.sceneLinear +
                    "\nspaces (" + std::to_string(info.spaces.size()) + "): ";
    for (size_t i = 0; i < info.spaces.size(); ++i) { if (i) s += " · "; s += info.spaces[i]; }
    return s;
}

static void refreshDiagnostics(OfxParamSetHandle ps) {
    AppPaths paths = resolvePaths();
    std::string models = normSlashes(trimStr(getStr(ps, "Models folder")));
    if (models.empty()) models = paths.modelsDir;
    setKnobStr(ps, "Models", modelsSummary(models));
    setKnobStr(ps, "ORT / CUDA", ortSummary());
    setKnobStr(ps, "OIIO formats", oiioFormatsSummary());
    setKnobStr(ps, "CK backend status", ckBackendSummary());
    setKnobStr(ps, "Worker", CkWorker::get().statusText());
    std::string ocfg = normSlashes(trimStr(getStr(ps, "OCIO config")));
    if (ocfg.empty()) ocfg = paths.ocioConfigDefault;
    setKnobStr(ps, "OCIO", ocioSummary(ocfg));
    setKnobStr(ps, "Log file", gLog.path());
}

static void openFolder(const std::string& dir) {
#ifdef _WIN32
    std::error_code ec; std::filesystem::create_directories(dir, ec);
    std::wstring w(dir.begin(), dir.end());
    ShellExecuteW(nullptr, L"open", w.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
#else
    (void)dir;
#endif
}

// ---- push button handlers (main thread)
static void onBakePressed(const std::shared_ptr<Instance>& inst) {
    try {
        JobSpec spec = readSpec(inst->paramSet);
        ResolvedJob rj = resolveJob(spec);
        std::lock_guard<std::mutex> lk(inst->mu);
        std::string err;
        auto job = startBakeLocked(*inst, rj, err);
        if (!job) { setKnobStr(inst->paramSet, "Status", "error: " + err); gLog.line("bake start error: " + err); }
    } catch (const std::exception& e) {
        setKnobStr(inst->paramSet, "Status", std::string("error: ") + e.what());
        gLog.line(std::string("bake start error: ") + e.what());
    }
}

static void onClearCache(const std::shared_ptr<Instance>& inst) {
    JobSpec spec = readSpec(inst->paramSet);
    int n = clearJobsCache(spec.cacheRoot);
    gLog.line("clear cache: removed " + std::to_string(n) + " job dir(s) under " + spec.cacheRoot + "/jobs");
    setKnobStr(inst->paramSet, "Status", "cache cleared (" + std::to_string(n) + " job folders)");
    setKnobDbl(inst->paramSet, "Progress", 0.0);
}

static void onUnloadCk(const std::shared_ptr<Instance>& inst) {
    gLog.line("Unload CorridorKey requested");
    CkWorker::get().unload([](const std::string& s) { gLog.line(s); });
    setKnobStr(inst->paramSet, "Worker", CkWorker::get().statusText());
    setKnobStr(inst->paramSet, "CK backend status", ckBackendSummary());
    setKnobStr(inst->paramSet, "Status", "CorridorKey worker unloaded (the model reloads on the next CorridorKey job)");
}

// ---------------------------------------------------------------- render: sequence mode
static bool containsFrame(const std::vector<int>& v, int f) { return std::binary_search(v.begin(), v.end(), f); }

static void fillDstFromAlpha(ImageRef& dst, const ImageF& meta, const std::vector<float>& alpha, int aw, int ah) {
    for (int y = dst.bounds[1]; y < dst.bounds[3]; ++y) {
        float* d = dst.row(y);
        const int aRow = ah - 1 - (y - meta.data_y);
        const bool rowOk = (aRow >= 0 && aRow < ah && aw == meta.w);
        for (int x = dst.bounds[0]; x < dst.bounds[2]; ++x) {
            float a = 0.0f;
            const int aCol = x - meta.data_x;
            if (rowOk && aCol >= 0 && aCol < aw) a = clamp01(alpha[(size_t)aRow * aw + aCol]);
            float* p = d + (size_t)(x - dst.bounds[0]) * dst.comps;
            p[0] = a;
            if (dst.comps >= 2) p[1] = a;
            if (dst.comps >= 3) p[2] = a;
            if (dst.comps >= 4) p[3] = a;
        }
    }
}

static OfxStatus renderSequence(const std::shared_ptr<Instance>& inst, double t, const JobSpec& spec, ImageRef& dst) {
    ResolvedJob rj;
    try {
        rj = resolveJob(spec);
    } catch (const std::exception& e) {
        setKnobStr(inst->paramSet, "Status", std::string("error: ") + e.what());
        gLog.line(std::string("render error: ") + e.what());
        return kOfxStatFailed;
    }
    const int frame = (int)std::llround(t);
    if (!containsFrame(rj.seq.frames, frame)) {
        setKnobStr(inst->paramSet, "Status", "frame " + std::to_string(frame) + " is outside the sequence range " + std::to_string(rj.seq.frames.front()) + ".." + std::to_string(rj.seq.frames.back()) + " — nothing to bake");
        return kOfxStatOK;
    }
    const std::string ap = alphaPath(rj.jobDir, frame);
    auto loadAndFill = [&]() -> OfxStatus {
        try {
            int aw = 0, ah = 0;
            std::vector<float> alpha = readGrayRaw(ap, &aw, &ah);
            ImageF meta = readImageInfo(framePath(rj.seq, frame));
            if (aw != meta.w || ah != meta.h) throw std::runtime_error("alpha cache size mismatch");
            fillDstFromAlpha(dst, meta, alpha, aw, ah);
            return kOfxStatOK;
        } catch (const std::exception& e) {
            gLog.line(std::string("render: cannot read cached alpha: ") + e.what());
            setKnobStr(inst->paramSet, "Status", std::string("error reading alpha cache: ") + e.what());
            return kOfxStatFailed;
        }
    };
    if (fileExists(ap)) return loadAndFill();

    const bool autoBake = getInt(inst->paramSet, "Auto bake", 1) != 0;
    if (!autoBake) {
        setKnobStr(inst->paramSet, "Status", "frame " + std::to_string(frame) + " is not baked yet — press Bake (Auto bake is off)");
        return kOfxStatOK;
    }
    // find or start the bake for this job hash
    std::shared_ptr<BakeJob> job;
    {
        std::lock_guard<std::mutex> lk(inst->mu);
        if (inst->bake && !inst->bake->isFinished() && inst->bake->hash == rj.jobHash) {
            job = inst->bake;
        } else {
            std::string err;
            job = startBakeLocked(*inst, rj, err);
            if (!job) {
                setKnobStr(inst->paramSet, "Status", "error: " + err);
                gLog.line("bake start error: " + err);
                return kOfxStatFailed;
            }
        }
    }
    // wait for this frame's alpha (computed or already cached)
    {
        std::unique_lock<std::mutex> lk(job->mu);
        job->cv.wait(lk, [&]() { return job->ready.count(frame) > 0 || job->finished; });
    }
    if (fileExists(ap)) return loadAndFill();
    std::string st;
    { std::lock_guard<std::mutex> lk(job->mu); st = job->statusText; }
    gLog.line("render: frame " + std::to_string(frame) + " not produced (" + st + ")");
    return kOfxStatOK;   // zeros
}

// ---------------------------------------------------------------- render: source clip mode
static OfxStatus renderClip(OfxImageEffectHandle effect, const std::shared_ptr<Instance>& inst, double t, const JobSpec& spec, ImageRef& dst) {
    if (refinerNeedsCk(spec)) {
        setKnobStr(inst->paramSet, "Status", "error: CorridorKey refiner needs Source = Image sequence (clip mode only supports in-process ViTMatte) — switch Source or Refiner mode");
        gLog.line("clip render: CorridorKey refiner requested in clip mode (unsupported)");
        return kOfxStatFailed;
    }
    if (spec.promptType == "none" || spec.promptType == "autohint" || spec.promptType == "fg_hint") {
        setKnobStr(inst->paramSet, "Status", "error: Prompt 'None (CK green screen)' / 'Auto chroma hint' / 'Foreground hint' needs Source = Image sequence + Refiner mode = CorridorKey");
        return kOfxStatFailed;
    }
    if (!trimStr(spec.objectsSpec).empty()) {
        setKnobStr(inst->paramSet, "Status", "error: Objects (multi-object) needs Source = Image sequence (clip mode supports the single Prompt controls)");
        return kOfxStatFailed;
    }
    ImageRef src;
    if (fetchImage(effect, kOfxImageEffectSimpleSourceClipName, t, src) != kOfxStatOK) {
        setKnobStr(inst->paramSet, "Status", "Source clip mode: Source input is not connected (or not float RGBA)");
        return kOfxStatFailed;
    }
    const int sw = src.bounds[2] - src.bounds[0], sh = src.bounds[3] - src.bounds[1];
    if (sw <= 0 || sh <= 0) return kOfxStatFailed;
    const int frame = (int)std::llround(t);

    // top-down ImageF matching OIIO convention (Nuke/OFX rows are bottom-up)
    ImageF img;
    img.w = sw; img.h = sh;
    img.data_x = 0; img.data_y = 0; img.full_x = 0; img.full_y = 0; img.full_w = sw; img.full_h = sh;
    img.rgb.resize((size_t)sw * sh * 3);
    const bool toSrgb = (spec.inputColorspace == "linear");
    for (int row = 0; row < sh; ++row) {
        const float* s = src.row(src.bounds[3] - 1 - row);
        float* d = &img.rgb[(size_t)row * sw * 3];
        for (int x = 0; x < sw; ++x) {
            for (int c = 0; c < 3; ++c) {
                float v = s[(size_t)x * src.comps + c];
                if (toSrgb) v = linearToSrgb(v);
                d[x * 3 + c] = clamp01(v);
            }
        }
    }

    // optional mask clip at this frame (for Prompt = Mask clip)
    std::vector<float> maskClip;
    if (spec.promptType == "maskclip") {
        ImageRef mc;
        if (fetchImage(effect, "Mask", t, mc) != kOfxStatOK) {
            setKnobStr(inst->paramSet, "Status", "Prompt 'Mask clip': connect the Mask input (second input)");
            return kOfxStatFailed;
        }
        if (mc.bounds[0] != src.bounds[0] || mc.bounds[1] != src.bounds[1] || mc.bounds[2] != src.bounds[2] || mc.bounds[3] != src.bounds[3]) {
            setKnobStr(inst->paramSet, "Status", "Mask clip format must match Source (same bounds)");
            return kOfxStatFailed;
        }
        maskClip.resize((size_t)sw * sh);
        for (int row = 0; row < sh; ++row) {
            const float* m = mc.row(mc.bounds[3] - 1 - row);
            for (int x = 0; x < sw; ++x) {
                // Roto clips carry the matte in alpha; plain RGB/gray images (e.g. a matte EXR/PNG) carry it in RGB.
                const float* px = m + (size_t)x * mc.comps;
                float v = px[0];
                if (mc.comps >= 2) v = std::max(v, px[1]);
                if (mc.comps >= 3) v = std::max(v, px[2]);
                if (mc.comps >= 4) v = std::max(v, px[3]);
                maskClip[(size_t)row * sw + x] = (v > 0.5f) ? 1.0f : 0.0f;
            }
        }
    }

    const std::string key = clipParamKey(spec, sw, sh);
    const uint64_t fp = contentFp(img);
    std::vector<float> alpha;
    bool haveAlpha = false;

    {
        std::lock_guard<std::mutex> cg(computeMutex());
        std::lock_guard<std::mutex> lk(inst->mu);
        ClipState& cs = inst->clip;
        if (cs.key != key) {
            cs = ClipState{};
            cs.key = key; cs.w = sw; cs.h = sh;
            gLog.line("clip: new session key " + key.substr(0, 12) + " (" + std::to_string(sw) + "x" + std::to_string(sh) + ")");
        }
        auto it = cs.frames.find(frame);
        if (it != cs.frames.end() && it->second.fp == fp) {
            alpha = it->second.alpha;
            haveAlpha = true;
        } else {
            ModelSet& ms = modelSet();
            ms.configure(spec.modelsDir, spec.useCuda, spec.threads);
            if (spec.promptType != "text") ms.releaseText();   // VRAM hygiene (see engine runSequenceJob)
            auto say = [](const std::string& s) { gLog.line(s); };
            MaskF mask; mask.w = sw; mask.h = sh;
            std::string how = "prompted";
            if (spec.promptType == "maskclip") {
                mask.a = maskClip;
                how = "mask clip";
            } else if (!cs.hasAnchor) {
                mask = promptMask(ms, spec, img, spec.modelsDir, spec.useCuda, spec.threads, say);
                cs.hasAnchor = true; cs.anchorFrame = frame; cs.anchorImg = img; cs.anchorMask = mask;
                cs.seedValid = false; cs.stateFrame = frame; cs.stateDir = 0;
                how = "anchor (reference prompt)";
            } else if (!spec.track) {
                mask = promptMask(ms, spec, img, spec.modelsDir, spec.useCuda, spec.threads, say);
                how = "prompted (track off)";
            } else {
                auto& sam = ms.sam31(spec.modelsDir, spec.useCuda, spec.threads);
                const int af = cs.anchorFrame;
                if (cs.seedValid && cs.stateFrame == af && (frame == af + 1 || frame == af - 1)) {
                    float score = 0.0f; bool present = sam.step(img, mask, score);
                    cs.stateFrame = frame; cs.stateDir = frame > af ? 1 : -1;
                    char b[96]; std::snprintf(b, sizeof b, "clip: track f%d score=%.2f%s", frame, score, present ? "" : " (absent)");
                    gLog.line(b);
                    how = "tracked";
                } else if (cs.seedValid && cs.stateFrame != af && frame == cs.stateFrame + cs.stateDir) {
                    float score = 0.0f; bool present = sam.step(img, mask, score);
                    cs.stateFrame = frame;
                    char b[96]; std::snprintf(b, sizeof b, "clip: track f%d score=%.2f%s", frame, score, present ? "" : " (absent)");
                    gLog.line(b);
                    how = "tracked";
                } else if (frame == af + 1 || frame == af - 1) {
                    sam.seed(cs.anchorImg, cs.anchorMask.a);
                    float score = 0.0f; bool present = sam.step(img, mask, score);
                    cs.seedValid = true; cs.stateFrame = frame; cs.stateDir = frame > af ? 1 : -1;
                    char b[96]; std::snprintf(b, sizeof b, "clip: track f%d score=%.2f%s (re-seeded from anchor f%d)", frame, score, present ? "" : " (absent)", af);
                    gLog.line(b);
                    how = "tracked";
                } else {
                    mask = promptMask(ms, spec, img, spec.modelsDir, spec.useCuda, spec.threads, say);
                    cs.anchorFrame = frame; cs.anchorImg = img; cs.anchorMask = mask;
                    cs.seedValid = false; cs.stateFrame = frame; cs.stateDir = 0;
                    how = "re-prompted (not adjacent to tracked frame; new anchor)";
                    gLog.line("clip: frame " + std::to_string(frame) + " is not adjacent to the tracked frame — re-prompted and set as new anchor");
                }
            }
            // with tracking on, the text detector is only needed for the anchor / jump re-prompt — free it for the tracker
            if (spec.promptType == "text" && spec.track) ms.releaseText();
            alpha = refineAndPost(ms, spec, img, mask, spec.modelsDir, spec.useCuda, spec.threads);
            if (spec.temporalSmooth > 0.0f) {
                auto pit = cs.frames.find(frame - 1);
                if (pit != cs.frames.end() && pit->second.alpha.size() == alpha.size()) temporalBlend(alpha, pit->second.alpha, spec.temporalSmooth);
            }
            cs.frames[frame] = ClipFrame{fp, alpha};
            gLog.line("clip: frame " + std::to_string(frame) + " " + how);
            setKnobStr(inst->paramSet, "Status", "clip mode: frame " + std::to_string(frame) + " " + how + " · " + std::to_string(cs.frames.size()) + " frame(s) in session cache");
            setKnobDbl(inst->paramSet, "Progress", 1.0);
            haveAlpha = true;
        }
    }
    if (!haveAlpha) return kOfxStatOK;

    // fill dst (vertical flip: top-down alpha -> bottom-up OFX rows)
    // Output mode: Matte only -> RGB = A = matte; RGBA cutout -> RGB = source plate (pass-through), A = matte
    const bool cutout = (spec.outputMode == "cutout");
    const int dh = dst.bounds[3] - dst.bounds[1];
    for (int y = dst.bounds[1]; y < dst.bounds[3]; ++y) {
        float* d = dst.row(y);
        const int r = dh - 1 - (y - dst.bounds[1]);
        const bool srcRowOk = cutout && y >= src.bounds[1] && y < src.bounds[3];
        const float* srow = srcRowOk ? src.row(y) : nullptr;
        for (int x = dst.bounds[0]; x < dst.bounds[2]; ++x) {
            const int c = x - dst.bounds[0];
            float a = 0.0f;
            if (r >= 0 && r < sh && c >= 0 && c < sw && (size_t)alpha.size() == (size_t)sw * sh) a = alpha[(size_t)r * sw + c];
            a = clamp01(a);
            float* p = d + (size_t)c * dst.comps;
            float rgbv[3] = {a, a, a};
            if (srow && x >= src.bounds[0] && x < src.bounds[2]) {
                const float* sp = srow + (size_t)(x - src.bounds[0]) * src.comps;
                rgbv[0] = sp[0];
                rgbv[1] = sp[src.comps >= 2 ? 1 : 0];
                rgbv[2] = sp[src.comps >= 3 ? 2 : 0];
            }
            p[0] = rgbv[0];
            if (dst.comps >= 2) p[1] = rgbv[1];
            if (dst.comps >= 3) p[2] = rgbv[2];
            if (dst.comps >= 4) p[3] = a;
        }
    }
    return kOfxStatOK;
}

// ---------------------------------------------------------------- OFX actions
static OfxStatus render(OfxImageEffectHandle effect, OfxPropertySetHandle inArgs) {
    OfxTime t = 0;
    gProp->propGetDouble(inArgs, kOfxPropTime, 0, &t);
    auto inst = getInstance(effect);
    if (!inst) return kOfxStatFailed;
    ImageRef dst;
    if (fetchImage(effect, kOfxImageEffectOutputClipName, t, dst) != kOfxStatOK) return kOfxStatErrImageFormat;
    zeroImage(dst);
    try {
        JobSpec spec = readSpec(inst->paramSet);
        if (spec.mode == "clip") return renderClip(effect, inst, t, spec, dst);
        return renderSequence(inst, t, spec, dst);
    } catch (const std::exception& e) {
        gLog.line(std::string("render error: ") + e.what());
        setKnobStr(inst->paramSet, "Status", std::string("error: ") + e.what());
        return kOfxStatFailed;
    }
}

static OfxStatus getRoD(OfxImageEffectHandle effect, OfxPropertySetHandle inArgs, OfxPropertySetHandle outArgs) {
    OfxTime t = 0;
    gProp->propGetDouble(inArgs, kOfxPropTime, 0, &t);
    // 1) source clip connected -> use its RoD
    OfxImageClipHandle src = nullptr;
    if (gEffect->clipGetHandle(effect, kOfxImageEffectSimpleSourceClipName, &src, nullptr) == kOfxStatOK && src) {
        OfxRectD rod{0, 0, 0, 0};
        if (gEffect->clipGetRegionOfDefinition(src, t, &rod) == kOfxStatOK) {
            gProp->propSetDoubleN(outArgs, kOfxImageEffectPropRegionOfDefinition, 4, &rod.x1);
            return kOfxStatOK;
        }
    }
    // 2) sequence mode without a connected source: probe the sequence (first frame full window)
    auto inst = getInstance(effect);
    if (inst) {
        try {
            JobSpec spec = readSpec(inst->paramSet);
            if (spec.mode == "sequence" && !spec.sequence.empty()) {
                Sequence seq = resolveSequence(spec.sequence, spec.customRange ? spec.first : INT32_MIN, spec.customRange ? spec.last : INT32_MAX, std::max(1, spec.step));
                if (!seq.frames.empty()) {
                    ImageF info = readImageInfo(framePath(seq, seq.frames.front()));
                    double rod[4] = {(double)info.full_x, (double)info.full_y, (double)(info.full_x + info.full_w), (double)(info.full_y + info.full_h)};
                    gProp->propSetDoubleN(outArgs, kOfxImageEffectPropRegionOfDefinition, 4, rod);
                    return kOfxStatOK;
                }
            }
        } catch (...) {
        }
    }
    return kOfxStatReplyDefault;
}

static OfxStatus getClipPreferences(OfxImageEffectHandle, OfxPropertySetHandle outArgs) {
    gProp->propSetString(outArgs, kOfxImageEffectPropPreMultiplication, 0, kOfxImageUnPreMultiplied);
    gProp->propSetString(outArgs, "OfxImageClipPropComponents_Output", 0, kOfxImageComponentRGBA);
    gProp->propSetString(outArgs, "OfxImageClipPropDepth_Output", 0, kOfxBitDepthFloat);
    return kOfxStatOK;
}

static OfxStatus createInstance(OfxImageEffectHandle effect) {
    OfxParamSetHandle ps = nullptr;
    gEffect->getParamSet(effect, &ps);
    auto inst = std::make_shared<Instance>();
    inst->effect = effect;
    inst->paramSet = ps;
    {
        std::lock_guard<std::mutex> lk(gInstMu);
        gInstances[effect] = inst;
    }
    gLog.line("[ofx] createInstance");
    setKnobStr(ps, "Status", "idle — sequence mode: press Bake (or render with Auto bake on); clip mode: render through the node");
    setKnobDbl(ps, "Progress", 0.0);
    setKnobStr(ps, "Log file", gLog.path());
    setKnobStr(ps, "Worker", CkWorker::get().statusText());
    gLog.line("[ofx] createInstance");
    return kOfxStatOK;
}

static OfxStatus destroyInstance(OfxImageEffectHandle effect) {
    std::shared_ptr<Instance> inst;
    {
        std::lock_guard<std::mutex> lk(gInstMu);
        auto it = gInstances.find(effect);
        if (it != gInstances.end()) { inst = it->second; gInstances.erase(it); }
    }
    if (inst) {
        std::shared_ptr<BakeJob> job;
        {
            std::lock_guard<std::mutex> lk(inst->mu);
            inst->dead = true;
            job = inst->bake;
        }
        if (job) {
            {
                std::lock_guard<std::mutex> lk(job->mu);
                job->paramSet = nullptr;
                job->cancel = true;
            }
            if (job->th.joinable()) {
                if (job->th.get_id() == std::this_thread::get_id()) job->th.detach();
                else job->th.join();
            }
            inst->bake.reset();
        }
        inst->clip = ClipState{};
        gLog.line("[ofx] destroyInstance");
    }
    return kOfxStatOK;
}

static OfxStatus instanceChanged(OfxImageEffectHandle effect, OfxPropertySetHandle inArgs) {
    char* name = nullptr; char* change = nullptr;
    gProp->propGetString(inArgs, kOfxPropName, 0, &name);
    gProp->propGetString(inArgs, kOfxPropChangeReason, 0, &change);
    std::string pname = name ? name : "", chg = change ? change : "";
    auto inst = getInstance(effect);
    if (!inst) return kOfxStatOK;
    if (chg == kOfxChangePluginEdited) return kOfxStatOK;

    if (pname == "Bake") { onBakePressed(inst); return kOfxStatOK; }
    if (pname == "Cancel bake") { cancelBakeAsync(*inst); gLog.line("cancel requested"); return kOfxStatOK; }
    if (pname == "Release models") {
        modelSet().releaseAll();
        if (CkWorker::get().isLoaded()) CkWorker::get().unload([](const std::string& l) { gLog.line("CorridorKey: " + l); });
        setKnobStr(inst->paramSet, "Worker", CkWorker::get().statusText());
        setKnobStr(inst->paramSet, "Status", "models released - they reload on the next job");
        gLog.line("release models requested");
        return kOfxStatOK;
    }
    if (pname == "Clear cache") { onClearCache(inst); return kOfxStatOK; }
    if (pname == "Unload CorridorKey") { onUnloadCk(inst); return kOfxStatOK; }
    if (pname == "Refresh diagnostics") { refreshDiagnostics(inst->paramSet); return kOfxStatOK; }
    if (pname == "Open logs") { openFolder(resolvePaths().cacheRoot + "/logs"); return kOfxStatOK; }
    if (pname == "Open cache") { openFolder(readSpec(inst->paramSet).cacheRoot + "/jobs"); return kOfxStatOK; }
    // our own status/diagnostic knobs never invalidate
    if (pname == "Status" || pname == "Progress" || pname == "Worker" || pname == "Version" || pname == "Models" || pname == "ORT / CUDA" ||
        pname == "OIIO formats" || pname == "CK backend status" || pname == "Log file" || pname == "OCIO")
        return kOfxStatOK;

    // a real parameter changed: stop any running bake (it will restart with the new hash on the next render / Bake)
    cancelBakeAsync(*inst);
    return kOfxStatOK;
}

// ---------------------------------------------------------------- parameter description
enum class PT { Int, Double, Bool, Choice, Str, Push };
struct PD {
    const char* name;
    PT type;
    const char* page;
    const char* hint;
    int idef = 0;
    double ddef = 0.0;
    const char* sdef = "";
    bool hasRange = false;
    double dmin = 0.0, dmax = 0.0;
    std::vector<const char*> choices;
    int strMode = 0;   // 0 single line, 1 multi-line, 2 file path, 3 dir path
};

static const char* kPageInput = "Input";
static const char* kPagePrompts = "Prompts";
static const char* kPageRefiner = "Refiner";
static const char* kPageCK = "CorridorKey";
static const char* kPagePost = "Post";
static const char* kPageOutput = "Output";
static const char* kPageCache = "Cache / Bake";
static const char* kPageDiag = "Diagnostics";

static const std::vector<PD>& paramTable() {
    static const std::vector<PD> t = {
        // ---- Input
        {"Source", PT::Choice, kPageInput, "Where frames come from: 'Image sequence' reads the Sequence folder/pattern directly (batch/Bake); 'Source clip' takes the host frame on the Source input (per-frame ViTMatte only).", 0, 0, "", false, 0, 0, {"Image sequence", "Source clip"}},
        {"Sequence", PT::Str, kPageInput, "Sequence folder (auto-detects numbered frames) or frame pattern with #### / %04d (pattern needs Range=Custom + First/Last). Used when Source = Image sequence.", 0, 0, ""},
        {"Range", PT::Choice, kPageInput, "From Input = all frames found in the folder; Custom = First..Last step Step.", 0, 0, "", false, 0, 0, {"From Input", "Custom"}},
        {"First", PT::Int, kPageInput, "First frame (Custom range, or needed for an explicit #### / %04d pattern).", 0},
        {"Last", PT::Int, kPageInput, "Last frame (Custom range, or needed for an explicit #### / %04d pattern).", 0},
        {"Step", PT::Int, kPageInput, "Frame step for Custom range (default 1).", 1},
        {"Layer", PT::Str, kPageInput, "EXR layer for RGB (e.g. 'beauty'); empty = auto-detect R/G/B.", 0, 0, ""},
        {"Input colour space", PT::Choice, kPageInput, "Sequence mode: Auto = EXR scene-linear -> sRGB, integer formats used as-is. Clip mode: Auto/sRGB = use pixels as they are (display-referred); Linear = apply linear -> sRGB before the AI.", 0, 0, "", false, 0, 0, {"Auto", "sRGB", "Linear"}},
        {"OCIO config", PT::Str, kPageInput, "OCIO config file (empty = <program>/config/ocio/studio-config-v4.0.0_aces-v2.0_ocio-v2.5.ocio when present, else $OCIO). Used by 'Input OCIO space' for sequence-mode file reads.", 0, 0, "", false, 0, 0, {}, 2},
        {"Input OCIO space", PT::Str, kPageInput, "Optional OCIO colour space name of the source files (e.g. ACEScct, ACEScg, ARRI LogC4; see Diagnostics > OCIO for the list). When set it overrides 'Input colour space': stored values are converted through OCIO to scene-linear, then to display sRGB for the AI models and kept linear for CorridorKey. Sequence-mode file reads only.", 0, 0, ""},
        {"Device", PT::Choice, kPageInput, "Inference device for in-process ONNX Runtime models (CUDA falls back to CPU if the EP cannot be created).", 0, 0, "", false, 0, 0, {"CUDA (GPU)", "CPU"}},
        {"Threads", PT::Int, kPageInput, "ONNX Runtime intra-op CPU threads per session (also used by ORT CPU EP fallback).", 8, 0, "", true, 1, 64},

        // ---- Prompts
        {"Prompt", PT::Choice, kPagePrompts, "Prompt kind for the object: Text (SAM 3 text detector on the reference frame), Box (normalized x1 y1 x2 y2), Points ('x,y,+; x,y,-' normalized, top-left origin), Mask file (image at reference-frame size), Mask clip (second input, clip mode only), None (CK green screen: no SAM hint at all - requires Source = Image sequence and Refiner mode = CorridorKey), Auto chroma hint (CK: automated rough foreground hint computed per frame from the detected screen colour; requires Source = Image sequence and Refiner mode = CorridorKey), Foreground hint (CK: per-frame rough FULL-FOREGROUND keying hint; main screen backdrop removed, screen-colour reflections on foreground objects stay foreground; requires Source = Image sequence and Refiner mode = CorridorKey).", 0, 0, "", false, 0, 0, {"Text", "Box", "Points", "Mask file", "Mask clip", "None (CK green screen)", "Auto chroma hint (CK)", "Foreground hint (CK)"}},
        {"Text prompt", PT::Str, kPagePrompts, "Object description for the SAM 3 text detector, e.g. 'person' or 'red car'.", 0, 0, ""},
        {"Text index", PT::Int, kPagePrompts, "Which detection to use when several pass the threshold (0 = highest score).", 0, 0, "", true, 0, 15},
        {"Text score threshold", PT::Double, kPagePrompts, "SAM 3 detection score threshold.", 0, 0.5, "", true, 0.0, 1.0},
        {"Box x1", PT::Double, kPagePrompts, "Box prompt left edge, normalized 0..1 of the frame width (top-left origin).", 0, 0.0, "", true, 0.0, 1.0},
        {"Box y1", PT::Double, kPagePrompts, "Box prompt top edge, normalized 0..1 of the frame height (top-left origin).", 0, 0.0, "", true, 0.0, 1.0},
        {"Box x2", PT::Double, kPagePrompts, "Box prompt right edge, normalized 0..1.", 0, 0.0, "", true, 0.0, 1.0},
        {"Box y2", PT::Double, kPagePrompts, "Box prompt bottom edge, normalized 0..1.", 0, 0.0, "", true, 0.0, 1.0},
        {"Points", PT::Str, kPagePrompts, "Point prompts: 'x,y,+; x,y,-' with normalized coordinates (top-left origin), + = include, - = exclude.", 0, 0, ""},
        {"Mask file", PT::Str, kPagePrompts, "Mask image (EXR/PNG/TIFF...) at the reference frame size; values > 0.5 = subject.", 0, 0, "", false, 0, 0, {}, 2},
        {"Reference frame", PT::Int, kPagePrompts, "Frame where the prompt is evaluated and tracking starts (0 = first frame in range).", 0},
        {"Track", PT::Bool, kPagePrompts, "On: SAM 3.1 mask-seeded tracker propagates the reference mask forward and backward (sequence + clip mode). Off: run the prompt independently on every frame.", 1},
        {"Objects", PT::Str, kPagePrompts, "Optional multi-object list (up to 16 lines; sequence mode only) — when non-empty it overrides the single Prompt controls and the tracked masks are unioned into one matte. One object per line:  text: <words> | thr=0.5 | idx=0   ·   box: x1,y1,x2,y2   ·   points: x,y,+; x,y,-   ·   mask: <file.exr>   (normalized coordinates, top-left origin; '#' starts a comment; thr=/idx= apply to text lines). With Keep intermediates the per-object masks stay in the job's masks/ folder.", 0, 0, "", false, 0, 0, {}, 1},

        // ---- Refiner
        {"Refiner mode", PT::Choice, kPageRefiner, "Matte refiner. ViTMatte = in-process ONNX trimap refiner (crop + tiling + hair pass; only mode available in Source clip mode). None = use the SAM mask directly. CorridorKey = CorridorKey 2.0 temporal refiner via external worker (sequence mode; SAM mask hint or Prompt None for green screen). ViTMatte -> CorridorKey = ViTMatte-refined hint frames for CorridorKey.", 0, 0, "", false, 0, 0, {"ViTMatte", "None (SAM mask)", "CorridorKey", "ViTMatte → CorridorKey"}},
        {"ViTMatte model", PT::Choice, kPageRefiner, "ViTMatte-S (fast, default) or ViTMatte-B (higher capacity).", 0, 0, "", false, 0, 0, {"Small", "Base"}},
        {"Trimap erode", PT::Double, kPageRefiner, "Sure-foreground erosion in pixels (capped at half the local object thickness).", 15, 15.0, "", true, 0.0, 200.0},
        {"Trimap dilate", PT::Double, kPageRefiner, "Sure-background dilation in pixels: width of the unknown band outside the mask.", 40, 40.0, "", true, 0.0, 200.0},
        {"ViTMatte pad", PT::Double, kPageRefiner, "Context padding around the mask bounding box (fraction of the box size).", 10, 0.10, "", true, 0.0, 1.0},
        {"Hair pass", PT::Bool, kPageRefiner, "Two-scale consensus pass (full-size + 2x context) that keeps fine hair/fur only where both passes agree.", 1},
        {"BiRefNet guide", PT::Bool, kPageRefiner, "Optional BiRefNet HR-matting guide: adjusts the trimap confidence per frame (slower, +~3.7 s/frame at 2K).", 0},

        // ---- CorridorKey 2.0 (external worker; sequence mode only)
        {"Hint quality", PT::Double, kPageCK, "CorridorKey hint trust (0..1). 0.75 default for SAM masks; try 0.9 for clean ViTMatte hint frames (ViTMatte -> CorridorKey).", 0, 0.75, "", true, 0.0, 1.0},
        {"Carry hint", PT::Bool, kPageCK, "Carry the previous frame's resolved mask as a soft hint into the next frame (CorridorKey carry_hint).", 1},
        {"Window", PT::Choice, kPageCK, "CorridorKey Hann window: Auto lets CorridorKey pick chunk/stride/low-VRAM from free GPU memory; 8/24/48/80 fix the chunk size (stride = chunk/2).", 0, 0, "", false, 0, 0, {"Auto", "8", "24", "48", "80"}},
        {"Low VRAM", PT::Choice, kPageCK, "CorridorKey low-VRAM profile: Auto (chosen with the Hann window when Window = Auto), On, or Off.", 0, 0, "", false, 0, 0, {"Auto", "On", "Off"}},
        {"Internal resolution", PT::Double, kPageCK, "CorridorKey internal model resolution scale (1.0 = full; lower = faster, less detail).", 10, 1.0, "", true, 0.25, 1.0},
        {"Despill", PT::Double, kPageCK, "CorridorKey despill strength for the RGBA cutout foreground (0..1, used when Output mode = RGBA cutout; CK 'cutout' output = despilled linear foreground + alpha).", 0, 0.5, "", true, 0.0, 1.0},
        {"Backend folder", PT::Str, kPageCK, "CorridorKey 2.0 backend folder (empty = rotoist_config.json corridorkey_backend). Must contain corridorkey/runtime.py + weights; used read-only.", 0, 0, "", false, 0, 0, {}, 3},
        {"Unload CorridorKey", PT::Push, kPageCK, "Shut down the CorridorKey worker process (frees its VRAM; the model reloads on the next CorridorKey job)."},
        {"Worker", PT::Str, kPageCK, "CorridorKey worker state (updated by the node).", 0, 0, "CorridorKey worker: not loaded", false, 0, 0, {}, 1},

        // ---- Post
        {"Feather", PT::Double, kPagePost, "Matte feather radius in pixels (0 = off).", 0, 0.0, "", true, 0.0, 200.0},
        {"Grow / shrink", PT::Double, kPagePost, "Offset the matte edge by pixels (positive = grow, negative = shrink).", 0, 0.0, "", true, -100.0, 100.0},
        {"Black", PT::Double, kPagePost, "Input levels: black point.", 0, 0.0, "", true, 0.0, 1.0},
        {"White", PT::Double, kPagePost, "Input levels: white point.", 0, 1.0, "", true, 0.0, 1.0},
        {"Gamma", PT::Double, kPagePost, "Input levels: gamma (1 = neutral).", 0, 1.0, "", true, 0.1, 4.0},
        {"Binarize", PT::Bool, kPagePost, "Threshold the matte to 0/1.", 0},
        {"Binarize threshold", PT::Double, kPagePost, "Threshold used when Binarize is on.", 0, 0.5, "", true, 0.0, 1.0},
        {"Guided filter radius", PT::Int, kPagePost, "Edge-aware guided filter radius in pixels using the source luma as guide (0 = off). Snaps the matte edge to image edges; runs first in the post chain.", 0, 0, "", true, 0, 200},
        {"Guided filter eps", PT::Double, kPagePost, "Guided filter regularisation (default 0.01; smaller = follows image edges more strongly).", 0, 0.01, "", true, 0.0, 1.0},
        {"Remove sprinkles", PT::Int, kPagePost, "Remove isolated foreground specks smaller than this area in pixels (connected components; 0 = off). Kept components are not altered.", 0, 0, "", true, 0, 100000},
        {"Fill holes", PT::Int, kPagePost, "Fill background holes (not touching the border) smaller than this area in pixels (0 = off).", 0, 0, "", true, 0, 100000},
        {"Temporal smooth", PT::Double, kPagePost, "Edge-band temporal smoothing with the previous frame (0..1 blend strength; only soft-edge band pixels 0.02..0.98 are blended). Sequence order, or frame-1 cache in clip mode.", 0, 0.0, "", true, 0.0, 1.0},

        // ---- Output
        {"Output mode", PT::Choice, kPageOutput, "Matte only = single-channel matte (EXR A default). RGBA cutout = RGB plate (or CorridorKey's despilled linear foreground when refiner = CorridorKey / ViTMatte -> CorridorKey, using the Despill knob) + matte in alpha; exported formats .exr/.png/.tif/.tga/.webp. Clip mode: RGB = source pixels, A = matte.", 0, 0, "", false, 0, 0, {"Matte only", "RGBA cutout"}},
        {"Output pattern", PT::Str, kPageOutput, "Output sequence: folder or pattern with #### / %04d (extension picks the OIIO format, e.g. .exr .png .dpx .tif). Empty = <sequence folder>/rotoist_matte/<prefix>_matte.####.exr", 0, 0, ""},
        {"Bit depth", PT::Choice, kPageOutput, "Output bit depth. Auto follows the format default (EXR half, TIFF/PNG/JP2 16-bit, DPX 10-bit, 8-bit formats).", 0, 0, "", false, 0, 0, {"Auto", "8-bit", "10-bit", "12-bit", "16-bit", "32-bit float"}},
        {"EXR compression", PT::Choice, kPageOutput, "EXR compression for the exported matte (and .exr output).", 0, 0, "", false, 0, 0, {"ZIP", "PIZ", "DWA", "ZIPS", "RLE", "None"}},
        {"Matte channel (EXR)", PT::Choice, kPageOutput, "Channel layout of exported EXR mattes: single channel A (default), single channel Y, or RGB replicated.", 0, 0, "", false, 0, 0, {"A", "Y", "RGB"}},
        {"Frame offset", PT::Int, kPageOutput, "Added to the source frame number when naming output files.", 0},
        {"Overwrite", PT::Bool, kPageOutput, "Overwrite already exported matte frames (off = keep existing files).", 1},

        // ---- Cache / Bake
        {"Cache folder", PT::Str, kPageCache, "Cache root (default from rotoist_config.json: <program>/cache/Rotoist). Jobs live in <cache>/jobs/<hash16>/.", 0, 0, "", false, 0, 0, {}, 3},
        {"Models folder", PT::Str, kPageCache, "Models root (default from rotoist_config.json: <program>/models).", 0, 0, "", false, 0, 0, {}, 3},
        {"Auto bake", PT::Bool, kPageCache, "Sequence mode: rendering a frame that is not cached starts the bake in the background and waits for that frame. Off = render only returns already baked frames.", 1},
        {"Bake", PT::Push, kPageCache, "Start the background bake for the current settings (masks -> per-frame alpha cache -> export matte sequence)."},
        {"Cancel bake", PT::Push, kPageCache, "Cancel the running bake (the worker thread stops at the next frame boundary)."},
        {"Release models", PT::Push, kPageCache, "Release in-process ONNX Runtime model sessions and unload the idle CorridorKey worker (frees VRAM; models reload on the next job)."},
        {"Clear cache", PT::Push, kPageCache, "Delete all cached Rotoist jobs under <cache>/jobs (test data elsewhere is untouched)."},
        {"Keep intermediates", PT::Bool, kPageCache, "Keep the per-frame SAM masks (cache <job>/masks) after a successful bake. Off = masks are deleted once alpha + export are complete.", 0},
        {"Status", PT::Str, kPageCache, "Bake / render status (updated by the node).", 0, 0, "idle", false, 0, 0, {}, 1},
        {"Progress", PT::Double, kPageCache, "Bake progress 0..1.", 0, 0.0, "", true, 0.0, 1.0},

        // ---- Diagnostics
        {"Version", PT::Str, kPageDiag, "Plugin version.", 0, 0, "Rotoist 1.2.0  ·  com.vfxtoolset.rotoist", false, 0, 0, {}, 1},
        {"Models", PT::Str, kPageDiag, "Model set availability (Models folder).", 0, 0, "", false, 0, 0, {}, 1},
        {"ORT / CUDA", PT::Str, kPageDiag, "ONNX Runtime version + execution providers in this process.", 0, 0, "press 'Refresh diagnostics' to probe ONNX Runtime", false, 0, 0, {}, 1},
        {"OIIO formats", PT::Str, kPageDiag, "OpenImageIO read / write format lists of the loaded OIIO build.", 0, 0, "", false, 0, 0, {}, 1},
        {"CK backend status", PT::Str, kPageDiag, "CorridorKey 2.0 backend / conda env / worker script detection + worker process state.", 0, 0, "", false, 0, 0, {}, 1},
        {"OCIO", PT::Str, kPageDiag, "OCIO config in use, its scene_linear role and the available color space names (for 'Input OCIO space').", 0, 0, "", false, 0, 0, {}, 1},
        {"Log file", PT::Str, kPageDiag, "Current session log file.", 0, 0, "", false, 0, 0, {}, 1},
        {"Refresh diagnostics", PT::Push, kPageDiag, "Probe ONNX Runtime providers and refresh the Diagnostics fields."},
        {"Open logs", PT::Push, kPageDiag, "Open the Rotoist log folder in Explorer."},
        {"Open cache", PT::Push, kPageDiag, "Open the Rotoist job cache folder in Explorer."},
    };
    return t;
}

static OfxStatus describe(OfxImageEffectHandle effect) {
    OfxPropertySetHandle p = nullptr;
    gEffect->getPropertySet(effect, &p);
    gProp->propSetString(p, kOfxPropName, 0, ROTOIST_PLUGIN_NAME);
    gProp->propSetString(p, kOfxPropLabel, 0, ROTOIST_PLUGIN_LABEL);
    gProp->propSetString(p, kOfxImageEffectPluginPropGrouping, 0, "Rotoist");
    gProp->propSetString(p, kOfxPropPluginDescription, 0,
                         "Rotoist — prompt-driven matte extraction: text / box / point / mask prompts -> SAM 3.1 detect + track -> ViTMatte refine (+ hair pass, BiRefNet guide) -> post -> cached matte sequence or clip-mode matte.");
    gProp->propSetString(p, kOfxImageEffectPropSupportedContexts, 0, kOfxImageEffectContextFilter);
    gProp->propSetString(p, kOfxImageEffectPropSupportedPixelDepths, 0, kOfxBitDepthFloat);
    gProp->propSetInt(p, kOfxImageEffectPluginPropSingleInstance, 0, 0);
    gProp->propSetString(p, kOfxImageEffectPluginRenderThreadSafety, 0, kOfxImageEffectRenderInstanceSafe);
    gProp->propSetInt(p, kOfxImageEffectPluginPropHostFrameThreading, 0, 0);
    gProp->propSetInt(p, kOfxImageEffectPropSupportsMultiResolution, 0, 0);
    gProp->propSetInt(p, kOfxImageEffectPropSupportsTiles, 0, 0);
    gProp->propSetInt(p, kOfxImageEffectPropSupportsMultipleClipDepths, 0, 0);
    gProp->propSetInt(p, kOfxImageEffectPropSupportsMultipleClipPARs, 0, 0);
    gProp->propSetInt(p, kOfxImageEffectPropTemporalClipAccess, 0, 0);
    gProp->propSetString(p, kOfxPropVersionLabel, 0, kRotoistVersion);
    gProp->propSetString(p, kOfxPropVersion, 0, kRotoistVersion);
    return kOfxStatOK;
}

static void defineParam(OfxParamSetHandle ps, const PD& d, std::map<std::string, std::vector<std::string>>& pageChildren) {
    const char* typeStr = kOfxParamTypeString;
    switch (d.type) {
        case PT::Int: typeStr = kOfxParamTypeInteger; break;
        case PT::Double: typeStr = kOfxParamTypeDouble; break;
        case PT::Bool: typeStr = kOfxParamTypeBoolean; break;
        case PT::Choice: typeStr = kOfxParamTypeChoice; break;
        case PT::Str: typeStr = kOfxParamTypeString; break;
        case PT::Push: typeStr = kOfxParamTypePushButton; break;
    }
    OfxPropertySetHandle props = nullptr;
    if (gParam->paramDefine(ps, typeStr, d.name, &props) != kOfxStatOK || !props) {
        gLog.line(std::string("paramDefine failed: ") + d.name);
        return;
    }
    gProp->propSetString(props, kOfxParamPropHint, 0, d.hint ? d.hint : "");
    if (d.type != PT::Push) gProp->propSetInt(props, kOfxParamPropAnimates, 0, 0);
    switch (d.type) {
        case PT::Int:
            gProp->propSetInt(props, kOfxParamPropDefault, 0, d.idef);
            if (d.hasRange) { gProp->propSetInt(props, kOfxParamPropDisplayMin, 0, (int)d.dmin); gProp->propSetInt(props, kOfxParamPropDisplayMax, 0, (int)d.dmax); }
            break;
        case PT::Double:
            gProp->propSetDouble(props, kOfxParamPropDefault, 0, d.ddef);
            if (d.hasRange) { gProp->propSetDouble(props, kOfxParamPropDisplayMin, 0, d.dmin); gProp->propSetDouble(props, kOfxParamPropDisplayMax, 0, d.dmax); }
            break;
        case PT::Bool:
            gProp->propSetInt(props, kOfxParamPropDefault, 0, d.idef);
            break;
        case PT::Choice:
            gProp->propSetInt(props, kOfxParamPropDefault, 0, d.idef);
            for (size_t i = 0; i < d.choices.size(); ++i) gProp->propSetString(props, kOfxParamPropChoiceOption, (int)i, d.choices[i]);
            break;
        case PT::Str: {
            gProp->propSetString(props, kOfxParamPropDefault, 0, d.sdef ? d.sdef : "");
            static const char* modes[] = {kOfxParamStringIsSingleLine, kOfxParamStringIsMultiLine, kOfxParamStringIsFilePath, kOfxParamStringIsDirectoryPath};
            gProp->propSetString(props, kOfxParamPropStringMode, 0, modes[std::clamp(d.strMode, 0, 3)]);
            break;
        }
        case PT::Push:
            break;
    }
    if (d.page) pageChildren[d.page].push_back(d.name);
}

static void setDiagDefaults(OfxParamSetHandle ps) {
    AppPaths paths = resolvePaths();
    setKnobStr(ps, "Version", std::string("Rotoist ") + kRotoistVersion + "  ·  " + ROTOIST_PLUGIN_ID);
    std::string models = paths.modelsDir;
    setKnobStr(ps, "Models", modelsSummary(models));
    setKnobStr(ps, "OIIO formats", oiioFormatsSummary());
    setKnobStr(ps, "Log file", gLog.path());
    setKnobStr(ps, "CK backend status", ckBackendSummary());
    setKnobStr(ps, "Worker", CkWorker::get().statusText());
    setKnobStr(ps, "OCIO", ocioSummary(paths.ocioConfigDefault));
}

static OfxStatus describeInContext(OfxImageEffectHandle effect) {
    gLog.line("describeInContext: start");
    // clips
    OfxPropertySetHandle clip = nullptr;
    gEffect->clipDefine(effect, kOfxImageEffectSimpleSourceClipName, &clip);
    gProp->propSetString(clip, kOfxImageEffectPropSupportedComponents, 0, kOfxImageComponentRGBA);
    gProp->propSetInt(clip, kOfxImageEffectPropSupportsTiles, 0, 0);
    gProp->propSetInt(clip, kOfxImageEffectPropTemporalClipAccess, 0, 0);

    gEffect->clipDefine(effect, "Mask", &clip);
    gProp->propSetString(clip, kOfxImageEffectPropSupportedComponents, 0, kOfxImageComponentRGBA);
    gProp->propSetInt(clip, kOfxImageEffectPropSupportsTiles, 0, 0);
    gProp->propSetInt(clip, kOfxImageEffectPropTemporalClipAccess, 0, 0);
    gProp->propSetInt(clip, kOfxImageClipPropOptional, 0, 1);
    gProp->propSetInt(clip, kOfxImageClipPropIsMask, 0, 1);

    gEffect->clipDefine(effect, kOfxImageEffectOutputClipName, &clip);
    gProp->propSetString(clip, kOfxImageEffectPropSupportedComponents, 0, kOfxImageComponentRGBA);
    gProp->propSetInt(clip, kOfxImageEffectPropSupportsTiles, 0, 0);

    OfxParamSetHandle ps = nullptr;
    if (gEffect->getParamSet(effect, &ps) != kOfxStatOK) return kOfxStatFailed;

    // pages first (in tab order)
    const char* pages[] = {kPageInput, kPagePrompts, kPageRefiner, kPageCK, kPagePost, kPageOutput, kPageCache, kPageDiag};
    for (const char* pg : pages) {
        OfxPropertySetHandle pp = nullptr;
        if (gParam->paramDefine(ps, kOfxParamTypePage, pg, &pp) != kOfxStatOK || !pp) { gLog.line(std::string("page define failed: ") + pg); continue; }
        gProp->propSetString(pp, kOfxParamPropHint, 0, pg);
    }
    std::map<std::string, std::vector<std::string>> pageChildren;
    for (const PD& d : paramTable()) defineParam(ps, d, pageChildren);

    // page children lists
    for (const char* pg : pages) {
        OfxParamHandle ph = getParam(ps, pg);
        if (!ph) continue;
        OfxPropertySetHandle pp = nullptr;
        if (gParam->paramGetPropertySet(ph, &pp) != kOfxStatOK || !pp) continue;
        auto& kids = pageChildren[pg];
        for (size_t i = 0; i < kids.size(); ++i) gProp->propSetString(pp, kOfxParamPropPageChild, (int)i, kids[i].c_str());
    }
    setDiagDefaults(ps);
    gLog.line("describeInContext: params defined ok");
    return kOfxStatOK;
}

static OfxStatus onLoad() {
    if (!gHost) return kOfxStatErrMissingHostFeature;
    gProp = (OfxPropertySuiteV1*)gHost->fetchSuite(gHost->host, kOfxPropertySuite, 1);
    gEffect = (OfxImageEffectSuiteV1*)gHost->fetchSuite(gHost->host, kOfxImageEffectSuite, 1);
    gParam = (OfxParameterSuiteV1*)gHost->fetchSuite(gHost->host, kOfxParameterSuite, 1);
    if (!gProp || !gEffect || !gParam) return kOfxStatErrMissingHostFeature;
    preloadBundle();
    gLog.line(std::string("[ofx] onLoad Rotoist ") + kRotoistVersion + " ok");
    return kOfxStatOK;
}

static OfxStatus onUnload() {
    gLog.line("[ofx] onUnload");
    try { CkWorker::get().unload(nullptr); } catch (...) {}
    return kOfxStatOK;
}

static OfxStatus mainEntry(const char* action, const void* handle, OfxPropertySetHandle inArgs, OfxPropertySetHandle outArgs) {
    OfxImageEffectHandle effect = (OfxImageEffectHandle)handle;
    try {
        if (!std::strcmp(action, kOfxActionLoad)) return onLoad();
        if (!std::strcmp(action, kOfxActionUnload)) return onUnload();
        if (!std::strcmp(action, kOfxActionDescribe)) return describe(effect);
        if (!std::strcmp(action, kOfxImageEffectActionDescribeInContext)) return describeInContext(effect);
        if (!std::strcmp(action, kOfxActionCreateInstance)) return createInstance(effect);
        if (!std::strcmp(action, kOfxActionDestroyInstance)) return destroyInstance(effect);
        if (!std::strcmp(action, kOfxImageEffectActionRender)) return render(effect, inArgs);
        if (!std::strcmp(action, kOfxImageEffectActionGetRegionOfDefinition)) return getRoD(effect, inArgs, outArgs);
        if (!std::strcmp(action, kOfxImageEffectActionGetClipPreferences)) return getClipPreferences(effect, outArgs);
        if (!std::strcmp(action, kOfxActionInstanceChanged)) return instanceChanged(effect, inArgs);
        if (!std::strcmp(action, kOfxActionBeginInstanceChanged) || !std::strcmp(action, kOfxActionEndInstanceChanged)) return kOfxStatOK;
    } catch (const std::exception& e) {
        gLog.line(std::string("[ofx] action ") + action + " threw: " + e.what());
        return kOfxStatFailed;
    } catch (...) {
        return kOfxStatFailed;
    }
    return kOfxStatReplyDefault;
}

static void setHost(OfxHost* host) { gHost = host; }

static OfxPlugin gPlugin = {
    kOfxImageEffectPluginApi, 1, ROTOIST_PLUGIN_ID,
    0, 1, setHost, mainEntry
};

OfxExport int OfxGetNumberOfPlugins(void) { return 1; }
OfxExport OfxPlugin* OfxGetPlugin(int nth) { return nth == 0 ? &gPlugin : nullptr; }
