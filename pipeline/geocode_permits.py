"""
Geocode active building permits to neighbourhoods -> net new dwelling units.

This is the one source that arrives as raw street addresses (no coordinates and no
neighbourhood tag), so it needs real geocoding. We avoid a paid geocoding service by
joining the permits' GEO_ID to the City of Toronto Address Points repository
(ADDRESS_POINT_ID -> lat/lon, ~96% match), then point-in-polygon into the 158
neighbourhoods. Output: pipeline/cache/new_units_by_hood.json (a forward-looking
demand signal — where future residents / patients are arriving).

Heavy (downloads ~250MB); run occasionally, not every build:
    python pipeline/geocode_permits.py
"""
import csv, json, os, sys, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
import geo  # noqa: E402

CACHE = os.path.join(ROOT, "pipeline", "cache")
UA = {"User-Agent": "open-practice clinic-siting prototype (open data)"}
PERMITS = ("https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/"
           "108c2bd1-6945-46f6-af92-02f5658ee7f7/resource/"
           "dfce3b7b-4f17-4a9d-9155-5e390a5ffa97/download/building-permits-active-permits.csv")
ADDR = ("https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/"
        "abedd8bc-e3dd-4d45-8e69-79165a76e4fa/resource/"
        "64d4e54b-738f-4cd9-a9e7-8050fac8a52f/download/address-points-4326.csv")
SINCE_YEAR = 2019


def _download(url, dest):
    if os.path.exists(dest):
        return dest
    print(f"  downloading {os.path.basename(dest)} …", flush=True)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as fh:
        fh.write(r.read())
    return dest


def main():
    tmp = os.path.join(CACHE, "_tmp")
    os.makedirs(tmp, exist_ok=True)
    addr_csv = _download(ADDR, os.path.join(tmp, "address_points.csv"))
    permits_csv = _download(PERMITS, os.path.join(tmp, "permits.csv"))

    # 1. ADDRESS_POINT_ID -> (lon, lat)
    apid = {}
    with open(addr_csv, encoding="utf-8", errors="ignore") as fh:
        for row in csv.DictReader(fh):
            g = row.get("geometry")
            if not g:
                continue
            try:
                c = json.loads(g)["coordinates"][0]
                apid[row["ADDRESS_POINT_ID"]] = (c[0], c[1])
            except Exception:
                pass
    print(f"  indexed {len(apid):,} address points", flush=True)

    # 2. permits with NET new dwelling units, 2019+, joined to coordinates
    pts = []
    matched = unmatched = 0
    with open(permits_csv, encoding="utf-8", errors="ignore") as fh:
        for row in csv.DictReader(fh):
            try:
                net = float(row.get("DWELLING_UNITS_CREATED") or 0) - float(row.get("DWELLING_UNITS_LOST") or 0)
            except Exception:
                net = 0
            if net <= 0:
                continue
            d = (row.get("APPLICATION_DATE") or row.get("ISSUED_DATE") or "")[:4]
            if d.isdigit() and int(d) < SINCE_YEAR:
                continue
            co = apid.get(row.get("GEO_ID"))
            if co:
                matched += 1
                pts.append((co[0], co[1], net))
            else:
                unmatched += 1
    print(f"  new-unit permits: {matched:,} matched / {unmatched:,} unmatched "
          f"({int(sum(p[2] for p in pts)):,} net new units)", flush=True)

    # 3. point-in-polygon into neighbourhoods
    hoods = json.load(open(os.path.join(CACHE, "toronto_neighbourhoods.geojson")))
    feats = [(f["properties"]["AREA_NAME"], f["geometry"]) for f in hoods["features"]]
    out = {}
    for lon, lat, net in pts:
        for nm, gm in feats:
            if geo.point_in_geometry(lon, lat, gm):
                out[nm] = out.get(nm, 0) + net
                break
    out = {k: round(v) for k, v in out.items()}
    json.dump(out, open(os.path.join(CACHE, "new_units_by_hood.json"), "w"))
    print(f"  wrote new_units_by_hood.json ({len(out)} neighbourhoods). "
          f"Delete {tmp} to reclaim disk.", flush=True)


if __name__ == "__main__":
    main()
