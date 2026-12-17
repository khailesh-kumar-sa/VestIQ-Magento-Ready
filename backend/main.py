"""VESTIQ Headless Magento 2 AI Plugin Service Entrypoint."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.core import Base, PROJECT_ROOT, SessionLocal, engine, ensure_sqlite_columns, get_settings
from backend.routers.accounts import auth_router, users_router
from backend.routers.catalogue import admin_router, products_router
from backend.routers.plugin import plugin_router
from backend.routers.studio import images_router, recommendations_router, tryon_router
from backend.seed import seed_database
from backend.services.vision import SKIN_TONE_CATEGORIES
from backend.services.vton import get_vton_capabilities

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize storage directories, SQLite schema, and RBAC service accounts on startup."""
    settings.upload_path
    settings.generated_path
    settings.sample_data_path
    settings.models_path
    Base.metadata.create_all(bind=engine)
    ensure_sqlite_columns()
    db = SessionLocal()
    try:
        seed_database(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="VESTIQ — Magento 2 AI Stylist & Virtual Try-On Plugin API",
    description=(
        "Headless AI plugin engine (`VestIQ_AiStylist`) connecting directly to an existing Magento 2 store. "
        "Provides storefront BFF proxy authentication, Magento REST/MySQL/Observer catalogue synchronization, "
        "anthropometric size recommendations, strict gender/kids & folded-garment validation, "
        "hybrid visual styling, and PhotoRoom / FASHN VTON virtual try-on."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in (
    plugin_router,
    images_router,
    products_router,
    recommendations_router,
    tryon_router,
    users_router,
    auth_router,
    admin_router,
):
    app.include_router(router)


@app.get("/", tags=["Plugin"])
def plugin_manifest():
    """Headless Magento plugin root descriptor (no standalone storefront UI)."""
    return {
        "plugin": "VestIQ_AiStylist",
        "mode": "headless_magento_plugin",
        "status": "ok",
        "tagline": "Intelligence Meets Style",
        "widget_sdk_js": "/plugin/vestiq-widget.js",
        "widget_sdk_css": "/plugin/vestiq-widget.css",
        "magento_status_endpoint": "/api/plugin/magento/status",
        "swagger_docs": "/docs",
    }


@app.get("/api/health", tags=["System"])
def health_check():
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "plugin": "VestIQ_AiStylist",
        "tagline": "Intelligence Meets Style",
    }


@app.get("/api/system/capabilities", tags=["System"])
def system_capabilities():
    return {
        "app": settings.APP_NAME,
        "plugin": "VestIQ_AiStylist",
        "skin_tone_categories": SKIN_TONE_CATEGORIES,
        "vton": get_vton_capabilities(),
        "fashion_embedding_model": settings.FASHION_EMBEDDING_MODEL,
    }


# Serve compiled embeddable storefront widget SDK for Magento 2 themes (`vestiq-widget.js` / `vestiq-widget.css`)
_WIDGET_DIR = PROJECT_ROOT / "frontend" / "dist" / "widget"
if _WIDGET_DIR.exists():
    app.mount("/plugin", StaticFiles(directory=str(_WIDGET_DIR)), name="vestiq-plugin-widget")
