// Rotoist — OFX-side job engine: JobSpec, cache hashing, model pool, sequence job runner, clip helpers.
// Wraps rotoist_core + the CorridorKey worker client (no OFX types in here; Rotoist.cpp is the OFX shell).
#pragma once
#include "oiio_io.h"
#include "ort_env.h"
#include "sam31.h"
#include "trimap.h"
#include "vitmatte.h"
#include "post.h"
#include "tokenizer.h"
#include "sam3_text.h"
#include "birefnet.h"
#include "ocio.h"
#include "ck_client.h"
#include <atomic>
#include <condition_variable>
#include <functional>
#include <map>
#include <mutex>
#include <set>
#include <thread>

namespace rotoist {

#ifndef ROTOIST_VERSION
#define ROTOIST_VERSION "1.2.0"
#endif
inline constexpr const char* kRotoistVersion = ROTOIST_VERSION;

// ---------------------------------------------------------------- one object prompt (multi-object "Objects" knob)
struct ObjectSpec {
    std::string type;            // "text" | "box" | "points" | "maskfile"
    std::string text;
    int textIndex = 0;
    float textThreshold = 0.5f;
    float box[4] = {0, 0, 0, 0}; // normalized x1 y1 x2 y2 (top-left origin)
    std::string points;          // "x,y,+; x,y,-" normalized
    std::string maskFile;
};
// Parses the multi-line Objects string: one object per line, '#' comments allowed, optional '| thr=0.5 | idx=0'.
// Lines:  text: <words> | thr=0.5 | idx=0      box: x1,y1,x2,y2      points: x,y,+; x,y,-      mask: <path>
// At most 16 objects. Throws std::runtime_error with the line number on bad syntax.
std::vector<ObjectSpec> parseObjects(const std::string& text);

// ---------------------------------------------------------------- job description (all node knobs)
struct JobSpec {
    // source
    std::string mode = "sequence";          // "sequence" | "clip"
    std::string sequence;                   // folder or pattern
    bool customRange = false;
    int first = 0, last = 0, step = 1;
    std::string layer;
    std::string inputColorspace = "auto";   // auto | srgb | linear
    std::string ocioConfig;                 // OCIO config file ("" = $OCIO); used with inputOcioSpace
    std::string inputOcioSpace;             // non-empty: source values are in this OCIO colour space (overrides inputColorspace)
    // prompt
    std::string promptType = "text";        // text | box | points | maskfile | maskclip | none (CK green screen) | autohint (CK auto chroma hint) | fg_hint (CK per-frame foreground hint) | objects
    std::string text;
    int textIndex = 0;
    float textThreshold = 0.5f;
    float box[4] = {0, 0, 0, 0};            // normalized x1 y1 x2 y2 (top-left origin)
    std::string points;                     // "x,y,+; x,y,-" normalized (top-left origin)
    std::string maskFile;
    std::string objectsSpec;                // multi-object text (non-empty => promptType "objects", union of objects)
    std::vector<ObjectSpec> objects;        // parsed from objectsSpec (by resolveJob / readSpec)
    int refFrame = 0;                       // 0 = first frame in range
    bool track = true;
    // refiner
    std::string refiner = "vitmatte";       // vitmatte | none | corridorkey | vitmatte_ck
    std::string vitmatteModel = "small";    // small | base
    float trimapErode = 15.0f, trimapDilate = 40.0f, vitmattePad = 0.10f;
    bool hairPass = true, guide = false;
    // CorridorKey 2.0 (refiner corridorkey / vitmatte_ck)
    float ckHintQuality = 0.75f, ckCarryQuality = 0.95f, ckModelScale = 1.0f;
    bool ckCarryHint = true;
    int ckWindow = 0;                       // 0 = Auto (CK auto_vram), else 8 | 24 | 48 | 80
    int ckLowVram = 0;                      // 0 = Auto | 1 = On | 2 = Off
    float ckDespill = 0.5f;                 // CK cutout despill strength (outputMode cutout)
    std::string ckBackend, ckPython, ckWorker;
    // post
    float feather = 0.0f, growShrinkPx = 0.0f, black = 0.0f, white = 1.0f, gamma = 1.0f, binarizeThr = 0.5f;
    bool binarize = false;
    int guidedRadius = 0;                   // guided filter radius px (0 = off)
    float guidedEps = 0.01f;
    int sprinkles = 0, fillHoles = 0;       // connected-component cleanup thresholds in px area (0 = off)
    float temporalSmooth = 0.0f;            // edge-band temporal blend with previous frame (0..1)
    // output
    std::string outputPattern;              // empty = auto (<seq dir>/rotoist_matte/<prefix>_matte.####.exr)
    std::string outputMode = "matte";       // matte | cutout (RGBA: RGB = plate or CK despilled fg, A = matte)
    int bitDepth = 0;                       // 0 auto | 8 | 10 | 12 | 16 | 32
    std::string exrCompression = "zip";
    std::string matteChannel = "A";         // EXR: A | Y | RGB (matte mode)
    int frameOffset = 0;
    bool overwrite = true;
    // paths / runtime
    std::string modelsDir, cacheRoot;
    bool keepIntermediates = false;
    bool useCuda = true;
    int threads = 8;
};

static inline bool refinerNeedsCk(const JobSpec& s) { return s.refiner == "corridorkey" || s.refiner == "vitmatte_ck"; }

// ---------------------------------------------------------------- shared model sessions (guarded by computeMutex)
std::mutex& computeMutex();                 // one heavy GPU job at a time (whole sequence job or one clip frame)

class ModelSet {
public:
    // drop all sessions if the runtime key changed (models dir / device / threads)
    void configure(const std::string& modelsDir, bool useCuda, int threads);
    Sam31& sam31(const std::string& modelsDir, bool useCuda, int threads);
    Sam3Text& sam3text(const std::string& modelsDir, bool useCuda, int threads);
    VitMatte& vitmatte(bool base, const std::string& modelsDir, bool useCuda, int threads);
    BiRefNetGuide& guide(const std::string& modelsDir, bool useCuda, int threads);
    void releaseAll();
    void releaseText() { sam3text_.reset(); }
    bool hasText() const { return (bool)sam3text_; }
    void releaseSam31() { sam31_.reset(); }
    bool hasSam31() const { return (bool)sam31_; }
    bool anyLoaded() const { return sam31_ || sam3text_ || vitSmall_ || vitBase_ || guide_; }
private:
    std::string key_;
    std::unique_ptr<Sam31> sam31_;
    std::unique_ptr<Sam3Text> sam3text_;
    std::unique_ptr<VitMatte> vitSmall_, vitBase_;
    std::unique_ptr<BiRefNetGuide> guide_;
};
ModelSet& modelSet();

// ---------------------------------------------------------------- clip-mode / refiner helpers (caller holds computeMutex)
std::vector<PointPrompt> parsePoints(const std::string& s, int w, int h);   // normalized -> pixels
// prompt mask on one image: text | box | points | maskfile (maskclip/none/objects handled by the OFX layer / engine)
MaskF promptMask(ModelSet& ms, const JobSpec& spec, const ImageF& img, const std::string& modelsDir,
                 bool useCuda, int threads, const std::function<void(const std::string&)>& log = nullptr);
// per-frame refiner only (ViTMatte trimap/hair/guide, or the SAM mask when refiner=none); no post
std::vector<float> refineAlpha(ModelSet& ms, const JobSpec& spec, const ImageF& img, const MaskF& m,
                               const std::string& modelsDir, bool useCuda, int threads,
                               const CancelFn& cancelled = {}, int maxGrid = 0, int* tilesOut = nullptr);
// refiner + post (guide = source image for the guided filter / edge-aware ops)
std::vector<float> refineAndPost(ModelSet& ms, const JobSpec& spec, const ImageF& img, const MaskF& m,
                                 const std::string& modelsDir, bool useCuda, int threads,
                                 const CancelFn& cancelled = {}, int maxGrid = 0, int* tilesOut = nullptr);
// full post chain: guided filter -> feather -> grow/shrink -> component cleanup -> levels -> binarize
void applyPost(const JobSpec& spec, std::vector<float>& alpha, int w, int h, const ImageF* guide = nullptr);

// ---------------------------------------------------------------- sequence job resolution / cache
struct ResolvedJob {
    JobSpec spec;
    Sequence seq;
    int refFrame = 0;
    int refIdx = 0;
    std::string jobHash;        // full SHA-256 (alpha-relevant params only)
    std::string jobDir;         // <cacheRoot>/jobs/<hash16>
    std::string outPattern;     // resolved output pattern (formatOutPath applied per frame)
};
ResolvedJob resolveJob(const JobSpec& spec);          // throws std::runtime_error on bad sequence/params
std::string autoOutputPattern(const Sequence& seq);
std::string alphaPath(const std::string& jobDir, int frame);
std::string maskPath(const std::string& jobDir, int frame);
std::string maskObjPath(const std::string& jobDir, int frame, int objIndex);
std::string fgPath(const std::string& jobDir, int frame);       // cached CK cutout RGB (linear) for cutout export
bool fileExists(const std::string& p);
std::string diffKey(const JobSpec& spec);

struct JobCallbacks {
    std::function<void(const std::string& status, double progress)> status;   // thread-safe: called from worker thread
    std::function<void(int frame)> frameReady;                               // alpha cache file for frame is on disk
    std::function<void(const std::string& line)> log;                        // global log line
    std::atomic<bool>* cancel = nullptr;
};

struct JobResult {
    bool ok = false;
    bool cancelled = false;
    std::string error;
    int framesComputed = 0, framesCached = 0;
    double totalMs = 0, maskMs = 0, refineMs = 0, exportMs = 0;
    // CorridorKey details (when the CK refiner ran)
    bool ckUsed = false;
    bool ckCutout = false;
    double ckElapsedS = 0, ckLoadMs = 0, ckPeakAllocMB = 0, ckPeakReservedMB = 0;
    int ckChunk = 0, ckStride = 0, ckFrames = 0;
    bool ckLowVram = false;
    int objects = 0;
};

// Runs the full sequence bake (masks -> refiner/alpha cache -> export). Blocking; call from the bake thread.
// Caller must hold computeMutex().
JobResult runSequenceJob(const ResolvedJob& rj, JobCallbacks& cb);

// clear <cacheRoot>/jobs (all job dirs) — returns number of directories removed
int clearJobsCache(const std::string& cacheRoot);

} // namespace rotoist
