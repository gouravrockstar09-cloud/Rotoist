Rotoist model licences
======================
Model weights are NOT covered by Rotoist's Apache-2.0 licence. Each set keeps its own licence:

- SAM 3.1 (models\sam31): Meta SAM License (19 Nov 2025). See licenses\models\SAM-LICENSE.txt and
  muggled_sam-LICENSE.txt. Commercial use allowed; redistribution subject to the SAM Agreement
  (copy provided; trade-control / end-use restrictions; no reverse engineering).
- SAM 3 text prompt set (models\sam3, optional legacy): Meta SAM License - SAM3-LICENSE.txt.
- ViTMatte (models\vitmatte): code MIT (vitmatte-code-LICENSE.txt); Hugging Face model cards declare
  Apache-2.0 for the weights (vitmatte-weights-LICENSE.txt); trained on Composition-1k /
  Distinctions-646 research datasets - review dataset terms before redistribution.
- BiRefNet HR-matting guide (models\birefnet): MIT (birefnet-LICENSE.txt); trained on research
  matting datasets.
- MobileNetV3-Small classifier (models\classifier): torchvision BSD-3-Clause
  (classifier-torchvision-LICENSE.txt); weights trained on ImageNet-1K (research/benchmark
  dataset terms) - optional friendly labels; falls back to generic object labels when missing.

See THIRD_PARTY_NOTICES.md and Rotoist-LICENSE.txt. CorridorKey 2.0 is NOT part of this package.
