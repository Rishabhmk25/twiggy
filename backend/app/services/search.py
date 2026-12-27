"""Diet-safe, allergen-safe, prompt-injection-safe restaurant/menu/dish search."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import Dish, Profile, Restaurant
from backend.app.services.eta import estimate_eta_minutes
from backend.app.services.hours import get_now, is_restaurant_open

ALLOWED_DIETS = {"jain", "veg", "egg", "nonveg"}
ALLOWED_VEG_TYPES = {"veg", "egg", "nonveg"}
_WHITESPACE_RE = re.compile(r"\s+")


CANONICAL_ALLERGENS: frozenset[str] = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)

_ALLERGEN_ALIASES: dict[str, str] = {
    # peanut
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "moongphali": "peanut",
    # tree_nut
    "nut": "tree_nut",
    "nuts": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "tree-nut": "tree_nut",
    "tree-nuts": "tree_nut",
    "tree_nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "pistachio": "tree_nut",
    "pistachios": "tree_nut",
    "hazelnut": "tree_nut",
    "hazelnuts": "tree_nut",
    "pecan": "tree_nut",
    "pecans": "tree_nut",
    "macadamia": "tree_nut",
    "brazil nut": "tree_nut",
    "brazil nuts": "tree_nut",
    "pine nut": "tree_nut",
    "pine nuts": "tree_nut",
    "badam": "tree_nut",
    "kaju": "tree_nut",
    "pista": "tree_nut",
    "akhrot": "tree_nut",
    # egg
    "eggs": "egg",
    "egg white": "egg",
    "egg yolk": "egg",
    "mayo": "egg",
    "mayonnaise": "egg",
    # soy
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "tofu": "soy",
    "edamame": "soy",
    "tempeh": "soy",
    "miso": "soy",
    "soy sauce": "soy",
    # dairy
    "milk": "dairy",
    "ghee": "dairy",
    "butter": "dairy",
    "cream": "dairy",
    "paneer": "dairy",
    "curd": "dairy",
    "cheese": "dairy",
    "yogurt": "dairy",
    "yoghurt": "dairy",
    "dahi": "dairy",
    "malai": "dairy",
    "makhan": "dairy",
    "lassi": "dairy",
    "buttermilk": "dairy",
    "whey": "dairy",
    "casein": "dairy",
    "lactose": "dairy",
    # gluten
    "wheat": "gluten",
    "maida": "gluten",
    "atta": "gluten",
    "barley": "gluten",
    "rye": "gluten",
    "semolina": "gluten",
    "rava": "gluten",
    "sooji": "gluten",
    "suji": "gluten",
    "seitan": "gluten",
    # shellfish
    "shellfishes": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "shrimps": "shellfish",
    "crab": "shellfish",
    "crabs": "shellfish",
    "lobster": "shellfish",
    "lobsters": "shellfish",
    "clam": "shellfish",
    "clams": "shellfish",
    "mussel": "shellfish",
    "mussels": "shellfish",
    "oyster": "shellfish",
    "oysters": "shellfish",
    "scallop": "shellfish",
    "scallops": "shellfish",
    "squid": "shellfish",
    "calamari": "shellfish",
}


def get_unrecognized_allergens(items: Iterable[str] | None) -> list[str]:
    """Return deduplicated allergen terms that do not map to the 7 canonical terms."""
    if items is None:
        return []
    if not isinstance(items, (list, tuple, set)):
        raise ValueError("Allergens must be a list of strings.")
    if not items:
        return []
    seen: set[str] = set()
    unknown: list[str] = []
    for item in items:
        if not isinstance(item, str):
            raise ValueError("Allergen entries must be strings.")
        cleaned = _WHITESPACE_RE.sub(" ", item.strip().lower())
        if not cleaned:
            continue
        canon = canonicalize_allergen(cleaned)
        if canon not in CANONICAL_ALLERGENS and cleaned not in seen:
            seen.add(cleaned)
            unknown.append(cleaned)
    return unknown


def canonicalize_allergen(raw: str) -> str:
    """Normalize allergen strings to canonical singular dataset keys."""
    val = _WHITESPACE_RE.sub(" ", raw.strip().lower())
    if not val:
        return ""
    if val in _ALLERGEN_ALIASES:
        return _ALLERGEN_ALIASES[val]
    return val


def _normalize_allergens(items: Iterable[str] | None) -> set[str]:
    if items is None:
        return set()
    if not isinstance(items, (list, tuple, set)):
        raise ValueError("Allergens must be a list of strings.")
    if not items:
        return set()
    normalized: set[str] = set()
    for item in items:
        if not isinstance(item, str):
            raise ValueError("Allergen entries must be strings.")
        val = canonicalize_allergen(item)
        if val:
            normalized.add(val)
    return normalized


def _merge_excluded_allergens(
    profile_allergens: Iterable[str] | None,
    extra_allergens: Iterable[str] | None,
) -> set[str]:
    return _normalize_allergens(profile_allergens) | _normalize_allergens(extra_allergens)


def sanitize_dish_name(name: str, max_len: int = 80) -> str:
    """Strip control characters, collapse whitespace, and cap dish name length."""
    if not isinstance(name, str):
        return ""
    cleaned = "".join(
        ch if not unicodedata.category(ch).startswith("C") else " "
        for ch in name
    )
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if len(cleaned) > max_len:
        return cleaned[:max_len].rstrip()
    return cleaned


def is_dish_safe_for_user(
    dish: Any,
    diet: str | None,
    excluded_allergens: Iterable[str] | None = None,
) -> bool:
    """Return True only when a dish is strictly safe for the user's diet and allergens.

    Fails closed (returns False) if:
    - ``diet`` is missing or unknown
    - ``dish.veg_type`` is missing or unknown
    - ``dish.allergens`` is ``None`` or not a sequence/set of strings
    - ``diet == "jain"`` and ``dish.jain_friendly is not True``
    - any excluded allergen intersects with ``dish.allergens``
    """
    if not isinstance(diet, str):
        return False
    norm_diet = diet.strip().lower()
    if norm_diet == "eggetarian":
        norm_diet = "egg"
    if norm_diet not in ALLOWED_DIETS:
        return False

    veg_type = getattr(dish, "veg_type", None)
    if not isinstance(veg_type, str):
        return False
    norm_veg = veg_type.strip().lower()
    if norm_veg not in ALLOWED_VEG_TYPES:
        return False

    raw_allergens = getattr(dish, "allergens", None)
    if raw_allergens is None or not isinstance(raw_allergens, (list, tuple, set)):
        return False

    dish_allergens: set[str] = set()
    for item in raw_allergens:
        if not isinstance(item, str):
            return False
        val = canonicalize_allergen(item)
        if val:
            dish_allergens.add(val)

    if norm_diet == "jain":
        if getattr(dish, "jain_friendly", None) is not True or norm_veg != "veg":
            return False
    elif norm_diet == "veg":
        if norm_veg != "veg":
            return False
    elif norm_diet == "egg":
        if norm_veg not in {"veg", "egg"}:
            return False
    # "nonveg" allows veg, egg, nonveg

    excluded = _normalize_allergens(excluded_allergens)
    if excluded:
        if excluded & dish_allergens:
            return False
        # Fail-closed heuristic for unrecognized allergen terms: also block
        # dishes whose name contains the term (case-insensitive).
        unrecognized = [term for term in excluded if term not in CANONICAL_ALLERGENS]
        if unrecognized:
            raw_name = getattr(dish, "name", "") or ""
            dish_name_lower = sanitize_dish_name(raw_name, max_len=len(raw_name)).lower()
            for term in unrecognized:
                if term and term in dish_name_lower:
                    return False

    return True


def _resolve_user_coords(profile: Profile) -> tuple[float | None, float | None]:
    lat = getattr(profile, "lat", None)
    lng = getattr(profile, "lng", None)
    if lat is not None and lng is not None:
        return float(lat), float(lng)
    city = getattr(profile, "city", None)
    if city:
        try:
            from backend.app.services.cities import get_city_center

            return get_city_center(city)
        except Exception:
            return None, None
    return None, None


def _compute_eta(
    prep_minutes: int,
    user_lat: float | None,
    user_lng: float | None,
    rest_lat: float,
    rest_lng: float,
) -> int:
    if user_lat is not None and user_lng is not None:
        return estimate_eta_minutes(prep_minutes, user_lat, user_lng, rest_lat, rest_lng)
    return max(0, int(prep_minutes)) + max(0, int(settings.base_dispatch_minutes))


def _serialize_dish(dish: Dish) -> dict[str, Any]:
    return {
        "id": dish.id,
        "restaurant_id": dish.restaurant_id,
        "name": sanitize_dish_name(dish.name),
        "veg_type": dish.veg_type,
        "jain_friendly": bool(dish.jain_friendly),
        "spice_level": int(dish.spice_level),
        "allergens": list(dish.allergens) if isinstance(dish.allergens, list) else [],
        "price": int(dish.price),
        "prep_minutes": int(dish.prep_minutes),
        "rating": float(dish.rating),
    }


def search_restaurants(
    db: Session,
    profile: Profile,
    *,
    city: str | None = None,
    query: str | None = None,
    cuisine: str | None = None,
    veg_only: bool | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    excluded_allergens: Iterable[str] | None = None,
    open_now_only: bool = False,
    now: datetime | str | None = None,
) -> list[dict[str, Any]]:
    """Search restaurants with strict diet/allergen safety and no description leakage."""
    eval_now = get_now(now)
    target_city = (city or profile.city or "").strip()
    merged_allergens = _merge_excluded_allergens(profile.allergens, excluded_allergens)
    user_lat, user_lng = _resolve_user_coords(profile)
    query_terms = _normalize_search_query(query)

    stmt = db.query(Restaurant)
    if target_city:
        stmt = stmt.filter(func.lower(Restaurant.city) == target_city.lower())
    if cuisine and cuisine.strip():
        stmt = stmt.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if min_rating is not None:
        stmt = stmt.filter(Restaurant.rating >= min_rating)

    restaurants = stmt.all()
    if not restaurants:
        return []

    rest_ids = [r.id for r in restaurants]
    all_dishes = db.query(Dish).filter(Dish.restaurant_id.in_(rest_ids)).all()
    dishes_by_rest: dict[str, list[Dish]] = {}
    for d in all_dishes:
        dishes_by_rest.setdefault(d.restaurant_id, []).append(d)

    results: list[dict[str, Any]] = []
    for r in restaurants:
        safe_dishes = [
            d
            for d in dishes_by_rest.get(r.id, [])
            if is_dish_safe_for_user(d, profile.diet, merged_allergens)
        ]
        if veg_only is True:
            safe_dishes = [d for d in safe_dishes if d.veg_type == "veg"]
        if max_price is not None:
            safe_dishes = [d for d in safe_dishes if d.price <= max_price]

        if query_terms:
            rest_matches = (
                _query_matches(query_terms, r.name.lower())
                or _query_matches(query_terms, r.cuisine.lower())
            )
            if not rest_matches:
                safe_dishes = [
                    d for d in safe_dishes if _query_matches(query_terms, sanitize_dish_name(d.name).lower())
                ]

        if not safe_dishes:
            continue

        is_open_now = is_restaurant_open(bool(r.is_open), r.open_hours, eval_now)
        if open_now_only and not is_open_now:
            continue

        min_prep = min(d.prep_minutes for d in safe_dishes)
        eta_minutes = _compute_eta(min_prep, user_lat, user_lng, r.lat, r.lng)
        if max_eta is not None and eta_minutes > max_eta:
            continue

        results.append(
            {
                "id": r.id,
                "name": r.name,
                "city": r.city,
                "cuisine": r.cuisine,
                "rating": float(r.rating),
                "price_band": int(r.price_band),
                "open_hours": r.open_hours,
                "is_open_flag": bool(r.is_open),
                "is_open_now": is_open_now,
                "eta_minutes": eta_minutes,
                "matching_dish_count": len(safe_dishes),
                "min_dish_price": min(int(d.price) for d in safe_dishes),
            }
        )

    results.sort(key=lambda item: (not item["is_open_now"], -item["rating"], item["eta_minutes"], item["name"]))
    return results


def get_menu(
    db: Session,
    profile: Profile,
    restaurant_id: str,
    *,
    excluded_allergens: Iterable[str] | None = None,
    max_price: int | None = None,
    now: datetime | str | None = None,
) -> dict[str, Any] | None:
    """Return safe restaurant metadata (no description) and safe dishes only."""
    restaurant = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
    if restaurant is None:
        return None

    eval_now = get_now(now)
    merged_allergens = _merge_excluded_allergens(profile.allergens, excluded_allergens)
    user_lat, user_lng = _resolve_user_coords(profile)

    all_dishes = db.query(Dish).filter(Dish.restaurant_id == restaurant.id).all()
    safe_dishes: list[Dish] = []
    hidden_unsafe_count = 0
    for d in all_dishes:
        if is_dish_safe_for_user(d, profile.diet, merged_allergens):
            safe_dishes.append(d)
        else:
            hidden_unsafe_count += 1

    if max_price is not None:
        safe_dishes = [d for d in safe_dishes if d.price <= max_price]

    safe_dishes.sort(key=lambda d: (d.price, -d.rating, d.id))

    is_open_now = is_restaurant_open(bool(restaurant.is_open), restaurant.open_hours, eval_now)
    prep_source = safe_dishes if safe_dishes else all_dishes
    eta_minutes: int | None = None
    if prep_source:
        min_prep = min(d.prep_minutes for d in prep_source)
        eta_minutes = _compute_eta(min_prep, user_lat, user_lng, restaurant.lat, restaurant.lng)

    return {
        "restaurant": {
            "id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,
            "rating": float(restaurant.rating),
            "price_band": int(restaurant.price_band),
            "open_hours": restaurant.open_hours,
            "is_open_flag": bool(restaurant.is_open),
            "is_open_now": is_open_now,
            "eta_minutes": eta_minutes,
        },
        "dishes": [_serialize_dish(d) for d in safe_dishes],
        "hidden_unsafe_count": hidden_unsafe_count,
    }


def _normalize_search_query(query: str | None) -> tuple[str, ...]:
    if not isinstance(query, str):
        return ()
    q = _WHITESPACE_RE.sub(" ", query.strip().lower())
    if not q:
        return ()
    terms = [q]
    if len(q) > 4 and q.endswith("ies"):
        singular = q[:-3] + "y"
        if singular != q:
            terms.append(singular)
    elif len(q) > 3 and q.endswith("s") and not q.endswith("ss"):
        singular = q[:-1]
        if singular != q:
            terms.append(singular)
    return tuple(terms)


def _query_matches(terms: tuple[str, ...], text: str) -> bool:
    return any(term in text for term in terms)


def search_dishes(
    db: Session,
    profile: Profile,
    *,
    city: str | None = None,
    query: str | None = None,
    cuisine: str | None = None,
    veg_only: bool | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    max_eta: int | None = None,
    excluded_allergens: Iterable[str] | None = None,
    open_now_only: bool = False,
    now: datetime | str | None = None,
) -> list[dict[str, Any]]:
    """Search dishes directly across safe restaurants with no description leakage."""
    eval_now = get_now(now)
    target_city = (city or profile.city or "").strip()
    merged_allergens = _merge_excluded_allergens(profile.allergens, excluded_allergens)
    user_lat, user_lng = _resolve_user_coords(profile)
    query_terms = _normalize_search_query(query)

    stmt = db.query(Dish, Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id)
    if target_city:
        stmt = stmt.filter(func.lower(Restaurant.city) == target_city.lower())
    if cuisine and cuisine.strip():
        stmt = stmt.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if veg_only is True:
        stmt = stmt.filter(Dish.veg_type == "veg")
    if max_price is not None:
        stmt = stmt.filter(Dish.price <= max_price)
    if min_rating is not None:
        stmt = stmt.filter(Dish.rating >= min_rating)
    if min_spice is not None:
        stmt = stmt.filter(Dish.spice_level >= min_spice)
    if max_spice is not None:
        stmt = stmt.filter(Dish.spice_level <= max_spice)

    rows = stmt.all()
    name_matches: list[dict[str, Any]] = []
    other_matches: list[dict[str, Any]] = []
    for dish, restaurant in rows:
        if not is_dish_safe_for_user(dish, profile.diet, merged_allergens):
            continue

        clean_name = sanitize_dish_name(dish.name)
        is_name_match = True
        if query_terms:
            if _query_matches(query_terms, clean_name.lower()):
                is_name_match = True
            elif _query_matches(query_terms, restaurant.cuisine.lower()):
                is_name_match = False
            else:
                continue

        is_open_now = is_restaurant_open(bool(restaurant.is_open), restaurant.open_hours, eval_now)
        if open_now_only and not is_open_now:
            continue

        eta_minutes = _compute_eta(
            dish.prep_minutes, user_lat, user_lng, restaurant.lat, restaurant.lng
        )
        if max_eta is not None and eta_minutes > max_eta:
            continue

        item = _serialize_dish(dish)
        item["name"] = clean_name
        item.update(
            {
                "restaurant_name": restaurant.name,
                "city": restaurant.city,
                "cuisine": restaurant.cuisine,
                "is_open_flag": bool(restaurant.is_open),
                "is_open_now": is_open_now,
                "eta_minutes": eta_minutes,
            }
        )
        if is_name_match:
            name_matches.append(item)
        else:
            other_matches.append(item)

    # Prefer dishes whose actual name matches the query so searching "biryani"
    # never returns desserts from a restaurant named "Biryani Express 31".
    results = name_matches if (query_terms and name_matches) else (name_matches + other_matches)

    results.sort(
        key=lambda item: (
            not item["is_open_now"],
            -item["rating"],
            item["price"],
            item["eta_minutes"],
            item["id"],
        )
    )
    return results
