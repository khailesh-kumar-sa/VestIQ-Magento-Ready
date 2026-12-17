"""
Original Demo Asset Generator for VESTIQ.

Generates:
1. Studio-grade garment product photographs (768x1024 PNGs) with clean silhouettes,
   fabric textures, seam details, and subtle studio lighting — 100% original,
   royalty-free demonstration assets clearly marked as DEMO DATA.
2. Synthetic demonstration customer portraits (768x1024 PNGs) for testing
   and demonstration without using any third-party personal photographs.
"""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont

COLOR_RGB: Dict[str, Tuple[int, int, int]] = {
    "Ivory": (244, 240, 232),
    "Off-White": (248, 246, 240),
    "Pure White": (245, 245, 247),
    "Obsidian Black": (26, 26, 29),
    "Charcoal": (56, 58, 62),
    "Slate Grey": (112, 118, 126),
    "Camel": (193, 154, 107),
    "Sand Beige": (218, 204, 182),
    "Navy": (29, 44, 72),
    "Midnight Blue": (22, 32, 58),
    "Indigo Denim": (52, 78, 118),
    "Sky Blue": (146, 182, 214),
    "Emerald": (28, 96, 72),
    "Sage Green": (136, 158, 134),
    "Olive": (94, 104, 68),
    "Burgundy": (114, 34, 46),
    "Crimson": (158, 34, 44),
    "Blush Rose": (222, 178, 178),
    "Terracotta": (176, 86, 62),
    "Champagne Gold": (214, 188, 136),
    "Saffron Gold": (208, 152, 52),
    "Mustard": (198, 148, 46),
    "Plum": (88, 42, 78),
    "Espresso": (72, 48, 38),
}


def _clamp(val: int) -> int:
    return max(0, min(255, int(val)))


def _shade(rgb: Tuple[int, int, int], factor: float) -> Tuple[int, int, int]:
    return (_clamp(rgb[0] * factor), _clamp(rgb[1] * factor), _clamp(rgb[2] * factor))


def _blend(c1: Tuple[int, int, int], c2: Tuple[int, int, int], t: float) -> Tuple[int, int, int]:
    return (
        _clamp(c1[0] * (1 - t) + c2[0] * t),
        _clamp(c1[1] * (1 - t) + c2[1] * t),
        _clamp(c1[2] * (1 - t) + c2[2] * t),
    )


def _draw_studio_backdrop(w: int, h: int) -> Image.Image:
    """Create a minimalist luxury fashion studio background (ivory/warm stone gradient)."""
    img = Image.new("RGB", (w, h), (246, 243, 238))
    draw = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        c = _blend((249, 247, 243), (235, 230, 221), t * 0.85)
        draw.line([(0, y), (w, y)], fill=c)
    return img


def _apply_fabric_texture(
    garment_layer: Image.Image,
    mask: Image.Image,
    fabric: str,
    base_rgb: Tuple[int, int, int],
    seed: int,
) -> Image.Image:
    """Add subtle realistic weave, ribbing, denim twill, or silk sheen within the garment mask."""
    rng = random.Random(seed)
    w, h = garment_layer.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)

    fab_lower = fabric.lower()
    if "denim" in fab_lower:
        for y in range(0, h, 4):
            alpha = 14 if (y // 4) % 2 == 0 else 6
            odraw.line([(0, y), (w, y)], fill=(255, 255, 255, alpha), width=1)
        for x in range(-h, w, 6):
            odraw.line([(x, 0), (x + h, h)], fill=(20, 30, 50, 12), width=1)
    elif "silk" in fab_lower or "satin" in fab_lower or "banarasi" in fab_lower or "velvet" in fab_lower:
        # Soft vertical drape highlights
        for i in range(6):
            cx = int(w * (0.28 + i * 0.085))
            odraw.line([(cx, int(h * 0.14)), (cx + rng.randint(-12, 12), int(h * 0.88))],
                       fill=(255, 255, 255, 26), width=14)
        if "banarasi" in fab_lower or "silk" in fab_lower:
            # Subtle zari/gold micro motifs
            for y in range(int(h * 0.25), int(h * 0.82), 38):
                for x in range(int(w * 0.25), int(w * 0.75), 38):
                    odraw.ellipse([x - 3, y - 3, x + 3, y + 3], fill=(224, 192, 118, 45))
    elif "knit" in fab_lower or "jersey" in fab_lower or "wool" in fab_lower:
        for x in range(0, w, 5):
            odraw.line([(x, 0), (x, h)], fill=(0, 0, 0, 8), width=1)
    else:
        # Crisp linen / cotton poplin micro-weave
        for y in range(0, h, 6):
            odraw.line([(0, y), (w, y)], fill=(255, 255, 255, 8), width=1)

    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=0.8))
    textured = Image.alpha_composite(garment_layer.convert("RGBA"), overlay)
    # Re-apply exact garment silhouette mask
    r, g, b, _ = textured.split()
    return Image.merge("RGBA", (r, g, b, mask))


def _garment_polygon(shape_kind: str, w: int, h: int) -> Tuple[List[Tuple[int, int]], Dict]:
    """Return clean normalized garment silhouette polygon and detail specs."""
    cx = w // 2
    if shape_kind in ("shirt", "formal_shirt"):
        pts = [
            (cx - 58, 120), (cx + 58, 120),
            (cx + 150, 165), (cx + 255, 420), (cx + 195, 445),
            (cx + 140, 265), (cx + 135, 690),
            (cx - 135, 690), (cx - 140, 265),
            (cx - 195, 445), (cx - 255, 420), (cx - 150, 165),
        ]
        return pts, {"collar": True, "buttons": True, "pocket": True, "hem_curve": True}
    if shape_kind == "tshirt":
        pts = [
            (cx - 64, 130), (cx + 64, 130),
            (cx + 160, 175), (cx + 245, 295), (cx + 185, 330),
            (cx + 140, 255), (cx + 138, 680),
            (cx - 138, 680), (cx - 140, 255),
            (cx - 185, 330), (cx - 245, 295), (cx - 160, 175),
        ]
        return pts, {"crew_neck": True}
    if shape_kind in ("blazer", "suit", "sherwani"):
        bottom_y = 785 if shape_kind == "sherwani" else 715
        pts = [
            (cx - 56, 118), (cx + 56, 118),
            (cx + 168, 160), (cx + 265, 460), (cx + 205, 480),
            (cx + 148, 270), (cx + 152, bottom_y),
            (cx - 152, bottom_y), (cx - 148, 270),
            (cx - 205, 480), (cx - 265, 460), (cx - 168, 160),
        ]
        return pts, {"lapels": shape_kind != "sherwani", "mandarin": shape_kind == "sherwani", "buttons": True}
    if shape_kind in ("trousers", "jeans"):
        pts = [
            (cx - 132, 155), (cx + 132, 155),
            (cx + 150, 390), (cx + 128, 860), (cx + 28, 860),
            (cx + 12, 420), (cx - 12, 420),
            (cx - 28, 860), (cx - 128, 860), (cx - 150, 390),
        ]
        return pts, {"waistband": True, "fly": True, "denim_pockets": shape_kind == "jeans"}
    if shape_kind in ("dress", "gown", "lehenga"):
        flare = 250 if shape_kind in ("gown", "lehenga") else 210
        top_y = 140 if shape_kind != "lehenga" else 160
        pts = [
            (cx - 65, top_y), (cx + 65, top_y),
            (cx + 125, 225), (cx + 100, 400),
            (cx + flare, 865), (cx - flare, 865),
            (cx - 100, 400), (cx - 125, 225),
        ]
        return pts, {"waist_seam": True, "pleats": True}
    if shape_kind in ("kurti",):
        pts = [
            (cx - 60, 125), (cx + 60, 125),
            (cx + 150, 170), (cx + 240, 420), (cx + 185, 440),
            (cx + 135, 265), (cx + 165, 810),
            (cx - 165, 810), (cx - 135, 265),
            (cx - 185, 440), (cx - 240, 420), (cx - 150, 170),
        ]
        return pts, {"yoke_embroidery": True, "side_slits": True}
    if shape_kind in ("folded_shirt", "folded_tshirt", "folded_saree"):
        pts = [
            (cx - 195, 210), (cx + 195, 210),
            (cx + 195, 760), (cx - 195, 760),
        ]
        return pts, {
            "folded": True,
            "folded_collar": shape_kind == "folded_shirt",
            "folded_crew": shape_kind == "folded_tshirt",
            "folded_saree": shape_kind == "folded_saree",
        }
    if shape_kind == "cap":
        pts = [
            (cx - 155, 490), (cx - 140, 320), (cx, 250),
            (cx + 140, 320), (cx + 165, 490),
            (cx + 250, 560), (cx + 80, 610), (cx - 155, 560),
        ]
        return pts, {"cap_panel": True}
    if shape_kind == "handbag":
        pts = [
            (cx - 175, 420), (cx + 175, 420),
            (cx + 205, 810), (cx - 205, 810),
        ]
        return pts, {"handbag_detail": True}
    if shape_kind == "coolers":
        pts = [
            (cx - 265, 415), (cx + 265, 415),
            (cx + 250, 595), (cx + 35, 595), (cx, 485),
            (cx - 35, 595), (cx - 250, 595),
        ]
        return pts, {"coolers_detail": True}
    if shape_kind == "veshti":
        pts = [
            (cx - 140, 165), (cx + 140, 165),
            (cx + 160, 860), (cx - 160, 860),
        ]
        return pts, {"veshti_drape": True}
    # Saree with draped pallu silhouette
    pts = [
        (cx - 95, 130), (cx + 125, 145),
        (cx + 160, 410), (cx + 205, 865),
        (cx - 185, 865), (cx - 150, 440),
        (cx - 195, 240),
    ]
    return pts, {"saree_drape": True}


def _infer_shape_kind(category: str, subcategory: str, name: str) -> str:
    txt = f"{category} {subcategory} {name}".lower()
    if "veshti" in txt or "dhoti" in txt:
        return "veshti"
    if "saree" in txt:
        if "folded" in txt:
            return "folded_saree"
        return "saree"
    if "folded" in txt:
        if "t-shirt" in txt or "tee" in txt:
            return "folded_tshirt"
        return "folded_shirt"
    if "cap" in txt or "hat" in txt:
        return "cap"
    if "handbag" in txt or "tote" in txt or "bag" in txt:
        return "handbag"
    if "cooler" in txt or "sunglass" in txt or "eyewear" in txt:
        return "coolers"
    if "kurti" in txt or "anarkali" in txt or "kurta" in txt:
        if "sherwani" in txt:
            return "sherwani"
        return "kurti"
    if "sherwani" in txt or "bandhgala" in txt:
        return "sherwani"
    if "lehenga" in txt:
        return "lehenga"
    if "gown" in txt:
        return "gown"
    if "dress" in txt:
        return "dress"
    if "jean" in txt or "denim" in txt:
        return "jeans"
    if "trouser" in txt or "pant" in txt or "chino" in txt:
        return "trousers"
    if "blazer" in txt or "suit" in txt or "tuxedo" in txt or "jacket" in txt:
        return "blazer"
    if "t-shirt" in txt or "tee" in txt or "polo" in txt:
        return "tshirt"
    return "shirt"


def generate_product_image(
    out_path: Path,
    product_id: str,
    name: str,
    category: str,
    subcategory: str,
    color_name: str,
    fabric: str,
    seed: int = 42,
) -> Path:
    """
    Generate a clean studio garment PNG (768x1024) on neutral ivory background.
    Also saves a companion transparent RGBA cutout at `<stem>_cutout.png` for crisp VTON warping.
    """
    w, h = 768, 1024
    cx = w // 2
    base_rgb = COLOR_RGB.get(color_name, (120, 118, 114))
    shape_kind = _infer_shape_kind(category, subcategory, name)
    pts, details = _garment_polygon(shape_kind, w, h)

    # 1. Build garment mask
    mask = Image.new("L", (w, h), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.polygon(pts, fill=255)

    # Smooth edges slightly
    mask = mask.filter(ImageFilter.GaussianBlur(radius=1.0))

    # 2. Build base garment layer with vertical subtle cylindrical shading
    garment = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(garment)
    for x in range(w):
        dist = abs(x - cx) / 260.0
        shade_factor = 1.04 - min(0.24, dist * 0.22)
        col = _shade(base_rgb, shade_factor)
        gdraw.line([(x, 0), (x, h)], fill=(*col, 255))

    garment = _apply_fabric_texture(garment, mask, fabric, base_rgb, seed)
    ddraw = ImageDraw.Draw(garment)

    accent = (212, 184, 126) if sum(base_rgb) < 420 else (68, 64, 58)
    seam_col = _shade(base_rgb, 0.72)

    # 3. Garment structural details
    if details.get("collar"):
        ddraw.polygon([(cx - 58, 120), (cx, 175), (cx - 12, 200), (cx - 72, 145)],
                      fill=(*_shade(base_rgb, 0.92), 255), outline=(*seam_col, 220))
        ddraw.polygon([(cx + 58, 120), (cx, 175), (cx + 12, 200), (cx + 72, 145)],
                      fill=(*_shade(base_rgb, 0.92), 255), outline=(*seam_col, 220))
        ddraw.line([(cx, 175), (cx, 688)], fill=(*seam_col, 160), width=2)
    if details.get("crew_neck"):
        ddraw.arc([cx - 64, 108, cx + 64, 180], start=0, end=180, fill=(*seam_col, 220), width=6)
    if details.get("lapels"):
        ddraw.polygon([(cx - 56, 118), (cx - 10, 395), (cx - 98, 265)],
                      fill=(*_shade(base_rgb, 0.86), 255), outline=(*seam_col, 230))
        ddraw.polygon([(cx + 56, 118), (cx + 10, 395), (cx + 98, 265)],
                      fill=(*_shade(base_rgb, 0.86), 255), outline=(*seam_col, 230))
        # Inner crisp shirt V peek
        ddraw.polygon([(cx - 42, 122), (cx + 42, 122), (cx, 330)], fill=(246, 244, 240, 240))
    if details.get("mandarin"):
        ddraw.rectangle([cx - 52, 108, cx + 52, 142], fill=(*_shade(base_rgb, 0.88), 255),
                        outline=(*accent, 230), width=2)
        ddraw.line([(cx, 142), (cx, 520)], fill=(*accent, 210), width=3)
    if details.get("buttons"):
        start_y = 220 if not details.get("lapels") else 405
        for by in range(start_y, 640, 62):
            ddraw.ellipse([cx - 6, by - 6, cx + 6, by + 6], fill=(*accent, 230), outline=(*seam_col, 200))
    if details.get("waistband"):
        ddraw.rectangle([cx - 134, 155, cx + 134, 198], fill=(*_shade(base_rgb, 0.88), 255),
                        outline=(*seam_col, 220), width=2)
        ddraw.line([(cx, 198), (cx, 355)], fill=(*seam_col, 190), width=2)
    if details.get("denim_pockets"):
        ddraw.arc([cx - 135, 190, cx - 55, 275], start=0, end=110, fill=(214, 178, 104, 210), width=3)
        ddraw.arc([cx + 55, 190, cx + 135, 275], start=70, end=180, fill=(214, 178, 104, 210), width=3)
    if details.get("waist_seam"):
        ddraw.line([(cx - 102, 400), (cx + 102, 400)], fill=(*accent, 200), width=4)
        for px in range(cx - 140, cx + 160, 48):
            ddraw.line([(cx + int((px - cx) * 0.45), 405), (px, 860)], fill=(*seam_col, 95), width=3)
    if details.get("yoke_embroidery"):
        ddraw.rectangle([cx - 58, 165, cx + 58, 325], outline=(*accent, 210), width=3)
        for ey in range(182, 315, 24):
            ddraw.ellipse([cx - 18, ey - 4, cx + 18, ey + 4], outline=(*accent, 180), width=2)
    if details.get("veshti_drape"):
        # Traditional draped Veshti / Dhoti with Kasavu gold border and center pleat
        ddraw.rectangle([cx - 142, 165, cx + 142, 205], fill=(*_shade(base_rgb, 0.94), 255),
                        outline=(*accent, 230), width=3)
        ddraw.rectangle([cx - 160, 818, cx + 160, 855], fill=(*accent, 240))
        ddraw.line([(cx - 160, 804), (cx + 160, 804)], fill=(*accent, 210), width=4)
        for p in range(cx - 50, cx + 55, 24):
            ddraw.line([(p, 205), (p, 818)], fill=(*seam_col, 90), width=3)
    if details.get("saree_drape"):
        # Gold zari border & diagonal pallu fold
        ddraw.line([(cx - 185, 845), (cx + 205, 845)], fill=(*accent, 235), width=16)
        ddraw.line([(cx - 95, 135), (cx + 155, 595)], fill=(*accent, 220), width=12)
        for p in range(cx - 60, cx + 80, 26):
            ddraw.line([(p, 440), (p - 25, 845)], fill=(*seam_col, 110), width=3)
    if details.get("folded"):
        # Crisply folded rectangular stack + subtle inner fold lines
        ddraw.rectangle([cx - 195, 210, cx + 195, 760], outline=(*seam_col, 210), width=4)
        ddraw.line([(cx - 195, 720), (cx + 195, 720)], fill=(*seam_col, 170), width=4)
        ddraw.line([(cx - 195, 740), (cx + 195, 740)], fill=(*seam_col, 140), width=3)
        if details.get("folded_collar"):
            ddraw.polygon([(cx - 72, 210), (cx, 285), (cx - 18, 315), (cx - 92, 240)],
                          fill=(*_shade(base_rgb, 0.92), 255), outline=(*seam_col, 230))
            ddraw.polygon([(cx + 72, 210), (cx, 285), (cx + 18, 315), (cx + 92, 240)],
                          fill=(*_shade(base_rgb, 0.92), 255), outline=(*seam_col, 230))
            ddraw.line([(cx, 285), (cx, 720)], fill=(*seam_col, 170), width=3)
            for by in range(340, 680, 75):
                ddraw.ellipse([cx - 7, by - 7, cx + 7, by + 7], fill=(*accent, 235), outline=(*seam_col, 210))
        if details.get("folded_crew"):
            ddraw.arc([cx - 82, 185, cx + 82, 275], start=0, end=180, fill=(*seam_col, 230), width=8)
            ddraw.line([(cx - 125, 210), (cx - 125, 720)], fill=(*seam_col, 90), width=2)
            ddraw.line([(cx + 125, 210), (cx + 125, 720)], fill=(*seam_col, 90), width=2)
        if details.get("folded_saree"):
            # Rich zari border + ribbon fold across folded saree stack
            ddraw.rectangle([cx - 195, 585, cx + 195, 650], fill=(*accent, 230))
            ddraw.rectangle([cx - 195, 210, cx - 155, 760], fill=(*accent, 200))
            ddraw.line([(cx - 195, 450), (cx + 195, 450)], fill=(*seam_col, 160), width=4)
    if details.get("cap_panel"):
        ddraw.line([(cx, 250), (cx, 515)], fill=(*seam_col, 210), width=3)
        ddraw.arc([cx - 140, 465, cx + 250, 585], start=185, end=355, fill=(*seam_col, 220), width=5)
        ddraw.ellipse([cx - 10, 244, cx + 10, 260], fill=(*accent, 235))
    if details.get("handbag_detail"):
        # Bag flap, gold clasp, and top arch handle
        ddraw.arc([cx - 95, 255, cx + 95, 445], start=180, end=360, fill=(*seam_col, 245), width=14)
        ddraw.line([(cx - 185, 560), (cx + 185, 560)], fill=(*seam_col, 220), width=4)
        ddraw.rectangle([cx - 22, 540, cx + 22, 585], fill=(*accent, 245), outline=(*seam_col, 220), width=2)
    if details.get("coolers_detail"):
        # Twin tinted lenses + metallic bridge
        ddraw.rounded_rectangle([cx - 250, 430, cx - 32, 582], radius=28, fill=(28, 32, 38, 245),
                                outline=(*accent, 240), width=8)
        ddraw.rounded_rectangle([cx + 32, 430, cx + 250, 582], radius=28, fill=(28, 32, 38, 245),
                                outline=(*accent, 240), width=8)
        ddraw.line([(cx - 32, 460), (cx + 32, 460)], fill=(*accent, 250), width=9)
        ddraw.line([(cx - 215, 460), (cx - 150, 525)], fill=(255, 255, 255, 95), width=7)
        ddraw.line([(cx + 68, 460), (cx + 132, 525)], fill=(255, 255, 255, 95), width=7)

    # Re-clip to mask so details never bleed outside silhouette
    r, g, b, a = garment.split()
    clipped_a = Image.composite(a, Image.new("L", (w, h), 0), mask)
    cutout = Image.merge("RGBA", (r, g, b, clipped_a))

    # Save transparent cutout alongside primary studio JPEG/PNG for VTON
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cutout_path = out_path.with_name(f"{out_path.stem}_cutout.png")
    cutout.save(cutout_path, format="PNG")

    # 4. Composite onto luxury studio backdrop with soft drop shadow
    backdrop = _draw_studio_backdrop(w, h).convert("RGBA")
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    sdraw.polygon([(x + 10, y + 16) for (x, y) in pts], fill=(30, 26, 22, 42))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=16))

    composed = Image.alpha_composite(backdrop, shadow)
    composed = Image.alpha_composite(composed, cutout).convert("RGB")

    # Subtle minimal DEMO DATA watermark pill at bottom corner
    cdraw = ImageDraw.Draw(composed)
    cdraw.rectangle([24, h - 54, 210, h - 22], fill=(26, 26, 28))
    cdraw.text((36, h - 45), f"DEMO DATA | {product_id}", fill=(244, 240, 232))

    composed.save(out_path, format="PNG")
    return out_path


def generate_customer_demo_portrait(
    out_path: Path,
    skin_rgb: Tuple[int, int, int],
    hair_rgb: Tuple[int, int, int],
    top_rgb: Tuple[int, int, int],
    bottom_rgb: Tuple[int, int, int],
    label: str,
) -> Path:
    """
    Generate an original synthetic front-facing human studio figure (768x1024)
    for local demo testing without third-party photos.
    """
    w, h = 768, 1024
    cx = w // 2
    img = _draw_studio_backdrop(w, h)
    draw = ImageDraw.Draw(img)

    # Hair back & head
    draw.ellipse([cx - 64, 88, cx + 64, 232], fill=hair_rgb)
    # Neck
    draw.rectangle([cx - 26, 210, cx + 26, 275], fill=_shade(skin_rgb, 0.94))
    # Face
    draw.ellipse([cx - 54, 105, cx + 54, 235], fill=skin_rgb)
    # Hair fringe
    draw.chord([cx - 58, 92, cx + 58, 175], start=180, end=360, fill=hair_rgb)
    # Subtle facial landmarks (eyes, brows, nose shadow, lips)
    draw.ellipse([cx - 24, 155, cx - 14, 163], fill=(42, 34, 30))
    draw.ellipse([cx + 14, 155, cx + 24, 163], fill=(42, 34, 30))
    draw.line([(cx, 162), (cx, 186)], fill=_shade(skin_rgb, 0.84), width=3)
    draw.arc([cx - 14, 194, cx + 14, 208], start=10, end=170, fill=_shade(skin_rgb, 0.72), width=3)

    # Arms (skin)
    draw.polygon([(cx - 125, 272), (cx - 178, 520), (cx - 142, 530), (cx - 98, 320)], fill=skin_rgb)
    draw.polygon([(cx + 125, 272), (cx + 178, 520), (cx + 142, 530), (cx + 98, 320)], fill=skin_rgb)

    # Base fitted tee (so VTON can cleanly overlay/replace torso garment)
    draw.polygon([
        (cx - 44, 260), (cx + 44, 260),
        (cx + 128, 282), (cx + 148, 365), (cx + 106, 378),
        (cx + 96, 330), (cx + 98, 555),
        (cx - 98, 555), (cx - 96, 330),
        (cx - 106, 378), (cx - 148, 365), (cx - 128, 282),
    ], fill=top_rgb)

    # Fitted trousers
    draw.polygon([
        (cx - 96, 550), (cx + 96, 550),
        (cx + 102, 920), (cx + 22, 920),
        (cx + 8, 650), (cx - 8, 650),
        (cx - 22, 920), (cx - 102, 920),
    ], fill=bottom_rgb)

    # Subtle badge
    draw.rectangle([24, h - 54, 265, h - 22], fill=(26, 26, 28))
    draw.text((36, h - 45), f"SYNTHETIC DEMO | {label}", fill=(244, 240, 232))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")
    return out_path
