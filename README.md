# Open Practice — Toronto

**A transparent map of where a young Ontario MD can take over a retiring family
practice — scored against the real blockers to opening a clinic.**

This is the Toronto adaptation of the *Open Territory* blueprint (a US tool that
hunts for retiring solo doctors and turns the data into a sales argument). The
US version runs entirely on US data (CMS Care Compare, Medicare Part B, Census).
Ontario's health data is different — more fragmented, and crucially there is **no
open per-doctor billing or age file** — so the data layer is rebuilt from
Canadian open sources, and the tool is honest everywhere the signal is a proxy.

The framing is also sharpened for the real buyer: **a young physician moving from
an associate / walk-in role into ownership**, for whom *taking over a retiring
doctor's practice* (an inherited roster + a paid-off buildout) beats a de-novo
start and sidesteps most of Ontario's structural blockers at once.

---

## What it shows

For each of Toronto's **158 neighbourhoods**, a transparent score on the blockers
a clinic-builder actually faces:

| Signal | Plain meaning | Built from (real data) |
|---|---|---|
| **Access need / demand** | Where are the underserved patients? | 2021 Census: seniors, newcomers, low-income, population vs existing team supply |
| **Retiring-practice supply** | How many practices are winding down to take over? | **MEASURED** per neighbourhood (OCHPP/ICES, 2024): the count & % of formally-enrolled patients whose family physician is aged 65+ |
| **Un-rostered / attachment gap** | Where are patients without a roster home? | **MEASURED** per neighbourhood (OCHPP, 2024): formal-enrolment rate vs population |
| **Unmet need** | Where is primary-care access failing now? | **MEASURED** ER visits per capita (OCHPP/ICES), trended 2021-23 → 2023-25 |
| **Development pipeline** | Where are *future* patients arriving? | Net new dwelling units from active building permits (2019+), geocoded to neighbourhoods via the City address repository (~244k future residents) |
| **Ease of stepping in** | Can you join a funded team or an FHO+ instead of going solo? | Ontario Health Family Health Team / CHC / NP-Led Clinic locations + OSM family-practice points within 5 km |
| **Walk-in defensibility** | Will nearby walk-ins poach your rostered patients (the up-to-15% clawback)? | OpenStreetMap clinic / walk-in points within 3 km |
| **OHT permission-slip winnability** | Will the local Ontario Health Team endorse your funding bid? | LHIN sub-region geography + the published IPCT scoring criteria (unattached-patient attachment, OHT gating) − hospital-dominance friction |
| **Takeover economics** | Will the unit economics actually work? | An editable calculator: inherited roster × FHO+ capitation (~$164/pt, OMA/MOH) − Toronto lease ($/sqft net+TMI) − staff − overhead |

Each neighbourhood gets a **Tier A/B/C** label and an **auto-written pitch** in
plain English, assembled from its own real numbers.

> **The one honest limit, up front:** we still can't see *named* retiring
> doctors — CPSO's register is a token-protected portal whose bulk data is
> by-request and explicitly **not released for commercial purposes**. But the
> retirement *signal* is no longer a proxy: OCHPP/ICES publishes, per
> neighbourhood (2024), the measured count and % of enrolled patients whose
> family physician is aged 65+ — the real orphaning pipeline. The provincial-rate
> estimate remains only as a fallback for any neighbourhood without an OCHPP value.

---

## Ask the data (chat)

The **✦ Ask the data** button opens a chat panel on the right. A visitor types a
question in plain English and gets an answer built only from this site's own data.

How it works, in short:

- The page never sends the dataset to the AI model. The model is given a small menu
  of **lookups** that run in the visitor's browser (search / count neighbourhoods,
  one neighbourhood in full, the cash-flow estimate, clinics and hospitals nearby,
  sub-regions, CSV file builders, and a dataset overview). It only ever sees what
  those lookups return, so answers come from the data and nothing else.
- Requests go through a small shared relay
  (`https://br-demand-mapper-chat.zohairmmadhani.workers.dev`), which holds the API
  key. **No key is in this repo or in the page.** The relay only accepts requests
  from `https://zohairmmadhani.github.io`, so the chat works on the published site
  and is hidden when the page is opened as a local file (`standalone.html`).
- This tool's label on the relay is `toronto-market-mapper`; saved chats and panel
  settings live in the visitor's browser under the `tmm:` prefix.
- All of the chat code is in `web/app.html` (search for "Chat window"). The only
  extra file is `web/vendor/anthropic-sdk.js`, the library that talks to the relay.

## Architecture (same clean split as the blueprint)

```
  [ Python pipeline ]  --writes-->  [ static JSON ]  --read by-->  [ single-page web app ]
   (runs offline)                    (web/data/*.json)              (Leaflet map, no backend)
```

No server, no database, no API. The pipeline crunches the real source files into
small pre-computed JSON; the website is HTML + vanilla JS + Leaflet.

### Pipeline (`pipeline/`)

| File | What it does |
|---|---|
| `config.py` | **Single control panel** — sources, thresholds, documented economic & IPCT assumptions |
| `geo.py` | Dependency-free geometry (haversine, centroid, point-in-polygon, area) |
| `fetch_sources.py` | Re-downloads every real source into `cache/` |
| `build.py` | **The brain** — joins all layers, computes the transparent scores, writes the pitch, emits `web/data/*.json` |
| `build_web.py` | Produces `web/index.html` (for Pages) and `web/standalone.html` (self-contained) |

### Data sources (all real, all open)

- **City of Toronto Open Data** — 158-neighbourhood boundaries + 2021 Census profiles
- **Statistics Canada** (2021 Census, via the City profiles) — population & demographics
- **Ontario Health** — Family Health Teams, Community Health Centres, NP-Led Clinics, hospitals, LHIN sub-regions ([ArcGIS item](https://www.arcgis.com/home/item.html?id=96f051bb86754ff3aa8d121bbe6b2685))
- **OCHPP (Ontario Community Health Profiles Partnership / ICES)** — measured per-neighbourhood formal enrolment and % of patients attached to a family physician aged 65+ (2024)
- **INSPIRE-PHC** — primary-care attachment report (provincial context)
- **OpenStreetMap** — doctor offices, clinics & walk-ins (ODbL)
- **OMA / MOH** — capitation base rate; **Ontario Health IPCT call** — winnability criteria

---

## Run it

```bash
python pipeline/fetch_sources.py   # (optional) refresh real data into pipeline/cache/
python pipeline/build.py           # compute scores -> web/data/*.json
python pipeline/build_web.py       # -> web/index.html + web/standalone.html
```

View it locally:

```bash
cd web && python -m http.server 8000   # then open http://localhost:8000
```

…or just open **`web/standalone.html`** (all data embedded, no server needed).

## Share it (external links)

**Works right now, no setup** — a static CDN serves the self-contained build:

```
https://raw.githack.com/zohairmmadhani/toronto-market-mapper-/claude/nice-knuth-tip2fz/web/standalone.html
```

**GitHub Pages — live:** https://zohairmmadhani.github.io/toronto-market-mapper-/
The workflow (`.github/workflows/pages.yml`) auto-deploys `web/` on every push.

---

## Honest limits (also shown in the app)

- **No open per-doctor data** — retiring-practice counts are estimates, not named doctors.
- **"OHT boundaries"** are drawn as LHIN sub-regions (the published planning geography); true OHT catchments are membership-based, and each OHT runs its own proposal ranking.
- **Priority postal codes** — the Ministry's actual list isn't open; "need" is our census-based estimate.
- **Walk-in data** is community-maintained OpenStreetMap — real, but verify locally.
- **Economics** are documented, editable assumptions (OMA/MOH capitation, Toronto lease listings), not a live feed.

Everything is a transparent, explainable fact with a source — no black box.
