# VESTIQ — AI Models, Licensing & Hardware Evaluation

## 1. Selected Models & Verified Runtime Stack

| Role | Model / Library | License | Download Size | Hardware Requirements | Observed Host Status |
|---|---|---|---|---|---|
| Multimodal Fashion Embeddings (Tier 1) | `patrickjohncyh/fashion-clip` | **MIT License** (Commercial OK) | ~605 MB weights | CPU/GPU, ~1.1 GB RAM | Pre-wired; skipped on this host because Windows Application Control blocks `torch/lib/shm.dll` |
| Neural Visual Embeddings (Tier 2 — Active) | `mobilenetv2-12.onnx` via OpenCV DNN (`cv2.dnn`) | **Apache-2.0** (Commercial OK) | ~13.96 MB | CPU, <200 MB RAM | **Active & Verified** (`GlobalAveragePool_97` 1280-dim embeddings) |
| Pose & Face Landmarks | MediaPipe `pose_landmarker_lite.task` / OpenCV Haar + Anthropometric Fallback | **Apache-2.0** (Commercial OK) | ~5.8 MB (MediaPipe) / built-in (OpenCV) | CPU, <150 MB RAM | **OpenCV Fallback Active & Verified** (MediaPipe C bindings blocked on host) |
| Human Segmentation | MediaPipe `selfie_segmenter.tflite` / OpenCV Background & Contour Segmentation | **Apache-2.0** | ~0.25 MB / built-in | CPU, <100 MB RAM | **OpenCV Segmentation Active & Verified** |
| Skin-Tone & Lighting Colorimetry | OpenCV CIE `L*a*b*` ITA° + YCrCb | **Apache-2.0** | 0 MB (built-in) | CPU | **Active & Verified** |
| CPU Virtual Try-On | `CpuPoseWarpTryOnProvider` | **Apache-2.0** | Built-in | CPU, <400 MB RAM | **Active Default on CPU** (~1–3s inference; explicitly labeled as Pose-Guided Warping) |
| GPU Diffusion Try-On Adapter | `fashn-ai/fashn-vton-1.5` (`FashnVtonProvider`) | **Apache-2.0** (Commercial OK) | ~2.0 GB weights + DWPose ONNX | **NVIDIA CUDA GPU >= 8 GB VRAM**, 16 GB RAM | **Pre-wired Adapter (Inactive on CPU-only host)** |

## 2. Evaluated & Excluded Virtual Try-On Models

| Model | License | Exclusion Reason |
|---|---|---|
| **IDM-VTON** | `CC BY-NC-SA 4.0` (Non-Commercial) | Non-commercial license; SDXL backbone requires >= 12–16 GB VRAM CUDA GPU. |
| **CatVTON** | `CC BY-NC-SA 4.0` (Non-Commercial) | Non-commercial license; requires CUDA GPU for practical inference (15–60+ min on CPU). |
| **HR-VITON** | `CC BY-NC 4.0` (Non-Commercial) | Non-commercial license; complex human-parsing + GPU requirements. |
| **SegFormer Clothes (`nvidia/mit-*` base)** | NVIDIA Source Code License (Research/Non-Commercial base) | Replaced with Apache-2.0 OpenCV / MediaPipe stack to maintain permissive commercial-friendly licensing. |

## 3. Ethical & Accuracy Boundaries
- Visual analysis computes strictly objective framing, lighting, and CIE L*a*b* ITA° colorimetric categories and allows manual override. No attractiveness scoring is performed.
- Virtual Try-On previews are visual approximations and **never claim to guarantee physical garment fit or sizing**.
- On CPU-only hosts, previews are explicitly labeled as **CPU Pose-Guided Garment Warping** rather than generative diffusion synthesis.
