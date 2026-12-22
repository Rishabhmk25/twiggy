"""REST API routes for cart, order preview, placement, listing, tracking, and cancellation."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.api.auth import get_current_user
from backend.app.db import get_db
from backend.app.models import Profile, User
from backend.app.services.auth import get_profile
from backend.app.services.commerce import (
    CommerceError,
    add_to_cart,
    cancel_order,
    clear_cart,
    list_orders,
    place_order,
    preview_order,
    track_order,
    update_cart_item,
    view_cart,
)

router = APIRouter(tags=["commerce"])


def _raise_http(exc: CommerceError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message, "details": exc.details},
    ) from exc


def _require_profile(db: Session, user: User) -> Profile:
    profile = get_profile(db, user.id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROFILE_NOT_FOUND", "message": "Profile not found.", "details": None},
        )
    return profile


class AddCartItemRequest(BaseModel):
    dish_id: str = Field(min_length=1)
    quantity: Annotated[int, Field(strict=True, ge=1, le=99)] = 1
    extra_allergens: list[str] | None = None
    max_budget: int | None = None


class UpdateCartItemRequest(BaseModel):
    quantity: Annotated[int, Field(strict=True, ge=0, le=99)]


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(min_length=1)
    confirm_high_value: bool = False


@router.get("/api/cart", status_code=status.HTTP_200_OK)
def get_cart_route(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = _require_profile(db, current_user)
    try:
        return view_cart(db, profile)
    except CommerceError as exc:
        _raise_http(exc)


@router.post("/api/cart/items", status_code=status.HTTP_200_OK)
def add_cart_item_route(
    payload: AddCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = _require_profile(db, current_user)
    try:
        return add_to_cart(
            db,
            profile,
            dish_id=payload.dish_id,
            quantity=payload.quantity,
            extra_allergens=payload.extra_allergens,
            max_budget=payload.max_budget,
        )
    except CommerceError as exc:
        _raise_http(exc)


@router.patch("/api/cart/items/{dish_id}", status_code=status.HTTP_200_OK)
def update_cart_item_route(
    dish_id: str,
    payload: UpdateCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = _require_profile(db, current_user)
    try:
        return update_cart_item(db, profile, dish_id=dish_id, quantity=payload.quantity)
    except CommerceError as exc:
        _raise_http(exc)


@router.delete("/api/cart", status_code=status.HTTP_200_OK)
def delete_cart_route(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = _require_profile(db, current_user)
    try:
        return clear_cart(db, profile)
    except CommerceError as exc:
        _raise_http(exc)


@router.post("/api/cart/preview", status_code=status.HTTP_200_OK)
def preview_order_route(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = _require_profile(db, current_user)
    try:
        return preview_order(db, profile)
    except CommerceError as exc:
        _raise_http(exc)


@router.post("/api/orders", status_code=status.HTTP_201_CREATED)
def place_order_route(
    payload: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = _require_profile(db, current_user)
    try:
        return place_order(
            db,
            profile,
            confirmation_id=payload.confirmation_id,
            confirm_high_value=payload.confirm_high_value,
        )
    except CommerceError as exc:
        _raise_http(exc)


@router.get("/api/orders", status_code=status.HTTP_200_OK)
def list_orders_route(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    profile = _require_profile(db, current_user)
    try:
        return list_orders(db, profile)
    except CommerceError as exc:
        _raise_http(exc)


@router.get("/api/orders/{order_id}", status_code=status.HTTP_200_OK)
def track_order_route(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = _require_profile(db, current_user)
    try:
        return track_order(db, profile, order_id=order_id)
    except CommerceError as exc:
        _raise_http(exc)


@router.post("/api/orders/{order_id}/cancel", status_code=status.HTTP_200_OK)
def cancel_order_route(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = _require_profile(db, current_user)
    try:
        return cancel_order(db, profile, order_id=order_id)
    except CommerceError as exc:
        _raise_http(exc)
