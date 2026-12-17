"""SQLAlchemy ORM models for VESTIQ."""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from backend.core import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Role(Base):
    __tablename__ = "roles"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(32), unique=True, nullable=False, index=True)
    description = Column(String(255), nullable=True)

    users = relationship("User", back_populates="role")


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    full_name = Column(String(120), nullable=False)
    hashed_password = Column(String(255), nullable=False)
    role_id = Column(Integer, ForeignKey("roles.id"), nullable=False, index=True)
    is_active = Column(Boolean, default=True, nullable=False)
    magento_customer_id = Column(String(64), nullable=True, index=True)
    magento_store_code = Column(String(32), default="default", nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    role = relationship("Role", back_populates="users")
    profile = relationship(
        "CustomerProfile",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    uploaded_images = relationship(
        "UploadedImage",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    recommendation_sessions = relationship(
        "RecommendationSession",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    tryon_jobs = relationship(
        "VirtualTryOnJob",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    saved_outfits = relationship(
        "SavedOutfit",
        back_populates="user",
        cascade="all, delete-orphan",
    )


class RevokedToken(Base):
    __tablename__ = "revoked_tokens"

    id = Column(Integer, primary_key=True, index=True)
    jti = Column(String(128), unique=True, nullable=False, index=True)
    revoked_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class CustomerProfile(Base):
    __tablename__ = "customer_profiles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    preferred_size = Column(String(16), nullable=True, default="M")
    preferred_style = Column(String(64), nullable=True, default="Modern Minimalist")
    preferred_colors = Column(JSON, nullable=False, default=list)
    skin_tone_category = Column(String(64), nullable=True)
    model_gender = Column(String(16), nullable=True, default="female")
    budget_min = Column(Float, nullable=True)
    budget_max = Column(Float, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="profile")


class UploadedImage(Base):
    __tablename__ = "uploaded_images"

    id = Column(String(64), primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    original_filename = Column(String(255), nullable=False)
    stored_path = Column(String(512), nullable=False)
    mime_type = Column(String(64), nullable=False)
    file_size_bytes = Column(Integer, nullable=False)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    consent_given = Column(Boolean, default=False, nullable=False)
    consent_timestamp = Column(DateTime(timezone=True), nullable=True)
    analysis_status = Column(String(32), default="pending", nullable=False)
    analysis_json = Column(JSON, nullable=True)
    skin_tone_estimated = Column(String(64), nullable=True)
    skin_tone_manual = Column(String(64), nullable=True)
    model_gender = Column(String(16), nullable=True, default="female")
    embedding_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    user = relationship("User", back_populates="uploaded_images")

    __table_args__ = (
        Index("ix_uploaded_images_user_created", "user_id", "created_at"),
    )


class Product(Base):
    __tablename__ = "products"

    id = Column(String(32), primary_key=True, index=True)
    name = Column(String(180), nullable=False, index=True)
    description = Column(Text, nullable=False)
    category = Column(String(64), nullable=False, index=True)
    subcategory = Column(String(64), nullable=False, index=True)
    color = Column(String(64), nullable=False, index=True)
    fabric = Column(String(80), nullable=False)
    style = Column(String(80), nullable=False, index=True)
    occasion = Column(String(120), nullable=False, index=True)
    available_sizes = Column(JSON, nullable=False, default=list)
    price = Column(Float, nullable=False, index=True)
    is_available = Column(Boolean, default=True, nullable=False, index=True)
    is_demo_data = Column(Boolean, default=True, nullable=False)
    garment_type = Column(String(32), default="upper_body", nullable=False)
    target_gender = Column(String(16), default="unisex", nullable=False, index=True)
    external_source = Column(String(32), default="local", nullable=False, index=True)
    magento_sku = Column(String(64), nullable=True, index=True)
    magento_entity_id = Column(Integer, nullable=True, index=True)
    primary_image_path = Column(String(512), nullable=False)
    embedding_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    images = relationship(
        "ProductImage", back_populates="product", cascade="all, delete-orphan"
    )
    attributes = relationship(
        "ProductAttribute", back_populates="product", cascade="all, delete-orphan"
    )


class ProductImage(Base):
    __tablename__ = "product_images"

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(
        String(32), ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    image_path = Column(String(512), nullable=False)
    is_primary = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    product = relationship("Product", back_populates="images")


class ProductAttribute(Base):
    __tablename__ = "product_attributes"

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(
        String(32), ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key = Column(String(64), nullable=False, index=True)
    value = Column(String(255), nullable=False)

    product = relationship("Product", back_populates="attributes")


class RecommendationSession(Base):
    __tablename__ = "recommendation_sessions"

    id = Column(String(64), primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    image_id = Column(
        String(64), ForeignKey("uploaded_images.id", ondelete="SET NULL"), nullable=True
    )
    occasion = Column(String(80), nullable=False)
    theme = Column(String(120), nullable=True)
    preferred_category = Column(String(64), nullable=True)
    preferred_colors = Column(JSON, nullable=False, default=list)
    preferred_style = Column(String(64), nullable=True)
    preferred_size = Column(String(16), nullable=True)
    budget_min = Column(Float, nullable=True)
    budget_max = Column(Float, nullable=True)
    skin_tone_used = Column(String(64), nullable=True)
    model_gender = Column(String(16), nullable=True)
    engine_metadata = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    user = relationship("User", back_populates="recommendation_sessions")
    recommended_products = relationship(
        "RecommendedProduct",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="RecommendedProduct.rank_position",
    )


class RecommendedProduct(Base):
    __tablename__ = "recommended_products"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(
        String(64),
        ForeignKey("recommendation_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id = Column(
        String(32), ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rank_position = Column(Integer, nullable=False)
    compatibility_score = Column(Float, nullable=False)
    score_breakdown = Column(JSON, nullable=True)
    explanation = Column(Text, nullable=False)

    session = relationship("RecommendationSession", back_populates="recommended_products")
    product = relationship("Product")


class VirtualTryOnJob(Base):
    __tablename__ = "virtual_tryon_jobs"

    id = Column(String(64), primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    image_id = Column(
        String(64), ForeignKey("uploaded_images.id", ondelete="SET NULL"), nullable=True
    )
    product_id = Column(
        String(32), ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    selected_size = Column(String(16), nullable=False)
    provider_name = Column(String(64), nullable=False)
    is_diffusion_ai = Column(Boolean, default=False, nullable=False)
    status = Column(String(32), default="queued", nullable=False, index=True)
    progress_percent = Column(Integer, default=0, nullable=False)
    status_message = Column(String(255), nullable=True)
    error_message = Column(Text, nullable=True)
    disclaimer = Column(Text, nullable=True)
    metadata_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    user = relationship("User", back_populates="tryon_jobs")
    product = relationship("Product")
    result = relationship(
        "GeneratedResult",
        back_populates="job",
        uselist=False,
        cascade="all, delete-orphan",
    )


class GeneratedResult(Base):
    __tablename__ = "generated_results"

    id = Column(String(64), primary_key=True, index=True)
    job_id = Column(
        String(64),
        ForeignKey("virtual_tryon_jobs.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    output_image_path = Column(String(512), nullable=False)
    comparison_image_path = Column(String(512), nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    inference_seconds = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    job = relationship("VirtualTryOnJob", back_populates="result")


class SavedOutfit(Base):
    __tablename__ = "saved_outfits"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id = Column(
        String(32), ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tryon_job_id = Column(
        String(64), ForeignKey("virtual_tryon_jobs.id", ondelete="SET NULL"), nullable=True
    )
    selected_size = Column(String(16), nullable=True)
    notes = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    user = relationship("User", back_populates="saved_outfits")
    product = relationship("Product")
    tryon_job = relationship("VirtualTryOnJob")
