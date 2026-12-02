"""
Re-download every real source into pipeline/cache/.

These are all open datasets; the repo ships a cached copy so builds are
reproducible offline, but run this to refresh them.

  python pipeline/fetch_sources.py

Note: OpenStreetMap is fetched via an Overpass mirror and is tiled to stay under
mirror limits; public Overpass endpoints are flaky, so it retries and falls back.
"""
import json, os, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "pipeline", "cache")
os.makedirs(CACHE, exist_ok=True)
UA = {"User-Agent": "open-practice clinic-siting prototype (open data)"}
BBOX = (43.58, -79.64, 43.86, -79.12)  # south, west, north, east


def get(url, dest, timeout=120):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    with open(os.path.join(CACHE, dest), "wb") as fh:
        fh.write(data)
    print(f"  {dest}  ({len(data)//1024} KB)")


def toronto_boundaries_and_census():
    print("City of Toronto Open Data…")
    get("https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/fc443770-ef0a-4025-9c2c-2cb558bfab00/"
        "resource/0719053b-28b7-48ea-b863-068823a93aaa/download/neighbourhoods-4326.geojson",
        "toronto_neighbourhoods.geojson")
    get("https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/6e19a90f-971c-46b3-852c-0c48c436d1fc/"
        "resource/19d4a806-7385-4889-acf2-256f1e079060/download/nbhd_2021_census_profile_full_158model.xlsx",
        "census_np2021.xlsx")


def inspire():
    print("INSPIRE-PHC…")
    get("https://inspire-phc.org/wp-content/uploads/2026/04/"
        "Patient-characteristics-by-attachment-ONTARIO-2026APR16.xlsx", "inspire_ontario.xlsx")


def ochpp():
    print("OCHPP (measured enrolment, 65+ attachment, ER visits)…")
    base = "https://www.ontariohealthprofiles.ca/loaddataON"
    get(f"{base}/PC/PeopleEnrol_PEMphys65pl_2024_TOR_v1.2.xlsx", "ochpp_enrol65.xlsx")
    get(f"{base}/EDC/EDV_All_HU_LU_202325_TOR_v1.0.xlsx", "ochpp_ed_2325.xlsx")
    get(f"{base}/EDC/EDV_All_HU_LU_202123_TOR_v1.0.xlsx", "ochpp_ed_2123.xlsx")


def ontario_health_layers():
    print("Ontario Health geographies…")
    base = ("https://services1.arcgis.com/OBvHfLiZxz5bHYrq/arcgis/rest/services/"
            "Ontario_Government_and_Census_Geographies_for_Health_Planning/FeatureServer")
    env = f"{BBOX[1]},{BBOX[0]},{BBOX[3]},{BBOX[2]}"
    layers = {5: "oh_fht", 2: "oh_chc", 12: "oh_nplc", 7: "oh_hospital",
              9: "oh_ltc", 8: "oh_lhin_subregions"}
    for lid, name in layers.items():
        url = (f"{base}/{lid}/query?where=1%3D1&geometry={env}&geometryType=esriGeometryEnvelope"
               f"&inSR=4326&spatialRel=esriSpatialRelIntersects&outFields=*&outSR=4326&f=geojson")
        get(url, name + ".geojson")
        time.sleep(1)


def openstreetmap():
    print("OpenStreetMap health POIs (Overpass, tiled)…")
    tmpl = ('[out:json][timeout:55];('
            'nwr["amenity"="clinic"](%s);nwr["amenity"="doctors"](%s);'
            'nwr["healthcare"~"^(doctor|clinic)$"](%s););out center tags;')
    _overpass_tiled(tmpl, 3, "osm_health.json")


def openstreetmap_specialty():
    print("OpenStreetMap specialty supply + demand facilities…")
    spec = ('[out:json][timeout:55];('
            'nwr["healthcare"="physiotherapist"](%s);nwr["healthcare"="midwife"](%s);'
            'nwr["healthcare:speciality"~"gyn|obstet|reproduct|physio|sports|fertil",i](%s);'
            'nwr["leisure"="fitness_centre"](%s);nwr["leisure"="sports_centre"](%s);'
            ');out center tags;')
    _overpass_tiled(spec, 5, "osm_spec.json")
    dem = ('[out:json][timeout:55];('
           'nwr["leisure"~"^(pitch|track|sports_centre|swimming_pool|ice_rink|stadium|sports_hall)$"](%s);'
           'nwr["amenity"~"^(school|kindergarten|childcare)$"](%s);'
           'nwr["leisure"="playground"](%s););out center tags;')
    _overpass_tiled(dem, 3, "osm_demand.json")


def _overpass_tiled(tmpl, nsub, dest, nx=3, ny=3):
    mirrors = ["https://maps.mail.ru/osm/tools/overpass/api/interpreter",
               "https://overpass.kumi.systems/api/interpreter"]
    s, w, n, e = BBOX
    dx, dy = (e - w) / nx, (n - s) / ny
    allg = {}
    for iy in range(ny):
        for ix in range(nx):
            bb = f"{s+iy*dy:.4f},{w+ix*dx:.4f},{s+(iy+1)*dy:.4f},{w+(ix+1)*dx:.4f}"
            q = tmpl % ((bb,) * nsub)
            for mirror in mirrors:
                try:
                    url = mirror + "?data=" + urllib.parse.quote(q)
                    req = urllib.request.Request(url, headers=UA)
                    with urllib.request.urlopen(req, timeout=70) as r:
                        d = json.loads(r.read().decode())
                    for el in d.get("elements", []):
                        allg[(el["type"], el["id"])] = el
                    break
                except Exception:
                    time.sleep(3)
            time.sleep(2)
    json.dump({"elements": list(allg.values())}, open(os.path.join(CACHE, dest), "w"))
    print(f"  {dest}  ({len(allg)} POIs)")


if __name__ == "__main__":
    toronto_boundaries_and_census()
    inspire()
    ochpp()
    ontario_health_layers()
    openstreetmap()
    openstreetmap_specialty()
    print("Done. Now run: python pipeline/build.py")
