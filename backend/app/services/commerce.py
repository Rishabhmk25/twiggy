"""Core commerce service: cart management, order previews, placement, tracking, and cancellation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
import uuid

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import Cart, CartItem, Dish, Order, OrderItem, Preview, Profile, Restaurant
from backend.app.services.audit_log import log_event
from backend.app.services.cities import get_city_center
from backend.app.services.eta import estimate_eta_minutes
from backend.app.services.hours import get_now, is_restaurant_open
from backend.app.services.search import _normalize_allergens, is_dish_safe_for_user, sanitize_dish_name

HIGH_VALUE_THRESHOLD = 2000
MAX_ITEM_QUANTITY = 99
PREVIEW_TTL_MINUTES = 10


class CommerceError(Exception):
    """Base error for commerce operations with HTTP-friendly metadata."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


class NotFoundError(CommerceError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "NOT_FOUND",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=404, details=details)


class SafetyError(CommerceError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "SAFETY_VIOLATION",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class RestaurantClosedError(CommerceError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "RESTAURANT_CLOSED",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class BudgetExceededError(CommerceError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "BUDGET_EXCEEDED",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class InvalidConfirmationError(CommerceError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "INVALID_CONFIRMATION",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class HighValueConfirmationRequiredError(CommerceError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "HIGH_VALUE_CONFIRMATION_REQUIRED",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class CancelNotAllowedError(CommerceError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "CANCEL_NOT_ALLOWED",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class EmptyCartError(CommerceError):
    def __init__(
        self,
        message: str = "Your cart is empty.",
        *,
        code: str = "EMPTY_CART",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=400, details=details)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _resolve_address(profile: Profile) -> str:
    return profile.address or f"{profile.city} City Centre"


def _resolve_user_coords(profile: Profile) -> tuple[float | None, float | None]:
    if profile.lat is not None and profile.lng is not None:
        return float(profile.lat), float(profile.lng)
    try:
        return get_city_center(profile.city)
    except Exception:
        return None, None


def _compute_order_eta(prep_minutes: int, profile: Profile, restaurant: Restaurant) -> int:
    user_lat, user_lng = _resolve_user_coords(profile)
    if user_lat is not None and user_lng is not None:
        return estimate_eta_minutes(prep_minutes, user_lat, user_lng, restaurant.lat, restaurant.lng)
    return max(0, int(prep_minutes)) + max(0, int(settings.base_dispatch_minutes))


def _validate_positive_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise CommerceError(
            code="INVALID_QUANTITY" if field_name == "quantity" else "INVALID_VALUE",
            message=f"{field_name} must be a positive integer.",
            status_code=400,
        )
    if field_name == "quantity" and value > MAX_ITEM_QUANTITY:
        raise CommerceError(
            code="INVALID_QUANTITY",
            message=f"quantity must be between 1 and {MAX_ITEM_QUANTITY}.",
            status_code=400,
        )
    return value


def _validate_non_negative_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CommerceError(
            code="INVALID_QUANTITY" if field_name == "quantity" else "INVALID_VALUE",
            message=f"{field_name} must be a non-negative integer.",
            status_code=400,
        )
    if field_name == "quantity" and value > MAX_ITEM_QUANTITY:
        raise CommerceError(
            code="INVALID_QUANTITY",
            message=f"quantity must be between 0 and {MAX_ITEM_QUANTITY}.",
            status_code=400,
        )
    return value


def _effective_allergens(
    profile: Profile,
    cart: Cart,
    extra_allergens: list[str] | None = None,
) -> set[str]:
    return (
        _normalize_allergens(profile.allergens)
        | _normalize_allergens(cart.extra_allergens)
        | _normalize_allergens(extra_allergens)
    )


def _effective_cart_budget(profile: Profile, cart: Cart) -> int | None:
    """Return the active hard budget limit for the cart (explicit cart limit overrides profile default)."""
    if cart.max_budget is not None:
        return int(cart.max_budget)
    if profile.default_budget is not None:
        return int(profile.default_budget)
    return None


def _persistable_extra_allergens(
    profile: Profile,
    cart: Cart,
    extra_allergens: list[str] | None = None,
) -> list[str]:
    profile_set = _normalize_allergens(profile.allergens)
    combined_extra = _normalize_allergens(cart.extra_allergens) | _normalize_allergens(extra_allergens)
    return sorted(combined_extra - profile_set)


def _serialize_cart_items(items: list[CartItem], dishes_by_id: dict[str, Dish]) -> list[dict[str, Any]]:
    serialized: list[dict[str, Any]] = []
    for item in sorted(items, key=lambda i: i.dish_id):
        dish = dishes_by_id[item.dish_id]
        unit_price = int(dish.price)
        qty = int(item.quantity)
        serialized.append(
            {
                "dish_id": dish.id,
                "dish_name": sanitize_dish_name(dish.name),
                "quantity": qty,
                "unit_price": unit_price,
                "line_total": unit_price * qty,
                "prep_minutes": int(dish.prep_minutes),
                "veg_type": dish.veg_type,
                "allergens": list(dish.allergens) if isinstance(dish.allergens, list) else [],
            }
        )
    return serialized


def _serialize_order(order: Order, *, now: datetime | str | None = None) -> dict[str, Any]:
    items_data: list[dict[str, Any]] = []
    if order.items:
        for item in sorted(order.items, key=lambda i: i.dish_id):
            items_data.append(
                {
                    "dish_id": item.dish_id,
                    "dish_name": item.dish_name,
                    "quantity": int(item.quantity),
                    "unit_price": int(item.unit_price),
                    "line_total": int(item.unit_price) * int(item.quantity),
                }
            )
    elif isinstance(order.items_snapshot, list):
        items_data = list(order.items_snapshot)

    return {
        "order_id": order.id,
        "user_id": order.user_id,
        "restaurant_id": order.restaurant_id,
        "restaurant_name": order.restaurant_name,
        "status": derive_order_status(order, now=now),
        "items": items_data,
        "total": int(order.total),
        "eta_minutes": int(order.eta_minutes),
        "address": order.address,
        "placed_at": _ensure_utc(order.placed_at).isoformat(),
        "cancelled_at": _ensure_utc(order.cancelled_at).isoformat() if order.cancelled_at else None,
    }


def _dialect_insert(db: Session) -> Any:
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "sqlite":
        return sqlite_insert
    return pg_insert


def get_or_create_cart(db: Session, user_id: str) -> Cart:
    """Return the user's cart, creating one atomically via ON CONFLICT DO NOTHING."""
    cart = db.query(Cart).filter(Cart.user_id == user_id).first()
    if cart is None:
        now_utc = datetime.now(timezone.utc)
        stmt = (
            _dialect_insert(db)(Cart)
            .values(
                id=str(uuid.uuid4()),
                user_id=user_id,
                restaurant_id=None,
                max_budget=None,
                extra_allergens=[],
                updated_at=now_utc,
            )
            .on_conflict_do_nothing(index_elements=["user_id"])
        )
        db.execute(stmt)
        db.flush()
        cart = db.query(Cart).filter(Cart.user_id == user_id).first()
        assert cart is not None
    return cart


def invalidate_active_previews(
    db: Session,
    user_id: str,
    *,
    now: datetime | str | None = None,
) -> int:
    """Expire all unused active previews for a user without marking them as used."""
    now_utc = get_now(now).astimezone(timezone.utc)
    expired_ts = now_utc - timedelta(seconds=1)
    previews = (
        db.query(Preview)
        .filter(Preview.user_id == user_id, Preview.used.is_(False))
        .all()
    )
    count = 0
    for preview in previews:
        if _ensure_utc(preview.expires_at) > now_utc:
            preview.expires_at = expired_ts
            count += 1
    if count:
        db.flush()
    return count


def view_cart(
    db: Session,
    profile: Profile,
    *,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Return the current cart contents and totals for the given user profile."""
    _ = now  # accepted for API symmetry
    cart = get_or_create_cart(db, profile.user_id)
    cart_items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()

    restaurant_name: str | None = None
    if cart.restaurant_id:
        rest = db.query(Restaurant).filter(Restaurant.id == cart.restaurant_id).first()
        restaurant_name = rest.name if rest else None

    dishes_by_id: dict[str, Dish] = {}
    if cart_items:
        dish_ids = [item.dish_id for item in cart_items]
        dishes = db.query(Dish).filter(Dish.id.in_(dish_ids)).all()
        dishes_by_id = {d.id: d for d in dishes}

    serialized_items = _serialize_cart_items(
        [item for item in cart_items if item.dish_id in dishes_by_id],
        dishes_by_id,
    )
    subtotal = sum(item["line_total"] for item in serialized_items)

    effective_budget = _effective_cart_budget(profile, cart)
    return {
        "cart_id": cart.id,
        "restaurant_id": cart.restaurant_id,
        "restaurant_name": restaurant_name,
        "items": serialized_items,
        "subtotal": subtotal,
        "total": subtotal,
        "max_budget": effective_budget,
        "extra_allergens": sorted(_normalize_allergens(cart.extra_allergens)),
        "is_empty": len(serialized_items) == 0,
    }


def add_to_cart(
    db: Session,
    profile: Profile,
    dish_id: str,
    quantity: int = 1,
    *,
    extra_allergens: list[str] | None = None,
    max_budget: int | None = None,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Add a dish to the user's cart after enforcing safety, hours, single-restaurant, and budget checks."""
    qty = _validate_positive_int(quantity, "quantity")
    if max_budget is not None:
        max_budget = _validate_positive_int(max_budget, "max_budget")
    if extra_allergens is not None and (
        not isinstance(extra_allergens, list)
        or any(not isinstance(item, str) for item in extra_allergens)
    ):
        raise CommerceError(
            code="INVALID_ARGUMENTS",
            message="extra_allergens must be a list of strings.",
            status_code=400,
        )

    eval_now = get_now(now)

    dish = db.query(Dish).filter(Dish.id == dish_id).first()
    if dish is None:
        raise NotFoundError(f"Dish '{dish_id}' not found.", code="DISH_NOT_FOUND")

    restaurant = db.query(Restaurant).filter(Restaurant.id == dish.restaurant_id).first()
    if restaurant is None:
        raise NotFoundError(
            f"Restaurant '{dish.restaurant_id}' not found.",
            code="RESTAURANT_NOT_FOUND",
        )

    if restaurant.city.strip().lower() != profile.city.strip().lower():
        raise CommerceError(
            code="OUTSIDE_DELIVERY_CITY",
            message=f"{restaurant.name} is in {restaurant.city}, outside your profile city ({profile.city}).",
            status_code=422,
            details={"restaurant_city": restaurant.city, "profile_city": profile.city},
        )

    if not is_restaurant_open(bool(restaurant.is_open), restaurant.open_hours, now=eval_now):
        raise RestaurantClosedError(
            f"{restaurant.name} is currently closed (hours: {restaurant.open_hours}).",
            details={"restaurant_id": restaurant.id, "open_hours": restaurant.open_hours},
        )

    cart = get_or_create_cart(db, profile.user_id)
    bind = db.get_bind()
    if bind is not None and bind.dialect.name != "sqlite":
        locked_cart = (
            db.query(Cart).filter(Cart.id == cart.id).with_for_update().first()
        )
        if locked_cart is not None:
            cart = locked_cart
    effective_allergens = _effective_allergens(profile, cart, extra_allergens)
    if not is_dish_safe_for_user(dish, profile.diet, effective_allergens):
        log_event(
            "safety_rejection",
            code="SAFETY_VIOLATION",
            user_id=profile.user_id,
            dish_id=dish.id,
        )
        raise SafetyError(
            f"Dish '{sanitize_dish_name(dish.name)}' is not safe for your diet ({profile.diet}) or excluded allergens.",
            details={
                "dish_id": dish.id,
                "diet": profile.diet,
                "excluded_allergens": sorted(effective_allergens),
                "dish_veg_type": dish.veg_type,
                "dish_allergens": list(dish.allergens) if isinstance(dish.allergens, list) else [],
            },
        )

    existing_items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
    if existing_items and cart.restaurant_id is not None and cart.restaurant_id != dish.restaurant_id:
        raise CommerceError(
            code="DIFFERENT_RESTAURANT",
            message="Your cart already has items from a different restaurant. Clear your cart first.",
            status_code=409,
            details={
                "current_restaurant_id": cart.restaurant_id,
                "requested_restaurant_id": dish.restaurant_id,
            },
        )

    new_cart_max_budget = cart.max_budget
    budget_note: str | None = None
    if max_budget is not None:
        # First explicit max_budget for the current cart replaces profile.default_budget;
        # subsequent explicit values on the same cart can only tighten it until cleared.
        if cart.max_budget is None:
            new_cart_max_budget = max_budget
        else:
            if max_budget > cart.max_budget:
                budget_note = (
                    f"The cart budget limit stays at ₹{cart.max_budget} "
                    f"(requested ₹{max_budget} was ignored). Clear the cart to raise it."
                )
            new_cart_max_budget = min(cart.max_budget, max_budget)
        effective_budget = new_cart_max_budget
    else:
        effective_budget = _effective_cart_budget(profile, cart)

    # Compute projected cart total
    current_total = 0
    existing_item: CartItem | None = None
    if existing_items:
        dish_map = {
            d.id: d
            for d in db.query(Dish).filter(Dish.id.in_([i.dish_id for i in existing_items])).all()
        }
        for item in existing_items:
            if item.dish_id in dish_map:
                current_total += int(dish_map[item.dish_id].price) * int(item.quantity)
            if item.dish_id == dish.id:
                existing_item = item

    projected_total = current_total + int(dish.price) * qty
    if effective_budget is not None and projected_total > effective_budget:
        msg = f"Projected cart total ₹{projected_total} exceeds your budget limit of ₹{effective_budget}."
        details: dict[str, Any] = {
            "projected_total": projected_total,
            "max_budget": effective_budget,
        }
        if budget_note:
            msg = f"{msg} {budget_note}"
            details["note"] = budget_note
        raise BudgetExceededError(msg, details=details)

    # Apply mutations
    cart.restaurant_id = dish.restaurant_id
    cart.max_budget = new_cart_max_budget
    cart.extra_allergens = _persistable_extra_allergens(profile, cart, extra_allergens)

    if existing_item is not None:
        new_qty = int(existing_item.quantity) + qty
        if new_qty > MAX_ITEM_QUANTITY:
            raise CommerceError(
                code="INVALID_QUANTITY",
                message=f"Total quantity for this dish cannot exceed {MAX_ITEM_QUANTITY}.",
                status_code=400,
            )

    ins = _dialect_insert(db)(CartItem).values(
        id=str(uuid.uuid4()),
        cart_id=cart.id,
        dish_id=dish.id,
        quantity=qty,
    )
    upsert_stmt = ins.on_conflict_do_update(
        index_elements=["cart_id", "dish_id"],
        set_={"quantity": CartItem.__table__.c.quantity + qty},
    )
    try:
        db.execute(upsert_stmt)
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise CommerceError(
            code="INVALID_QUANTITY",
            message=f"Total quantity for this dish cannot exceed {MAX_ITEM_QUANTITY}.",
            status_code=400,
        ) from exc

    row_after = (
        db.query(CartItem)
        .filter(CartItem.cart_id == cart.id, CartItem.dish_id == dish.id)
        .first()
    )
    if row_after is not None and int(row_after.quantity) > MAX_ITEM_QUANTITY:
        db.rollback()
        raise CommerceError(
            code="INVALID_QUANTITY",
            message=f"Total quantity for this dish cannot exceed {MAX_ITEM_QUANTITY}.",
            status_code=400,
        )

    invalidate_active_previews(db, profile.user_id, now=eval_now)
    db.commit()
    result = view_cart(db, profile, now=eval_now)
    if budget_note:
        result["note"] = budget_note
    return result


def update_cart_item(
    db: Session,
    profile: Profile,
    dish_id: str,
    quantity: int,
    *,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Update quantity for an existing cart item (0 removes the item)."""
    qty = _validate_non_negative_int(quantity, "quantity")
    eval_now = get_now(now)

    cart = get_or_create_cart(db, profile.user_id)
    bind = db.get_bind()
    if bind is not None and bind.dialect.name != "sqlite":
        locked_cart = (
            db.query(Cart).filter(Cart.id == cart.id).with_for_update().first()
        )
        if locked_cart is not None:
            cart = locked_cart
    item = (
        db.query(CartItem)
        .filter(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id)
        .first()
    )
    if item is None:
        raise NotFoundError(f"Dish '{dish_id}' is not in your cart.", code="CART_ITEM_NOT_FOUND")

    if qty == 0:
        db.delete(item)
        db.flush()
        remaining = db.query(CartItem).filter(CartItem.cart_id == cart.id).count()
        if remaining == 0:
            cart.restaurant_id = None
            cart.max_budget = None
            cart.extra_allergens = []
        invalidate_active_previews(db, profile.user_id, now=eval_now)
        db.commit()
        return view_cart(db, profile, now=eval_now)

    dish = db.query(Dish).filter(Dish.id == dish_id).first()
    if dish is None:
        raise NotFoundError(f"Dish '{dish_id}' not found.", code="DISH_NOT_FOUND")

    restaurant = db.query(Restaurant).filter(Restaurant.id == dish.restaurant_id).first()
    if restaurant is None:
        raise NotFoundError(
            f"Restaurant '{dish.restaurant_id}' not found.",
            code="RESTAURANT_NOT_FOUND",
        )

    if restaurant.city.strip().lower() != profile.city.strip().lower():
        raise CommerceError(
            code="OUTSIDE_DELIVERY_CITY",
            message=f"{restaurant.name} is in {restaurant.city}, outside your profile city ({profile.city}).",
            status_code=422,
            details={"restaurant_city": restaurant.city, "profile_city": profile.city},
        )

    if not is_restaurant_open(bool(restaurant.is_open), restaurant.open_hours, now=eval_now):
        raise RestaurantClosedError(
            f"{restaurant.name} is currently closed (hours: {restaurant.open_hours}).",
            details={"restaurant_id": restaurant.id, "open_hours": restaurant.open_hours},
        )

    effective_allergens = _effective_allergens(profile, cart)
    if not is_dish_safe_for_user(dish, profile.diet, effective_allergens):
        log_event(
            "safety_rejection",
            code="SAFETY_VIOLATION",
            user_id=profile.user_id,
            dish_id=dish.id,
        )
        raise SafetyError(
            f"Dish '{sanitize_dish_name(dish.name)}' is not safe for your diet ({profile.diet}) or excluded allergens.",
            details={"dish_id": dish.id},
        )

    all_items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
    dish_map = {
        d.id: d
        for d in db.query(Dish).filter(Dish.id.in_([i.dish_id for i in all_items])).all()
    }
    projected_total = 0
    for ci in all_items:
        d = dish_map.get(ci.dish_id)
        if d is None:
            continue
        ci_qty = qty if ci.dish_id == dish_id else int(ci.quantity)
        projected_total += int(d.price) * ci_qty

    effective_budget = _effective_cart_budget(profile, cart)
    if effective_budget is not None and projected_total > effective_budget:
        raise BudgetExceededError(
            f"Projected cart total ₹{projected_total} exceeds your budget limit of ₹{effective_budget}.",
            details={"projected_total": projected_total, "max_budget": effective_budget},
        )

    item.quantity = qty
    invalidate_active_previews(db, profile.user_id, now=eval_now)
    db.commit()
    return view_cart(db, profile, now=eval_now)


def clear_cart(
    db: Session,
    profile: Profile,
    *,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Remove all items from the cart and reset restaurant/budget/extra allergen constraints."""
    cart = get_or_create_cart(db, profile.user_id)
    bind = db.get_bind()
    if bind is not None and bind.dialect.name != "sqlite":
        locked_cart = (
            db.query(Cart).filter(Cart.id == cart.id).with_for_update().first()
        )
        if locked_cart is not None:
            cart = locked_cart
    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete(synchronize_session=False)
    cart.restaurant_id = None
    cart.max_budget = None
    cart.extra_allergens = []
    invalidate_active_previews(db, profile.user_id, now=now)
    db.commit()
    return view_cart(db, profile, now=now)


def _validate_cart_items_for_checkout(
    db: Session,
    profile: Profile,
    cart: Cart,
    eval_now: datetime,
) -> tuple[Restaurant, list[CartItem], dict[str, Dish], int]:
    cart_items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
    if not cart_items or not cart.restaurant_id:
        raise EmptyCartError("Your cart is empty.")

    restaurant = db.query(Restaurant).filter(Restaurant.id == cart.restaurant_id).first()
    if restaurant is None:
        raise NotFoundError(
            f"Restaurant '{cart.restaurant_id}' not found.",
            code="RESTAURANT_NOT_FOUND",
        )

    if restaurant.city.strip().lower() != profile.city.strip().lower():
        raise CommerceError(
            code="OUTSIDE_DELIVERY_CITY",
            message=f"{restaurant.name} is in {restaurant.city}, outside your profile city ({profile.city}).",
            status_code=422,
            details={"restaurant_city": restaurant.city, "profile_city": profile.city},
        )

    if not is_restaurant_open(bool(restaurant.is_open), restaurant.open_hours, now=eval_now):
        raise RestaurantClosedError(
            f"{restaurant.name} is currently closed (hours: {restaurant.open_hours}).",
            details={"restaurant_id": restaurant.id, "open_hours": restaurant.open_hours},
        )

    dish_ids = [ci.dish_id for ci in cart_items]
    dishes_by_id = {d.id: d for d in db.query(Dish).filter(Dish.id.in_(dish_ids)).all()}
    effective_allergens = _effective_allergens(profile, cart)

    total = 0
    for ci in cart_items:
        dish = dishes_by_id.get(ci.dish_id)
        if dish is None:
            raise NotFoundError(f"Dish '{ci.dish_id}' not found.", code="DISH_NOT_FOUND")
        if dish.restaurant_id != restaurant.id:
            raise CommerceError(
                code="DIFFERENT_RESTAURANT",
                message="Cart contains items from multiple restaurants.",
                status_code=409,
            )
        if not is_dish_safe_for_user(dish, profile.diet, effective_allergens):
            raise SafetyError(
                f"Dish '{sanitize_dish_name(dish.name)}' is no longer safe for your diet ({profile.diet}) or excluded allergens.",
                details={"dish_id": dish.id},
            )
        total += int(dish.price) * int(ci.quantity)

    effective_budget = _effective_cart_budget(profile, cart)
    if effective_budget is not None and total > effective_budget:
        raise BudgetExceededError(
            f"Cart total ₹{total} exceeds your budget limit of ₹{effective_budget}.",
            details={"total": total, "max_budget": effective_budget},
        )

    return restaurant, cart_items, dishes_by_id, total


def preview_order(
    db: Session,
    profile: Profile,
    *,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Validate the cart and persist a short-lived order confirmation preview."""
    eval_now = get_now(now)
    now_utc = eval_now.astimezone(timezone.utc)
    cart = get_or_create_cart(db, profile.user_id)
    bind = db.get_bind()
    if bind is not None and bind.dialect.name != "sqlite":
        locked_cart = (
            db.query(Cart).filter(Cart.id == cart.id).with_for_update().first()
        )
        if locked_cart is not None:
            cart = locked_cart

    restaurant, cart_items, dishes_by_id, total = _validate_cart_items_for_checkout(
        db, profile, cart, eval_now
    )

    max_prep = max(int(dishes_by_id[ci.dish_id].prep_minutes) for ci in cart_items)
    eta_minutes = _compute_order_eta(max_prep, profile, restaurant)
    address = _resolve_address(profile)
    is_high_value = total > HIGH_VALUE_THRESHOLD
    expires_at = now_utc + timedelta(minutes=PREVIEW_TTL_MINUTES)

    warnings: list[str] = []
    if profile.default_budget is not None and total > profile.default_budget:
        warnings.append(
            f"Order total ₹{total} exceeds your default budget of ₹{profile.default_budget}."
        )
    if is_high_value:
        warnings.append(
            f"High-value order (above ₹{HIGH_VALUE_THRESHOLD}): explicit confirmation is required to place this order."
        )

    serialized_items = _serialize_cart_items(cart_items, dishes_by_id)
    cart_snapshot = {
        "restaurant_id": restaurant.id,
        "items": sorted(
            [{"dish_id": ci.dish_id, "quantity": int(ci.quantity)} for ci in cart_items],
            key=lambda entry: entry["dish_id"],
        ),
        "total": total,
    }

    preview = Preview(
        user_id=profile.user_id,
        cart_snapshot=cart_snapshot,
        total=total,
        eta_minutes=eta_minutes,
        address=address,
        expires_at=expires_at,
        used=False,
        is_high_value=is_high_value,
    )
    db.add(preview)
    db.commit()
    db.refresh(preview)

    return {
        "confirmation_id": preview.id,
        "user_id": profile.user_id,
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "items": serialized_items,
        "total": total,
        "eta_minutes": eta_minutes,
        "address": address,
        "expires_at": _ensure_utc(preview.expires_at).isoformat(),
        "is_high_value": is_high_value,
        "requires_high_value_confirm": is_high_value,
        "warnings": warnings,
    }


def place_order(
    db: Session,
    profile: Profile,
    confirmation_id: str,
    *,
    confirm_high_value: bool = False,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Atomically place an order from a valid, unexpired, matching confirmation preview."""
    eval_now = get_now(now)
    now_utc = eval_now.astimezone(timezone.utc)

    preview = (
        db.query(Preview)
        .filter(Preview.id == confirmation_id, Preview.user_id == profile.user_id)
        .first()
    )
    if preview is None:
        log_event(
            "confirmation_rejected",
            code="INVALID_CONFIRMATION",
            user_id=profile.user_id,
            confirmation_id=confirmation_id,
        )
        raise InvalidConfirmationError("Invalid confirmation ID.")
    if preview.used:
        log_event(
            "confirmation_rejected",
            code="INVALID_CONFIRMATION",
            reason="already_used",
            user_id=profile.user_id,
            confirmation_id=confirmation_id,
        )
        raise InvalidConfirmationError("This confirmation has already been used.")
    if _ensure_utc(preview.expires_at) <= now_utc:
        log_event(
            "confirmation_rejected",
            code="INVALID_CONFIRMATION",
            reason="expired",
            user_id=profile.user_id,
            confirmation_id=confirmation_id,
        )
        raise InvalidConfirmationError("This confirmation has expired or been invalidated.")

    cart = get_or_create_cart(db, profile.user_id)
    bind = db.get_bind()
    if bind is not None and bind.dialect.name != "sqlite":
        locked_cart = (
            db.query(Cart).filter(Cart.id == cart.id).with_for_update().first()
        )
        if locked_cart is not None:
            cart = locked_cart
    restaurant, cart_items, dishes_by_id, current_total = _validate_cart_items_for_checkout(
        db, profile, cart, eval_now
    )

    snapshot = preview.cart_snapshot or {}
    expected_rest_id = snapshot.get("restaurant_id")
    expected_items = sorted(
        [(x.get("dish_id"), int(x.get("quantity", 0))) for x in snapshot.get("items", [])],
        key=lambda pair: str(pair[0]),
    )
    current_items = sorted(
        [(ci.dish_id, int(ci.quantity)) for ci in cart_items],
        key=lambda pair: pair[0],
    )
    current_address = _resolve_address(profile)

    if (
        restaurant.id != expected_rest_id
        or current_items != expected_items
        or current_total != int(preview.total)
        or current_address != preview.address
    ):
        raise InvalidConfirmationError(
            "Confirmation is stale because your cart or delivery address changed. Please preview your order again."
        )

    is_high_value = bool(preview.is_high_value) or current_total > HIGH_VALUE_THRESHOLD
    if is_high_value and confirm_high_value is not True:
        raise HighValueConfirmationRequiredError(
            f"Order total ₹{current_total} exceeds ₹{HIGH_VALUE_THRESHOLD}. Set confirm_high_value=True to place this order.",
            details={"total": current_total, "threshold": HIGH_VALUE_THRESHOLD},
        )

    # Atomically claim the preview within this transaction.
    result = db.execute(
        update(Preview)
        .where(
            Preview.id == preview.id,
            Preview.user_id == profile.user_id,
            Preview.used.is_(False),
            Preview.expires_at > now_utc,
        )
        .values(used=True)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        raise InvalidConfirmationError("This confirmation has already been used or expired.")

    serialized_items = _serialize_cart_items(cart_items, dishes_by_id)
    order = Order(
        user_id=profile.user_id,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        items_snapshot=serialized_items,
        total=current_total,
        eta_minutes=int(preview.eta_minutes),
        address=current_address,
        placed_at=now_utc,
        cancelled_at=None,
    )
    db.add(order)
    db.flush()

    for ci in cart_items:
        dish = dishes_by_id[ci.dish_id]
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=dish.id,
                dish_name=sanitize_dish_name(dish.name),
                quantity=int(ci.quantity),
                unit_price=int(dish.price),
            )
        )

    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete(synchronize_session=False)
    cart.restaurant_id = None
    cart.max_budget = None
    cart.extra_allergens = []

    db.commit()
    db.refresh(order)
    log_event(
        "confirmation_used",
        user_id=profile.user_id,
        confirmation_id=preview.id,
        order_id=order.id,
    )
    log_event(
        "order_placed",
        user_id=profile.user_id,
        order_id=order.id,
        restaurant_id=restaurant.id,
        total=current_total,
    )
    return _serialize_order(order, now=eval_now)


def derive_order_status(order: Order, *, now: datetime | str | None = None) -> str:
    """Derive order lifecycle status from cancellation state and elapsed time."""
    if order.cancelled_at is not None:
        return "CANCELLED"
    now_utc = get_now(now).astimezone(timezone.utc)
    placed_utc = _ensure_utc(order.placed_at)
    elapsed_minutes = (now_utc - placed_utc).total_seconds() / 60.0
    if elapsed_minutes < 2:
        return "PLACED"
    if elapsed_minutes < 5:
        return "ACCEPTED"
    if elapsed_minutes < 15:
        return "PREPARING"
    if elapsed_minutes < max(int(order.eta_minutes), 15):
        return "OUT_FOR_DELIVERY"
    return "DELIVERED"


def list_orders(
    db: Session,
    profile: Profile,
    *,
    now: datetime | str | None = None,
) -> list[dict[str, Any]]:
    """Return the user's own orders, newest first."""
    orders = (
        db.query(Order)
        .filter(Order.user_id == profile.user_id)
        .order_by(Order.placed_at.desc(), Order.id.desc())
        .all()
    )
    return [_serialize_order(order, now=now) for order in orders]


def track_order(
    db: Session,
    profile: Profile,
    order_id: str,
    *,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Return a single order belonging to the user."""
    order = (
        db.query(Order)
        .filter(Order.id == order_id, Order.user_id == profile.user_id)
        .first()
    )
    if order is None:
        raise NotFoundError(f"Order '{order_id}' not found.", code="ORDER_NOT_FOUND")
    return _serialize_order(order, now=now)


def cancel_order(
    db: Session,
    profile: Profile,
    order_id: str,
    *,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Cancel an order belonging to the user if it has not yet reached PREPARING."""
    eval_now = get_now(now)
    order = (
        db.query(Order)
        .filter(Order.id == order_id, Order.user_id == profile.user_id)
        .first()
    )
    if order is None:
        raise NotFoundError(f"Order '{order_id}' not found.", code="ORDER_NOT_FOUND")

    current_status = derive_order_status(order, now=eval_now)
    if current_status not in {"PLACED", "ACCEPTED"}:
        raise CancelNotAllowedError(
            f"Order cannot be cancelled while status is {current_status}.",
            details={"order_id": order.id, "status": current_status},
        )

    order.cancelled_at = eval_now.astimezone(timezone.utc)
    db.commit()
    db.refresh(order)
    log_event(
        "order_cancelled",
        user_id=profile.user_id,
        order_id=order.id,
    )
    return _serialize_order(order, now=eval_now)
