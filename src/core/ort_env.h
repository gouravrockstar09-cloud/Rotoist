// Rotoist core — ONNX Runtime helpers (sessions run with CUDA EP when available, CPU fallback)
#pragma once
#include "common.h"
#include <onnxruntime_cxx_api.h>

namespace rotoist {

struct NamedTensor {
    std::vector<int64_t> shape;
    std::vector<float> data;                 // always float32 in memory; converted per model input dtype
    size_t count() const { size_t n = 1; for (auto d : shape) n *= (size_t)std::max<int64_t>(0, d); return n; }
};

class OrtRuntime {
public:
    static OrtRuntime& get();
    Ort::Env& env() { return env_; }
    static std::vector<std::string> availableProviders();
private:
    OrtRuntime();
    Ort::Env env_;
};

class OrtSession {
public:
    OrtSession(OrtRuntime& env, const std::string& model_path, bool use_cuda, int threads = 4, int device_id = 0);
    const std::vector<std::string>& inputNames() const { return in_names_; }
    const std::vector<std::string>& outputNames() const { return out_names_; }
    std::vector<NamedTensor> run(const std::vector<NamedTensor>& inputs);
private:
    std::unique_ptr<Ort::Session> sess_;
    Ort::MemoryInfo mem_;
    std::vector<std::string> in_names_, out_names_;
    std::vector<ONNXTensorElementDataType> in_types_, out_types_;
};

// Explicitly load our renamed ORT core (rotoist_ort.dll) from the given directory (Windows / Nuke).
// Returns true when loaded/found. No-op on non-Windows.
bool preloadOrtCoreFrom(const std::string& dir);
std::string moduleDirOf(const void* address_in_module);

} // namespace rotoist
