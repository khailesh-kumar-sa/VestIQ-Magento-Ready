"""
Computer Vision & Visual Characteristic Analyzer for VESTIQ.

Uses MediaPipe Pose Landmarker + Selfie Segmenter (Apache-2.0) and OpenCV
CIE L*a*b* colorimetry (ITA angle) to extract objective, non-judgmental
visual characteristics from customer photographs:
  - Person / body framing & pose keypoints (shoulders, hips, torso proportions)
  - Human segmentation coverage & lighting quality
  - Objective skin-tone category (ITA° scale) + undertone (Warm / Cool / Neutral)
  - Dominant garment color currently visible in the photograph
  - Recommended color harmonies based strictly on color theory

No subjective attractiveness judgments are ever computed or returned.
"""

from __future__ import annotations

import math
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

from backend.core import get_settings

settings = get_settings()
_MEDIAPIPE_UNAVAILABLE = False

POSE_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
)
SEG_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/image_segmenter/"
    "selfie_segmenter/float16/1/selfie_segmenter.tflite"
)

SKIN_TONE_CATEGORIES = [
    "Very Light / Fair",
    "Light",
    "Intermediate / Medium",
    "Tan / Olive",
    "Brown / Rich",
    "Deep / Dark",
]

SKIN_TONE_PALETTES: Dict[str, List[str]] = {
    "Very Light / Fair": ["Navy", "Emerald", "Burgundy", "Charcoal", "Blush Rose", "Sage Green"],
    "Light": ["Midnight Blue", "Terracotta", "Olive", "Plum", "Sky Blue", "Camel"],
    "Intermediate / Medium": ["Emerald", "Ivory", "Burgundy", "Navy", "Champagne Gold", "Charcoal"],
    "Tan / Olive": ["Off-White", "Crimson", "Mustard", "Midnight Blue", "Terracotta", "Emerald"],
    "Brown / Rich": ["Ivory", "Saffron Gold", "Emerald", "Crimson", "Champagne Gold", "Pure White"],
    "Deep / Dark": ["Pure White", "Saffron Gold", "Blush Rose", "Sky Blue", "Emerald", "Champagne Gold"],
}


def _ensure_mediapipe_models() -> Tuple[Optional[Path], Optional[Path]]:
    """Ensure lightweight MediaPipe Apache-2.0 task models exist locally."""
    mp_dir = settings.models_path / "mediapipe"
    mp_dir.mkdir(parents=True, exist_ok=True)
    pose_path = mp_dir / "pose_landmarker_lite.task"
    seg_path = mp_dir / "selfie_segmenter.tflite"

    if settings.ALLOW_MODEL_DOWNLOAD:
        for path, url in [(pose_path, POSE_MODEL_URL), (seg_path, SEG_MODEL_URL)]:
            if not path.exists() or path.stat().st_size < 1024:
                try:
                    urllib.request.urlretrieve(url, str(path))
                except Exception:
                    if path.exists() and path.stat().st_size < 1024:
                        path.unlink(missing_ok=True)
    return (
        pose_path if pose_path.exists() else None,
        seg_path if seg_path.exists() else None,
    )


def _detect_pose_mediapipe(rgb_img: np.ndarray) -> Dict[str, Any]:
    """Detect 33 BlazePose landmarks using MediaPipe Tasks (or OpenCV Haar fallback)."""
    global _MEDIAPIPE_UNAVAILABLE
    h, w = rgb_img.shape[:2]
    pose_path = None if _MEDIAPIPE_UNAVAILABLE else _ensure_mediapipe_models()[0]

    # Try MediaPipe Tasks API first (standard in MediaPipe >= 0.10 / 1.x)
    if pose_path is not None and not _MEDIAPIPE_UNAVAILABLE:
        try:
            import mediapipe as mp
            from mediapipe.tasks import python as mp_python
            from mediapipe.tasks.python import vision

            base_options = mp_python.BaseOptions(model_asset_path=str(pose_path))
            options = vision.PoseLandmarkerOptions(
                base_options=base_options,
                running_mode=vision.RunningMode.IMAGE,
                min_pose_detection_confidence=0.35,
            )
            with vision.PoseLandmarker.create_from_options(options) as landmarker:
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_img)
                result = landmarker.detect(mp_image)
                if result.pose_landmarks and len(result.pose_landmarks) > 0:
                    lms = result.pose_landmarks[0]
                    pts = {
                        "nose": (lms[0].x * w, lms[0].y * h, lms[0].visibility),
                        "left_shoulder": (lms[11].x * w, lms[11].y * h, lms[11].visibility),
                        "right_shoulder": (lms[12].x * w, lms[12].y * h, lms[12].visibility),
                        "left_elbow": (lms[13].x * w, lms[13].y * h, lms[13].visibility),
                        "right_elbow": (lms[14].x * w, lms[14].y * h, lms[14].visibility),
                        "left_hip": (lms[23].x * w, lms[23].y * h, lms[23].visibility),
                        "right_hip": (lms[24].x * w, lms[24].y * h, lms[24].visibility),
                        "left_knee": (lms[25].x * w, lms[25].y * h, lms[25].visibility),
                        "right_knee": (lms[26].x * w, lms[26].y * h, lms[26].visibility),
                    }
                    return {"detected": True, "source": "mediapipe_pose_landmarker", "keypoints": pts}
        except OSError:
            _MEDIAPIPE_UNAVAILABLE = True
        except Exception:
            pass

    # Fallback: MediaPipe legacy solutions if present
    if not _MEDIAPIPE_UNAVAILABLE:
        try:
            import mediapipe as mp

            if hasattr(mp, "solutions") and hasattr(mp.solutions, "pose"):
                with mp.solutions.pose.Pose(static_image_mode=True, min_detection_confidence=0.35) as pose:
                    res = pose.process(rgb_img)
                    if res.pose_landmarks:
                        lms = res.pose_landmarks.landmark
                        pts = {
                            "nose": (lms[0].x * w, lms[0].y * h, lms[0].visibility),
                            "left_shoulder": (lms[11].x * w, lms[11].y * h, lms[11].visibility),
                            "right_shoulder": (lms[12].x * w, lms[12].y * h, lms[12].visibility),
                            "left_elbow": (lms[13].x * w, lms[13].y * h, lms[13].visibility),
                            "right_elbow": (lms[14].x * w, lms[14].y * h, lms[14].visibility),
                            "left_hip": (lms[23].x * w, lms[23].y * h, lms[23].visibility),
                            "right_hip": (lms[24].x * w, lms[24].y * h, lms[24].visibility),
                            "left_knee": (lms[25].x * w, lms[25].y * h, lms[25].visibility),
                            "right_knee": (lms[26].x * w, lms[26].y * h, lms[26].visibility),
                        }
                        return {"detected": True, "source": "mediapipe_solutions_pose", "keypoints": pts}
        except OSError:
            _MEDIAPIPE_UNAVAILABLE = True
        except Exception:
            pass

    # Fallback 2: OpenCV Haar Face + HOG People Detector + Silhouette Anthropometrics
    try:
        gray = cv2.cvtColor(rgb_img, cv2.COLOR_RGB2GRAY)
        face_cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        )
        faces = face_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(30, 30))
        if len(faces) > 0:
            fx, fy, fw, fh = sorted(faces, key=lambda b: b[2] * b[3], reverse=True)[0]
            cx = fx + fw / 2.0
            shoulder_y = fy + fh * 1.45
            hip_y = min(h * 0.85, shoulder_y + fw * 2.15)
            half_sh = max(fw * 1.35, w * 0.16)
            pts = {
                "nose": (cx, fy + fh * 0.55, 0.9),
                "left_shoulder": (min(w - 10, cx + half_sh), shoulder_y, 0.8),
                "right_shoulder": (max(10, cx - half_sh), shoulder_y, 0.8),
                "left_hip": (min(w - 10, cx + half_sh * 0.78), hip_y, 0.7),
                "right_hip": (max(10, cx - half_sh * 0.78), hip_y, 0.7),
            }
            return {"detected": True, "source": "opencv_haar_face_pose", "keypoints": pts}
    except Exception:
        pass

    return {"detected": False, "source": "anthropometric_fallback", "keypoints": {}}


def segment_person_mask(rgb_img: np.ndarray) -> Tuple[np.ndarray, str]:
    """
    Generate a [0..255] uint8 foreground person mask using MediaPipe Selfie Segmenter
    (or OpenCV GrabCut fallback if unavailable).
    """
    global _MEDIAPIPE_UNAVAILABLE
    h, w = rgb_img.shape[:2]
    seg_path = None if _MEDIAPIPE_UNAVAILABLE else _ensure_mediapipe_models()[1]

    if seg_path is not None and not _MEDIAPIPE_UNAVAILABLE:
        try:
            import mediapipe as mp
            from mediapipe.tasks import python as mp_python
            from mediapipe.tasks.python import vision

            base_options = mp_python.BaseOptions(model_asset_path=str(seg_path))
            options = vision.ImageSegmenterOptions(
                base_options=base_options,
                running_mode=vision.RunningMode.IMAGE,
                output_confidence_masks=True,
                output_category_mask=False,
            )
            with vision.ImageSegmenter.create_from_options(options) as segmenter:
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_img)
                result = segmenter.segment(mp_image)
                if result.confidence_masks:
                    conf = result.confidence_masks[-1].numpy_view()
                    if conf.ndim == 3:
                        conf = conf[:, :, 0]
                    mask = np.clip(conf * 255.0, 0, 255).astype(np.uint8)
                    if np.mean(mask > 128) > 0.04:
                        return mask, "mediapipe_selfie_segmenter"
        except OSError:
            _MEDIAPIPE_UNAVAILABLE = True
        except Exception:
            pass

    # Fallback: OpenCV center-prior GrabCut + background difference
    try:
        bg_sample = np.median(
            np.concatenate([rgb_img[:20, :, :].reshape(-1, 3), rgb_img[:, :20, :].reshape(-1, 3)]),
            axis=0,
        )
        diff = np.linalg.norm(rgb_img.astype(np.float32) - bg_sample.astype(np.float32), axis=2)
        fg_mask = (diff > 22.0).astype(np.uint8) * 255
        if np.mean(fg_mask > 0) > 0.06:
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
            fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, kernel)
            return fg_mask, "opencv_background_segmentation"
    except Exception:
        pass

    # Conservative center ellipse fallback
    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.ellipse(mask, (w // 2, int(h * 0.52)), (int(w * 0.28), int(h * 0.44)), 0, 0, 360, 255, -1)
    return mask, "center_silhouette_fallback"


def _estimate_skin_tone(rgb_img: np.ndarray, keypoints: Dict[str, Any]) -> Dict[str, Any]:
    """
    Estimate objective skin-tone category using CIE L*a*b* Individual Typology Angle (ITA°)
    within detected facial/neck skin pixels or YCrCb skin-chroma mask.
    """
    h, w = rgb_img.shape[:2]

    # Define candidate head/face ROI from pose nose or default upper-center portrait region
    if "nose" in keypoints:
        nx, ny, _ = keypoints["nose"]
        cx, cy = int(nx), int(ny)
        rx, ry = max(24, int(w * 0.12)), max(24, int(h * 0.10))
    else:
        cx, cy = w // 2, int(h * 0.18)
        rx, ry = int(w * 0.14), int(h * 0.12)

    x1, y1 = max(0, cx - rx), max(0, cy - ry)
    x2, y2 = min(w, cx + rx), min(h, cy + ry)
    roi = rgb_img[y1:y2, x1:x2]
    if roi.size == 0:
        roi = rgb_img

    # Use YCrCb skin chrominance mask (robust across lighting & skin tones)
    ycrcb = cv2.cvtColor(roi, cv2.COLOR_RGB2YCrCb)
    skin_mask = cv2.inRange(ycrcb, np.array([25, 130, 75]), np.array([250, 178, 132]))

    # If facial ROI has enough skin pixels, sample them; otherwise sample center of face ROI
    if np.count_nonzero(skin_mask) >= 50:
        skin_pixels_rgb = roi[skin_mask > 0]
    else:
        ch, cw = roi.shape[:2]
        skin_pixels_rgb = roi[ch // 4 : (3 * ch) // 4, cw // 4 : (3 * cw) // 4].reshape(-1, 3)

    # Convert sampled pixels to CIE Lab
    sample_patch = skin_pixels_rgb.reshape(-1, 1, 3).astype(np.uint8)
    lab = cv2.cvtColor(sample_patch, cv2.COLOR_RGB2Lab).reshape(-1, 3).astype(np.float32)

    # OpenCV Lab scaling: L in [0,255] -> [0,100], a & b shifted by +128
    L_star = float(np.median(lab[:, 0]) * (100.0 / 255.0))
    a_star = float(np.median(lab[:, 1]) - 128.0)
    b_star = float(np.median(lab[:, 2]) - 128.0)

    ita_deg = math.degrees(math.atan2(L_star - 50.0, max(1e-5, b_star)))

    if ita_deg > 55:
        category = "Very Light / Fair"
    elif ita_deg > 41:
        category = "Light"
    elif ita_deg > 28:
        category = "Intermediate / Medium"
    elif ita_deg > 10:
        category = "Tan / Olive"
    elif ita_deg > -30:
        category = "Brown / Rich"
    else:
        category = "Deep / Dark"

    if b_star - a_star > 6.5:
        undertone = "Warm"
    elif a_star - b_star > 2.5 or b_star < 9.0:
        undertone = "Cool"
    else:
        undertone = "Neutral"

    return {
        "skin_tone_category": category,
        "undertone": undertone,
        "ita_angle_degrees": round(ita_deg, 1),
        "lab_median": {"L": round(L_star, 1), "a": round(a_star, 1), "b": round(b_star, 1)},
        "confidence": "high" if np.count_nonzero(skin_mask) >= 120 else "moderate",
        "recommended_palette": SKIN_TONE_PALETTES.get(category, []),
    }


def _describe_dominant_color(rgb_tuple: Tuple[int, int, int]) -> str:
    r, g, b = rgb_tuple
    brightness = (r + g + b) / 3.0
    if brightness > 225 and max(r, g, b) - min(r, g, b) < 25:
        return "Ivory / White"
    if brightness < 52:
        return "Black / Charcoal"
    if max(r, g, b) - min(r, g, b) < 22:
        return "Neutral Grey"
    if r >= g and r >= b:
        return "Warm Red / Burgundy" if g < 100 else "Terracotta / Gold"
    if g >= r and g >= b:
        return "Olive / Emerald"
    return "Navy / Blue"


def analyze_customer_image(image_path: Path) -> Dict[str, Any]:
    """
    Run full local computer-vision analysis on a customer photograph.
    Returns objective geometric, lighting, and colorimetric attributes.
    """
    with Image.open(image_path) as pil_img:
        pil_rgb = pil_img.convert("RGB")
        orig_w, orig_h = pil_rgb.size
        # Downscale cleanly for fast deterministic CPU analysis while keeping aspect ratio
        max_dim = 768
        scale = min(1.0, max_dim / max(orig_w, orig_h))
        proc_w, proc_h = max(64, int(orig_w * scale)), max(64, int(orig_h * scale))
        rgb = np.array(pil_rgb.resize((proc_w, proc_h), Image.Resampling.LANCZOS))

    pose_info = _detect_pose_mediapipe(rgb)
    seg_mask, seg_source = segment_person_mask(rgb)
    skin_info = _estimate_skin_tone(rgb, pose_info.get("keypoints", {}))

    # Lighting quality check
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    mean_luma = float(np.mean(gray))
    std_luma = float(np.std(gray))
    if mean_luma < 65:
        lighting = "Low Light (consider brighter natural lighting for sharper try-on)"
    elif mean_luma > 225:
        lighting = "Overexposed / High Key"
    else:
        lighting = "Balanced Studio / Natural Lighting"

    # Framing & garment visibility check
    fg_ratio = float(np.mean(seg_mask > 128))
    kps = pose_info.get("keypoints", {})
    if pose_info["detected"] and "left_hip" in kps and "left_knee" in kps:
        if kps["left_knee"][2] > 0.45:
            framing = "Full / Three-Quarter Body"
        elif kps["left_hip"][2] > 0.4:
            framing = "Upper & Mid Body"
        else:
            framing = "Upper Body / Portrait"
    else:
        framing = "Upper & Mid Body (Standard Studio Framing)"

    # Dominant torso color currently worn
    y1, y2 = int(proc_h * 0.30), int(proc_h * 0.56)
    x1, x2 = int(proc_w * 0.35), int(proc_w * 0.65)
    torso_patch = rgb[y1:y2, x1:x2]
    med_rgb = tuple(int(v) for v in np.median(torso_patch.reshape(-1, 3), axis=0))

    # Normalized pose keypoints in original pixel space for front-end visualization
    normalized_landmarks = {}
    for name, (kx, ky, vis) in kps.items():
        normalized_landmarks[name] = {
            "x_norm": round(float(kx / proc_w), 4),
            "y_norm": round(float(ky / proc_h), 4),
            "visibility": round(float(vis), 3),
        }

    return {
        "image_dimensions": {"width": orig_w, "height": orig_h},
        "pose_detected": bool(pose_info["detected"]),
        "pose_engine": pose_info["source"],
        "segmentation_engine": seg_source,
        "foreground_coverage_percent": round(fg_ratio * 100.0, 1),
        "framing_type": framing,
        "lighting_assessment": lighting,
        "mean_luminance": round(mean_luma, 1),
        "contrast_std": round(std_luma, 1),
        "skin_tone_category": skin_info["skin_tone_category"],
        "undertone": skin_info["undertone"],
        "ita_angle_degrees": skin_info["ita_angle_degrees"],
        "skin_tone_confidence": skin_info["confidence"],
        "recommended_color_palette": skin_info["recommended_palette"],
        "current_outfit_dominant_rgb": list(med_rgb),
        "current_outfit_color_family": _describe_dominant_color(med_rgb),
        "landmarks": normalized_landmarks,
        "tryon_readiness": "Ready for Virtual Try-On" if fg_ratio > 0.08 else "Ready (Centered Subject Recommended)",
        "ethical_notice": "Visual analysis reports strictly geometric framing, lighting, and colorimetric tone categories without attractiveness scoring.",
    }


def validate_structured_garment_image(
    image_path: Path,
    item_kind: str = "",
    item_name: str = "",
    original_filename: str = "",
) -> None:
    """
    Validate that an uploaded clothing image shows a full, structured, visible garment
    rather than folded clothes. Accessories (cap, handbag, coolers) are exempt from
    human-garment silhouette checks.
    Raises ValueError with clear user-facing instructions if folded clothes are detected.
    """
    kind_low = (item_kind or "").strip().lower()
    text_meta = f"{kind_low} {item_name} {original_filename}".lower()
    if "fold" in text_meta:
        raise ValueError(
            "Folded clothes are not supported. Please provide images of full, structured, and visible clothes."
        )

    # Accessories (cap, handbag, coolers) do not have full-garment sleeve/drape structure
    if kind_low in ("cap", "handbag", "coolers"):
        return

    with Image.open(image_path) as im:
        rgba = im.convert("RGBA")
        arr = np.array(rgba)

    rgb = arr[:, :, :3]
    alpha = arr[:, :, 3]
    h, w = rgb.shape[:2]

    # Build foreground mask from alpha channel if transparent, else border-color subtraction
    if np.any(alpha < 245):
        fg = (alpha > 40).astype(np.uint8) * 255
    else:
        border = np.concatenate(
            [
                rgb[0:8, :, :].reshape(-1, 3),
                rgb[-8:, :, :].reshape(-1, 3),
                rgb[:, 0:8, :].reshape(-1, 3),
                rgb[:, -8:, :].reshape(-1, 3),
            ],
            axis=0,
        )
        bg = np.median(border, axis=0).astype(np.float32)
        dist = np.linalg.norm(rgb.astype(np.float32) - bg, axis=2)
        fg = (dist > 18.0).astype(np.uint8) * 255
        # Mask out potential corner label strips at bottom-left
        fg[int(h * 0.90) :, : int(w * 0.35)] = 0

    contours, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return

    largest = max(contours, key=cv2.contourArea)
    area = float(cv2.contourArea(largest))
    if area < (h * w) * 0.03:
        return

    x, y, bw, bh = cv2.boundingRect(largest)
    if bw < 20 or bh < 20:
        return

    rect_area = float(bw * bh)
    extent = area / max(1.0, rect_area)
    aspect_ratio = bh / float(bw)

    # Measure horizontal width variation across rows inside the garment bounding box
    roi_fg = fg[y : y + bh, x : x + bw] > 0
    row_widths = roi_fg.sum(axis=1).astype(np.float32)
    # Trim top/bottom 8% edge rows to ignore minor collar/hem rounding
    trim = max(1, int(bh * 0.08))
    mid_widths = row_widths[trim : max(trim + 1, bh - trim)]
    max_rw = float(np.max(mid_widths)) if len(mid_widths) else float(bw)
    rel_width_std = float(np.std(mid_widths) / max(1.0, max_rw))

    # A folded shirt/t-shirt/saree forms a dense, uniform block (high extent, compact aspect, low width variation)
    if extent >= 0.85 and aspect_ratio <= 1.65 and rel_width_std < 0.095:
        raise ValueError(
            "Folded clothes detected. Please provide images of full, structured, and visible clothes."
        )
