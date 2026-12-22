"""Authenticated restaurant, menu, and dish search API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from backend.app.api.auth import get_current_user
from backend.app.db import get_db
from backend.app.models import Profile
from backend.app.services.search import get_menu, search_dishes, search_restaurants

router = APIRouter(prefix="/api", tags=["search"])


class RestaurantSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    open_hours: str
    is_open_flag: bool
    is_open_now: bool
    eta_minutes: int
    matching_dish_count: int
    min_dish_price: int


class RestaurantListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurants: list[RestaurantSummary]
    count: int


class MenuRestaurantInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    open_hours: str
    is_open_flag: bool
    is_open_now: bool
    eta_minutes: int | None


class DishSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float


class MenuResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant: MenuRestaurantInfo
    dishes: list[DishSummary]
    hidden_unsafe_count: int


class DishSearchItem(DishSummary):
    model_config = ConfigDict(extra="forbid")

    restaurant_name: str
    city: str
    cuisine: str
    is_open_flag: bool
    is_open_now: bool
    eta_minutes: int


class DishSearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dishes: list[DishSearchItem]
    count: int


def _extract_profile(current_user: Any, db: Session) -> Profile:
    """Support ``get_current_user`` returning either ``(user, profile)`` or a user object."""
    if isinstance(current_user, tuple) and len(current_user) == 2:
        return current_user[1]
    user_id = getattr(current_user, "id", None)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication context",
        )
    profile = db.query(Profile).filter(Profile.user_id == user_id).first()
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found",
        )
    return profile


def _parse_allergens_param(value: str | None) -> list[str] | None:
    if not value:
        return None
    parts = [p.strip().lower() for p in value.split(",") if p.strip()]
    return parts or None


@router.get("/restaurants", response_model=RestaurantListResponse)
def list_restaurants(
    city: str | None = Query(default=None),
    query: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    veg_only: bool | None = Query(default=None),
    max_price: int | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    max_eta: int | None = Query(default=None, ge=0),
    exclude_allergens: str | None = Query(default=None),
    open_now_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
) -> RestaurantListResponse:
    profile = _extract_profile(current_user, db)
    rows = search_restaurants(
        db,
        profile,
        city=city,
        query=query,
        cuisine=cuisine,
        veg_only=veg_only,
        max_price=max_price,
        min_rating=min_rating,
        max_eta=max_eta,
        excluded_allergens=_parse_allergens_param(exclude_allergens),
        open_now_only=open_now_only,
    )
    return RestaurantListResponse(
        restaurants=[RestaurantSummary(**row) for row in rows],
        count=len(rows),
    )


@router.get("/restaurants/{restaurant_id}/menu", response_model=MenuResponse)
def restaurant_menu(
    restaurant_id: str,
    exclude_allergens: str | None = Query(default=None),
    max_price: int | None = Query(default=None, ge=0),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
) -> MenuResponse:
    profile = _extract_profile(current_user, db)
    result = get_menu(
        db,
        profile,
        restaurant_id,
        excluded_allergens=_parse_allergens_param(exclude_allergens),
        max_price=max_price,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Restaurant {restaurant_id} not found",
        )
    return MenuResponse(
        restaurant=MenuRestaurantInfo(**result["restaurant"]),
        dishes=[DishSummary(**d) for d in result["dishes"]],
        hidden_unsafe_count=result["hidden_unsafe_count"],
    )


@router.get("/dishes", response_model=DishSearchResponse)
def list_dishes(
    city: str | None = Query(default=None),
    query: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    max_price: int | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    max_eta: int | None = Query(default=None, ge=0),
    exclude_allergens: str | None = Query(default=None),
    open_now_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: Any = Depends(get_current_user),
) -> DishSearchResponse:
    profile = _extract_profile(current_user, db)
    rows = search_dishes(
        db,
        profile,
        city=city,
        query=query,
        cuisine=cuisine,
        max_price=max_price,
        min_rating=min_rating,
        min_spice=min_spice,
        max_spice=max_spice,
        max_eta=max_eta,
        excluded_allergens=_parse_allergens_param(exclude_allergens),
        open_now_only=open_now_only,
    )
    return DishSearchResponse(
        dishes=[DishSearchItem(**row) for row in rows],
        count=len(rows),
    )
