// Rotoist core — CLIP-style BPE tokenizer (same algorithm/vocab as SAM 3 text prompts)
#pragma once
#include "common.h"
#include <unordered_map>

namespace rotoist {

class ClipTokenizer {
public:
    // merges_txt_path: decompressed bpe_simple_vocab_16e6.txt (first line header + merges)
    explicit ClipTokenizer(const std::string& merges_txt_path);
    // returns contextLength ids: [sot] + bpe(text) + [eot], truncated (last=eot) and zero-padded
    std::vector<int64_t> tokenize(const std::string& text, int contextLength = 32) const;
private:
    std::unordered_map<std::string, int> encoder_;
    std::unordered_map<std::string, int> bpe_ranks_;
    std::string byte_to_sym_[256];
    std::string bpe(const std::string& token) const;
    std::vector<std::string> split_tokens(const std::string& text) const;
    static std::string clean(const std::string& text);
};

} // namespace rotoist
