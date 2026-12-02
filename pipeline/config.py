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
        org="INSPIRE Primary Health Care (INSPIRE-PHC)",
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
        org="OpenStreetMap contributors (Open Database Licence)",
        vintage=BUILD_DATE,
        url="https://www.openstreetmap.org/",
    ),
    "ochpp": dict(
        file="ochpp_enrol65.xlsx",
        label="People formally enrolled & % attached to a family physician aged 65+, by neighbourhood (MEASURED)",
        org="Ontario Community Health Profiles Partnership (ICES / Client Agency Program Enrolment)",
        vintage="2024-03-31",
        url="https://www.ontariohealthprofiles.ca/",
    ),
    "ed_visits": dict(
        file="ochpp_ed_2325.xlsx",
        label="Emergency-department visits per capita by neighbourhood (unmet primary-care proxy), 2023-25 & 2021-23",
        org="Ontario Community Health Profiles Partnership (ICES)",
        vintage="2023-2025",
        url="https://www.ontariohealthprofiles.ca/",
    ),
    "ltc": dict(
        file="oh_ltc.geojson",
        label="Long-term care home locations (concentrated elderly primary-care demand)",
        org="Ontario Health",
        vintage="2024",
        url="https://www.arcgis.com/home/item.html?id=96f051bb86754ff3aa8d121bbe6b2685",
    ),
    "permits": dict(
        file="new_units_by_hood.json",
        label="Net new dwelling units (active building permits 2019+), geocoded to neighbourhoods via the City address repository — a forward look at where residents (future patients) are arriving",
        org="City of Toronto Open Data (Building Permits + Address Points)",
        vintage="2019–present",
        url="https://open.toronto.ca/dataset/building-permits-active-permits/",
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
    pct_fps_65plus=0.139,          # share of comprehensive FPs aged 65+ (ICES 2019) — fallback only
    pct_patients_on_65plus=0.155,  # share of patients attached to a 65+ FP (2022) — provincial
    avg_solo_roster=1300,          # typical solo family-practice roster size
    horizon_years=5,
    source="ICES / INSPIRE-PHC (2019–2022)",
    # NOTE: as of this build the retirement signal is MEASURED per neighbourhood from
    # OCHPP (ICES/CAPE 2024): the actual count of enrolled patients whose family
    # physician is aged 65+. The provincial rates above are only the fallback where
    # a neighbourhood has no OCHPP value.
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
    # Capitation: OMA/MOH age-sex adjusted FHO/FHO+ base = ~$164/patient/yr effective
    # Apr 1 2024, plus an acuity modifier add-on, plus a Dec 2024 temporary +9.95%.
    # We use $164 base and surface the rest as notes so the user can adjust.
    capitation_base_per_patient=164,
    capitation_basis="Family Health Organization (FHO/FHO+) age-sex adjusted base capitation, ~$164/patient/yr (Ontario Medical Association / Ministry of Health, eff. Apr 1 2024). "
                     "Excludes the acuity modifier, the comprehensive-care capitation, enrolment/bonus codes, "
                     "and the Dec-2024 temporary +9.95% — all adjustable in the estimator.",
    # Lease: Toronto medical = net rent + TMI. Observed 2024-25 listings: net ~$20-45/sqft,
    # TMI ~$15-22/sqft -> all-in gross ~$40-67/sqft. Core higher than inner-suburb.
    # Lease is the ONE input that genuinely varies by neighbourhood. There is no
    # open commercial-rent-by-neighbourhood dataset, so we scale an all-in gross
    # Class B medical base by each neighbourhood's census AVERAGE DWELLING VALUE
    # (commercial rent tracks land value), clamped to a realistic Toronto band.
    lease_base_mid=52,          # $/sqft/yr all-in gross at the city median dwelling value
    lease_min=34, lease_max=86, # realistic Toronto Class B medical band
    lease_downtown_sqft=64,     # fallback only (no dwelling value)
    lease_suburb_sqft=42,       # fallback only
    lease_basis="All-in gross (net rent + taxes/maintenance/insurance) for Class B medical, scaled "
                "per neighbourhood by census average dwelling value (a proxy for commercial land "
                "cost) around a ~$52/sqft city-median base, clamped to $34–$86. Verify locally.",
    # Age-sex adjusted capitation grid (approx. annual $/patient, OMA/MOH shape).
    # Exact per-band values are approximate and editable; the RELATIVE shape — older
    # bands worth multiples of younger ones — is the real, published structure.
    # Calibrated so a typical panel averages ~$164 (the published FHO/FHO+ base).
    capitation_by_age={
        "0-4": 190, "5-9": 70, "10-14": 65, "15-19": 80, "20-24": 95,
        "25-29": 110, "30-34": 120, "35-39": 125, "40-44": 135, "45-49": 150,
        "50-54": 165, "55-59": 195, "60-64": 225, "65-69": 300, "70-74": 360,
        "75-79": 430, "80-84": 510, "85+": 590,
    },
    clinic_sqft=2000,                  # typical 2-3 provider clinic footprint
    moa_salary=52000,                  # medical office assistant fully-loaded (Toronto)
    moa_per_providers=2,               # ~1 MOA per 2 providers
    rn_salary=90000,                   # RN fully-loaded (for team models)
    associate_split=0.70,              # the 70/30 associate deal they are leaving
    overhead_pct_note="Owner also carries EMR, supplies, insurance, utilities (~10-15% of gross) "
                      "not itemised in the baseline — subtract separately for a full net.",
    moa_basis="MOA fully-loaded ~$52k, ~1 per 2 providers; RN ~$90k (Toronto rates).",
)

# ----------------------------------------------------------------------------
# Layer 3 — OHT "permission slip" (IPCT funding) winnability
# ----------------------------------------------------------------------------
# Grounded in Ontario Health's Interprofessional Primary Care Team (IPCT) calls
# (2025-26 / 2026-27).  Proposals are scored on THREE published pillars:
#   1. Primary-care ATTACHMENT — net new attachment of unattached people in
#      identified high-need postal codes + Health Care Connect waitlist (dominant).
#   2. Readiness to implement.
#   3. Team principles (connected, convenient, inclusive, ...).
# And the process is OHT-GATED: each OHT/PCN gets a submission quota based on how
# many people in its area are unattached.  Eligible models: FHT, CHC, NP-Led
# Clinic, Indigenous PHC — i.e. an NP-led or single-physician team qualifies; you
# do NOT need to assemble 6 physicians for this stream (that is the FHO+ rule).
IPCT = dict(
    weight_need=0.72,        # unattachment / high-need postal codes (the dominant criterion)
    weight_hospital_friction=0.28,  # hospital-anchored OHT politics = harder to be picked
    source="Ontario Health IPCT Call for Proposals 2025-26 / 2026-27; OHT decision frameworks (e.g. Scarborough OHT).",
    awards_note="Ontario funded 78 teams ($110M, 2024) and 130 teams ($235M, 2025), chosen on "
                "postal-code unattachment + Health Care Connect waitlist, submitted through Ontario Health Teams. "
                "'Interprofessional Primary Care Team award-fit' mirrors those criteria: un-rostered patients + unmet access + OHT gating.",
)

# ----------------------------------------------------------------------------
# Specialty vertical layers (for doctors with a specific focus)
# These are SEPARATE "colour the map by" lenses — demand vs specialty supply —
# not folded into the core family-practice-takeover opportunity score.
# ----------------------------------------------------------------------------
SPECIALTY = dict(
    supply_radius_km=2.5,        # a specialty clinic "serves" this far
    demand_facility_radius_km=2.0,  # sports: nearby gyms/sports centres = active population
    supply_discount=0.40,        # how much nearby specialty supply reduces the gap score
    women_note="Demand = reproductive-age population (15-49) + young children 0-4 "
               "(maternity proxy) + newcomers (under-screened) + senior women (screening); "
               "supply = OSM gynaecology / obstetrics / midwifery / fertility points. "
               "Census has no sex split, so female counts are proxied by age-band totals.",
    sports_note="Demand = active-age population (15-44) + proximity to injury-origin athletic "
                "sites — pitches, tracks, courts, pools, rinks, gyms, sports centres (OSM); "
                "supply = OSM physiotherapy / sports-medicine points.",
)

# ----------------------------------------------------------------------------
# Forward projection of the unserved (not-formally-rostered) population.
# A planning estimate that COMBINES: today's un-rostered people + patients
# orphaned as their 65+ doctor retires + the unattached share of residents moving
# into newly-permitted homes. Gross inflow — ignores system re-attachment — so
# read it as "the attachment gap pipeline", not a net forecast.
# ----------------------------------------------------------------------------
PROJECTION = dict(
    orphan_fraction=0.60,       # share of patients on a 65+ doctor who get orphaned as those doctors retire
    orphan_years=6,             # years over which that orphaning plays out
    newcomer_unattached=0.55,   # share of new-build residents who start without a family doctor
    occupancy_years=5,          # years over which permitted homes fill
    persons_per_unit=1.9,       # residents per new dwelling (Toronto avg)
    horizons=[0, 2, 4, 6],
    note="Projected not-formally-rostered population = today's un-rostered + orphaning from retiring "
         "65+ doctors (60% of the on-a-65+-doctor pool over 6 yrs) + unattached share (55%) of "
         "residents filling newly-permitted homes over 5 yrs. Gross inflow; planning estimate.",
)

# ----------------------------------------------------------------------------
# Opportunity scoring weights (0..1, need not sum to 1 — normalised at build)
# Framed for a YOUNG MD looking to TAKE OVER a retiring practice.
# ----------------------------------------------------------------------------
# Framed around the Layer-1 BALANCE: you want retiring capacity to TAKE OVER
# (orphaned rosters) AND enough existing team scaffolding to STEP INTO easily,
# in a high-need area the OHT will endorse, that you can defend from walk-ins.
WEIGHTS = dict(
    need=0.30,            # unmet demand / access gap (want HIGH)
    retirement=0.24,      # density of winding-down solo practices to take over (want HIGH)
    stepin=0.16,          # ease of entering via an existing funded team OR an FHO+ (want HIGH)
    oht_winnability=0.18, # likely to win the OHT "permission slip" / IPCT funding (want HIGH)
    continuity=0.12,      # walk-in clawback defensibility (want HIGH -> already inverted)
)

# Priority tiers (simple, explainable booleans combined)
TIER = dict(
    need_strong=60,          # need score >= -> "high need"
    retirement_strong=50,    # retirement score >= -> "takeover supply"
    continuity_safe=55,      # continuity score >= (already inverted) -> "defensible"
)
