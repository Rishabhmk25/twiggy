import json
from pathlib import Path

from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.db import SessionLocal, init_db
from backend.app.models import Dish, Restaurant


def _normalize_allergens(value: object) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [item.strip().lower() for item in value.split(";") if item.strip()]
    if isinstance(value, list):
        return [str(item).strip().lower() for item in value if str(item).strip()]
    return []


def seed_database(session: Session, dataset_dir: str | Path | None = None) -> dict[str, int]:
    """Idempotently load restaurants.json and dishes.json into the database."""
    base_path = Path(dataset_dir or settings.dataset_dir)
    restaurants_path = base_path / "restaurants.json"
    dishes_path = base_path / "dishes.json"

    with restaurants_path.open("r", encoding="utf-8") as fh:
        restaurants_data = json.load(fh)
    with dishes_path.open("r", encoding="utf-8") as fh:
        dishes_data = json.load(fh)

    existing_restaurants = {r.id: r for r in session.query(Restaurant).all()}
    restaurants_inserted = 0
    for row in restaurants_data:
        rid = row["id"]
        obj = existing_restaurants.get(rid)
        if obj is None:
            session.add(
                Restaurant(
                    id=rid,
                    name=row["name"],
                    city=row["city"],
                    cuisine=row["cuisine"],
                    description=row["description"],
                    lat=float(row["lat"]),
                    lng=float(row["lng"]),
                    rating=float(row["rating"]),
                    open_hours=row["open_hours"],
                    is_open=bool(row.get("is_open", True)),
                    price_band=int(row["price_band"]),
                )
            )
            restaurants_inserted += 1
        else:
            obj.name = row["name"]
            obj.city = row["city"]
            obj.cuisine = row["cuisine"]
            obj.description = row["description"]
            obj.lat = float(row["lat"])
            obj.lng = float(row["lng"])
            obj.rating = float(row["rating"])
            obj.open_hours = row["open_hours"]
            obj.is_open = bool(row.get("is_open", True))
            obj.price_band = int(row["price_band"])

    session.flush()

    existing_dishes = {d.id: d for d in session.query(Dish).all()}
    dishes_inserted = 0
    empty_allergen_dishes = 0
    for row in dishes_data:
        did = row["id"]
        allergens = _normalize_allergens(row.get("allergens"))
        if not allergens:
            empty_allergen_dishes += 1
        obj = existing_dishes.get(did)
        if obj is None:
            session.add(
                Dish(
                    id=did,
                    restaurant_id=row["restaurant_id"],
                    name=row["name"],
                    veg_type=row["veg_type"],
                    jain_friendly=bool(row["jain_friendly"]),
                    spice_level=int(row["spice_level"]),
                    allergens=allergens,
                    price=int(row["price"]),
                    prep_minutes=int(row["prep_minutes"]),
                    rating=float(row["rating"]),
                )
            )
            dishes_inserted += 1
        else:
            obj.restaurant_id = row["restaurant_id"]
            obj.name = row["name"]
            obj.veg_type = row["veg_type"]
            obj.jain_friendly = bool(row["jain_friendly"])
            obj.spice_level = int(row["spice_level"])
            obj.allergens = allergens
            obj.price = int(row["price"])
            obj.prep_minutes = int(row["prep_minutes"])
            obj.rating = float(row["rating"])

    session.commit()

    return {
        "restaurants_total": session.query(Restaurant).count(),
        "dishes_total": session.query(Dish).count(),
        "restaurants_inserted": restaurants_inserted,
        "dishes_inserted": dishes_inserted,
        "empty_allergen_dishes": empty_allergen_dishes,
    }


def main() -> None:
    init_db()
    with SessionLocal() as session:
        counts = seed_database(session, settings.dataset_dir)
    print(
        f"Seed complete: {counts['restaurants_total']} restaurants "
        f"({counts['restaurants_inserted']} inserted), "
        f"{counts['dishes_total']} dishes "
        f"({counts['dishes_inserted']} inserted), "
        f"{counts['empty_allergen_dishes']} dishes with empty allergen lists."
    )


if __name__ == "__main__":
    main()
