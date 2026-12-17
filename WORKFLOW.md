# VESTIQ — Complete Code Workflow & Architecture Reference

This document traces the complete execution workflow of the **VESTIQ (`VestIQ_AiStylist`)** Magento 2 plugin codebase—from Magento storefront interactions and PHP proxy authentication through Python FastAPI endpoints, catalogue synchronization, computer vision, AI recommendation, sizing, and virtual try-on generation.

---

## 1. High-Level System Architecture

```mermaid
flowchart LR
    Shopper["Magento 2 Storefront<br/>(PDP & Global Layout)"] --> Widget["vestiq-widget.js<br/>(frontend/src/widget.jsx)"]
    Widget -->|"POST / GET / DELETE<br/>?path=/api/..."| Proxy["Magento PHP BFF Proxy<br/>(Controller/Proxy/Api.php)"]
    Proxy -->|"X-VestIQ-Plugin-Key +<br/>X-Magento-Customer-*"| API["FastAPI Microservice<br/>(backend/main.py)"]

    Admin["Magento 2 Admin / CLI"] -->|"catalog_product_save_after<br/>catalog_product_delete_after<br/>bin/magento vestiq:catalog:sync"| Observer["VestIqClient.php & Observers"]
    Observer -->|"Webhook Push"| PluginRouter["backend/routers/plugin.py"]

    API --> Core["Auth, Config & DB<br/>(backend/core.py)"]
    API --> Studio["studio.py<br/>(Images, Size, Recs, Try-On)"]
    API --> PluginRouter
    PluginRouter --> MagentoSync["magento.py<br/>(Webhook / REST / MySQL EAV)"]
    Studio --> Vision["vision.py<br/>(MediaPipe + OpenCV)"]
    Studio --> RecEngine["recommender.py<br/>(CLIP / MobileNet / TF-IDF / Size)"]
    Studio --> VTON["vton.py<br/>(PhotoRoom v2/edit / FASHN VTON)"]
    Core --> DB[("SQLite<br/>vestiq.db")]
```

---

## 2. Startup & Initialization Workflow

1. **`backend/main.py` (`lifespan`)**:
   - Ensures local directories exist (`uploads/`, `generated/`, `sample_data/`, `models/`).
   - Creates SQLAlchemy tables in `vestiq.db` (`Base.metadata.create_all`) defined in [models.py](file:///E:/VestIQ/backend/models.py).
   - Runs `ensure_sqlite_columns()` in [core.py](file:///E:/VestIQ/backend/core.py) to add Magento plugin columns (`users.magento_customer_id`, `users.magento_store_code`, `products.external_source`, `products.magento_sku`, `products.magento_entity_id`) if upgrading an existing database.
   - Calls `seed_database(db)` in [seed.py](file:///E:/VestIQ/backend/seed.py), which initializes RBAC roles (`customer`, `admin`), API service accounts, and removes any legacy `is_demo_data=True` rows so only Magento-synced products remain.
   - Registers API routers (`plugin_router`, `images_router`, `products_router`, `recommendations_router`, `tryon_router`, `users_router`, `auth_router`, `admin_router`) and mounts compiled widget assets (`frontend/dist/widget`) at `/plugin`.

---

## 3. Storefront Injection & Request Authentication Flow

### A. Magento Theme Rendering (`magento-module/VestIQ/AiStylist/`)
1. **Layout Injection**:
   - [catalog_product_view.xml](file:///E:/VestIQ/magento-module/VestIQ/AiStylist/view/frontend/layout/catalog_product_view.xml) adds `VestIQ\AiStylist\Block\StylistWidget` (`pdp_mode = true`) inside `product.info.main` right after `product.info.addtocart`.
   - [default.xml](file:///E:/VestIQ/magento-module/VestIQ/AiStylist/view/frontend/layout/default.xml) adds `StylistWidget` (`pdp_mode = false`) inside `before.body.end` across all storefront pages.
2. **Template Bootstrap (`stylist_widget.phtml`)**:
   - Reads config from [Block/StylistWidget.php](file:///E:/VestIQ/magento-module/VestIQ/AiStylist/Block/StylistWidget.php): `proxyUrl`, `serviceUrl`, `storeCode`, `customer` session identity (`mg_<id>` or `guest_<md5>`), and live `current_product` payload from `VestIqClient::buildProductPayload()`.
   - Loads `<serviceUrl>/plugin/vestiq-widget.css` and `<serviceUrl>/plugin/vestiq-widget.js`, attaches `cfg.onAddToCart` (selects matching text swatch in `#product_addtocart_form` and clicks `#product-addtocart-button`), and calls `window.VestIQWidget.mount(cfg)`.

### B. Secure Proxy Authentication (`Api.php` → `core.py`)
1. Browser JS (`widget.jsx`) sends API calls to Magento's frontend route `/vestiq/proxy/api?path=/api/...` — never holding `PLUGIN_SHARED_SECRET` or external AI keys.
2. [Controller/Proxy/Api.php](file:///E:/VestIQ/magento-module/VestIQ/AiStylist/Controller/Proxy/Api.php) validates `path` starts with `/api/`, reads Magento `CustomerSession`, attaches:
   - `X-VestIQ-Plugin-Key` (decrypted from Magento Admin encrypted config via `Helper/Config.php`)
   - `X-Magento-Customer-Id`, `X-Magento-Customer-Email`, `X-Magento-Customer-Name`, `X-Magento-Store-Code`
   and forwards JSON or `multipart/form-data` uploads to FastAPI.
3. `get_current_user()` in [core.py](file:///E:/VestIQ/backend/core.py) inspects incoming headers:
   - **Mode 1 (`X-VestIQ-Plugin-Key`)**: Verifies shared secret with `hmac.compare_digest`, then `_resolve_magento_federated_user()` finds or provisions the federated `User` + `CustomerProfile` bound to `(magento_customer_id, magento_store_code)`.
   - **Mode 2 (`Authorization: Bearer <jwt>`)**: Decodes JWT via `_authenticate_jwt()` and checks `revoked_tokens`.
4. `require_admin_or_plugin()` protects sync and webhook endpoints (`/api/plugin/magento/sync`, `/webhook/product-save`, `/webhook/product-delete/{sku}`).

---

## 4. Magento Catalogue Synchronization Workflow

Products enter VESTIQ's `products`, `product_images`, and `product_attributes` tables strictly from Magento via [magento.py](file:///E:/VestIQ/backend/services/magento.py) and [plugin.py](file:///E:/VestIQ/backend/routers/plugin.py):

1. **Real-Time Observers**:
   - `catalog_product_save_after` → [CatalogProductSaveObserver.php](file:///E:/VestIQ/magento-module/VestIQ/AiStylist/Observer/CatalogProductSaveObserver.php) → `VestIqClient::syncProduct()` → `POST /api/plugin/magento/webhook/product-save`.
   - `catalog_product_delete_after` → [CatalogProductDeleteObserver.php](file:///E:/VestIQ/magento-module/VestIQ/AiStylist/Observer/CatalogProductDeleteObserver.php) → `VestIqClient::deleteProductBySku()` → `DELETE /api/plugin/magento/webhook/product-delete/{sku}`.
   - Sync outcomes are persisted into Magento's `vestiq_sync_log` table (`etc/db_schema.xml`).
2. **Magento CLI Batch Push**:
   - `php bin/magento vestiq:catalog:sync` ([SyncCatalogCommand.php](file:///E:/VestIQ/magento-module/VestIQ/AiStylist/Console/Command/SyncCatalogCommand.php)) queries enabled visible products for the configured store and batches them to `/api/plugin/magento/webhook/product-save`.
3. **Pull Sync Connectors (`POST /api/plugin/magento/sync`)**:
   - `sync_from_magento_rest()` fetches `/rest/{store_code}/V1/products` via `httpx`.
   - `sync_from_magento_mysql()` queries Magento EAV tables (`catalog_product_entity`, varchar/int/decimal attributes, `cataloginventory_stock_item`, categories, media gallery) via `pymysql`.
4. **Normalization (`upsert_magento_products`)**:
   - Infers `garment_type` (`upper_body`, `lower_body`, `full_body`, `veshti_dhoti`, `kids_wear`, `cap`, `handbag`, `coolers`) and `target_gender` (`male`, `female`, `kids`, `unisex`) via `infer_garment_type()` and `infer_target_gender()`.
   - Downloads the Magento media image via `_download_or_fallback_image()` (with studio image generation fallback if absent).

---

## 5. Storefront Plugin Feature Workflows

### A. Customer Photo Upload & Computer Vision (`POST /api/images/upload` → `vision.py`)
1. `validate_and_save_image()` enforces explicit `consent_given == True`, allowed extensions (`jpg`, `jpeg`, `png`, `webp`), size limit, and minimum `>= 128px` image validation.
2. `analyze_customer_image()` executes:
   - `_detect_pose_mediapipe()` using BlazePose landmarks (`pose_landmarker_lite.task`, with OpenCV Haar fallback) to verify upper-body framing.
   - Segmentation (`selfie_segmenter.tflite`) + OpenCV CIE `L*a*b*` **ITA°** calculation to estimate one of 6 objective `SKIN_TONE_CATEGORIES` and suggest matching `SKIN_TONE_PALETTES`.
3. Customers can manually correct skin tone or switch active model profile (`female` / `male` / `kids`) via `PUT /api/images/{image_id}/analysis`.
4. Stored customer portraits remain strictly private (`GET /api/images/{image_id}` verifies ownership).

### B. Catalogue Filtering & Gender / Kids Isolation (`catalogue.py` & `studio.py`)
When browsing or querying `/api/products?model_gender=...` or running recommendations/try-on:
- **`male` model**: Permitted `target_gender` ∈ `{male, unisex}` (`Shirts`, `Trousers`, `T-shirts`, `Veshti / Dhoti`, `Caps`, `Coolers`).
- **`female` model**: Permitted `target_gender` ∈ `{female, unisex}` (`Sarees`, `Kurtis`, `Dresses`, `Handbags`, plus unisex `Shirts`, `Trousers`, `T-shirts`, `Caps`, `Coolers`).
- **`kids` model**: Strictly isolated to `target_gender == "kids"` (`Kids wear`).
- `_validate_gender_outfit_match()` raises HTTP `400`:
  - `"Kids Wear Only — ..."` if an adult model selects Kids wear or a `kids` model selects adult clothing.
  - `"Gender:Outfit Not matched — ..."` if a `male` model selects female-only items (e.g., Saree, Kurti, Handbag) or a `female` model selects male-only items (e.g., Veshti/Dhoti, Sherwani).

### C. Folded-Garment Rejection (`validate_structured_garment_image` in `vision.py`)
Before try-on runs on either a catalogue product or custom upload (`POST /api/virtual-tryon/custom-item`):
1. Immediately rejects filenames/metadata containing `"fold"` (`"Folded clothes are not supported. Please provide images of full, structured, and visible clothes."`).
2. Exempts accessories (`cap`, `handbag`, `coolers`) from sleeve/drape silhouette geometry checks.
3. For apparel, extracts foreground silhouette contour via alpha or border median subtraction and computes bounding extent, aspect ratio, and trimmed horizontal row-width standard deviation (`extent >= 0.85 and aspect_ratio <= 1.65 and rel_width_std < 0.095`), raising `ValueError` → HTTP `400` on rectangular folded blocks.

### D. Anthropometric Size Recommendation (`POST /api/virtual-tryon/size-recommendation` → `recommender.py`)
1. `recommend_size()` evaluates customer `height_cm`, `weight_kg`, `chest_cm`, `hip_cm`, BMI, and torso measurements to compute the ideal standard fit (`XS`, `S`, `M`, `L`, `XL`, `XXL`) plus next-closest alternative.
2. When inspecting a `Free Size` item (e.g. Saree, Cap, Coolers, Handbag, Veshti), returns `"recommended_size": "Free Size"`; otherwise maps onto the selected Magento SKU's `available_sizes`.

### E. AI Style Recommendations (`POST /api/recommendations` → `recommender.py`)
`recommend_products()` scores only active Magento-synced `Product` rows in `vestiq.db` across:
1. Hard rules: `is_available`, gender/kids isolation, `preferred_category`, `preferred_size`, and budget bounds.
2. Occasion/style/fabric keyword compatibility (`OCCASION_KEYWORDS`) + pure-NumPy TF-IDF cosine similarity (`_tfidf_similarities`).
3. Color harmony (`COLOR_GROUPS` + `SKIN_TONE_PALETTES`).
4. Visual embeddings: Fashion-CLIP (`patrickjohncyh/fashion-clip`) or MobileNet (`mobilenet_v3_large.tflite` / `mobilenetv2-12.onnx`) or OpenCV HSV+Lab histogram fallback.
5. Saves ranked results to `recommendation_sessions` & `recommended_products` with natural-language explanations.

### F. Virtual Try-On & Multi-Layer Outfit Chaining (`POST /api/virtual-tryon` → `vton.py`)
1. `get_vton_provider()` resolves `PhotoRoomTryOnProvider` (`photoroom` / `photoroom_sandbox`, using automatic live → sandbox key failover across `PHOTOROOM_LIVE_KEY` / `PHOTOROOM_SANDBOX_KEY` and secondary VestIQ keys) or `FashnVtonProvider` (`fashn-ai/fashn-vton-1.5` on CUDA >= 8 GB VRAM).
2. Sends customer image, structured garment/accessory image, `SIZE_FIT_SCALE[selected_size]` sizing prompt framing, `pose`, and `scene` to PhotoRoom `v2/edit` (`PHOTOROOM_V2_EDIT_URL`).
3. Writes output PNG and side-by-side comparison PNG into `generated/user_<id>/` and records `VirtualTryOnJob` + `GeneratedResult`.
4. **Layering & Post-Actions**:
   - **Layer Next Piece**: `POST /api/virtual-tryon/{job_id}/use-as-portrait` promotes the generated try-on PNG to a new `UploadedImage` so the customer can layer a jacket, cap, coolers, or handbag onto the result.
   - **Download**: `GET /api/virtual-tryon/{job_id}/result?download=true`.
   - **Save Outfit**: `POST /api/users/saved-outfits` stores the SKU + job into `saved_outfits`.

---

## 6. Interactive End-to-End Magento Customer Flow

```mermaid
sequenceDiagram
    actor Shopper
    participant PDP as Magento 2 PDP (#product_addtocart_form)
    participant Widget as vestiq-widget.js Drawer
    participant Proxy as Magento /vestiq/proxy/api
    participant FastAPI as VESTIQ Microservice

    Shopper->>PDP: Opens Magento Garment Page
    PDP->>Widget: Mounts [Virtual Try-On] [Find My Size] [AI Stylist]
    Shopper->>Widget: Clicks "Find My Size" & enters Height/Weight/Chest/Hip
    Widget->>Proxy: POST /api/virtual-tryon/size-recommendation
    Proxy->>FastAPI: Adds X-VestIQ-Plugin-Key + Magento Customer Headers
    FastAPI-->>Widget: Returns e.g. "M" & auto-selects size
    Shopper->>Widget: Uploads Portrait (with consent) & selects Model (Female/Male/Kids)
    Widget->>Proxy: POST /api/images/upload
    FastAPI-->>Widget: Skin tone ITA° + Visual Analysis
    Shopper->>Widget: Clicks "Generate Virtual Try-On"
    Widget->>Proxy: POST /api/virtual-tryon
    FastAPI->>FastAPI: Validates Gender/Kids Isolation & Structured Garment (No Folded Clothes)
    FastAPI-->>Widget: Returns Try-On Image + Comparison + Layer/Download/Save Options
    Shopper->>Widget: Clicks "Add Size M to Cart"
    Widget->>PDP: Selects Magento Size "M" swatch & triggers #product-addtocart-button
```
