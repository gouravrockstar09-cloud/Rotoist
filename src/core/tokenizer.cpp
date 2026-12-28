#include "tokenizer.h"
#include <fstream>
#include <unordered_set>

namespace rotoist {

// ---- small UTF-8 helpers ----
static uint32_t cp_at(const std::string& s, size_t i, size_t& len) {
    unsigned char c = (unsigned char)s[i];
    if (c < 0x80) { len = 1; return c; }
    if ((c >> 5) == 0x6 && i + 1 < s.size()) { len = 2; return ((c & 0x1F) << 6) | ((unsigned char)s[i + 1] & 0x3F); }
    if ((c >> 4) == 0xE && i + 2 < s.size()) { len = 3; return ((c & 0x0F) << 12) | (((unsigned char)s[i + 1] & 0x3F) << 6) | ((unsigned char)s[i + 2] & 0x3F); }
    if ((c >> 3) == 0x1E && i + 3 < s.size()) { len = 4; return ((c & 0x07) << 18) | (((unsigned char)s[i + 1] & 0x3F) << 12) | (((unsigned char)s[i + 2] & 0x3F) << 6) | ((unsigned char)s[i + 3] & 0x3F); }
    len = 1; return c;
}

static std::string utf8_encode(uint32_t cp) {
    std::string r;
    if (cp < 0x80) r += (char)cp;
    else if (cp < 0x800) { r += (char)(0xC0 | (cp >> 6)); r += (char)(0x80 | (cp & 0x3F)); }
    else { r += (char)(0xE0 | (cp >> 12)); r += (char)(0x80 | ((cp >> 6) & 0x3F)); r += (char)(0x80 | (cp & 0x3F)); }
    return r;
}

static std::vector<std::string> utf8_symbols(const std::string& s) {
    std::vector<std::string> out;
    for (size_t i = 0; i < s.size();) {
        size_t len = 1; cp_at(s, i, len);
        out.push_back(s.substr(i, len));
        i += len;
    }
    return out;
}

ClipTokenizer::ClipTokenizer(const std::string& merges_txt_path) {
    // bytes_to_unicode (same order as openai CLIP / osam simple_tokenizer.py)
    std::vector<int> bs;
    for (int b = '!'; b <= '~'; ++b) bs.push_back(b);
    for (int b = 0xA1; b <= 0xAC; ++b) bs.push_back(b);
    for (int b = 0xAE; b <= 0xFF; ++b) bs.push_back(b);
    std::vector<int> cs = bs;
    int n = 0;
    std::unordered_set<int> inbs(bs.begin(), bs.end());
    for (int b = 0; b < 256; ++b) if (!inbs.count(b)) { bs.push_back(b); cs.push_back(256 + n); ++n; }
    for (size_t i = 0; i < bs.size(); ++i) byte_to_sym_[bs[i]] = utf8_encode((uint32_t)cs[i]);

    // merges
    std::ifstream f(merges_txt_path, std::ios::binary);
    if (!f) throw std::runtime_error("ClipTokenizer: cannot open " + merges_txt_path);
    std::vector<std::string> lines;
    { std::string line; while (std::getline(f, line)) { if (!line.empty() && line.back() == '\r') line.pop_back(); lines.push_back(line); } }
    const size_t kMerges = 49152 - 256 - 2;   // 48894
    std::vector<std::pair<std::string, std::string>> merges;
    for (size_t i = 1; i < lines.size() && merges.size() < kMerges; ++i) {
        auto sp = lines[i].find(' ');
        if (sp == std::string::npos) continue;
        merges.push_back({lines[i].substr(0, sp), lines[i].substr(sp + 1)});
    }
    if (merges.size() != kMerges) throw std::runtime_error("ClipTokenizer: unexpected merge count " + std::to_string(merges.size()));

    // vocab
    std::vector<std::string> vocab;
    for (int b : bs) vocab.push_back(byte_to_sym_[b]);
    for (int b : bs) vocab.push_back(byte_to_sym_[b] + "</w>");
    for (size_t i = 0; i < merges.size(); ++i) {
        bpe_ranks_[merges[i].first + " " + merges[i].second] = (int)i;
        vocab.push_back(merges[i].first + merges[i].second);
    }
    vocab.push_back("<|startoftext|>");
    vocab.push_back("<|endoftext|>");
    for (size_t i = 0; i < vocab.size(); ++i) encoder_[vocab[i]] = (int)i;
}

std::string ClipTokenizer::bpe(const std::string& token) const {
    if (token.size() == 1 + 0 && false) return token;
    std::vector<std::string> word = utf8_symbols(token);
    if (word.empty()) return token;
    word.back() += "</w>";
    if (word.size() == 1 && bpe_ranks_.find(word[0] + " ") == bpe_ranks_.end()) { /* fallthrough handles single */ }
    while (word.size() > 1) {
        // find pair with lowest rank
        int bestRank = INT32_MAX; size_t bestI = (size_t)-1;
        for (size_t i = 0; i + 1 < word.size(); ++i) {
            auto it = bpe_ranks_.find(word[i] + " " + word[i + 1]);
            if (it != bpe_ranks_.end() && it->second < bestRank) { bestRank = it->second; bestI = i; }
        }
        if (bestI == (size_t)-1) break;
        const std::string first = word[bestI], second = word[bestI + 1];
        std::vector<std::string> nw;
        for (size_t i = 0; i < word.size();) {
            if (i + 1 < word.size() && word[i] == first && word[i + 1] == second) { nw.push_back(first + second); i += 2; }
            else { nw.push_back(word[i]); i += 1; }
        }
        word.swap(nw);
    }
    std::string r;
    for (size_t i = 0; i < word.size(); ++i) { if (i) r += ' '; r += word[i]; }
    return r;
}

static bool is_space_cp(uint32_t c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f' || c == '\v'; }
static bool is_word_cp(uint32_t c) {
    if (c < 0x80) return std::isalnum((int)c) || c == '_';
    return true;   // treat non-ASCII letters as word characters
}

std::string ClipTokenizer::clean(const std::string& in) {
    // basic_clean (minimal html.unescape, done twice) + whitespace_clean + lower
    std::string s = in;
    auto unesc = [](std::string t) {
        struct { const char* from; const char* to; } rep[] = {
            {"&amp;", "&"}, {"&lt;", "<"}, {"&gt;", ">"}, {"&quot;", "\""}, {"&#39;", "'"}, {"&apos;", "'"}, {"&nbsp;", " "},
        };
        for (auto& r : rep) {
            size_t pos = 0; std::string fr = r.from;
            while ((pos = t.find(fr, pos)) != std::string::npos) { t.replace(pos, fr.size(), r.to); pos += std::string(r.to).size(); }
        }
        return t;
    };
    s = unesc(unesc(s));
    std::string out;
    bool pendSpace = false;
    for (char ch : s) {
        if (std::isspace((unsigned char)ch)) { pendSpace = !out.empty(); continue; }
        if (pendSpace) { out += ' '; pendSpace = false; }
        out += (char)std::tolower((unsigned char)ch);
    }
    return out;
}

std::vector<std::string> ClipTokenizer::split_tokens(const std::string& text) const {
    std::vector<std::string> out;
    static const std::vector<std::string> special = {"<|startoftext|>", "<|endoftext|>"};
    static const std::vector<std::string> contractions = {"'s", "'t", "'re", "'ve", "'m", "'ll", "'d"};
    const size_t n = text.size();
    size_t i = 0;
    while (i < n) {
        size_t len; uint32_t cp = cp_at(text, i, len);
        if (is_space_cp(cp)) { i += len; continue; }
        // special tokens
        bool matched = false;
        for (auto& sp : special) if (text.compare(i, sp.size(), sp) == 0) { out.push_back(sp); i += sp.size(); matched = true; break; }
        if (matched) continue;
        // contractions
        for (auto& c : contractions) if (text.compare(i, c.size(), c) == 0) { out.push_back(c); i += c.size(); matched = true; break; }
        if (matched) continue;
        if (is_word_cp(cp)) {
            size_t j = i;
            while (j < n) { size_t l2; uint32_t c2 = cp_at(text, j, l2); if (!is_word_cp(c2)) break; j += l2; }
            out.push_back(text.substr(i, j - i)); i = j;
        } else {
            size_t j = i;
            while (j < n) { size_t l2; uint32_t c2 = cp_at(text, j, l2); if (is_space_cp(c2) || is_word_cp(c2)) break; j += l2; }
            out.push_back(text.substr(i, j - i)); i = j;
        }
    }
    return out;
}

std::vector<int64_t> ClipTokenizer::tokenize(const std::string& text, int contextLength) const {
    const int sot = encoder_.at("<|startoftext|>");
    const int eot = encoder_.at("<|endoftext|>");
    std::vector<int64_t> ids;
    ids.push_back(sot);
    std::string cleaned = clean(text);
    for (auto& tok : split_tokens(cleaned)) {
        if (tok == "<|startoftext|>" || tok == "<|endoftext|>") { ids.push_back(encoder_.at(tok)); continue; }
        std::string mapped;
        for (unsigned char b : tok) mapped += byte_to_sym_[b];
        std::string merged = bpe(mapped);
        size_t p = 0;
        while (p < merged.size()) {
            auto sp = merged.find(' ', p);
            std::string sym = merged.substr(p, sp == std::string::npos ? std::string::npos : sp - p);
            auto it = encoder_.find(sym);
            if (it != encoder_.end()) ids.push_back(it->second);
            if (sp == std::string::npos) break;
            p = sp + 1;
        }
    }
    ids.push_back(eot);
    if ((int)ids.size() > contextLength) { ids.resize(contextLength); ids.back() = eot; }
    ids.resize(contextLength, 0);
    return ids;
}

} // namespace rotoist
