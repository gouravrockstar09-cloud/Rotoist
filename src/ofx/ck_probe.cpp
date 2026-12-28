// ck_probe — dev-only console test for the CorridorKey worker client (spawn hygiene can be tested by
// putting the Nuke directory on PATH before running it).
//
//   ck_probe <plate_dir> <hint_dir|-> <out_dir> <tmp_dir> <num_frames> [window=0] [lowvram=0] [hint_quality=0.75] [runs=1]
#include "ck_client.h"
#include <cstdio>
#include <cstdlib>
#include <string>

using namespace rotoist;

int main(int argc, char** argv) {
    if (argc < 6) {
        std::fprintf(stderr, "usage: ck_probe <plate_dir> <hint_dir|-> <out_dir> <tmp_dir> <num_frames> [window=0] [lowvram=0] [hint_quality=0.75] [runs=1]\n");
        return 2;
    }
    const char* rootEnv = std::getenv("ROTOIST_ROOT");
    const std::string root = (rootEnv && *rootEnv) ? rootEnv : ".";
    CkJobSpec job;
    const char* ckEnv = std::getenv("ROTOIST_CK_BACKEND");
    job.backend = (ckEnv && *ckEnv) ? ckEnv : (root + "/third_party/CorridorKey2.0");
    job.python = job.backend + "/_conda/envs/corridorkey/python.exe";
    job.workerScript = root + "/engine/ck_worker.py";
    job.cacheRoot = root + "/cache/Rotoist";
    job.plateDir = argv[1];
    std::string hint = argv[2];
    job.hintDir = (hint == "-") ? "" : hint;
    job.outDir = argv[3];
    job.tempDir = argv[4];
    job.numFrames = std::atoi(argv[5]);
    int window = argc > 6 ? std::atoi(argv[6]) : 0;
    int lowvram = argc > 7 ? std::atoi(argv[7]) : 0;
    job.hintQuality = argc > 8 ? (float)std::atof(argv[8]) : 0.75f;
    int runs = argc > 9 ? std::max(1, std::atoi(argv[9])) : 1;
    if (window > 0) { job.hannChunk = window; job.hannStride = std::max(1, window / 2); job.autoVram = false; job.lowVram = (lowvram == 1); }
    else { job.autoVram = (lowvram == 0); job.lowVram = (lowvram == 1); }

    int rc = 0;
    for (int r = 0; r < runs; ++r) {
        if (r > 0) job.outDir = argv[3] + std::to_string(r);
        auto log = [](const std::string& s) { std::printf("[log] %s\n", s.c_str()); std::fflush(stdout); };
        auto prog = [](int done, int total, double el) { std::printf("[progress] %d/%d %.1fs\n", done, total, el); std::fflush(stdout); };
        CkResult res = CkWorker::get().runJob(job, nullptr, prog, log);
        if (!res.ok) { std::printf("RUN %d FAILED: %s\n", r, res.error.c_str()); rc = 1; break; }
        std::printf("RUN %d OK: elapsed=%.2fs loadedAlready=%d loadMs=%.0f frames=%d alphaDir=%s chunk=%d/%d lowVram=%d peakAlloc=%.0fMB peakReserved=%.0fMB\n",
                    r, res.elapsedS, (int)res.loadedAlready, res.loadMs, res.frameCount, res.alphaDir.c_str(), res.effChunk, res.effStride, (int)res.effLowVram,
                    res.peakAllocMB, res.peakReservedMB);
    }
    std::printf("worker status: %s\n", CkWorker::get().statusText().c_str());
    CkWorker::get().unload([](const std::string& s) { std::printf("[log] %s\n", s.c_str()); });
    return rc;
}
