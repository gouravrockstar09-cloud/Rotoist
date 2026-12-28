#include "ort_env.h"
#ifdef _WIN32
#include <windows.h>
#endif

namespace rotoist {

OrtRuntime::OrtRuntime() : env_(ORT_LOGGING_LEVEL_ERROR, "Rotoist") {}

OrtRuntime& OrtRuntime::get() {
    static OrtRuntime inst;
    return inst;
}

std::vector<std::string> OrtRuntime::availableProviders() {
    return Ort::GetAvailableProviders();
}

OrtSession::OrtSession(OrtRuntime& env, const std::string& model_path, bool use_cuda, int threads, int device_id)
    : mem_(Ort::MemoryInfo::CreateCpu(OrtArenaAllocator, OrtMemTypeDefault)) {
    Ort::SessionOptions so;
    so.SetIntraOpNumThreads(std::max(1, threads));
    so.SetInterOpNumThreads(1);
    so.SetGraphOptimizationLevel(GraphOptimizationLevel::ORT_ENABLE_ALL);
    so.SetLogSeverityLevel(ORT_LOGGING_LEVEL_ERROR);
    if (use_cuda) {
        try {
            OrtCUDAProviderOptions cuda{};
            cuda.device_id = device_id;
            // grow the per-session CUDA arena exactly as requested instead of doubling (next power of two):
            // several large sessions share a 16 GB card inside Nuke, over-allocation pushed us into WDDM paging.
            cuda.arena_extend_strategy = 1;   // ORT_ARENA_EXTEND_STRATEGY_SAME_AS_REQUEST
            so.AppendExecutionProvider_CUDA(cuda);
        } catch (const std::exception& e) {
            std::cerr << "[ort] CUDA EP unavailable (" << e.what() << "), falling back to CPU\n";
        }
    }
    std::wstring wpath(model_path.begin(), model_path.end());
    sess_ = std::make_unique<Ort::Session>(env.env(), wpath.c_str(), so);

    Ort::AllocatorWithDefaultOptions alloc;
    for (size_t i = 0; i < sess_->GetInputCount(); ++i) {
        in_names_.push_back(sess_->GetInputNameAllocated(i, alloc).get());
        in_types_.push_back(sess_->GetInputTypeInfo(i).GetTensorTypeAndShapeInfo().GetElementType());
    }
    for (size_t i = 0; i < sess_->GetOutputCount(); ++i) {
        out_names_.push_back(sess_->GetOutputNameAllocated(i, alloc).get());
        out_types_.push_back(sess_->GetOutputTypeInfo(i).GetTensorTypeAndShapeInfo().GetElementType());
    }
}

std::vector<NamedTensor> OrtSession::run(const std::vector<NamedTensor>& inputs) {
    if (inputs.size() != in_names_.size())
        throw std::runtime_error("OrtSession::run: input count mismatch (" + std::to_string(inputs.size()) + " vs " + std::to_string(in_names_.size()) + ")");

    std::vector<std::vector<Ort::Float16_t>> f16_bufs(inputs.size());
    std::vector<std::vector<int64_t>> i64_bufs(inputs.size());
    std::vector<std::vector<uint8_t>> u8_bufs(inputs.size());
    std::vector<Ort::Value> vals;
    vals.reserve(inputs.size());
    std::vector<const char*> in_ptrs;
    for (auto& n : in_names_) in_ptrs.push_back(n.c_str());

    for (size_t i = 0; i < inputs.size(); ++i) {
        const NamedTensor& t = inputs[i];
        size_t n = t.count();
        if (t.data.size() != n) throw std::runtime_error("OrtSession::run: tensor '" + in_names_[i] + "' size mismatch");
        std::vector<int64_t> shape = t.shape;
        auto it = in_types_[i];
        if (it == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) {
            auto& b = f16_bufs[i];
            b.resize(n);
            for (size_t k = 0; k < n; ++k) b[k] = Ort::Float16_t(t.data[k]);
            vals.push_back(Ort::Value::CreateTensor<Ort::Float16_t>(mem_, b.data(), n, shape.data(), shape.size()));
        } else if (it == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT) {
            vals.push_back(Ort::Value::CreateTensor<float>(mem_, const_cast<float*>(t.data.data()), n, shape.data(), shape.size()));
        } else if (it == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64) {
            auto& b = i64_bufs[i]; b.resize(n);
            for (size_t k = 0; k < n; ++k) b[k] = (int64_t)std::llround(t.data[k]);
            vals.push_back(Ort::Value::CreateTensor<int64_t>(mem_, b.data(), n, shape.data(), shape.size()));
        } else if (it == ONNX_TENSOR_ELEMENT_DATA_TYPE_BOOL) {
            auto& b = u8_bufs[i]; b.resize(n);
            for (size_t k = 0; k < n; ++k) b[k] = (t.data[k] != 0.0f) ? 1 : 0;
            vals.push_back(Ort::Value::CreateTensor<bool>(mem_, reinterpret_cast<bool*>(b.data()), n, shape.data(), shape.size()));
        } else if (it == ONNX_TENSOR_ELEMENT_DATA_TYPE_UINT8) {
            auto& b = u8_bufs[i]; b.resize(n);
            for (size_t k = 0; k < n; ++k) b[k] = (uint8_t)std::clamp<long>(std::lround(t.data[k]), 0L, 255L);
            vals.push_back(Ort::Value::CreateTensor<uint8_t>(mem_, b.data(), n, shape.data(), shape.size()));
        } else {
            throw std::runtime_error("OrtSession::run: unsupported input dtype for '" + in_names_[i] + "'");
        }
    }

    std::vector<const char*> out_ptrs;
    for (auto& n : out_names_) out_ptrs.push_back(n.c_str());
    std::vector<Ort::Value> outs;
    try {
        outs = sess_->Run(Ort::RunOptions{nullptr}, in_ptrs.data(), vals.data(), vals.size(), out_ptrs.data(), out_ptrs.size());
    } catch (const Ort::Exception& e) {
        throw std::runtime_error(std::string("ORT run failed: ") + e.what());
    }

    std::vector<NamedTensor> result;
    result.reserve(outs.size());
    for (size_t i = 0; i < outs.size(); ++i) {
        NamedTensor nt;
        auto info = outs[i].GetTensorTypeAndShapeInfo();
        nt.shape = info.GetShape();
        // NOTE: use the real element count — outputs can have a zero-length dimension (e.g. SAM 3 text decoder
        // returns 0 boxes when nothing passes); treating 0 as 1 would read past an empty tensor.
        size_t n = info.GetElementCount();
        nt.data.resize(n);
        auto et = info.GetElementType();
        if (n == 0) { result.push_back(std::move(nt)); continue; }
        if (et == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) {
            const Ort::Float16_t* p = outs[i].GetTensorData<Ort::Float16_t>();
            for (size_t k = 0; k < n; ++k) nt.data[k] = p[k].ToFloat();
        } else if (et == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT) {
            const float* p = outs[i].GetTensorData<float>();
            std::copy(p, p + n, nt.data.begin());
        } else if (et == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64) {
            const int64_t* p = outs[i].GetTensorData<int64_t>();
            for (size_t k = 0; k < n; ++k) nt.data[k] = (float)p[k];
        } else if (et == ONNX_TENSOR_ELEMENT_DATA_TYPE_BOOL) {
            const bool* p = outs[i].GetTensorData<bool>();
            for (size_t k = 0; k < n; ++k) nt.data[k] = p[k] ? 1.0f : 0.0f;
        } else if (et == ONNX_TENSOR_ELEMENT_DATA_TYPE_UINT8) {
            const uint8_t* p = outs[i].GetTensorData<uint8_t>();
            for (size_t k = 0; k < n; ++k) nt.data[k] = (float)p[k];
        } else {
            throw std::runtime_error("OrtSession::run: unsupported output dtype for '" + out_names_[i] + "'");
        }
        result.push_back(std::move(nt));
    }
    return result;
}

std::string moduleDirOf(const void* address_in_module) {
#ifdef _WIN32
    HMODULE self = nullptr;
    if (GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                           reinterpret_cast<LPCWSTR>(address_in_module), &self)) {
        wchar_t buf[MAX_PATH];
        DWORD n = GetModuleFileNameW(self, buf, MAX_PATH);
        if (n > 0) {
            std::wstring p(buf, n);
            auto pos = p.find_last_of(L"\\/");
            std::wstring dir = pos == std::wstring::npos ? L"" : p.substr(0, pos);
            return std::string(dir.begin(), dir.end());
        }
    }
#endif
    return "";
}

bool preloadOrtCoreFrom(const std::string& dir) {
#ifdef _WIN32
    std::wstring w(dir.begin(), dir.end());
    if (!w.empty() && w.back() != L'\\' && w.back() != L'/') w += L"\\";
    w += L"rotoist_ort.dll";
    HMODULE h = LoadLibraryW(w.c_str());
    return h != nullptr;
#else
    (void)dir; return true;
#endif
}

} // namespace rotoist
