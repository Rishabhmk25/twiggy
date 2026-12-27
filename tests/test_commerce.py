"""Comprehensive tests for backend/app/services/commerce.py and backend/app/api/commerce.py."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.models import Preview
from backend.app.services.commerce import (
    HIGH_VALUE_THRESHOLD,
    PREVIEW_TTL_MINUTES,
    BudgetExceededError,
    CancelNotAllowedError,
    CommerceError,
    EmptyCartError,
    HighValueConfirmationRequiredError,
    InvalidConfirmationError,
    NotFoundError,
    RestaurantClosedError,
    SafetyError,
    add_to_cart,
    cancel_order,
    clear_cart,
    derive_order_status,
    get_or_create_cart,
    invalidate_active_previews,
    list_orders,
    place_order,
    preview_order,
    track_order,
    update_cart_item,
    view_cart,
)

IST = ZoneInfo("Asia/Kolkata")


# ---------------------------------------------------------------------------
# Allergen safety
# ---------------------------------------------------------------------------


def test_allergen_aliases_block_peanut_and_tree_nut(db_session: Session, make_user):
    """Plural/alias user allergens ('peanuts', 'nuts') must block canonical dataset values ('peanut', 'tree_nut')."""
    _user, profile, _tok = make_user(diet="nonveg", allergens=["peanuts", "nuts"])
    now = datetime(2026, 12, 22, 13, 0, tzinfo=IST)

    # D1668 = Kung Pao Chicken (Regular) with ['peanut', 'soy']
    with pytest.raises(SafetyError):
        add_to_cart(db_session, profile, "D1668", quantity=1, now=now)

    # D0769 = Rasmalai (Large) with ['dairy', 'tree_nut']
    with pytest.raises(SafetyError):
        add_to_cart(db_session, profile, "D0769", quantity=1, now=now)


def test_hidden_egg_in_brownie_blocked_for_egg_allergy(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="egg", allergens=["egg"])
    with pytest.raises(SafetyError):
        # D0159: Chocolate Brownie (Regular), veg_type='egg', allergens=['egg', 'gluten', 'dairy']
        add_to_cart(db_session, profile, "D0159", 1, now=fixed_now)


def test_hidden_egg_in_nonveg_kathi_roll_blocked_for_egg_allergy(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(city="Pune", diet="nonveg", allergens=["egg"])
    with pytest.raises(SafetyError):
        # D0114: Chicken Kathi Roll (Large), veg_type='nonveg', allergens=['gluten', 'egg']
        add_to_cart(db_session, profile, "D0114", 1, now=fixed_now)


def test_extra_allergens_persist_and_never_loosen_profile(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="veg", allergens=["gluten"])
    # D0005: Idli Sambar (veg, jain_friendly=True, allergens=[])
    cart = add_to_cart(
        db_session,
        profile,
        "D0005",
        1,
        extra_allergens=["Tree_Nut", "gluten"],
        now=fixed_now,
    )
    # Only non-profile allergen is persisted in extra_allergens, normalized lowercase.
    assert cart["extra_allergens"] == ["tree_nut"]

    # Adding D0003 (Rava Upma: allergens=['gluten', 'tree_nut']) fails even without passing extra_allergens again.
    with pytest.raises(SafetyError):
        add_to_cart(db_session, profile, "D0003", 1, now=fixed_now)

    # Passing empty extra_allergens does NOT clear previously persisted extra_allergens or profile allergens.
    with pytest.raises(SafetyError):
        add_to_cart(db_session, profile, "D0003", 1, extra_allergens=[], now=fixed_now)


# ---------------------------------------------------------------------------
# Diet safety
# ---------------------------------------------------------------------------


def test_diet_enforcement_jain_veg_egg_nonveg_and_unknown_fails_closed(
    db_session: Session, make_user, fixed_now
):
    # jain: allows D0005 (jain_friendly=True), rejects D0001 (veg but jain_friendly=False) and D0002 (nonveg)
    _u1, jain, _t1 = make_user(diet="jain")
    add_to_cart(db_session, jain, "D0005", 1, now=fixed_now)
    with pytest.raises(SafetyError):
        add_to_cart(db_session, jain, "D0001", 1, now=fixed_now)
    with pytest.raises(SafetyError):
        add_to_cart(db_session, jain, "D0002", 1, now=fixed_now)

    # veg: allows D0001 (veg), rejects D0159 (egg) and D0002 (nonveg)
    _u2, veg, _t2 = make_user(diet="veg")
    add_to_cart(db_session, veg, "D0001", 1, now=fixed_now)
    with pytest.raises(SafetyError):
        add_to_cart(db_session, veg, "D0159", 1, now=fixed_now)
    with pytest.raises(SafetyError):
        add_to_cart(db_session, veg, "D0002", 1, now=fixed_now)

    # egg: allows D0159 (egg), rejects D0002 (nonveg)
    _u3, egg, _t3 = make_user(diet="egg")
    add_to_cart(db_session, egg, "D0159", 1, now=fixed_now)
    with pytest.raises(SafetyError):
        add_to_cart(db_session, egg, "D0002", 1, now=fixed_now)

    # nonveg: allows D0002 (nonveg)
    _u4, nonveg, _t4 = make_user(diet="nonveg")
    cart = add_to_cart(db_session, nonveg, "D0002", 1, now=fixed_now)
    assert cart["total"] == 286

    # unknown diet fails closed
    nonveg.diet = "pescatarian"
    db_session.commit()
    with pytest.raises(SafetyError):
        add_to_cart(db_session, nonveg, "D0005", 1, now=fixed_now)


def test_diet_eggetarian_alias_matches_egg_rules(
    db_session: Session, client, make_user, fixed_now
):
    from backend.app.services.auth import normalize_diet

    assert normalize_diet("eggetarian") == "egg"
    assert normalize_diet(" Eggetarian ") == "egg"

    resp = client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "eggetarian", "allergens": []},
    )
    assert resp.status_code == 201
    assert resp.json()["profile"]["diet"] == "egg"

    # Also verify direct DB profile with raw diet="eggetarian" follows egg rules.
    _u, profile, _t = make_user(diet="veg")
    profile.diet = "eggetarian"
    db_session.commit()
    add_to_cart(db_session, profile, "D0159", 1, now=fixed_now)
    with pytest.raises(SafetyError):
        add_to_cart(db_session, profile, "D0002", 1, now=fixed_now)


# ---------------------------------------------------------------------------
# Budget checks
# ---------------------------------------------------------------------------


def test_cart_max_budget_hard_block_and_cannot_loosen(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="veg")
    # D0005 costs 286
    cart = add_to_cart(db_session, profile, "D0005", 1, max_budget=400, now=fixed_now)
    assert cart["max_budget"] == 400

    # Passing a looser budget (1000) keeps strictest limit (400).
    with pytest.raises(BudgetExceededError):
        add_to_cart(db_session, profile, "D0005", 1, max_budget=1000, now=fixed_now)

    # Confirm max_budget is still 400 after failed attempt.
    current = view_cart(db_session, profile, now=fixed_now)
    assert current["max_budget"] == 400
    assert current["total"] == 286

    # Updating quantity above max_budget also blocked.
    with pytest.raises(BudgetExceededError):
        update_cart_item(db_session, profile, "D0005", 2, now=fixed_now)


def test_ignored_higher_max_budget_adds_note_and_leaves_cart_unchanged_on_reject(
    db_session: Session, make_user, fixed_now
):
    _u, profile, _t = make_user(diet="veg")
    # D0005 costs 286; lock cart limit to 600.
    cart = add_to_cart(db_session, profile, "D0005", 1, max_budget=600, now=fixed_now)
    assert cart["max_budget"] == 600
    assert cart["total"] == 286
    assert cart["items"][0]["quantity"] == 1
    assert "note" not in cart

    # Successful add with higher max_budget=1000 (572 <= 600): limit stays 600 and note is included.
    cart2 = add_to_cart(db_session, profile, "D0005", 1, max_budget=1000, now=fixed_now)
    assert cart2["max_budget"] == 600
    assert cart2["total"] == 572
    assert cart2["items"][0]["quantity"] == 2
    assert "600" in cart2["note"]
    assert "clear the cart" in cart2["note"].lower()

    # Rejected add with higher max_budget=5000 (858 > 600): BUDGET_EXCEEDED includes note,
    # and quantity, total, and limit stay completely unchanged.
    with pytest.raises(BudgetExceededError) as exc_info:
        add_to_cart(db_session, profile, "D0005", 1, max_budget=5000, now=fixed_now)
    assert "600" in exc_info.value.message
    assert "clear the cart" in exc_info.value.message.lower()

    after = view_cart(db_session, profile, now=fixed_now)
    assert after["items"][0]["quantity"] == 2
    assert after["total"] == 572
    assert after["max_budget"] == 600


def test_db_quantity_constraints_prevent_overflow(db_session: Session, make_user, fixed_now):
    from sqlalchemy.exc import IntegrityError
    from backend.app.models import CartItem, Order, OrderItem
    from backend.app.services.commerce import get_or_create_cart

    _u, profile, _t = make_user(diet="veg")
    cart = get_or_create_cart(db_session, profile.user_id)

    # Direct CartItem quantity > 99 rejected by DB CheckConstraint
    db_session.add(CartItem(cart_id=cart.id, dish_id="D0005", quantity=100))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    # Direct OrderItem quantity > 99 or <= 0 rejected by DB CheckConstraint
    order = Order(
        user_id=profile.user_id,
        restaurant_id="R001",
        restaurant_name="Test",
        items_snapshot=[],
        total=0,
        eta_minutes=15,
    )
    db_session.add(order)
    db_session.flush()

    db_session.add(
        OrderItem(order_id=order.id, dish_id="D0005", dish_name="Idli", quantity=100, unit_price=100)
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    # Service-level overflow (99 + 1) cleanly raises 400 INVALID_QUANTITY and leaves cart at 99
    add_to_cart(db_session, profile, "D0005", 99, now=fixed_now)
    with pytest.raises(CommerceError) as exc_info:
        add_to_cart(db_session, profile, "D0005", 1, now=fixed_now)
    assert exc_info.value.code == "INVALID_QUANTITY"
    assert exc_info.value.status_code == 400
    assert view_cart(db_session, profile, now=fixed_now)["items"][0]["quantity"] == 99


def test_profile_default_budget_enforced_and_explicit_max_budget_replaces_then_tightens(
    db_session: Session, make_user, fixed_now
):
    _u, profile, _t = make_user(diet="veg", default_budget=200)
    # D0005 costs 286 (> 200 default_budget) — blocked at add_to_cart.
    with pytest.raises(BudgetExceededError):
        add_to_cart(db_session, profile, "D0005", 1, now=fixed_now)

    # First explicit max_budget replaces profile.default_budget for this cart.
    cart = add_to_cart(db_session, profile, "D0005", 1, max_budget=600, now=fixed_now)
    assert cart["max_budget"] == 600

    # Explicit max_budget can only be tightened until cart is cleared.
    cart = add_to_cart(db_session, profile, "D0005", 1, max_budget=580, now=fixed_now)
    assert cart["max_budget"] == 580
    assert cart["total"] == 572
    with pytest.raises(BudgetExceededError):
        add_to_cart(db_session, profile, "D0005", 1, max_budget=1000, now=fixed_now)
    assert view_cart(db_session, profile, now=fixed_now)["max_budget"] == 580

    # Profile default_budget is also enforced at update, preview, and place when no explicit cap is set.
    clear_cart(db_session, profile, now=fixed_now)
    profile.default_budget = 400
    db_session.commit()
    add_to_cart(db_session, profile, "D0005", 1, now=fixed_now)
    with pytest.raises(BudgetExceededError):
        update_cart_item(db_session, profile, "D0005", 2, now=fixed_now)

    preview = preview_order(db_session, profile, now=fixed_now)
    assert preview["total"] == 286

    # Lowering profile.default_budget below cart total blocks both preview and place.
    profile.default_budget = 200
    db_session.commit()
    with pytest.raises(BudgetExceededError):
        preview_order(db_session, profile, now=fixed_now)
    with pytest.raises(BudgetExceededError):
        place_order(db_session, profile, preview["confirmation_id"], now=fixed_now)


# ---------------------------------------------------------------------------
# Restaurant hours / closed restaurants
# ---------------------------------------------------------------------------


def test_closed_restaurant_r013_rejected(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="veg")
    # R013 has is_open=False even at 13:00 IST
    with pytest.raises(RestaurantClosedError):
        add_to_cart(db_session, profile, "D0301", 1, now=fixed_now)


def test_outside_hours_rejected(db_session: Session, make_user):
    _u, profile, _t = make_user(diet="veg")
    # R001 is open 10:00-23:00 IST
    early = datetime(2026, 6, 15, 8, 30, 0, tzinfo=IST)
    with pytest.raises(RestaurantClosedError):
        add_to_cart(db_session, profile, "D0005", 1, now=early)


def test_overnight_hours_ist(db_session: Session, make_user):
    _u, profile, _t = make_user(city="Hyderabad", diet="veg")
    # R010 is open 18:00-02:00 IST; D0226 is veg Medu Vada (₹272)
    late_night = datetime(2026, 6, 15, 1, 15, 0, tzinfo=IST)
    cart = add_to_cart(db_session, profile, "D0226", 1, now=late_night)
    assert cart["restaurant_id"] == "R010"

    afternoon = datetime(2026, 6, 15, 15, 0, 0, tzinfo=IST)
    with pytest.raises(RestaurantClosedError):
        add_to_cart(db_session, profile, "D0226", 1, now=afternoon)


# ---------------------------------------------------------------------------
# Single restaurant per cart & quantity validation
# ---------------------------------------------------------------------------


def test_one_restaurant_per_cart_and_clear_resets(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="veg")
    add_to_cart(db_session, profile, "D0005", 1, now=fixed_now)  # R001

    with pytest.raises(CommerceError) as exc_info:
        add_to_cart(db_session, profile, "D0151", 1, now=fixed_now)  # R007 (Bengaluru)
    assert exc_info.value.code == "DIFFERENT_RESTAURANT"
    assert exc_info.value.status_code == 409

    # Removing the only item via quantity=0 clears restaurant_id so switching works.
    cart = update_cart_item(db_session, profile, "D0005", 0, now=fixed_now)
    assert cart["is_empty"] is True
    assert cart["restaurant_id"] is None

    cart2 = add_to_cart(db_session, profile, "D0151", 1, now=fixed_now)
    assert cart2["restaurant_id"] == "R007"

    cleared = clear_cart(db_session, profile, now=fixed_now)
    assert cleared["is_empty"] is True
    assert cleared["max_budget"] is None
    assert cleared["extra_allergens"] == []


def test_update_cart_item_qty_zero_clears_cart_limits(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="veg")
    cart = add_to_cart(
        db_session,
        profile,
        "D0005",
        1,
        extra_allergens=["sesame"],
        max_budget=400,
        now=fixed_now,
    )
    assert cart["max_budget"] == 400
    assert cart["extra_allergens"] == ["sesame"]

    emptied = update_cart_item(db_session, profile, "D0005", 0, now=fixed_now)
    assert emptied["is_empty"] is True
    assert emptied["restaurant_id"] is None
    assert emptied["max_budget"] is None
    assert emptied["extra_allergens"] == []


def test_unrecognized_allergen_checks_full_dish_name():
    from types import SimpleNamespace
    from backend.app.services.search import is_dish_safe_for_user

    long_name = ("Classic Chef Special Roasted Vegetable Platter With Herbs " * 2) + "Sesame"
    assert len(long_name) > 80
    dish = SimpleNamespace(
        name=long_name,
        veg_type="veg",
        jain_friendly=False,
        allergens=[],
    )
    assert is_dish_safe_for_user(dish, "veg", ["sesame"]) is False


@pytest.mark.parametrize("bad_qty", [0, -1, True, False, 1.5, "2"])
def test_add_to_cart_rejects_invalid_quantities(db_session: Session, make_user, fixed_now, bad_qty):
    _u, profile, _t = make_user(diet="veg")
    with pytest.raises(CommerceError) as exc_info:
        add_to_cart(db_session, profile, "D0005", bad_qty, now=fixed_now)  # type: ignore[arg-type]
    assert exc_info.value.code == "INVALID_QUANTITY"


@pytest.mark.parametrize("bad_qty", [-1, True, False, 2.5])
def test_update_cart_item_rejects_invalid_quantities(db_session: Session, make_user, fixed_now, bad_qty):
    _u, profile, _t = make_user(diet="veg")
    add_to_cart(db_session, profile, "D0005", 1, now=fixed_now)
    with pytest.raises(CommerceError) as exc_info:
        update_cart_item(db_session, profile, "D0005", bad_qty, now=fixed_now)  # type: ignore[arg-type]
    assert exc_info.value.code == "INVALID_QUANTITY"


def test_empty_cart_preview_rejected(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="veg")
    with pytest.raises(EmptyCartError):
        preview_order(db_session, profile, now=fixed_now)


# ---------------------------------------------------------------------------
# Previews: expiry, invalidation, reuse, high-value
# ---------------------------------------------------------------------------


def test_preview_expiry_and_invalidation(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="veg")
    add_to_cart(db_session, profile, "D0005", 1, now=fixed_now)
    preview = preview_order(db_session, profile, now=fixed_now)
    cid = preview["confirmation_id"]

    # Expired after PREVIEW_TTL_MINUTES (10 min)
    after_ttl = fixed_now + timedelta(minutes=PREVIEW_TTL_MINUTES + 1)
    with pytest.raises(InvalidConfirmationError):
        place_order(db_session, profile, cid, now=after_ttl)

    # New preview invalidated by cart edit
    preview2 = preview_order(db_session, profile, now=fixed_now)
    cid2 = preview2["confirmation_id"]
    add_to_cart(db_session, profile, "D0006", 1, now=fixed_now)
    with pytest.raises(InvalidConfirmationError):
        place_order(db_session, profile, cid2, now=fixed_now)

    # Used flag must still be False for invalidated previews
    row2 = db_session.query(Preview).filter(Preview.id == cid2).first()
    assert row2 is not None
    assert row2.used is False


def test_preview_stale_after_address_change(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="veg", address="Old Address")
    add_to_cart(db_session, profile, "D0005", 1, now=fixed_now)
    preview = preview_order(db_session, profile, now=fixed_now)

    profile.address = "New Address"
    db_session.commit()

    with pytest.raises(InvalidConfirmationError):
        place_order(db_session, profile, preview["confirmation_id"], now=fixed_now)


def test_invalidate_active_previews_helper(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="veg")
    add_to_cart(db_session, profile, "D0005", 1, now=fixed_now)
    preview_order(db_session, profile, now=fixed_now)
    preview_order(db_session, profile, now=fixed_now)

    count = invalidate_active_previews(db_session, profile.user_id, now=fixed_now)
    db_session.commit()
    assert count == 2


def test_preview_claim_update_rejects_expired_preview_after_initial_check(
    db_session: Session, make_user, fixed_now, monkeypatch
):
    from datetime import timedelta, timezone
    from backend.app.services import commerce as commerce_mod

    _u, profile, _t = make_user(diet="veg")
    add_to_cart(db_session, profile, "D0005", 1, now=fixed_now)
    preview = preview_order(db_session, profile, now=fixed_now)
    cid = preview["confirmation_id"]

    orig_validate = commerce_mod._validate_cart_items_for_checkout

    def expire_during_validation(db, prof, cart, eval_now):
        # Simulate concurrent invalidation/expiry after line 786 check, before UPDATE.
        row = db.query(Preview).filter(Preview.id == cid).one()
        row.expires_at = eval_now.astimezone(timezone.utc) - timedelta(seconds=1)
        db.flush()
        return orig_validate(db, prof, cart, eval_now)

    monkeypatch.setattr(commerce_mod, "_validate_cart_items_for_checkout", expire_during_validation)

    with pytest.raises(InvalidConfirmationError):
        place_order(db_session, profile, cid, now=fixed_now)
    assert list_orders(db_session, profile, now=fixed_now) == []


def test_cross_city_restaurant_refused(db_session: Session, make_user, fixed_now):
    # D0114 is in Pune; user is in Bengaluru
    _u, blr, _t = make_user(city="Bengaluru", diet="nonveg")
    with pytest.raises(CommerceError) as exc_info:
        add_to_cart(db_session, blr, "D0114", 1, now=fixed_now)
    assert exc_info.value.code == "OUTSIDE_DELIVERY_CITY"

    # Also enforced on preview/place if profile city changes after adding to cart.
    add_to_cart(db_session, blr, "D0005", 1, now=fixed_now)
    blr.city = "Delhi"
    db_session.commit()
    with pytest.raises(CommerceError) as exc_info2:
        preview_order(db_session, blr, now=fixed_now)
    assert exc_info2.value.code == "OUTSIDE_DELIVERY_CITY"


def test_used_preview_cannot_be_reused(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="veg")
    add_to_cart(db_session, profile, "D0005", 1, now=fixed_now)
    preview = preview_order(db_session, profile, now=fixed_now)
    cid = preview["confirmation_id"]

    order = place_order(db_session, profile, cid, now=fixed_now)
    assert order["status"] == "PLACED"
    assert order["total"] == 286

    # Cart is cleared after placement.
    assert view_cart(db_session, profile, now=fixed_now)["is_empty"] is True

    # Reusing the same confirmation_id fails.
    with pytest.raises(InvalidConfirmationError):
        place_order(db_session, profile, cid, now=fixed_now)


def test_high_value_order_requires_explicit_confirmation(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="veg")
    # D0005 = 286; 8 * 286 = 2288 > 2000
    add_to_cart(db_session, profile, "D0005", 8, now=fixed_now)
    preview = preview_order(db_session, profile, now=fixed_now)
    assert preview["total"] == 2288
    assert preview["total"] > HIGH_VALUE_THRESHOLD
    assert preview["is_high_value"] is True
    assert preview["requires_high_value_confirm"] is True

    # Without confirm_high_value=True: raises and does NOT mark preview used or create order.
    with pytest.raises(HighValueConfirmationRequiredError):
        place_order(db_session, profile, preview["confirmation_id"], now=fixed_now)

    row = db_session.query(Preview).filter(Preview.id == preview["confirmation_id"]).first()
    assert row is not None and row.used is False
    assert list_orders(db_session, profile, now=fixed_now) == []

    # With confirm_high_value=True: succeeds.
    order = place_order(
        db_session,
        profile,
        preview["confirmation_id"],
        confirm_high_value=True,
        now=fixed_now,
    )
    assert order["total"] == 2288
    assert order["status"] == "PLACED"


# ---------------------------------------------------------------------------
# Cross-user isolation
# ---------------------------------------------------------------------------


def test_cross_user_isolation(db_session: Session, make_user, fixed_now):
    _u1, p1, _t1 = make_user(diet="veg")
    _u2, p2, _t2 = make_user(diet="veg")

    add_to_cart(db_session, p1, "D0005", 1, now=fixed_now)
    preview = preview_order(db_session, p1, now=fixed_now)

    # User 2 cannot use User 1's confirmation_id.
    with pytest.raises(InvalidConfirmationError):
        place_order(db_session, p2, preview["confirmation_id"], now=fixed_now)

    order = place_order(db_session, p1, preview["confirmation_id"], now=fixed_now)

    # User 2 cannot track or cancel User 1's order.
    with pytest.raises(NotFoundError):
        track_order(db_session, p2, order["order_id"], now=fixed_now)
    with pytest.raises(NotFoundError):
        cancel_order(db_session, p2, order["order_id"], now=fixed_now)
    assert list_orders(db_session, p2, now=fixed_now) == []


# ---------------------------------------------------------------------------
# Order status progression & cancellation
# ---------------------------------------------------------------------------


def test_order_status_progression_and_cancellation(db_session: Session, make_user, fixed_now):
    _u, profile, _t = make_user(diet="veg")
    add_to_cart(db_session, profile, "D0005", 1, now=fixed_now)
    preview = preview_order(db_session, profile, now=fixed_now)
    placed = place_order(db_session, profile, preview["confirmation_id"], now=fixed_now)
    oid = placed["order_id"]
    eta = placed["eta_minutes"]

    assert track_order(db_session, profile, oid, now=fixed_now)["status"] == "PLACED"
    assert track_order(db_session, profile, oid, now=fixed_now + timedelta(minutes=2))["status"] == "ACCEPTED"
    assert track_order(db_session, profile, oid, now=fixed_now + timedelta(minutes=5))["status"] == "PREPARING"
    assert (
        track_order(db_session, profile, oid, now=fixed_now + timedelta(minutes=15))["status"]
        == "OUT_FOR_DELIVERY"
    )
    assert (
        track_order(db_session, profile, oid, now=fixed_now + timedelta(minutes=max(eta, 15)))["status"]
        == "DELIVERED"
    )

    # Cannot cancel once PREPARING (5 min).
    with pytest.raises(CancelNotAllowedError):
        cancel_order(db_session, profile, oid, now=fixed_now + timedelta(minutes=5))

    # Can cancel while ACCEPTED (3 min).
    cancelled = cancel_order(db_session, profile, oid, now=fixed_now + timedelta(minutes=3))
    assert cancelled["status"] == "CANCELLED"
    assert cancelled["cancelled_at"] is not None
    assert track_order(db_session, profile, oid, now=fixed_now + timedelta(minutes=60))["status"] == "CANCELLED"


# ---------------------------------------------------------------------------
# REST API smoke & error mapping
# ---------------------------------------------------------------------------


def test_rest_api_happy_path_and_error_mapping(client: TestClient, make_user, monkeypatch):
    # Pin get_now to mid-day IST for deterministic open-hours evaluation.
    monkeypatch.setattr("backend.app.config.settings.fixed_clock_iso", "2026-06-15T13:00:00+05:30")

    _u, _p, token = make_user(diet="veg", allergens=["egg"])
    headers = {"Authorization": f"Bearer {token}"}

    # Unauthenticated request rejected.
    assert client.get("/api/cart").status_code == 401

    # Add safe item
    r = client.post("/api/cart/items", json={"dish_id": "D0005", "quantity": 1}, headers=headers)
    assert r.status_code == 200
    assert r.json()["total"] == 286

    # Add unsafe brownie -> 422 structured error
    r_bad = client.post("/api/cart/items", json={"dish_id": "D0159", "quantity": 1}, headers=headers)
    assert r_bad.status_code == 422
    assert r_bad.json()["detail"]["code"] == "SAFETY_VIOLATION"

    # Update quantity
    r_patch = client.patch("/api/cart/items/D0005", json={"quantity": 2}, headers=headers)
    assert r_patch.status_code == 200
    assert r_patch.json()["total"] == 572

    # Preview
    r_prev = client.post("/api/cart/preview", headers=headers)
    assert r_prev.status_code == 200
    cid = r_prev.json()["confirmation_id"]

    # Place order
    r_order = client.post("/api/orders", json={"confirmation_id": cid}, headers=headers)
    assert r_order.status_code == 201
    oid = r_order.json()["order_id"]
    assert r_order.json()["status"] == "PLACED"

    # List & track
    assert len(client.get("/api/orders", headers=headers).json()) == 1
    assert client.get(f"/api/orders/{oid}", headers=headers).json()["order_id"] == oid

    # Cancel
    r_cancel = client.post(f"/api/orders/{oid}/cancel", headers=headers)
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "CANCELLED"

    # Delete cart
    r_del = client.delete("/api/cart", headers=headers)
    assert r_del.status_code == 200
    assert r_del.json()["is_empty"] is True
