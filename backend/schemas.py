"""Pydantic v2 request and response schemas."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


# --- Auth & User Schemas ---


class UserRegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    full_name: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Please provide a valid email address.")
        return v


class UserLoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class CustomerProfileUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=120)
    preferred_size: Optional[str] = Field(None, max_length=16)
    preferred_style: Optional[str] = Field(None, max_length=64)
    preferred_colors: Optional[List[str]] = None
    skin_tone_category: Optional[str] = Field(None, max_length=64)
    model_gender: Optional[str] = Field(None, max_length=16)
    budget_min: Optional[float] = Field(None, ge=0)
    budget_max: Optional[float] = Field(None, ge=0)


class CustomerProfileOut(BaseModel):
    preferred_size: Optional[str] = None
    preferred_style: Optional[str] = None
    preferred_colors: List[str] = []
    skin_tone_category: Optional[str] = None
    model_gender: Optional[str] = None
    budget_min: Optional[float] = None
    budget_max: Optional[float] = None
    updated_at: Optional[datetime] = None


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime
    profile: Optional[CustomerProfileOut] = None


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# --- Image Upload & Analysis Schemas ---


class ImageAnalysisUpdate(BaseModel):
    skin_tone_manual: Optional[str] = Field(None, min_length=2, max_length=64)
    model_gender: Optional[str] = Field(None, max_length=16)


class UploadedImageOut(BaseModel):
    id: str
    original_filename: str
    mime_type: str
    file_size_bytes: int
    width: Optional[int] = None
    height: Optional[int] = None
    consent_given: bool
    consent_timestamp: Optional[datetime] = None
    analysis_status: str
    analysis_json: Optional[Dict[str, Any]] = None
    skin_tone_estimated: Optional[str] = None
    skin_tone_manual: Optional[str] = None
    model_gender: Optional[str] = None
    image_url: str
    created_at: datetime


# --- Product & Catalogue Schemas ---


class ProductBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=180)
    description: str = Field(..., min_length=5)
    category: str = Field(..., min_length=2, max_length=64)
    subcategory: str = Field(..., min_length=2, max_length=64)
    color: str = Field(..., min_length=2, max_length=64)
    fabric: str = Field(..., min_length=2, max_length=80)
    style: str = Field(..., min_length=2, max_length=80)
    occasion: str = Field(..., min_length=2, max_length=120)
    available_sizes: List[str] = Field(..., min_length=1)
    price: float = Field(..., gt=0)
    is_available: bool = True
    garment_type: str = Field(default="upper_body", max_length=32)
    target_gender: str = Field(default="unisex", max_length=16)


class ProductCreate(ProductBase):
    id: Optional[str] = Field(None, max_length=32)
    is_demo_data: bool = False


class ProductUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=180)
    description: Optional[str] = Field(None, min_length=5)
    category: Optional[str] = Field(None, min_length=2, max_length=64)
    subcategory: Optional[str] = Field(None, min_length=2, max_length=64)
    color: Optional[str] = Field(None, min_length=2, max_length=64)
    fabric: Optional[str] = Field(None, min_length=2, max_length=80)
    style: Optional[str] = Field(None, min_length=2, max_length=80)
    occasion: Optional[str] = Field(None, min_length=2, max_length=120)
    available_sizes: Optional[List[str]] = None
    price: Optional[float] = Field(None, gt=0)
    is_available: Optional[bool] = None
    garment_type: Optional[str] = Field(None, max_length=32)
    target_gender: Optional[str] = Field(None, max_length=16)


class ProductOut(BaseModel):
    id: str
    name: str
    description: str
    category: str
    subcategory: str
    color: str
    fabric: str
    style: str
    occasion: str
    available_sizes: List[str]
    price: float
    is_available: bool
    is_demo_data: bool
    garment_type: str
    target_gender: str = "unisex"
    external_source: str = "local"
    magento_sku: Optional[str] = None
    image_url: str
    attributes: Dict[str, str] = {}
    created_at: datetime


class ProductListResponse(BaseModel):
    total: int
    items: List[ProductOut]


# --- Recommendation Schemas ---


class RecommendationRequest(BaseModel):
    image_id: Optional[str] = None
    occasion: str = Field(..., min_length=2, max_length=80)
    theme: Optional[str] = Field(None, max_length=120)
    preferred_category: Optional[str] = Field(None, max_length=64)
    preferred_colors: List[str] = Field(default_factory=list)
    preferred_style: Optional[str] = Field(None, max_length=64)
    preferred_size: Optional[str] = Field(None, max_length=16)
    budget_min: Optional[float] = Field(None, ge=0)
    budget_max: Optional[float] = Field(None, ge=0)
    skin_tone_override: Optional[str] = Field(None, max_length=64)
    model_gender: Optional[str] = Field(None, max_length=16)
    top_k: int = Field(default=8, ge=1, le=20)


class RecommendedProductOut(BaseModel):
    rank_position: int
    compatibility_score: float
    score_breakdown: Dict[str, float]
    explanation: str
    product: ProductOut


class RecommendationSessionOut(BaseModel):
    id: str
    image_id: Optional[str] = None
    occasion: str
    theme: Optional[str] = None
    preferred_category: Optional[str] = None
    preferred_colors: List[str] = []
    preferred_style: Optional[str] = None
    preferred_size: Optional[str] = None
    budget_min: Optional[float] = None
    budget_max: Optional[float] = None
    skin_tone_used: Optional[str] = None
    model_gender: Optional[str] = None
    engine_metadata: Optional[Dict[str, Any]] = None
    created_at: datetime
    recommendations: List[RecommendedProductOut]


# --- Virtual Try-On Schemas ---


class VirtualTryOnRequest(BaseModel):
    image_id: str = Field(..., min_length=1)
    product_id: str = Field(..., min_length=1)
    selected_size: str = Field(..., min_length=1, max_length=16)
    provider: Optional[str] = Field(None, max_length=64)
    pose: Optional[str] = Field(default="standing", max_length=32)
    scene: Optional[str] = Field(default="studio", max_length=32)
    model_gender: Optional[str] = Field(None, max_length=16)


class SizeRecommendationRequest(BaseModel):
    height_cm: float = Field(..., ge=80, le=230)
    weight_kg: float = Field(..., ge=10, le=220)
    chest_cm: float = Field(..., ge=45, le=165)
    hip_cm: float = Field(..., ge=48, le=170)
    product_id: Optional[str] = Field(None, max_length=32)
    save_to_profile: bool = False


class SizeRecommendationResponse(BaseModel):
    recommended_size: str
    ideal_standard_size: str
    alternative_size: str
    suits_garment: bool
    bmi: float
    explanation: str
    measurements: Dict[str, float]


class VirtualTryOnJobOut(BaseModel):
    id: str
    image_id: Optional[str] = None
    product_id: str
    product_name: Optional[str] = None
    product_image_url: Optional[str] = None
    selected_size: str
    provider_name: str
    is_diffusion_ai: bool
    status: str
    progress_percent: int
    status_message: Optional[str] = None
    error_message: Optional[str] = None
    disclaimer: Optional[str] = None
    metadata_json: Optional[Dict[str, Any]] = None
    result_image_url: Optional[str] = None
    comparison_image_url: Optional[str] = None
    inference_seconds: Optional[float] = None
    created_at: datetime
    completed_at: Optional[datetime] = None


# --- Saved Outfits & Dashboard Schemas ---


class SaveOutfitRequest(BaseModel):
    product_id: str = Field(..., min_length=1)
    tryon_job_id: Optional[str] = None
    selected_size: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=255)


class SavedOutfitOut(BaseModel):
    id: int
    product: ProductOut
    tryon_job_id: Optional[str] = None
    tryon_result_url: Optional[str] = None
    selected_size: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime
