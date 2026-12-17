# VESTIQ — Magento 2 AI Stylist & Virtual Try-On Plugin (`VestIQ_AiStylist`)

**Tagline:** *Intelligence Meets Style*

VESTIQ is a **pure headless AI plugin** designed to integrate directly into an existing **Magento 2** e-commerce platform (`app/code/VestIQ/AiStylist`), working seamlessly with Magento's own UI/UX, customer accounts, and product catalogue database. There is **no standalone storefront frontend or hardcoded sample product catalogue**.

---

## Architecture Overview

1. **Magento 2 Module (`magento-module/VestIQ/AiStylist/`)**:
   - **Storefront PDP & Global Injection** (`view/frontend/layout/catalog_product_view.xml`, `default.xml`, `stylist_widget.phtml`): Injects **Virtual Try-On**, **Find My Size**, and **AI Stylist** action buttons directly onto Magento Product Detail Pages and a compact storefront trigger.
   - **Secure Server-Side BFF Proxy** (`Controller/Proxy/Api.php`): Forwards Magento shopper/admin requests to the VESTIQ microservice while attaching encrypted `X-VestIQ-Plugin-Key` and Magento session customer headers (`X-Magento-Customer-Id`, `Email`, `Name`, `Store-Code`)—never exposing credentials in browser JS.
   - **Real-Time Catalog Synchronization**:
     - `Observer/CatalogProductSaveObserver.php` (`catalog_product_save_after`)
     - `Observer/CatalogProductDeleteObserver.php` (`catalog_product_delete_after`)
     - `Console/Command/SyncCatalogCommand.php` (`php bin/magento vestiq:catalog:sync --limit=500`)
   - **Admin Configuration** (`etc/adminhtml/system.xml`): Encrypted shared secret, VESTIQ Engine URL, PDP button toggle, and floating stylist toggle under **Stores → Configuration → VESTIQ AI**.

2. **Embeddable Storefront Widget SDK (`frontend/src/widget.jsx` → `dist/widget/vestiq-widget.js`)**:
   - Lightweight React + Tailwind IIFE widget mounted into Magento's theme (`window.VestIQWidget.mount(cfg)`).
   - Provides the interactive workflow drawer over Magento's existing storefront:
     - Portrait upload with explicit consent + automatic skin-tone analysis & manual correction
     - Anthropometric size recommender (`XS`, `S`, `M`, `L`, `XL`, `XXL`, `Free Size`) from height, weight, chest, and hip
     - Strict gender & Kids isolation (`male`, `female`, `kids`) with clear error banners (`Gender:Outfit Not matched`, `Kids Wear Only`)
     - Structured garment check rejecting folded clothing (`"Folded clothes are not supported. Please provide images of full, structured, and visible clothes."`)
     - Accessories (`Caps`, `Coolers`, `Handbags`) & multi-layer try-on (`Layer Next Piece`) + direct **Add Size to Cart** hook (`#product_addtocart_form`)

3. **Headless AI Microservice (`backend/`)**:
   - FastAPI engine serving `/api/plugin/magento/*`, `/api/images/*`, `/api/recommendations`, `/api/virtual-tryon/*`, `/api/products/*`, and static widget SDK `/plugin/vestiq-widget.js`.
   - Connects directly to Magento's **REST API (`V1/products`)**, **MySQL EAV database (`catalog_product_entity`)**, or real-time **Observer webhooks**.

---

## Magento 2 Installation

```bash
# 1. Copy the plugin into your Magento 2 codebase
cp -R magento-module/VestIQ /path/to/magento2/app/code/

# 2. Enable module & run setup/DI compile
cd /path/to/magento2
php bin/magento module:enable VestIQ_AiStylist
php bin/magento setup:upgrade
php bin/magento setup:di:compile
php bin/magento cache:flush

# 3. Configure in Magento Admin:
#    Stores -> Configuration -> VESTIQ AI -> AI Stylist & Virtual Try-On
#    - Service URL: http://127.0.0.1:8000 (or your microservice host)
#    - Shared Secret: matches PLUGIN_SHARED_SECRET in VESTIQ .env

# 4. Sync existing Magento catalog into VESTIQ
php bin/magento vestiq:catalog:sync --limit=500
```

---

## Running the VESTIQ Plugin Service

```powershell
# 1. Rebuild storefront widget SDK (`dist/widget/vestiq-widget.js` + `.css`)
cd E:\VestIQ\frontend
npm run build

# 2. Start VESTIQ headless plugin service
cd E:\VestIQ
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000

# Endpoints:
#   Manifest:   http://127.0.0.1:8000/
#   Widget JS:  http://127.0.0.1:8000/plugin/vestiq-widget.js
#   Status API: http://127.0.0.1:8000/api/plugin/magento/status
#   Swagger:    http://127.0.0.1:8000/docs
```

### Automated Verification
```powershell
cd E:\VestIQ
.\.venv\Scripts\python.exe -m pytest backend/tests/test_vestiq.py -v
```
