"""Magento 2 Plugin Integration & Webhook Sync Endpoints."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.core import get_db, get_settings, require_admin_or_plugin
from backend.models import Product, User
from backend.services.magento import (
    delete_by_magento_sku,
    sync_from_magento_mysql,
    sync_from_magento_rest,
    upsert_magento_products,
)
from backend.services.vision import SKIN_TONE_CATEGORIES
from backend.services.vton import get_vton_capabilities

settings = get_settings()
plugin_router = APIRouter(prefix="/api/plugin/magento", tags=["Magento 2 Plugin"])


class MagentoSyncTriggerRequest(BaseModel):
    mode: str = Field(default="auto", description="'auto', 'rest', or 'mysql'")
    magento_base_url: Optional[str] = None
    magento_access_token: Optional[str] = None
    magento_db_url: Optional[str] = None
    store_code: Optional[str] = None
    page_size: int = Field(default=50, ge=1, le=250)


class MagentoProductPayload(BaseModel):
    entity_id: Optional[int] = None
    sku: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=180)
    description: Optional[str] = None
    category: str = "Shirts"
    subcategory: Optional[str] = None
    color: str = "Charcoal"
    fabric: str = "Cotton Blend"
    style: str = "Contemporary"
    occasion: str = "Casual, Office"
    available_sizes: List[str] = Field(default_factory=lambda: ["S", "M", "L", "XL"])
    price: float = Field(default=59.0, gt=0)
    is_available: bool = True
    garment_type: Optional[str] = None
    target_gender: Optional[str] = None
    image_url: Optional[str] = None


class MagentoBatchSyncRequest(BaseModel):
    products: List[MagentoProductPayload]


@plugin_router.get("/status")
def magento_plugin_status(db: Session = Depends(get_db)):
    """Public plugin status showing Magento connection configuration and synced counts."""
    total_products = db.query(Product).filter(~Product.id.startswith("CUST-")).count()
    magento_synced = db.query(Product).filter(Product.external_source.startswith("magento")).count()
    demo_fallback = db.query(Product).filter(Product.is_demo_data.is_(True)).count()

    if settings.MAGENTO_DB_URL:
        active_mode = "magento_mysql"
    elif settings.MAGENTO_BASE_URL and settings.MAGENTO_ACCESS_TOKEN:
        active_mode = "magento_rest"
    else:
        active_mode = "magento_observer_webhook"

    return {
        "plugin": "VestIQ_AiStylist",
        "version": "1.0.0",
        "connection_mode": active_mode,
        "magento_base_url_configured": bool(settings.MAGENTO_BASE_URL),
        "magento_rest_configured": bool(settings.MAGENTO_BASE_URL and settings.MAGENTO_ACCESS_TOKEN),
        "magento_mysql_configured": bool(settings.MAGENTO_DB_URL),
        "store_code": settings.MAGENTO_STORE_CODE,
        "catalogue_counts": {
            "total_active_items": total_products,
            "magento_synced_items": magento_synced,
            "demo_fallback_items": demo_fallback,
        },
        "vton": get_vton_capabilities(),
    }


@plugin_router.get("/widget-config")
def magento_widget_config():
    """Configuration consumed by `vestiq-widget.js` embedded inside Magento 2 storefront pages."""
    return {
        "brand": "VESTIQ",
        "tagline": "Intelligence Meets Style",
        "skin_tone_categories": SKIN_TONE_CATEGORIES,
        "occasions": [
            "Casual",
            "Formal",
            "Office",
            "Wedding",
            "Party",
            "Traditional",
            "Ethnic",
            "Festive",
        ],
        "vton": get_vton_capabilities(),
    }


@plugin_router.post("/sync")
def trigger_magento_catalog_sync(
    payload: MagentoSyncTriggerRequest,
    _actor: User = Depends(require_admin_or_plugin),
    db: Session = Depends(get_db),
):
    """Trigger pull sync from an existing Magento 2 store via REST API or MySQL catalogue DB."""
    mode = payload.mode.strip().lower()
    if mode == "auto":
        if payload.magento_db_url or settings.MAGENTO_DB_URL:
            mode = "mysql"
        elif (payload.magento_base_url or settings.MAGENTO_BASE_URL) and (
            payload.magento_access_token or settings.MAGENTO_ACCESS_TOKEN
        ):
            mode = "rest"
        else:
            raise HTTPException(
                status_code=400,
                detail=(
                    "No live Magento REST or MySQL credentials provided. Configure MAGENTO_BASE_URL + "
                    "MAGENTO_ACCESS_TOKEN (or MAGENTO_DB_URL), or push products via Magento 2 Observer webhook."
                ),
            )

    try:
        if mode == "mysql":
            return sync_from_magento_mysql(
                db,
                db_url=payload.magento_db_url,
                media_base_url=payload.magento_base_url,
                limit=payload.page_size,
            )
        if mode == "rest":
            return sync_from_magento_rest(
                db,
                base_url=payload.magento_base_url,
                access_token=payload.magento_access_token,
                store_code=payload.store_code,
                page_size=payload.page_size,
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    raise HTTPException(status_code=400, detail="Unsupported sync mode. Choose 'auto', 'rest', or 'mysql'.")


@plugin_router.post("/webhook/product-save")
def magento_observer_product_save(
    payload: MagentoBatchSyncRequest | MagentoProductPayload,
    _actor: User = Depends(require_admin_or_plugin),
    db: Session = Depends(get_db),
):
    """Real-time sync endpoint invoked by Magento 2 `VestIQ_AiStylist` Observer or CLI sync."""
    items: List[Dict[str, Any]] = (
        [p.model_dump() for p in payload.products]
        if isinstance(payload, MagentoBatchSyncRequest)
        else [payload.model_dump()]
    )
    return upsert_magento_products(db, items, source="magento_observer")


@plugin_router.delete("/webhook/product-delete/{sku}")
def magento_observer_product_delete(
    sku: str,
    _actor: User = Depends(require_admin_or_plugin),
    db: Session = Depends(get_db),
):
    """Real-time delete hook invoked by Magento 2 `CatalogProductDeleteObserver`."""
    removed = delete_by_magento_sku(db, sku)
    return {"sku": sku, "deleted": removed}
