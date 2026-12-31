#include "engine.h"
#include "chroma.h"
#include "ck_patch.h"
#include "sha256.h"
#include <cstdlib>
#include <ctime>
#include <iomanip>
#ifdef _WIN32
#include <windows.h>
#endif

namespace fs = std::filesystem;

namespace rotoist {

static std::string trim(const std::string& s) {
    size_t a = s.find_first_not_of(" \t\r\n"), b = s.find_last_not_of(" \t\r\n");
    return a == std::string::npos ? std::string() : s.substr(a, b - a + 1);
}
static std::string toLower(std::string s) { for (auto& c : s) c = (char)std::tolower((unsigned char)c); return s; }

std::mutex& computeMutex() {
    static std::mutex m;
    return m;
}

ModelSet& modelSet() {
    static ModelSet ms;
    return ms;
}

void ModelSet::releaseAll() {
    sam31_.reset(); sam3text_.reset(); vitSmall_.reset(); vitBase_.reset(); guide_.reset();
}

void ModelSet::configure(const std::string& modelsDir, bool useCuda, int threads) {
    std::string k = modelsDir + "|" + (useCuda ? "cuda" : "cpu") + "|" + std::to_string(threads);
    if (k != key_) { releaseAll(); key_ = k; }
}

Sam31& ModelSet::sam31(const std::string& modelsDir, bool useCuda, int threads) {
    configure(modelsDir, useCuda, threads);
    if (!sam31_) sam31_ = std::make_unique<Sam31>(OrtRuntime::get(), modelsDir + "/sam31", useCuda, threads);
    return *sam31_;
}
Sam3Text& ModelSet::sam3text(const std::string& modelsDir, bool useCuda, int threads) {
    configure(modelsDir, useCuda, threads);
    if (!sam3text_) sam3text_ = std::make_unique<Sam3Text>(OrtRuntime::get(), modelsDir + "/sam3", modelsDir + "/sam3/bpe_simple_vocab_16e6.txt", useCuda, threads);
    return *sam3text_;
}
VitMatte& ModelSet::vitmatte(bool base, const std::string& modelsDir, bool useCuda, int threads) {
    configure(modelsDir, useCuda, threads);
    auto& p = base ? vitBase_ : vitSmall_;
    if (!p) p = std::make_unique<VitMatte>(OrtRuntime::get(), modelsDir + (base ? "/vitmatte/vitmatte-base.onnx" : "/vitmatte/vitmatte-small.onnx"), useCuda, threads);
    return *p;
}
BiRefNetGuide& ModelSet::guide(const std::string& modelsDir, bool useCuda, int threads) {
    configure(modelsDir, useCuda, threads);
    if (!guide_) guide_ = std::make_unique<BiRefNetGuide>(OrtRuntime::get(), modelsDir + "/birefnet/birefnet_hr_matting_1024.onnx", useCuda, threads);
    return *guide_;
}

// ---------------------------------------------------------------- multi-object prompt parsing
std::vector<ObjectSpec> parseObjects(const std::string& text) {
    std::vector<ObjectSpec> out;
    std::istringstream is(text);
    std::string line;
    int ln = 0;
    while (std::getline(is, line)) {
        ++ln;
        std::string t = trim(line);
        if (t.empty() || t[0] == '#') continue;
        if ((int)out.size() >= 16) throw std::runtime_error("Objects: at most 16 objects are supported (line " + std::to_string(ln) + ")");
        std::vector<std::string> parts;
        size_t s = 0;
        while (true) {
            size_t p = t.find('|', s);
            if (p == std::string::npos) { parts.push_back(trim(t.substr(s))); break; }
            parts.push_back(trim(t.substr(s, p - s)));
            s = p + 1;
        }
        const std::string& body = parts[0];
        auto colon = body.find(':');
        if (colon == std::string::npos)
            throw std::runtime_error("Objects line " + std::to_string(ln) + ": expected '<type>: <params>' (text:/box:/points:/mask:) — got '" + body + "'");
        const std::string type = toLower(trim(body.substr(0, colon)));
        std::string rest = trim(body.substr(colon + 1));
        ObjectSpec obj;
        if (type == "text") {
            obj.type = "text"; obj.text = rest;
            if (obj.text.empty()) throw std::runtime_error("Objects line " + std::to_string(ln) + ": text prompt is empty");
        } else if (type == "box") {
            obj.type = "box";
            for (auto& ch : rest) if (ch == ',') ch = ' ';
            std::istringstream bs(rest);
            if (!(bs >> obj.box[0] >> obj.box[1] >> obj.box[2] >> obj.box[3]))
                throw std::runtime_error("Objects line " + std::to_string(ln) + ": box needs 4 numbers x1,y1,x2,y2 (normalized 0..1)");
            if (!(obj.box[2] > obj.box[0] && obj.box[3] > obj.box[1]))
                throw std::runtime_error("Objects line " + std::to_string(ln) + ": box needs x2>x1 and y2>y1");
        } else if (type == "points") {
            obj.type = "points"; obj.points = rest;
            if (obj.points.empty()) throw std::runtime_error("Objects line " + std::to_string(ln) + ": points prompt is empty");
        } else if (type == "mask" || type == "maskfile") {
            obj.type = "maskfile"; obj.maskFile = rest;
            for (auto& ch : obj.maskFile) if (ch == '\\') ch = '/';
            if (obj.maskFile.empty()) throw std::runtime_error("Objects line " + std::to_string(ln) + ": mask needs a file path");
        } else {
            throw std::runtime_error("Objects line " + std::to_string(ln) + ": unknown type '" + type + "' (use text, box, points, mask)");
        }
        for (size_t k = 1; k < parts.size(); ++k) {
            if (parts[k].empty()) continue;
            auto eq = parts[k].find('=');
            if (eq == std::string::npos) throw std::runtime_error("Objects line " + std::to_string(ln) + ": bad option '" + parts[k] + "' (want key=value)");
            std::string key = toLower(trim(parts[k].substr(0, eq))), val = trim(parts[k].substr(eq + 1));
            if (key == "thr" && obj.type == "text") obj.textThreshold = (float)std::atof(val.c_str());
            else if (key == "idx" && obj.type == "text") obj.textIndex = std::max(0, std::atoi(val.c_str()));
            else throw std::runtime_error("Objects line " + std::to_string(ln) + ": unknown option '" + parts[k] + "'" + (obj.type != "text" ? " (thr=/idx= only apply to text)" : ""));
        }
        out.push_back(obj);
    }
    return out;
}

// ---------------------------------------------------------------- prompt helpers
std::vector<PointPrompt> parsePoints(const std::string& s, int w, int h) {
    std::vector<PointPrompt> pts;
    std::string cur;
    auto flush = [&]() {
        size_t a = cur.find_first_not_of(" \t\r\n"), b = cur.find_last_not_of(" \t\r\n");
        if (a == std::string::npos) { cur.clear(); return; }
        std::string tok = cur.substr(a, b - a + 1);
        cur.clear();
        for (auto& ch : tok) if (ch == ',') ch = ' ';
        std::istringstream is(tok);
        float x = 0, y = 0; std::string lab;
        if (!(is >> x >> y)) throw std::runtime_error("bad point (want 'x,y,+' normalized 0..1): " + tok);
        int label = 1;
        if (is >> lab) {
            if (lab == "+" || lab == "1" || lab == "pos" || lab == "positive") label = 1;
            else if (lab == "-" || lab == "0" || lab == "neg" || lab == "negative") label = 0;
            else throw std::runtime_error("bad point label (use + or -): " + tok);
        }
        pts.push_back({x * (float)w, y * (float)h, label});
    };
    for (char c : s) {
        if (c == ';' || c == '\n' || c == '\r') flush();
        else cur.push_back(c);
    }
    flush();
    return pts;
}

static std::vector<float> readMaskFile(const std::string& path, int w, int h) {
    ImageF m = readImage(path, ReadOptions{"", "srgb"});
    if (m.w != w || m.h != h)
        throw std::runtime_error("Mask file " + path + " is " + std::to_string(m.w) + "x" + std::to_string(m.h) +
                                 ", expected " + std::to_string(w) + "x" + std::to_string(h) + " (reference frame size)");
    std::vector<float> r((size_t)w * h);
    for (size_t i = 0; i < r.size(); ++i) r[i] = (m.rgb[i * 3] > 0.5f) ? 1.0f : 0.0f;
    return r;
}

MaskF promptMask(ModelSet& ms, const JobSpec& spec, const ImageF& img, const std::string& modelsDir,
                 bool useCuda, int threads, const std::function<void(const std::string&)>& log) {
    const int w = img.w, h = img.h;
    auto say = [&](const std::string& s) { if (log) log(s); };
    MaskF out; out.w = w; out.h = h;

    if (spec.promptType == "text") {
        if (spec.text.empty()) throw std::runtime_error("Text prompt is empty");
        auto& st = ms.sam3text(modelsDir, useCuda, threads);
        auto dets = st.detect(img, spec.text, spec.textThreshold, 16);
        say("SAM 3 text \"" + spec.text + "\": " + std::to_string(dets.size()) + " detection(s) above " + std::to_string(spec.textThreshold));
        for (size_t k = 0; k < dets.size(); ++k) {
            char b[256];
            std::snprintf(b, sizeof b, "  [%zu] score=%.4f box(px)=%.1f,%.1f,%.1f,%.1f", k, dets[k].score,
                          dets[k].box[0] * w, dets[k].box[1] * h, dets[k].box[2] * w, dets[k].box[3] * h);
            say(b);
        }
        if (dets.empty()) throw std::runtime_error("SAM 3 text prompt \"" + spec.text + "\" produced no detection above threshold " + std::to_string(spec.textThreshold));
        int pick = std::min(std::max(0, spec.textIndex), (int)dets.size() - 1);
        out = std::move(dets[pick].mask);
        size_t area = 0; for (auto v : out.a) area += (v > 0.5f);
        char b[160];
        std::snprintf(b, sizeof b, "  picked [%d], mask %.2f%% area", pick, 100.0 * (double)area / (double)out.a.size());
        say(b);
        return out;
    }
    if (spec.promptType == "box") {
        const float* b = spec.box;
        if (!(b[2] > b[0] && b[3] > b[1])) throw std::runtime_error("Box prompt is empty (set Box x1/y1/x2/y2, normalized 0..1)");
        float px[4] = {b[0] * w, b[1] * h, b[2] * w, b[3] * h};
        auto& sam = ms.sam31(modelsDir, useCuda, threads);
        out = sam.segment(img, {}, px);
        size_t area = 0; for (auto v : out.a) area += (v > 0.5f);
        char s[160]; std::snprintf(s, sizeof s, "SAM 3.1 interactive (box): mask %.2f%% area", 100.0 * (double)area / (double)out.a.size());
        say(s);
        return out;
    }
    if (spec.promptType == "points") {
        auto pts = parsePoints(spec.points, w, h);
        if (pts.empty()) throw std::runtime_error("Points prompt is empty (format: 'x,y,+; x,y,-' normalized 0..1)");
        auto& sam = ms.sam31(modelsDir, useCuda, threads);
        out = sam.segment(img, pts, nullptr);
        size_t area = 0; for (auto v : out.a) area += (v > 0.5f);
        char s[160]; std::snprintf(s, sizeof s, "SAM 3.1 interactive (%zu points): mask %.2f%% area", pts.size(), 100.0 * (double)area / (double)out.a.size());
        say(s);
        return out;
    }
    if (spec.promptType == "maskfile" || (spec.promptType == "fg_hint" && !spec.maskFile.empty())) {
        if (spec.maskFile.empty()) throw std::runtime_error("Mask file prompt: no file set");
        out.a = readMaskFile(spec.maskFile, w, h);
        say((spec.promptType == "fg_hint" ? "reflection protection mask from file: " : "mask prompt from file: ") + spec.maskFile);
        return out;
    }
    if (spec.promptType == "none")
        throw std::runtime_error("Prompt 'None (CK green screen)' has no SAM mask — use Source = Image sequence with Refiner mode = CorridorKey (CorridorKey refiner needs sequence mode)");
    if (spec.promptType == "autohint" || spec.promptType == "fg_hint")
        throw std::runtime_error("Prompt 'Auto chroma hint' / 'Foreground hint' has no SAM mask - use Source = Image sequence with Refiner mode = CorridorKey");
    if (spec.promptType == "objects")
        throw std::runtime_error("internal: promptMask called for a multi-object prompt (use the Objects list in sequence mode)");
    throw std::runtime_error("unsupported prompt type: " + spec.promptType);
}

static MaskF promptMaskForObject(ModelSet& ms, const JobSpec& base, const ObjectSpec& obj, const ImageF& img, const std::string& modelsDir,
                                 bool useCuda, int threads, const std::function<void(const std::string&)>& log) {
    JobSpec t = base;
    t.promptType = obj.type; t.text = obj.text; t.textIndex = obj.textIndex; t.textThreshold = obj.textThreshold;
    for (int i = 0; i < 4; ++i) t.box[i] = obj.box[i];
    t.points = obj.points; t.maskFile = obj.maskFile;
    return promptMask(ms, t, img, modelsDir, useCuda, threads, log);
}

// ---------------------------------------------------------------- post / refiner helpers
void applyPost(const JobSpec& spec, std::vector<float>& a, int w, int h, const ImageF* guide) {
    if (spec.guidedRadius > 0 && guide) guidedFilter(a, *guide, spec.guidedRadius, spec.guidedEps);
    if (spec.feather > 0.1f) feather(a, w, h, spec.feather);
    if (std::fabs(spec.growShrinkPx) > 1e-3f) growShrink(a, w, h, spec.growShrinkPx);
    if (spec.sprinkles > 0 || spec.fillHoles > 0) cleanComponents(a, w, h, spec.sprinkles, spec.fillHoles);
    if (spec.black != 0.0f || spec.white != 1.0f || std::fabs(spec.gamma - 1.0f) > 1e-6f) applyLevels(a, spec.black, spec.white, spec.gamma);
    if (spec.binarize) binarize(a, spec.binarizeThr);
}

std::vector<float> refineAlpha(ModelSet& ms, const JobSpec& spec, const ImageF& img, const MaskF& m,
                               const std::string& modelsDir, bool useCuda, int threads,
                               const CancelFn& cancelled, int maxGrid, int* tilesOut) {
    if (spec.refiner == "vitmatte" || spec.refiner == "vitmatte_ck") {
        if (m.w != img.w || m.h != img.h || m.a.size() != (size_t)img.w * img.h)
            throw std::runtime_error("internal: mask size does not match image");
        throwIfCancelled(cancelled);
        VitMatte& vm = ms.vitmatte(spec.vitmatteModel == "base", modelsDir, useCuda, threads);
        std::vector<float> tri;
        if (spec.guide) {
            std::vector<float> gm = ms.guide(modelsDir, useCuda, threads).predict(img);
            throwIfCancelled(cancelled);
            tri = makeTrimap(m, spec.trimapErode, spec.trimapDilate, &gm);
        } else {
            tri = makeTrimap(m, spec.trimapErode, spec.trimapDilate);
        }
        throwIfCancelled(cancelled);
        return spec.hairPass ? vm.refineHair(img, tri, spec.vitmattePad, 32, 2.0f, cancelled, maxGrid, tilesOut)
                             : vm.refine(img, tri, spec.vitmattePad, 32, 1.0f, cancelled, maxGrid, tilesOut);
    }
    if (spec.refiner == "none") {
        if (m.w != img.w || m.h != img.h || m.a.size() != (size_t)img.w * img.h)
            throw std::runtime_error("internal: mask size does not match image");
        return m.a;
    }
    throw std::runtime_error("refineAlpha: refiner '" + spec.refiner + "' is not an in-process refiner");
}

std::vector<float> refineAndPost(ModelSet& ms, const JobSpec& spec, const ImageF& img, const MaskF& m,
                                 const std::string& modelsDir, bool useCuda, int threads,
                                 const CancelFn& cancelled, int maxGrid, int* tilesOut) {
    std::vector<float> alpha = refineAlpha(ms, spec, img, m, modelsDir, useCuda, threads, cancelled, maxGrid, tilesOut);
    throwIfCancelled(cancelled);
    applyPost(spec, alpha, img.w, img.h, &img);
    return alpha;
}

// ---------------------------------------------------------------- paths / hashing
bool fileExists(const std::string& p) {
    std::error_code ec;
    return fs::exists(p, ec) && fs::is_regular_file(p, ec);
}

std::string alphaPath(const std::string& jobDir, int frame) {
    char b[64]; std::snprintf(b, sizeof b, "alpha.%06d.exr", frame);
    return (fs::path(jobDir) / "alpha" / b).generic_string();
}
std::string maskPath(const std::string& jobDir, int frame) {
    char b[64]; std::snprintf(b, sizeof b, "mask.%06d.exr", frame);
    return (fs::path(jobDir) / "masks" / b).generic_string();
}
std::string maskObjPath(const std::string& jobDir, int frame, int objIndex) {
    char b[80]; std::snprintf(b, sizeof b, "mask.%06d.obj%d.exr", frame, objIndex);
    return (fs::path(jobDir) / "masks" / b).generic_string();
}
std::string fgPath(const std::string& jobDir, int frame) {
    char b[64]; std::snprintf(b, sizeof b, "fg.%06d.exr", frame);
    return (fs::path(jobDir) / "fg" / b).generic_string();
}

static std::string autoOut(const Sequence& seq) {
    std::string pat = seq.pattern;
    std::string dir, file;
    auto slash = pat.find_last_of("/\\");
    if (slash == std::string::npos) { dir = "."; file = pat; }
    else { dir = pat.substr(0, slash); file = pat.substr(slash + 1); }
    std::string prefix = file;
    auto tokPos = prefix.find_first_of("#%");
    if (tokPos != std::string::npos) prefix = prefix.substr(0, tokPos);
    while (!prefix.empty() && (prefix.back() == '.' || prefix.back() == '_' || prefix.back() == '-' || prefix.back() == ' ')) prefix.pop_back();
    if (prefix.empty()) prefix = "frame";
    int pad = seq.pad > 0 ? seq.pad : 4;
    fs::path outDir = fs::path(dir) / "rotoist_matte";
    return (outDir / (prefix + "_matte." + std::string(pad, '#') + ".exr")).generic_string();
}

std::string autoOutputPattern(const Sequence& seq) {
    return autoOut(seq);
}

static void addFileIdentity(Sha256& h, const std::string& label, const std::string& path) {
    std::error_code ec;
    auto sz = fs::file_size(path, ec);
    auto mt = fs::last_write_time(path, ec);
    h.update(label + "=" + path + "|" + std::to_string((unsigned long long)sz) + "|" + std::to_string((long long)mt.time_since_epoch().count()) + "\n");
}

static void addDirIdentity(Sha256& h, const std::string& label, const fs::path& dir) {
    std::error_code ec;
    if (!fs::exists(dir, ec)) { h.update(label + "=missing\n"); return; }
    std::vector<fs::path> files;
    for (auto& de : fs::recursive_directory_iterator(dir, ec)) if (de.is_regular_file()) files.push_back(de.path());
    std::sort(files.begin(), files.end());
    for (auto& f : files) addFileIdentity(h, label, f.generic_string());
}

static std::string f2s(float v) {
    char b[64]; std::snprintf(b, sizeof b, "%.6g", (double)v); return b;
}

static std::string computeJobHash(const JobSpec& spec, const Sequence& seq, int refFrame) {
    Sha256 h;
    h.update(std::string("rotoist-job-v2|") + kRotoistVersion + "\n");
    h.update("mode=" + spec.mode + "\n");
    h.update("seq=" + seq.pattern + "|" + std::to_string(seq.first) + "|" + std::to_string(seq.last) + "|" + std::to_string(seq.step) + "\n");
    h.update("layer=" + spec.layer + "|cs=" + spec.inputColorspace + "|ocio=" + spec.inputOcioSpace + "|cfg=" + spec.ocioConfig + "\n");
    if (!spec.inputOcioSpace.empty() && !spec.ocioConfig.empty()) addFileIdentity(h, "ociocfg", spec.ocioConfig);
    for (int f : seq.frames) addFileIdentity(h, "f" + std::to_string(f), framePath(seq, f));
    if (spec.promptType == "objects") {
        h.update("prompt=objects|" + std::to_string(spec.objects.size()) + "\n");
        for (size_t k = 0; k < spec.objects.size(); ++k) {
            const ObjectSpec& o = spec.objects[k];
            h.update("obj" + std::to_string(k) + "=" + o.type + "|" + o.text + "|" + std::to_string(o.textIndex) + "|" + f2s(o.textThreshold) + "|" +
                     f2s(o.box[0]) + "," + f2s(o.box[1]) + "," + f2s(o.box[2]) + "," + f2s(o.box[3]) + "|" + o.points + "|" + o.maskFile + "\n");
            if (o.type == "maskfile" && !o.maskFile.empty()) addFileIdentity(h, "objmask" + std::to_string(k), o.maskFile);
        }
    } else {
        h.update("prompt=" + spec.promptType + "|" + spec.text + "|" + std::to_string(spec.textIndex) + "|" + f2s(spec.textThreshold) + "\n");
        h.update("box=" + f2s(spec.box[0]) + "," + f2s(spec.box[1]) + "," + f2s(spec.box[2]) + "," + f2s(spec.box[3]) + "\n");
        h.update("points=" + spec.points + "\n");
        if (!spec.maskFile.empty()) addFileIdentity(h, "maskfile", spec.maskFile);
    }
    h.update("ref=" + std::to_string(refFrame) + "|track=" + (spec.track ? "1" : "0") + "\n");
    // subject-hint post-keying hole patch (selection-vs-CK holes -> SAM 3.1 + ViTMatte object matte)
    if (spec.promptType == "fg_hint") h.update("fg_hint_ck_hole_patch=1\n");
    h.update("refiner=" + spec.refiner + "|" + spec.vitmatteModel + "|" + f2s(spec.trimapErode) + "|" + f2s(spec.trimapDilate) + "|" +
             f2s(spec.vitmattePad) + "|hair=" + (spec.hairPass ? "1" : "0") + "|guide=" + (spec.guide ? "1" : "0") + "\n");
    h.update("post=" + f2s(spec.feather) + "|" + f2s(spec.growShrinkPx) + "|" + f2s(spec.black) + "|" + f2s(spec.white) + "|" + f2s(spec.gamma) + "|" +
             (spec.binarize ? "1" : "0") + "|" + f2s(spec.binarizeThr) + "|guided=" + std::to_string(spec.guidedRadius) + "," + f2s(spec.guidedEps) +
             "|clean=" + std::to_string(spec.sprinkles) + "," + std::to_string(spec.fillHoles) + "|temporal=" + f2s(spec.temporalSmooth) + "\n");
    if (refinerNeedsCk(spec)) {
        h.update("ck=" + f2s(spec.ckHintQuality) + "|carry=" + (spec.ckCarryHint ? "1" : "0") + "|" + f2s(spec.ckCarryQuality) + "|win=" + std::to_string(spec.ckWindow) +
                 "|lowvram=" + std::to_string(spec.ckLowVram) + "|scale=" + f2s(spec.ckModelScale) +
                 "|despill=" + f2s(spec.ckDespill) + "|cutout=" + (spec.outputMode == "cutout" ? "1" : "0") + "\n");
        h.update("ckbackend=" + spec.ckBackend + "|" + spec.ckPython + "|" + spec.ckWorker + "\n");
        addFileIdentity(h, "ckworker", spec.ckWorker);
        addFileIdentity(h, "ckweights", spec.ckBackend + "/weights/corridorkey_v2.safetensors");
        addFileIdentity(h, "ckstats", spec.ckBackend + "/weights/foundation_stats.safetensors");
        addFileIdentity(h, "ckmoge", spec.ckBackend + "/vfms/moge/model.pt");
        addFileIdentity(h, "ckrvm", spec.ckBackend + "/vfms/rvm/pretrain_rvm_small16_256_204031069.npz");
        addDirIdentity(h, "ckcradio", fs::path(spec.ckBackend) / "vfms" / "cradio");
    }
    // model identity
    addDirIdentity(h, "sam31", fs::path(spec.modelsDir) / "sam31" / "onnx");
    addDirIdentity(h, "sam3", fs::path(spec.modelsDir) / "sam3");
    addDirIdentity(h, "vitmatte", fs::path(spec.modelsDir) / "vitmatte");
    addDirIdentity(h, "birefnet", fs::path(spec.modelsDir) / "birefnet");
    return h.hex();
}

std::string diffKey(const JobSpec& spec) {
    Sha256 h;
    h.update("out=" + spec.outputPattern + "|mode=" + spec.outputMode + "|bits=" + std::to_string(spec.bitDepth) + "|exr=" + spec.exrCompression + "|ch=" + spec.matteChannel +
             "|off=" + std::to_string(spec.frameOffset) + "|ow=" + (spec.overwrite ? "1" : "0"));
    return h.hex().substr(0, 16);
}

ResolvedJob resolveJob(const JobSpec& specIn) {
    ResolvedJob rj;
    rj.spec = specIn;
    JobSpec& spec = rj.spec;
    if (spec.mode != "sequence") throw std::runtime_error("resolveJob: not a sequence job");
    if (spec.sequence.empty()) throw std::runtime_error("Sequence is empty (set the Sequence folder or pattern in the Input tab, or switch Source to Source clip)");
    if (spec.promptType == "maskclip") throw std::runtime_error("Prompt 'Mask clip' needs Source clip mode; use Prompt 'Mask file' for sequence mode");

    // multi-object prompt: parsed and validated here
    spec.objects.clear();
    if (!trim(spec.objectsSpec).empty()) {
        spec.objects = parseObjects(spec.objectsSpec);
        if (spec.objects.empty()) throw std::runtime_error("Objects: no object lines found (use text:/box:/points:/mask:)");
        for (size_t k = 0; k < spec.objects.size(); ++k) {
            const ObjectSpec& o = spec.objects[k];
            if (o.type == "maskfile" && !fileExists(o.maskFile))
                throw std::runtime_error("Objects object " + std::to_string(k + 1) + ": mask file not found: " + o.maskFile);
            if (o.type == "points") parsePoints(o.points, 1000, 1000);   // validates syntax early
        }
        spec.promptType = "objects";
    }

    const bool useCk = refinerNeedsCk(spec);
    if (spec.promptType == "none") {
        if (spec.refiner != "corridorkey")
            throw std::runtime_error("Prompt 'None (CK green screen)' needs Refiner mode = CorridorKey (it runs CorridorKey without hints)");
    } else if (spec.promptType == "autohint") {
        if (spec.refiner != "corridorkey")
            throw std::runtime_error("Prompt 'Auto chroma hint' needs Refiner mode = CorridorKey (automatic chroma hint is only for CorridorKey screen keying)");
    } else if (spec.promptType == "fg_hint") {
        if (spec.refiner != "corridorkey")
            throw std::runtime_error("Prompt 'Foreground hint' needs Refiner mode = CorridorKey (per-frame foreground hint is only for CorridorKey screen keying)");
    } else if (spec.promptType == "objects") {
        // validated above
    } else {
        if (spec.promptType == "text" && spec.text.empty()) throw std::runtime_error("Text prompt is empty");
        if (spec.promptType == "box" && !(spec.box[2] > spec.box[0] && spec.box[3] > spec.box[1])) throw std::runtime_error("Box prompt is empty (set Box x1/y1/x2/y2, normalized 0..1)");
        if (spec.promptType == "points" && spec.points.find_first_not_of(" \t\r\n") == std::string::npos) throw std::runtime_error("Points prompt is empty (format: 'x,y,+; x,y,-' normalized 0..1)");
        if (spec.promptType == "maskfile") { if (spec.maskFile.empty()) throw std::runtime_error("Mask file prompt: no file set"); if (!fileExists(spec.maskFile)) throw std::runtime_error("Mask file not found: " + spec.maskFile); }
        if (spec.promptType == "fg_hint" && !spec.maskFile.empty() && !fileExists(spec.maskFile)) throw std::runtime_error("Foreground reflection protection mask not found: " + spec.maskFile);
    }
    if (!spec.inputOcioSpace.empty()) {
        OcioConfigInfo oi = ocioInspect(spec.ocioConfig);
        if (!oi.ok) throw std::runtime_error("OCIO: " + oi.error);
        bool found = false;
        for (auto& s : oi.spaces) if (s == spec.inputOcioSpace) { found = true; break; }
        if (!found && spec.inputOcioSpace != "scene_linear")
            throw std::runtime_error("OCIO: unknown color space '" + spec.inputOcioSpace + "' in config (" + std::to_string(oi.spaces.size()) + " spaces; use e.g. 'ACEScct', 'ACEScg' ...)");
    }
    if (useCk) {
        std::error_code ec;
        if (spec.ckBackend.empty() || !fs::is_directory(spec.ckBackend, ec) || !fileExists(spec.ckBackend + "/corridorkey/runtime.py"))
            throw std::runtime_error("CorridorKey backend not found: " + (spec.ckBackend.empty() ? std::string("(not set)") : spec.ckBackend) + " — set 'Backend folder' or use the menu Rotoist > Set CorridorKey backend...");
        if (spec.ckPython.empty() || !fileExists(spec.ckPython))
            throw std::runtime_error("CorridorKey python not found: " + (spec.ckPython.empty() ? std::string("(not set)") : spec.ckPython) + " — expected <backend>/_conda/envs/corridorkey/python.exe");
        if (spec.ckWorker.empty() || !fileExists(spec.ckWorker))
            throw std::runtime_error("CorridorKey worker script not found: " + (spec.ckWorker.empty() ? std::string("(not set)") : spec.ckWorker));
    }

    int first = spec.customRange ? spec.first : INT32_MIN;
    int last = spec.customRange ? spec.last : INT32_MAX;
    int step = std::max(1, spec.step);
    if (spec.customRange && last < first) throw std::runtime_error("Range: Last < First");
    rj.seq = resolveSequence(spec.sequence, first, last, step);
    if (rj.seq.frames.empty()) throw std::runtime_error("No frames in the resolved range");
    for (int f : rj.seq.frames) {
        std::string p = framePath(rj.seq, f);
        if (!fileExists(p)) throw std::runtime_error("Missing source frame " + std::to_string(f) + ": " + p);
    }
    const auto& fr = rj.seq.frames;
    int want = spec.refFrame == 0 ? fr.front() : spec.refFrame;
    if (want <= fr.front()) { rj.refFrame = fr.front(); rj.refIdx = 0; }
    else if (want >= fr.back()) { rj.refFrame = fr.back(); rj.refIdx = (int)fr.size() - 1; }
    else {
        auto it = std::lower_bound(fr.begin(), fr.end(), want);
        int idx = (int)(it - fr.begin());
        if (*it == want) rj.refIdx = idx;
        else rj.refIdx = (want - fr[idx - 1] <= fr[idx] - want) ? idx - 1 : idx;
        rj.refFrame = fr[rj.refIdx];
    }
    rj.outPattern = spec.outputPattern.empty() ? autoOut(rj.seq) : outputPattern(spec.outputPattern, rj.seq, "matte");
    rj.jobHash = computeJobHash(spec, rj.seq, rj.refFrame);
    rj.jobDir = (fs::path(spec.cacheRoot) / "jobs" / rj.jobHash.substr(0, 16)).generic_string();
    return rj;
}

int clearJobsCache(const std::string& cacheRoot) {
    std::error_code ec;
    fs::path jobs = fs::path(cacheRoot) / "jobs";
    if (!fs::exists(jobs, ec)) return 0;
    int n = 0;
    for (auto& de : fs::directory_iterator(jobs, ec)) if (de.is_directory(ec)) n++;
    fs::remove_all(jobs, ec);
    return n;
}

// ---------------------------------------------------------------- job runner
static std::string stampNow() {
    std::time_t t = std::time(nullptr);
    std::tm tm{};
#ifdef _WIN32
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    char b[32];
    std::strftime(b, sizeof b, "%Y-%m-%d %H:%M:%S", &tm);
    return b;
}

static void appendJobLog(const std::string& jobDir, const std::string& line) {
    static std::mutex mu;
    std::lock_guard<std::mutex> lk(mu);
    std::ofstream f(jobDir + "/log.txt", std::ios::app);
    if (f) f << stampNow() << "  " << line << "\n";
}

static std::string jsonEsc(const std::string& s) {
    std::string o;
    for (char c : s) {
        switch (c) {
            case '"': o += "\\\""; break;
            case '\\': o += "\\\\"; break;
            case '\n': o += "\\n"; break;
            case '\r': o += "\\r"; break;
            case '\t': o += "\\t"; break;
            default: if ((unsigned char)c < 0x20) { char b[8]; std::snprintf(b, sizeof b, "\\u%04x", c); o += b; } else o += c;
        }
    }
    return o;
}

static void writeManifest(const ResolvedJob& rj, const JobResult& res, const std::string& status, const std::string& error) {
    const JobSpec& s = rj.spec;
    std::ofstream f(rj.jobDir + "/manifest.json", std::ios::out | std::ios::trunc);
    if (!f) return;
    f << "{\n";
    f << "  \"tool\": \"Rotoist\", \"version\": \"" << kRotoistVersion << "\",\n";
    f << "  \"job_hash\": \"" << rj.jobHash << "\",\n";
    f << "  \"job_dir\": \"" << jsonEsc(rj.jobDir) << "\",\n";
    f << "  \"updated\": \"" << stampNow() << "\",\n";
    f << "  \"status\": \"" << jsonEsc(status) << "\",\n";
    if (!error.empty()) f << "  \"error\": \"" << jsonEsc(error) << "\",\n";
    f << "  \"mode\": \"" << jsonEsc(s.mode) << "\",\n";
    f << "  \"sequence\": \"" << jsonEsc(rj.seq.pattern) << "\",\n";
    f << "  \"frames\": [";
    for (size_t i = 0; i < rj.seq.frames.size(); ++i) f << (i ? ", " : "") << rj.seq.frames[i];
    f << "],\n";
    f << "  \"ref_frame\": " << rj.refFrame << ",\n";
    f << "  \"color\": {\"input_colorspace\": \"" << jsonEsc(s.inputColorspace) << "\", \"ocio_space\": \"" << jsonEsc(s.inputOcioSpace) << "\", \"ocio_config\": \"" << jsonEsc(s.ocioConfig) << "\"},\n";
    f << "  \"prompt\": {\"type\": \"" << jsonEsc(s.promptType) << "\", \"text\": \"" << jsonEsc(s.text) << "\", \"text_index\": " << s.textIndex
      << ", \"text_threshold\": " << s.textThreshold << ", \"mask_file\": \"" << jsonEsc(s.maskFile) << "\", \"objects\": " << s.objects.size();
    if (!s.objects.empty()) {
        f << ", \"object_list\": [";
        for (size_t k = 0; k < s.objects.size(); ++k) {
            const ObjectSpec& o = s.objects[k];
            f << (k ? ", " : "") << "{\"type\": \"" << jsonEsc(o.type) << "\"";
            if (o.type == "text") f << ", \"text\": \"" << jsonEsc(o.text) << "\", \"idx\": " << o.textIndex << ", \"thr\": " << o.textThreshold;
            if (o.type == "box") f << ", \"box\": [" << o.box[0] << ", " << o.box[1] << ", " << o.box[2] << ", " << o.box[3] << "]";
            if (o.type == "points") f << ", \"points\": \"" << jsonEsc(o.points) << "\"";
            if (o.type == "maskfile") f << ", \"mask_file\": \"" << jsonEsc(o.maskFile) << "\"";
            f << "}";
        }
        f << "]";
    }
    f << "},\n";
    f << "  \"track\": " << (s.track ? "true" : "false") << ",\n";
    f << "  \"refiner\": {\"mode\": \"" << jsonEsc(s.refiner) << "\", \"vitmatte_model\": \"" << jsonEsc(s.vitmatteModel) << "\", \"trimap_erode\": " << s.trimapErode
      << ", \"trimap_dilate\": " << s.trimapDilate << ", \"vitmatte_pad\": " << s.vitmattePad << ", \"hair_pass\": " << (s.hairPass ? "true" : "false")
      << ", \"guide\": " << (s.guide ? "true" : "false") << "},\n";
    f << "  \"post\": {\"feather\": " << s.feather << ", \"grow_shrink\": " << s.growShrinkPx << ", \"black\": " << s.black << ", \"white\": " << s.white
      << ", \"gamma\": " << s.gamma << ", \"binarize\": " << (s.binarize ? "true" : "false") << ", \"binarize_threshold\": " << s.binarizeThr
      << ", \"guided_radius\": " << s.guidedRadius << ", \"guided_eps\": " << s.guidedEps << ", \"sprinkles\": " << s.sprinkles
      << ", \"fill_holes\": " << s.fillHoles << ", \"temporal_smooth\": " << s.temporalSmooth << "},\n";
    f << "  \"output\": {\"pattern\": \"" << jsonEsc(rj.outPattern) << "\", \"mode\": \"" << jsonEsc(s.outputMode) << "\", \"bit_depth\": " << s.bitDepth
      << ", \"exr_compression\": \"" << jsonEsc(s.exrCompression) << "\", \"matte_channel\": \"" << jsonEsc(s.matteChannel)
      << "\", \"frame_offset\": " << s.frameOffset << ", \"overwrite\": " << (s.overwrite ? "true" : "false") << "},\n";
    if (res.ckUsed) {
        f << "  \"corridorkey\": {\"backend\": \"" << jsonEsc(s.ckBackend) << "\", \"hint_quality\": " << s.ckHintQuality << ", \"carry_hint\": " << (s.ckCarryHint ? "true" : "false")
          << ", \"hint_frames\": " << (s.promptType == "none" ? "false" : "true") << ", \"hint_from\": \"" << (s.promptType == "autohint" ? "auto-chroma" : (s.promptType == "fg_hint" ? "foreground" : (s.refiner == "vitmatte_ck" ? "vitmatte" : (s.promptType == "none" ? "none" : "sam-mask")))) << "\""
          << ", \"despill\": " << s.ckDespill << ", \"cutout\": " << (res.ckCutout ? "true" : "false")
          << ", \"elapsed_s\": " << res.ckElapsedS << ", \"load_ms\": " << res.ckLoadMs << ", \"peak_alloc_mb\": " << res.ckPeakAllocMB
          << ", \"peak_reserved_mb\": " << res.ckPeakReservedMB << ", \"hann_chunk\": " << res.ckChunk << ", \"hann_stride\": " << res.ckStride
          << ", \"low_vram\": " << (res.ckLowVram ? "true" : "false") << ", \"ck_frames\": " << res.ckFrames << "},\n";
    }
    f << "  \"result\": {\"ok\": " << (res.ok ? "true" : "false") << ", \"cancelled\": " << (res.cancelled ? "true" : "false")
      << ", \"objects\": " << res.objects
      << ", \"frames_computed\": " << res.framesComputed << ", \"frames_cached\": " << res.framesCached
      << ", \"mask_ms\": " << std::fixed << std::setprecision(1) << res.maskMs << ", \"refine_ms\": " << res.refineMs << ", \"export_ms\": " << res.exportMs << ", \"total_ms\": " << res.totalMs << "}\n";
    f << "}\n";
}

static void writeAtomicFile(const std::string& path, const std::function<void(const std::string&)>& writer) {
    fs::path p(path);
    fs::create_directories(p.parent_path());
    std::string tmp = (p.parent_path() / (p.stem().string() + ".tmp.exr")).generic_string();
    std::error_code ec;
    fs::remove(tmp, ec);
    try {
        writer(tmp);
    } catch (...) {
        std::error_code ec2;
        fs::remove(tmp, ec2);
        throw;
    }
    fs::remove(path, ec);
    fs::rename(tmp, path, ec);
    if (ec) {
        std::error_code ec2;
        fs::remove(tmp, ec2);
        throw std::runtime_error("cannot finalize cache file " + path + ": " + ec.message());
    }
}

static void writeAtomicGrayOpts(const std::string& path, int w, int h, const std::vector<float>& data, const WriteOptions& wo) {
    writeAtomicFile(path, [&](const std::string& tmp) { writeGray(tmp, w, h, data, wo); });
}
static void writeAtomicGray(const std::string& path, int w, int h, const std::vector<float>& data) {
    WriteOptions wo; wo.bits = 32;
    writeAtomicGrayOpts(path, w, h, data, wo);
}
static void writeAtomicRgbImage(const std::string& path, int w, int h, const std::vector<float>& rgb, const WriteOptions& wo) {
    writeAtomicFile(path, [&](const std::string& tmp) { writeRgbImage(tmp, w, h, rgb, wo); });
}

// ---------------------------------------------------------------- CorridorKey staging helpers
static ImageF expandToFullFrame(const ImageF& in) {
    int fw = std::max(in.full_w, in.w), fh = std::max(in.full_h, in.h);
    int ox = in.data_x - in.full_x, oy = in.data_y - in.full_y;
    if (fw == in.w && fh == in.h && ox == 0 && oy == 0) return in;
    ImageF out = in;
    out.w = fw; out.h = fh; out.data_x = in.full_x; out.data_y = in.full_y; out.full_w = fw; out.full_h = fh;
    out.rgb.assign((size_t)fw * fh * 3, 0.0f);
    for (int y = 0; y < in.h; ++y) {
        int dy = y + oy;
        if (dy < 0 || dy >= fh) continue;
        for (int x = 0; x < in.w; ++x) {
            int dx = x + ox;
            if (dx < 0 || dx >= fw) continue;
            for (int c = 0; c < 3; ++c) out.rgb[((size_t)dy * fw + dx) * 3 + c] = in.rgb[((size_t)y * in.w + x) * 3 + c];
        }
    }
    return out;
}

static constexpr int kCkPlateStageVersion = 2;
static constexpr int kCkHintStageVersion = 3;
static constexpr int kHintTileMaxGrid = 4;   // caps full-res hint tiling; context hair pass is a single coarse window

static void writeStagingMarker(const std::string& dir, int n) {
    std::ofstream f((fs::path(dir) / ".done").generic_string());
    f << n << "\n";
}
static bool readStageVersion(const std::string& dir, int& version) {
    std::ifstream f((fs::path(dir) / ".stage_version").generic_string());
    version = -1;
    return bool(f >> version);
}
static void prepareStageDir(const std::string& dir, int version, const std::string& label,
                            const std::function<void(const std::string&)>& log) {
    int have = -1;
    if (readStageVersion(dir, have) && have == version) {
        std::error_code ec;
        fs::create_directories(dir, ec);
        return;
    }
    std::error_code ec;
    bool hadFiles = false;
    if (fs::exists(dir, ec)) {
        for (fs::directory_iterator it(dir, ec), end; !ec && it != end; it.increment(ec)) {
            if (it->path().filename().string() != ".stage_version") { hadFiles = true; break; }
        }
    }
    if (hadFiles) {
        log(label + ": staging cache format changed - resetting partial cache");
        fs::remove_all(dir, ec);
    }
    fs::create_directories(dir, ec);
    std::ofstream vf((fs::path(dir) / ".stage_version").generic_string());
    vf << version << "\n";
}
static bool stagingComplete(const std::string& dir, const std::string& prefix, int n, int version) {
    int haveVer = -1;
    if (!readStageVersion(dir, haveVer) || haveVer != version) return false;
    std::ifstream f((fs::path(dir) / ".done").generic_string());
    int have = -1;
    if (!(f >> have) || have != n) return false;
    for (int i = 0; i < n; ++i) {
        char b[64]; std::snprintf(b, sizeof b, "%s.%06d.exr", prefix.c_str(), i);
        if (!fileExists((fs::path(dir) / b).generic_string())) return false;
    }
    return true;
}

static void stageCkPlates(const ResolvedJob& rj, const ReadOptions& ro,
                          const std::function<void(const std::string&, double)>& report,
                          const std::function<void(const std::string&)>& log,
                          const CancelFn& cancelled) {
    const int N = (int)rj.seq.frames.size();
    const std::string dir = (fs::path(rj.jobDir) / "ck" / "plate").generic_string();
    if (stagingComplete(dir, "plate", N, kCkPlateStageVersion)) {
        log("CorridorKey staging: plate frames already staged");
        report("CorridorKey: plate frames already staged", 1.0);
        return;
    }
    prepareStageDir(dir, kCkPlateStageVersion, "CorridorKey plates", log);
    int reused = 0, computed = 0;
    for (int i = 0; i < N; ++i) {
        throwIfCancelled(cancelled);
        char b[64]; std::snprintf(b, sizeof b, "plate.%06d.exr", i);
        const std::string path = (fs::path(dir) / b).generic_string();
        if (fileExists(path)) {
            ++reused;
            report("CorridorKey: plate frame " + std::to_string(i + 1) + "/" + std::to_string(N) + " cached", (double)(i + 1) / (double)N);
            continue;
        }
        report("CorridorKey: staging plate " + std::to_string(i + 1) + "/" + std::to_string(N), (double)i / (double)N);
        ImageF lin = expandToFullFrame(readImageLinear(framePath(rj.seq, rj.seq.frames[i]), ro));
        throwIfCancelled(cancelled);
        writeAtomicRgbImage(path, lin.w, lin.h, lin.rgb, WriteOptions{});
        ++computed;
        report("CorridorKey: plate frame " + std::to_string(i + 1) + "/" + std::to_string(N) + " ready", (double)(i + 1) / (double)N);
    }
    writeStagingMarker(dir, N);
    log("CorridorKey staging: plate frames ready (" + std::to_string(computed) + " computed, " + std::to_string(reused) + " reused)");
}

static void stageCkHints(const ResolvedJob& rj, const JobSpec& spec, ModelSet& ms, const ReadOptions& ro,
                         const std::function<void(const std::string&, double)>& report,
                         const std::function<void(const std::string&)>& log,
                         const CancelFn& cancelled) {
    const int N = (int)rj.seq.frames.size();
    const std::string dir = (fs::path(rj.jobDir) / "ck" / "hint").generic_string();
    const bool fromVit = (spec.refiner == "vitmatte_ck");
    const std::string label = fromVit ? "CorridorKey hint (ViTMatte)" : "CorridorKey hint (SAM mask)";
    if (stagingComplete(dir, "hint", N, kCkHintStageVersion)) {
        log("CorridorKey staging: hint frames already staged");
        report(label + ": hint frames already staged", 1.0);
        return;
    }
    prepareStageDir(dir, kCkHintStageVersion, "CorridorKey hints", log);
    int reused = 0, computed = 0;
    for (int i = 0; i < N; ++i) {
        throwIfCancelled(cancelled);
        const int f = rj.seq.frames[i];
        char b[64]; std::snprintf(b, sizeof b, "hint.%06d.exr", i);
        const std::string path = (fs::path(dir) / b).generic_string();
        const std::string status = label + ": frame " + std::to_string(f) + " (" + std::to_string(i + 1) + "/" + std::to_string(N) + ")";
        if (fileExists(path)) {
            ++reused;
            report(status + " cached", (double)(i + 1) / (double)N);
            continue;
        }
        report(status, (double)i / (double)N);
        const double tFrame = nowMs();
        ImageF meta = readImageInfo(framePath(rj.seq, f));
        const int fullW = std::max(meta.full_w, meta.w), fullH = std::max(meta.full_h, meta.h);
        const int ox = meta.data_x - meta.full_x, oy = meta.data_y - meta.full_y;
        MaskF m; int mw = 0, mh = 0;
        m.a = readGrayRaw(maskPath(rj.jobDir, f), &mw, &mh); m.w = mw; m.h = mh;
        std::vector<float> vals; int w = 0, h = 0;
        int tiles = 0;
        if (fromVit) {
            ImageF img = readImage(framePath(rj.seq, f), ro);
            throwIfCancelled(cancelled);
            if (img.w != m.w || img.h != m.h) throw std::runtime_error("mask cache size mismatch at frame " + std::to_string(f));
            vals = refineAlpha(ms, spec, img, m, spec.modelsDir, spec.useCuda, spec.threads,
                               cancelled, kHintTileMaxGrid, &tiles);
            w = img.w; h = img.h;
        } else {
            if (mw != meta.w || mh != meta.h) throw std::runtime_error("mask cache size mismatch at frame " + std::to_string(f));
            vals = m.a; w = mw; h = mh;
            // Rough foreground hint for CorridorKey keying: fill enclosed background holes (up to 5% of the frame)
            // such as a blue/green screen reflection on a door/set surface that the colour mask or SAM tracker
            // punched into foreground. Actual screen background touches the border (or is larger) and is untouched.
            if (spec.promptType == "maskfile" && w > 0 && h > 0) {
                const int holeCap = std::max(1, (int)(0.05 * (double)w * (double)h));
                cleanComponents(vals, w, h, 0, holeCap);
            }
        }
        throwIfCancelled(cancelled);
        std::vector<float> out;
        if (w == fullW && h == fullH && ox == 0 && oy == 0) {
            out = std::move(vals);
        } else {
            out.assign((size_t)fullW * fullH, 0.0f);
            for (int y = 0; y < h; ++y) {
                int dy = y + oy; if (dy < 0 || dy >= fullH) continue;
                for (int x = 0; x < w; ++x) {
                    int dx = x + ox; if (dx < 0 || dx >= fullW) continue;
                    out[(size_t)dy * fullW + dx] = clamp01(vals[(size_t)y * w + x]);
                }
            }
        }
        WriteOptions wo; wo.bits = 16; wo.gray_channel = "Y";
        writeAtomicGrayOpts(path, fullW, fullH, out, wo);
        ++computed;
        char lb[220];
        std::snprintf(lb, sizeof lb, "%s: frame %d done in %.1f s (%d tile%s)", label.c_str(), f, (nowMs() - tFrame) / 1000.0,
                      tiles, tiles == 1 ? "" : "s");
        log(lb);
        report(status + " done", (double)(i + 1) / (double)N);
    }
    writeStagingMarker(dir, N);
    log("CorridorKey staging: hint frames ready (" + std::to_string(computed) + " computed, " + std::to_string(reused) + " reused)");
}

// Automated chroma hint: per-frame rough foreground matte (1 = keep/non-screen, 0 = blue/green screen) derived from
// the staged plate frames with the shared chroma detector. Frames without a detected screen get an all-foreground hint.
static void stageAutoChromaHints(const ResolvedJob& rj, const JobSpec& spec, const ReadOptions& ro,
                                 const std::function<void(const std::string&, double)>& report,
                                 const std::function<void(const std::string&)>& log,
                                 const CancelFn& cancelled) {
    (void)spec; (void)ro;
    const int N = (int)rj.seq.frames.size();
    const std::string dir = (fs::path(rj.jobDir) / "ck" / "hint").generic_string();
    if (stagingComplete(dir, "hint", N, kCkHintStageVersion)) {
        log("CorridorKey staging: auto chroma hint frames already staged");
        report("Auto chroma hint: frames already staged", 1.0);
        return;
    }
    prepareStageDir(dir, kCkHintStageVersion, "CorridorKey auto chroma hints", log);
    const std::string plateDir = (fs::path(rj.jobDir) / "ck" / "plate").generic_string();
    int nDet = 0, reused = 0, computed = 0;
    for (int i = 0; i < N; ++i) {
        throwIfCancelled(cancelled);
        char b[64]; std::snprintf(b, sizeof b, "hint.%06d.exr", i);
        const std::string path = (fs::path(dir) / b).generic_string();
        if (fileExists(path)) {
            ++reused;
            report("Auto chroma hint: frame " + std::to_string(rj.seq.frames[(size_t)i]) + " cached (" + std::to_string(i + 1) + "/" + std::to_string(N) + ")", (double)(i + 1) / (double)N);
            continue;
        }
        report("Auto chroma hint: frame " + std::to_string(rj.seq.frames[(size_t)i]) + " (" + std::to_string(i + 1) + "/" + std::to_string(N) + ")", (double)i / (double)N);
        char pb[64]; std::snprintf(pb, sizeof pb, "plate.%06d.exr", i);
        const std::string pp = (fs::path(plateDir) / pb).generic_string();
        ImageF img = readImage(pp, ReadOptions{});   // staged plate is scene-linear EXR -> readImage gives display sRGB
        throwIfCancelled(cancelled);
        std::vector<float> hint;
        ChromaInfo ci = buildChromaHint(img.rgb.data(), img.w, img.h, hint);
        throwIfCancelled(cancelled);
        if (ci.detected) ++nDet;
        if (i == 0 || ci.detected) {
            char lb[160];
            std::snprintf(lb, sizeof lb, "auto chroma hint frame %d: %s%s", rj.seq.frames[(size_t)i],
                          ci.detected ? ("key=" + ci.key + " coverage=" + std::to_string((int)std::lround(ci.fraction * 100.0)) + "%").c_str() : "no screen (all foreground hint)",
                          "");
            log(lb);
        }
        WriteOptions wo; wo.bits = 16; wo.gray_channel = "Y";
        writeAtomicGrayOpts(path, img.w, img.h, hint, wo);
        ++computed;
        report("Auto chroma hint: frame " + std::to_string(rj.seq.frames[(size_t)i]) + " done (" + std::to_string(i + 1) + "/" + std::to_string(N) + ")", (double)(i + 1) / (double)N);
    }
    log("auto chroma hint: " + std::to_string(nDet) + "/" + std::to_string(N) + " frame(s) with a detected screen colour (" +
        std::to_string(computed) + " computed, " + std::to_string(reused) + " reused)");
    writeStagingMarker(dir, N);
}

// Per-frame rough FULL-FOREGROUND hint for CorridorKey keying: base = the per-frame chroma screen foreground (all
// coherent screen-coloured components are background), optionally unioned with a SAM-tracked reflection-protection
// mask (small foreground object/reflection region verified on the seed frame) so blue/green reflections on a door or
// set stay foreground while real screen gaps stay background. No full-foreground mask tracking: a full-foreground
// mask is not a single object and SAM 3.1 tracking loses it across the shot (empty hints).
static void stageForegroundHints(const ResolvedJob& rj, const JobSpec& spec, const ReadOptions& ro,
                                 const std::function<void(const std::string&, double)>& report,
                                 const std::function<void(const std::string&)>& log,
                                 const CancelFn& cancelled) {
    (void)spec; (void)ro;
    const int N = (int)rj.seq.frames.size();
    const std::string dir = (fs::path(rj.jobDir) / "ck" / "hint").generic_string();
    if (stagingComplete(dir, "hint", N, kCkHintStageVersion)) {
        log("CorridorKey staging: foreground hint frames already staged");
        report("Foreground hint: frames already staged", 1.0);
        return;
    }
    prepareStageDir(dir, kCkHintStageVersion, "CorridorKey foreground hints", log);
    const std::string plateDir = (fs::path(rj.jobDir) / "ck" / "plate").generic_string();
    int nDet = 0, reused = 0, computed = 0;
    for (int i = 0; i < N; ++i) {
        throwIfCancelled(cancelled);
        char b[64]; std::snprintf(b, sizeof b, "hint.%06d.exr", i);
        const std::string path = (fs::path(dir) / b).generic_string();
        if (fileExists(path)) {
            ++reused;
            report("Foreground hint: frame " + std::to_string(rj.seq.frames[(size_t)i]) + " cached (" + std::to_string(i + 1) + "/" + std::to_string(N) + ")", (double)(i + 1) / (double)N);
            continue;
        }
        report("Foreground hint: frame " + std::to_string(rj.seq.frames[(size_t)i]) + " (" + std::to_string(i + 1) + "/" + std::to_string(N) + ")", (double)i / (double)N);
        char pb[64]; std::snprintf(pb, sizeof pb, "plate.%06d.exr", i);
        const std::string pp = (fs::path(plateDir) / pb).generic_string();
        ImageF img = readImage(pp, ReadOptions{});   // staged plate is scene-linear EXR -> readImage gives display sRGB
        throwIfCancelled(cancelled);
        std::vector<float> hint;
        std::vector<float> protect;
        if (!spec.maskFile.empty()) {
            int mw = 0, mh = 0;
            const std::string mp = maskPath(rj.jobDir, rj.seq.frames[(size_t)i]);
            if (fileExists(mp)) {
                protect = readGrayRaw(mp, &mw, &mh);
                if (mw != img.w || mh != img.h) protect.clear();
            }
        }
        ChromaInfo ci = buildForegroundHint(img.rgb.data(), img.w, img.h, hint, protect.empty() ? nullptr : &protect);
        throwIfCancelled(cancelled);
        if (ci.detected) ++nDet;
        double protFrac = 0.0;
        if (!protect.empty()) {
            size_t pc = 0;
            for (float v : protect) if (v > 0.5f) ++pc;
            protFrac = (double)pc / (double)protect.size();
        }
        {
            char lb[260];
            if (ci.detected) {
                std::snprintf(lb, sizeof lb, "foreground hint frame %d: key=%s screen coverage=%d%% (reflection protection %s %.2f%% of frame)",
                              rj.seq.frames[(size_t)i], ci.key.c_str(), (int)std::lround(ci.fraction * 100.0),
                              protect.empty() ? "none" : "tracked mask", protFrac * 100.0);
            } else {
                std::snprintf(lb, sizeof lb, "foreground hint frame %d: no screen (all-foreground hint; reflection protection %s %.2f%%)",
                              rj.seq.frames[(size_t)i], protect.empty() ? "none" : "tracked mask", protFrac * 100.0);
            }
            log(lb);
        }
        WriteOptions wo; wo.bits = 16; wo.gray_channel = "Y";
        writeAtomicGrayOpts(path, img.w, img.h, hint, wo);
        ++computed;
        report("Foreground hint: frame " + std::to_string(rj.seq.frames[(size_t)i]) + " done (" + std::to_string(i + 1) + "/" + std::to_string(N) + ")", (double)(i + 1) / (double)N);
    }
    log("foreground hint: " + std::to_string(nDet) + "/" + std::to_string(N) + " frame(s) with a detected screen colour (" +
        std::to_string(computed) + " computed, " + std::to_string(reused) + " reused)");
    writeStagingMarker(dir, N);
}

// System-wide GPU memory in MB via NVML (nvml.dll ships with the NVIDIA driver). NOTE: cudaMemGetInfo inside a
// Nuke process did not see other processes' VRAM on this WDDM system, so NVML is used. Returns false when unavailable.
static bool gpuMemInfoMB(double& freeMB, double& totalMB) {
#ifdef _WIN32
    typedef int (*NvmlInitFn)();
    struct NvmlMem { unsigned long long total, free, used; };
    typedef int (*NvmlHandleFn)(unsigned int, void**);
    typedef int (*NvmlMemFn)(void*, NvmlMem*);
    static std::mutex mu;
    static bool tried = false;
    static void* dev = nullptr;
    static NvmlMemFn memFn = nullptr;
    {
        std::lock_guard<std::mutex> lk(mu);
        if (!tried) {
            tried = true;
            HMODULE h = LoadLibraryW(L"nvml.dll");
            if (!h) h = LoadLibraryW(L"C:\\Program Files\\NVIDIA Corporation\\NVSMI\\nvml.dll");
            if (h) {
                auto init = (NvmlInitFn)(void*)GetProcAddress(h, "nvmlInit_v2");
                auto getHandle = (NvmlHandleFn)(void*)GetProcAddress(h, "nvmlDeviceGetHandleByIndex_v2");
                memFn = (NvmlMemFn)(void*)GetProcAddress(h, "nvmlDeviceGetMemoryInfo");
                if (init && getHandle && memFn && init() == 0) {
                    void* d = nullptr;
                    if (getHandle(0, &d) == 0) dev = d;
                }
                if (!dev) memFn = nullptr;
            }
        }
    }
    NvmlMemFn fn = memFn;
    void* d = dev;
    if (fn && d) {
        NvmlMem m{};
        if (fn(d, &m) == 0 && m.total > 0) {
            freeMB = (double)m.free / 1048576.0;
            totalMB = (double)m.total / 1048576.0;
            return true;
        }
    }
#endif
    return false;
}

// The persistent CorridorKey worker keeps its model (~7-8 GB reserved) resident between jobs. Before loading the
// in-process ONNX Runtime models for a CK job, check free VRAM (NVML) and shut the idle worker down when they would
// not fit together (it is respawned + reloaded automatically for the CorridorKey stage).
static double estimateOrtNeedMB(const JobSpec& spec, int nFrames) {
    const bool vit = (spec.refiner == "vitmatte" || spec.refiner == "vitmatte_ck");
    bool textPrompt = (spec.promptType == "text");
    bool interactive = (spec.promptType == "box" || spec.promptType == "points");
    if (spec.promptType == "objects") {
        for (auto& o : spec.objects) {
            if (o.type == "text") textPrompt = true;
            if (o.type == "box" || o.type == "points") interactive = true;
        }
    }
    const bool needSam = textPrompt || interactive || (spec.track && nFrames > 1);
    double need = 0.0;
    if (textPrompt) need += 5500.0;    // SAM 3 text detector (image encoder + language + decoder)
    if (needSam) need += 5000.0;       // SAM 3.1 interactive / tracker session set (weights + workspace)
    if (vit) need += 2500.0;           // ViTMatte
    if (vit && spec.guide) need += 1500.0;
    return need;
}

static void maybeUnloadCkForOrt(const JobSpec& spec, bool noPrompt, int nFrames, const std::function<void(const std::string&)>& log) {
    if (noPrompt) return;                                                // green-screen CK job needs no ORT models
    if (!CkWorker::get().isLoaded()) return;
    const double needMB = estimateOrtNeedMB(spec, nFrames);
    if (needMB <= 0.0) return;                                           // mask-file + none / no model stage
    double freeMB = 0, totalMB = 0;
    bool have = gpuMemInfoMB(freeMB, totalMB);
    const double marginMB = 2500.0;                                      // keep ~2.5 GB free for WDDM / desktop apps
    {
        char v[200];
        if (have) std::snprintf(v, sizeof v, "CorridorKey: VRAM check: idle worker loaded, GPU free %.0f MB / total %.0f MB, ONNX Runtime stage needs ~%.0f MB", freeMB, totalMB, needMB);
        else std::snprintf(v, sizeof v, "CorridorKey: VRAM check: idle worker loaded, GPU free memory unknown, ONNX Runtime stage needs ~%.0f MB", needMB);
        log(v);
    }
    if (have && freeMB >= needMB + marginMB) return;
    char b[220];
    if (have) std::snprintf(b, sizeof b, "CorridorKey: unloading the idle CK worker first (free VRAM %.0f MB < needed %.0f MB + %.0f MB) — it reloads for the CK stage", freeMB, needMB, marginMB);
    else std::snprintf(b, sizeof b, "CorridorKey: unloading the idle CK worker before loading ONNX Runtime models");
    log(b);
    CkWorker::get().unload([&](const std::string& s) { log(s); });
}

static CkJobSpec makeCkJobSpec(const JobSpec& spec, const ResolvedJob& rj, bool withHint) {
    CkJobSpec cj;
    cj.backend = spec.ckBackend;
    cj.python = spec.ckPython;
    cj.workerScript = spec.ckWorker;
    cj.cacheRoot = spec.cacheRoot;
    const std::string ckDir = (fs::path(rj.jobDir) / "ck").generic_string();
    cj.plateDir = (fs::path(ckDir) / "plate").generic_string();
    cj.hintDir = withHint ? (fs::path(ckDir) / "hint").generic_string() : "";
    cj.outDir = (fs::path(ckDir) / "out").generic_string();
    cj.tempDir = (fs::path(ckDir) / "tmp").generic_string();
    cj.numFrames = (int)rj.seq.frames.size();
    cj.hintQuality = spec.ckHintQuality;
    cj.carryHint = spec.ckCarryHint;
    cj.carryHintQuality = spec.ckCarryQuality;
    cj.modelScale = spec.ckModelScale;
    cj.cutout = (spec.outputMode == "cutout");
    cj.despillStrength = spec.ckDespill;
    if (spec.ckWindow > 0) {
        cj.hannChunk = spec.ckWindow;
        cj.hannStride = std::max(1, spec.ckWindow / 2);
        cj.autoVram = false;
        cj.lowVram = (spec.ckLowVram == 1);
    } else if (spec.ckLowVram == 0) {
        cj.autoVram = true;
        cj.lowVram = false;
        cj.hannChunk = 80; cj.hannStride = 40;
    } else {
        cj.autoVram = false;
        cj.lowVram = (spec.ckLowVram == 1);
        cj.hannChunk = 80; cj.hannStride = 40;
    }
    return cj;
}

// copies CK alpha outputs (full-frame index order) into the per-frame alpha cache (+ post); also copies CK
// cutout (despilled linear foreground + alpha) into fg/fg.<frame>.exr when Output mode = RGBA cutout.
static void mergeCkOutputs(const ResolvedJob& rj, const std::string& alphaDir, const std::string& cutoutDir, JobCallbacks& cb, JobResult& res,
                           const std::function<void(const std::string&)>& report) {
    const JobSpec& spec = rj.spec;
    const int N = (int)rj.seq.frames.size();
    std::vector<float> prevAlpha;
    bool hasPrev = false;
    for (int i = 0; i < N; ++i) {
        const int f = rj.seq.frames[i];
        const std::string ap = alphaPath(rj.jobDir, f);
        ImageF meta = readImageInfo(framePath(rj.seq, f));
        const int fullW = std::max(meta.full_w, meta.w), fullH = std::max(meta.full_h, meta.h);
        const int ox = meta.data_x - meta.full_x, oy = meta.data_y - meta.full_y;
        if (fileExists(ap)) {
            res.framesCached++;
            if (spec.temporalSmooth > 0.0f) {
                int pw = 0, ph = 0;
                prevAlpha = readGrayRaw(ap, &pw, &ph);
                hasPrev = (pw == meta.w && ph == meta.h);
            }
        } else {
            char b[64]; std::snprintf(b, sizeof b, "alpha_%06d.exr", i);
            const std::string cp = (fs::path(alphaDir) / b).generic_string();
            if (!fileExists(cp)) throw std::runtime_error("CorridorKey alpha output missing: " + cp);
            report("CorridorKey: merging alpha " + std::to_string(i + 1) + "/" + std::to_string(N));
            int aw = 0, ah = 0;
            std::vector<float> raw = readGrayRaw(cp, &aw, &ah);
            std::vector<float> alpha;
            if (aw == meta.w && ah == meta.h && fullW == meta.w && fullH == meta.h) {
                alpha = std::move(raw);
            } else if (aw == fullW && ah == fullH) {
                alpha.resize((size_t)meta.w * meta.h);
                for (int y = 0; y < meta.h; ++y) for (int x = 0; x < meta.w; ++x) {
                    int sy = y + oy, sx = x + ox;
                    alpha[(size_t)y * meta.w + x] = (sy >= 0 && sy < fullH && sx >= 0 && sx < fullW) ? raw[(size_t)sy * fullW + sx] : 0.0f;
                }
            } else if (aw == meta.w && ah == meta.h) {
                alpha = std::move(raw);
            } else {
                throw std::runtime_error("CorridorKey alpha size mismatch at frame " + std::to_string(f) + " (" + std::to_string(aw) + "x" + std::to_string(ah) + ")");
            }
            ImageF guideImg;
            const ImageF* guidePtr = nullptr;
            if (spec.guidedRadius > 0) {
                guideImg = readImage(framePath(rj.seq, f), ReadOptions{spec.layer, spec.inputColorspace, spec.inputOcioSpace, spec.ocioConfig});
                guidePtr = &guideImg;
            }
            applyPost(spec, alpha, meta.w, meta.h, guidePtr);
            if (spec.temporalSmooth > 0.0f && hasPrev && prevAlpha.size() == alpha.size()) temporalBlend(alpha, prevAlpha, spec.temporalSmooth);
            writeAtomicGray(ap, meta.w, meta.h, alpha);
            res.framesComputed++;
            if (spec.temporalSmooth > 0.0f) { prevAlpha = alpha; hasPrev = true; }
        }
        // cached CK cutout (despilled linear foreground) -> fg/fg.<frame>.exr
        if (spec.outputMode == "cutout") {
            const std::string fp = fgPath(rj.jobDir, f);
            if (!fileExists(fp)) {
                if (cutoutDir.empty()) throw std::runtime_error("CorridorKey cutout output missing (cutout_dir is empty; worker must return cutout EXRs)");
                char b[64]; std::snprintf(b, sizeof b, "cutout_%06d.exr", i);
                const std::string cp = (fs::path(cutoutDir) / b).generic_string();
                if (!fileExists(cp)) throw std::runtime_error("CorridorKey cutout frame missing: " + cp);
                report("CorridorKey: merging cutout " + std::to_string(i + 1) + "/" + std::to_string(N));
                ImageF ci = readImageLinear(cp, ReadOptions{"", "linear", "", ""});   // cv2-written BGRA EXR -> RGB linear via channel names
                std::vector<float> rgb;
                if (ci.w == meta.w && ci.h == meta.h) {
                    rgb = std::move(ci.rgb);
                } else if (ci.w == fullW && ci.h == fullH) {
                    rgb.assign((size_t)meta.w * meta.h * 3, 0.0f);
                    for (int y = 0; y < meta.h; ++y) for (int x = 0; x < meta.w; ++x) {
                        int sy = y + oy, sx = x + ox;
                        if (sy < 0 || sy >= fullH || sx < 0 || sx >= fullW) continue;
                        for (int c = 0; c < 3; ++c) rgb[((size_t)y * meta.w + x) * 3 + c] = ci.rgb[((size_t)sy * fullW + sx) * 3 + c];
                    }
                } else {
                    throw std::runtime_error("CorridorKey cutout size mismatch at frame " + std::to_string(f) + " (" + std::to_string(ci.w) + "x" + std::to_string(ci.h) + ")");
                }
                fs::path fpP(fp);
                fs::create_directories(fpP.parent_path());
                std::string tmp = (fpP.parent_path() / (fpP.stem().string() + ".tmp.exr")).generic_string();
                writeRgbImage(tmp, meta.w, meta.h, rgb, WriteOptions{});   // linear RGB half EXR
                std::error_code ec;
                fs::remove(fp, ec);
                fs::rename(tmp, fp, ec);
                if (ec) throw std::runtime_error("cannot finalize fg cache " + fp + ": " + ec.message());
            }
        }
        if (cb.frameReady) cb.frameReady(f);
    }
}

// Read a single-channel matte aligned to the frame metadata (raw CK outputs may be full-frame while the
// plate has a data window). Mirrors mergeCkOutputs alpha alignment.
static bool readGrayAlignedToMeta(const std::string& path, const ImageF& meta, std::vector<float>& out) {
    int gw = 0, gh = 0;
    std::vector<float> raw = readGrayRaw(path, &gw, &gh);
    if (raw.empty()) return false;
    const int fullW = std::max(meta.full_w, meta.w), fullH = std::max(meta.full_h, meta.h);
    const int ox = meta.data_x - meta.full_x, oy = meta.data_y - meta.full_y;
    if (gw == meta.w && gh == meta.h) { out = std::move(raw); return true; }
    if (gw == fullW && gh == fullH) {
        out.resize((size_t)meta.w * (size_t)meta.h);
        for (int y = 0; y < meta.h; ++y) for (int x = 0; x < meta.w; ++x) {
            const int sy = y + oy, sx = x + ox;
            out[(size_t)y * meta.w + x] = (sy >= 0 && sy < fullH && sx >= 0 && sx < fullW) ? raw[(size_t)sy * fullW + sx] : 0.0f;
        }
        return true;
    }
    return false;
}

// Cheap CPU detection pass over the raw CorridorKey alpha frames vs the per-frame foreground selection hint.
static std::vector<int> findCkHoleFrames(const ResolvedJob& rj, const std::string& alphaDir, const CkHoleParams& hp,
                                         const CancelFn& cancelled) {
    std::vector<int> out;
    const Sequence& seq = rj.seq;
    const int N = (int)seq.frames.size();
    for (int i = 0; i < N; ++i) {
        throwIfCancelled(cancelled);
        const int f = seq.frames[(size_t)i];
        char hb[64], ab[64];
        std::snprintf(hb, sizeof hb, "hint.%06d.exr", i);
        std::snprintf(ab, sizeof ab, "alpha_%06d.exr", i);
        const std::string hpPath = (fs::path(rj.jobDir) / "ck" / "hint" / hb).generic_string();
        const std::string apPath = (fs::path(alphaDir) / ab).generic_string();
        if (!fileExists(hpPath) || !fileExists(apPath)) continue;
        ImageF meta = readImageInfo(framePath(seq, f));
        std::vector<float> hint, alpha;
        if (!readGrayAlignedToMeta(hpPath, meta, hint) || !readGrayAlignedToMeta(apPath, meta, alpha)) continue;
        CkHoleAnalysis ha = detectCkHoleComponents(hint, alpha, meta.w, meta.h, hp);
        if (!ha.components.empty()) out.push_back(i);
    }
    return out;
}

// Subject-hint post-keying hole patch: let CorridorKey do its own keying, compare its raw alpha with the
// per-frame selection foreground hint, and for frames with partial-alpha holes generate a confirmed object
// matte (SAM 3.1 prompted on the hole area + ViTMatte mask-prompt matte) and patch only that area.
static void patchCkHoleAlphas(const ResolvedJob& rj, const std::string& alphaDir, JobCallbacks& cb, JobResult& res,
                              const std::function<void(const std::string&)>& report,
                              const std::function<void(const std::string&)>& log, const CancelFn& cancelled) {
    (void)cb; (void)res;
    const JobSpec& spec = rj.spec;
    if (spec.promptType != "fg_hint") return;
    CkHoleParams hp;
    hp.trimapErode = spec.trimapErode;
    hp.trimapDilate = spec.trimapDilate;
    hp.vitmattePad = spec.vitmattePad;
    report("CK hole patch: comparing selection with CorridorKey alpha");
    std::vector<int> candidates = findCkHoleFrames(rj, alphaDir, hp, cancelled);
    if (candidates.empty()) {
        log("CK hole patch: selection vs CorridorKey alpha - no foreground holes detected");
        return;
    }
    {
        char b[240];
        std::snprintf(b, sizeof b, "CK hole patch: %d frame(s) have selection/CK alpha holes - generating object mattes", (int)candidates.size());
        log(b);
    }
    if (CkWorker::get().isLoaded()) {
        log("CK hole patch: unloading idle CorridorKey worker to free VRAM for SAM 3.1 / ViTMatte");
        CkWorker::get().unload([&](const std::string& s) { log(s); });
    }
    ModelSet& ms = modelSet();
    ms.configure(spec.modelsDir, spec.useCuda, spec.threads);
    ms.releaseAll();
    ReadOptions ro;
    ro.layer = spec.layer;
    ro.colorspace = spec.inputColorspace;
    ro.ocioSpace = spec.inputOcioSpace;
    ro.ocioConfig = spec.ocioConfig;
    int patchedFrames = 0;
    long long patchedPx = 0;
    try {
        for (int idx : candidates) {
            throwIfCancelled(cancelled);
            const int f = rj.seq.frames[(size_t)idx];
            char hb[64], ab[64];
            std::snprintf(hb, sizeof hb, "hint.%06d.exr", idx);
            std::snprintf(ab, sizeof ab, "alpha_%06d.exr", idx);
            const std::string hpPath = (fs::path(rj.jobDir) / "ck" / "hint" / hb).generic_string();
            const std::string apPath = (fs::path(alphaDir) / ab).generic_string();
            ImageF meta = readImageInfo(framePath(rj.seq, f));
            std::vector<float> hint, alpha;
            if (!readGrayAlignedToMeta(hpPath, meta, hint) || !readGrayAlignedToMeta(apPath, meta, alpha)) {
                log("CK hole patch: frame " + std::to_string(f) + " hint/alpha size mismatch - skipped");
                continue;
            }
            report("CK hole patch: frame " + std::to_string(f) + " - generating object matte");
            ImageF img = readImage(framePath(rj.seq, f), ro);
            if (img.w != meta.w || img.h != meta.h) {
                log("CK hole patch: frame " + std::to_string(f) + " plate size mismatch - skipped");
                continue;
            }
            CkPatchResult pr;
            try {
                Sam31& sam = ms.sam31(spec.modelsDir, spec.useCuda, spec.threads);
                VitMatte& vm = ms.vitmatte(false, spec.modelsDir, spec.useCuda, spec.threads);
                pr = patchCkHoleFrame(img, hint, alpha, sam, vm, hp, cancelled);
            } catch (const JobCancelled&) {
                throw;
            } catch (const std::exception& e) {
                log("CK hole patch: frame " + std::to_string(f) + " failed - " + e.what());
                continue;
            }
            for (const auto& l : pr.logs) log("CK hole patch: frame " + std::to_string(f) + " - " + l);
            if (pr.patchedPixels > 0) {
                writeAtomicGray(apPath, meta.w, meta.h, alpha);
                ++patchedFrames;
                patchedPx += pr.patchedPixels;
                log("CK hole patch: frame " + std::to_string(f) + " patched " + std::to_string(pr.patchedPixels) +
                    " px in " + std::to_string(pr.holeComponents) + " region(s) (confirmed " +
                    std::to_string(pr.confirmedComponents) + ", skipped " + std::to_string(pr.skippedComponents) + ")");
            } else {
                log("CK hole patch: frame " + std::to_string(f) + " unchanged (holes " + std::to_string(pr.holeComponents) +
                    ", confirmed " + std::to_string(pr.confirmedComponents) + ", skipped " + std::to_string(pr.skippedComponents) + ")");
            }
        }
        ms.releaseAll();
    } catch (...) {
        ms.releaseAll();
        throw;
    }
    log("CK hole patch: done - " + std::to_string(patchedFrames) + " frame(s) patched, " + std::to_string(patchedPx) +
        " px total (SAM 3.1 confirmed + ViTMatte object matte)");
}

JobResult runSequenceJob(const ResolvedJob& rj, JobCallbacks& cb) {
    const JobSpec& spec = rj.spec;
    const Sequence& seq = rj.seq;
    JobResult res;
    const double tStart = nowMs();
    auto cancelled = [&]() { return cb.cancel && cb.cancel->load(); };
    CancelFn cancelFn = [&]() -> bool { return cancelled(); };

    auto log = [&](const std::string& s) {
        appendJobLog(rj.jobDir, s);
        if (cb.log) cb.log(s);
    };

    auto finish = [&](bool ok, bool cancelledFlag, const std::string& statusText, const std::string& error) {
        res.ok = ok; res.cancelled = cancelledFlag; res.error = error;
        res.totalMs = nowMs() - tStart;
        writeManifest(rj, res, statusText, error);
    };

    try {
        fs::create_directories(rj.jobDir + "/alpha");
        fs::create_directories(rj.jobDir + "/masks");
        const int N = (int)seq.frames.size();
        const bool doExport = !rj.outPattern.empty();
        const bool useCk = refinerNeedsCk(spec);
        const bool autoHint = (spec.promptType == "autohint");
        const bool fgHint = (spec.promptType == "fg_hint");
        const bool fgTrack = fgHint && !spec.maskFile.empty();
        const bool perFrameHint = autoHint || fgHint;
        const bool noPrompt = (spec.promptType == "none" || autoHint || (fgHint && !fgTrack));
        const bool multi = (spec.promptType == "objects");
        const bool multiMaskStage = multi && seq.frames.size() > 1;   // tracker reuse only matters for several frames
        res.objects = multi ? (int)spec.objects.size() : 0;
        const double totalUnits = ((!noPrompt || perFrameHint) ? (double)N : 0.0) + (double)N + (doExport ? (double)N : 0.0);
        double doneUnits = 0.0;

        auto report = [&](const std::string& phase) {
            double prog = totalUnits > 0 ? std::min(1.0, doneUnits / totalUnits) : 0.0;
            if (cb.status) cb.status(phase + "  (" + std::to_string((int)std::lround(prog * 100.0)) + "%)", prog);
        };
        auto reportFrac = [&](const std::string& phase, double frac) {
            double fracCl = std::max(0.0, std::min(1.0, frac));
            double done = doneUnits + fracCl * (double)N;
            double prog = totalUnits > 0 ? std::min(1.0, done / totalUnits) : 0.0;
            if (cb.status) cb.status(phase + "  (" + std::to_string((int)std::lround(prog * 100.0)) + "%)", prog);
        };

        log("job start: " + std::to_string(N) + " frames [" + std::to_string(seq.first) + ".." + std::to_string(seq.last) + " step " + std::to_string(seq.step) +
            "], ref frame " + std::to_string(rj.refFrame) + ", " + (spec.useCuda ? "CUDA" : "CPU") + ", refiner " + spec.refiner +
            ", prompt " + spec.promptType + (multi ? (" x" + std::to_string(spec.objects.size())) : "") + ", output " + spec.outputMode +
            (spec.inputOcioSpace.empty() ? std::string() : (", OCIO " + spec.inputOcioSpace)) + ", hash " + rj.jobHash.substr(0, 16));
        log("sequence: " + seq.pattern + " | output: " + rj.outPattern);

        writeManifest(rj, res, "running", "");
        report("Preparing");

        ModelSet& ms = modelSet();
        ms.configure(spec.modelsDir, spec.useCuda, spec.threads);
        if (spec.promptType != "text" && spec.promptType != "objects") ms.releaseText();
        maybeUnloadCkForOrt(spec, noPrompt, N, log);   // VRAM: don't stack the CK worker model on top of SAM/ViTMatte
        ReadOptions ro; ro.layer = spec.layer; ro.colorspace = spec.inputColorspace; ro.ocioSpace = spec.inputOcioSpace; ro.ocioConfig = spec.ocioConfig;

        // ------------------------------------------------ stage 1: masks
        double tMask = nowMs();
        ImageF refImg;
        bool refImgLoaded = false;
        auto loadRefImg = [&]() -> ImageF& {
            if (!refImgLoaded) { refImg = readImage(framePath(seq, rj.refFrame), ro); refImgLoaded = true; }
            return refImg;
        };

        if (autoHint) {
            log("prompt: autohint (CorridorKey auto chroma hint - no SAM mask stage; rough foreground hint computed per frame)");
        } else if (fgHint) {
            if (fgTrack) log("prompt: fg_hint (CorridorKey per-frame foreground hint + tracked reflection-protection mask; no full-foreground tracking)");
            else log("prompt: fg_hint (CorridorKey per-frame foreground hint; no reflection mask)");
        } else if (noPrompt) {
            log("prompt: none (CorridorKey green-screen mode - no SAM hints, no mask stage)");
        }
        if (!noPrompt) {
            bool allMasks = true;
            for (int f : seq.frames) if (!fileExists(maskPath(rj.jobDir, f))) { allMasks = false; break; }

            if (allMasks) {
                log("masks: all " + std::to_string(N) + " frames cached");
                doneUnits += N;
            } else if (multiMaskStage) {
                // ---- multi-object: per-object masks (masks/mask.<f>.obj<k>.exr) -> union masks/mask.<f>.exr ----
                const int M = (int)spec.objects.size();
                log("masks: multi-object stage — " + std::to_string(M) + " object(s), ref frame " + std::to_string(rj.refFrame));
                for (int k = 0; k < M; ++k) {
                    const ObjectSpec& obj = spec.objects[k];
                    bool objAll = true;
                    for (int f : seq.frames) if (!fileExists(maskObjPath(rj.jobDir, f, k))) { objAll = false; break; }
                    log("object " + std::to_string(k + 1) + "/" + std::to_string(M) + ": " + obj.type + (obj.type == "text" ? (" \"" + obj.text + "\"") : "") +
                        (objAll ? " (all frames cached)" : ""));
                    if (objAll) continue;
                    std::string refP = maskObjPath(rj.jobDir, rj.refFrame, k);
                    MaskF refMask;
                    if (fileExists(refP)) {
                        int mw = 0, mh = 0;
                        refMask.a = readGrayRaw(refP, &mw, &mh); refMask.w = mw; refMask.h = mh;
                    } else {
                        report("SAM: object " + std::to_string(k + 1) + "/" + std::to_string(M) + " reference frame");
                        const ImageF& ri = loadRefImg();
                        refMask = promptMaskForObject(ms, spec, obj, ri, spec.modelsDir, spec.useCuda, spec.threads, log);
                        writeAtomicGray(refP, refMask.w, refMask.h, refMask.a);
                    }
                    if (spec.track && N > 1) {
                        auto& sam = ms.sam31(spec.modelsDir, spec.useCuda, spec.threads);
                        const ImageF& ri = loadRefImg();
                        sam.seed(ri, refMask.a);
                        for (int i = rj.refIdx + 1; i < N; ++i) {
                            if (cancelled()) { finish(false, true, "cancelled", ""); return res; }
                            const int f = seq.frames[i];
                            std::string mp = maskObjPath(rj.jobDir, f, k);
                            ImageF im = readImage(framePath(seq, f), ro);
                            if (fileExists(mp)) {
                                MaskF m; int mw = 0, mh = 0; m.a = readGrayRaw(mp, &mw, &mh); m.w = mw; m.h = mh;
                                if (mw != im.w || mh != im.h) throw std::runtime_error("cached object mask size mismatch at frame " + std::to_string(f));
                                sam.seed(im, m.a);
                            } else {
                                report("SAM 3.1 obj " + std::to_string(k + 1) + "/" + std::to_string(M) + " track: frame " + std::to_string(f));
                                MaskF m; float score = 0.0f;
                                bool present = sam.step(im, m, score);
                                writeAtomicGray(mp, m.w, m.h, m.a);
                                char b[160]; std::snprintf(b, sizeof b, "obj %d/%d track f%d score=%.2f%s", k + 1, M, f, score, present ? "" : " (absent)");
                                log(b);
                            }
                        }
                        sam.seed(ri, refMask.a);
                        for (int i = rj.refIdx - 1; i >= 0; --i) {
                            if (cancelled()) { finish(false, true, "cancelled", ""); return res; }
                            const int f = seq.frames[i];
                            std::string mp = maskObjPath(rj.jobDir, f, k);
                            ImageF im = readImage(framePath(seq, f), ro);
                            if (fileExists(mp)) {
                                MaskF m; int mw = 0, mh = 0; m.a = readGrayRaw(mp, &mw, &mh); m.w = mw; m.h = mh;
                                if (mw != im.w || mh != im.h) throw std::runtime_error("cached object mask size mismatch at frame " + std::to_string(f));
                                sam.seed(im, m.a);
                            } else {
                                report("SAM 3.1 obj " + std::to_string(k + 1) + "/" + std::to_string(M) + " track back: frame " + std::to_string(f));
                                MaskF m; float score = 0.0f;
                                bool present = sam.step(im, m, score);
                                writeAtomicGray(mp, m.w, m.h, m.a);
                                char b[160]; std::snprintf(b, sizeof b, "obj %d/%d track back f%d score=%.2f%s", k + 1, M, f, score, present ? "" : " (absent)");
                                log(b);
                            }
                        }
                    } else {
                        for (int i = 0; i < N; ++i) {
                            const int f = seq.frames[i];
                            if (f == rj.refFrame) continue;
                            if (cancelled()) { finish(false, true, "cancelled", ""); return res; }
                            std::string mp = maskObjPath(rj.jobDir, f, k);
                            if (fileExists(mp)) continue;
                            ImageF im = readImage(framePath(seq, f), ro);
                            report("Prompt: obj " + std::to_string(k + 1) + "/" + std::to_string(M) + " frame " + std::to_string(f));
                            MaskF m = promptMaskForObject(ms, spec, obj, im, spec.modelsDir, spec.useCuda, spec.threads, log);
                            writeAtomicGray(mp, m.w, m.h, m.a);
                        }
                    }
                }
                // union of all objects -> masks/mask.<frame>.exr
                for (int i = 0; i < N; ++i) {
                    if (cancelled()) { finish(false, true, "cancelled", ""); return res; }
                    const int f = seq.frames[i];
                    int uw = 0, uh = 0;
                    std::vector<float> uni;
                    for (int k = 0; k < M; ++k) {
                        int mw = 0, mh = 0;
                        std::vector<float> a = readGrayRaw(maskObjPath(rj.jobDir, f, k), &mw, &mh);
                        if (k == 0) { uw = mw; uh = mh; uni.assign((size_t)mw * mh, 0.0f); }
                        if (mw != uw || mh != uh) throw std::runtime_error("object mask size mismatch at frame " + std::to_string(f));
                        for (size_t q = 0; q < uni.size(); ++q) if (a[q] > uni[q]) uni[q] = a[q];
                    }
                    writeAtomicGray(maskPath(rj.jobDir, f), uw, uh, uni);
                    doneUnits += 1.0;
                    report("Union mask: frame " + std::to_string(f));
                }
                log("masks: union of " + std::to_string(M) + " object(s) written for " + std::to_string(N) + " frames");
            } else {
                // ---- single prompt (or Objects with 1 frame) ----
                MaskF refMask;
                std::string refMp = maskPath(rj.jobDir, rj.refFrame);
                if (fileExists(refMp)) {
                    int mw = 0, mh = 0;
                    refMask.a = readGrayRaw(refMp, &mw, &mh); refMask.w = mw; refMask.h = mh;
                } else {
                    report("SAM 3.1: reference frame " + std::to_string(rj.refFrame));
                    const ImageF& ri = loadRefImg();
                    if (multi) refMask = promptMaskForObject(ms, spec, spec.objects[0], ri, spec.modelsDir, spec.useCuda, spec.threads, log);
                    else refMask = promptMask(ms, spec, ri, spec.modelsDir, spec.useCuda, spec.threads, log);
                    writeAtomicGray(refMp, refMask.w, refMask.h, refMask.a);
                }
                doneUnits += 1.0;

                if (spec.track && N > 1) {
                    auto& sam = ms.sam31(spec.modelsDir, spec.useCuda, spec.threads);
                    const ImageF& ri = loadRefImg();
                    sam.seed(ri, refMask.a);
                    for (int i = rj.refIdx + 1; i < N; ++i) {
                        if (cancelled()) { finish(false, true, "cancelled", ""); return res; }
                        const int f = seq.frames[i];
                        std::string mp = maskPath(rj.jobDir, f);
                        ImageF im = readImage(framePath(seq, f), ro);
                        if (fileExists(mp)) {
                            MaskF m; int mw = 0, mh = 0; m.a = readGrayRaw(mp, &mw, &mh); m.w = mw; m.h = mh;
                            if (mw != im.w || mh != im.h) throw std::runtime_error("cached mask size mismatch at frame " + std::to_string(f));
                            sam.seed(im, m.a);
                        } else {
                            report("SAM 3.1 track: frame " + std::to_string(f));
                            MaskF m; float score = 0.0f;
                            bool present = sam.step(im, m, score);
                            writeAtomicGray(mp, m.w, m.h, m.a);
                            char b[128]; std::snprintf(b, sizeof b, "track f%d score=%.2f%s", f, score, present ? "" : " (absent)");
                            log(b);
                        }
                        doneUnits += 1.0;
                        report("SAM 3.1 forward: frame " + std::to_string(f));
                    }
                    sam.seed(ri, refMask.a);
                    for (int i = rj.refIdx - 1; i >= 0; --i) {
                        if (cancelled()) { finish(false, true, "cancelled", ""); return res; }
                        const int f = seq.frames[i];
                        std::string mp = maskPath(rj.jobDir, f);
                        ImageF im = readImage(framePath(seq, f), ro);
                        if (fileExists(mp)) {
                            MaskF m; int mw = 0, mh = 0; m.a = readGrayRaw(mp, &mw, &mh); m.w = mw; m.h = mh;
                            if (mw != im.w || mh != im.h) throw std::runtime_error("cached mask size mismatch at frame " + std::to_string(f));
                            sam.seed(im, m.a);
                        } else {
                            report("SAM 3.1 track back: frame " + std::to_string(f));
                            MaskF m; float score = 0.0f;
                            bool present = sam.step(im, m, score);
                            writeAtomicGray(mp, m.w, m.h, m.a);
                            char b[128]; std::snprintf(b, sizeof b, "track back f%d score=%.2f%s", f, score, present ? "" : " (absent)");
                            log(b);
                        }
                        doneUnits += 1.0;
                        report("SAM 3.1 backward: frame " + std::to_string(f));
                    }
                } else {
                    for (int i = 0; i < N; ++i) {
                        const int f = seq.frames[i];
                        if (f == rj.refFrame) continue;
                        if (cancelled()) { finish(false, true, "cancelled", ""); return res; }
                        std::string mp = maskPath(rj.jobDir, f);
                        if (fileExists(mp)) { doneUnits += 1.0; continue; }
                        ImageF im = readImage(framePath(seq, f), ro);
                        report("Prompt: frame " + std::to_string(f));
                        MaskF m = multi ? promptMaskForObject(ms, spec, spec.objects[0], im, spec.modelsDir, spec.useCuda, spec.threads, log)
                                        : promptMask(ms, spec, im, spec.modelsDir, spec.useCuda, spec.threads, log);
                        writeAtomicGray(mp, m.w, m.h, m.a);
                        doneUnits += 1.0;
                    }
                }
            }
            ms.releaseText();
            const bool hadSam = ms.hasSam31();
            ms.releaseSam31();
            if (hadSam) {
                std::string msg = "released SAM 3.1 session before refine/hint stage";
                double freeMB = 0, totalMB = 0;
                if (gpuMemInfoMB(freeMB, totalMB)) {
                    char vb[128];
                    std::snprintf(vb, sizeof vb, " (GPU free %.0f / %.0f MB)", freeMB, totalMB);
                    msg += vb;
                }
                log(msg);
            }
        }
        res.maskMs = nowMs() - tMask;
        report("Masks ready");

        // ------------------------------------------------ stage 2: refine -> alpha cache
        double tRef = nowMs();
        if (useCk) {
            bool allAlpha = true;
            for (int f : seq.frames) if (!fileExists(alphaPath(rj.jobDir, f))) { allAlpha = false; break; }
            if (allAlpha && spec.outputMode == "cutout")
                for (int f : seq.frames) if (!fileExists(fgPath(rj.jobDir, f))) { allAlpha = false; break; }
            if (allAlpha) {
                log("alpha: all " + std::to_string(N) + " frames cached — CorridorKey not needed");
                res.framesCached += N;
                for (int f : seq.frames) if (cb.frameReady) cb.frameReady(f);
                doneUnits += N;
                report("Alpha cached");
            } else {
                const bool withHint = (spec.promptType != "none");
                const double plateW = 0.05;
                const double hintW = withHint ? (perFrameHint ? (1.0 - plateW) : 0.55) : 0.0;
                const double ckBase = perFrameHint ? 0.0 : (withHint ? (plateW + hintW) : plateW);
                const double ckSpan = 1.0 - ckBase;
                auto mapReport = [&](double base, double span) {
                    return [&, base, span](const std::string& s, double frac) {
                        double f = std::max(0.0, std::min(1.0, frac));
                        reportFrac(s, base + span * f);
                    };
                };
                stageCkPlates(rj, ro, mapReport(0.0, plateW), log, cancelFn);
                if (withHint) {
                    if (autoHint) {
                        stageAutoChromaHints(rj, spec, ro, mapReport(plateW, 1.0 - plateW), log, cancelFn);
                        doneUnits += (double)N;
                    } else if (fgHint) {
                        stageForegroundHints(rj, spec, ro, mapReport(plateW, 1.0 - plateW), log, cancelFn);
                        doneUnits += (double)N;
                    } else {
                        stageCkHints(rj, spec, ms, ro, mapReport(plateW, hintW), log, cancelFn);
                    }
                }
                if (cancelled()) { finish(false, true, "cancelled", ""); return res; }
                if (ms.anyLoaded()) {
                    ms.releaseAll();
                    log("CorridorKey: released ONNX Runtime sessions (SAM 3.1 / ViTMatte / BiRefNet) before the CK job");
                } else {
                    ms.releaseAll();
                }
                std::error_code ec;
                const std::string ckDir = (fs::path(rj.jobDir) / "ck").generic_string();
                fs::remove_all((fs::path(ckDir) / "out").generic_string(), ec);
                fs::remove_all((fs::path(ckDir) / "tmp").generic_string(), ec);
                fs::create_directories((fs::path(ckDir) / "out").generic_string(), ec);
                fs::create_directories((fs::path(ckDir) / "tmp").generic_string(), ec);
                CkJobSpec cj = makeCkJobSpec(spec, rj, withHint);
                auto onProg = [&](int done, int total, double el) {
                    int tot = total > 0 ? total : N;
                    char b[64]; std::snprintf(b, sizeof b, "%.1f", el);
                    double frac = tot > 0 ? std::max(0.0, std::min(1.0, (double)done / (double)tot)) : 0.0;
                    reportFrac("CorridorKey: " + std::to_string(done) + "/" + std::to_string(tot) + " frames (" + b + " s)", ckBase + ckSpan * frac);
                };
                reportFrac("CorridorKey: starting worker", ckBase);
                CkResult cr = CkWorker::get().runJob(cj, cb.cancel, onProg, log);
                if (cr.cancelled) { finish(false, true, "cancelled", ""); return res; }
                if (!cr.ok) throw std::runtime_error(cr.error.empty() ? "CorridorKey failed" : cr.error);
                res.ckUsed = true;
                res.ckCutout = cj.cutout;
                res.ckElapsedS = cr.elapsedS; res.ckLoadMs = cr.loadMs;
                res.ckPeakAllocMB = cr.peakAllocMB; res.ckPeakReservedMB = cr.peakReservedMB;
                res.ckChunk = cr.effChunk; res.ckStride = cr.effStride; res.ckLowVram = cr.effLowVram; res.ckFrames = cr.frameCount;
                {
                    char b[360];
                    std::snprintf(b, sizeof b, "CorridorKey: done in %.2f s (load %.1f s%s, peak %.0f MB alloc / %.0f MB reserved, hann %d/%d low_vram=%d, %d frames, hints %s, cutout %s)",
                                  cr.elapsedS, cr.loadMs / 1000.0, cr.loadedAlready ? " reusing loaded model" : "", cr.peakAllocMB, cr.peakReservedMB,
                                  cr.effChunk, cr.effStride, cr.effLowVram ? 1 : 0, cr.frameCount,
                                  autoHint ? "auto-chroma" : (fgHint ? "foreground" : (withHint ? (spec.refiner == "vitmatte_ck" ? "vitmatte" : (multi ? "sam (union)" : "sam")) : "none")), cj.cutout ? "on" : "off");
                    log(b);
                }
                if (cr.alphaDir.empty()) throw std::runtime_error("CorridorKey finished without an alpha output folder");
                if (spec.outputMode == "cutout" && cr.cutoutDir.empty()) throw std::runtime_error("CorridorKey finished without a cutout output folder (cutout requested)");
                doneUnits += N;
                if (fgHint) patchCkHoleAlphas(rj, cr.alphaDir, cb, res, report, log, cancelFn);
                mergeCkOutputs(rj, cr.alphaDir, cr.cutoutDir, cb, res, [&](const std::string& s) { report(s); });
                if (!spec.keepIntermediates) {
                    fs::remove_all(ckDir, ec);
                    log("CorridorKey: staging + raw outputs deleted (Keep intermediates off)");
                }
            }
        } else {
            std::vector<float> prevAlpha;
            bool hasPrev = false;
            for (int i = 0; i < N; ++i) {
                const int f = seq.frames[i];
                if (cancelled()) { finish(false, true, "cancelled", ""); return res; }
                std::string ap = alphaPath(rj.jobDir, f);
                if (fileExists(ap)) {
                    res.framesCached++;
                    doneUnits += 1.0;
                    if (spec.temporalSmooth > 0.0f) {
                        int pw = 0, ph = 0;
                        prevAlpha = readGrayRaw(ap, &pw, &ph);
                        hasPrev = true;
                    }
                    if (cb.frameReady) cb.frameReady(f);
                    report("Alpha cached: frame " + std::to_string(f));
                    continue;
                }
                report("Refining: frame " + std::to_string(f) + " (" + std::to_string(i + 1) + "/" + std::to_string(N) + ")");
                ImageF img = (f == rj.refFrame) ? loadRefImg() : readImage(framePath(seq, f), ro);
                MaskF m; int mw = 0, mh = 0;
                m.a = readGrayRaw(maskPath(rj.jobDir, f), &mw, &mh); m.w = mw; m.h = mh;
                if (mw != img.w || mh != img.h) throw std::runtime_error("mask cache size mismatch at frame " + std::to_string(f) + " (delete the job cache and re-bake)");
                std::vector<float> alpha = refineAndPost(ms, spec, img, m, spec.modelsDir, spec.useCuda, spec.threads, cancelFn);
                throwIfCancelled(cancelFn);
                if (spec.temporalSmooth > 0.0f && hasPrev && prevAlpha.size() == alpha.size()) temporalBlend(alpha, prevAlpha, spec.temporalSmooth);
                if (spec.temporalSmooth > 0.0f) { prevAlpha = alpha; hasPrev = true; }
                writeAtomicGray(ap, img.w, img.h, alpha);
                res.framesComputed++;
                doneUnits += 1.0;
                if (cb.frameReady) cb.frameReady(f);
                report("Refined: frame " + std::to_string(f));
            }
        }
        res.refineMs = nowMs() - tRef;

        // ------------------------------------------------ stage 3: export matte / RGBA cutout sequence
        double tExp = nowMs();
        if (doExport) {
            WriteOptions wo;
            wo.exr_compression = spec.exrCompression;
            wo.bits = spec.bitDepth;
            wo.matte_channel = spec.matteChannel;
            const bool cutout = (spec.outputMode == "cutout");
            const std::string outExt = toLower(fs::path(rj.outPattern).extension().string());
            const bool isExrOut = (outExt == ".exr");
            for (int i = 0; i < N; ++i) {
                const int f = seq.frames[i];
                if (cancelled()) { finish(false, true, "cancelled", ""); return res; }
                std::string outPath = formatOutPath(rj.outPattern, f + spec.frameOffset);
                if (!spec.overwrite && fileExists(outPath)) { doneUnits += 1.0; continue; }
                report(std::string(cutout ? "Writing cutout: frame " : "Writing matte: frame ") + std::to_string(f + spec.frameOffset));
                ImageF meta = readImageInfo(framePath(seq, f));
                int aw = 0, ah = 0;
                std::vector<float> alpha = readGrayRaw(alphaPath(rj.jobDir, f), &aw, &ah);
                if (aw != meta.w || ah != meta.h) throw std::runtime_error("alpha cache size mismatch at frame " + std::to_string(f));
                if (!cutout) {
                    writeMatte(outPath, meta, alpha, wo);
                } else {
                    std::vector<float> rgb;
                    const std::string fp = fgPath(rj.jobDir, f);
                    if (fileExists(fp)) {
                        ImageF fg = readImageLinear(fp, ReadOptions{"", "linear", "", ""});
                        if (fg.w != meta.w || fg.h != meta.h) throw std::runtime_error("fg cache size mismatch at frame " + std::to_string(f));
                        rgb = std::move(fg.rgb);
                        if (!isExrOut) for (auto& v : rgb) v = linearToSrgb(clamp01(v));
                    } else if (isExrOut) {
                        ImageF lin = readImageLinear(framePath(seq, f), ro);
                        if (lin.w != meta.w || lin.h != meta.h) throw std::runtime_error("source size mismatch at frame " + std::to_string(f));
                        rgb = std::move(lin.rgb);
                    } else {
                        ImageF img = readImage(framePath(seq, f), ro);
                        if (img.w != meta.w || img.h != meta.h) throw std::runtime_error("source size mismatch at frame " + std::to_string(f));
                        rgb = std::move(img.rgb);
                    }
                    writeCutout(outPath, meta, rgb, alpha, wo);
                }
                doneUnits += 1.0;
            }
        }
        res.exportMs = nowMs() - tExp;

        if (!spec.keepIntermediates) {
            std::error_code ec;
            fs::remove_all(fs::path(rj.jobDir) / "masks", ec);
            for (auto& de : fs::directory_iterator(rj.jobDir + "/alpha", ec)) if (de.path().filename().string().find(".tmp.") != std::string::npos) fs::remove(de.path(), ec);
        }
        log("job done: " + std::to_string(N) + " frames, computed " + std::to_string(res.framesComputed) + ", cached " + std::to_string(res.framesCached));
        finish(true, false, "done", "");
        char b[400];
        std::snprintf(b, sizeof b, "done: %d frames in %.2f s  (masks %.2f s, refine %.2f s, export %.2f s; %d computed, %d cached)",
                      N, res.totalMs / 1000.0, res.maskMs / 1000.0, res.refineMs / 1000.0, res.exportMs / 1000.0, res.framesComputed, res.framesCached);
        std::string doneMsg = b;
        if (res.ckUsed) {
            char c[240];
            std::snprintf(c, sizeof c, "  |  CorridorKey %.2f s, hann %d/%d, peak %.0f MB%s", res.ckElapsedS, res.ckChunk, res.ckStride, res.ckPeakAllocMB,
                          res.ckCutout ? ", cutout+despill" : "");
            doneMsg += c;
        }
        if (cb.status) cb.status(doneMsg, 1.0);
        return res;
    } catch (const JobCancelled&) {
        log("job cancelled");
        finish(false, true, "cancelled", "");
        if (cb.status) cb.status("cancelled", 0.0);
        return res;
    } catch (const std::exception& e) {
        log(std::string("job ERROR: ") + e.what());
        finish(false, false, "error", e.what());
        if (cb.status) cb.status(std::string("error: ") + e.what(), 0.0);
        return res;
    }
}

} // namespace rotoist
