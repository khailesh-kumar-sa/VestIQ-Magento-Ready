"""Public fashion catalogue and Admin RBAC catalogue management endpoints."""

from __future__ import annotations

import csv
import io
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as StarletteUploadFile

from backend.core import get_db, get_settings, require_admin, validate_and_save_image
from backend.models import (
    Product,
    ProductAttribute,
    ProductImage,
    RecommendationSession,
    User,
    VirtualTryOnJob,
)
from backend.schemas import ProductCreate, ProductListResponse, ProductOut, ProductUpdate
from backend.services.assets import generate_product_image
from backend.services.vision import validate_structured_garment_image
from backend.services.vton import get_vton_capabilities

settings = get_settings()
products_router = APIRouter(prefix="/api/products", tags=["Fashion Catalogue"])
admin_router = APIRouter(prefix="/api/admin", tags=["Admin Dashboard"])


def serialize_product(p: Product) -> ProductOut:
    attrs = {a.key: a.value for a in (p.attributes or [])}
    return ProductOut(
        id=p.id,
        name=p.name,
        description=p.description,
        category=p.category,
        subcategory=p.subcategory,
        color=p.color,
        fabric=p.fabric,
        style=p.style,
        occasion=p.occasion,
        available_sizes=p.available_sizes or [],
        price=p.price,
        is_available=p.is_available,
        is_demo_data=p.is_demo_data,
        garment_type=p.garment_type,
        target_gender=p.target_gender or "unisex",
        external_source=p.external_source or "local",
        magento_sku=p.magento_sku,
        image_url=f"/api/products/{p.id}/image",
        attributes=attrs,
        created_at=p.created_at,
    )


# --- Public Catalogue ---


@products_router.get("", response_model=ProductListResponse)
def list_products(
    q: Optional[str] = Query(None, description="Keyword search across name, description, fabric, color"),
    category: Optional[str] = Query(None),
    occasion: Optional[str] = Query(None),
    color: Optional[str] = Query(None),
    size: Optional[str] = Query(None),
    available_only: bool = Query(False),
    model_gender: Optional[str] = Query(
        None,
        description="'male' shows male/unisex; 'female' shows female/unisex; 'kids' shows kids wear exclusively",
    ),
    min_price: Optional[float] = Query(None, ge=0),
    max_price: Optional[float] = Query(None, ge=0),
    db: Session = Depends(get_db),
):
    query = db.query(Product).filter(~Product.id.startswith("CUST-"))

    if available_only:
        query = query.filter(Product.is_available.is_(True))
    norm_g = (model_gender or "").strip().lower()
    if norm_g == "male":
        query = query.filter(Product.target_gender.in_(["male", "unisex"]), ~Product.category.ilike("%kids%"))
    elif norm_g == "female":
        query = query.filter(Product.target_gender.in_(["female", "unisex"]), ~Product.category.ilike("%kids%"))
    elif norm_g == "kids":
        query = query.filter((Product.target_gender == "kids") | (Product.category.ilike("%kids%")))

    if category and category.lower() not in ("all", "any", ""):
        query = query.filter(Product.category.ilike(f"%{category}%"))
    if occasion and occasion.lower() not in ("all", "any", ""):
        query = query.filter(Product.occasion.ilike(f"%{occasion}%"))
    if color and color.lower() not in ("all", "any", ""):
        query = query.filter(Product.color.ilike(f"%{color}%"))
    if min_price is not None:
        query = query.filter(Product.price >= min_price)
    if max_price is not None:
        query = query.filter(Product.price <= max_price)
    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Product.id.ilike(term),
                Product.name.ilike(term),
                Product.description.ilike(term),
                Product.category.ilike(term),
                Product.subcategory.ilike(term),
                Product.color.ilike(term),
                Product.fabric.ilike(term),
                Product.style.ilike(term),
                Product.occasion.ilike(term),
            )
        )

    rows = query.order_by(Product.created_at.desc(), Product.id.asc()).all()
    if size and size.lower() not in ("all", "any", ""):
        sz_low = size.strip().lower()
        rows = [
            r
            for r in rows
            if any(s.lower() == sz_low or s.lower() == "free size" for s in (r.available_sizes or []))
        ]

    return ProductListResponse(total=len(rows), items=[serialize_product(p) for p in rows])


@products_router.get("/{product_id}", response_model=ProductOut)
def get_product(product_id: str, db: Session = Depends(get_db)):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")
    return serialize_product(product)


@products_router.get("/{product_id}/image")
def get_product_image(product_id: str, db: Session = Depends(get_db)):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")
    p = Path(product.primary_image_path)
    if not p.exists():
        raise HTTPException(status_code=404, detail="Product image missing on disk.")
    ext = p.suffix.lower()
    media = "image/jpeg" if ext in (".jpg", ".jpeg") else ("image/webp" if ext == ".webp" else "image/png")
    return FileResponse(path=str(p), media_type=media)


# --- Admin RBAC Management ---


@admin_router.get("/overview")
def admin_overview(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    total_users = db.query(User).count()
    total_products = db.query(Product).filter(~Product.id.startswith("CUST-")).count()
    available_products = (
        db.query(Product).filter(~Product.id.startswith("CUST-"), Product.is_available.is_(True)).count()
    )
    demo_products = (
        db.query(Product).filter(~Product.id.startswith("CUST-"), Product.is_demo_data.is_(True)).count()
    )
    cats: dict[str, int] = {}
    for p in db.query(Product).filter(~Product.id.startswith("CUST-")).all():
        cats[p.category] = cats.get(p.category, 0) + 1

    return {
        "metrics": {
            "total_users": total_users,
            "total_products": total_products,
            "available_products": available_products,
            "unavailable_products": total_products - available_products,
            "demo_products": demo_products,
            "total_recommendation_sessions": db.query(RecommendationSession).count(),
            "total_tryon_jobs": db.query(VirtualTryOnJob).count(),
            "completed_tryon_jobs": db.query(VirtualTryOnJob).filter(VirtualTryOnJob.status == "completed").count(),
        },
        "category_counts": cats,
        "vton_capabilities": get_vton_capabilities(),
    }


@admin_router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
async def create_product(
    request: Request,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Create a catalogue product from JSON or multipart/form-data (with optional image upload in one step)."""
    content_type = (request.headers.get("content-type") or "").lower()
    uploaded_file: UploadFile | None = None

    if "multipart/form-data" in content_type:
        form = await request.form()
        raw_sizes = str(form.get("available_sizes") or "M")
        sep = "|" if "|" in raw_sizes else ","
        sizes_list = [s.strip() for s in raw_sizes.split(sep) if s.strip()] or ["M"]
        payload = ProductCreate(
            id=str(form.get("id")).strip() if form.get("id") else None,
            name=str(form.get("name") or ""),
            description=str(form.get("description") or ""),
            category=str(form.get("category") or ""),
            subcategory=str(form.get("subcategory") or form.get("category") or ""),
            color=str(form.get("color") or ""),
            fabric=str(form.get("fabric") or ""),
            style=str(form.get("style") or "Modern Minimalist"),
            occasion=str(form.get("occasion") or "Casual"),
            available_sizes=sizes_list,
            price=float(form.get("price") or 0),
            is_available=str(form.get("is_available", "true")).strip().lower() in ("true", "1", "yes", "on"),
            garment_type=str(form.get("garment_type") or "upper_body"),
            target_gender=str(form.get("target_gender") or "unisex"),
            is_demo_data=str(form.get("is_demo_data", "false")).strip().lower() in ("true", "1", "yes"),
        )
        maybe_file = form.get("file")
        if isinstance(maybe_file, (UploadFile, StarletteUploadFile)) and maybe_file.filename:
            uploaded_file = maybe_file
    else:
        body = await request.json()
        payload = ProductCreate(**body)

    pid = (payload.id or f"VQ-CUST-{uuid.uuid4().hex[:6].upper()}").strip()
    if db.query(Product).filter(Product.id == pid).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Product ID '{pid}' already exists.")

    img_dir = settings.sample_data_path / "products"
    if uploaded_file is not None:
        img_path, _, _, _, _ = validate_and_save_image(uploaded_file, img_dir, f"{pid}_{uuid.uuid4().hex[:6]}")
        try:
            validate_structured_garment_image(
                img_path,
                item_kind=payload.garment_type,
                item_name=payload.name,
                original_filename=uploaded_file.filename or "",
            )
        except ValueError as exc:
            img_path.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        img_path = img_dir / f"{pid}.png"
        generate_product_image(
            out_path=img_path,
            product_id=pid,
            name=payload.name,
            category=payload.category,
            subcategory=payload.subcategory,
            color_name=payload.color,
            fabric=payload.fabric,
            seed=abs(hash(pid)) % 10000,
        )

    eff_target_gender = (payload.target_gender or "unisex").strip().lower()
    if "kids" in payload.category.lower() or eff_target_gender == "kids":
        eff_target_gender = "kids"

    product = Product(
        id=pid,
        name=payload.name.strip(),
        description=payload.description.strip(),
        category=payload.category.strip(),
        subcategory=payload.subcategory.strip(),
        color=payload.color.strip(),
        fabric=payload.fabric.strip(),
        style=payload.style.strip(),
        occasion=payload.occasion.strip(),
        available_sizes=payload.available_sizes,
        price=payload.price,
        is_available=payload.is_available,
        is_demo_data=payload.is_demo_data,
        garment_type=payload.garment_type,
        target_gender=eff_target_gender,
        primary_image_path=str(img_path),
    )
    db.add(product)
    db.flush()
    db.add(ProductImage(product_id=pid, image_path=str(img_path), is_primary=True))
    db.add(
        ProductAttribute(
            product_id=pid,
            key="data_origin",
            value="DEMO DATA" if payload.is_demo_data else "ADMIN CREATED",
        )
    )
    db.commit()
    db.refresh(product)
    return serialize_product(product)


@admin_router.put("/products/{product_id}", response_model=ProductOut)
def update_product(
    product_id: str,
    payload: ProductUpdate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")

    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(product, field, value)
    if "kids" in (product.category or "").lower():
        product.target_gender = "kids"
    if any(k in update_data for k in ("color", "category", "subcategory", "fabric")):
        product.embedding_json = None

    db.commit()
    db.refresh(product)
    return serialize_product(product)


@admin_router.delete("/products/{product_id}")
def delete_product(
    product_id: str,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")
    db.delete(product)
    db.commit()
    return {"message": f"Product '{product_id}' deleted."}


@admin_router.post("/products/{product_id}/image", response_model=ProductOut)
def upload_product_image(
    product_id: str,
    file: UploadFile = File(...),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")

    prod_dir = settings.sample_data_path / "products"
    saved_path, _, _, _, _ = validate_and_save_image(file, prod_dir, f"{product_id}_{uuid.uuid4().hex[:6]}")
    try:
        validate_structured_garment_image(
            saved_path,
            item_kind=product.garment_type,
            item_name=product.name,
            original_filename=file.filename or "",
        )
    except ValueError as exc:
        saved_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    product.primary_image_path = str(saved_path)
    product.embedding_json = None
    db.add(ProductImage(product_id=product_id, image_path=str(saved_path), is_primary=True))
    db.commit()
    db.refresh(product)
    return serialize_product(product)


@admin_router.post("/products/import")
def import_products_csv(
    file: UploadFile = File(...),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Please upload a valid .csv file.")

    raw = file.file.read(5 * 1024 * 1024)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded.") from exc

    reader = csv.DictReader(io.StringIO(text))
    required_cols = {"name", "category", "color", "fabric", "occasion", "price"}
    if not reader.fieldnames or not required_cols.issubset(set(reader.fieldnames)):
        raise HTTPException(
            status_code=400,
            detail=f"CSV missing required columns: {', '.join(sorted(required_cols))}",
        )

    created_count, updated_count = 0, 0
    errors: List[str] = []

    for row_idx, row in enumerate(reader, start=2):
        try:
            pid = (row.get("id") or f"VQ-CSV-{uuid.uuid4().hex[:6].upper()}").strip()
            sizes_raw = row.get("available_sizes") or "S|M|L|XL"
            sep = "|" if "|" in sizes_raw else ","
            sizes = [s.strip() for s in sizes_raw.split(sep) if s.strip()] or ["M"]
            price = float(row["price"])
            is_avail = str(row.get("is_available", "true")).strip().lower() in ("true", "1", "yes")
            is_demo = str(row.get("is_demo_data", "false")).strip().lower() in ("true", "1", "yes")
            garment_type = (row.get("garment_type") or "upper_body").strip()
            target_gender = (row.get("target_gender") or "unisex").strip().lower()
            if "kids" in row["category"].lower() or target_gender == "kids":
                target_gender = "kids"
            elif target_gender not in ("male", "female", "unisex"):
                target_gender = "unisex"
            subcat = (row.get("subcategory") or row["category"]).strip()
            style = (row.get("style") or "Modern Minimalist").strip()
            desc = (row.get("description") or f"{row['name']} crafted in {row['fabric']}.").strip()

            existing = db.query(Product).filter(Product.id == pid).first()
            if existing:
                existing.name = row["name"].strip()
                existing.description = desc
                existing.category = row["category"].strip()
                existing.subcategory = subcat
                existing.color = row["color"].strip()
                existing.fabric = row["fabric"].strip()
                existing.style = style
                existing.occasion = row["occasion"].strip()
                existing.available_sizes = sizes
                existing.price = price
                existing.is_available = is_avail
                existing.garment_type = garment_type
                existing.target_gender = target_gender
                existing.embedding_json = None
                updated_count += 1
            else:
                img_path = settings.sample_data_path / "products" / f"{pid}.png"
                if not img_path.exists():
                    generate_product_image(
                        out_path=img_path,
                        product_id=pid,
                        name=row["name"].strip(),
                        category=row["category"].strip(),
                        subcategory=subcat,
                        color_name=row["color"].strip(),
                        fabric=row["fabric"].strip(),
                        seed=row_idx * 31,
                    )
                db.add(
                    Product(
                        id=pid,
                        name=row["name"].strip(),
                        description=desc,
                        category=row["category"].strip(),
                        subcategory=subcat,
                        color=row["color"].strip(),
                        fabric=row["fabric"].strip(),
                        style=style,
                        occasion=row["occasion"].strip(),
                        available_sizes=sizes,
                        price=price,
                        is_available=is_avail,
                        is_demo_data=is_demo,
                        garment_type=garment_type,
                        target_gender=target_gender,
                        primary_image_path=str(img_path),
                    )
                )
                created_count += 1
        except Exception as exc:
            errors.append(f"Row {row_idx}: {exc}")

    db.commit()
    return {"created": created_count, "updated": updated_count, "errors": errors}


@admin_router.get("/products/export")
def export_products_csv(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    products = db.query(Product).filter(~Product.id.startswith("CUST-")).order_by(Product.id.asc()).all()
    buf = io.StringIO()
    fieldnames = [
        "id",
        "name",
        "description",
        "category",
        "subcategory",
        "color",
        "fabric",
        "style",
        "occasion",
        "available_sizes",
        "price",
        "is_available",
        "garment_type",
        "target_gender",
        "is_demo_data",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for p in products:
        writer.writerow(
            {
                "id": p.id,
                "name": p.name,
                "description": p.description,
                "category": p.category,
                "subcategory": p.subcategory,
                "color": p.color,
                "fabric": p.fabric,
                "style": p.style,
                "occasion": p.occasion,
                "available_sizes": "|".join(p.available_sizes or []),
                "price": p.price,
                "is_available": p.is_available,
                "garment_type": p.garment_type,
                "target_gender": p.target_gender or "unisex",
                "is_demo_data": p.is_demo_data,
            }
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="vestiq_catalogue_export.csv"'},
    )


@admin_router.get("/sessions")
def admin_list_recommendation_sessions(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    sessions = (
        db.query(RecommendationSession)
        .order_by(RecommendationSession.created_at.desc())
        .limit(100)
        .all()
    )
    return [
        {
            "id": s.id,
            "user_email": s.user.email if s.user else None,
            "user_name": s.user.full_name if s.user else None,
            "occasion": s.occasion,
            "theme": s.theme,
            "preferred_category": s.preferred_category,
            "preferred_size": s.preferred_size,
            "skin_tone_used": s.skin_tone_used,
            "results_count": len(s.recommended_products or []),
            "created_at": s.created_at,
        }
        for s in sessions
    ]


@admin_router.get("/tryon-jobs")
def admin_list_tryon_jobs(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    jobs = (
        db.query(VirtualTryOnJob)
        .order_by(VirtualTryOnJob.created_at.desc())
        .limit(100)
        .all()
    )
    return [
        {
            "id": j.id,
            "user_email": j.user.email if j.user else None,
            "product_id": j.product_id,
            "product_name": j.product.name if j.product else None,
            "selected_size": j.selected_size,
            "provider_name": j.provider_name,
            "is_diffusion_ai": j.is_diffusion_ai,
            "status": j.status,
            "progress_percent": j.progress_percent,
            "inference_seconds": j.result.inference_seconds if j.result else None,
            "error_message": j.error_message,
            "created_at": j.created_at,
            "completed_at": j.completed_at,
        }
        for j in jobs
    ]
