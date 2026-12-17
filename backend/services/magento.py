"""
Magento 2 Platform Connector for VESTIQ.

Bridges an existing Magento 2 / Adobe Commerce store's product catalogue into
VESTIQ's AI recommendation, size-fitting, and virtual try-on pipeline via any
of three native integration modes:
  1. **Magento 2 Observer / CLI Webhook Sync** (`VestIQ_AiStylist` PHP module pushes
     product saves, deletes, or bulk `bin/magento vestiq:catalog:sync`).
  2. **Magento 2 REST API** (`MAGENTO_BASE_URL` + `MAGENTO_ACCESS_TOKEN` pulling
     `/rest/V1/products`, stock status, and `/media/catalog/product/*` images).
  3. **Direct Magento 2 MySQL / MariaDB Catalogue Read** (`MAGENTO_DB_URL` querying
     Magento's `catalog_product_entity` EAV + `cataloginventory_stock_item` +
     `catalog_product_entity_media_gallery` tables via PyMySQL).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
from PIL import Image
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from backend.core import get_settings
from backend.models import Product, ProductAttribute, ProductImage
from backend.services.assets import generate_product_image

settings = get_settings()

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(val: str) -> str:
    return re.sub(r"\s+", " ", _HTML_TAG_RE.sub(" ", val or "")).strip()


def infer_garment_type(category: str, name: str, explicit: Optional[str] = None) -> str:
    if explicit and explicit.strip().lower() in {
        "upper_body",
        "lower_body",
        "full_body",
        "cap",
        "handbag",
        "coolers",
    }:
        return explicit.strip().lower()
    txt = f"{category} {name}".lower()
    if any(k in txt for k in ("cap", "hat", "beanie")):
        return "cap"
    if any(k in txt for k in ("handbag", "tote", "purse", "clutch", "bag")):
        return "handbag"
    if any(k in txt for k in ("cooler", "sunglass", "eyewear", "shades")):
        return "coolers"
    if any(k in txt for k in ("trouser", "pant", "jean", "denim", "chino", "veshti", "dhoti", "skirt")):
        return "lower_body"
    if any(k in txt for k in ("saree", "dress", "gown", "lehenga", "anarkali", "jumpsuit", "kids")):
        return "full_body"
    return "upper_body"


def infer_target_gender(category: str, name: str, explicit: Optional[str] = None) -> str:
    txt = f"{category} {name}".lower()
    if explicit and explicit.strip().lower() in ("male", "female", "kids", "unisex"):
        g = explicit.strip().lower()
        return "kids" if "kids" in txt else g
    if any(k in txt for k in ("kids", "kid", "child", "boy", "girl", "toddler", "junior")):
        return "kids"
    if any(k in txt for k in ("saree", "kurti", "chudidhar", "churidar", "lehenga", "gown", "dress", "handbag", "women", "ladies")):
        return "female"
    if any(k in txt for k in ("veshti", "dhoti", "sherwani", "bandhgala", "mens", "men's")):
        return "male"
    return "unisex"


def _download_or_fallback_image(
    sku: str,
    image_url: Optional[str],
    name: str,
    category: str,
    color: str,
    fabric: str,
    headers: Optional[Dict[str, str]] = None,
) -> Path:
    prod_dir = settings.sample_data_path / "products"
    prod_dir.mkdir(parents=True, exist_ok=True)
    safe_sku = re.sub(r"[^A-Za-z0-9._-]+", "_", sku)[:48]

    if image_url and image_url.startswith(("http://", "https://")):
        try:
            import truststore

            truststore.inject_into_ssl()
        except Exception:
            pass
        try:
            resp = httpx.get(image_url, headers=headers or {}, timeout=20.0, follow_redirects=True)
            if resp.status_code == 200 and len(resp.content) > 512:
                ext = ".jpg" if "jpeg" in (resp.headers.get("content-type") or "").lower() else ".png"
                digest = hashlib.md5(image_url.encode("utf-8")).hexdigest()[:6]
                out_path = prod_dir / f"M2_{safe_sku}_{digest}{ext}"
                out_path.write_bytes(resp.content)
                with Image.open(out_path) as im:
                    im.verify()
                return out_path
        except Exception:
            pass

    fallback_path = prod_dir / f"M2_{safe_sku}.png"
    if not fallback_path.exists():
        generate_product_image(
            out_path=fallback_path,
            product_id=sku,
            name=name,
            category=category,
            subcategory=category,
            color_name=color,
            fabric=fabric,
            seed=abs(hash(sku)) % 10000,
        )
    return fallback_path


def upsert_magento_products(
    db: Session,
    items: List[Dict[str, Any]],
    source: str = "magento_observer",
    auth_headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Upsert normalized Magento product dicts into VESTIQ's catalogue table."""
    created = 0
    updated = 0
    errors: List[str] = []

    for item in items:
        try:
            sku = str(item.get("sku") or item.get("id") or "").strip()
            if not sku:
                continue
            pid = sku[:32]
            name = str(item.get("name") or sku).strip()[:180]
            desc = _strip_html(str(item.get("description") or f"{name} synced from Magento.")) or name
            category = str(item.get("category") or "Shirts").strip()[:64]
            subcategory = str(item.get("subcategory") or category).strip()[:64]
            color = str(item.get("color") or "Charcoal").strip()[:64]
            fabric = str(item.get("fabric") or "Cotton Blend").strip()[:80]
            style = str(item.get("style") or "Contemporary").strip()[:80]
            occasion = str(item.get("occasion") or "Casual, Office").strip()[:120]

            sizes_raw = item.get("available_sizes")
            if isinstance(sizes_raw, list):
                sizes = [str(s).strip() for s in sizes_raw if str(s).strip()]
            elif isinstance(sizes_raw, str):
                sep = "|" if "|" in sizes_raw else ","
                sizes = [s.strip() for s in sizes_raw.split(sep) if s.strip()]
            else:
                sizes = ["Free Size"] if category.lower() in ("sarees", "caps", "handbags", "coolers") else ["S", "M", "L", "XL"]
            if not sizes:
                sizes = ["M"]

            price = float(item.get("price") or 49.0)
            if price <= 0:
                price = 1.0
            is_available = bool(item.get("is_available", True))
            entity_id = int(item["entity_id"]) if item.get("entity_id") is not None else None
            garment_type = infer_garment_type(category, name, item.get("garment_type"))
            target_gender = infer_target_gender(category, name, item.get("target_gender"))
            image_url = item.get("image_url")

            existing = (
                db.query(Product)
                .filter((Product.magento_sku == sku) | (Product.id == pid))
                .first()
            )
            img_path = _download_or_fallback_image(
                sku, image_url, name, category, color, fabric, headers=auth_headers
            )

            if existing:
                existing.name = name
                existing.description = desc
                existing.category = category
                existing.subcategory = subcategory
                existing.color = color
                existing.fabric = fabric
                existing.style = style
                existing.occasion = occasion
                existing.available_sizes = sizes
                existing.price = price
                existing.is_available = is_available
                existing.is_demo_data = False
                existing.garment_type = garment_type
                existing.target_gender = target_gender
                existing.external_source = source
                existing.magento_sku = sku
                existing.magento_entity_id = entity_id
                existing.primary_image_path = str(img_path)
                existing.embedding_json = None
                updated += 1
            else:
                prod = Product(
                    id=pid,
                    name=name,
                    description=desc,
                    category=category,
                    subcategory=subcategory,
                    color=color,
                    fabric=fabric,
                    style=style,
                    occasion=occasion,
                    available_sizes=sizes,
                    price=price,
                    is_available=is_available,
                    is_demo_data=False,
                    garment_type=garment_type,
                    target_gender=target_gender,
                    external_source=source,
                    magento_sku=sku,
                    magento_entity_id=entity_id,
                    primary_image_path=str(img_path),
                )
                db.add(prod)
                db.flush()
                db.add(ProductImage(product_id=pid, image_path=str(img_path), is_primary=True))
                db.add(ProductAttribute(product_id=pid, key="data_origin", value=f"MAGENTO ({source})"))
                created += 1
        except Exception as exc:
            errors.append(f"SKU {item.get('sku', '?')}: {exc}")

    db.commit()
    return {"created": created, "updated": updated, "errors": errors, "source": source}


def delete_by_magento_sku(db: Session, sku: str) -> bool:
    prod = db.query(Product).filter((Product.magento_sku == sku) | (Product.id == sku)).first()
    if not prod:
        return False
    db.delete(prod)
    db.commit()
    return True


def sync_from_magento_rest(
    db: Session,
    *,
    base_url: Optional[str] = None,
    access_token: Optional[str] = None,
    store_code: Optional[str] = None,
    page_size: int = 50,
) -> Dict[str, Any]:
    """Pull products directly from a live Magento 2 REST API (`/rest/{store}/V1/products`)."""
    base = (base_url or settings.MAGENTO_BASE_URL or "").strip().rstrip("/")
    token = (access_token or settings.MAGENTO_ACCESS_TOKEN or "").strip()
    store = (store_code or settings.MAGENTO_STORE_CODE or "default").strip()
    if not base or not token:
        raise ValueError("MAGENTO_BASE_URL and MAGENTO_ACCESS_TOKEN are required for Magento REST sync.")

    try:
        import truststore

        truststore.inject_into_ssl()
    except Exception:
        pass

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    endpoint = f"{base}/rest/{store}/V1/products"
    params = {
        "searchCriteria[pageSize]": str(page_size),
        "searchCriteria[currentPage]": "1",
        "searchCriteria[filter_groups][0][filters][0][field]": "status",
        "searchCriteria[filter_groups][0][filters][0][value]": "1",
    }
    resp = httpx.get(endpoint, headers=headers, params=params, timeout=30.0)
    if resp.status_code != 200:
        raise RuntimeError(f"Magento REST API returned HTTP {resp.status_code}: {resp.text[:300]}")

    payload = resp.json()
    raw_items = payload.get("items") or []
    normalized: List[Dict[str, Any]] = []

    for row in raw_items:
        attrs = {a["attribute_code"]: a.get("value") for a in (row.get("custom_attributes") or []) if "attribute_code" in a}
        ext_attrs = row.get("extension_attributes") or {}
        stock_item = ext_attrs.get("stock_item") or {}
        in_stock = bool(stock_item.get("is_in_stock", True))

        media = row.get("media_gallery_entries") or []
        img_file = None
        for entry in media:
            if not entry.get("disabled") and entry.get("file"):
                img_file = entry["file"]
                break
        if not img_file:
            img_file = attrs.get("image") or attrs.get("small_image")
        img_url = f"{base}/media/catalog/product/{str(img_file).lstrip('/')}" if img_file else None

        normalized.append(
            {
                "entity_id": row.get("id"),
                "sku": row.get("sku"),
                "name": row.get("name") or row.get("sku"),
                "description": attrs.get("description") or attrs.get("short_description") or row.get("name"),
                "category": attrs.get("vestiq_category") or attrs.get("category_name") or "Shirts",
                "color": attrs.get("vestiq_color") or attrs.get("color_label") or attrs.get("color") or "Charcoal",
                "fabric": attrs.get("vestiq_fabric") or attrs.get("material") or "Cotton Blend",
                "style": attrs.get("vestiq_style") or "Contemporary",
                "occasion": attrs.get("vestiq_occasion") or attrs.get("occasion") or "Casual, Office",
                "available_sizes": attrs.get("vestiq_sizes") or attrs.get("size_options") or ["S", "M", "L", "XL"],
                "price": row.get("price") or 59.0,
                "is_available": in_stock,
                "garment_type": attrs.get("vestiq_garment_type"),
                "target_gender": attrs.get("vestiq_target_gender") or attrs.get("gender"),
                "image_url": img_url,
            }
        )

    return upsert_magento_products(db, normalized, source="magento_rest", auth_headers=headers)


def sync_from_magento_mysql(
    db: Session,
    *,
    db_url: Optional[str] = None,
    media_base_url: Optional[str] = None,
    limit: int = 200,
) -> Dict[str, Any]:
    """Read products directly from an existing Magento 2 MySQL / MariaDB catalogue database."""
    url = (db_url or settings.MAGENTO_DB_URL or "").strip()
    if not url:
        raise ValueError("MAGENTO_DB_URL is required for direct Magento database sync.")

    m_base = (media_base_url or settings.MAGENTO_BASE_URL or "").strip().rstrip("/")
    m_engine = create_engine(url, future=True)

    sql = text(
        """
        SELECT
            cpe.entity_id,
            cpe.sku,
            MAX(CASE WHEN ea.attribute_code = 'name' THEN cpev.value END) AS name,
            MAX(CASE WHEN ea.attribute_code = 'description' THEN cpet.value END) AS description,
            MAX(CASE WHEN ea.attribute_code = 'image' THEN cpev.value END) AS image_path,
            MAX(CASE WHEN ea.attribute_code = 'price' THEN cped.value END) AS price,
            MAX(COALESCE(csi.is_in_stock, 1)) AS is_in_stock,
            GROUP_CONCAT(DISTINCT ccev.value SEPARATOR ', ') AS categories
        FROM catalog_product_entity cpe
        LEFT JOIN catalog_product_entity_varchar cpev ON cpev.entity_id = cpe.entity_id
        LEFT JOIN catalog_product_entity_text cpet ON cpet.entity_id = cpe.entity_id
        LEFT JOIN catalog_product_entity_decimal cped ON cped.entity_id = cpe.entity_id
        LEFT JOIN eav_attribute ea ON ea.attribute_id IN (cpev.attribute_id, cpet.attribute_id, cped.attribute_id)
            AND ea.entity_type_id = 4
        LEFT JOIN cataloginventory_stock_item csi ON csi.product_id = cpe.entity_id
        LEFT JOIN catalog_category_product ccp ON ccp.product_id = cpe.entity_id
        LEFT JOIN catalog_category_entity_varchar ccev ON ccev.entity_id = ccp.category_id
        GROUP BY cpe.entity_id, cpe.sku
        LIMIT :lim
        """
    )

    with m_engine.connect() as conn:
        rows = conn.execute(sql, {"lim": limit}).mappings().all()

    normalized: List[Dict[str, Any]] = []
    for r in rows:
        cats = str(r.get("categories") or "Shirts").split(",")[0].strip() or "Shirts"
        img_rel = r.get("image_path")
        img_url = (
            f"{m_base}/media/catalog/product/{str(img_rel).lstrip('/')}"
            if (m_base and img_rel and img_rel != "no_selection")
            else None
        )
        normalized.append(
            {
                "entity_id": r["entity_id"],
                "sku": r["sku"],
                "name": r.get("name") or r["sku"],
                "description": r.get("description") or r.get("name") or r["sku"],
                "category": cats,
                "price": float(r.get("price") or 49.0),
                "is_available": bool(r.get("is_in_stock", 1)),
                "image_url": img_url,
            }
        )

    return upsert_magento_products(db, normalized, source="magento_mysql")
