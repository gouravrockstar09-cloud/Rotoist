// Rotoist — M0 probe OFX plugin (development only, NOT shipped).
//
// Purpose: prove inside Nuke 17.1 that
//   1. an OFX bundle loaded from OFX_PLUGIN_PATH shows up and renders,
//   2. ONNX Runtime 1.32 (CUDA 12 build) creates a CUDA session in-process,
//   3. a SAM 3.1 ONNX graph (promc encoder-fp16-1008) runs and returns tensors.
// It passes the source image through unchanged and writes a log file.
//
// Log path : env ROTOIST_M0_LOG  or cache/Rotoist/logs/m0_proof_a.log
// Model    : env ROTOIST_M0_MODEL or models/sam31/onnx/encoder-fp16-1008.onnx
//
// OFX boilerplate follows the pattern of AIMATTE (MIT, (c) 2026 PRUDHVIV) — see THIRD_PARTY_NOTICES.

#include "ofxImageEffect.h"
#ifndef ROTOIST_NO_ORT
#include <onnxruntime_cxx_api.h>
#endif

#include <chrono>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <mutex>
#include <string>
#include <vector>
#ifdef _WIN32
#include <windows.h>
#endif

#define ROTOIST_PROBE_ID "com.vfxtoolset.rotoist.probe"
#define ROTOIST_PROBE_NAME "RotoistProbe"
#define ROTOIST_PROBE_LABEL "Rotoist Probe"

static OfxHost* gHost = nullptr;
static OfxPropertySuiteV1* gProp = nullptr;
static OfxImageEffectSuiteV1* gEffect = nullptr;
static OfxParameterSuiteV1* gParam = nullptr;

struct ProbeLog {
    std::ofstream f;
    std::mutex mu;
    void line(const std::string& s) {
        std::lock_guard<std::mutex> lk(mu);
        if (!f.is_open()) {
            const char* env = std::getenv("ROTOIST_M0_LOG");
            const char* path = (env && *env) ? env : "cache/Rotoist/logs/m0_proof_a.log";
            f.open(path, std::ios::out | std::ios::app);
        }
        if (f.is_open()) { f << s << "\n"; f.flush(); }
    }
};
static ProbeLog gLog;

static std::string envOr(const char* name, const char* def) {
    const char* v = std::getenv(name);
    return (v && *v) ? std::string(v) : std::string(def);
}

static std::string fmtMs(double ms) {
    char b[64]; std::snprintf(b, sizeof(b), "%.1f ms", ms); return b;
}

// ---------------------------------------------------------------- ORT probe (runs once)
#ifdef ROTOIST_NO_ORT
static void runOrtProbe() { gLog.line("[ort] skipped (ROTOIST_NO_ORT build)"); }
#else
// Nuke 17.1 already has an older onnxruntime.dll loaded, so our ORT core is rotoist_ort.dll
// (delay-loaded). Load it explicitly from our own bundle directory before the first ORT call.
static void preloadOrtCore() {
    static std::once_flag once;
    std::call_once(once, []() {
#ifdef _WIN32
        HMODULE self = nullptr;
        if (GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                               reinterpret_cast<LPCWSTR>(&preloadOrtCore), &self)) {
            wchar_t buf[MAX_PATH];
            DWORD n = GetModuleFileNameW(self, buf, MAX_PATH);
            if (n > 0) {
                std::wstring p(buf, n);
                auto pos = p.find_last_of(L"\\/");
                if (pos != std::wstring::npos) {
                    p = p.substr(0, pos + 1) + L"rotoist_ort.dll";
                    HMODULE h = LoadLibraryW(p.c_str());
                    gLog.line(std::string("[ort] preload rotoist_ort.dll: ") + (h ? "OK" : "FAILED") + " err=" + std::to_string(h ? 0 : (int)GetLastError()));
                }
            }
        }
#endif
    });
}

static void runOrtProbe() {
    preloadOrtCore();
    static std::once_flag once;
    std::call_once(once, []() {
        const std::string modelPath = envOr("ROTOIST_M0_MODEL",
            "models/sam31/onnx/encoder-fp16-1008.onnx");
        gLog.line("[ort] model=" + modelPath);
        try {
            auto t0 = std::chrono::steady_clock::now();
            auto providers = Ort::GetAvailableProviders();
            std::string plist;
            for (auto& p : providers) { if (!plist.empty()) plist += ","; plist += p; }
            gLog.line("[ort] available providers: " + plist);

            Ort::Env env(ORT_LOGGING_LEVEL_WARNING, "RotoistProbe");
            Ort::SessionOptions so;
            so.SetIntraOpNumThreads(4);
            so.SetGraphOptimizationLevel(GraphOptimizationLevel::ORT_ENABLE_ALL);

            OrtCUDAProviderOptions cuda{};
            cuda.device_id = 0;
            try {
                so.AppendExecutionProvider_CUDA(cuda);
                gLog.line("[ort] AppendExecutionProvider_CUDA ok");
            } catch (const std::exception& e) {
                gLog.line(std::string("[ort] AppendExecutionProvider_CUDA FAILED: ") + e.what());
            }

            auto t1 = std::chrono::steady_clock::now();
            std::wstring wmodel(modelPath.begin(), modelPath.end());
            Ort::Session session(env, wmodel.c_str(), so);
            auto t2 = std::chrono::steady_clock::now();
            gLog.line("[ort] session created in " + fmtMs(std::chrono::duration<double, std::milli>(t2 - t1).count()));

            Ort::AllocatorWithDefaultOptions alloc;
            std::vector<std::string> inNames, outNames;
            for (size_t i = 0; i < session.GetInputCount(); ++i) { auto n = session.GetInputNameAllocated(i, alloc); inNames.push_back(n.get()); }
            for (size_t i = 0; i < session.GetOutputCount(); ++i) { auto n = session.GetOutputNameAllocated(i, alloc); outNames.push_back(n.get()); }
            gLog.line("[ort] inputs: " + (inNames.empty() ? std::string("-") : inNames[0]) + " (count " + std::to_string(inNames.size()) + "), outputs: " + std::to_string(outNames.size()));

            // encoder-fp16-1008: rgb float[1,3,1008,1008] -> 3 float feature tensors
            std::vector<float> input(1u * 3u * 1008u * 1008u, 0.0f);
            std::vector<int64_t> inShape = {1, 3, 1008, 1008};
            std::vector<Ort::Value> inTensors;
            Ort::MemoryInfo memInfo = Ort::MemoryInfo::CreateCpu(OrtArenaAllocator, OrtMemTypeDefault);
            inTensors.push_back(Ort::Value::CreateTensor<float>(memInfo, input.data(), input.size(), inShape.data(), inShape.size()));
            std::vector<const char*> inPtrs, outPtrs;
            for (auto& n : inNames) inPtrs.push_back(n.c_str());
            for (auto& n : outNames) outPtrs.push_back(n.c_str());

            for (int run = 1; run <= 3; ++run) {
                auto r0 = std::chrono::steady_clock::now();
                auto outs = session.Run(Ort::RunOptions{nullptr}, inPtrs.data(), inTensors.data(), inTensors.size(), outPtrs.data(), outPtrs.size());
                auto r1 = std::chrono::steady_clock::now();
                std::string shapes;
                for (size_t i = 0; i < outs.size(); ++i) {
                    auto sh = outs[i].GetTensorTypeAndShapeInfo().GetShape();
                    std::string s = outNames[i] + "=[";
                    for (size_t k = 0; k < sh.size(); ++k) { if (k) s += "x"; s += std::to_string(sh[k]); }
                    s += "]";
                    if (!shapes.empty()) shapes += " ";
                    shapes += s;
                }
                gLog.line("[ort] run " + std::to_string(run) + ": " + fmtMs(std::chrono::duration<double, std::milli>(r1 - r0).count()) + (run == 1 ? "  outputs: " + shapes : ""));
            }
            auto t3 = std::chrono::steady_clock::now();
            gLog.line("[ort] total probe " + fmtMs(std::chrono::duration<double, std::milli>(t3 - t0).count()));
            gLog.line("[ort] RESULT: OK");
        } catch (const std::exception& e) {
            gLog.line(std::string("[ort] RESULT: ERROR ") + e.what());
        }
    });
}
#endif

// ---------------------------------------------------------------- OFX actions
struct ImageRef {
    OfxPropertySetHandle handle = nullptr;
    void* data = nullptr;
    int rowBytes = 0, comps = 4;
    int bounds[4] = {0, 0, 0, 0};
    ~ImageRef() { if (handle) gEffect->clipReleaseImage(handle); }
    float* row(int y) const {
        return reinterpret_cast<float*>(static_cast<char*>(data) + static_cast<ptrdiff_t>(y - bounds[1]) * rowBytes);
    }
};

static OfxStatus fetchImage(OfxImageEffectHandle effect, const char* clipName, OfxTime t, ImageRef& img) {
    OfxImageClipHandle clip = nullptr;
    if (gEffect->clipGetHandle(effect, clipName, &clip, nullptr) != kOfxStatOK) return kOfxStatFailed;
    if (gEffect->clipGetImage(clip, t, nullptr, &img.handle) != kOfxStatOK) { img.handle = nullptr; return kOfxStatFailed; }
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

static OfxStatus onLoad() {
    if (!gHost) return kOfxStatErrMissingHostFeature;
    gProp = (OfxPropertySuiteV1*)gHost->fetchSuite(gHost->host, kOfxPropertySuite, 1);
    gEffect = (OfxImageEffectSuiteV1*)gHost->fetchSuite(gHost->host, kOfxImageEffectSuite, 1);
    gParam = (OfxParameterSuiteV1*)gHost->fetchSuite(gHost->host, kOfxParameterSuite, 1);
    if (!gProp || !gEffect || !gParam) return kOfxStatErrMissingHostFeature;
    gLog.line("[ofx] onLoad ok");
    return kOfxStatOK;
}

static OfxStatus onUnload() { gLog.line("[ofx] onUnload"); return kOfxStatOK; }

static OfxStatus describe(OfxImageEffectHandle effect) {
    OfxPropertySetHandle p = nullptr;
    gEffect->getPropertySet(effect, &p);
    gProp->propSetString(p, kOfxPropName, 0, ROTOIST_PROBE_NAME);
    gProp->propSetString(p, kOfxPropLabel, 0, ROTOIST_PROBE_LABEL);
    gProp->propSetString(p, kOfxImageEffectPluginPropGrouping, 0, "Rotoist");
    gProp->propSetString(p, kOfxPropPluginDescription, 0, "Rotoist M0 probe (ORT CUDA in-process check). Pass-through.");
    gProp->propSetString(p, kOfxImageEffectPropSupportedContexts, 0, kOfxImageEffectContextFilter);
    gProp->propSetString(p, kOfxImageEffectPropSupportedPixelDepths, 0, kOfxBitDepthFloat);
    gProp->propSetInt(p, kOfxImageEffectPluginPropSingleInstance, 0, 0);
    gProp->propSetString(p, kOfxImageEffectPluginRenderThreadSafety, 0, kOfxImageEffectRenderInstanceSafe);
    gProp->propSetInt(p, kOfxImageEffectPluginPropHostFrameThreading, 0, 0);
    gProp->propSetInt(p, kOfxImageEffectPropSupportsMultiResolution, 0, 0);
    gProp->propSetInt(p, kOfxImageEffectPropSupportsTiles, 0, 0);
    gProp->propSetInt(p, kOfxImageEffectPropSupportsMultipleClipDepths, 0, 0);
    gProp->propSetInt(p, kOfxImageEffectPropTemporalClipAccess, 0, 0);
    return kOfxStatOK;
}

static OfxStatus describeInContext(OfxImageEffectHandle effect) {
    OfxPropertySetHandle clip = nullptr;
    gEffect->clipDefine(effect, kOfxImageEffectSimpleSourceClipName, &clip);
    gProp->propSetString(clip, kOfxImageEffectPropSupportedComponents, 0, kOfxImageComponentRGBA);
    gProp->propSetInt(clip, kOfxImageEffectPropSupportsTiles, 0, 0);
    gProp->propSetInt(clip, kOfxImageEffectPropTemporalClipAccess, 0, 0);

    gEffect->clipDefine(effect, kOfxImageEffectOutputClipName, &clip);
    gProp->propSetString(clip, kOfxImageEffectPropSupportedComponents, 0, kOfxImageComponentRGBA);
    gProp->propSetInt(clip, kOfxImageEffectPropSupportsTiles, 0, 0);
    return kOfxStatOK;
}

static OfxStatus getClipPreferences(OfxImageEffectHandle, OfxPropertySetHandle outArgs) {
    gProp->propSetString(outArgs, kOfxImageEffectPropPreMultiplication, 0, kOfxImageUnPreMultiplied);
    return kOfxStatOK;
}

static OfxStatus render(OfxImageEffectHandle effect, OfxPropertySetHandle inArgs) {
    OfxTime t = 0;
    gProp->propGetDouble(inArgs, kOfxPropTime, 0, &t);

    // 1) run the ORT probe once (log file), 2) copy source through unchanged.
    runOrtProbe();

    ImageRef src, dst;
    if (fetchImage(effect, kOfxImageEffectSimpleSourceClipName, t, src) != kOfxStatOK) return kOfxStatFailed;
    if (fetchImage(effect, kOfxImageEffectOutputClipName, t, dst) != kOfxStatOK) return kOfxStatFailed;

    gLog.line("[ofx] render t=" + std::to_string((long long)t) + " srcBounds=[" + std::to_string(src.bounds[0]) + "," + std::to_string(src.bounds[1]) + "," + std::to_string(src.bounds[2]) + "," + std::to_string(src.bounds[3]) + "] dstBounds=[" + std::to_string(dst.bounds[0]) + "," + std::to_string(dst.bounds[1]) + "," + std::to_string(dst.bounds[2]) + "," + std::to_string(dst.bounds[3]) + "]");

    const int x0 = dst.bounds[0], x1 = dst.bounds[2];
    const int y0 = dst.bounds[1], y1 = dst.bounds[3];
    const size_t n = (size_t)(x1 - x0) * (size_t)std::min(src.comps, dst.comps);
    for (int y = y0; y < y1; ++y) {
        float* d = dst.row(y);
        if (y < src.bounds[1] || y >= src.bounds[3]) { std::memset(d, 0, n * sizeof(float)); continue; }
        const float* s = src.row(y);
        std::memcpy(d, s, n * sizeof(float));
    }
    if (dst.comps == 4 && src.comps == 3) for (int y = y0; y < y1; ++y) dst.row(y)[3] = 1.0f;
    return kOfxStatOK;
}

static OfxStatus mainEntry(const char* action, const void* handle, OfxPropertySetHandle inArgs, OfxPropertySetHandle outArgs) {
    OfxImageEffectHandle effect = (OfxImageEffectHandle)handle;
    try {
        if (!std::strcmp(action, kOfxActionLoad)) return onLoad();
        if (!std::strcmp(action, kOfxActionUnload)) return onUnload();
        if (!std::strcmp(action, kOfxActionDescribe)) return describe(effect);
        if (!std::strcmp(action, kOfxImageEffectActionDescribeInContext)) return describeInContext(effect);
        if (!std::strcmp(action, kOfxImageEffectActionGetClipPreferences)) return getClipPreferences(effect, outArgs);
        if (!std::strcmp(action, kOfxImageEffectActionRender)) return render(effect, inArgs);
    } catch (...) { return kOfxStatFailed; }
    return kOfxStatReplyDefault;
}

static void setHost(OfxHost* host) { gHost = host; }

static OfxPlugin gPlugin = {
    kOfxImageEffectPluginApi, 1, ROTOIST_PROBE_ID,
    0, 1, setHost, mainEntry
};

OfxExport int OfxGetNumberOfPlugins(void) { return 1; }
OfxExport OfxPlugin* OfxGetPlugin(int nth) { return nth == 0 ? &gPlugin : nullptr; }
