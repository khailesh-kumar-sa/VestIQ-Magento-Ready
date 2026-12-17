"""
Database initialization for the VESTIQ Magento 2 AI Plugin microservice.

Creates:
  - Roles: `customer`, `admin`
  - Service/API Accounts (`admin@vestiq.demo` and `customer@vestiq.demo` for Swagger/API testing)
  - Removes any leftover standalone demo-catalogue rows so the product table reflects
    strictly products synced from the connected Magento 2 catalogue.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.core import hash_password
from backend.models import CustomerProfile, Product, Role, User


def seed_database(db: Session) -> None:
    """Idempotently initialize RBAC roles, service accounts, and purge legacy standalone demo SKUs."""
    # 1. Roles
    role_map = {}
    for role_name, desc in [
        ("customer", "Magento federated shopper or API customer"),
        ("admin", "Magento integration administrator"),
    ]:
        role = db.query(Role).filter(Role.name == role_name).first()
        if not role:
            role = Role(name=role_name, description=desc)
            db.add(role)
            db.flush()
        role_map[role_name] = role

    # 2. Service / Swagger Test Accounts
    service_accounts = [
        (
            "customer@vestiq.demo",
            "Aarav Sharma (API Test Shopper)",
            "VestIQDemo2026!",
            "customer",
            {
                "skin_tone_category": "Medium / Neutral",
                "preferred_size": "M",
                "preferred_style": "Modern Minimalist",
                "preferred_colors": ["Charcoal", "Midnight Blue", "Ivory"],
            },
        ),
        (
            "admin@vestiq.demo",
            "VESTIQ Plugin Admin",
            "VestIQAdmin2026!",
            "admin",
            None,
        ),
    ]

    for email, full_name, raw_pw, rname, prof_data in service_accounts:
        user = db.query(User).filter(User.email == email).first()
        if not user:
            user = User(
                email=email,
                full_name=full_name,
                hashed_password=hash_password(raw_pw),
                role_id=role_map[rname].id,
                is_active=True,
            )
            db.add(user)
            db.flush()
            if prof_data:
                db.add(CustomerProfile(user_id=user.id, **prof_data))
            else:
                db.add(CustomerProfile(user_id=user.id))

    # 3. Ensure no legacy standalone demo products pollute the Magento-synced catalogue
    legacy_demo_products = db.query(Product).filter(Product.is_demo_data.is_(True)).all()
    for prod in legacy_demo_products:
        db.delete(prod)

    db.commit()
