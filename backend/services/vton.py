"""
Interchangeable Virtual Try-On (VTON) Providers & Factory for VESTIQ.

Includes:
  - `PhotoRoomTryOnProvider` (`photoroom` / `photoroom_sandbox`): PhotoRoom `v2/edit`
    Virtual Model API with size-calibrated framing, pose & scene presets, accessory
    placement, and automatic live/sandbox failover keys.
  - `FashnVtonProvider` (`fashn_vton`): Local CUDA GPU adapter for Apache-2.0
    `fashn-ai/fashn-vton-1.5` (>= 8 GB VRAM).
"""

from __future__ import annotations

import io
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx
from PIL import Image, ImageDraw

from backend.core import get_settings

PHOTOROOM_V2_EDIT_URL = "https://image-api.photoroom.com/v2/edit"

ALLOWED_POSES = {"standing", "walkingforward", "crossedarms", "handinpocket"}
ALLOWED_SCENES = {"studio", "street", "cafe", "beach", "sunset"}

SIZE_FIT_SCALE: Dict[str, float] = {
    "XS": 0.90,
    "S": 0.95,
    "M": 1.00,
    "L": 1.06,
    "XL": 1.12,
    "XXL": 1.18,
    "Free Size": 1.02,
}

_SSL_INJECTED = False


def _ensure_system_ssl() -> None:
    global _SSL_INJECTED
    if not _SSL_INJECTED:
        try:
            import truststore

            truststore.inject_into_ssl()
        except Exception:
            pass
        _SSL_INJECTED = True


@dataclass
class TryOnInput:
    job_id: str
    person_image_path: Path
    garment_image_path: Path
    garment_category: str
    garment_type: str
    product_name: str
    selected_size: str
    output_dir: Path
    pose: str = "standing"
    scene: str = "studio"
    progress_callback: Optional[Callable[[int, str], None]] = None


@dataclass
class TryOnResult:
    output_image_path: Path
    comparison_image_path: Path
    provider_name: str
    is_diffusion_ai: bool
    inference_seconds: float
    width: int
    height: int
    disclaimer: str
    metadata: Dict[str, Any] = field(default_factory=dict)


class BaseTryOnProvider(ABC):
    provider_name: str = "base"
    is_diffusion_ai: bool = False
    license_name: str = "Unknown"

    @abstractmethod
    def is_available(self) -> tuple[bool, str]:
        """Return (is_ready, status_detail)."""

    @abstractmethod
    def describe_capabilities(self) -> Dict[str, Any]:
        """Return provider metadata, license, and hardware requirements."""

    @abstractmethod
    def generate(self, request: TryOnInput) -> TryOnResult:
        """Execute virtual try-on inference and save output + comparison images."""


def _prepare_size_framed_garment(
    garment_path: Path, selected_size: str, garment_type: str
) -> bytes:
    cutout_path = garment_path.with_name(f"{garment_path.stem}_cutout.png")
    src = cutout_path if cutout_path.exists() else garment_path
    is_accessory = garment_type in ("cap", "handbag", "coolers")
    scale = 1.0 if is_accessory else SIZE_FIT_SCALE.get(selected_size, 1.0)

    with Image.open(src) as img:
        rgba = img.convert("RGBA")
        if abs(scale - 1.0) > 0.01:
            w, h = rgba.size
            new_w = max(64, int(w * scale))
            resized = rgba.resize((new_w, h), Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", (max(w, new_w), h), (246, 243, 238, 0))
            canvas.paste(resized, ((canvas.width - new_w) // 2, 0), resized)
            rgba = canvas

        bg = Image.new("RGB", rgba.size, (246, 243, 238))
        bg.paste(rgba, mask=rgba.split()[3])
        buf = io.BytesIO()
        bg.save(buf, format="PNG")
        return buf.getvalue()


def _build_virtual_model_prompt(request: TryOnInput) -> str:
    gtype = (request.garment_type or "upper_body").lower()
    sz = request.selected_size
    if gtype == "cap":
        return (
            "Place this cap naturally on top of the person's head as a worn accessory while keeping "
            "their face, identity, and existing outfit completely intact."
        )
    if gtype == "handbag":
        return (
            "Have the person naturally hold or carry this handbag by its handle or strap as a fashion "
            "accessory while keeping their face, identity, and existing outfit completely intact."
        )
    if gtype == "coolers":
        return (
            "Place these sunglasses/coolers naturally on the person's face over their eyes while keeping "
            "their facial features, hair, and existing outfit completely intact."
        )
    return (
        f"Dress the person naturally in this {request.garment_category or 'garment'} in size {sz} fit "
        f"while preserving the person's face and identity."
    )


class PhotoRoomTryOnProvider(BaseTryOnProvider):
    is_diffusion_ai = True
    license_name = "PhotoRoom API (Commercial / Sandbox Key)"

    def __init__(self, sandbox: bool = False) -> None:
        self.sandbox = sandbox
        self.provider_name = "photoroom_sandbox" if sandbox else "photoroom"

    def _get_keys(self) -> List[Tuple[str, str]]:
        cfg = get_settings()
        candidates = (
            [("default_sandbox", cfg.PHOTOROOM_SANDBOX_KEY), ("vestiq_sandbox", cfg.PHOTOROOM_VESTIQ_SANDBOX_KEY)]
            if self.sandbox
            else [("default_live", cfg.PHOTOROOM_LIVE_KEY), ("vestiq_live", cfg.PHOTOROOM_VESTIQ_LIVE_KEY)]
        )
        return [(label, key.strip()) for label, key in candidates if key and key.strip()]

    def is_available(self) -> tuple[bool, str]:
        keys = self._get_keys()
        if not keys:
            return False, f"No PhotoRoom {'sandbox' if self.sandbox else 'live'} API key configured in .env."
        return True, f"PhotoRoom v2/edit ({'Sandbox' if self.sandbox else 'Live'}) ready with {len(keys)} key(s)."

    def describe_capabilities(self) -> Dict[str, Any]:
        ready, reason = self.is_available()
        return {
            "provider_name": self.provider_name,
            "display_name": f"PhotoRoom Virtual Model API ({'Sandbox' if self.sandbox else 'Live'})",
            "model_id": "photoroom/v2-edit-virtual-model",
            "license": self.license_name,
            "is_diffusion_ai": True,
            "weight_size_gb": 0.0,
            "hardware_requirements": "Cloud API via HTTPS (x-api-key)",
            "supported_categories": ["upper_body", "lower_body", "full_body", "cap", "handbag", "coolers"],
            "supported_poses": sorted(ALLOWED_POSES),
            "supported_scenes": sorted(ALLOWED_SCENES),
            "available_on_this_host": ready,
            "status_detail": reason,
        }

    def generate(self, request: TryOnInput) -> TryOnResult:
        keys = self._get_keys()
        if not keys:
            raise RuntimeError("PhotoRoom API key not configured.")

        _ensure_system_ssl()
        start = time.perf_counter()

        if request.progress_callback:
            request.progress_callback(20, "Preparing size-calibrated garment & customer portrait...")

        garment_bytes = _prepare_size_framed_garment(
            request.garment_image_path, request.selected_size, request.garment_type
        )
        person_bytes = request.person_image_path.read_bytes()
        pose = request.pose if request.pose in ALLOWED_POSES else "standing"
        scene = request.scene if request.scene in ALLOWED_SCENES else "studio"
        vm_prompt = _build_virtual_model_prompt(request)

        if request.progress_callback:
            request.progress_callback(
                50, f"Generating outfit try-on via PhotoRoom ({'Sandbox' if self.sandbox else 'Live'})..."
            )

        last_error = "Unknown PhotoRoom API error"
        used_key_label = ""
        response_bytes: Optional[bytes] = None

        for label, api_key in keys:
            try:
                resp = httpx.post(
                    PHOTOROOM_V2_EDIT_URL,
                    headers={"x-api-key": api_key},
                    files={
                        "imageFile": ("garment.png", garment_bytes, "image/png"),
                        "virtualModel.model.custom.imageFile": (
                            request.person_image_path.name,
                            person_bytes,
                            "image/png",
                        ),
                    },
                    data={
                        "virtualModel.mode": "ai.auto",
                        "virtualModel.prompt": vm_prompt,
                        "virtualModel.pose": pose,
                        "virtualModel.scene.preset.name": scene,
                        "removeBackground": "false",
                        "referenceBox": "originalImage",
                    },
                    timeout=90.0,
                )
                if resp.status_code == 200 and resp.content:
                    response_bytes = resp.content
                    used_key_label = label
                    break
                last_error = f"PhotoRoom HTTP {resp.status_code} ({label}): {resp.text[:250]}"
            except Exception as exc:
                last_error = f"PhotoRoom connection error ({label}): {exc}"

        if response_bytes is None:
            raise RuntimeError(last_error)

        if request.progress_callback:
            request.progress_callback(85, "Saving try-on result & comparison...")

        out_pil = Image.open(io.BytesIO(response_bytes)).convert("RGB")
        request.output_dir.mkdir(parents=True, exist_ok=True)
        out_path = request.output_dir / f"{request.job_id}_result.png"
        comp_path = request.output_dir / f"{request.job_id}_comparison.png"
        out_pil.save(out_path, format="PNG")

        with Image.open(request.person_image_path) as p_orig:
            orig_rgb = p_orig.convert("RGB").resize(out_pil.size, Image.Resampling.LANCZOS)

        comp = Image.new("RGB", (out_pil.width * 2, out_pil.height), (246, 243, 238))
        comp.paste(orig_rgb, (0, 0))
        comp.paste(out_pil, (out_pil.width, 0))
        cdraw = ImageDraw.Draw(comp)
        cdraw.rectangle([16, out_pil.height - 44, 210, out_pil.height - 14], fill=(20, 20, 22))
        cdraw.text((26, out_pil.height - 36), "ORIGINAL PHOTO", fill=(244, 240, 232))
        cdraw.rectangle(
            [out_pil.width + 16, out_pil.height - 44, out_pil.width + 360, out_pil.height - 14],
            fill=(20, 20, 22),
        )
        cdraw.text(
            (out_pil.width + 26, out_pil.height - 36),
            f"PHOTOROOM TRY-ON | SIZE {request.selected_size}",
            fill=(244, 240, 232),
        )
        comp.save(comp_path, format="PNG")

        elapsed = round(time.perf_counter() - start, 2)
        if request.progress_callback:
            request.progress_callback(100, "PhotoRoom virtual try-on completed.")

        return TryOnResult(
            output_image_path=out_path,
            comparison_image_path=comp_path,
            provider_name=self.provider_name,
            is_diffusion_ai=True,
            inference_seconds=elapsed,
            width=out_pil.width,
            height=out_pil.height,
            disclaimer=(
                f"Generated via PhotoRoom v2/edit Virtual Model API ({'Sandbox Watermarked' if self.sandbox else 'Live'}) "
                f"with Size {request.selected_size} proportion framing, pose='{pose}', scene='{scene}'. "
                "Try-on previews are visual approximations and do not guarantee exact physical garment fit."
            ),
            metadata={
                "key_used": used_key_label,
                "sandbox": self.sandbox,
                "pose": pose,
                "scene": scene,
                "size_fit_scale": SIZE_FIT_SCALE.get(request.selected_size, 1.0),
            },
        )


class FashnVtonProvider(BaseTryOnProvider):
    """Interchangeable CUDA GPU Adapter for FASHN VTON v1.5 (Apache-2.0, >= 8 GB VRAM)."""

    provider_name = "fashn_vton"
    is_diffusion_ai = True
    license_name = "Apache-2.0"

    def is_available(self) -> tuple[bool, str]:
        try:
            import torch
        except (ImportError, OSError) as exc:
            return (
                False,
                f"FASHN VTON v1.5 (Apache-2.0) requires PyTorch + NVIDIA CUDA GPU (>= 8 GB VRAM). "
                f"Unavailable on this host ({type(exc).__name__}).",
            )
        if not torch.cuda.is_available():
            return False, "FASHN VTON v1.5 requires an NVIDIA CUDA GPU (>= 8 GB VRAM)."
        try:
            vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024**3)
            if vram_gb < 7.5:
                return False, f"Detected GPU has {vram_gb:.1f} GB VRAM; requires >= 8 GB VRAM."
        except Exception as exc:
            return False, f"Unable to verify CUDA VRAM: {exc}"
        try:
            import fashn_vton  # type: ignore  # noqa: F401
        except ImportError:
            return False, "CUDA GPU detected, but optional `fashn-vton` package is not installed."
        return True, "CUDA GPU and fashn-vton ready."

    def describe_capabilities(self) -> Dict[str, Any]:
        ready, reason = self.is_available()
        return {
            "provider_name": self.provider_name,
            "display_name": "FASHN VTON v1.5 (Local CUDA Diffusion)",
            "model_id": "fashn-ai/fashn-vton-1.5",
            "license": self.license_name,
            "is_diffusion_ai": True,
            "weight_size_gb": 2.0,
            "hardware_requirements": "NVIDIA CUDA GPU >= 8 GB VRAM, 16 GB RAM",
            "supported_categories": ["tops", "bottoms", "one-pieces"],
            "available_on_this_host": ready,
            "status_detail": reason,
        }

    def generate(self, request: TryOnInput) -> TryOnResult:
        ready, reason = self.is_available()
        if not ready:
            raise RuntimeError(reason)

        start = time.perf_counter()
        from fashn_vton import TryOnPipeline  # type: ignore

        pipeline = TryOnPipeline(weights_dir="./models/fashn-vton")
        cat_map = {"upper_body": "tops", "lower_body": "bottoms", "full_body": "one-pieces"}
        fashn_cat = cat_map.get(request.garment_type, "tops")

        person_img = Image.open(request.person_image_path).convert("RGB")
        garment_img = Image.open(request.garment_image_path).convert("RGB")
        out_img = pipeline(
            person_image=person_img, garment_image=garment_img, category=fashn_cat, num_timesteps=25
        ).images[0].convert("RGB")

        request.output_dir.mkdir(parents=True, exist_ok=True)
        out_path = request.output_dir / f"{request.job_id}_result.png"
        comp_path = request.output_dir / f"{request.job_id}_comparison.png"
        out_img.save(out_path, format="PNG")

        comp = Image.new("RGB", (out_img.width * 2, out_img.height))
        comp.paste(person_img.resize(out_img.size, Image.Resampling.LANCZOS), (0, 0))
        comp.paste(out_img, (out_img.width, 0))
        comp.save(comp_path, format="PNG")

        return TryOnResult(
            output_image_path=out_path,
            comparison_image_path=comp_path,
            provider_name=self.provider_name,
            is_diffusion_ai=True,
            inference_seconds=round(time.perf_counter() - start, 2),
            width=out_img.width,
            height=out_img.height,
            disclaimer=(
                "Generated locally using FASHN VTON v1.5 (Apache-2.0). "
                "Virtual try-on previews do not guarantee exact physical garment fit or sizing."
            ),
            metadata={"model_id": "fashn-ai/fashn-vton-1.5", "category": fashn_cat},
        )


PROVIDERS: Dict[str, BaseTryOnProvider] = {
    "photoroom": PhotoRoomTryOnProvider(sandbox=False),
    "photoroom_sandbox": PhotoRoomTryOnProvider(sandbox=True),
    "fashn_vton": FashnVtonProvider(),
}


def _probe_cuda() -> tuple[bool, str | None]:
    try:
        import torch

        if torch.cuda.is_available():
            return True, torch.cuda.get_device_name(0)
    except (ImportError, OSError):
        pass
    return False, None


def get_vton_provider(preferred: str | None = None) -> BaseTryOnProvider:
    cfg = get_settings()
    mode = (preferred or cfg.VTON_PROVIDER or "auto").strip().lower()
    if mode == "auto":
        pr_key = "photoroom_sandbox" if cfg.PHOTOROOM_DEFAULT_MODE == "sandbox" else "photoroom"
        pr_provider = PROVIDERS[pr_key]
        if pr_provider.is_available()[0]:
            return pr_provider
        fashn = PROVIDERS["fashn_vton"]
        ready, reason = fashn.is_available()
        if ready:
            return fashn
        raise RuntimeError(
            f"No Virtual Try-On provider ready. Configure PhotoRoom keys in .env or use CUDA >= 8 GB VRAM. ({reason})"
        )
    if mode not in PROVIDERS:
        raise ValueError(f"Unknown VTON provider '{mode}'. Available: {list(PROVIDERS.keys())}")
    provider = PROVIDERS[mode]
    ready, reason = provider.is_available()
    if not ready:
        raise RuntimeError(reason)
    return provider


def get_vton_capabilities() -> Dict[str, Any]:
    cuda_available, gpu_name = _probe_cuda()
    try:
        active = get_vton_provider("auto")
        active_name, active_diff = active.provider_name, active.is_diffusion_ai
    except RuntimeError:
        active_name, active_diff = "unavailable", False

    return {
        "cuda_available": cuda_available,
        "gpu_name": gpu_name,
        "configured_mode": get_settings().VTON_PROVIDER,
        "active_provider": active_name,
        "active_is_diffusion_ai": active_diff,
        "providers": [p.describe_capabilities() for p in PROVIDERS.values()],
    }
