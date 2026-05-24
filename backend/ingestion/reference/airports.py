"""
Airports -> coordinates, and great-circle distance.

Travel platforms frequently give you a route (DEL-LHR) and NO distance.
You cannot apply a per-km flight factor without a distance, so we resolve
IATA codes to lat/lon and compute the great-circle (haversine) distance, then
add the standard +9% GHG-Protocol uplift for non-direct routing/holding.

The lookup here is a tiny hand-curated subset for the sample data. In a real
deployment this is a maintained reference table (OpenFlights ~7,000 airports)
loaded as a fixture and refreshed periodically. An unknown code does NOT crash
ingestion: the leg loads with an UNKNOWN_UNIT-style block flag for the analyst.
"""
from math import radians, sin, cos, asin, sqrt

# IATA -> (lat, lon). Small curated set covering the sample file.
AIRPORTS = {
    "DEL": (28.5562, 77.1000), "BOM": (19.0896, 72.8656), "BLR": (13.1986, 77.7066),
    "MAA": (12.9941, 80.1709), "HYD": (17.2403, 78.4294), "CCU": (22.6547, 88.4467),
    "LHR": (51.4700, -0.4543), "JFK": (40.6413, -73.7781), "SFO": (37.6213, -122.3790),
    "SIN": (1.3644, 103.9915), "DXB": (25.2532, 55.3657), "FRA": (50.0379, 8.5622),
    "CDG": (49.0097, 2.5479), "ORD": (41.9742, -87.9073), "AMS": (52.3105, 4.7683),
    "HKG": (22.3080, 113.9185), "NRT": (35.7720, 140.3929),
}

# GHG Protocol haul bands (one-way great-circle km) -> activity_type
SHORT_HAUL_MAX = 800     # < 800 km
MEDIUM_HAUL_MAX = 3700   # 800-3700 km
ROUTING_UPLIFT = 1.09    # +9% to account for non-direct routing


class UnknownAirport(Exception):
    pass


def great_circle_km(a, b):
    if a not in AIRPORTS:
        raise UnknownAirport(a)
    if b not in AIRPORTS:
        raise UnknownAirport(b)
    (lat1, lon1), (lat2, lon2) = AIRPORTS[a], AIRPORTS[b]
    lat1, lon1, lat2, lon2 = map(radians, (lat1, lon1, lat2, lon2))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 2 * 6371.0088 * asin(sqrt(h)) * ROUTING_UPLIFT


def haul_activity_type(km):
    if km < SHORT_HAUL_MAX:
        return "flight_short_haul"
    if km < MEDIUM_HAUL_MAX:
        return "flight_medium_haul"
    return "flight_long_haul"
