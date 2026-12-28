#include "ck_client.h"

#ifdef _WIN32
#include <windows.h>
#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cwctype>
#include <deque>
#include <filesystem>
#include <fstream>
#include <map>
#include <mutex>
#include <sstream>
#include <thread>
#include <vector>

namespace fs = std::filesystem;

namespace rotoist {
namespace {

// ---------------------------------------------------------------- tiny JSON helpers (flat objects)
std::string jsonEscape(const std::string& s) {
    std::string o;
    for (char c : s) {
        switch (c) {
            case '"': o += "\\\""; break;
            case '\\': o += "\\\\"; break;
            case '\n': o += "\\n"; break;
            case '\r': o += "\\r"; break;
            case '\t': o += "\\t"; break;
            default: if ((unsigned char)c < 0x20) { char b[8]; std::snprintf(b, sizeof b, "\\u%04x", (unsigned char)c); o += b; } else o += c;
        }
    }
    return o;
}
std::string fnum(double v, int prec = 6) {
    char b[64];
    std::snprintf(b, sizeof b, "%.*g", prec, v);
    return b;
}

bool jsonFindKey(const std::string& obj, const char* key, size_t& pos) {
    std::string pat = std::string("\"") + key + "\"";
    size_t p = obj.find(pat);
    if (p == std::string::npos) return false;
    p += pat.size();
    while (p < obj.size() && (obj[p] == ' ' || obj[p] == '\t')) ++p;
    if (p >= obj.size() || obj[p] != ':') return false;
    ++p;
    while (p < obj.size() && (obj[p] == ' ' || obj[p] == '\t')) ++p;
    if (p >= obj.size()) return false;
    pos = p;
    return true;
}
bool jsonGetString(const std::string& obj, const char* key, std::string& out) {
    size_t p = 0;
    if (!jsonFindKey(obj, key, p)) return false;
    if (obj[p] == '"') {
        ++p;
        std::string v;
        while (p < obj.size() && obj[p] != '"') {
            if (obj[p] == '\\' && p + 1 < obj.size()) {
                ++p;
                char c = obj[p];
                switch (c) {
                    case 'n': v += '\n'; break;
                    case 'r': v += '\r'; break;
                    case 't': v += '\t'; break;
                    case 'b': v += '\b'; break;
                    case 'f': v += '\f'; break;
                    case 'u':
                        if (p + 4 < obj.size()) {
                            unsigned code = (unsigned)std::strtoul(obj.substr(p + 1, 4).c_str(), nullptr, 16);
                            p += 4;
                            if (code < 128) v += (char)code;
                            else if (code < 0x800) { v += (char)(0xC0 | (code >> 6)); v += (char)(0x80 | (code & 0x3F)); }
                            else { v += '?'; }
                        }
                        break;
                    default: v += c;
                }
            } else {
                v += obj[p];
            }
            ++p;
        }
        out = v;
        return true;
    }
    if (obj.compare(p, 4, "null") == 0) { out.clear(); return true; }
    return false;
}
bool jsonGetNumber(const std::string& obj, const char* key, double& out) {
    size_t p = 0;
    if (!jsonFindKey(obj, key, p)) return false;
    char* end = nullptr;
    double v = std::strtod(obj.c_str() + p, &end);
    if (end == obj.c_str() + p) return false;
    out = v;
    return true;
}
bool jsonGetBool(const std::string& obj, const char* key, bool& out) {
    size_t p = 0;
    if (!jsonFindKey(obj, key, p)) return false;
    if (obj.compare(p, 4, "true") == 0) { out = true; return true; }
    if (obj.compare(p, 5, "false") == 0) { out = false; return true; }
    return false;
}

std::string toLower(std::string s) { for (auto& c : s) c = (char)std::tolower((unsigned char)c); return s; }
std::wstring toLowerW(std::wstring s) { for (auto& c : s) c = (wchar_t)std::towlower(c); return s; }
std::wstring widen(const std::string& s) { return std::wstring(s.begin(), s.end()); }

std::string stampNow() {
    std::time_t t = std::time(nullptr);
    std::tm tm{};
    localtime_s(&tm, &t);
    char b[32];
    std::strftime(b, sizeof b, "%Y%m%d_%H%M%S", &tm);
    return b;
}

struct Event {
    std::string type;
    int id = -1;
    bool ok = false;
    std::string raw;
};
Event parseEvent(const std::string& line) {
    Event e;
    e.raw = line;
    jsonGetString(line, "event", e.type);
    double idv = 0;
    if (jsonGetNumber(line, "id", idv)) e.id = (int)idv;
    bool ok = false;
    if (jsonGetBool(line, "ok", ok)) e.ok = ok;
    return e;
}

} // namespace

// ================================================================ Impl
struct CkWorker::Impl {
    std::mutex opMu, procMu, sendMu, evMu, errMu, logMu;
    std::atomic<bool> abortRequested{false};
    HANDLE hProc = nullptr;
    DWORD pid = 0;
    HANDLE hStdinW = nullptr, hStdoutR = nullptr, hStderrR = nullptr;
    std::thread outTh, errTh;
    bool alive = false;
    bool eof = true;
    bool modelLoaded = false;
    std::string loadedBackend, gpu, torchVer, stderrPath;
    int nextId = 0;
    std::deque<Event> evq;
    std::condition_variable evCv;
    std::deque<std::string> errRing;
    std::ofstream errFile;

    std::string tail(int maxLines = 10) {
        std::lock_guard<std::mutex> lk(errMu);
        std::string out;
        int n = (int)errRing.size();
        int start = std::max(0, n - maxLines);
        for (int i = start; i < n; ++i) out += (out.empty() ? "" : " | ") + errRing[(size_t)i];
        return out;
    }

    bool processAlive() {
        return hProc != nullptr && WaitForSingleObject(hProc, 0) == WAIT_TIMEOUT;
    }

    void pushEvent(const Event& ev) {
        {
            std::lock_guard<std::mutex> lk(evMu);
            evq.push_back(ev);
        }
        evCv.notify_all();
    }

    void outLoop(HANDLE h) {
        std::string acc;
        char buf[8192];
        DWORD n = 0;
        while (ReadFile(h, buf, sizeof buf, &n, nullptr) && n > 0) {
            acc.append(buf, n);
            size_t pos;
            while ((pos = acc.find('\n')) != std::string::npos) {
                std::string line = acc.substr(0, pos);
                acc.erase(0, pos + 1);
                if (!line.empty() && line.back() == '\r') line.pop_back();
                if (!line.empty()) pushEvent(parseEvent(line));
            }
        }
        if (!acc.empty()) pushEvent(parseEvent(acc));
        {
            std::lock_guard<std::mutex> lk(evMu);
            eof = true;
        }
        evCv.notify_all();
    }

    void errLoop(HANDLE h) {
        std::string acc;
        char buf[8192];
        DWORD n = 0;
        while (ReadFile(h, buf, sizeof buf, &n, nullptr) && n > 0) {
            {
                std::lock_guard<std::mutex> lk(logMu);
                if (errFile.is_open()) { errFile.write(buf, n); errFile.flush(); }
            }
            acc.append(buf, n);
            size_t pos;
            while ((pos = acc.find('\n')) != std::string::npos) {
                std::string line = acc.substr(0, pos);
                acc.erase(0, pos + 1);
                if (!line.empty() && line.back() == '\r') line.pop_back();
                if (line.empty()) continue;
                std::lock_guard<std::mutex> lk(errMu);
                errRing.push_back(line.size() > 300 ? line.substr(0, 300) + "..." : line);
                while (errRing.size() > 60) errRing.pop_front();
            }
        }
    }

    bool sendRaw(const std::string& line) {
        std::lock_guard<std::mutex> lk(sendMu);
        if (!hStdinW) return false;
        std::string data = line + "\n";
        size_t off = 0;
        while (off < data.size()) {
            DWORD wr = 0;
            if (!WriteFile(hStdinW, data.data() + off, (DWORD)(data.size() - off), &wr, nullptr) || wr == 0) return false;
            off += wr;
        }
        return true;
    }

    std::wstring buildEnvBlock(const CkJobSpec& job) {
        std::map<std::wstring, std::pair<std::wstring, std::wstring>> env;   // upper key -> (name, value)
        std::vector<std::wstring> specials;                                    // "=C:=..." entries
        LPWCH block = GetEnvironmentStringsW();
        if (block) {
            for (LPWCH p = block; *p; p += wcslen(p) + 1) {
                std::wstring s = p;
                auto eq = s.find(L'=');
                if (eq == std::wstring::npos) continue;
                if (eq == 0) { specials.push_back(s); continue; }
                std::wstring name = s.substr(0, eq), val = s.substr(eq + 1);
                env[toLowerW(name)] = {name, val};
            }
            FreeEnvironmentStringsW(block);
        }
        auto setVar = [&](const wchar_t* name, const std::wstring& val) { env[toLowerW(name)] = {name, val}; };
        auto delVar = [&](const wchar_t* name) { env.erase(toLowerW(name)); };
        for (const wchar_t* n : {L"PYTHONPATH", L"PYTHONHOME", L"PYTHONSTARTUP", L"PYTHONEXECUTABLE", L"PYTHONCASEOK", L"__PYVENV_LAUNCHER__"})
            delVar(n);
        setVar(L"HF_HUB_OFFLINE", L"1");
        setVar(L"TRANSFORMERS_OFFLINE", L"1");
        setVar(L"PYTHONNOUSERSITE", L"1");
        setVar(L"PYTHONUNBUFFERED", L"1");
        setVar(L"PYTHONUTF8", L"1");
        setVar(L"PYTHONIOENCODING", L"utf-8");

        // conda-style env prefix for the worker's python
        fs::path py = fs::path(job.python);
        std::wstring envRoot = py.parent_path().wstring();
        setVar(L"CONDA_PREFIX", envRoot);
        std::vector<std::wstring> front = {envRoot, envRoot + L"\\Library\\bin", envRoot + L"\\Scripts", envRoot + L"\\bin", envRoot + L"\\Library\\usr\\bin"};
        // strip Nuke's own DLL directory from PATH (otherwise Nuke's bundled torch/c10 DLLs win)
        std::wstring oldPath;
        auto pit = env.find(L"path");
        if (pit != env.end()) oldPath = pit->second.second;
        std::vector<std::wstring> parts;
        std::wstring cur;
        std::wstringstream ss(oldPath);
        while (std::getline(ss, cur, L';')) {
            if (cur.empty()) continue;
            std::wstring low = toLowerW(cur);
            if (low.find(L"nuke") != std::wstring::npos || low.find(L"foundry") != std::wstring::npos) continue;
            parts.push_back(cur);
        }
        std::wstring newPath;
        for (auto& f : front) newPath += f + L";";
        for (auto& p : parts) newPath += p + L";";
        if (!newPath.empty()) newPath.pop_back();
        setVar(L"PATH", newPath);

        std::vector<std::wstring> items = specials;
        for (auto& kv : env) items.push_back(kv.second.first + L"=" + kv.second.second);
        std::sort(items.begin(), items.end(), [](const std::wstring& a, const std::wstring& b) {
            return toLowerW(a.substr(0, a.find(L'='))) < toLowerW(b.substr(0, b.find(L'=')));
        });
        std::wstring out;
        for (auto& s : items) { out += s; out.push_back(L'\0'); }
        out.push_back(L'\0');
        return out;
    }

    // call with procMu held
    void killLocked() {
        if (hProc) {
            if (WaitForSingleObject(hProc, 0) == WAIT_TIMEOUT) {
                TerminateProcess(hProc, 1);
                WaitForSingleObject(hProc, 3000);
            }
        }
        if (hStdinW) { CloseHandle(hStdinW); hStdinW = nullptr; }
        if (outTh.joinable()) outTh.join();
        if (errTh.joinable()) errTh.join();
        if (hProc) { CloseHandle(hProc); hProc = nullptr; }
        if (hStdoutR) { CloseHandle(hStdoutR); hStdoutR = nullptr; }
        if (hStderrR) { CloseHandle(hStderrR); hStderrR = nullptr; }
        {
            std::lock_guard<std::mutex> lk(evMu);
            eof = true;
            evq.clear();
        }
        evCv.notify_all();
        {
            std::lock_guard<std::mutex> lk(logMu);
            if (errFile.is_open()) errFile.close();
        }
        alive = false;
        modelLoaded = false;
        pid = 0;
    }

    // call with procMu held
    bool startLocked(const CkJobSpec& job, std::string& err, const std::function<void(const std::string&)>& log) {
        killLocked();
        if (!fs::exists(job.python)) { err = "CorridorKey python not found: " + job.python; return false; }
        if (!fs::exists(job.workerScript)) { err = "ck_worker.py not found: " + job.workerScript; return false; }
        if (!fs::is_directory(job.backend)) { err = "CorridorKey backend folder not found: " + job.backend; return false; }

        SECURITY_ATTRIBUTES sa{};
        sa.nLength = sizeof(sa);
        sa.bInheritHandle = TRUE;
        HANDLE inR = nullptr, outW = nullptr, errW = nullptr;
        if (!CreatePipe(&inR, &hStdinW, &sa, 0) || !CreatePipe(&hStdoutR, &outW, &sa, 0) || !CreatePipe(&hStderrR, &errW, &sa, 0)) {
            err = "CreatePipe failed: " + std::to_string((int)GetLastError());
            killLocked();
            return false;
        }
        SetHandleInformation(hStdinW, HANDLE_FLAG_INHERIT, 0);
        SetHandleInformation(hStdoutR, HANDLE_FLAG_INHERIT, 0);
        SetHandleInformation(hStderrR, HANDLE_FLAG_INHERIT, 0);

        // stderr log file
        std::string logsDir = (fs::path(job.cacheRoot) / "logs").generic_string();
        std::error_code ec;
        fs::create_directories(logsDir, ec);
        {
            std::lock_guard<std::mutex> lk(logMu);
            stderrPath = (fs::path(logsDir) / ("ck_worker_" + stampNow() + "_" + std::to_string((unsigned long)GetCurrentProcessId()) + ".log")).generic_string();
            errFile.open(stderrPath, std::ios::out | std::ios::app);
        }
        {
            std::lock_guard<std::mutex> lk(errMu);
            errRing.clear();
        }

        std::wstring wpy = widen(job.python), wwk = widen(job.workerScript);
        std::wstring cmd = L"\"" + wpy + L"\" \"" + wwk + L"\" serve --idle-timeout " + std::to_wstring(std::max(1, job.idleTimeoutSec));
        std::wstring envBlock = buildEnvBlock(job);
        std::wstring cwd = widen(job.backend);

        std::vector<wchar_t> cmdBuf(cmd.begin(), cmd.end());
        cmdBuf.push_back(0);

        SIZE_T attrSize = 0;
        InitializeProcThreadAttributeList(nullptr, 1, 0, &attrSize);
        std::vector<char> attrBuf(attrSize);
        auto attrList = reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(attrBuf.data());
        bool attrOk = InitializeProcThreadAttributeList(attrList, 1, 0, &attrSize);
        HANDLE inherit[3] = {inR, outW, errW};
        if (attrOk) attrOk = UpdateProcThreadAttribute(attrList, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST, inherit, sizeof(inherit), nullptr, nullptr) != 0;

        STARTUPINFOEXW si{};
        si.StartupInfo.cb = sizeof(si);
        si.StartupInfo.dwFlags = STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW;
        si.StartupInfo.wShowWindow = SW_HIDE;
        si.StartupInfo.hStdInput = inR;
        si.StartupInfo.hStdOutput = outW;
        si.StartupInfo.hStdError = errW;
        si.lpAttributeList = attrOk ? attrList : nullptr;
        PROCESS_INFORMATION pi{};
        DWORD flags = CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT | (attrOk ? EXTENDED_STARTUPINFO_PRESENT : 0);
        BOOL ok = CreateProcessW(wpy.c_str(), cmdBuf.data(), nullptr, nullptr, TRUE, flags, envBlock.data(), cwd.c_str(),
                                 attrOk ? &si.StartupInfo : (LPSTARTUPINFOW)&si, &pi);
        DWORD lastErr = GetLastError();
        if (attrOk) DeleteProcThreadAttributeList(attrList);
        CloseHandle(inR); CloseHandle(outW); CloseHandle(errW);
        if (!ok) {
            err = "CreateProcess failed for CorridorKey worker (err " + std::to_string((int)lastErr) + "): " + job.python;
            killLocked();
            return false;
        }
        CloseHandle(pi.hThread);
        hProc = pi.hProcess;
        pid = pi.dwProcessId;
        alive = true;
        modelLoaded = false;
        loadedBackend.clear();
        gpu.clear();
        eof = false;
        {
            std::lock_guard<std::mutex> lk(evMu);
            evq.clear();
        }
        outTh = std::thread([this, h = hStdoutR]() { outLoop(h); });
        errTh = std::thread([this, h = hStderrR]() { errLoop(h); });
        if (log) log("CorridorKey worker started (pid " + std::to_string((long)pid) + ", log " + stderrPath + ")");
        return true;
    }

    struct WaitOutcome { int kind = 0; Event ev; };   // 0 terminal, 1 cancelled, 2 dead/eof, 3 timeout

    WaitOutcome waitFor(int id, const std::atomic<bool>* cancel, int timeoutMs, const std::function<void(const Event&)>& onProgress) {
        auto t0 = std::chrono::steady_clock::now();
        for (;;) {
            std::deque<Event> local;
            bool isEof = false;
            {
                std::unique_lock<std::mutex> lk(evMu);
                evCv.wait_for(lk, std::chrono::milliseconds(100), [&]() { return !evq.empty() || eof; });
                while (!evq.empty()) { local.push_back(std::move(evq.front())); evq.pop_front(); }
                isEof = eof;
            }
            for (auto& ev : local) {
                if (ev.id == id) {
                    if (ev.type == "progress") {
                        if (onProgress) onProgress(ev);
                        continue;
                    }
                    return {0, ev};
                }
            }
            if ((cancel && cancel->load()) || abortRequested.load()) return {1, {}};
            if (local.empty() && isEof) return {2, {}};
            if (!isEof && timeoutMs > 0) {
                auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - t0).count();
                if (ms > timeoutMs) return {3, {}};
            }
            if (isEof) {
                // queue drained and EOF: no more events will come
                return {2, {}};
            }
        }
    }

    void kill() {
        std::lock_guard<std::mutex> lk(procMu);
        killLocked();
    }

    CkResult runJob(const CkJobSpec& job, const std::atomic<bool>* cancel,
                    const std::function<void(int done, int total, double elapsedS)>& onProgress,
                    const std::function<void(const std::string&)>& log) {
        std::lock_guard<std::mutex> opLock(opMu);
        abortRequested.store(false);
        CkResult res;
        res.totalFrames = job.numFrames;
        auto say = [&](const std::string& s) { if (log) log(s); };

        // make sure a worker process is alive
        {
            std::lock_guard<std::mutex> lk(procMu);
            if (!alive || !processAlive()) {
                std::string err;
                if (!startLocked(job, err, log)) { res.error = err; return res; }
            }
        }

        // ---- load (once per backend) ----
        if (!modelLoaded || loadedBackend != job.backend) {
            const int id = ++nextId;
            std::string req = "{\"cmd\":\"load\",\"id\":" + std::to_string(id) + ",\"backend\":\"" + jsonEscape(job.backend) + "\"}";
            if (!sendRaw(req)) {
                res.error = "cannot write to CorridorKey worker: " + tail();
                kill();
                return res;
            }
            say("CorridorKey: loading model (" + job.backend + ") ...");
            auto w = waitFor(id, cancel, 240000, nullptr);
            if (w.kind == 1) { res.cancelled = true; res.error = "cancelled"; kill(); return res; }
            if (w.kind == 2) {
                std::string t = tail();
                res.error = "CorridorKey worker exited during model load" + (t.empty() ? "" : ": " + t);
                kill();
                return res;
            }
            if (w.kind == 3) {
                res.error = "CorridorKey model load timed out after 240 s" + tail(4);
                kill();
                return res;
            }
            if (w.ev.type == "loaded") {
                bool already = false;
                jsonGetBool(w.ev.raw, "already", already);
                double loadMs = 0;
                jsonGetNumber(w.ev.raw, "load_ms", loadMs);
                std::string g;
                jsonGetString(w.ev.raw, "gpu", g);
                modelLoaded = true;
                loadedBackend = job.backend;
                gpu = g;
                res.loadedAlready = already;
                res.loadMs = already ? 0.0 : loadMs;
                res.gpu = g;
                if (already) say("CorridorKey: model already loaded (" + g + ")");
                else {
                    char b[160];
                    std::snprintf(b, sizeof b, "CorridorKey: model loaded in %.1f s%s%s", loadMs / 1000.0, g.empty() ? "" : " on ", g.c_str());
                    say(b);
                }
            } else {
                std::string e;
                jsonGetString(w.ev.raw, "error", e);
                if (e.empty()) e = w.ev.raw.substr(0, 300);
                std::string t = tail(6);
                res.error = "CorridorKey load failed: " + e + (t.empty() ? "" : " | " + t);
                kill();
                return res;
            }
        } else {
            res.loadedAlready = true;
            res.gpu = gpu;
        }

        // ---- run ----
        const int id = ++nextId;
        std::string jobJson;
        {
            std::ostringstream o;
            o << "{"
              << "\"plate_dir\":\"" << jsonEscape(job.plateDir) << "\","
              << "\"out_dir\":\"" << jsonEscape(job.outDir) << "\","
              << "\"temp_dir\":\"" << jsonEscape(job.tempDir) << "\","
              << "\"num_frames\":" << job.numFrames << ","
              << "\"hann_chunk\":" << job.hannChunk << ","
              << "\"hann_stride\":" << job.hannStride << ","
              << "\"auto_vram\":" << (job.autoVram ? "true" : "false") << ","
              << "\"low_vram\":" << (job.lowVram ? "true" : "false") << ","
              << "\"carry_hint\":" << (job.carryHint ? "true" : "false") << ","
              << "\"hint_quality\":" << fnum(job.hintQuality) << ","
              << "\"carry_hint_quality\":" << fnum(job.carryHintQuality) << ","
              << "\"outputs\":" << (job.cutout ? "[\"alpha\",\"cutout\"]" : "[\"alpha\"]") << ","
              << "\"exr_dtype\":\"" << jsonEscape(job.exrDtype) << "\","
              << "\"frame_dir_linear\":" << (job.frameDirLinear ? "true" : "false") << ","
              << "\"frame_dir_fps\":" << job.frameDirFps << ","
              << "\"model_scale\":" << fnum(job.modelScale) << ","
              << "\"despill_strength\":" << fnum(job.despillStrength);
            if (!job.hintDir.empty()) o << ",\"hint_dir\":\"" << jsonEscape(job.hintDir) << "\"";
            o << "}";
            jobJson = o.str();
        }
        std::string req = "{\"cmd\":\"run\",\"id\":" + std::to_string(id) + ",\"job\":" + jobJson + "}";
        if (!sendRaw(req)) {
            res.error = "cannot write to CorridorKey worker: " + tail();
            kill();
            return res;
        }
        say("CorridorKey: job started (" + std::to_string(job.numFrames) + " frames, hint=" + (job.hintDir.empty() ? "none (green screen)" : job.hintDir) + ")");
        auto w = waitFor(id, cancel, 0, [&](const Event& ev) {
            double done = 0, total = 0, el = 0;
            jsonGetNumber(ev.raw, "done", done);
            jsonGetNumber(ev.raw, "total", total);
            jsonGetNumber(ev.raw, "elapsed_s", el);
            res.framesDone = (int)done;
            if (total > 0) { res.totalFrames = (int)total; res.progress = std::min(1.0, done / total); }
            if (onProgress) onProgress((int)done, total > 0 ? (int)total : 0, el);
        });
        if (w.kind == 1) { res.cancelled = true; res.error = "cancelled"; kill(); return res; }
        if (w.kind == 2) {
            std::string t = tail();
            res.error = "CorridorKey worker exited unexpectedly" + (t.empty() ? "" : ": " + t);
            kill();
            return res;
        }
        if (w.ev.type != "result") {
            std::string e;
            jsonGetString(w.ev.raw, "error", e);
            res.error = "CorridorKey worker protocol error: " + (e.empty() ? w.ev.raw.substr(0, 200) : e);
            kill();
            return res;
        }
        if (!w.ev.ok) {
            std::string e;
            jsonGetString(w.ev.raw, "error", e);
            if (e.empty()) e = "unknown error";
            std::string t = tail(6);
            res.error = "CorridorKey run failed: " + e + (t.empty() ? "" : " | " + t);
            kill();
            return res;
        }
        double d = 0;
        if (jsonGetNumber(w.ev.raw, "elapsed_s", d)) res.elapsedS = d;
        if (jsonGetNumber(w.ev.raw, "peak_alloc_mb", d)) res.peakAllocMB = d;
        if (jsonGetNumber(w.ev.raw, "peak_reserved_mb", d)) res.peakReservedMB = d;
        if (jsonGetNumber(w.ev.raw, "hann_chunk", d)) res.effChunk = (int)d;
        if (jsonGetNumber(w.ev.raw, "hann_stride", d)) res.effStride = (int)d;
        bool b = false;
        if (jsonGetBool(w.ev.raw, "low_vram", b)) res.effLowVram = b;
        if (jsonGetNumber(w.ev.raw, "frame_count", d)) res.frameCount = (int)d;
        jsonGetString(w.ev.raw, "alpha_dir", res.alphaDir);
        jsonGetString(w.ev.raw, "cutout_dir", res.cutoutDir);
        res.ok = true;
        res.progress = 1.0;
        return res;
    }

    void unload(const std::function<void(const std::string&)>& log) {
        abortRequested.store(true);
        if (alive && hStdinW) {
            sendRaw("{\"cmd\":\"shutdown\"}");
            std::lock_guard<std::mutex> lk(procMu);
            if (hProc) WaitForSingleObject(hProc, 3000);
        }
        {
            std::lock_guard<std::mutex> lk(procMu);
            bool was = alive || hProc != nullptr;
            killLocked();
            if (was && log) log("CorridorKey worker unloaded");
        }
    }
};

// ================================================================ CkWorker facade
CkWorker::CkWorker() : impl_(new Impl()) {}
CkWorker::~CkWorker() { try { impl_->unload(nullptr); } catch (...) {} delete impl_; }
CkWorker& CkWorker::get() { static CkWorker w; return w; }

CkResult CkWorker::runJob(const CkJobSpec& job, const std::atomic<bool>* cancel,
                          const std::function<void(int, int, double)>& onProgress,
                          const std::function<void(const std::string&)>& log) {
    return impl_->runJob(job, cancel, onProgress, log);
}
void CkWorker::unload(const std::function<void(const std::string&)>& log) { impl_->unload(log); }

bool CkWorker::isLoaded() {
    std::lock_guard<std::mutex> lk(impl_->procMu);
    return impl_->alive && impl_->processAlive() && impl_->modelLoaded;
}
std::string CkWorker::statusText() {
    std::lock_guard<std::mutex> lk(impl_->procMu);
    if (impl_->alive && impl_->processAlive()) {
        if (impl_->modelLoaded) return "CorridorKey worker: loaded (" + impl_->gpu + ") · pid " + std::to_string((long)impl_->pid);
        return "CorridorKey worker: running (model loading) · pid " + std::to_string((long)impl_->pid);
    }
    return "CorridorKey worker: not loaded";
}
std::string CkWorker::lastStderrLog() {
    std::lock_guard<std::mutex> lk(impl_->logMu);
    return impl_->stderrPath;
}

} // namespace rotoist

#else // !_WIN32 — stub so the file compiles on other platforms

namespace rotoist {
struct CkWorker::Impl {};
CkWorker::CkWorker() : impl_(nullptr) {}
CkWorker::~CkWorker() {}
CkWorker& CkWorker::get() { static CkWorker w; return w; }
CkResult CkWorker::runJob(const CkJobSpec&, const std::atomic<bool>*, const std::function<void(int, int, double)>&, const std::function<void(const std::string&)>&) { CkResult r; r.error = "CorridorKey worker client is Windows-only in this build"; return r; }
void CkWorker::unload(const std::function<void(const std::string&)>&) {}
bool CkWorker::isLoaded() { return false; }
std::string CkWorker::statusText() { return "not loaded"; }
std::string CkWorker::lastStderrLog() { return ""; }
}

#endif
