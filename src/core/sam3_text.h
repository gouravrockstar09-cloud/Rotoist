// Rotoist core — SAM 3 text-prompt detector (wkentaro sam3-onnx fp16 set) + CLIP BPE tokenizer
#pragma once
#include "ort_env.h"
#include "tokenizer.h"

namespace rotoist {

struct TextDetection {
    float score = 0.0f;
    float box[4] = {0, 0, 0, 0};   // normalized xyxy (0..1)
    MaskF mask;                    // full-size binary mask (0/1)
};

class Sam3Text {
public:
    Sam3Text(OrtRuntime& env, const std::string& sam3_dir, const std::string& vocab_txt, bool use_cuda, int threads = 4);
    // runs tokenizer -> language encoder -> image encoder -> decoder; returns detections sorted by score desc
    std::vector<TextDetection> detect(const ImageF& img, const std::string& text, float scoreThr = 0.5f, int maxKeep = 16);
    const ClipTokenizer& tokenizer() const { return tok_; }
private:
    ClipTokenizer tok_;
    OrtSession enc_, lang_, dec_;
};

} // namespace rotoist
