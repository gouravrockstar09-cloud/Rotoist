// Rotoist core - CorridorKey subject-hint hole detection + object-matte patching.
// Lets CorridorKey produce its own matte, compares it with the per-frame foreground selection hint, and
// patches frames where the selection shows foreground but CorridorKey only produced partial alpha (e.g. a
// blue-tinted door/set reflection that CorridorKey under-trusts). For each detected hole region SAM 3.1 is
// prompted on the hole bbox to confirm/identify the object (coverage check), then ViTMatte generates an
// object matte from the failing selection region + plate; the matte is unioned into alpha only where it
// confirms foreground. Confident-background gaps (mostly CK alpha < 0.35, e.g. a real screen gap inside the
// hint) are rejected before any model call, so selection false-positives are not patched.
#pragma once
#include "common.h"
#include "sam31.h"
#include "vitmatte.h"
#include <string>
#include <vector>

namespace rotoist {

struct CkHoleComponent {
    int x0 = 0, y0 = 0, x1 = 0, y1 = 0;   // bbox in frame coords, x1/y1 exclusive
    int area = 0;
    int partialCount = 0;
    float partialFrac = 0.0f;
    std::vector<uint8_t> mask;             // local (x1-x0)*(y1-y0), 1 = hole pixel
};

struct CkHoleParams {
    float mismatch = 0.05f;                // selection hint - CK alpha must exceed this
    float deficitAlpha = 0.98f;            // CK alpha below this is an alpha deficit
    float partialAlpha = 0.35f;            // pixels >= this count as partial (not confident background)
    float minPartialFrac = 0.5f;           // accept a hole component only when mostly partial/not background
    float minAreaFrac = 0.0015f;           // min component area as fraction of frame
    float confirmCoverage = 0.5f;          // object matte must cover at least this fraction of the hole
    int samMarginPx = 0;                   // 0 = auto max(8, 0.0015 * max(w,h))
    int patchDilatePx = 0;                 // 0 = auto 2 * erosion radius
    int patchFeatherPx = 0;                // 0 = auto erosion radius
    float trimapErode = 15.0f;
    float trimapDilate = 40.0f;
    float vitmattePad = 0.10f;
};

struct CkHoleAnalysis {
    int w = 0, h = 0;
    std::vector<CkHoleComponent> components;  // largest first
};

// Compare the selection foreground hint with CorridorKey alpha and return large partial-alpha hole
// components inside the eroded hint foreground (hint > 0.5, hint - alpha > mismatch).
CkHoleAnalysis detectCkHoleComponents(const std::vector<float>& hint, const std::vector<float>& alpha,
                                      int w, int h, const CkHoleParams& params = {});

struct CkPatchResult {
    int holeComponents = 0;
    int confirmedComponents = 0;
    int skippedComponents = 0;
    int patchedPixels = 0;
    int samTiles = 0;
    double samMs = 0.0, matteMs = 0.0;
    std::vector<std::string> logs;
};

// Apply a supplied full-frame object matte to detected hole components (confirmation + gated union).
// Used by the model-based frame patcher and by the CLI/test hook with a synthetic object matte.
CkPatchResult applyCkHoleMatte(const std::vector<float>& hint, std::vector<float>& alpha,
                               const std::vector<float>& objectMatte, int w, int h,
                               const CkHoleParams& params = {});

// Full model-based patch for one frame: detect holes -> prompt SAM 3.1 with the hole bbox to confirm the
// object (coverage check) -> generate a ViTMatte object matte using the hole component as mask prompt ->
// confirm object matte coverage -> gated alpha union (max) around the hole.
CkPatchResult patchCkHoleFrame(const ImageF& img, const std::vector<float>& hint, std::vector<float>& alpha,
                               Sam31& sam, VitMatte& vit, const CkHoleParams& params = {},
                               const CancelFn& cancelled = {});

} // namespace rotoist
