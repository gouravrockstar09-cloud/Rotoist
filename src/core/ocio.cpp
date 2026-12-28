#include "ocio.h"
#include <OpenImageIO/color.h>
#include <map>
#include <mutex>

namespace rotoist {

namespace {

std::mutex gMu;
std::map<std::string, std::shared_ptr<OIIO::ColorConfig>>& configCache() {
    static std::map<std::string, std::shared_ptr<OIIO::ColorConfig>> m;
    return m;
}

// returns a cached ColorConfig (throws when the config cannot be loaded)
std::shared_ptr<OIIO::ColorConfig> getConfig(const std::string& path) {
    std::lock_guard<std::mutex> lk(gMu);
    auto& cache = configCache();
    auto it = cache.find(path);
    if (it != cache.end()) {
        if (it->second->has_error()) throw std::runtime_error("OCIO config error (" + (path.empty() ? std::string("$OCIO") : path) + "): " + it->second->geterror());
        return it->second;
    }
    auto cfg = std::make_shared<OIIO::ColorConfig>(path);
    if (cfg->has_error()) {
        std::string err = cfg->geterror();
        throw std::runtime_error("cannot load OCIO config (" + (path.empty() ? std::string("$OCIO") : path) + "): " + err);
    }
    if (cfg->getNumColorSpaces() <= 0)
        throw std::runtime_error("OCIO config has no color spaces (" + (path.empty() ? std::string("$OCIO") : path) + ")");
    cache[path] = cfg;
    return cfg;
}

std::string resolveSpace(const OIIO::ColorConfig& cfg, const std::string& space) {
    if (space == "scene_linear") {
        const char* r = cfg.getColorSpaceNameByRole("scene_linear");
        if (!r || !*r) throw std::runtime_error("OCIO config defines no scene_linear role");
        return r;
    }
    if (cfg.getColorSpaceIndex(space) < 0) throw std::runtime_error("unknown OCIO color space: '" + space + "'");
    return space;
}

} // namespace

OcioConfigInfo ocioInspect(const std::string& configPath) {
    OcioConfigInfo info;
    info.path = configPath;
    try {
        auto cfg = getConfig(configPath);
        for (int i = 0; i < cfg->getNumColorSpaces(); ++i) {
            const char* n = cfg->getColorSpaceNameByIndex(i);
            if (n && *n) info.spaces.push_back(n);
        }
        const char* sl = cfg->getColorSpaceNameByRole("scene_linear");
        if (sl) info.sceneLinear = sl;
        const char* name = cfg->getColorSpaceNameByRole("scene_linear");   // config name API varies; roles above are the portable part
        (void)name;
        info.ok = true;
    } catch (const std::exception& e) {
        info.error = e.what();
    }
    return info;
}

void ocioConvert(float* rgb, size_t pixels, const std::string& srcSpace, const std::string& dstSpace, const std::string& configPath) {
    if (pixels == 0) return;
    auto cfg = getConfig(configPath);
    std::string src = resolveSpace(*cfg, srcSpace);
    std::string dst = resolveSpace(*cfg, dstSpace);
    auto proc = cfg->createColorProcessor(src, dst);
    if (!proc) {
        std::string err = cfg->geterror();
        throw std::runtime_error("OCIO cannot create processor '" + src + "' -> '" + dst + "'" + (err.empty() ? "" : ": " + err));
    }
    proc->apply(rgb, (int)pixels, 1, 3, (OIIO::stride_t)sizeof(float), (OIIO::stride_t)(3 * sizeof(float)), (OIIO::stride_t)(3 * sizeof(float) * pixels));
}

void ocioToLinear(float* rgb, size_t pixels, const std::string& srcSpace, const std::string& configPath) {
    ocioConvert(rgb, pixels, srcSpace, "scene_linear", configPath);
}

} // namespace rotoist
