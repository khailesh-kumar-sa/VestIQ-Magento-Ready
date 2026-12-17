# VESTIQ — Magento 2 Integration Guide (`VestIQ_AiStylist`)

This guide explains how to install, configure, and run the **VESTIQ AI Stylist & Virtual Try-On** plugin (`VestIQ_AiStylist`) inside an existing **Magento 2** e-commerce store.

---

## 1. Prerequisites

- **Magento 2** store with **PHP >= 8.1**
- **VESTIQ Headless AI Microservice** running and reachable from your Magento server (default: `http://127.0.0.1:8000`)
- Matching **`PLUGIN_SHARED_SECRET`** configured in:
  - `E:\VestIQ\.env` (`PLUGIN_SHARED_SECRET=...`)
  - Magento Admin Configuration (`Stores → Configuration → VESTIQ AI → AI Stylist & Virtual Try-On → Plugin Shared Secret`)

---

## 2. Installing the Magento 2 Module

Copy the `VestIQ/AiStylist` module from this repository into your Magento 2 `app/code/` directory:

```bash
# 1. Copy the plugin module into your Magento 2 installation
mkdir -p /path/to/magento2/app/code/VestIQ
cp -R /path/to/VestIQ/magento-module/VestIQ/AiStylist /path/to/magento2/app/code/VestIQ/

# 2. Enable and compile the Magento module
cd /path/to/magento2
php bin/magento module:enable VestIQ_AiStylist
php bin/magento setup:upgrade
php bin/magento setup:di:compile
php bin/magento setup:static-content:deploy -f
php bin/magento cache:flush
```

Wait for **Admin Menu / ACL** registration (`etc/acl.xml`, `etc/adminhtml/system.xml`, and `etc/db_schema.xml` creating the `vestiq_sync_log` table).

---

## 3. Configuring VESTIQ in Magento Admin

1. Log in to **Magento Admin**.
2. Go to **Stores → Configuration → VESTIQ AI → AI Stylist & Virtual Try-On**.
3. Configure the fields under **VESTIQ Plugin Connection & Storefront Settings**:
   - **Enable VESTIQ AI Plugin**: `Yes`
   - **VESTIQ AI Engine URL**: URL where `uvicorn backend.main:app` is running (e.g., `http://127.0.0.1:8000` or your internal microservice URL).
   - **Plugin Shared Secret (`X-VestIQ-Plugin-Key`)**: Enter the exact value of `PLUGIN_SHARED_SECRET` from VESTIQ's `.env`. Stored encrypted via Magento's `Encrypted` backend model and never exposed to browser JavaScript.
   - **Real-time Catalog Sync on Product Save/Delete**: `Yes` (pushes `catalog_product_save_after` and `catalog_product_delete_after` events automatically).
   - **Show "Try On & Size AI" on Product Detail Page**: `Yes` (renders buttons inside `product.info.main` via `catalog_product_view.xml`).
   - **Show Floating AI Stylist Launcher Across Storefront**: `Yes` (renders floating launcher via `default.xml`).
   - **Proxy Request Timeout (Seconds)**: Default `90` (recommended `60–120` for Virtual Try-On inference).
4. Click **Save Config** and flush cache (`php bin/magento cache:flush`).

---

## 4. Connecting & Syncing Your Magento Catalogue

VESTIQ works strictly with your Magento store's catalogue using **four complementary sync paths**:

### Option A — Initial Full CLI Sync (`bin/magento`)
Run this once after installation to push all visible enabled products into VESTIQ:

```bash
cd /path/to/magento2
php bin/magento vestiq:catalog:sync --limit=500 --store=0
```

### Option B — Automatic Real-Time Observer Webhooks
Once enabled in Admin Config:
- Creating or editing any product in Magento triggers `VestIQ\AiStylist\Observer\CatalogProductSaveObserver` (`catalog_product_save_after`) → `POST /api/plugin/magento/webhook/product-save`.
- Deleting any product triggers `VestIQ\AiStylist\Observer\CatalogProductDeleteObserver` (`catalog_product_delete_after`) → `DELETE /api/plugin/magento/webhook/product-delete/{sku}`.
- Every sync attempt and HTTP response is recorded in Magento's `vestiq_sync_log` table.

### Option C — On-Demand Sync from Magento Product Page
When a shopper clicks **Virtual Try-On**, **Find My Size**, or **AI Stylist** on a Magento Product Detail Page, `VestIQ\AiStylist\Block\StylistWidget` passes that live product's context (`sku`, `entity_id`, `name`, `price`, `category`, `color`, `fabric`, `target_gender`, `available_sizes`, `image_url`, `is_available`) to the storefront drawer, which automatically ensures the SKU is synced through Magento's authenticated proxy before running size fit or try-on.

### Option D — Pull Sync via Magento REST API or MySQL EAV DB
Configure in `E:\VestIQ\.env` (or pass directly to `POST /api/plugin/magento/sync`):
- **REST API Pull**: Set `MAGENTO_BASE_URL`, `MAGENTO_ACCESS_TOKEN`, `MAGENTO_STORE_CODE` → calls Magento `/rest/{store_code}/V1/products`.
- **Direct MySQL EAV Pull**: Set `MAGENTO_DB_URL=mysql+pymysql://user:password@127.0.0.1:3306/magento` → queries `catalog_product_entity`, `catalog_product_entity_varchar`, `catalog_product_entity_decimal`, `catalog_category_product`, `cataloginventory_stock_item`, and product gallery tables.

---

## 5. Storefront Workflow & Enforced Rules Inside Magento

1. **Product Detail Page (`catalog_product_view.xml`)**:
   - Adds **Virtual Try-On**, **Find My Size**, and **AI Stylist** buttons right below Magento's **Add to Cart** block (`product.info.addtocart`).
   - Clicking **Add Size `<X>` to Cart** inside VESTIQ's drawer automatically selects the matching Magento size swatch inside `#product_addtocart_form` and triggers `#product-addtocart-button`.
2. **Global Storefront (`default.xml`)**:
   - Adds the floating **VESTIQ AI Stylist** button to recommend matching outfits across your synced Magento catalogue based on uploaded portrait tone, occasion (`Casual`, `Formal`, `Office`, `Wedding`, `Party`, `Traditional`, `Ethnic`, `Festive`), color, style, and size.
3. **Secure Authentication (`Controller/Proxy/Api.php`)**:
   - Storefront widget calls `/vestiq/proxy/api?path=/api/...`.
   - Magento PHP verifies the shopper session (`CustomerSession`), resolves `mg_<customer_id>` (or `guest_<hash>` for guests), attaches `X-VestIQ-Plugin-Key`, and proxies to VESTIQ.
4. **Built-in Business & Validation Rules**:
   - **Customer Portrait & Consent**: Explicit consent required before CV visual analysis; manual skin-tone correction supported.
   - **Size Recommendation (`XS`–`XXL`, `Free Size`)**: Computes fit from height (cm), weight (kg), chest (cm), and hip (cm).
   - **Gender Matching**:
     - `male`: Male + Unisex items (`Shirts`, `Trousers`, `T-shirts`, `Veshti / Dhoti`, `Caps`, `Coolers`); trying `Sarees`, `Kurtis`, `Dresses`, or `Handbags` returns `Gender:Outfit Not matched`.
     - `female`: Female + Unisex items (`Sarees`, `Kurtis`, `Dresses`, `Handbags`, `Shirts`, `Trousers`, `T-shirts`, `Caps`, `Coolers`); trying male-exclusive `Veshti / Dhoti` or `Sherwani` returns `Gender:Outfit Not matched`.
   - **Kids Isolation**: Products categorized as `Kids wear` (or `target_gender=kids`) can only be tried on `kids` model profiles; mismatch returns `Kids Wear Only`.
   - **Structured Garment Check**: Folded garment uploads are rejected with `"Folded clothes are not supported. Please provide images of full, structured, and visible clothes."` (unisex/female accessories `Cap`, `Handbag`, `Coolers` are supported).
   - **Multi-Layer Try-On**: Use **Layer Next Piece** to chain outfits and accessories sequentially, then **Download** or **Save Outfit**.

---

## 6. Running the Headless VESTIQ Microservice

Ensure the widget SDK is built and launch the VESTIQ service:

```powershell
# Build storefront JS/CSS widget bundle (`frontend/dist/widget/vestiq-widget.js`)
cd E:\VestIQ\frontend
npm run build

# Start VESTIQ plugin API
cd E:\VestIQ
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Verify connectivity before testing in Magento:
- `GET http://127.0.0.1:8000/` → returns `VestIQ_AiStylist` plugin manifest
- `GET http://127.0.0.1:8000/api/plugin/magento/status` → returns active mode and synced Magento SKU count
- `GET http://127.0.0.1:8000/plugin/vestiq-widget.js` → serves compiled storefront widget JS
- `GET http://127.0.0.1:8000/docs` → OpenAPI / Swagger interactive reference

---

## 7. Troubleshooting

- **`Invalid X-VestIQ-Plugin-Key` (`401`)**: Ensure Magento Admin's **Plugin Shared Secret** exactly matches `PLUGIN_SHARED_SECRET` in `E:\VestIQ\.env`.
- **`VESTIQ upstream unavailable` (`502`)**: Confirm `uvicorn backend.main:app` is running and reachable from the PHP-FPM / Apache / Nginx host running Magento. If Magento runs inside Docker, use `http://host.docker.internal:8000` (or the container service name) as **VESTIQ AI Engine URL**, while pointing `getWidgetScriptUrl()` or a reverse proxy rule so customer browsers can also load `/plugin/vestiq-widget.js`.
- **Inspecting Sync History in Magento DB**:
  ```sql
  SELECT entity_id, sku, event_type, status, detail, created_at
  FROM vestiq_sync_log
  ORDER BY entity_id DESC
  LIMIT 25;
  ```
