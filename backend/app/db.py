from collections.abc import Generator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.app.config import settings


class Base(DeclarativeBase):
    pass


def _build_engine() -> Engine:
    url = settings.normalized_database_url
    is_sqlite = url.startswith("sqlite")
    kwargs: dict = {"pool_pre_ping": not is_sqlite}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 5.0}
    eng = create_engine(url, **kwargs)
    if is_sqlite:

        @event.listens_for(eng, "connect")
        def _set_sqlite_pragma(dbapi_connection, connection_record):  # type: ignore[no-untyped-def]
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return eng


engine = _build_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _dedupe_and_constrain_cart_items(eng: Engine) -> None:
    """Idempotently merge duplicate (cart_id, dish_id) rows and enforce UNIQUE index.

    Compatible with both SQLite and PostgreSQL.
    """
    with eng.begin() as conn:
        dupes = conn.execute(
            text(
                "SELECT cart_id, dish_id, SUM(quantity) AS total_qty, MIN(id) AS keep_id, COUNT(*) AS cnt "
                "FROM cart_items "
                "GROUP BY cart_id, dish_id "
                "HAVING COUNT(*) > 1"
            )
        ).fetchall()
        for row in dupes:
            cart_id, dish_id, total_qty, keep_id, _cnt = row
            conn.execute(
                text("UPDATE cart_items SET quantity = :qty WHERE id = :keep_id"),
                {"qty": int(total_qty), "keep_id": keep_id},
            )
            conn.execute(
                text(
                    "DELETE FROM cart_items "
                    "WHERE cart_id = :cart_id AND dish_id = :dish_id AND id <> :keep_id"
                ),
                {"cart_id": cart_id, "dish_id": dish_id, "keep_id": keep_id},
            )
        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_cart_items_cart_dish "
                "ON cart_items (cart_id, dish_id)"
            )
        )


def _migrate_api_tokens(eng: Engine) -> None:
    """Idempotently add expires_at and revoked_at columns to existing api_tokens tables.

    Compatible with both SQLite and PostgreSQL. Existing rows with NULL values
    continue working without forced invalidation.
    """
    inspector = inspect(eng)
    if "api_tokens" not in inspector.get_table_names():
        return
    cols = {c["name"] for c in inspector.get_columns("api_tokens")}
    col_type = "DATETIME" if eng.dialect.name == "sqlite" else "TIMESTAMPTZ"
    with eng.begin() as conn:
        if "expires_at" not in cols:
            conn.execute(text(f"ALTER TABLE api_tokens ADD COLUMN expires_at {col_type}"))
        if "revoked_at" not in cols:
            conn.execute(text(f"ALTER TABLE api_tokens ADD COLUMN revoked_at {col_type}"))


def init_db() -> None:
    import backend.app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _dedupe_and_constrain_cart_items(engine)
    _migrate_api_tokens(engine)
