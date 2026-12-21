"""Supported dataset cities and centroid coordinates derived from restaurants.json."""

from __future__ import annotations

# Centroids computed as mean (lat, lng) of the 20 restaurants per city in twiggy_genie_v1/restaurants.json.
CITY_CENTERS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.968014, 77.587095),
    "Chennai": (13.068929, 80.274671),
    "Delhi": (28.622484, 77.214566),
    "Hyderabad": (17.389227, 78.480360),
    "Mumbai": (19.058968, 72.878222),
    "Pune": (18.511590, 73.874473),
}

_CITY_LOOKUP: dict[str, str] = {name.lower(): name for name in CITY_CENTERS}

SUPPORTED_CITIES: tuple[str, ...] = tuple(CITY_CENTERS.keys())


def normalize_city(city: str) -> str:
    """Normalize a city name case-insensitively to its canonical dataset name."""
    if not isinstance(city, str):
        raise ValueError("City must be a string.")
    canonical = _CITY_LOOKUP.get(city.strip().lower())
    if canonical is None:
        supported = ", ".join(SUPPORTED_CITIES)
        raise ValueError(f"Unsupported city '{city}'. Supported cities: {supported}.")
    return canonical


def get_city_center(city: str) -> tuple[float, float]:
    """Return (lat, lng) centroid for a supported city."""
    canonical = normalize_city(city)
    return CITY_CENTERS[canonical]
