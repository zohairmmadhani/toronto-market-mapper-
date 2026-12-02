"""
Open Territory — Toronto edition.  Single control panel.

Everything the pipeline needs to know lives here: where the real source files
are, the thresholds that turn raw numbers into signals, and the documented
assumptions behind the economics estimator.  Change a number here and rerun
`python pipeline/build.py` — nothing else needs touching.

Design rule inherited from the US blueprint: NO BLACK BOX.  Every number the
tool shows must trace back to a real source + date, or to an assumption that is
written down right here in the open.
"""

from datetime import date

# ----------------------------------------------------------------------------
# Scope
# ----------------------------------------------------------------------------
CITY = "Toronto"
PROVINCE = "Ontario"
BUILD_DATE = date.today().isoformat()

# ----------------------------------------------------------------------------
# Real source files (downloaded by pipeline/fetch_sources.py into cache/)
# Each entry: (filename, human label, source org, vintage, url)
# ----------------------------------------------------------------------------
CACHE_DIR = "pipeline/cache"
OUT_DIR = "web/data"

SOURCES = {
    "neighbourhoods": dict(
        file="toronto_neighbourhoods.geojson",
        label="Toronto Neighbourhoods (158-model boundaries)",
        org="City of Toronto Open Data",
        vintage="2021 model",
        url="https://open.toronto.ca/dataset/neighbourhoods/",
    ),
    "census": dict(
        file="census_np2021.xlsx",
        label="Neighbourhood Profiles (2021 Census, 158-model)",
        org="City of Toronto Open Data / Statistics Canada",
        vintage="2021 Census",
        url="https://open.toronto.ca/dataset/neighbourhood-profiles/",
    ),
    "inspire": dict(
        file="inspire_ontario.xlsx",
        label="Primary Care Data Reports — patient characteristics by attachment (Ontario)",
        org="INSPIRE-PHC",
        vintage="2026-04-16",
        url="https://inspire-phc.org/primary-care-data-reports/",
    ),
    "oh_geographies": dict(
        file="(multiple oh_*.geojson)",
        label="Ontario Government & Census Geographies for Health Planning (FHTs, CHCs, NP-led clinics, hospitals, LHIN sub-regions)",
        org="Ontario Health",
        vintage="2024",
        url="https://www.arcgis.com/home/item.html?id=96f051bb86754ff3aa8d121bbe6b2685",
    ),
    "osm": dict(
        file="osm_health.json",
        label="Doctor offices, clinics & walk-ins (OpenStreetMap)",
        org="OpenStreetMap contributors (ODbL)",
        vintage=BUILD_DATE,
        url="https://www.openstreetmap.org/",
    ),
}

# ----------------------------------------------------------------------------
# Toronto geographic bounding box (used for fetching + map fit)
# ----------------------------------------------------------------------------
BBOX = dict(south=43.58, west=-79.64, north=43.86, east=-79.12)
CORE = dict(lat=43.6532, lon=-79.3832)  # roughly Yonge & Queen / downtown core

# ----------------------------------------------------------------------------
# Layer 1 — the vulnerable "winding-down solo practice" proxy
# ----------------------------------------------------------------------------
# Ontario has NO open per-doctor billing or age file (CPSO bulk data is
# by-request and explicitly not released for commercial use).  So we build a
# TRANSPARENT PROXY, anchored to published provincial research, not a black box:
#
#   - OpenStreetMap "Dr. <name>" offices are treated as SOLO practices
#     (a practice named after one person ~ a sole practitioner).
#   - We apply the published province-wide rate of family physicians aged 65+
#     to estimate how many of those solo practices are led by a near-retirement
#     doctor likely to wind down within ~5 years.
#
# Sources (real, cited in the UI):
#   ICES / INSPIRE-PHC: 1,742,601 Ontarians (15.5%) were attached to a family
#   physician aged 65+ by 2022; ~13.9% of comprehensive FPs were 65+ (2019).
RETIREMENT = dict(
    pct_fps_65plus=0.139,          # share of comprehensive FPs aged 65+ (ICES 2019)
    pct_patients_on_65plus=0.155,  # share of patients attached to a 65+ FP (2022)
    avg_solo_roster=1300,          # typical solo family-practice roster size
    horizon_years=5,
    source="ICES / INSPIRE-PHC (2019–2022)",
)

# ----------------------------------------------------------------------------
# Layer 2 — FHO+ clustering feasibility (the "6-doctor team rule")
# ----------------------------------------------------------------------------
# To join or form a funded team model you need family docs clustered near each
# other.  We count family-practice points within a radius of each candidate.
FHO = dict(
    min_physicians=6,       # FHO+ / team model minimum
    cluster_radius_km=5.0,  # provincial proximity expectation for a group
)

# ----------------------------------------------------------------------------
# Layer 3 — continuity / walk-in "outside-use" penalty risk
# ----------------------------------------------------------------------------
# Under blended capitation, if rostered patients use outside walk-ins too much,
# the clinic loses up to ~15% of its capitation.  Dense walk-in surroundings =
# higher clawback risk.
CONTINUITY = dict(
    radius_km=3.0,
    max_clawback_pct=15,
    continuity_threshold_pct=75,  # the access/continuity bar
    # walk-ins within radius -> risk band
    bands=[(0, "low"), (3, "moderate"), (7, "elevated"), (12, "high")],
)

# ----------------------------------------------------------------------------
# Supply / access
# ----------------------------------------------------------------------------
SUPPLY = dict(
    team_catchment_km=2.0,   # a team clinic "serves" this far
)

# ----------------------------------------------------------------------------
# Economics estimator — DOCUMENTED, EDITABLE assumptions (not scraped live)
# These are the defaults the in-app calculator starts from; the user can change
# every one of them in the UI.  Each carries a plain-English basis.
# ----------------------------------------------------------------------------
ECON = dict(
    capitation_base_per_patient=165,   # $/rostered patient/yr, age-sex blended FHO base (approx.)
    capitation_basis="Approx. blended FHO/FHO+ age-sex adjusted base capitation per rostered patient per year.",
    lease_downtown_sqft=70,            # $/sqft/yr gross, Class B medical, core
    lease_suburb_sqft=45,              # $/sqft/yr gross, inner suburbs
    lease_basis="Toronto Class B medical retail, gross (incl. TMI); core vs inner-suburb range.",
    clinic_sqft=2000,                  # typical 2-3 provider clinic footprint
    moa_salary=55000,                  # medical office assistant fully-loaded
    moa_per_providers=2,               # 1 MOA per 2 providers
    associate_split=0.70,              # the 70/30 associate deal they are leaving
    moa_basis="MOA fully-loaded salary at Toronto rates; ~1 per 2 providers.",
)

# ----------------------------------------------------------------------------
# Opportunity scoring weights (0..1, need not sum to 1 — normalised at build)
# Framed for a YOUNG MD looking to TAKE OVER a retiring practice.
# ----------------------------------------------------------------------------
WEIGHTS = dict(
    need=0.34,            # unmet demand / access gap (want HIGH)
    retirement=0.26,      # density of winding-down solo practices to take over (want HIGH)
    clustering=0.16,      # can you assemble/join an FHO+ (want HIGH)
    oht_winnability=0.12, # likely to win the OHT "permission slip" (want HIGH)
    continuity=0.12,      # walk-in clawback risk (want LOW -> inverted)
)

# Priority tiers (simple, explainable booleans combined)
TIER = dict(
    need_strong=60,          # need score >= -> "high need"
    retirement_strong=50,    # retirement score >= -> "takeover supply"
    continuity_safe=55,      # continuity score >= (already inverted) -> "defensible"
)
