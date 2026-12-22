"""Phase 2 integrity & concurrency regression tests (TG-004, Matrix 2.3 & 2.4)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base, _dedupe_and_constrain_cart_items
from backend.app.models import Cart, CartItem, Dish, Order, Preview, Restaurant
from backend.app.seed import seed_database
from backend.app.services import auth as auth_service
from backend.app.services import commerce as commerce_service

DATASET_DIR = Path(__file__).resolve().parents[1] / "twiggy_genie_v1"
OPEN_TIME_IST = datetime(2026, 12, 22, 13, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))


def _make_wal_factory(db_path: Path):
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 10.0},
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_connection, _record):  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    _dedupe_and_constrain_cart_items(engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)
    with factory() as s:
        seed_database(s, DATASET_DIR)
    return engine, factory


def _find_two_open_restaurants_dishes(factory) -> tuple[tuple[str, str], tuple[str, str]]:
    with factory() as db:
        rows = (
            db.query(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .filter(
                Restaurant.city == "Bengaluru",
                Restaurant.is_open.is_(True),
                Restaurant.open_hours == "10:00-23:00",
                Dish.veg_type == "veg",
            )
            .order_by(Restaurant.id.asc(), Dish.id.asc())
            .all()
        )
        seen: dict[str, str] = {}
        for dish, rest in rows:
            if rest.id not in seen:
                seen[rest.id] = dish.id
            if len(seen) == 2:
                items = list(seen.items())
                return items[0], items[1]
    raise AssertionError("Need two open restaurants with veg dishes")


def test_duplicate_line_unique_constraint_and_dedupe_migration(tmp_path: Path):
    db_path = tmp_path / "legacy.db"
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE cart_items ("
                "id VARCHAR(36) PRIMARY KEY, "
                "cart_id VARCHAR(36) NOT NULL, "
                "dish_id VARCHAR(16) NOT NULL, "
                "quantity INTEGER NOT NULL)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO cart_items (id, cart_id, dish_id, quantity) VALUES "
                "('a1', 'c1', 'D0001', 2), "
                "('a2', 'c1', 'D0001', 3), "
                "('b1', 'c1', 'D0002', 1)"
            )
        )

    _dedupe_and_constrain_cart_items(engine)

    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT cart_id, dish_id, quantity FROM cart_items ORDER BY dish_id")
        ).fetchall()
        assert rows == [("c1", "D0001", 5), ("c1", "D0002", 1)]
        idx_rows = conn.execute(text("PRAGMA index_list('cart_items')")).fetchall()
        assert any(r[2] == 1 for r in idx_rows), f"Expected unique index on cart_items, got {idx_rows}"
    engine.dispose()


def test_concurrent_first_cart_creation(tmp_path: Path):
    engine, factory = _make_wal_factory(tmp_path / "conc_cart.db")
    try:
        with factory() as db:
            user, _profile, _tok = auth_service.create_eval_user_token(db, city="Bengaluru", diet="veg")
            user_id = user.id

        def _worker(_idx: int) -> str:
            with factory() as db:
                cart = commerce_service.get_or_create_cart(db, user_id)
                db.commit()
                return cart.id

        with ThreadPoolExecutor(max_workers=10) as pool:
            ids = list(pool.map(_worker, range(10)))

        assert len(set(ids)) == 1
        with factory() as db:
            assert db.query(Cart).filter(Cart.user_id == user_id).count() == 1
    finally:
        engine.dispose()


def test_concurrent_same_user_add_no_duplicates(tmp_path: Path):
    engine, factory = _make_wal_factory(tmp_path / "conc_add.db")
    try:
        (_r1, d1), _ = _find_two_open_restaurants_dishes(factory)
        with factory() as db:
            user, _profile, _tok = auth_service.create_eval_user_token(db, city="Bengaluru", diet="veg")
            user_id = user.id

        def _worker(_idx: int) -> None:
            with factory() as db:
                prof = auth_service.get_profile(db, user_id)
                assert prof is not None
                commerce_service.add_to_cart(db, prof, d1, 1, now=OPEN_TIME_IST)

        with ThreadPoolExecutor(max_workers=10) as pool:
            list(pool.map(_worker, range(10)))

        with factory() as db:
            assert db.query(Cart).filter(Cart.user_id == user_id).count() == 1
            cart = db.query(Cart).filter(Cart.user_id == user_id).one()
            items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
            assert len(items) == 1
            assert items[0].dish_id == d1
            assert items[0].quantity == 10
    finally:
        engine.dispose()


def test_mixed_restaurant_cart_never_checkouts(tmp_path: Path):
    engine, factory = _make_wal_factory(tmp_path / "mixed.db")
    try:
        (r1, d1), (r2, d2) = _find_two_open_restaurants_dishes(factory)
        with factory() as db:
            user, profile, _tok = auth_service.create_eval_user_token(db, city="Bengaluru", diet="veg")
            cart = commerce_service.get_or_create_cart(db, user.id)
            cart.restaurant_id = r1
            db.add(CartItem(cart_id=cart.id, dish_id=d1, quantity=1))
            db.add(CartItem(cart_id=cart.id, dish_id=d2, quantity=1))
            db.commit()

            with pytest.raises(commerce_service.CommerceError) as exc_info:
                commerce_service.preview_order(db, profile, now=OPEN_TIME_IST)
            assert exc_info.value.code == "DIFFERENT_RESTAURANT"
    finally:
        engine.dispose()


def test_concurrent_place_order_double_spend(tmp_path: Path):
    engine, factory = _make_wal_factory(tmp_path / "double_spend.db")
    try:
        (_r1, d1), _ = _find_two_open_restaurants_dishes(factory)
        with factory() as db:
            user, profile, _tok = auth_service.create_eval_user_token(db, city="Bengaluru", diet="veg")
            user_id = user.id
            commerce_service.add_to_cart(db, profile, d1, 1, now=OPEN_TIME_IST)
            preview = commerce_service.preview_order(db, profile, now=OPEN_TIME_IST)
            conf_id = preview["confirmation_id"]

        def _try_place(_idx: int) -> str:
            with factory() as db:
                prof = auth_service.get_profile(db, user_id)
                assert prof is not None
                try:
                    commerce_service.place_order(db, prof, conf_id, now=OPEN_TIME_IST)
                    return "OK"
                except commerce_service.CommerceError as exc:
                    return exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(_try_place, range(2)))

        assert outcomes.count("OK") == 1
        loser = [o for o in outcomes if o != "OK"]
        assert len(loser) == 1 and loser[0] in {"INVALID_CONFIRMATION", "EMPTY_CART"}
        with factory() as db:
            assert db.query(Order).filter(Order.user_id == user_id).count() == 1
            prev_row = db.get(Preview, conf_id)
            assert prev_row is not None and prev_row.used is True
    finally:
        engine.dispose()
