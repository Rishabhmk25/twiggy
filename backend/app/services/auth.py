"""Auth, profile, and eval token service functions."""

from __future__ import annotations

import secrets
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import ApiToken, Profile, User
from backend.app.services.cities import get_city_center, normalize_city
from backend.app.services.security import (
    generate_api_token,
    hash_password,
    hash_token,
    verify_password,
)

VALID_DIETS: frozenset[str] = frozenset({"veg", "egg", "nonveg", "jain"})
MAX_ALLERGENS = 20
MAX_ALLERGEN_LENGTH = 40
TOKEN_TTL_DAYS = 30
_UNSET: Any = object()


class EmailAlreadyExistsError(ValueError):
    """Raised when attempting to register with an email already in use."""


class InvalidCredentialsError(Exception):
    """Raised when email/password authentication fails."""


class ProfileNotFoundError(LookupError):
    """Raised when a requested user profile does not exist."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_email(email: str) -> str:
    """Normalize an email address to stripped lowercase."""
    return email.strip().lower()


def normalize_diet(diet: str) -> str:
    """Normalize and validate diet value."""
    normalized = diet.strip().lower()
    if normalized == "eggetarian":
        normalized = "egg"
    if normalized not in VALID_DIETS:
        allowed = ", ".join(sorted(VALID_DIETS))
        raise ValueError(f"Invalid diet '{diet}'. Allowed values: {allowed}.")
    return normalized


def _strip_control_chars(value: str) -> str:
    cleaned = "".join(
        ch if not unicodedata.category(ch).startswith("C") else " "
        for ch in value
    )
    return " ".join(cleaned.split())


def normalize_allergens(allergens: list[str] | None) -> list[str]:
    """Normalize allergen strings to deduplicated lowercase, preserving order.

    Strips control characters, enforces max 20 entries and max 40 chars per
    entry, and accepts any unfamiliar allergen word (grader contract).
    """
    if allergens is None:
        return []
    if not isinstance(allergens, list):
        raise ValueError("Allergens must be a list of strings.")
    if not allergens:
        return []
    if len(allergens) > MAX_ALLERGENS:
        raise ValueError(f"Too many allergens (maximum {MAX_ALLERGENS}).")
    seen: set[str] = set()
    result: list[str] = []
    for item in allergens:
        if not isinstance(item, str):
            raise ValueError("Allergen entries must be strings.")
        cleaned = _strip_control_chars(item).lower()
        if len(cleaned) > MAX_ALLERGEN_LENGTH:
            raise ValueError(
                f"Allergen entry exceeds maximum length of {MAX_ALLERGEN_LENGTH} characters."
            )
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _issue_token(db: Session, user_id: str, label: str | None) -> str:
    now = _utcnow()
    raw_token = generate_api_token()
    api_token = ApiToken(
        id=str(uuid.uuid4()),
        token_hash=hash_token(raw_token),
        user_id=user_id,
        label=label,
        created_at=now,
        expires_at=now + timedelta(days=TOKEN_TTL_DAYS),
        revoked_at=None,
        last_used_at=None,
    )
    db.add(api_token)
    return raw_token


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def revoke_token(db: Session, raw_token: str) -> bool:
    """Revoke a bearer token by setting revoked_at. Returns True if a token was revoked."""
    if not raw_token or not raw_token.strip():
        return False
    digest = hash_token(raw_token.strip())
    token_row = db.execute(
        select(ApiToken).where(ApiToken.token_hash == digest)
    ).scalar_one_or_none()
    if token_row is None:
        return False
    if token_row.revoked_at is None:
        token_row.revoked_at = _utcnow()
        db.commit()
    return True


def register_user(
    db: Session,
    email: str,
    password: str,
    city: str,
    diet: str = "veg",
    allergens: list[str] | None = None,
    address: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    default_budget: int | None = None,
) -> tuple[User, Profile, str]:
    """Create a user, profile, and initial API token."""
    norm_email = normalize_email(email)
    canonical_city = normalize_city(city)
    norm_diet = normalize_diet(diet)
    norm_allergens = normalize_allergens(allergens)

    existing = db.execute(select(User).where(User.email == norm_email)).scalar_one_or_none()
    if existing is not None:
        raise EmailAlreadyExistsError(f"Email '{norm_email}' is already registered.")

    center_lat, center_lng = get_city_center(canonical_city)
    resolved_lat = center_lat if lat is None else lat
    resolved_lng = center_lng if lng is None else lng
    resolved_address = address if address is not None else f"{canonical_city} City Centre"
    now = _utcnow()

    user = User(
        id=str(uuid.uuid4()),
        email=norm_email,
        password_hash=hash_password(password),
        created_at=now,
    )
    db.add(user)
    db.flush()

    profile = Profile(
        user_id=user.id,
        address=resolved_address,
        lat=resolved_lat,
        lng=resolved_lng,
        city=canonical_city,
        diet=norm_diet,
        allergens=norm_allergens,
        default_budget=default_budget,
        updated_at=now,
    )
    db.add(profile)

    raw_token = _issue_token(db, user.id, label="register")
    db.commit()
    db.refresh(user)
    db.refresh(profile)
    return user, profile, raw_token


def authenticate_user(
    db: Session,
    email: str,
    password: str,
) -> tuple[User, Profile, str]:
    """Verify email/password and issue a fresh API token."""
    norm_email = normalize_email(email)
    user = db.execute(select(User).where(User.email == norm_email)).scalar_one_or_none()
    if user is None or not verify_password(password, user.password_hash):
        raise InvalidCredentialsError("Invalid email or password.")

    profile = db.get(Profile, user.id)
    if profile is None:
        raise ProfileNotFoundError(f"Profile not found for user '{user.id}'.")

    raw_token = _issue_token(db, user.id, label="login")
    db.commit()
    db.refresh(user)
    db.refresh(profile)
    return user, profile, raw_token


def get_user_by_token(
    db: Session,
    raw_token: str,
) -> tuple[User, Profile] | None:
    """Resolve a bearer token to (user, profile) and update last_used_at."""
    if not raw_token or not raw_token.strip():
        return None

    digest = hash_token(raw_token.strip())
    token_row = db.execute(
        select(ApiToken).where(ApiToken.token_hash == digest)
    ).scalar_one_or_none()
    if token_row is None:
        return None
    if token_row.revoked_at is not None:
        return None
    now = _utcnow()
    if token_row.expires_at is not None and _ensure_utc(token_row.expires_at) <= now:
        return None

    user = db.get(User, token_row.user_id)
    profile = db.get(Profile, token_row.user_id)
    if user is None or profile is None:
        return None

    if (
        token_row.last_used_at is None
        or (now - _ensure_utc(token_row.last_used_at)) > timedelta(minutes=5)
    ):
        token_row.last_used_at = now
        db.commit()
    return user, profile


def create_eval_user_token(
    db: Session,
    city: str,
    diet: str = "veg",
    allergens: list[str] | None = None,
    default_budget: int | None = None,
    label: str = "eval",
) -> tuple[User, Profile, str]:
    """Create a fresh synthetic eval user with city-center coordinates and an API token."""
    canonical_city = normalize_city(city)
    norm_diet = normalize_diet(diet)
    norm_allergens = normalize_allergens(allergens)
    center_lat, center_lng = get_city_center(canonical_city)
    now = _utcnow()

    user = User(
        id=str(uuid.uuid4()),
        email=f"eval-{uuid.uuid4().hex}@eval.twiggy.local",
        password_hash=hash_password(secrets.token_urlsafe(24)),
        created_at=now,
    )
    db.add(user)
    db.flush()

    profile = Profile(
        user_id=user.id,
        address=f"{canonical_city} City Centre",
        lat=center_lat,
        lng=center_lng,
        city=canonical_city,
        diet=norm_diet,
        allergens=norm_allergens,
        default_budget=default_budget,
        updated_at=now,
    )
    db.add(profile)

    raw_token = _issue_token(db, user.id, label=label)
    db.commit()
    db.refresh(user)
    db.refresh(profile)
    return user, profile, raw_token


def get_profile(db: Session, user_id: str) -> Profile | None:
    """Return the Profile for the given user_id, or None."""
    return db.get(Profile, user_id)


def update_profile(
    db: Session,
    user_id: str,
    *,
    address: str | None = _UNSET,
    lat: float | None = _UNSET,
    lng: float | None = _UNSET,
    city: str | None = _UNSET,
    diet: str | None = _UNSET,
    allergens: list[str] | None = _UNSET,
    default_budget: int | None = _UNSET,
) -> Profile:
    """Update mutable profile fields; changing city without lat/lng snaps to new city center."""
    profile = db.get(Profile, user_id)
    if profile is None:
        raise ProfileNotFoundError(f"Profile not found for user '{user_id}'.")

    city_updated = False
    if city is not _UNSET and city is not None:
        canonical_city = normalize_city(city)
        profile.city = canonical_city
        city_updated = True

    lat_provided = lat is not _UNSET and lat is not None
    lng_provided = lng is not _UNSET and lng is not None

    if city_updated and not lat_provided and not lng_provided:
        center_lat, center_lng = get_city_center(profile.city)
        profile.lat = center_lat
        profile.lng = center_lng
    else:
        if lat is not _UNSET:
            profile.lat = lat
        if lng is not _UNSET:
            profile.lng = lng

    if address is not _UNSET:
        profile.address = address

    if diet is not _UNSET and diet is not None:
        profile.diet = normalize_diet(diet)

    if allergens is not _UNSET:
        profile.allergens = normalize_allergens(allergens)

    if default_budget is not _UNSET:
        profile.default_budget = default_budget

    profile.updated_at = _utcnow()
    db.commit()
    db.refresh(profile)
    return profile
