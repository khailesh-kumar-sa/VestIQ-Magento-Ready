"""Customer authentication, profile, saved outfits, and session history endpoints."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from backend.core import (
    bearer_scheme,
    create_access_token,
    decode_access_token,
    get_current_user,
    get_db,
    hash_password,
    verify_password,
)
from backend.models import (
    CustomerProfile,
    Product,
    RecommendationSession,
    RevokedToken,
    Role,
    SavedOutfit,
    User,
    VirtualTryOnJob,
)
from backend.routers.catalogue import serialize_product
from backend.schemas import (
    AuthTokenResponse,
    CustomerProfileOut,
    CustomerProfileUpdate,
    RecommendationSessionOut,
    RecommendedProductOut,
    SaveOutfitRequest,
    SavedOutfitOut,
    UserLoginRequest,
    UserOut,
    UserRegisterRequest,
    VirtualTryOnJobOut,
)

auth_router = APIRouter(prefix="/api/auth", tags=["Authentication"])
users_router = APIRouter(prefix="/api/users", tags=["Customer Profile & History"])


def serialize_user(user: User) -> UserOut:
    prof = user.profile
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role.name if user.role else "customer",
        is_active=user.is_active,
        created_at=user.created_at,
        profile=CustomerProfileOut(
            preferred_size=prof.preferred_size,
            preferred_style=prof.preferred_style,
            preferred_colors=prof.preferred_colors or [],
            skin_tone_category=prof.skin_tone_category,
            model_gender=prof.model_gender,
            budget_min=prof.budget_min,
            budget_max=prof.budget_max,
            updated_at=prof.updated_at,
        )
        if prof
        else None,
    )


@auth_router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
def register_customer(payload: UserRegisterRequest, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    customer_role = db.query(Role).filter(Role.name == "customer").first()
    if not customer_role:
        customer_role = Role(name="customer", description="Standard VESTIQ customer")
        db.add(customer_role)
        db.flush()

    user = User(
        email=payload.email,
        full_name=payload.full_name.strip(),
        hashed_password=hash_password(payload.password),
        role_id=customer_role.id,
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(
        CustomerProfile(
            user_id=user.id,
            preferred_size="M",
            preferred_style="Modern Minimalist",
            preferred_colors=[],
        )
    )
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id, user.email, customer_role.name)
    return AuthTokenResponse(access_token=token, user=serialize_user(user))


@auth_router.post("/login", response_model=AuthTokenResponse)
def login(payload: UserLoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is deactivated.")

    role_name = user.role.name if user.role else "customer"
    token = create_access_token(user.id, user.email, role_name)
    return AuthTokenResponse(access_token=token, user=serialize_user(user))


@auth_router.post("/logout")
def logout(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if credentials and credentials.credentials:
        payload = decode_access_token(credentials.credentials)
        jti = payload.get("jti")
        if jti and not db.query(RevokedToken).filter(RevokedToken.jti == jti).first():
            db.add(RevokedToken(jti=jti))
            db.commit()
    return {"message": f"Logged out {current_user.email} successfully."}


@users_router.get("/profile", response_model=UserOut)
def get_profile(current_user: User = Depends(get_current_user)):
    return serialize_user(current_user)


@users_router.put("/profile", response_model=UserOut)
def update_profile(
    payload: CustomerProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.full_name is not None:
        current_user.full_name = payload.full_name.strip()

    prof = current_user.profile
    if not prof:
        prof = CustomerProfile(user_id=current_user.id)
        db.add(prof)
        db.flush()

    if payload.preferred_size is not None:
        prof.preferred_size = payload.preferred_size
    if payload.preferred_style is not None:
        prof.preferred_style = payload.preferred_style
    if payload.preferred_colors is not None:
        prof.preferred_colors = payload.preferred_colors
    if payload.skin_tone_category is not None:
        prof.skin_tone_category = payload.skin_tone_category
    if payload.model_gender is not None:
        prof.model_gender = payload.model_gender.strip().lower()
    if payload.budget_min is not None:
        prof.budget_min = payload.budget_min
    if payload.budget_max is not None:
        prof.budget_max = payload.budget_max

    db.commit()
    db.refresh(current_user)
    return serialize_user(current_user)


@users_router.get("/sessions")
def get_user_sessions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rec_sessions = (
        db.query(RecommendationSession)
        .filter(RecommendationSession.user_id == current_user.id)
        .order_by(RecommendationSession.created_at.desc())
        .all()
    )
    tryon_jobs = (
        db.query(VirtualTryOnJob)
        .filter(VirtualTryOnJob.user_id == current_user.id)
        .order_by(VirtualTryOnJob.created_at.desc())
        .all()
    )

    serialized_recs = []
    for s in rec_sessions:
        rec_items = [
            RecommendedProductOut(
                rank_position=rp.rank_position,
                compatibility_score=rp.compatibility_score,
                score_breakdown=rp.score_breakdown or {},
                explanation=rp.explanation,
                product=serialize_product(rp.product),
            )
            for rp in s.recommended_products
            if rp.product
        ]
        serialized_recs.append(
            RecommendationSessionOut(
                id=s.id,
                image_id=s.image_id,
                occasion=s.occasion,
                theme=s.theme,
                preferred_category=s.preferred_category,
                preferred_colors=s.preferred_colors or [],
                preferred_style=s.preferred_style,
                preferred_size=s.preferred_size,
                budget_min=s.budget_min,
                budget_max=s.budget_max,
                skin_tone_used=s.skin_tone_used,
                model_gender=s.model_gender,
                engine_metadata=s.engine_metadata,
                created_at=s.created_at,
                recommendations=rec_items,
            )
        )

    serialized_jobs = []
    for job in tryon_jobs:
        res = job.result
        serialized_jobs.append(
            VirtualTryOnJobOut(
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
        )

    return {"recommendation_sessions": serialized_recs, "tryon_jobs": serialized_jobs}


@users_router.get("/saved-outfits", response_model=List[SavedOutfitOut])
def get_saved_outfits(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(SavedOutfit)
        .filter(SavedOutfit.user_id == current_user.id)
        .order_by(SavedOutfit.created_at.desc())
        .all()
    )
    out: List[SavedOutfitOut] = []
    for row in rows:
        if not row.product:
            continue
        tryon_url = (
            f"/api/virtual-tryon/{row.tryon_job_id}/result"
            if row.tryon_job_id and row.tryon_job and row.tryon_job.result
            else None
        )
        out.append(
            SavedOutfitOut(
                id=row.id,
                product=serialize_product(row.product),
                tryon_job_id=row.tryon_job_id,
                tryon_result_url=tryon_url,
                selected_size=row.selected_size,
                notes=row.notes,
                created_at=row.created_at,
            )
        )
    return out


@users_router.post("/saved-outfits", response_model=SavedOutfitOut, status_code=status.HTTP_201_CREATED)
def save_outfit(
    payload: SaveOutfitRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    product = db.query(Product).filter(Product.id == payload.product_id).first()
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")

    if payload.tryon_job_id:
        job = (
            db.query(VirtualTryOnJob)
            .filter(VirtualTryOnJob.id == payload.tryon_job_id, VirtualTryOnJob.user_id == current_user.id)
            .first()
        )
        if not job:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Try-on job not found.")

    row = (
        db.query(SavedOutfit)
        .filter(
            SavedOutfit.user_id == current_user.id,
            SavedOutfit.product_id == payload.product_id,
            SavedOutfit.tryon_job_id == payload.tryon_job_id,
        )
        .first()
    )
    if not row:
        row = SavedOutfit(
            user_id=current_user.id,
            product_id=payload.product_id,
            tryon_job_id=payload.tryon_job_id,
            selected_size=payload.selected_size,
            notes=payload.notes,
        )
        db.add(row)
        db.commit()
        db.refresh(row)

    tryon_url = (
        f"/api/virtual-tryon/{row.tryon_job_id}/result"
        if row.tryon_job_id and row.tryon_job and row.tryon_job.result
        else None
    )
    return SavedOutfitOut(
        id=row.id,
        product=serialize_product(product),
        tryon_job_id=row.tryon_job_id,
        tryon_result_url=tryon_url,
        selected_size=row.selected_size,
        notes=row.notes,
        created_at=row.created_at,
    )


@users_router.delete("/saved-outfits/{saved_id}")
def remove_saved_outfit(
    saved_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = (
        db.query(SavedOutfit)
        .filter(SavedOutfit.id == saved_id, SavedOutfit.user_id == current_user.id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saved outfit not found.")
    db.delete(row)
    db.commit()
    return {"message": "Saved outfit removed."}
