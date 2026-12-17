"""
Automated test suite for the VESTIQ Magento 2 AI Stylist & Virtual Try-On Plugin (`VestIQ_AiStylist`).

Verifies:
  - Pure headless plugin manifest (`/`), health, and compiled storefront widget SDK (`/plugin/vestiq-widget.js`)
  - No standalone demo products polluting the Magento-synced product database
  - Magento Observer webhooks (`product-save` & `product-delete/{sku}`) and Magento REST pull sync
  - Federated Magento customer proxy authentication (`X-VestIQ-Plugin-Key` + `X-Magento-Customer-Id`)
  - Customer photo upload, consent guard, visual tone analysis, and privacy isolation
  - Strict rules on Magento SKUs:
      * Male model: male + unisex only (female Saree / Handbag rejected with "Gender:Outfit Not matched")
      * Female model: female + unisex only (male Veshti/Dhoti rejected with "Gender:Outfit Not matched", unisex Shirt allowed)
      * Kids isolation: adult models rejected from Kids wear & kids model rejected from adult clothes ("Kids Wear Only")
      * Folded garment rejection ("full, structured, and visible clothes")
      * Unisex accessories (`Cap`, `Coolers`) & Female exclusive accessory (`Handbag`)
  - Anthropometric size recommender (`XS`, `S`, `M`, `L`, `XL`, `XXL`, `Free Size`)
  - AI recommendations strictly grounded in synced Magento SKUs
  - Virtual Try-On (PhotoRoom v2/edit), Layer Next Piece, Download, and Saved Outfits
"""

import io
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend.core import SessionLocal, get_settings
from backend.main import app
from backend.models import Product

settings = get_settings()

PLUGIN_HEADERS = {
    "X-VestIQ-Plugin-Key": settings.PLUGIN_SHARED_SECRET,
    "X-Magento-Customer-Id": "mg_cust_101",
    "X-Magento-Customer-Email": "shopper101@magento.example",
    "X-Magento-Customer-Name": "Meera Magento",
    "X-Magento-Store-Code": "default",
}

MAGENTO_TEST_CATALOGUE = [
    {
        "entity_id": 1001,
        "sku": "MG2-SHIRT-1001",
        "name": "Magento Atelier Ivory Linen Shirt",
        "description": "Tailored breathable linen shirt synced from Magento.",
        "category": "Shirts",
        "color": "Ivory",
        "fabric": "Linen",
        "style": "Minimalist",
        "occasion": "Office, Casual, Formal",
        "available_sizes": ["XS", "S", "M", "L", "XL"],
        "price": 88.0,
        "is_available": True,
    },
    {
        "entity_id": 1002,
        "sku": "MG2-SAREE-1002",
        "name": "Magento Kanchipuram Crimson Saree",
        "description": "Handloom silk festive saree synced from Magento.",
        "category": "Sarees",
        "color": "Crimson",
        "fabric": "Pure Silk",
        "style": "Traditional",
        "occasion": "Wedding, Festive, Ethnic",
        "available_sizes": ["Free Size"],
        "price": 220.0,
        "is_available": True,
    },
    {
        "entity_id": 1003,
        "sku": "MG2-VESHTI-1003",
        "name": "Magento Kasavu Zari Veshti Set",
        "description": "Traditional bordered male ethnic veshti synced from Magento.",
        "category": "Ethnic wear",
        "color": "Ivory & Gold",
        "fabric": "Handloom Cotton",
        "style": "Traditional",
        "occasion": "Wedding, Traditional, Festive",
        "available_sizes": ["Free Size"],
        "price": 65.0,
        "is_available": True,
    },
    {
        "entity_id": 1004,
        "sku": "MG2-KIDS-1004",
        "name": "Magento Junior Pastel Festive Kurta",
        "description": "Exclusive kids festive kurta synced from Magento.",
        "category": "Kids wear",
        "color": "Pastel Blue",
        "fabric": "Soft Cotton",
        "style": "Festive",
        "occasion": "Festive, Wedding",
        "available_sizes": ["XS", "S", "M"],
        "price": 42.0,
        "is_available": True,
    },
    {
        "entity_id": 1005,
        "sku": "MG2-BAG-1005",
        "name": "Magento Structured Leather Handbag",
        "description": "Women exclusive calfskin top-handle handbag.",
        "category": "Handbags",
        "color": "Tan",
        "fabric": "Leather",
        "style": "Classic",
        "occasion": "Office, Casual, Party",
        "available_sizes": ["Free Size"],
        "price": 150.0,
        "is_available": True,
    },
    {
        "entity_id": 1006,
        "sku": "MG2-CAP-1006",
        "name": "Magento Heritage Twill Cap",
        "description": "Unisex six-panel cotton twill cap.",
        "category": "Caps",
        "color": "Charcoal",
        "fabric": "Cotton Twill",
        "style": "Casual",
        "occasion": "Casual",
        "available_sizes": ["Free Size"],
        "price": 32.0,
        "is_available": True,
    },
    {
        "entity_id": 1007,
        "sku": "MG2-COOL-1007",
        "name": "Magento Acetate Wayfarer Coolers",
        "description": "Unisex UV-protected acetate sunglasses.",
        "category": "Coolers",
        "color": "Obsidian Black",
        "fabric": "Bio-Acetate",
        "style": "Contemporary",
        "occasion": "Casual, Party",
        "available_sizes": ["Free Size"],
        "price": 75.0,
        "is_available": True,
    },
]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def _make_portrait_png(width=512, height=768, skin=(200, 165, 138)) -> bytes:
    img = Image.new("RGB", (width, height), (242, 238, 232))
    d = ImageDraw.Draw(img)
    cx = width // 2
    d.ellipse([cx - 42, 70, cx + 42, 165], fill=skin)
    d.rectangle([cx - 85, 190, cx + 85, 420], fill=(45, 60, 85))
    d.rectangle([cx - 70, 420, cx + 70, 700], fill=(35, 38, 46))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_coolers_png() -> bytes:
    img = Image.new("RGB", (512, 384), (246, 243, 238))
    d = ImageDraw.Draw(img)
    d.rectangle([90, 120, 230, 220], fill=(22, 22, 24))
    d.rectangle([282, 120, 422, 220], fill=(22, 22, 24))
    d.rectangle([230, 145, 282, 165], fill=(22, 22, 24))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_plugin_manifest_widget_bundle_and_clean_magento_db(client: TestClient):
    root = client.get("/")
    assert root.status_code == 200
    assert root.json()["plugin"] == "VestIQ_AiStylist"
    assert root.json()["mode"] == "headless_magento_plugin"

    # Confirm zero legacy demo products are seeded automatically
    st = client.get("/api/plugin/magento/status")
    assert st.status_code == 200
    assert st.json()["catalogue_counts"]["demo_fallback_items"] == 0

    widget_js = Path(__file__).resolve().parents[2] / "frontend" / "dist" / "widget" / "vestiq-widget.js"
    assert widget_js.exists(), f"Missing widget bundle at {widget_js}"
    wjs = client.get("/plugin/vestiq-widget.js")
    assert wjs.status_code == 200
    assert "VestIQWidget" in wjs.text


def test_magento_sync_gender_kids_folded_and_size_rules(client: TestClient, monkeypatch):
    # Unauthorized webhook call rejected
    unauth = client.post(
        "/api/plugin/magento/webhook/product-save",
        json={"sku": "UNAUTH-SKU", "name": "Blocked"},
    )
    assert unauth.status_code in (401, 403)

    # Push Magento catalogue via Observer webhook
    save_res = client.post(
        "/api/plugin/magento/webhook/product-save",
        headers=PLUGIN_HEADERS,
        json={"products": MAGENTO_TEST_CATALOGUE},
    )
    assert save_res.status_code == 200, save_res.text
    assert save_res.json()["created"] + save_res.json()["updated"] == len(MAGENTO_TEST_CATALOGUE)

    try:
        # 1. Catalogue gender isolation
        male_cat = client.get("/api/products?model_gender=male").json()
        male_skus = {p["id"] for p in male_cat["items"]}
        assert "MG2-SHIRT-1001" in male_skus
        assert "MG2-VESHTI-1003" in male_skus
        assert "MG2-CAP-1006" in male_skus
        assert "MG2-COOL-1007" in male_skus
        assert "MG2-SAREE-1002" not in male_skus
        assert "MG2-BAG-1005" not in male_skus
        assert "MG2-KIDS-1004" not in male_skus

        female_cat = client.get("/api/products?model_gender=female").json()
        female_skus = {p["id"] for p in female_cat["items"]}
        assert {"MG2-SHIRT-1001", "MG2-SAREE-1002", "MG2-BAG-1005", "MG2-CAP-1006", "MG2-COOL-1007"}.issubset(female_skus)
        assert "MG2-VESHTI-1003" not in female_skus
        assert "MG2-KIDS-1004" not in female_skus

        kids_cat = client.get("/api/products?model_gender=kids").json()
        assert {p["id"] for p in kids_cat["items"]} >= {"MG2-KIDS-1004"}
        assert all(p["target_gender"] == "kids" for p in kids_cat["items"])

        # 2. Federated portrait upload + consent validation + privacy
        png_bytes = _make_portrait_png()
        no_consent = client.post(
            "/api/images/upload",
            headers=PLUGIN_HEADERS,
            files={"file": ("portrait.png", png_bytes, "image/png")},
            data={"consent_given": "false"},
        )
        assert no_consent.status_code == 400

        up = client.post(
            "/api/images/upload",
            headers=PLUGIN_HEADERS,
            files={"file": ("portrait.png", png_bytes, "image/png")},
            data={"consent_given": "true", "model_gender": "male"},
        )
        assert up.status_code == 201, up.text
        img_id = up.json()["id"]

        # Unauthenticated image fetch blocked
        assert client.get(f"/api/images/{img_id}").status_code == 401

        # 3. Gender & Kids mismatch guards during Virtual Try-On
        assert (
            "Gender:Outfit Not matched"
            in client.post(
                "/api/virtual-tryon",
                headers=PLUGIN_HEADERS,
                json={"image_id": img_id, "product_id": "MG2-SAREE-1002", "selected_size": "Free Size", "model_gender": "male"},
            ).json()["detail"]
        )
        assert (
            "Gender:Outfit Not matched"
            in client.post(
                "/api/virtual-tryon",
                headers=PLUGIN_HEADERS,
                json={"image_id": img_id, "product_id": "MG2-BAG-1005", "selected_size": "Free Size", "model_gender": "male"},
            ).json()["detail"]
        )
        assert (
            "Gender:Outfit Not matched"
            in client.post(
                "/api/virtual-tryon",
                headers=PLUGIN_HEADERS,
                json={"image_id": img_id, "product_id": "MG2-VESHTI-1003", "selected_size": "Free Size", "model_gender": "female"},
            ).json()["detail"]
        )
        assert (
            "Kids Wear Only"
            in client.post(
                "/api/virtual-tryon",
                headers=PLUGIN_HEADERS,
                json={"image_id": img_id, "product_id": "MG2-KIDS-1004", "selected_size": "S", "model_gender": "male"},
            ).json()["detail"]
        )
        assert (
            "Kids Wear Only"
            in client.post(
                "/api/virtual-tryon",
                headers=PLUGIN_HEADERS,
                json={"image_id": img_id, "product_id": "MG2-SHIRT-1001", "selected_size": "S", "model_gender": "kids"},
            ).json()["detail"]
        )

        # 4. Folded garment image rejection
        folded_img = Image.new("RGB", (512, 640), (246, 243, 238))
        ImageDraw.Draw(folded_img).rectangle([106, 120, 406, 520], fill=(72, 118, 168))
        fbuf = io.BytesIO()
        folded_img.save(fbuf, format="PNG")
        folded_res = client.post(
            "/api/virtual-tryon/custom-item",
            headers=PLUGIN_HEADERS,
            files={"file": ("folded_shirt.png", fbuf.getvalue(), "image/png")},
            data={"image_id": img_id, "item_kind": "upper_body", "item_name": "Folded Shirt", "selected_size": "M", "model_gender": "male"},
        )
        assert folded_res.status_code == 400
        assert "full, structured, and visible clothes" in folded_res.json()["detail"]

        # 5. Anthropometric Size Recommendation across XS, M, XXL, Free Size
        for body, expected in [
            ({"height_cm": 160, "weight_kg": 48, "chest_cm": 82, "hip_cm": 87}, "XS"),
            ({"height_cm": 173, "weight_kg": 67, "chest_cm": 95, "hip_cm": 100}, "M"),
            ({"height_cm": 185, "weight_kg": 105, "chest_cm": 120, "hip_cm": 123}, "XXL"),
            ({"height_cm": 168, "weight_kg": 62, "chest_cm": 92, "hip_cm": 97, "product_id": "MG2-SAREE-1002"}, "Free Size"),
        ]:
            sz = client.post("/api/virtual-tryon/size-recommendation", headers=PLUGIN_HEADERS, json=body)
            assert sz.status_code == 200
            assert sz.json()["recommended_size"] == expected

        # 6. AI Recommendations strictly return synced Magento SKUs
        rec_res = client.post(
            "/api/recommendations",
            headers=PLUGIN_HEADERS,
            json={"image_id": img_id, "occasion": "Office", "model_gender": "male", "top_k": 5},
        )
        assert rec_res.status_code == 201, rec_res.text
        rec_items = rec_res.json()["recommendations"]
        assert len(rec_items) >= 1
        db = SessionLocal()
        try:
            all_ids = {p.id for p in db.query(Product).all()}
        finally:
            db.close()
        for r in rec_items:
            assert r["product"]["id"] in all_ids
            assert r["product"]["target_gender"] in ("male", "unisex")

        # 7. Mock PhotoRoom v2/edit HTTP call to verify end-to-end Try-On, Layering, Download, and Save Outfit offline
        class _FakePhotoRoomResp:
            def __init__(self, content: bytes):
                self.status_code = 200
                self.content = content
                self.headers = {"content-type": "image/png"}
                self.text = ""

        monkeypatch.setattr("backend.services.vton.httpx.post", lambda *args, **kwargs: _FakePhotoRoomResp(_make_portrait_png()))

        vton_res = client.post(
            "/api/virtual-tryon",
            headers=PLUGIN_HEADERS,
            json={
                "image_id": img_id,
                "product_id": "MG2-SHIRT-1001",
                "selected_size": "M",
                "provider": "photoroom_sandbox",
                "model_gender": "male",
            },
        )
        assert vton_res.status_code == 201, vton_res.text
        job_id = vton_res.json()["id"]
        assert vton_res.json()["status"] == "completed"

        # Layer Coolers onto Try-On output
        promote = client.post(f"/api/virtual-tryon/{job_id}/use-as-portrait", headers=PLUGIN_HEADERS)
        assert promote.status_code == 201
        coolers_try = client.post(
            "/api/virtual-tryon/custom-item",
            headers=PLUGIN_HEADERS,
            files={"file": ("coolers.png", _make_coolers_png(), "image/png")},
            data={"image_id": promote.json()["id"], "item_kind": "coolers", "item_name": "Wayfarer Coolers", "selected_size": "Free Size", "provider": "photoroom_sandbox"},
        )
        assert coolers_try.status_code == 201, coolers_try.text

        # Result download & Saved Outfit
        dl = client.get(f"/api/virtual-tryon/{job_id}/result?download=true", headers=PLUGIN_HEADERS)
        assert dl.status_code == 200
        assert dl.headers["content-type"].startswith("image/png")

        save_outfit = client.post(
            "/api/users/saved-outfits",
            headers=PLUGIN_HEADERS,
            json={"product_id": "MG2-SHIRT-1001", "tryon_job_id": job_id, "selected_size": "M"},
        )
        assert save_outfit.status_code == 201

    finally:
        for item in MAGENTO_TEST_CATALOGUE:
            client.delete(f"/api/plugin/magento/webhook/product-delete/{item['sku']}", headers=PLUGIN_HEADERS)


def test_magento_rest_sync_connector(client: TestClient, monkeypatch):
    class _FakeRestResp:
        def __init__(self, payload):
            self.status_code = 200
            self._payload = payload

        def json(self):
            return self._payload

    monkeypatch.setattr(
        "backend.services.magento.httpx.get",
        lambda *args, **kwargs: _FakeRestResp(
            {
                "items": [
                    {
                        "id": 9001,
                        "sku": f"MG2-REST-{uuid.uuid4().hex[:6]}",
                        "name": "Magento REST Synced Silk Kurta",
                        "price": 110.0,
                        "status": 1,
                        "custom_attributes": [{"attribute_code": "color_label", "value": "Emerald"}],
                        "extension_attributes": {"stock_item": {"is_in_stock": True}},
                    }
                ]
            }
        ),
    )

    sync_res = client.post(
        "/api/plugin/magento/sync",
        headers=PLUGIN_HEADERS,
        json={
            "mode": "rest",
            "magento_base_url": "https://magento.local",
            "magento_access_token": "mock-token",
            "store_code": "default",
            "page_size": 10,
        },
    )
    assert sync_res.status_code == 200, sync_res.text
    assert sync_res.json()["created"] >= 1

    # Clean up REST synced item
    prods = client.get("/api/products").json()["items"]
    for p in prods:
        if p["id"].startswith("MG2-REST-"):
            client.delete(f"/api/plugin/magento/webhook/product-delete/{p['id']}", headers=PLUGIN_HEADERS)
