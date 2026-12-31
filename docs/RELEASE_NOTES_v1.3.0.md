# Rotoist 1.3.0 - Release Notes

Release date: 31 December 2026

Rotoist **1.3.0** rolls up the post-1.2.0 keying, subject-hint, AOV, updater and tutorial work.
Everything from 1.2.0 remains: simple cache-folder workflow, Selector wizard, Rough/Standard/Best
auto-planner, ViTMatte/hair/BiRefNet/guided refinement, CorridorKey screen keying and automatic
keying-range detection.

> **Post-release refinement (main after `v1.3.0`):** the published `v1.3.0` assets use subject-hint
> `hint_quality = 0.85`. Main now keeps the sharper `0.60` subject-hint keying and adds a CorridorKey
> hole patch: compare CK alpha with the per-frame selection, confirm partial-alpha holes with SAM 3.1,
> generate a ViTMatte object matte for the failing region and patch through a feathered gate
> (`fg_hint_ck_hole_patch=1`); see `docs/POLISH_REPORT.md` section 7.6.6.

## Highlights

### Green/blue-screen keying

- **CorridorKey hint modes:** `No hint`, `Chroma hint`, `Subject hint` in the Selector keying bar and
  via the node's **chroma keyer** preset.
- **Preserved keying variants:** each hint + quality combination writes its own matte under
  `out/keying/<hint>_<quality>/`, so trying chroma hint, subject hint or another quality never
  overwrites an earlier result.
- **Subject hint = rough full-foreground keying guide:** per-frame foreground hint (character, door,
  props, set; screen removed) with object-verified reflection protection:
  - SAM-tracked protection mask from the seed frame protects blue/green reflections on foreground
    surfaces while real screen gaps stay background;
  - the main backdrop is never protected; reflection components larger than half the backdrop are
    still handled when a foreground-object proposal covers them;
  - manual **Click / Box / Shift+Add** edits on the seed preview are unioned into the tracked
    protection mask for the bake;
  - auto proposals use `grid=6, max=16`; subject hint uses `hint_quality = 0.85` and
    `carry_hint = false` (chroma hint stays `0.60`; no carried model-hint feedback on either);
  - legacy v1 foreground seeds are invalidated and rebuilt.
- **Subject-hint seed review:** suggested frames, any-frame **Analyze frame**, mask overlay preview,
  **Re-detect foreground hint**, separate seed frame/confirmation state, stale-knob recovery and
  resume after Cancel.

### Outputs and AOV

- **Create Reads AOV bundle:** one root-level `Read_<node>_Mattes` reader with every available matte
  as an RGBA AOV layer in `work/aov/mattes.####.exr`; default matte shown as RGB=A, all layers
  accessible with Shuffle. `rotoist_cli pack-aov` builds the bundle.
- **Keying-range readers:** reader/preview ranges follow the detected keyed span.
- **Bake completion fix:** preview/reader refresh is deferred out of the progress timer callback so
  Nuke does not show "I'm already executing something else" after completion.

### Installer / updater

- `Rotoist-Update.cmd` + `scripts/bootstrap_rotoist.ps1 -Update / -Check` (source/bundle/models
  incremental updates, checksum verification, rollback, refuses while Nuke is open).
- Version bumped consistently to **1.3.0** across the engine/CLI, configs, installer, updater,
  example script and docs.

### Documentation

- New **[docs/TUTORIAL.md](TUTORIAL.md)** picture walkthrough (node panel, Selector object selection,
  quality plan, subject-hint keying review, outputs/Create Reads). All tutorial screenshots use
  generated random-shape demo clips - no project footage.
- Updated README, Setup Guide, User Guide, licences/notices and example script for 1.3.0.

## Release assets

For tag **`v1.3.0`**:

- `Rotoist-1.3.0-ofx-bundle.zip` - `dist/ofx/Rotoist.ofx.bundle` (`Rotoist.ofx` 1.3.0, runtime DLLs,
  `rotoist_cli.exe` 1.3.0, licence texts)
- `Rotoist-1.3.0-models-exported.zip` - exported ViTMatte/BiRefNet/classifier ONNX + manifest +
  model licence copies
- `Rotoist-Setup.cmd` - standalone installer launcher
- `checksums.txt` - SHA-256 checksums for the three assets above

The bootstrap downloads from
`https://github.com/gouravrockstar09-cloud/Rotoist/releases/download/v1.3.0/...`.

## Upgrade notes

- Close Nuke before updating an existing install.
- `install.cmd` / `Rotoist-Update.cmd` handles source, engine bundle, loader and config; existing
  models and caches are preserved. Dev git checkouts: `git pull` + `scripts\build.ps1` (C++ changed
  in this release).
- Old keying outputs under `out/keying/` from 1.2.0 (unversioned filename layout) remain untouched;
  new 1.3.0 keying bakes write the per-hint/quality variant layout.
