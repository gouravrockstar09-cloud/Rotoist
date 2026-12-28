// Rotoist core — SAM 3.1 interactive segmentation + mask-seeded Object Multiplex tracking (promc ONNX set)
#pragma once
#include "ort_env.h"

namespace rotoist {

struct PointPrompt { float x = 0, y = 0; int label = 1; };   // label 1 = positive, 0 = negative

class Sam31 {
public:
    Sam31(OrtRuntime& env, const std::string& sam31_dir, bool use_cuda, int threads = 4);
    // box = {x1,y1,x2,y2} source pixels or nullptr; points in source pixels
    MaskF segment(const ImageF& img, const std::vector<PointPrompt>& pts, const float* box);
    // tracking: seed with a binary mask on `img`, then call step() for the following frames
    void seed(const ImageF& img, const std::vector<float>& mask01);
    // returns present; out = binary mask (1/0) at img size, score = tracking confidence
    bool step(const ImageF& img, MaskF& out, float& score);
private:
    NamedTensor rgbTensor(const ImageF& img, int side) const;
    NamedTensor encTrackRun(const ImageF& img, std::vector<NamedTensor>& outs);
    OrtSession enc1008_, inter1008_, encTrack_, seedSess_, stepSess_, stepFixed_;
    int fixedCount_ = 6;
    bool bootstrapped_ = false;
    NamedTensor prompt_[3], bank_[3];   // image, memory, pointer
    std::vector<uint8_t> imgTensor_;
};

} // namespace rotoist
