# VESTIQ — System Environment Inspection Report

Generated during initial project setup and verified through runtime testing.

## 1. Hardware & OS Inspection

| Component | Observed Value |
|---|---|
| Operating System | Windows 11 (`Windows-11-10.0.26300-SP0`, `AMD64`) |
| CPU | 8 logical processors |
| System RAM | 15.76 GB Total Physical Memory (~6.99 GB available at inspection time) |
| Storage (`E:\`) | 146.48 GB total / 98.04 GB free |
| Storage (`C:\`) | 182.51 GB total / 77.25 GB free |
| Dedicated NVIDIA GPU | None detected (`nvidia-smi` unavailable) |
| Display Adapter | Intel(R) UHD Graphics (integrated) |
| CUDA Availability | Not available (`CPU-only` execution environment) |

## 2. Software Runtime & OS Policy Inspection

| Runtime | Version & Observed Behavior |
|---|---|
| Python | 3.15.2 (64-bit AMD64, `C:\Users\user\AppData\Local\Programs\Python\Python315\python.exe`), `pip 26.2.2` in `E:\VestIQ\.venv` |
| Node.js / npm | `v20.18.0` / `10.8.2` |
| Windows Application Control | Host enforces Windows Application Control (`WinError 4551`), blocking unsigned native `.pyd`/`.dll` files (`pip.exe`, `torch/lib/shm.dll`, `sklearn/_check_build.pyd`, `mediapipe_c_bindings`, `rollup.win32-x64-msvc.node`, and SQLAlchemy Cython `.pyd`s). |

## 3. Verified Runtime Adaptations & Local AI Feasibility

- **SQLAlchemy 2.1.10**: Built in pure-Python wheel mode (`--no-binary sqlalchemy`) so zero Cython `.pyd` binaries are required.
- **OpenCV (`opencv-python 5.1.0.95`) + OpenCV DNN (`cv2.dnn`)**: Loads cleanly under Windows Application Control and runs local CPU neural inference via `mobilenetv2-12.onnx` (Apache-2.0, ~13.96 MB) alongside Haar Cascade, Background/GrabCut Segmentation, and CIE `L*a*b*` ITA° colorimetry.
- **Recommender Tiering**: Pre-wired to use `patrickjohncyh/fashion-clip` (MIT License, ~605 MB) when PyTorch is permitted on the host OS, automatically falling back to `opencv-dnn-mobilenetv2-12.onnx` (Apache-2.0) + pure-NumPy TF-IDF cosine similarity on restricted hosts.
- **Virtual Try-On Interchangeable Provider Architecture**:
  - **Active CPU Provider (`cpu_pose_warp`)**: Local pose/silhouette estimation + OpenCV perspective/mesh garment warping and lighting/occlusion compositing (runs in ~1–3s on CPU; transparently labeled as CPU Pose-Guided Garment Warping).
  - **GPU Diffusion Provider (`fashn_vton`, `fashn-ai/fashn-vton-1.5`)**: Apache-2.0 licensed MMDiT virtual try-on (~2 GB weights, requires CUDA GPU >= 8 GB VRAM). Pre-wired as an interchangeable adapter ready for GPU hardware; refuses silent faking when GPU/PyTorch requirements are unmet.
- **Frontend Build**: Vite configured with `@rollup/wasm-node` override in `frontend/package.json` so builds run in pure WebAssembly without native `.node` DLLs.
