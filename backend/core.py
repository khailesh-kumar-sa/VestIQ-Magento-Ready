"""
Core configuration, SQLite/SQLAlchemy engine, JWT authentication, RBAC, and
safe image upload validation for VESTIQ.
"""

from __future__ import annotations

import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException, UploadFile, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from PIL import Image
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, declarative_base, sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
_mpl_dir = PROJECT_ROOT / "models" / "mpl_cache"
_mpl_dir.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("MPLCONFIGDIR", str(_mpl_dir))


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables / .env."""

    APP_NAME: str = "VESTIQ"
    APP_ENV: str = "development"
    SECRET_KEY: str = "vestiq-dev-secret-key-change-in-production-8f4d2c1b"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 720

    DATABASE_URL: str = f"sqlite:///{(PROJECT_ROOT / 'vestiq.db').as_posix()}"

    UPLOAD_DIR: str = str(PROJECT_ROOT / "uploads")
    GENERATED_DIR: str = str(PROJECT_ROOT / "generated")
    SAMPLE_DATA_DIR: str = str(PROJECT_ROOT / "sample_data")
    MODELS_DIR: str = str(PROJECT_ROOT / "models")

    MAX_UPLOAD_SIZE_MB: int = 10
    ALLOWED_IMAGE_EXTENSIONS: str = "jpg,jpeg,png,webp"

    VTON_PROVIDER: str = "auto"
    FASHION_EMBEDDING_MODEL: str = "patrickjohncyh/fashion-clip"
    ALLOW_MODEL_DOWNLOAD: bool = True

    PHOTOROOM_LIVE_KEY: str = ""
    PHOTOROOM_SANDBOX_KEY: str = ""
    PHOTOROOM_VESTIQ_LIVE_KEY: str = ""
    PHOTOROOM_VESTIQ_SANDBOX_KEY: str = ""
    PHOTOROOM_DEFAULT_MODE: str = "live"

    # Magento 2 Plugin Integration
    PLUGIN_SHARED_SECRET: str = "vestiq-magento-plugin-secret-2026"
    MAGENTO_BASE_URL: str = ""
    MAGENTO_ACCESS_TOKEN: str = ""
    MAGENTO_DB_URL: str = ""
    MAGENTO_STORE_CODE: str = "default"

    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,http://127.0.0.1:8000"

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def upload_path(self) -> Path:
        p = Path(self.UPLOAD_DIR)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def generated_path(self) -> Path:
        p = Path(self.GENERATED_DIR)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def sample_data_path(self) -> Path:
        p = Path(self.SAMPLE_DATA_DIR)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def models_path(self) -> Path:
        p = Path(self.MODELS_DIR)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def allowed_extensions_set(self) -> set[str]:
        return {
            ext.strip().lower().lstrip(".")
            for ext in self.ALLOWED_IMAGE_EXTENSIONS.split(",")
            if ext.strip()
        }

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_SIZE_MB * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

# --- Database Engine & Session ---

connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(settings.DATABASE_URL, connect_args=connect_args, echo=False, future=True)


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection, _connection_record):
    if settings.DATABASE_URL.startswith("sqlite"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_sqlite_columns() -> None:
    """Safely add schema columns to existing SQLite tables without dropping data."""
    if not settings.DATABASE_URL.startswith("sqlite"):
        return
    migrations = [
        ("users", "magento_customer_id", "VARCHAR(64)"),
        ("users", "magento_store_code", "VARCHAR(32) DEFAULT 'default'"),
        ("products", "target_gender", "VARCHAR(16) NOT NULL DEFAULT 'unisex'"),
        ("products", "external_source", "VARCHAR(32) NOT NULL DEFAULT 'local'"),
        ("products", "magento_sku", "VARCHAR(64)"),
        ("products", "magento_entity_id", "INTEGER"),
        ("customer_profiles", "model_gender", "VARCHAR(16) DEFAULT 'female'"),
        ("uploaded_images", "model_gender", "VARCHAR(16) DEFAULT 'female'"),
        ("recommendation_sessions", "model_gender", "VARCHAR(16)"),
    ]
    with engine.begin() as conn:
        for table, col, ddl in migrations:
            cols = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()}
            if col not in cols:
                conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


# --- Security, JWT & File Upload Validation ---

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False


def create_access_token(
    user_id: int, email: str, role: str, expires_delta: Optional[timedelta] = None
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    payload = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please log in again.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc


def _resolve_magento_federated_user(
    db: Session,
    *,
    magento_customer_id: Optional[str],
    magento_email: Optional[str],
    magento_name: Optional[str],
    magento_store: Optional[str],
    is_admin_proxy: bool,
):
    from backend.models import CustomerProfile, Role, User

    role_name = "admin" if is_admin_proxy else "customer"
    ext_id = (magento_customer_id or "").strip()
    if is_admin_proxy and not ext_id:
        ext_id = "magento_admin"
    if not ext_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Magento-Customer-Id header for Magento plugin request.",
        )

    store = (magento_store or settings.MAGENTO_STORE_CODE or "default").strip()
    user = (
        db.query(User)
        .filter(User.magento_customer_id == ext_id, User.magento_store_code == store)
        .first()
    )
    if user:
        return user

    email = (magento_email or f"magento_{store}_{ext_id}@magento.local").strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if user:
        user.magento_customer_id = ext_id
        user.magento_store_code = store
        db.commit()
        db.refresh(user)
        return user

    role = db.query(Role).filter(Role.name == role_name).first()
    if not role:
        role = Role(name=role_name, description=f"VESTIQ {role_name} role")
        db.add(role)
        db.flush()

    user = User(
        email=email,
        full_name=(magento_name or f"Magento Customer #{ext_id}").strip(),
        hashed_password=hash_password(uuid.uuid4().hex),
        role_id=role.id,
        is_active=True,
        magento_customer_id=ext_id,
        magento_store_code=store,
    )
    db.add(user)
    db.flush()
    db.add(CustomerProfile(user_id=user.id, preferred_size="M", preferred_style="Modern Minimalist", preferred_colors=[]))
    db.commit()
    db.refresh(user)
    return user


def verify_plugin_key(x_vestiq_plugin_key: Optional[str] = Header(None)) -> str:
    """Validate Magento 2 extension shared key (`X-VestIQ-Plugin-Key`)."""
    if not x_vestiq_plugin_key or not hmac.compare_digest(
        x_vestiq_plugin_key.strip(), settings.PLUGIN_SHARED_SECRET.strip()
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-VestIQ-Plugin-Key header.",
        )
    return x_vestiq_plugin_key


def _authenticate_jwt(
    credentials: Optional[HTTPAuthorizationCredentials],
    db: Session,
):
    from backend.models import RevokedToken, User

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials or X-VestIQ-Plugin-Key required.",
        )
    payload = decode_access_token(credentials.credentials)
    jti = payload.get("jti")
    if jti and db.query(RevokedToken).filter(RevokedToken.jti == jti).first():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been logged out.",
        )
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed authentication token.",
        )
    user = db.query(User).filter(User.id == int(user_id)).first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or inactive.",
        )
    return user


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_vestiq_plugin_key: Optional[str] = Header(None),
    x_magento_customer_id: Optional[str] = Header(None),
    x_magento_customer_email: Optional[str] = Header(None),
    x_magento_customer_name: Optional[str] = Header(None),
    x_magento_store_code: Optional[str] = Header(None),
    x_magento_admin: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    # Mode 1: Authenticated Magento 2 Proxy Request (federated shopper/admin context)
    if x_vestiq_plugin_key:
        if not hmac.compare_digest(x_vestiq_plugin_key.strip(), settings.PLUGIN_SHARED_SECRET.strip()):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid X-VestIQ-Plugin-Key.",
            )
        is_admin_proxy = (x_magento_admin or "").strip().lower() in ("1", "true", "yes")
        return _resolve_magento_federated_user(
            db,
            magento_customer_id=x_magento_customer_id,
            magento_email=x_magento_customer_email,
            magento_name=x_magento_customer_name,
            magento_store=x_magento_store_code,
            is_admin_proxy=is_admin_proxy,
        )

    # Mode 2: Standard Bearer JWT Token
    return _authenticate_jwt(credentials, db)


def require_admin(current_user=Depends(get_current_user)):
    if not current_user.role or current_user.role.name != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required.",
        )
    return current_user


def require_admin_or_plugin(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_vestiq_plugin_key: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Allow either a signed-in Admin JWT OR a Magento extension request carrying `X-VestIQ-Plugin-Key`."""
    if x_vestiq_plugin_key:
        verify_plugin_key(x_vestiq_plugin_key)
        return _resolve_magento_federated_user(
            db,
            magento_customer_id="magento_admin",
            magento_email="magento_admin@magento.local",
            magento_name="Magento Admin Extension",
            magento_store=settings.MAGENTO_STORE_CODE,
            is_admin_proxy=True,
        )
    user = _authenticate_jwt(credentials, db)
    return require_admin(user)


def validate_and_save_image(
    upload_file: UploadFile, target_dir: Path, filename_prefix: str
) -> tuple[Path, str, int, int, int]:
    """Validate extension, byte size, and PIL image integrity; save and return metadata."""
    if not upload_file.filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing filename.")

    ext = Path(upload_file.filename).suffix.lower().lstrip(".")
    if ext not in settings.allowed_extensions_set:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported image format '.{ext}'. Allowed: {', '.join(sorted(settings.allowed_extensions_set))}.",
        )

    raw_bytes = upload_file.file.read(settings.max_upload_bytes + 1)
    if len(raw_bytes) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")
    if len(raw_bytes) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds {settings.MAX_UPLOAD_SIZE_MB} MB upload limit.",
        )

    safe_ext = "jpg" if ext == "jpeg" else ext
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / f"{filename_prefix}.{safe_ext}"
    out_path.write_bytes(raw_bytes)

    try:
        with Image.open(out_path) as img:
            img.verify()
        with Image.open(out_path) as img:
            width, height = img.size
            fmt = (img.format or safe_ext).lower()
    except Exception as exc:
        out_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is not a valid image.",
        ) from exc

    if width < 128 or height < 128:
        out_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image resolution too small (minimum 128x128 pixels).",
        )

    mime_map = {"jpeg": "image/jpeg", "jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
    return out_path, mime_map.get(fmt, "image/png"), len(raw_bytes), width, height
