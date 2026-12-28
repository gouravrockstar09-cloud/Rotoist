// Rotoist — CorridorKey 2.0 worker client (C++ <-> Python JSON-lines protocol, persistent process).
//
// Spawns `engine\ck_worker.py serve` inside CorridorKey's own conda python with a sanitised environment
// (Nuke's DLL directory stripped from PATH, PYTHONPATH/PYTHONHOME removed, offline hub flags, cwd = backend,
// CREATE_NO_WINDOW) and only the three stdio pipe handles inherited.  The worker loads the model once and
// serves jobs sequentially; a cancel/unload terminates the process (the next job reloads it).
#pragma once
#include <atomic>
#include <functional>
#include <string>

namespace rotoist {

struct CkJobSpec {
    std::string backend, python, workerScript, cacheRoot;
    std::string plateDir, hintDir, outDir, tempDir;     // hintDir empty = green-screen / no hint
    int numFrames = -1;
    int hannChunk = 80, hannStride = 40;
    bool autoVram = false, lowVram = false, carryHint = true;
    bool cutout = false;                     // request CK cutout output (despilled linear foreground + alpha, 4ch EXR)
    float hintQuality = 0.75f, carryHintQuality = 0.95f, modelScale = 1.0f, despillStrength = 0.5f;
    int idleTimeoutSec = 900;
    bool frameDirLinear = true;
    std::string exrDtype = "half";
    std::string frameDirFps = "24.0";
};

struct CkResult {
    bool ok = false;
    bool cancelled = false;
    std::string error;
    double elapsedS = 0.0;
    bool loadedAlready = false;
    double loadMs = 0.0;
    std::string gpu;
    std::string alphaDir;
    std::string cutoutDir;
    int frameCount = 0;
    double peakAllocMB = 0.0, peakReservedMB = 0.0;
    int effChunk = 0, effStride = 0;
    bool effLowVram = false;
    double progress = 0.0;
    int framesDone = 0;
    int totalFrames = 0;
};

class CkWorker {
public:
    static CkWorker& get();
    // Blocking. Progress callback is invoked from the internal reader loop (same thread as runJob).
    CkResult runJob(const CkJobSpec& job, const std::atomic<bool>* cancel,
                    const std::function<void(int done, int total, double elapsedS)>& onProgress,
                    const std::function<void(const std::string&)>& log);
    // Terminate the worker (aborts a running job); logs via callback if provided.
    void unload(const std::function<void(const std::string&)>& log);
    bool isLoaded();
    std::string statusText();
    std::string lastStderrLog();
    ~CkWorker();
private:
    CkWorker();
    struct Impl;
    Impl* impl_;
};

} // namespace rotoist
