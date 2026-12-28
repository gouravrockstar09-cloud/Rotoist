// Rotoist core — BiRefNet HR-matting ONNX (optional trimap guide)
#pragma once
#include "ort_env.h"

namespace rotoist {

class BiRefNetGuide {
public:
    // model: models/birefnet/birefnet_hr_matting_1024.onnx (opset 22, static 1024x1024)
    BiRefNetGuide(OrtRuntime& env, const std::string& model_path, bool use_cuda, int threads = 4);
    // returns full-frame foreground probability (sigmoid, 0..1), bilinear upscaled from 1024²
    std::vector<float> predict(const ImageF& img);
private:
    OrtSession sess_;
    int side_ = 1024;
};

} // namespace rotoist
