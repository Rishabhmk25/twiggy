"""Shared pytest fixtures for Twiggy backend tests."""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.auth import router as auth_router
from backend.app.api.commerce import router as commerce_router
from backend.app.db import Base, get_db
from backend.app.models import ApiToken, Profile, User
from backend.app.seed import seed_database
from backend.app.services.auth import register_user

IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture(scope="session")
def test_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)
    with SessionFactory() as session:
        seed_database(session)
    return engine


@pytest.fixture()
def db_session(test_engine) -> Generator[Session, None, None]:
    """Provide a clean DB session with seeded catalog preserved across tests."""
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=test_engine, class_=Session)
    session = SessionFactory()
    try:
        yield session
    finally:
        session.rollback()
        # Clean mutable user/commerce tables between tests while keeping seeded catalog intact.
        for table in reversed(Base.metadata.sorted_tables):
            if table.name not in {"restaurants", "dishes"}:
                session.execute(table.delete())
        session.commit()
        session.close()


@pytest.fixture()
def make_user(db_session: Session):
    """Factory creating a registered user, profile, and bearer token."""
    counter = {"n": 0}

    def _create(
        *,
        email: str | None = None,
        password: str = "secret123",
        city: str = "Bengaluru",
        diet: str = "veg",
        allergens: list[str] | None = None,
        address: str | None = "12 MG Road, Bengaluru",
        lat: float | None = 12.9716,
        lng: float | None = 77.5946,
        default_budget: int | None = None,
    ) -> tuple[User, Profile, str]:
        counter["n"] += 1
        user_email = email or f"user{counter['n']}@example.com"
        user, profile, token = register_user(
            db_session,
            email=user_email,
            password=password,
            city=city,
            diet=diet,
            allergens=allergens or [],
            address=address,
            lat=lat,
            lng=lng,
            default_budget=default_budget,
        )
        return user, profile, token

    return _create


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """FastAPI TestClient with auth and commerce routers wired to db_session."""
    app = FastAPI()
    app.include_router(auth_router)
    app.include_router(commerce_router)

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def fixed_now() -> datetime:
    """Mid-day IST timestamp when 10:00-23:00 restaurants are open."""
    return datetime(2026, 6, 15, 13, 0, 0, tzinfo=IST)
