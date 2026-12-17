"""Customer image analysis, AI recommendations, size fitting, and Virtual Try-On endpoints."""

from __future__ import annotations

import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from PIL import Image
from sqlalchemy.orm import Session

from backend.core import get_current_user, get_db, get_settings, validate_and_save_image
from backend.models import (
    CustomerProfile,
    GeneratedResult,
    Product,
    RecommendationSession,
    RecommendedProduct,
    UploadedImage,
    User,
    VirtualTryOnJob,
)
from backend.routers.catalogue import serialize_product
from backend.schemas import (
    ImageAnalysisUpdate,
    RecommendationRequest,
    RecommendationSessionOut,
    RecommendedProductOut,
    SizeRecommendationRequest,
    SizeRecommendationResponse,
    UploadedImageOut,
    VirtualTryOnJobOut,
    VirtualTryOnRequest,
)
from backend.services.recommender import recommend_products, recommend_size
from backend.services.vision import (
    SKIN_TONE_CATEGORIES,
    analyze_customer_image,
    validate_structured_garment_image,
)
from backend.services.vton import TryOnInput, get_vton_capabilities, get_vton_provider

settings = get_settings()

images_router = APIRouter(prefix="/api/images", tags=["Customer Images & Analysis"])
recommendations_router = APIRouter(prefix="/api/recommendations", tags=["AI Recommendations"])
tryon_router = APIRouter(prefix="/api/virtual-tryon", tags=["Virtual Try-On"])


# --- Serializers ---


def serialize_image(img: UploadedImage) -> UploadedImageOut:
    return UploadedImageOut(
        id=img.id,
        original_filename=img.original_filename,
        mime_type=img.mime_type,
        file_size_bytes=img.file_size_bytes,
        width=img.width,
        height=img.height,
        consent_given=img.consent_given,
        consent_timestamp=img.consent_timestamp,
        analysis_status=img.analysis_status,
        analysis_json=img.analysis_json,
        skin_tone_estimated=img.skin_tone_estimated,
        skin_tone_manual=img.skin_tone_manual,
        model_gender=img.model_gender,
        image_url=f"/api/images/{img.id}",
        created_at=img.created_at,
    )


def _serialize_session(session: RecommendationSession) -> RecommendationSessionOut:
    recs = [
        RecommendedProductOut(
            rank_position=rp.rank_position,
            compatibility_score=rp.compatibility_score,
            score_breakdown=rp.score_breakdown or {},
            explanation=rp.explanation,
            product=serialize_product(rp.product),
        )
        for rp in session.recommended_products
        if rp.product
    ]
    return RecommendationSessionOut(
        id=session.id,
        image_id=session.image_id,
        occasion=session.occasion,
        theme=session.theme,
        preferred_category=session.preferred_category,
        preferred_colors=session.preferred_colors or [],
        preferred_style=session.preferred_style,
        preferred_size=session.preferred_size,
        budget_min=session.budget_min,
        budget_max=session.budget_max,
        skin_tone_used=session.skin_tone_used,
        model_gender=session.model_gender,
        engine_metadata=session.engine_metadata,
        created_at=session.created_at,
        recommendations=recs,
    )


def serialize_tryon_job(job: VirtualTryOnJob) -> VirtualTryOnJobOut:
    res = job.result
    return VirtualTryOnJobOut(
        id=job.id,
        image_id=job.image_id,
        product_id=job.product_id,
        product_name=job.product.name if job.product else None,
        product_image_url=f"/api/products/{job.product_id}/image" if job.product else None,
        selected_size=job.selected_size,
        provider_name=job.provider_name,
        is_diffusion_ai=job.is_diffusion_ai,
        status=job.status,
        progress_percent=job.progress_percent,
        status_message=job.status_message,
        error_message=job.error_message,
        disclaimer=job.disclaimer,
        metadata_json=job.metadata_json,
        result_image_url=f"/api/virtual-tryon/{job.id}/result" if res else None,
        comparison_image_url=f"/api/virtual-tryon/{job.id}/result?view=comparison" if res else None,
        inference_seconds=res.inference_seconds if res else None,
        created_at=job.created_at,
        completed_at=job.completed_at,
    )


# --- Customer Images & Visual Analysis ---


@images_router.get("", response_model=List[UploadedImageOut])
def list_my_images(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    imgs = (
        db.query(UploadedImage)
        .filter(UploadedImage.user_id == current_user.id)
        .order_by(UploadedImage.created_at.desc())
        .all()
    )
    return [serialize_image(i) for i in imgs]


@images_router.post("/upload", response_model=UploadedImageOut, status_code=status.HTTP_201_CREATED)
def upload_customer_image(
    file: UploadFile = File(...),
    consent_given: bool = Form(...),
    model_gender: str = Form("female"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not consent_given:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit customer consent is required before uploading and processing a photograph.",
        )

    image_id = f"img_{uuid.uuid4().hex[:16]}"
    user_dir = settings.upload_path / f"user_{current_user.id}"
    saved_path, mime_type, size_bytes, width, height = validate_and_save_image(file, user_dir, image_id)

    try:
        analysis = analyze_customer_image(saved_path)
        analysis_status = "completed"
        skin_tone_est = analysis.get("skin_tone_category")
    except Exception as exc:
        analysis = {"error": str(exc), "tryon_readiness": "Manual attributes recommended"}
        analysis_status = "partial"
        skin_tone_est = None

    norm_gender = model_gender.strip().lower()
    if norm_gender not in ("male", "female", "kids"):
        norm_gender = "female"

    rec = UploadedImage(
        id=image_id,
        user_id=current_user.id,
        original_filename=Path(file.filename or "upload.png").name,
        stored_path=str(saved_path),
        mime_type=mime_type,
        file_size_bytes=size_bytes,
        width=width,
        height=height,
        consent_given=True,
        consent_timestamp=datetime.now(timezone.utc),
        analysis_status=analysis_status,
        analysis_json=analysis,
        skin_tone_estimated=skin_tone_est,
        model_gender=norm_gender,
    )
    db.add(rec)
    if current_user.profile:
        current_user.profile.model_gender = norm_gender
        if skin_tone_est and not current_user.profile.skin_tone_category:
            current_user.profile.skin_tone_category = skin_tone_est

    db.commit()
    db.refresh(rec)
    return serialize_image(rec)


@images_router.post("/demo-portrait", response_model=UploadedImageOut, status_code=status.HTTP_201_CREATED)
def load_demo_portrait(
    variant: str = Form("medium"),
    consent_given: bool = Form(...),
    model_gender: str = Form("female"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not consent_given:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit consent is required before processing a portrait.",
        )
    variant_map = {
        "medium": ("demo_customer_medium.png", (196, 152, 122), (34, 28, 26), (235, 232, 226), (42, 48, 60), "MEDIUM TONE"),
        "light": ("demo_customer_light.png", (232, 198, 178), (92, 64, 44), (48, 52, 58), (32, 36, 44), "LIGHT TONE"),
        "rich": ("demo_customer_rich.png", (128, 86, 62), (24, 20, 20), (240, 238, 232), (38, 44, 54), "RICH TONE"),
    }
    fname, skin_rgb, hair_rgb, top_rgb, bot_rgb, lbl = variant_map.get(variant.lower(), variant_map["medium"])
    src_path = settings.sample_data_path / "customers" / fname
    if not src_path.exists():
        from backend.services.assets import generate_customer_demo_portrait

        generate_customer_demo_portrait(src_path, skin_rgb, hair_rgb, top_rgb, bot_rgb, lbl)

    image_id = f"img_{uuid.uuid4().hex[:16]}"
    user_dir = settings.upload_path / f"user_{current_user.id}"
    user_dir.mkdir(parents=True, exist_ok=True)
    dst_path = user_dir / f"{image_id}.png"
    shutil.copy2(src_path, dst_path)

    with Image.open(dst_path) as im:
        width, height = im.size

    norm_gender = model_gender.strip().lower()
    if norm_gender not in ("male", "female", "kids"):
        norm_gender = "female"

    analysis = analyze_customer_image(dst_path)
    rec = UploadedImage(
        id=image_id,
        user_id=current_user.id,
        original_filename=fname,
        stored_path=str(dst_path),
        mime_type="image/png",
        file_size_bytes=dst_path.stat().st_size,
        width=width,
        height=height,
        consent_given=True,
        consent_timestamp=datetime.now(timezone.utc),
        analysis_status="completed",
        analysis_json=analysis,
        skin_tone_estimated=analysis.get("skin_tone_category"),
        model_gender=norm_gender,
    )
    db.add(rec)
    if current_user.profile:
        current_user.profile.model_gender = norm_gender
    db.commit()
    db.refresh(rec)
    return serialize_image(rec)


@images_router.get("/{image_id}/metadata", response_model=UploadedImageOut)
def get_image_metadata(
    image_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rec = db.query(UploadedImage).filter(UploadedImage.id == image_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Image not found.")
    is_admin = current_user.role and current_user.role.name == "admin"
    if rec.user_id != current_user.id and not is_admin:
        raise HTTPException(status_code=403, detail="Not authorized to access this private image.")
    return serialize_image(rec)


@images_router.get("/{image_id}")
def get_private_image(
    image_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rec = db.query(UploadedImage).filter(UploadedImage.id == image_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Image not found.")
    is_admin = current_user.role and current_user.role.name == "admin"
    if rec.user_id != current_user.id and not is_admin:
        raise HTTPException(status_code=403, detail="Not authorized to view this private image.")
    p = Path(rec.stored_path)
    if not p.exists():
        raise HTTPException(status_code=404, detail="Image file missing on disk.")
    return FileResponse(path=str(p), media_type=rec.mime_type)


@images_router.put("/{image_id}/analysis", response_model=UploadedImageOut)
def update_manual_skin_tone(
    image_id: str,
    payload: ImageAnalysisUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rec = db.query(UploadedImage).filter(UploadedImage.id == image_id).first()
    if not rec or rec.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Image not found.")

    if payload.skin_tone_manual is not None:
        if payload.skin_tone_manual not in SKIN_TONE_CATEGORIES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid skin tone category. Choose one of: {', '.join(SKIN_TONE_CATEGORIES)}.",
            )
        rec.skin_tone_manual = payload.skin_tone_manual
        if current_user.profile:
            current_user.profile.skin_tone_category = payload.skin_tone_manual

    if payload.model_gender is not None:
        mg = payload.model_gender.strip().lower()
        if mg not in ("male", "female", "kids"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="model_gender must be 'male', 'female', or 'kids'.",
            )
        rec.model_gender = mg
        if current_user.profile:
            current_user.profile.model_gender = mg

    db.commit()
    db.refresh(rec)
    return serialize_image(rec)


@images_router.delete("/{image_id}")
def delete_customer_image(
    image_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rec = db.query(UploadedImage).filter(UploadedImage.id == image_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Image not found.")
    is_admin = current_user.role and current_user.role.name == "admin"
    if rec.user_id != current_user.id and not is_admin:
        raise HTTPException(status_code=403, detail="Not authorized to delete this image.")
    Path(rec.stored_path).unlink(missing_ok=True)
    db.delete(rec)
    db.commit()
    return {"message": f"Image {image_id} deleted permanently."}


# --- AI Fashion Recommendations ---


@recommendations_router.post("", response_model=RecommendationSessionOut, status_code=status.HTTP_201_CREATED)
def create_recommendations(
    payload: RecommendationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    customer_img = None
    skin_tone = payload.skin_tone_override

    if payload.image_id:
        customer_img = (
            db.query(UploadedImage)
            .filter(UploadedImage.id == payload.image_id, UploadedImage.user_id == current_user.id)
            .first()
        )
        if not customer_img:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referenced customer photograph not found.")
        if not customer_img.consent_given:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Customer consent is required before processing uploaded images.",
            )
        if not skin_tone:
            skin_tone = customer_img.skin_tone_manual or customer_img.skin_tone_estimated

    if not skin_tone and current_user.profile:
        skin_tone = current_user.profile.skin_tone_category

    model_gender = (
        (payload.model_gender or "").strip().lower()
        or (customer_img.model_gender if customer_img else "")
        or (current_user.profile.model_gender if current_user.profile else "")
        or "female"
    )

    ranked, engine_meta = recommend_products(
        db,
        occasion=payload.occasion,
        theme=payload.theme,
        preferred_category=payload.preferred_category,
        preferred_colors=payload.preferred_colors,
        preferred_style=payload.preferred_style,
        preferred_size=payload.preferred_size,
        budget_min=payload.budget_min,
        budget_max=payload.budget_max,
        skin_tone=skin_tone,
        model_gender=model_gender,
        customer_image=customer_img,
        top_k=payload.top_k,
    )

    session_id = f"rec_{uuid.uuid4().hex[:14]}"
    session_row = RecommendationSession(
        id=session_id,
        user_id=current_user.id,
        image_id=customer_img.id if customer_img else None,
        occasion=payload.occasion,
        theme=payload.theme,
        preferred_category=payload.preferred_category,
        preferred_colors=payload.preferred_colors,
        preferred_style=payload.preferred_style,
        preferred_size=payload.preferred_size,
        budget_min=payload.budget_min,
        budget_max=payload.budget_max,
        skin_tone_used=skin_tone,
        model_gender=model_gender,
        engine_metadata=engine_meta,
    )
    db.add(session_row)
    db.flush()

    for item in ranked:
        db.add(
            RecommendedProduct(
                session_id=session_id,
                product_id=item["product"].id,
                rank_position=item["rank_position"],
                compatibility_score=item["compatibility_score"],
                score_breakdown=item["score_breakdown"],
                explanation=item["explanation"],
            )
        )

    db.commit()
    db.refresh(session_row)
    return _serialize_session(session_row)


@recommendations_router.get("/{session_id}", response_model=RecommendationSessionOut)
def get_recommendation_session(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    session_row = db.query(RecommendationSession).filter(RecommendationSession.id == session_id).first()
    if not session_row:
        raise HTTPException(status_code=404, detail="Recommendation session not found.")
    is_admin = current_user.role and current_user.role.name == "admin"
    if session_row.user_id != current_user.id and not is_admin:
        raise HTTPException(status_code=403, detail="Not authorized to view this session.")
    return _serialize_session(session_row)


# --- Virtual Try-On & Size Fitting ---


@tryon_router.get("/capabilities")
def vton_capabilities():
    return get_vton_capabilities()


@tryon_router.post("/size-recommendation", response_model=SizeRecommendationResponse)
def compute_size_recommendation(
    payload: SizeRecommendationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    available_sizes = None
    garment_type = None
    if payload.product_id:
        prod = db.query(Product).filter(Product.id == payload.product_id).first()
        if not prod:
            raise HTTPException(status_code=404, detail="Product not found.")
        available_sizes = prod.available_sizes or []
        garment_type = prod.garment_type

    result = recommend_size(
        height_cm=payload.height_cm,
        weight_kg=payload.weight_kg,
        chest_cm=payload.chest_cm,
        hip_cm=payload.hip_cm,
        available_sizes=available_sizes,
        garment_type=garment_type,
    )

    if payload.save_to_profile:
        prof = current_user.profile
        if not prof:
            prof = CustomerProfile(user_id=current_user.id)
            db.add(prof)
        prof.preferred_size = result["recommended_size"]
        db.commit()

    return SizeRecommendationResponse(**result)


def _validate_gender_outfit_match(
    eff_gender: str,
    target_gender: str,
    product_name: str,
    category: str,
) -> None:
    tg = (target_gender or "unisex").strip().lower()
    is_kids_item = tg == "kids" or "kids" in (category or "").lower()

    if is_kids_item and eff_gender != "kids":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Kids Wear Only — '{product_name}' ({category}) is exclusive to Kids models. "
                f"Adult models ({eff_gender}) cannot try on Kids wear."
            ),
        )
    if eff_gender == "kids" and not is_kids_item:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Kids Wear Only — Kids models can only try on Kids wear items, not adult garments ('{product_name}').",
        )
    if eff_gender == "male" and tg == "female":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Gender:Outfit Not matched — '{product_name}' ({category}) is exclusive to female models "
                "and cannot be worn by a male model."
            ),
        )
    if eff_gender == "female" and tg == "male":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Gender:Outfit Not matched — '{product_name}' ({category}) is exclusive to male models "
                "(e.g., Veshti/Dhoti, Sherwani) and cannot be worn by a female model."
            ),
        )


def _execute_tryon_job(
    db: Session,
    current_user: User,
    customer_img: UploadedImage,
    product: Product,
    selected_size: str,
    provider_name: Optional[str],
    pose: Optional[str],
    scene: Optional[str],
) -> VirtualTryOnJobOut:
    try:
        provider = get_vton_provider(provider_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    job_id = f"vton_{uuid.uuid4().hex[:14]}"
    job = VirtualTryOnJob(
        id=job_id,
        user_id=current_user.id,
        image_id=customer_img.id,
        product_id=product.id,
        selected_size=selected_size,
        provider_name=provider.provider_name,
        is_diffusion_ai=provider.is_diffusion_ai,
        status="processing",
        progress_percent=10,
        status_message=f"Initialized {provider.provider_name} pipeline...",
    )
    db.add(job)
    db.commit()

    def _on_progress(pct: int, msg: str) -> None:
        job.progress_percent = pct
        job.status_message = msg
        db.commit()

    try:
        user_gen_dir = settings.generated_path / f"user_{current_user.id}"
        result = provider.generate(
            TryOnInput(
                job_id=job_id,
                person_image_path=Path(customer_img.stored_path),
                garment_image_path=Path(product.primary_image_path),
                garment_category=product.category,
                garment_type=product.garment_type,
                product_name=product.name,
                selected_size=selected_size,
                output_dir=user_gen_dir,
                pose=(pose or "standing"),
                scene=(scene or "studio"),
                progress_callback=_on_progress,
            )
        )
        db.add(
            GeneratedResult(
                id=f"res_{uuid.uuid4().hex[:14]}",
                job_id=job_id,
                output_image_path=str(result.output_image_path),
                comparison_image_path=str(result.comparison_image_path),
                width=result.width,
                height=result.height,
                inference_seconds=result.inference_seconds,
            )
        )
        job.status = "completed"
        job.progress_percent = 100
        job.status_message = "Virtual try-on completed."
        job.disclaimer = result.disclaimer
        job.metadata_json = result.metadata
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(job)
    except Exception as exc:
        job.status = "failed"
        job.error_message = str(exc)
        job.status_message = "Virtual try-on inference failed."
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Virtual try-on failed: {exc}",
        ) from exc

    return serialize_tryon_job(job)


@tryon_router.post("", response_model=VirtualTryOnJobOut, status_code=status.HTTP_201_CREATED)
def create_virtual_tryon_job(
    payload: VirtualTryOnRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    customer_img = (
        db.query(UploadedImage)
        .filter(UploadedImage.id == payload.image_id, UploadedImage.user_id == current_user.id)
        .first()
    )
    if not customer_img:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer photograph not found.")
    if not customer_img.consent_given:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit consent is required before running virtual try-on.",
        )

    product = db.query(Product).filter(Product.id == payload.product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Catalogue product not found.")
    if not product.is_available:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Selected product is currently out of stock.")

    eff_gender = (
        (payload.model_gender or "").strip().lower()
        or (customer_img.model_gender or "").strip().lower()
        or (current_user.profile.model_gender if current_user.profile else "")
        or "female"
    )
    _validate_gender_outfit_match(eff_gender, product.target_gender or "unisex", product.name, product.category)

    try:
        validate_structured_garment_image(
            Path(product.primary_image_path), item_kind=product.garment_type, item_name=product.name
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    avail_sizes = product.available_sizes or []
    if payload.selected_size not in avail_sizes and "Free Size" not in avail_sizes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Size '{payload.selected_size}' is unavailable. Choose from: {', '.join(avail_sizes)}.",
        )

    return _execute_tryon_job(
        db=db,
        current_user=current_user,
        customer_img=customer_img,
        product=product,
        selected_size=payload.selected_size,
        provider_name=payload.provider,
        pose=payload.pose,
        scene=payload.scene,
    )


@tryon_router.post("/custom-item", response_model=VirtualTryOnJobOut, status_code=status.HTTP_201_CREATED)
def create_custom_item_tryon_job(
    file: UploadFile = File(...),
    image_id: str = Form(...),
    item_kind: str = Form("upper_body"),
    item_name: str = Form("Custom Garment / Accessory"),
    selected_size: str = Form("M"),
    model_gender: Optional[str] = Form(None),
    provider: Optional[str] = Form(None),
    pose: Optional[str] = Form("standing"),
    scene: Optional[str] = Form("studio"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    customer_img = (
        db.query(UploadedImage)
        .filter(UploadedImage.id == image_id, UploadedImage.user_id == current_user.id)
        .first()
    )
    if not customer_img:
        raise HTTPException(status_code=404, detail="Customer photograph not found.")
    if not customer_img.consent_given:
        raise HTTPException(status_code=400, detail="Explicit consent is required.")

    kind_norm = item_kind.strip().lower()
    if kind_norm.startswith("folded"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Folded clothes are not supported. Please provide images of full, structured, and visible clothes.",
        )

    allowed_kinds = {
        "upper_body": ("Shirts / Tops / T-shirts", "unisex"),
        "lower_body": ("Trousers / Pants / Jeans", "unisex"),
        "veshti_dhoti": ("Veshti / Dhoti", "male"),
        "full_body": ("Saree / Dress / Kurti", "female"),
        "kids_wear": ("Kids wear", "kids"),
        "cap": ("Caps", "unisex"),
        "handbag": ("Handbags", "female"),
        "coolers": ("Coolers / Sunglasses", "unisex"),
    }
    if kind_norm not in allowed_kinds:
        raise HTTPException(status_code=400, detail=f"Invalid item_kind. Choose from: {', '.join(sorted(allowed_kinds))}.")

    cat_label, target_gender = allowed_kinds[kind_norm]
    eff_gender = (
        (model_gender or "").strip().lower()
        or (customer_img.model_gender or "").strip().lower()
        or (current_user.profile.model_gender if current_user.profile else "")
        or "female"
    )
    _validate_gender_outfit_match(eff_gender, target_gender, item_name.strip() or cat_label, cat_label)

    custom_pid = f"CUST-{uuid.uuid4().hex[:8].upper()}"
    item_dir = settings.upload_path / f"user_{current_user.id}" / "custom_items"
    saved_path, _, _, _, _ = validate_and_save_image(file, item_dir, custom_pid)

    try:
        validate_structured_garment_image(
            saved_path, item_kind=kind_norm, item_name=item_name, original_filename=file.filename or ""
        )
    except ValueError as exc:
        saved_path.unlink(missing_ok=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    stored_garment_type = (
        "lower_body"
        if kind_norm == "veshti_dhoti"
        else ("full_body" if kind_norm == "kids_wear" else kind_norm)
    )
    custom_prod = Product(
        id=custom_pid,
        name=item_name.strip() or f"Custom {cat_label}",
        description="Customer-uploaded garment or accessory for Virtual Try-On.",
        category=cat_label,
        subcategory=kind_norm,
        color="Custom",
        fabric="Custom Upload",
        style="Custom",
        occasion="Custom",
        available_sizes=["XS", "S", "M", "L", "XL", "XXL", "Free Size"],
        price=0.0,
        is_available=False,
        is_demo_data=False,
        garment_type=stored_garment_type,
        target_gender=target_gender,
        primary_image_path=str(saved_path),
    )
    db.add(custom_prod)
    db.commit()
    db.refresh(custom_prod)

    return _execute_tryon_job(
        db=db,
        current_user=current_user,
        customer_img=customer_img,
        product=custom_prod,
        selected_size=selected_size,
        provider_name=provider,
        pose=pose,
        scene=scene,
    )


@tryon_router.get("/{job_id}", response_model=VirtualTryOnJobOut)
def get_tryon_job_status(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    job = db.query(VirtualTryOnJob).filter(VirtualTryOnJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Virtual try-on job not found.")
    is_admin = current_user.role and current_user.role.name == "admin"
    if job.user_id != current_user.id and not is_admin:
        raise HTTPException(status_code=403, detail="Not authorized to access this try-on job.")
    return serialize_tryon_job(job)


@tryon_router.get("/{job_id}/result")
def get_tryon_result_image(
    job_id: str,
    view: str = Query("result", description="'result' or 'comparison'"),
    download: bool = Query(False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    job = db.query(VirtualTryOnJob).filter(VirtualTryOnJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Virtual try-on job not found.")
    is_admin = current_user.role and current_user.role.name == "admin"
    if job.user_id != current_user.id and not is_admin:
        raise HTTPException(status_code=403, detail="Not authorized to view this try-on result.")
    if not job.result:
        raise HTTPException(status_code=404, detail="Result image not generated yet.")

    path_str = (
        job.result.comparison_image_path
        if view == "comparison" and job.result.comparison_image_path
        else job.result.output_image_path
    )
    img_path = Path(path_str)
    if not img_path.exists():
        raise HTTPException(status_code=404, detail="Result image file missing on disk.")

    headers = {"Content-Disposition": f'attachment; filename="vestiq_{job.id}_{view}.png"'} if download else {}
    return FileResponse(path=str(img_path), media_type="image/png", headers=headers)


@tryon_router.post("/{job_id}/use-as-portrait", response_model=UploadedImageOut, status_code=status.HTTP_201_CREATED)
def promote_tryon_result_for_outfit_change(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    job = db.query(VirtualTryOnJob).filter(VirtualTryOnJob.id == job_id).first()
    if not job or job.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Virtual try-on job not found.")
    if not job.result or not Path(job.result.output_image_path).exists():
        raise HTTPException(status_code=404, detail="Generated result image missing.")

    new_img_id = f"img_{uuid.uuid4().hex[:16]}"
    user_dir = settings.upload_path / f"user_{current_user.id}"
    user_dir.mkdir(parents=True, exist_ok=True)
    dst_path = user_dir / f"{new_img_id}.png"
    shutil.copy2(job.result.output_image_path, dst_path)

    with Image.open(dst_path) as im:
        width, height = im.size

    analysis = analyze_customer_image(dst_path)
    rec = UploadedImage(
        id=new_img_id,
        user_id=current_user.id,
        original_filename=f"outfit_base_{job.product_id}.png",
        stored_path=str(dst_path),
        mime_type="image/png",
        file_size_bytes=dst_path.stat().st_size,
        width=width,
        height=height,
        consent_given=True,
        consent_timestamp=datetime.now(timezone.utc),
        analysis_status="completed",
        analysis_json=analysis,
        skin_tone_estimated=analysis.get("skin_tone_category"),
        model_gender=job.user.profile.model_gender if job.user and job.user.profile else "female",
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return serialize_image(rec)
