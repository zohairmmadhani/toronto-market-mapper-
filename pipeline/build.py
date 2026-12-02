"""
THE BRAIN.  Joins every real layer, computes transparent blocker scores, writes
the plain-English takeover pitch, and emits the JSON the web app reads.

Run:  python pipeline/build.py

No black box: every score is a simple, named combination of real numbers, and
each neighbourhood carries the raw inputs so the UI can show its work.
"""

import json, os, csv, math, re
from collections import defaultdict

import config as C
import geo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def cpath(name): return os.path.join(ROOT, C.CACHE_DIR, name)
def opath(name): return os.path.join(ROOT, C.OUT_DIR, name)


# ---------------------------------------------------------------------------
# small stats helpers
# ---------------------------------------------------------------------------
def percentile_ranks(values):
    """Map each value to its percentile rank in 0..1 (ties share average rank)."""
    idx = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    n = len(values)
    while i < n:
        j = i
        while j + 1 < n and values[idx[j + 1]] == values[idx[i]]:
            j += 1
        avg = (i + j) / 2.0 / max(1, n - 1)
        for k in range(i, j + 1):
            ranks[idx[k]] = avg
        i = j + 1
    return ranks


def norm_name(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def fnum(x):
    if x is None:
        return None
    s = str(x).replace(",", "").strip()
    if s in ("", "-", "..", "F", "x", "n/a", "N/A"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# 1. neighbourhoods + centroids
# ---------------------------------------------------------------------------
def load_neighbourhoods():
    gj = json.load(open(cpath("toronto_neighbourhoods.geojson")))
    hoods = {}
    for f in gj["features"]:
        p = f["properties"]
        code = str(p.get("AREA_SHORT_CODE") or p.get("AREA_LONG_CODE")).strip()
        lon, lat = geo.polygon_centroid(f["geometry"])
        hoods[code] = dict(
            code=code,
            name=p.get("AREA_NAME", "").strip(),
            geometry=f["geometry"],
            lon=lon, lat=lat,
            area_km2=round(geo.polygon_area_km2(f["geometry"]), 3),
        )
    return hoods


# ---------------------------------------------------------------------------
# 2. census demand variables  (transposed sheet: variables=rows, hoods=cols)
# ---------------------------------------------------------------------------
CENSUS_ROWS = {"pop": 3, "sr65": 19, "lim_pct": 178, "imm_recent": 333,
               # full 5-year age bands (for the age-aware capitation grid)
               "a0_4": 5, "a5_9": 6, "a10_14": 7, "a15_19": 9, "a20_24": 10,
               "a25_29": 11, "a30_34": 12, "a35_39": 13, "a40_44": 14, "a45_49": 15,
               "a50_54": 16, "a55_59": 17, "a60_64": 18, "a65_69": 20, "a70_74": 21,
               "a75_79": 22, "a80_84": 23, "a85": 24,
               # dwelling construction period (area maturity -> practice tenure proxy)
               "constr_total": 325, "constr_pre1961": 326, "constr_1961_80": 327,
               # mobility (5-year movers -> population churn / turnover)
               "mov5_total": 1941, "mov5_movers": 1943,
               # average dwelling value -> neighbourhood-specific commercial lease proxy
               "avg_dwell_value": 374}

# census age-band key -> capitation grid key
AGE_TO_CAP = {"a0_4": "0-4", "a5_9": "5-9", "a10_14": "10-14", "a15_19": "15-19",
              "a20_24": "20-24", "a25_29": "25-29", "a30_34": "30-34", "a35_39": "35-39",
              "a40_44": "40-44", "a45_49": "45-49", "a50_54": "50-54", "a55_59": "55-59",
              "a60_64": "60-64", "a65_69": "65-69", "a70_74": "70-74", "a75_79": "75-79",
              "a80_84": "80-84", "a85": "85+"}

def load_ochpp():
    """MEASURED per-neighbourhood enrolment + % attached to a 65+ family physician
    (OCHPP / ICES CAPE, 2024).  Keyed by normalised neighbourhood name."""
    import openpyxl
    try:
        wb = openpyxl.load_workbook(cpath("ochpp_enrol65.xlsx"), read_only=True, data_only=True)
    except FileNotFoundError:
        return {}
    ws = wb["PplEnrol_Phys65pl_2024_TOR"]
    out = {}
    for r in ws.iter_rows(min_row=6, values_only=True):
        if r[0] is None or r[1] is None:
            continue
        enrolled, enr65, pct65 = fnum(r[2]), fnum(r[3]), fnum(r[4])
        if enrolled is None:
            continue
        out[norm_name(r[1])] = dict(enrolled=enrolled, enr65=enr65 or 0, pct65=pct65 or 0)
    return out


def load_ed_visits(fname, _sheet=None):
    """ED visits + population by neighbourhood -> visits per 1,000 (unmet-care proxy)."""
    import openpyxl
    try:
        wb = openpyxl.load_workbook(cpath(fname), read_only=True, data_only=True)
    except FileNotFoundError:
        return {}
    sheet = next((s for s in wb.sheetnames if s.startswith("EDV_All")), wb.sheetnames[-1])
    ws = wb[sheet]
    out = {}
    for r in ws.iter_rows(min_row=7, values_only=True):
        if r[0] is None or r[1] is None:
            continue
        ed_total, pop_total = fnum(r[4]), fnum(r[7])
        if not pop_total:
            continue
        out[norm_name(r[1])] = dict(ed=ed_total or 0, pop=pop_total,
                                    rate=round((ed_total or 0) / pop_total * 1000, 1))
    return out


def load_new_units():
    """Net new dwelling units (building permits 2019+, geocoded to neighbourhoods)
    — a forward-looking signal of patients arriving. Keyed by normalised name."""
    try:
        d = json.load(open(cpath("new_units_by_hood.json")))
    except FileNotFoundError:
        return {}
    return {norm_name(k): v for k, v in d.items()}


def load_ltc():
    try:
        gj = json.load(open(cpath("oh_ltc.geojson")))
    except FileNotFoundError:
        return []
    pts = []
    for f in gj.get("features", []):
        pt = geo.feature_point(f)
        if pt:
            pts.append(dict(lon=pt[0], lat=pt[1],
                            name=(f["properties"].get("ENGLISH_NA") or "").strip()))
    return pts


def load_census():
    import openpyxl
    wb = openpyxl.load_workbook(cpath("census_np2021.xlsx"), read_only=True, data_only=True)
    ws = wb["hd2021_census_profile"]
    rows = list(ws.iter_rows(min_row=1, max_row=max(CENSUS_ROWS.values()) + 1, values_only=True))
    name_row = rows[0]
    ncols = len(name_row)
    out = {}  # keyed by normalised neighbourhood NAME (census numbers != geojson codes)
    for col in range(1, ncols):
        nm = name_row[col]
        if not nm:
            continue
        rec = {k: fnum(rows[r][col]) for k, r in CENSUS_ROWS.items()}
        out[norm_name(nm)] = rec
    return out


# ---------------------------------------------------------------------------
# 3. facilities (Ontario Health points) + OSM offices/walk-ins
# ---------------------------------------------------------------------------
def _oh_points(fname, kind):
    try:
        gj = json.load(open(cpath(fname)))
    except FileNotFoundError:
        return []
    pts = []
    for f in gj.get("features", []):
        pt = geo.feature_point(f)
        if not pt:
            continue
        p = f["properties"]
        name = (p.get("ENGLISH_NA") or p.get("ENGLISH__1") or p.get("NAME") or "").strip()
        pts.append(dict(kind=kind, name=name, lon=pt[0], lat=pt[1]))
    return pts


def load_facilities():
    fac = []
    fac += _oh_points("oh_fht.geojson", "fht")
    fac += _oh_points("oh_chc.geojson", "chc")
    fac += _oh_points("oh_nplc.geojson", "nplc")
    fac += _oh_points("oh_hospital.geojson", "hospital")
    return fac


def load_osm():
    """Return (offices, walkins).
    offices = family-practice / doctor points (amenity=doctors, healthcare=doctor).
    walkins = walk-in / urgent / general clinics (amenity=clinic, healthcare=clinic) —
              the outside-use venues that threaten the continuity bonus.
    """
    path = cpath(C.SOURCES["osm"]["file"])
    offices, walkins = [], []
    if not os.path.exists(path):
        return offices, walkins
    try:
        d = json.load(open(path))
    except Exception:
        return offices, walkins
    for el in d.get("elements", []):
        if el["type"] == "node":
            lat, lon = el.get("lat"), el.get("lon")
        else:
            c = el.get("center") or {}
            lat, lon = c.get("lat"), c.get("lon")
        if lat is None or lon is None:
            continue
        t = el.get("tags", {})
        name = (t.get("name") or "").strip()
        low = name.lower()
        spec = (t.get("healthcare:speciality") or "").lower()
        amen = t.get("amenity", "")
        hc = t.get("healthcare", "")
        explicit_walkin = ("walk" in low) or ("walk" in spec) or ("urgent" in low) \
            or ("urgent" in spec) or (t.get("walk_in") == "yes")
        is_clinic = amen == "clinic" or hc == "clinic"
        is_office = amen == "doctors" or hc == "doctor"
        is_solo = low.startswith("dr ") or low.startswith("dr.") or low.startswith("doctor ")
        rec = dict(name=name, lon=lon, lat=lat, solo=is_solo, walkin=explicit_walkin)
        if is_office and not is_clinic:
            offices.append(rec)
        else:  # clinics (and clinic-tagged offices) = potential outside-use venues
            walkins.append(rec)
    return offices, walkins


# ---------------------------------------------------------------------------
# 4. governance: assign each neighbourhood to a LHIN sub-region
# ---------------------------------------------------------------------------
def load_specialty_osm():
    """Classify specialty POIs: women's-health supply, sports/physio supply,
    and fitness venues (sports-demand signal)."""
    path = cpath("osm_spec.json")
    women, sports, fitness = [], [], []
    if not os.path.exists(path):
        return women, sports, fitness
    try:
        d = json.load(open(path))
    except Exception:
        return women, sports, fitness
    for el in d.get("elements", []):
        if el["type"] == "node":
            lat, lon = el.get("lat"), el.get("lon")
        else:
            c = el.get("center") or {}
            lat, lon = c.get("lat"), c.get("lon")
        if lat is None or lon is None:
            continue
        t = el.get("tags", {})
        name = (t.get("name") or "").strip()
        hc = t.get("healthcare", "")
        spec = (t.get("healthcare:speciality") or "").lower()
        leis = t.get("leisure", "")
        rec = dict(name=name, lon=lon, lat=lat)
        if leis in ("fitness_centre", "sports_centre"):
            fitness.append(rec)
        elif hc == "midwife" or any(k in spec for k in ("gyn", "obstet", "reproduct", "fertil")):
            women.append(rec)
        elif hc == "physiotherapist" or any(k in spec for k in ("physio", "sports")):
            sports.append(rec)
    return women, sports, fitness


def load_demand_osm():
    """Athletic 'incident sites' (where sports injuries originate) and family
    infrastructure (a young-family texture for women's-health demand)."""
    path = cpath("osm_demand.json")
    sports, family = [], []
    if not os.path.exists(path):
        return sports, family
    try:
        d = json.load(open(path))
    except Exception:
        return sports, family
    SPORTS = {"pitch", "track", "sports_centre", "swimming_pool", "ice_rink",
              "stadium", "sports_hall"}
    for el in d.get("elements", []):
        if el["type"] == "node":
            lat, lon = el.get("lat"), el.get("lon")
        else:
            c = el.get("center") or {}
            lat, lon = c.get("lat"), c.get("lon")
        if lat is None or lon is None:
            continue
        t = el.get("tags", {})
        rec = dict(lon=lon, lat=lat)
        if t.get("leisure") in SPORTS:
            sports.append(rec)
        elif t.get("amenity") in ("school", "kindergarten", "childcare") or t.get("leisure") == "playground":
            family.append(rec)
    return sports, family


def load_subregions():
    gj = json.load(open(cpath("oh_lhin_subregions.geojson")))
    subs = []
    for f in gj["features"]:
        p = f["properties"]
        subs.append(dict(
            name=(p.get("SR_NAME_ENG") or "").strip(),
            lhin=p.get("LHIN"),
            geometry=f["geometry"],
        ))
    return subs


def assign_subregion(h, subs):
    for s in subs:
        if geo.point_in_geometry(h["lon"], h["lat"], s["geometry"]):
            return s["name"]
    # fallback: nearest sub-region centroid
    best, bd = None, 1e9
    for s in subs:
        clon, clat = geo.polygon_centroid(s["geometry"])
        d = geo.haversine_km(h["lat"], h["lon"], clat, clon)
        if d < bd:
            bd, best = d, s["name"]
    return best


def count_within(h, points, km):
    return sum(1 for p in points if geo.haversine_km(h["lat"], h["lon"], p["lat"], p["lon"]) <= km)


def nearest_km(h, points):
    if not points:
        return None
    return round(min(geo.haversine_km(h["lat"], h["lon"], p["lat"], p["lon"]) for p in points), 2)


# ---------------------------------------------------------------------------
# main build
# ---------------------------------------------------------------------------
def main():
    hoods = load_neighbourhoods()
    census = load_census()
    ochpp = load_ochpp()
    ed_now = load_ed_visits("ochpp_ed_2325.xlsx")
    ed_prev = load_ed_visits("ochpp_ed_2123.xlsx")
    ltc = load_ltc()
    new_units = load_new_units()
    facilities = load_facilities()
    offices, walkins = load_osm()
    women_sup, sports_sup, fitness = load_specialty_osm()
    sports_fac, family_fac = load_demand_osm()
    sports_sites = fitness + sports_fac   # gyms + pitches/tracks/pools/rinks = injury-origin sites
    subs = load_subregions()

    team_sites = [f for f in facilities if f["kind"] in ("fht", "chc", "nplc")]
    hospitals = [f for f in facilities if f["kind"] == "hospital"]
    # family-practice points for clustering = team sites + observed doctor offices
    fp_points = team_sites + offices
    osm_ok = len(offices) >= 20  # OSM considered usable

    # Locate REAL observed doctor offices inside each neighbourhood. Physician age
    # is not published by area, and resident age is NOT a reliable proxy for it, so
    # we distribute the province-wide retirement count by where practices actually
    # ARE (observed offices) + population — never by how old the residents are.
    offices_in = defaultdict(int)
    for o in offices:
        for code, h in hoods.items():
            if geo.point_in_geometry(o["lon"], o["lat"], h["geometry"]):
                offices_in[code] += 1
                break

    R = C.RETIREMENT
    recs = []
    for code, h in hoods.items():
        c = census.get(norm_name(h["name"]), {})
        pop = c.get("pop") or 0
        sr65 = c.get("sr65") or 0
        lim = c.get("lim_pct") or 0
        imm = c.get("imm_recent") or 0
        senior_pct = (sr65 / pop * 100) if pop else 0
        newcomer_pct = (imm / pop * 100) if pop else 0

        # ---- age-aware capitation (neighbourhood avg $/patient from its age mix) ----
        cap_num = cap_den = 0.0
        for akey, ckey in AGE_TO_CAP.items():
            n = c.get(akey) or 0
            cap_num += n * C.ECON["capitation_by_age"][ckey]
            cap_den += n
        avg_capitation = round(cap_num / cap_den) if cap_den else C.ECON["capitation_base_per_patient"]
        youth_share = ((c.get("a20_24") or 0) + (c.get("a25_29") or 0) + (c.get("a30_34") or 0)
                       + (c.get("a35_39") or 0)) / pop * 100 if pop else 0
        if senior_pct >= 18:
            panel_profile = "senior-heavy"
        elif youth_share >= 34:
            panel_profile = "young"
        else:
            panel_profile = "balanced"

        # ---- area maturity (dwelling construction period) ----
        ct = c.get("constr_total") or 0
        pct_pre1980 = round(((c.get("constr_pre1961") or 0) + (c.get("constr_1961_80") or 0))
                            / ct * 100, 1) if ct else None
        # ---- population churn (5-year movers) ----
        mt = c.get("mov5_total") or 0
        mover_rate = round((c.get("mov5_movers") or 0) / mt * 100, 1) if mt else None
        dwell_value = c.get("avg_dwell_value")
        # ---- ED visits (unmet primary-care proxy) + trend ----
        edn = ed_now.get(norm_name(h["name"]))
        edp = ed_prev.get(norm_name(h["name"]))
        ed_rate = edn["rate"] if edn else None
        ed_rate_prev = edp["rate"] if edp else None
        ed_trend = round(ed_rate - ed_rate_prev, 1) if (ed_rate and ed_rate_prev) else None
        # ---- LTC homes nearby (concentrated elderly demand) ----
        ltc_near = count_within(h, ltc, 2.0)
        # ---- development pipeline: net new dwelling units (future residents) ----
        new_dwellings = new_units.get(norm_name(h["name"]), 0)

        # specialty demand age bands (totals; see SPECIALTY note on sex proxy)
        repro = sum((c.get(k) or 0) for k in ("a15_19", "a20_24", "a25_29", "a30_34",
                                              "a35_39", "a40_44", "a45_49"))
        active = sum((c.get(k) or 0) for k in ("a15_19", "a20_24", "a25_29", "a30_34",
                                               "a35_39", "a40_44"))
        births0_4 = c.get("a0_4") or 0
        SP = C.SPECIALTY
        women_sup_near = count_within(h, women_sup, SP["supply_radius_km"])
        sports_sup_near = count_within(h, sports_sup, SP["supply_radius_km"])
        sports_sites_near = count_within(h, sports_sites, SP["demand_facility_radius_km"])
        family_near = count_within(h, family_fac, SP["demand_facility_radius_km"])

        sub = assign_subregion(h, subs)

        team_near = count_within(h, team_sites, C.SUPPLY["team_catchment_km"])
        team_nearest = nearest_km(h, team_sites)
        hosp_near = count_within(h, hospitals, 3.0)
        fp_within = count_within(h, fp_points, C.FHO["cluster_radius_km"])
        walk_within = count_within(h, walkins, C.CONTINUITY["radius_km"]) if osm_ok else None
        solo_obs = sum(1 for o in offices if o["solo"]
                       and geo.haversine_km(h["lat"], h["lon"], o["lat"], o["lon"]) <= 1.5)

        # retirement signal — MEASURED where OCHPP has it (count of enrolled patients
        # whose family physician is 65+), else fall back to the provincial-rate proxy.
        och = ochpp.get(norm_name(h["name"]))
        if och:
            enrolled = och["enrolled"]
            pct65 = och["pct65"]
            est_orphaned = och["enr65"]                       # measured count at risk
            est_retiring = est_orphaned / R["avg_solo_roster"]
            measured = True
        else:
            enrolled = None
            pct65 = None
            est_fps = pop * 0.88 / R["avg_solo_roster"] if pop else 0
            est_retiring = est_fps * R["pct_fps_65plus"]
            est_orphaned = est_retiring * R["avg_solo_roster"]
            measured = False
        enrol_rate = (enrolled / pop * 100) if (enrolled and pop) else None

        team_per_10k = (team_near / pop * 10000) if pop else 0

        recs.append(dict(
            code=code, name=h["name"], lon=round(h["lon"], 5), lat=round(h["lat"], 5),
            area_km2=h["area_km2"], subregion=sub,
            pop=int(pop), senior_pct=round(senior_pct, 1), lowincome_pct=round(lim, 1),
            newcomer_pct=round(newcomer_pct, 1),
            team_near=team_near, team_nearest_km=team_nearest, team_per_10k=round(team_per_10k, 2),
            hospitals_3km=hosp_near,
            fp_within_5km=fp_within,
            walkins_3km=walk_within,
            solo_offices_obs=solo_obs,
            offices_in_hood=offices_in.get(code, 0),
            repro_pop=int(repro), active_pop=int(active), children_0_4=int(births0_4),
            women_supply_near=women_sup_near, sports_supply_near=sports_sup_near,
            sports_sites_near=sports_sites_near, family_near=family_near,
            enrolled=int(enrolled) if enrolled else None,
            pct_on_65plus_doc=round(pct65, 1) if pct65 is not None else None,
            enrol_rate_pct=round(enrol_rate, 1) if enrol_rate is not None else None,
            retirement_measured=measured,
            avg_capitation=avg_capitation, panel_profile=panel_profile,
            youth_share=round(youth_share, 1),
            pct_pre1980=pct_pre1980, mover_rate_5yr=mover_rate,
            avg_dwell_value=int(dwell_value) if dwell_value else None,
            ed_rate=ed_rate, ed_trend=ed_trend, ltc_near=ltc_near,
            new_dwellings=int(new_dwellings),
            future_residents=int(new_dwellings * 1.9),  # ~1.9 persons/new unit (Toronto avg)
            est_retiring_practices=round(est_retiring, 1),
            est_orphaned_patients=int(round(est_orphaned)),
        ))

    # ---- for any neighbourhood WITHOUT measured OCHPP data, distribute the
    #      provincial-rate estimate by observed practice sites (45%) + population (55%).
    #      Measured neighbourhoods keep their real OCHPP values untouched. -----------
    unmeasured = [r for r in recs if not r["retirement_measured"]]
    if osm_ok and unmeasured:
        tot_ret = sum(r["est_retiring_practices"] for r in unmeasured) or 1
        tot_pop = sum(r["pop"] for r in unmeasured) or 1
        tot_off = sum(r["offices_in_hood"] for r in unmeasured) or 1
        for r in unmeasured:
            share = 0.55 * (r["pop"] / tot_pop) + 0.45 * (r["offices_in_hood"] / tot_off)
            blended = tot_ret * share
            r["est_retiring_practices"] = round(blended, 1)
            r["est_orphaned_patients"] = int(round(blended * R["avg_solo_roster"]))

    # ---- percentile-based scores (across the 158) --------------------------
    def col(key): return [r[key] for r in recs]

    sr_rank = percentile_ranks(col("senior_pct"))
    lim_rank = percentile_ranks(col("lowincome_pct"))
    imm_rank = percentile_ranks(col("newcomer_pct"))
    pop_rank = percentile_ranks(col("pop"))
    teamacc_rank = percentile_ranks(col("team_per_10k"))  # high = well supplied
    ret_rank = percentile_ranks(col("est_retiring_practices"))

    for i, r in enumerate(recs):
        # NEED: demand up, existing team supply down
        demand = (0.30 * sr_rank[i] + 0.22 * lim_rank[i] +
                  0.20 * imm_rank[i] + 0.28 * pop_rank[i])
        need = demand * (1 - 0.35 * teamacc_rank[i])   # discount where teams already dense
        r["need_score"] = round(100 * need)
        r["retirement_score"] = round(100 * ret_rank[i])

        # CLUSTERING (FHO+ route): want >= min_physicians family-practice pts within radius
        r["cluster_feasible"] = r["fp_within_5km"] >= C.FHO["min_physicians"]
        r["clustering_score"] = round(100 * min(1.0, r["fp_within_5km"] / (2 * C.FHO["min_physicians"])))

        # STEP-IN EASE (the Layer-1 balance): can you enter via an EXISTING funded
        # team (join an FHT/CHC/NPLC) OR via an FHO+ you assemble? Either route works
        # — and the IPCT funding stream does NOT require 6 physicians.
        team_join = min(1.0, r["team_near"] / 2.0)         # 2+ nearby teams => easy join
        fho_feas = min(1.0, r["fp_within_5km"] / (2 * C.FHO["min_physicians"]))
        r["stepin_score"] = round(100 * max(team_join, fho_feas))
        if r["team_near"] >= 1 and team_join >= fho_feas:
            r["stepin_route"] = "join an existing funded team nearby"
        elif r["cluster_feasible"]:
            r["stepin_route"] = "assemble or join an FHO+ (6+ docs nearby)"
        else:
            r["stepin_route"] = "thin — NP-led/single-MD IPCT bid, or recruit partners"

        # CONTINUITY (defensibility: higher = safer). Needs walk-in data.
        r["continuity_confident"] = r["walkins_3km"] is not None

    # continuity scored via percentile of walk-ins (only where we have data)
    if any(r["continuity_confident"] for r in recs):
        wk = [(r["walkins_3km"] or 0) for r in recs]
        wk_rank = percentile_ranks(wk)
        for i, r in enumerate(recs):
            r["continuity_score"] = round(100 * (1 - wk_rank[i])) if r["continuity_confident"] else 50
            band = "low"
            for thr, lbl in C.CONTINUITY["bands"]:
                if (r["walkins_3km"] or 0) >= thr:
                    band = lbl
            r["walkin_risk_band"] = band if r["continuity_confident"] else "unknown"
    else:
        for r in recs:
            r["continuity_score"] = 50
            r["walkin_risk_band"] = "unknown"

    # ---- OHT winnability at sub-region level ------------------------------
    by_sub = defaultdict(list)
    for r in recs:
        by_sub[r["subregion"]].append(r)
    sub_stats = {}
    for name, members in by_sub.items():
        tot_pop = sum(m["pop"] for m in members) or 1
        avg_need = sum(m["need_score"] for m in members) / len(members)
        hosp = sum(m["hospitals_3km"] for m in members)
        hosp_dom = hosp / (tot_pop / 100000)  # hospitals per 100k pop
        sub_stats[name] = dict(pop=tot_pop, avg_need=avg_need, hosp_dom=hosp_dom,
                               n=len(members),
                               est_orphaned=sum(m["est_orphaned_patients"] for m in members))
    names = list(sub_stats)
    need_rank = percentile_ranks([sub_stats[n]["avg_need"] for n in names])
    dom_rank = percentile_ranks([sub_stats[n]["hosp_dom"] for n in names])
    for i, n in enumerate(names):
        # IPCT reality: dominated by unattachment/high-need (quota + scoring),
        # with hospital-anchored OHT politics as friction.
        sub_stats[n]["winnability"] = round(100 * (
            C.IPCT["weight_need"] * need_rank[i] +
            C.IPCT["weight_hospital_friction"] * (1 - dom_rank[i])))
        sub_stats[n]["hospital_dominated"] = dom_rank[i] > 0.6
    for r in recs:
        r["oht_winnability_score"] = sub_stats[r["subregion"]]["winnability"]
        r["oht_hospital_dominated"] = sub_stats[r["subregion"]]["hospital_dominated"]

    # ---- economics: neighbourhood-specific lease from avg dwelling value ----
    E = C.ECON
    dvals = [r["avg_dwell_value"] for r in recs if r["avg_dwell_value"]]
    city_median_dv = sorted(dvals)[len(dvals) // 2] if dvals else 1
    for r in recs:
        dv = r["avg_dwell_value"]
        if dv:
            lease = E["lease_base_mid"] * (dv / city_median_dv)
            r["lease_sqft"] = int(round(max(E["lease_min"], min(E["lease_max"], lease))))
        else:  # fallback: core vs inner-suburb by distance to downtown
            dcore = geo.haversine_km(r["lat"], r["lon"], C.CORE["lat"], C.CORE["lon"])
            r["lease_sqft"] = E["lease_downtown_sqft"] if dcore <= 6.0 else E["lease_suburb_sqft"]
        r["lease_tier"] = ("premium" if r["lease_sqft"] >= 68 else
                           "mid" if r["lease_sqft"] >= 48 else "value")

    pr = percentile_ranks([r["lease_sqft"] for r in recs])
    for i, r in enumerate(recs):
        r["econ_pressure_score"] = round(100 * (1 - pr[i]))  # higher = less rent pressure

    # ---- opportunity score + tier -----------------------------------------
    W = C.WEIGHTS
    wsum = sum(W.values())
    for r in recs:
        opp = (W["need"] * r["need_score"] + W["retirement"] * r["retirement_score"] +
               W["stepin"] * r["stepin_score"] +
               W["oht_winnability"] * r["oht_winnability_score"] +
               W["continuity"] * r["continuity_score"]) / wsum
        r["opportunity_score"] = round(opp)
        strong_need = r["need_score"] >= C.TIER["need_strong"]
        strong_ret = r["retirement_score"] >= C.TIER["retirement_strong"]
        r["tier"] = "A" if (strong_need and strong_ret) else ("B" if (strong_need or strong_ret) else "C")

    # ---- specialty vertical layers (women's health, sports medicine) --------
    SP = C.SPECIALTY
    repro_rank = percentile_ranks(col("repro_pop"))
    births_rank = percentile_ranks(col("children_0_4"))
    active_rank = percentile_ranks(col("active_pop"))
    sites_rank = percentile_ranks(col("sports_sites_near"))   # proximity to injury-origin sites
    family_rank = percentile_ranks(col("family_near"))        # young-family texture
    wsup_rank = percentile_ranks(col("women_supply_near"))
    ssup_rank = percentile_ranks(col("sports_supply_near"))
    for i, r in enumerate(recs):
        # women's health: reproductive-age + maternity + young-family texture + under-screened
        wdemand = (0.38 * repro_rank[i] + 0.20 * births_rank[i] + 0.15 * family_rank[i] +
                   0.15 * imm_rank[i] + 0.12 * sr_rank[i])
        r["women_health_score"] = round(100 * wdemand * (1 - SP["supply_discount"] * wsup_rank[i]))
        # sports medicine: active-age population + proximity to athletic facilities (injury sites)
        sdemand = 0.40 * active_rank[i] + 0.60 * sites_rank[i]
        r["sports_med_score"] = round(100 * sdemand * (1 - SP["supply_discount"] * ssup_rank[i]))

    # ---- measured attachment gap (where people are NOT formally enrolled) --------
    er_rank = percentile_ranks([(r["enrol_rate_pct"] or 0) for r in recs])
    # ---- unmet primary-care need (ED visits per capita) and rising demand --------
    ed_rank = percentile_ranks([(r["ed_rate"] or 0) for r in recs])
    mov_rank = percentile_ranks([(r["mover_rate_5yr"] or 0) for r in recs])
    edt_rank = percentile_ranks([(r["ed_trend"] or 0) for r in recs])
    dev_rank = percentile_ranks([r["new_dwellings"] for r in recs])
    for i, r in enumerate(recs):
        # high score = low formal-enrolment rate = more un-rostered patients to attach
        r["attachment_gap_score"] = round(100 * (1 - er_rank[i]))
        # high ED per-capita = unmet primary-care access
        r["unmet_need_score"] = round(100 * ed_rank[i])
        # development pipeline: net new homes being built = future residents arriving
        r["development_score"] = round(100 * dev_rank[i])
        # rising demand = new housing (forward) + churn + rising ED use + newcomers
        r["growth_score"] = round(100 * (0.35 * dev_rank[i] + 0.28 * mov_rank[i] +
                                         0.22 * edt_rank[i] + 0.15 * imm_rank[i]))
        # IPCT award-fit: mirrors the REAL published selection criteria — net new
        # attachment of un-rostered patients (dominant) + unmet access + OHT gating.
        # (Ontario funded 78 teams in 2024 and 130 in 2025, chosen on postal-code
        #  unattachment + Health Care Connect waitlist.)
        r["ipct_fit_score"] = round(0.50 * r["attachment_gap_score"] +
                                    0.30 * r["unmet_need_score"] +
                                    0.20 * r["oht_winnability_score"])

        # ---- Axis 2: GENERALIST (comprehensive rostered panel) vs FOCUSED (vertical) ----
        # Generalist fit: rosterable comprehensive demand you can hold long-term.
        r["generalist_fit_score"] = round(
            0.28 * r["need_score"] + 0.24 * r["attachment_gap_score"] +
            0.20 * r["retirement_score"] + 0.16 * r["stepin_score"] +
            0.12 * r["continuity_score"])
        # Focused-practice fit: best specialty vertical (FFS/focused roster, tolerates episodic).
        best = max(r["women_health_score"], r["sports_med_score"])
        r["focused_fit_score"] = round(min(100, best + 0.10 * (100 - r["continuity_score"])))
        r["best_specialty"] = ("women's health" if r["women_health_score"] >= r["sports_med_score"]
                               else "sports medicine")

    # ---- recommended clinic model (geographic segmentation) ----------------
    for r in recs:
        r["recommended_model"], r["model_rationale"], r["model_size"] = recommend_model(r)
        r["specialty_flag"] = ("women's health" if r["women_health_score"] >= 70 else
                               "sports medicine" if r["sports_med_score"] >= 70 else None)

    # ---- auto-written pitch (young-MD takeover framing) -------------------
    for r in recs:
        r["pitch"] = write_pitch(r, sub_stats.get(r["subregion"], {}))

    # ---- economics baseline sample ----------------------------------------
    for r in recs:
        r["econ_sample"] = econ_sample(r)

    write_outputs(recs, hoods, subs, sub_stats, facilities, offices, walkins, osm_ok,
                  women_sup, sports_sup, fitness, ltc)
    recs.sort(key=lambda r: -r["opportunity_score"])
    print(f"Built {len(recs)} neighbourhoods. OSM usable: {osm_ok} "
          f"(offices={len(offices)}, walkins={len(walkins)}).")
    print("Top 8 opportunities:")
    for r in recs[:8]:
        print(f"  {r['opportunity_score']:3d}  Tier {r['tier']}  {r['name']} "
              f"({r['subregion']}) — need {r['need_score']}, retire {r['retirement_score']}, "
              f"cluster {r['clustering_score']}, OHT {r['oht_winnability_score']}")


def _counts(labels):
    out = {}
    for x in labels:
        out[x] = out.get(x, 0) + 1
    return out


def recommend_model(r):
    """Pick the funding/size model that best fits a neighbourhood's measured signals,
    focused on the three entry paths that matter: FHO+ succession, IPCT/NP-led, Solo FFS.
    Returns (label, rationale, size_note)."""
    gap = r["attachment_gap_score"]; ret = r["retirement_score"]
    win = r["oht_winnability_score"]; cont = r["continuity_score"]
    team = r["team_near"]; cluster = r["cluster_feasible"]; need = r["need_score"]
    young = r["panel_profile"] == "young"
    panels = round((r["est_orphaned_patients"] or 0) / 1400, 1)
    size = (f"Retiring pipeline ≈ {panels} clinician panel(s) (~1,300–1,500 patients each); "
            f"{r['enrol_rate_pct']:.0f}% currently enrolled; ${r['avg_capitation']}/patient age-adjusted."
            if r.get("enrol_rate_pct") is not None else f"Retiring pipeline ≈ {panels} clinician panel(s).")

    # FHO+ succession — inherit retiring rosters and slot into blended capitation
    if ret >= 58 and (cluster or team >= 1):
        return ("Family Health Organization succession",
                "High MEASURED retirement exposure with a Family Health Organization (FHO+) or nearby team to slot into — take over the "
                "inherited rosters and step into blended capitation. Needs ~6 MDs total, but you "
                "join an existing group rather than assemble one.", size)
    # IPCT / NP-led team — win salaried staff to attach the un-rostered
    if gap >= 58 and win >= 58:
        return ("Interprofessional team (nurse-practitioner-led)",
                "Many un-rostered patients in a winnable Ontario Health Team — bid for Interprofessional Primary Care Team funding to attach them. "
                "Can be nurse-practitioner-led or a single physician + salaried staff; no 6-doctor requirement.", size)
    # Solo FFS — the lean entry path, three flavours
    if young and gap >= 48:
        return ("Solo fee-for-service — young sticky panel",
                "Young, low-acuity, mostly un-rostered. Low $/patient but low effort per patient: "
                "roster a sticky panel you own for routine and multi-week episodes (not one-and-done "
                "walk-in). Lean headcount, low burnout — a stable solo book of business.", size)
    if ret >= 52:
        return ("Solo fee-for-service — practice takeover",
                "Retiring capacity but thin team scaffolding nearby — take over a practice solo; "
                "bid IPCT later once you have a base.", size)
    if need >= 50 or gap >= 50:
        return ("Solo fee-for-service — build a panel",
                "Real underlying need but no obvious retiring practice or team to join — start lean "
                "and roster a panel over time.", size)
    return ("Lower priority", "Signals are modest across the board here.", size)


def econ_sample(r):
    E = C.ECON
    roster = C.RETIREMENT["avg_solo_roster"]
    cap = r.get("avg_capitation") or E["capitation_base_per_patient"]  # age-adjusted
    gross = roster * cap
    lease = r["lease_sqft"] * E["clinic_sqft"]
    moa = E["moa_salary"]
    owner_net = gross - lease - moa
    associate_net = round(gross * E["associate_split"])
    return dict(roster=roster, cap=cap, gross=int(gross), lease=int(lease), moa=int(moa),
                owner_net=int(owner_net), associate_net=associate_net,
                delta=int(owner_net - associate_net))


def write_pitch(r, sub):
    p = []
    p.append(
        f"{r['name']} has about {r['pop']:,} residents, {r['senior_pct']}% of them seniors "
        f"— a population that leans heavily on a family doctor."
    )
    if r.get("retirement_measured"):
        p.append(
            f"MEASURED (OCHPP/ICES, 2024): {r['pct_on_65plus_doc']}% of enrolled patients here — "
            f"about {r['est_orphaned_patients']:,} people — are with a family doctor aged 65+. "
            f"That's the real pipeline of soon-to-be-orphaned patients to take over, not an estimate."
        )
    else:
        p.append(
            f"We estimate ~{r['est_retiring_practices']:.0f} family practices here are led by a "
            f"near-retirement physician (provincial-rate fallback — no measured OCHPP value), "
            f"putting roughly {r['est_orphaned_patients']:,} patients at risk."
        )
    if r.get("enrol_rate_pct") is not None:
        p.append(
            f"About {r['enrol_rate_pct']:.0f}% of residents are formally enrolled with a family doctor "
            f"here (Ontario Community Health Profiles Partnership, 2024) — the rest are the un-rostered patients an Ontario Health Team most wants attached."
        )
    if r.get("new_dwellings", 0) >= 500:
        p.append(
            f"Forward look: ~{r['new_dwellings']:,} new homes are in the building-permit pipeline here "
            f"(≈{r['future_residents']:,} future residents) — demand is arriving, not just present. "
            f"Rostering early means you grow with the neighbourhood."
        )
    p.append(
        f"Stepping in here: {r['stepin_route']}. {r['team_near']} funded team clinic(s) sit within "
        f"{C.SUPPLY['team_catchment_km']:.0f} km and {r['fp_within_5km']} family-practice points within "
        f"{C.FHO['cluster_radius_km']:.0f} km (a Family Health Organization needs {C.FHO['min_physicians']}). Remember the "
        f"Interprofessional Primary Care Team funding stream can be nurse-practitioner-led or single-physician — you don't need 6 doctors to win salaried staff."
    )
    if r["walkin_risk_band"] == "unknown":
        p.append("Walk-in density could not be measured here (map data gap) — verify locally "
                 "before counting on the continuity bonus.")
    else:
        p.append(
            f"Walk-in clinics nearby: {r['walkins_3km']} within {C.CONTINUITY['radius_km']:.0f} km "
            f"({r['walkin_risk_band']} outside-use risk). Offer same-day access to protect the "
            f"{C.CONTINUITY['continuity_threshold_pct']}% continuity bonus and avoid the "
            f"up-to-{C.CONTINUITY['max_clawback_pct']}% clawback."
        )
    dom = "hospital-dominated (tougher endorsement politics)" if r["oht_hospital_dominated"] else "community-led"
    p.append(
        f"Permission slip: this is the {r['subregion']} sub-region ({dom}). The Interprofessional Primary Care Team funding call is "
        f"scored mainly on attaching unattached patients and is gated by the Ontario Health Team — so bring a succession "
        f"plan that absorbs the ~{sub.get('est_orphaned', 0):,} patients its retiring doctors will orphan, "
        f"and the Ontario Health Team has a direct reason to spend one of its submission slots on you."
    )
    es = econ_sample(r)
    p.append(
        f"Takeover math (editable): a ~{es['roster']:,}-patient inherited roster ≈ "
        f"${es['gross']:,} gross capitation; after ~${es['lease']:,} {r['lease_tier']} lease and "
        f"${es['moa']:,} staff, est. net ~${es['owner_net']:,} as owner vs ~${es['associate_net']:,} "
        f"on a 70/30 associate split."
    )
    return p


def write_outputs(recs, hoods, subs, sub_stats, facilities, offices, walkins, osm_ok,
                  women_sup=None, sports_sup=None, fitness=None, ltc=None):
    women_sup = women_sup or []; sports_sup = sports_sup or []; fitness = fitness or []
    ltc = ltc or []
    os.makedirs(opath(""), exist_ok=True)

    # neighbourhoods as GeoJSON with all computed props
    feats = []
    for r in recs:
        g = hoods[r["code"]]["geometry"]
        props = {k: v for k, v in r.items()}
        feats.append(dict(type="Feature", geometry=g, properties=props))
    json.dump(dict(type="FeatureCollection", features=feats),
              open(opath("neighbourhoods.geojson"), "w"))

    # sub-region polygons (governance overlay)
    sfeats = []
    for s in subs:
        st = sub_stats.get(s["name"], {})
        sfeats.append(dict(type="Feature", geometry=s["geometry"], properties=dict(
            name=s["name"], lhin=s["lhin"],
            winnability=st.get("winnability"), avg_need=round(st.get("avg_need", 0)),
            hospital_dominated=st.get("hospital_dominated"),
            est_orphaned=st.get("est_orphaned"), pop=st.get("pop"))))
    json.dump(dict(type="FeatureCollection", features=sfeats),
              open(opath("subregions.geojson"), "w"))

    # facilities for map markers
    json.dump(dict(
        facilities=facilities,
        osm_offices=offices,
        osm_walkins=walkins,
        women_supply=women_sup,
        sports_supply=sports_sup,
        fitness=fitness,
        ltc=ltc,
    ), open(opath("facilities.json"), "w"))

    # summary / methodology / vintage
    ranked = sorted(recs, key=lambda r: -r["opportunity_score"])
    summary = dict(
        city=C.CITY, province=C.PROVINCE, build_date=C.BUILD_DATE,
        n_neighbourhoods=len(recs),
        totals=dict(
            population=sum(r["pop"] for r in recs),
            est_retiring_practices=round(sum(r["est_retiring_practices"] for r in recs)),
            est_orphaned_patients=sum(r["est_orphaned_patients"] for r in recs),
            team_sites=len([f for f in facilities if f["kind"] in ("fht", "chc", "nplc")]),
            hospitals=len([f for f in facilities if f["kind"] == "hospital"]),
            osm_offices=len(offices), osm_walkins=len(walkins),
            women_supply=len(women_sup), sports_supply=len(sports_sup), fitness=len(fitness),
        ),
        tier_counts={t: sum(1 for r in recs if r["tier"] == t) for t in ("A", "B", "C")},
        model_counts=_counts([r["recommended_model"] for r in recs]),
        top_targets=[dict(code=r["code"], name=r["name"], subregion=r["subregion"],
                          opportunity=r["opportunity_score"], tier=r["tier"])
                     for r in ranked[:15]],
        subregions=[dict(name=n, **{k: v for k, v in st.items()}) for n, st in
                    sorted(sub_stats.items(), key=lambda kv: -(kv[1].get("winnability") or 0))],
        weights=C.WEIGHTS,
        econ_assumptions=C.ECON,
        retirement_assumptions=C.RETIREMENT,
        continuity=C.CONTINUITY,
        fho=C.FHO,
        ipct=C.IPCT,
        specialty=C.SPECIALTY,
        osm_usable=osm_ok,
        sources=C.SOURCES,
    )
    json.dump(summary, open(opath("summary.json"), "w"), default=str)

    # CSV lead list
    cols = ["code", "name", "subregion", "tier", "recommended_model", "opportunity_score",
            "need_score", "retirement_score", "attachment_gap_score", "stepin_score",
            "continuity_score", "oht_winnability_score", "women_health_score",
            "sports_med_score", "pop", "senior_pct", "pct_on_65plus_doc", "enrol_rate_pct",
            "est_orphaned_patients", "fp_within_5km", "walkins_3km", "team_near", "lease_tier"]
    with open(opath("leads.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in ranked:
            w.writerow(r)


if __name__ == "__main__":
    main()
