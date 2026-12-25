"""Authentication, eval token, and user profile API routes."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from backend.app.db import get_db
from backend.app.models import User
from backend.app.services.audit_log import log_event
from backend.app.services.auth import (
    EmailAlreadyExistsError,
    InvalidCredentialsError,
    ProfileNotFoundError,
    authenticate_user,
    create_eval_user_token,
    get_profile,
    get_user_by_token,
    normalize_allergens,
    normalize_diet,
    normalize_email,
    register_user,
    revoke_token,
    update_profile,
)
from backend.app.services.cities import normalize_city
from backend.app.services.rate_limit import eval_token_limiter, get_client_ip
from backend.app.services.search import get_unrecognized_allergens

router = APIRouter(tags=["auth"])


def _validate_email_format(value: str) -> str:
    norm = normalize_email(value)
    local, sep, domain = norm.partition("@")
    if not sep or not local or not domain or "." not in domain or " " in norm:
        raise ValueError("Invalid email address.")
    return norm


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    created_at: datetime


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    address: str | None = None
    lat: float | None = None
    lng: float | None = None
    city: str
    diet: str
    allergens: list[str]
    unrecognized_allergens: list[str] = Field(default_factory=list)
    default_budget: int | None = None
    updated_at: datetime

    @model_validator(mode="after")
    def _populate_unrecognized(self) -> "ProfileOut":
        self.unrecognized_allergens = get_unrecognized_allergens(self.allergens)
        return self


class AuthResponse(BaseModel):
    token: str
    user: UserOut
    profile: ProfileOut


class EvalTokenResponse(BaseModel):
    token: str
    user_id: str
    profile: ProfileOut


class RegisterRequest(BaseModel):
    email: str
    password: str = Field(min_length=6)
    city: str
    diet: str = "veg"
    allergens: list[str] = Field(default_factory=list)
    address: str | None = None
    lat: float | None = None
    lng: float | None = None
    default_budget: int | None = Field(default=None, gt=0)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return _validate_email_format(v)

    @field_validator("city")
    @classmethod
    def validate_city(cls, v: str) -> str:
        return normalize_city(v)

    @field_validator("diet")
    @classmethod
    def validate_diet(cls, v: str) -> str:
        return normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergens(v)


class LoginRequest(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return _validate_email_format(v)


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    city: str
    diet: str = "veg"
    allergens: list[str] = Field(default_factory=list)
    default_budget: int | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("budget", "default_budget"),
    )
    label: str = "eval"

    @field_validator("city")
    @classmethod
    def validate_city(cls, v: str) -> str:
        return normalize_city(v)

    @field_validator("diet")
    @classmethod
    def validate_diet(cls, v: str) -> str:
        return normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergens(v)


class ProfileUpdateRequest(BaseModel):
    address: str | None = None
    lat: float | None = None
    lng: float | None = None
    city: str | None = None
    diet: str | None = None
    allergens: list[str] | None = None
    default_budget: int | None = Field(default=None, gt=0)

    @field_validator("city")
    @classmethod
    def validate_city(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return normalize_city(v)

    @field_validator("diet")
    @classmethod
    def validate_diet(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        return normalize_allergens(v)


def _extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def get_current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    """FastAPI dependency validating Authorization: Bearer <token>."""
    raw_token = _extract_bearer_token(authorization)
    if not raw_token:
        log_event("auth_failure", surface="rest", reason="missing_token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    resolved = get_user_by_token(db, raw_token)
    if resolved is None:
        log_event("auth_failure", surface="rest", reason="invalid_or_expired_token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired API token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user, _profile = resolved
    return user


@router.post(
    "/api/auth/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    try:
        user, profile, raw_token = register_user(
            db,
            email=payload.email,
            password=payload.password,
            city=payload.city,
            diet=payload.diet,
            allergens=payload.allergens,
            address=payload.address,
            lat=payload.lat,
            lng=payload.lng,
            default_budget=payload.default_budget,
        )
    except EmailAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    return AuthResponse(
        token=raw_token,
        user=UserOut.model_validate(user),
        profile=ProfileOut.model_validate(profile),
    )


@router.post(
    "/api/auth/login",
    response_model=AuthResponse,
    status_code=status.HTTP_200_OK,
)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    try:
        user, profile, raw_token = authenticate_user(
            db,
            email=payload.email,
            password=payload.password,
        )
    except InvalidCredentialsError as exc:
        log_event("auth_failure", surface="login", reason="invalid_credentials")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except ProfileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return AuthResponse(
        token=raw_token,
        user=UserOut.model_validate(user),
        profile=ProfileOut.model_validate(profile),
    )


@router.post(
    "/api/eval/token",
    response_model=EvalTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_eval_token(
    payload: EvalTokenRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> EvalTokenResponse:
    client_ip = get_client_ip(request)
    eval_token_limiter.enforce(client_ip)

    try:
        user, profile, raw_token = create_eval_user_token(
            db,
            city=payload.city,
            diet=payload.diet,
            allergens=payload.allergens,
            default_budget=payload.default_budget,
            label=payload.label,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    return EvalTokenResponse(
        token=raw_token,
        user_id=user.id,
        profile=ProfileOut.model_validate(profile),
    )


@router.post("/api/auth/revoke", status_code=status.HTTP_200_OK)
def revoke_current_token(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    raw_token = _extract_bearer_token(authorization)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    revoked = revoke_token(db, raw_token)
    return {"revoked": revoked}


@router.get(
    "/api/profile",
    response_model=ProfileOut,
    status_code=status.HTTP_200_OK,
)
def read_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProfileOut:
    profile = get_profile(db, current_user.id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Profile not found.",
        )
    return ProfileOut.model_validate(profile)


@router.patch(
    "/api/profile",
    response_model=ProfileOut,
    status_code=status.HTTP_200_OK,
)
def patch_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProfileOut:
    fields = payload.model_fields_set
    kwargs = {}
    for field_name in ("address", "lat", "lng", "city", "diet", "allergens", "default_budget"):
        if field_name in fields:
            kwargs[field_name] = getattr(payload, field_name)

    try:
        profile = update_profile(db, current_user.id, **kwargs)
    except ProfileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    return ProfileOut.model_validate(profile)
