"""Haversine distance and delivery ETA estimation."""

from __future__ import annotations

import math

from backend.app.config import settings

EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two lat/lng points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)

    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def estimate_eta_minutes(
    prep_minutes: int,
    user_lat: float,
    user_lng: float,
    rest_lat: float,
    rest_lng: float,
    speed_kmph: float | None = None,
    base_dispatch: int | None = None,
) -> int:
    """Estimate total delivery ETA in whole minutes, rounded up.

    Formula: ceil(prep_minutes + base_dispatch + (distance_km / speed_kmph) * 60).
    """
    speed = settings.delivery_speed_kmph if speed_kmph is None else speed_kmph
    dispatch = settings.base_dispatch_minutes if base_dispatch is None else base_dispatch
    if speed <= 0:
        raise ValueError("speed_kmph must be greater than 0")

    distance_km = haversine_km(user_lat, user_lng, rest_lat, rest_lng)
    travel_minutes = (distance_km / speed) * 60.0
    total = max(0, int(prep_minutes)) + max(0, int(dispatch)) + travel_minutes
    return math.ceil(total)
