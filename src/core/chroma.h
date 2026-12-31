// Rotoist core — chroma-key screen detection + automated chroma hint mattes (shared by engine and CLI).
// Mirrors engine/rotoist_analysis.py::_detect_green_screen internals so detection, scan-chroma and the CorridorKey
// auto-chroma hint agree. Input values are display-referred RGB (as returned by readImage / PNG).
#pragma once
#include "common.h"
#include <string>
#include <vector>

namespace rotoist {

struct ChromaInfo {
    bool detected = false;
    std::string key;                // "green" | "blue" when detected
    std::string candidateKey;       // best candidate kind even when below the detection threshold ("green"/"blue")
    float fraction = 0.0f;          // coherent screen coverage of valid pixels (0 when not detected)
    float fractionFrame = 0.0f;     // same, over all pixels
    float candidateCoverage = 0.0f; // raw candidate coverage even when not detected (diagnostics / scan range)
    float borderFraction = 0.0f;
    float largestComponent = 0.0f;
    int sides = 0;
    float confidence = 0.0f;
    float medianRgb[3] = {0, 0, 0};
    float satFloor = 0.075f;
    float satP85 = 0.0f;
};

// Detect a green/blue chroma screen on a full-resolution RGB float image (whole-frame region detector:
// 640 px preview, dark bars ignored, adaptive saturation floor, green 62-178 / blue 172-268 hue bands,
// blue/green excess, border/side/coverage/largest-component scoring). Two colour profiles are evaluated:
//   * general: large coherent green/blue screens (existing coverage/border rules);
//   * pale backdrop: strict bright/moderately saturated blue/green (sat >= 0.14, excess >= 0.04, val >= 0.35),
//     accepting a small coherent component touching the frame border down to ~0.08% coverage (grey-blue
//     clothing/hats are excluded by the saturation/excess thresholds).
ChromaInfo detectChromaScreen(const float* rgb, int w, int h);

// Build a full-resolution CorridorKey foreground hint matte (1 = keep/foreground, 0 = screen) for one frame.
// Detection runs on the frame; when no screen is detected the hint is all-foreground (1.0). When detected, the
// screen mask uses the winning colour profile's rules (strict pale mask for pale backdrops so grey-blue hats stay
// foreground), is limited to coherent components (touching the frame border or >= 5% of the frame for pale /
// >= 8% general), softened (3x3) and bilinearly upsampled to full resolution. Returns the frame's info.
ChromaInfo buildChromaHint(const float* rgb, int w, int h, std::vector<float>& hint);

// Build a per-frame rough FULL-FOREGROUND CorridorKey keying hint (1 = keep foreground, 0 = screen).
// Base = the same chroma screen foreground as buildChromaHint (all coherent screen-coloured components are background).
// Optional protectMask (full-res, 1 = protected foreground object/reflection region, e.g. tracked from a seed frame)
// is unioned into the hint: hint = max(hint, protectMask). When no screen is detected the hint is all-foreground (1.0).
ChromaInfo buildForegroundHint(const float* rgb, int w, int h, std::vector<float>& hint,
                               const std::vector<float>* protectMask = nullptr);

struct HintRepairInfo {
    int repairedPixels = 0;
    int components = 0;
};

// Subject-hint reflection-hole repair (post CorridorKey alpha, subject-hint keying only).
// Finds large alpha-deficit components (alpha < 0.98) inside the eroded foreground hint interior (pixels deep
// inside hint foreground = 1, where CorridorKey output is partially transparent, e.g. a blue-tinted door
// reflection) and lifts alpha toward the hint. A component qualifies when at least half its pixels are
// partial-or-low alpha (0.35 <= alpha < 0.98), so low-alpha holes and subtle 0.93-0.95 rim pixels embedded in a
// reflection region are repaired with it while a mostly confident-background gap (real screen gap) stays
// background; thin foreground edges are left untouched. Accepted holes then expand geodesically (up to
// 2*erosion radius) through remaining alpha-deficit pixels inside the hint foreground to cover the under-trusted
// rim and avoid a semi-transparent outline around the reflection.
// Thresholds scale with image size (erosion radius = 0.002 * max(w,h), min component area = 0.15% of frame).
HintRepairInfo repairHintReflectionHoles(const std::vector<float>& hint, int w, int h, std::vector<float>& alpha);

} // namespace rotoist
