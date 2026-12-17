"""
Hybrid AI Fashion Recommendation Engine for VESTIQ.

Combines:
  1. Strict SQLite catalogue verification & rule-based hard filtering
     (availability, requested size, category/subcategory, budget bounds).
  2. Occasion, theme, style & fabric metadata compatibility scoring.
  3. Perceptual color matching & CIE Lab skin-tone palette harmony.
  4. Neural visual embedding similarity:
       - Tier 1: `patrickjohncyh/fashion-clip` (MIT License, ~605 MB) when PyTorch is permitted.
       - Tier 2: MediaPipe `ImageEmbedder` (`mobilenet_v3_large.tflite`, Apache-2.0, ~21 MB)
         for fast CPU-native neural embeddings when PyTorch DLLs are restricted by OS policy.
       - Tier 3: OpenCV perceptual HSV+Lab histogram descriptor fallback if offline.
  5. Pure-NumPy TF-IDF metadata similarity + weighted ranking + grounded explanations.

Every recommended product is strictly retrieved from the SQLite `products` table.
"""

from __future__ import annotations

import math
import re
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image
from sqlalchemy.orm import Session

from backend.core import get_settings
from backend.models import Product, UploadedImage
from backend.services.vision import SKIN_TONE_PALETTES

settings = get_settings()

MP_EMBEDDER_URL = (
    "https://storage.googleapis.com/mediapipe-models/image_embedder/"
    "mobilenet_v3_large/float32/1/mobilenet_v3_large.tflite"
)
ONNX_MOBILENET_URL = (
    "https://github.com/onnx/models/raw/main/validated/vision/"
    "classification/mobilenet/model/mobilenetv2-12.onnx"
)

OCCASION_KEYWORDS: Dict[str, List[str]] = {
    "casual": ["casual", "everyday", "weekend", "relaxed", "denim", "cotton", "linen", "t-shirt"],
    "formal": ["formal", "tailored", "blazer", "suit", "trouser", "poplin", "shirt", "evening"],
    "office": ["office", "workwear", "smart casual", "blazer", "trouser", "shirt", "structured", "linen"],
    "wedding": ["wedding", "bridal", "groom", "sherwani", "lehenga", "saree", "banarasi", "silk", "embroidered"],
    "party": ["party", "cocktail", "evening", "satin", "sequin", "gown", "velvet", "statement"],
    "traditional": ["traditional", "ethnic", "saree", "kurti", "kurta", "handloom", "festive", "zari"],
    "ethnic": ["ethnic", "traditional", "kurti", "saree", "anarkali", "lehenga", "sherwani", "silk"],
    "festive": ["festive", "celebration", "diwali", "eid", "zari", "embroidered", "gold", "silk"],
}

COLOR_GROUPS: Dict[str, List[str]] = {
    "black": ["obsidian black", "charcoal", "black"],
    "white": ["ivory", "off-white", "pure white", "white"],
    "grey": ["slate grey", "charcoal", "grey", "gray"],
    "blue": ["navy", "midnight blue", "indigo denim", "sky blue", "blue"],
    "green": ["emerald", "sage green", "olive", "green"],
    "red": ["burgundy", "crimson", "terracotta", "red", "maroon"],
    "pink": ["blush rose", "pink", "rose"],
    "gold": ["champagne gold", "saffron gold", "mustard", "gold", "yellow"],
    "brown": ["camel", "sand beige", "espresso", "brown", "beige"],
    "purple": ["plum", "purple", "violet"],
}

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "into",
    "is", "it", "of", "on", "or", "that", "the", "to", "with", "demo", "data",
}


def _tfidf_similarities(corpus: List[str], query: str) -> List[float]:
    """Pure-NumPy TF-IDF cosine similarity between `query` and each document in `corpus`."""
    def _tok(txt: str) -> List[str]:
        return [w for w in re.findall(r"[a-z0-9]+", txt.lower()) if w not in STOPWORDS and len(w) > 1]

    docs_tokens = [_tok(d) for d in corpus]
    q_tokens = _tok(query)
    if not docs_tokens or not q_tokens:
        return [0.0] * len(corpus)

    vocab: Dict[str, int] = {}
    for toks in docs_tokens + [q_tokens]:
        for t in toks:
            if t not in vocab:
                vocab[t] = len(vocab)

    n_docs = len(docs_tokens)
    df = np.zeros(len(vocab), dtype=np.float32)
    for toks in docs_tokens:
        for t in set(toks):
            df[vocab[t]] += 1.0
    idf = np.log((1.0 + n_docs) / (1.0 + df)) + 1.0

    def _vec(toks: List[str]) -> np.ndarray:
        v = np.zeros(len(vocab), dtype=np.float32)
        counts = Counter(toks)
        for t, c in counts.items():
            idx = vocab[t]
            v[idx] = (1.0 + math.log(c)) * idf[idx]
        norm = float(np.linalg.norm(v))
        return v / norm if norm > 1e-8 else v

    qv = _vec(q_tokens)
    return [float(np.dot(qv, _vec(dt))) for dt in docs_tokens]


class _FashionEmbedder:
    """Lazy singleton wrapper selecting Fashion-CLIP, MediaPipe, or OpenCV DNN ONNX MobileNetV2."""

    def __init__(self) -> None:
        self._loaded = False
        self._backend_name = "uninitialized"
        self._clip_model = None
        self._clip_processor = None
        self._mp_embedder_path: Optional[Path] = None
        self._onnx_net = None

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True

        # Tier 1: MIT-licensed Fashion-CLIP (when PyTorch + Transformers are permitted on host OS)
        if settings.ALLOW_MODEL_DOWNLOAD:
            try:
                import torch
                from transformers import CLIPModel, CLIPProcessor

                model_id = settings.FASHION_EMBEDDING_MODEL
                cache_dir = str(settings.models_path / "hf_cache")
                self._clip_processor = CLIPProcessor.from_pretrained(model_id, cache_dir=cache_dir)
                self._clip_model = CLIPModel.from_pretrained(model_id, cache_dir=cache_dir)
                self._clip_model.eval()
                torch.set_num_threads(4)
                self._backend_name = f"fashion-clip ({model_id}, MIT)"
                return
            except Exception:
                self._clip_model = None
                self._clip_processor = None

        # Tier 2: OpenCV DNN ONNX MobileNetV2 (Apache-2.0, ~14 MB, runs via signed OpenCV C++ runtime)
        onnx_dir = settings.models_path / "onnx"
        onnx_dir.mkdir(parents=True, exist_ok=True)
        onnx_path = onnx_dir / "mobilenetv2-12.onnx"
        if settings.ALLOW_MODEL_DOWNLOAD and (not onnx_path.exists() or onnx_path.stat().st_size < 1024):
            try:
                urllib.request.urlretrieve(ONNX_MOBILENET_URL, str(onnx_path))
            except Exception:
                if onnx_path.exists() and onnx_path.stat().st_size < 1024:
                    onnx_path.unlink(missing_ok=True)

        if onnx_path.exists():
            try:
                self._onnx_net = cv2.dnn.readNetFromONNX(str(onnx_path))
                self._backend_name = "opencv-dnn-mobilenetv2-12.onnx (Apache-2.0)"
                return
            except Exception:
                self._onnx_net = None

        # Tier 3: MediaPipe MobileNetV3-Large Image Embedder (Apache-2.0)
        mp_dir = settings.models_path / "mediapipe"
        mp_dir.mkdir(parents=True, exist_ok=True)
        emb_path = mp_dir / "mobilenet_v3_large.tflite"
        if settings.ALLOW_MODEL_DOWNLOAD and (not emb_path.exists() or emb_path.stat().st_size < 1024):
            try:
                urllib.request.urlretrieve(MP_EMBEDDER_URL, str(emb_path))
            except Exception:
                if emb_path.exists() and emb_path.stat().st_size < 1024:
                    emb_path.unlink(missing_ok=True)

        if emb_path.exists():
            try:
                import mediapipe as mp  # noqa: F401
                from mediapipe.tasks import python as mp_python
                from mediapipe.tasks.python import vision

                base_opt = mp_python.BaseOptions(model_asset_path=str(emb_path))
                opts = vision.ImageEmbedderOptions(base_options=base_opt, l2_normalize=True)
                with vision.ImageEmbedder.create_from_options(opts):
                    pass
                self._mp_embedder_path = emb_path
                self._backend_name = "mediapipe-mobilenetv3-large (Apache-2.0)"
                return
            except Exception:
                self._mp_embedder_path = None

        self._backend_name = "opencv-color-texture + tfidf-hybrid"

    @property
    def backend_name(self) -> str:
        self._load()
        return self._backend_name

    def embed_image(self, image_path: Path) -> Optional[List[float]]:
        self._load()
        if not image_path.exists():
            return None

        # Tier 1: Fashion-CLIP
        if self._clip_model is not None and self._clip_processor is not None:
            try:
                import torch

                with Image.open(image_path) as img:
                    pil_img = img.convert("RGB")
                inputs = self._clip_processor(images=pil_img, return_tensors="pt")
                with torch.no_grad():
                    feats = self._clip_model.get_image_features(**inputs)
                    if not isinstance(feats, torch.Tensor):
                        feats = feats.pooler_output if hasattr(feats, "pooler_output") else feats[0]
                    feats = feats / feats.norm(dim=-1, keepdim=True)
                    return feats[0].cpu().numpy().astype(float).tolist()
            except Exception:
                pass

        # Tier 2: OpenCV DNN ONNX MobileNetV2 1280-dim feature extraction
        if self._onnx_net is not None:
            try:
                with Image.open(image_path) as img:
                    rgb = np.array(img.convert("RGB").resize((224, 224), Image.Resampling.BILINEAR))
                blob = cv2.dnn.blobFromImage(
                    rgb.astype(np.float32) / 255.0,
                    scalefactor=1.0 / 0.226,
                    size=(224, 224),
                    mean=(0.485, 0.456, 0.406),
                    swapRB=False,
                )
                self._onnx_net.setInput(blob)
                feat = self._onnx_net.forward("GlobalAveragePool_97").flatten().astype(np.float32)
                norm = float(np.linalg.norm(feat))
                if norm > 1e-8:
                    return (feat / norm).astype(float).tolist()
            except Exception:
                pass

        # Tier 3: MediaPipe MobileNetV3 ImageEmbedder
        if self._mp_embedder_path is not None:
            try:
                import mediapipe as mp
                from mediapipe.tasks import python as mp_python
                from mediapipe.tasks.python import vision

                with Image.open(image_path) as img:
                    rgb = np.array(img.convert("RGB"))
                mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                base_opt = mp_python.BaseOptions(model_asset_path=str(self._mp_embedder_path))
                opts = vision.ImageEmbedderOptions(base_options=base_opt, l2_normalize=True)
                with vision.ImageEmbedder.create_from_options(opts) as embedder:
                    res = embedder.embed(mp_img)
                    vec = np.asarray(res.embeddings[0].embedding, dtype=np.float32)
                    norm = float(np.linalg.norm(vec))
                    if norm > 1e-8:
                        vec = vec / norm
                    return vec.astype(float).tolist()
            except Exception:
                pass

        # Tier 3: OpenCV compact HSV + Lab visual descriptor
        try:
            with Image.open(image_path) as img:
                rgb = np.array(img.convert("RGB").resize((192, 256), Image.Resampling.BILINEAR))
            hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
            hist_h = cv2.calcHist([hsv], [0], None, [16], [0, 180]).flatten()
            hist_s = cv2.calcHist([hsv], [1], None, [8], [0, 256]).flatten()
            hist_v = cv2.calcHist([hsv], [2], None, [8], [0, 256]).flatten()
            vec = np.concatenate([hist_h, hist_s, hist_v]).astype(np.float32)
            norm = float(np.linalg.norm(vec))
            return (vec / norm).astype(float).tolist() if norm > 1e-8 else None
        except Exception:
            return None

    def embed_text(self, text: str) -> Optional[List[float]]:
        self._load()
        if self._clip_model is not None and self._clip_processor is not None:
            try:
                import torch

                inputs = self._clip_processor(text=[text], return_tensors="pt", padding=True, truncation=True)
                with torch.no_grad():
                    feats = self._clip_model.get_text_features(**inputs)
                    if not isinstance(feats, torch.Tensor):
                        feats = feats.pooler_output if hasattr(feats, "pooler_output") else feats[0]
                    feats = feats / feats.norm(dim=-1, keepdim=True)
                    return feats[0].cpu().numpy().astype(float).tolist()
            except Exception:
                return None
        return None


_embedder = _FashionEmbedder()


def get_embedder_backend_name() -> str:
    return _embedder.backend_name


def ensure_product_embedding(db: Session, product: Product) -> Optional[List[float]]:
    """Compute and persist product visual embedding in SQLite if missing."""
    if product.embedding_json and isinstance(product.embedding_json, list):
        return product.embedding_json
    emb = _embedder.embed_image(Path(product.primary_image_path))
    if emb is not None:
        product.embedding_json = emb
        db.add(product)
        db.commit()
    return emb


def _cosine(a: Optional[List[float]], b: Optional[List[float]]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    va = np.asarray(a, dtype=np.float32)
    vb = np.asarray(b, dtype=np.float32)
    denom = float(np.linalg.norm(va) * np.linalg.norm(vb))
    if denom < 1e-8:
        return 0.0
    return float(np.clip(np.dot(va, vb) / denom, -1.0, 1.0))


def _color_match_score(
    product_color: str,
    preferred_colors: List[str],
    skin_tone: Optional[str],
) -> Tuple[float, str]:
    p_col = product_color.lower().strip()
    pref_norm = [c.lower().strip() for c in preferred_colors if c.strip()]

    pref_hit = 0.0
    reason = ""
    if pref_norm:
        if any(c in p_col or p_col in c for c in pref_norm):
            pref_hit = 1.0
            reason = f"exact match to preferred color ({product_color})"
        else:
            for c in pref_norm:
                synonyms = COLOR_GROUPS.get(c, [c])
                if any(s in p_col or p_col in s for s in synonyms):
                    pref_hit = 0.82
                    reason = f"matches your {c} color preference ({product_color})"
                    break
            if pref_hit == 0.0:
                pref_hit = 0.25
    else:
        pref_hit = 0.65

    tone_hit = 0.6
    if skin_tone and skin_tone in SKIN_TONE_PALETTES:
        palette = [c.lower() for c in SKIN_TONE_PALETTES[skin_tone]]
        if any(p in p_col or p_col in p for p in palette):
            tone_hit = 1.0
            if not reason:
                reason = f"{product_color} harmonizes cleanly with your {skin_tone} palette"
        else:
            tone_hit = 0.45

    score = 0.65 * pref_hit + 0.35 * tone_hit
    return float(np.clip(score, 0.0, 1.0)), reason


def recommend_products(
    db: Session,
    *,
    occasion: str,
    theme: Optional[str] = None,
    preferred_category: Optional[str] = None,
    preferred_colors: Optional[List[str]] = None,
    preferred_style: Optional[str] = None,
    preferred_size: Optional[str] = None,
    budget_min: Optional[float] = None,
    budget_max: Optional[float] = None,
    skin_tone: Optional[str] = None,
    model_gender: Optional[str] = None,
    customer_image: Optional[UploadedImage] = None,
    top_k: int = 8,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Execute hybrid recommendation pipeline strictly over active SQLite products.
    Returns (ranked_items, engine_metadata).
    """
    preferred_colors = preferred_colors or []
    query = db.query(Product).filter(Product.is_available.is_(True), ~Product.id.startswith("CUST-"))
    norm_gender = (model_gender or "").strip().lower()
    if norm_gender == "male":
        # Male models only see male/unisex garments (excludes female-only and kids wear)
        query = query.filter(Product.target_gender.in_(["male", "unisex"]), ~Product.category.ilike("%kids%"))
    elif norm_gender == "female":
        # Female models see female and unisex garments (excludes male-exclusive and kids wear)
        query = query.filter(Product.target_gender.in_(["female", "unisex"]), ~Product.category.ilike("%kids%"))
    elif norm_gender == "kids":
        # Kids models only see Kids wear
        query = query.filter((Product.target_gender == "kids") | (Product.category.ilike("%kids%")))
    all_available = query.all()
    if not all_available:
        return [], {
            "total_catalogue_checked": 0,
            "candidates_after_filter": 0,
            "embedding_backend": get_embedder_backend_name(),
        }

    # 1. Rule-based filtering
    candidates: List[Product] = []
    relaxed_filters: List[str] = []

    for prod in all_available:
        sizes = [s.lower() for s in (prod.available_sizes or [])]
        if preferred_size and preferred_size.strip().lower() not in ("any", ""):
            req_sz = preferred_size.strip().lower()
            if req_sz not in sizes and "free size" not in sizes:
                continue
        if budget_min is not None and prod.price < budget_min:
            continue
        if budget_max is not None and prod.price > budget_max:
            continue
        if preferred_category and preferred_category.strip().lower() not in ("all", "any", ""):
            cat_q = preferred_category.strip().lower()
            if cat_q not in prod.category.lower() and cat_q not in prod.subcategory.lower():
                continue
        candidates.append(prod)

    if not candidates:
        relaxed_filters.append("category_and_budget_relaxed_for_results")
        for prod in all_available:
            sizes = [s.lower() for s in (prod.available_sizes or [])]
            if preferred_size and preferred_size.strip().lower() not in ("any", ""):
                req_sz = preferred_size.strip().lower()
                if req_sz not in sizes and "free size" not in sizes:
                    continue
            candidates.append(prod)

    if not candidates:
        relaxed_filters.append("size_relaxed")
        candidates = list(all_available)

    # 2. Customer image embedding + multimodal query text embedding
    cust_emb: Optional[List[float]] = None
    if customer_image is not None:
        if customer_image.embedding_json and isinstance(customer_image.embedding_json, list):
            cust_emb = customer_image.embedding_json
        else:
            cust_emb = _embedder.embed_image(Path(customer_image.stored_path))
            if cust_emb is not None:
                customer_image.embedding_json = cust_emb
                db.add(customer_image)
                db.commit()

    query_text = " ".join(
        part
        for part in [
            occasion,
            theme or "",
            preferred_category or "",
            preferred_style or "",
            " ".join(preferred_colors),
            "fashion apparel outfit",
        ]
        if part
    )
    query_text_emb = _embedder.embed_text(query_text)

    # 3. Pure-NumPy TF-IDF metadata similarity
    corpus = [
        f"{p.name} {p.category} {p.subcategory} {p.color} {p.fabric} {p.style} {p.occasion} {p.description}"
        for p in candidates
    ]
    tfidf_sims = _tfidf_similarities(corpus, query_text)

    # 4. Score every candidate
    occ_lower = occasion.lower().strip()
    occ_terms = set(OCCASION_KEYWORDS.get(occ_lower, [occ_lower]))
    if theme:
        occ_terms.update(t.strip().lower() for t in theme.split() if len(t.strip()) > 2)

    scored: List[Dict[str, Any]] = []
    for idx, prod in enumerate(candidates):
        prod_blob = f"{prod.occasion} {prod.style} {prod.description} {prod.category} {prod.subcategory}".lower()

        direct_occ = 1.0 if occ_lower in prod.occasion.lower() else 0.0
        term_hits = sum(1 for t in occ_terms if t in prod_blob)
        term_ratio = min(1.0, term_hits / max(1, min(3, len(occ_terms))))
        occasion_score = 0.60 * direct_occ + 0.40 * term_ratio

        style_hit = 0.55
        if preferred_style and preferred_style.strip().lower() not in ("any", ""):
            st_q = preferred_style.strip().lower()
            style_hit = 1.0 if (st_q in prod.style.lower() or st_q in prod.description.lower()) else 0.35

        cat_hit = 1.0
        if preferred_category and preferred_category.strip().lower() not in ("all", "any", ""):
            cq = preferred_category.strip().lower()
            cat_hit = 1.0 if (cq in prod.category.lower() or cq in prod.subcategory.lower()) else 0.25
        metadata_score = 0.50 * style_hit + 0.30 * cat_hit + 0.20 * float(tfidf_sims[idx])

        color_score, color_reason = _color_match_score(prod.color, preferred_colors, skin_tone)

        prod_emb = ensure_product_embedding(db, prod)
        text_img_sim = _cosine(query_text_emb, prod_emb)
        cust_img_sim = _cosine(cust_emb, prod_emb)

        if query_text_emb is not None and cust_emb is not None:
            t_norm = float(np.clip((text_img_sim - 0.14) / 0.22, 0.0, 1.0))
            c_norm = float(np.clip((cust_img_sim - 0.40) / 0.45, 0.0, 1.0))
            embedding_score = 0.65 * t_norm + 0.35 * c_norm
        elif query_text_emb is not None:
            embedding_score = float(np.clip((text_img_sim - 0.14) / 0.22, 0.0, 1.0))
        elif cust_emb is not None:
            c_norm = float(np.clip(cust_img_sim, 0.0, 1.0))
            embedding_score = 0.55 * c_norm + 0.45 * float(np.clip(tfidf_sims[idx] * 1.5, 0.0, 1.0))
        else:
            embedding_score = float(np.clip(tfidf_sims[idx] * 1.6, 0.0, 1.0))

        budget_score = 0.8
        if budget_max is not None and budget_max > 0:
            low = budget_min or 0.0
            mid = (low + budget_max) / 2.0
            span = max(1.0, (budget_max - low) / 2.0)
            if low <= prod.price <= budget_max:
                budget_score = float(np.clip(1.0 - 0.25 * abs(prod.price - mid) / span, 0.6, 1.0))
            else:
                budget_score = 0.25

        total = (
            0.32 * occasion_score
            + 0.22 * metadata_score
            + 0.20 * color_score
            + 0.16 * embedding_score
            + 0.10 * budget_score
        )
        total = round(float(np.clip(total * 100.0, 0.0, 99.5)), 1)

        reasons = []
        if direct_occ > 0.5:
            reasons.append(f"Tailored for {occasion} occasions")
        else:
            reasons.append(f"Versatile {prod.style.lower()} silhouette suited to {occasion}")
        if color_reason:
            reasons.append(color_reason)
        reasons.append(f"Crafted in {prod.fabric} ({prod.style})")
        if preferred_size and preferred_size in (prod.available_sizes or []):
            reasons.append(f"in-stock in size {preferred_size}")
        explanation = "; ".join(reasons) + "."

        scored.append(
            {
                "product": prod,
                "compatibility_score": total,
                "score_breakdown": {
                    "occasion_alignment": round(occasion_score * 100, 1),
                    "metadata_style_match": round(metadata_score * 100, 1),
                    "color_harmony": round(color_score * 100, 1),
                    "visual_embedding_similarity": round(embedding_score * 100, 1),
                    "budget_size_fit": round(budget_score * 100, 1),
                },
                "explanation": explanation,
            }
        )

    scored.sort(key=lambda item: (-item["compatibility_score"], item["product"].price))
    top_items = scored[:top_k]
    for rank, item in enumerate(top_items, start=1):
        item["rank_position"] = rank

    meta = {
        "total_catalogue_checked": len(all_available),
        "candidates_after_filter": len(candidates),
        "relaxed_filters": relaxed_filters,
        "embedding_backend": get_embedder_backend_name(),
        "used_customer_photo": cust_emb is not None,
        "model_gender_filter": norm_gender or "all",
    }
    return top_items, meta


# --- Anthropometric Size Recommendation (XS, S, M, L, XL, XXL, Free Size) ---

STANDARD_SIZES = ["XS", "S", "M", "L", "XL", "XXL"]

SIZE_CHART: Dict[str, Dict[str, float]] = {
    "XS": {"chest": 83.0, "hip": 88.0, "bmi": 18.8, "height": 162.0},
    "S": {"chest": 89.0, "hip": 94.0, "bmi": 20.5, "height": 168.0},
    "M": {"chest": 95.0, "hip": 100.0, "bmi": 22.5, "height": 173.0},
    "L": {"chest": 102.0, "hip": 107.0, "bmi": 24.8, "height": 178.0},
    "XL": {"chest": 110.0, "hip": 114.0, "bmi": 27.5, "height": 181.0},
    "XXL": {"chest": 119.0, "hip": 122.0, "bmi": 30.8, "height": 184.0},
}


def _score_size_distance(
    height_cm: float,
    weight_kg: float,
    chest_cm: float,
    hip_cm: float,
    garment_type: Optional[str] = None,
) -> List[tuple[str, float]]:
    height_m = max(1.0, height_cm / 100.0)
    bmi = weight_kg / (height_m * height_m)
    if garment_type == "upper_body":
        w_chest, w_hip, w_bmi, w_height = 0.50, 0.20, 0.20, 0.10
    elif garment_type == "lower_body":
        w_chest, w_hip, w_bmi, w_height = 0.15, 0.55, 0.20, 0.10
    else:
        w_chest, w_hip, w_bmi, w_height = 0.36, 0.36, 0.18, 0.10

    scored: List[tuple[str, float]] = []
    for sz in STANDARD_SIZES:
        ref = SIZE_CHART[sz]
        dist = (
            w_chest * abs(chest_cm - ref["chest"]) / 6.0
            + w_hip * abs(hip_cm - ref["hip"]) / 6.0
            + w_bmi * abs(bmi - ref["bmi"]) / 2.5
            + w_height * abs(height_cm - ref["height"]) / 10.0
        )
        scored.append((sz, dist))
    scored.sort(key=lambda pair: pair[1])
    return scored


def recommend_size(
    *,
    height_cm: float,
    weight_kg: float,
    chest_cm: float,
    hip_cm: float,
    available_sizes: Optional[List[str]] = None,
    garment_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Recommend XS, S, M, L, XL, XXL, or Free Size from height, weight, chest, and hip."""
    height_m = max(1.0, height_cm / 100.0)
    bmi = round(weight_kg / (height_m * height_m), 1)
    ranked = _score_size_distance(height_cm, weight_kg, chest_cm, hip_cm, garment_type)
    ideal_size, second_size = ranked[0][0], ranked[1][0]
    avail = [s.strip() for s in (available_sizes or []) if s.strip()]

    if avail and "Free Size" in avail and not any(s in STANDARD_SIZES for s in avail):
        return {
            "recommended_size": "Free Size",
            "ideal_standard_size": ideal_size,
            "alternative_size": second_size,
            "suits_garment": True,
            "bmi": bmi,
            "explanation": (
                f"Free Size suits this garment's draped silhouette across your measurements "
                f"(Height {height_cm:.0f} cm, Weight {weight_kg:.0f} kg, Chest {chest_cm:.0f} cm, "
                f"Hip {hip_cm:.0f} cm; standard equivalent: {ideal_size})."
            ),
            "measurements": {"height_cm": height_cm, "weight_kg": weight_kg, "chest_cm": chest_cm, "hip_cm": hip_cm},
        }

    if avail:
        if ideal_size in avail:
            chosen, suits = ideal_size, True
            note = (
                f"Size {chosen} suits your proportions best "
                f"(Chest {chest_cm:.0f} cm, Hip {hip_cm:.0f} cm, Height {height_cm:.0f} cm, "
                f"Weight {weight_kg:.0f} kg, BMI {bmi})."
            )
        elif "Free Size" in avail:
            chosen, suits = "Free Size", True
            note = f"Your standard fit is {ideal_size}; Free Size is available and suits your measurements."
        else:
            avail_ranked = [sz for sz, _ in ranked if sz in avail]
            chosen = avail_ranked[0] if avail_ranked else avail[0]
            suits = False
            note = f"Ideal size is {ideal_size} (unavailable for this item); {chosen} is the closest available fit."
    else:
        chosen, suits = ideal_size, True
        note = (
            f"Size {chosen} suits your measurements best "
            f"(Height {height_cm:.0f} cm, Weight {weight_kg:.0f} kg, Chest {chest_cm:.0f} cm, "
            f"Hip {hip_cm:.0f} cm, BMI {bmi}). Alternative fit: {second_size}."
        )

    return {
        "recommended_size": chosen,
        "ideal_standard_size": ideal_size,
        "alternative_size": second_size,
        "suits_garment": suits,
        "bmi": bmi,
        "explanation": note,
        "measurements": {"height_cm": height_cm, "weight_kg": weight_kg, "chest_cm": chest_cm, "hip_cm": hip_cm},
    }
