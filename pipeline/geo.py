"""
Tiny self-contained geometry helpers — no shapely, no numpy needed.

Just enough to: measure distance between two lat/lon points, find a polygon's
centroid, test whether a point is inside a polygon, and assign points to the
neighbourhood that contains them.
"""

import math


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in kilometres."""
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def _rings(geometry):
    """Yield exterior rings (lists of [lon,lat]) from Polygon/MultiPolygon."""
    t = geometry["type"]
    coords = geometry["coordinates"]
    if t == "Polygon":
        yield coords[0]
    elif t == "MultiPolygon":
        for poly in coords:
            yield poly[0]


def polygon_centroid(geometry):
    """Area-weighted centroid (lon, lat) of a Polygon/MultiPolygon."""
    cx = cy = area_sum = 0.0
    for ring in _rings(geometry):
        a = cx_r = cy_r = 0.0
        for i in range(len(ring) - 1):
            x0, y0 = ring[i][0], ring[i][1]
            x1, y1 = ring[i + 1][0], ring[i + 1][1]
            cross = x0 * y1 - x1 * y0
            a += cross
            cx_r += (x0 + x1) * cross
            cy_r += (y0 + y1) * cross
        if a == 0:
            continue
        a *= 0.5
        cx += cx_r / (6 * a) * abs(a)
        cy += cy_r / (6 * a) * abs(a)
        area_sum += abs(a)
    if area_sum == 0:  # fallback: average of first ring
        ring = next(_rings(geometry))
        xs = [p[0] for p in ring]
        ys = [p[1] for p in ring]
        return sum(xs) / len(xs), sum(ys) / len(ys)
    return cx / area_sum, cy / area_sum


def _point_in_ring(lon, lat, ring):
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / (yj - yi + 1e-15) + xi
        ):
            inside = not inside
        j = i
    return inside


def point_in_geometry(lon, lat, geometry):
    for ring in _rings(geometry):
        if _point_in_ring(lon, lat, ring):
            return True
    return False


def bbox_of(features):
    """Bounding box [[south,west],[north,east]] over a list of GeoJSON features."""
    minx = miny = 1e9
    maxx = maxy = -1e9
    for f in features:
        for ring in _rings(f["geometry"]):
            for x, y in ring:
                minx = min(minx, x); maxx = max(maxx, x)
                miny = min(miny, y); maxy = max(maxy, y)
    return [[miny, minx], [maxy, maxx]]


def polygon_area_km2(geometry):
    """Approximate area in km^2 using an equirectangular projection."""
    total = 0.0
    for ring in _rings(geometry):
        lat0 = sum(p[1] for p in ring) / len(ring)
        k = math.cos(math.radians(lat0))
        a = 0.0
        for i in range(len(ring) - 1):
            x0 = ring[i][0] * 111.320 * k
            y0 = ring[i][1] * 110.574
            x1 = ring[i + 1][0] * 111.320 * k
            y1 = ring[i + 1][1] * 110.574
            a += x0 * y1 - x1 * y0
        total += abs(a) * 0.5
    return total


def feature_point(feature):
    """Return (lon,lat) for a Point/center feature, else None."""
    g = feature.get("geometry") or {}
    if g.get("type") == "Point":
        return g["coordinates"][0], g["coordinates"][1]
    return None
