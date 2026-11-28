# Contraband Balloon & Drone Landing Prediction: Project Context

> **CASSINI Hackathon #12, "EU Space for Peace and Resilience"**, Challenge 3: *Countering transnational crime and terrorism with space data*.

---

## 1. One-paragraph pitch

Every night, smugglers launch helium balloons carrying cigarettes from Belarus into Lithuania, and they fly drones too. After landing, a GPS/SIM tracker sends the coordinates to the smugglers' helpers. Whoever reaches the cargo first wins. Lithuanian border guards catch only about **1/3** of balloons, and the business stays profitable as long as about **2/3** get through. **The tool** uses Copernicus wind data to forecast a nightly **probability heat-map of where balloons will land** and **where drones are likely to touch down**, then **plans patrol positions and routes** so officers arrive before the smugglers. It also **back-tracks found balloons to likely launch zones** in Belarus. If interception rises to 40–50%, the smuggling economics break.

---

## 2. Problem & evidence (use these numbers in the pitch)

| Fact | Source |
|---|---|
| Contraband balloons found: **3 (2023) → 226 (2024) → 623 (2025, as of 8 Dec)** | [LRT, chronology, 11 Dec 2025](https://www.lrt.lt/en/news-in-english/19/2771303/chronology-of-contraband-balloon-hybrid-attack-here-s-what-you-should-know) |
| 2025: **635 balloon cigarette shipments** intercepted; **>1.4 M packs** smuggled by drones + balloons from Belarus seized | [LRT, 6 Jan 2026](https://www.lrt.lt/en/news-in-english/19/2798272/lithuanian-border-guards-seize-first-balloon-smuggled-cigarette-shipment-of-the-year) |
| 2025: **52 smuggling drones** landed by border guards (54 in 2024) | [Charter97 citing VSAT, 11 Nov 2025](https://charter97.org/en/news/2025/11/11/662612/) |
| Record **4.44 M packs** of contraband cigarettes seized in 2025 (all routes), **3×** 2024, about **€21.1 M** | [LRT, 9 Jan 2026](https://www.lrt.lt/en/news-in-english/19/2801186/lithuanian-border-guards-seize-record-number-of-contraband-cigarettes-last-year) |
| VSAT estimates it intercepts **about 1/3** of balloons; smugglers consider an operation profitable if **about 2/3** get through | [LRT investigation, 12 Nov 2025](https://www.lrt.lt/en/news-in-english/19/2742115/lrt-investigation-lithuanian-sim-cards-used-to-track-smuggling-balloons-from-belarus) |
| After landing, a tracker with a SIM card (often Polish/Latvian/Lithuanian prepaid) sends exact coordinates to helpers. Police sometimes arrive after the cargo is already taken | same LRT investigation |
| Launches happen **tens of km inside Belarus**, balloons fly **up to ~11 km** altitude and land deeper in Lithuania. Flights **>100 km** inland became more frequent | same LRT investigation; [reform.news, Jan 2026](https://reform.news/en/lithuania-seizes-record-amount-of-contraband-cigarettes-in-2025-border-guards-name-the-most-popular-brands) |
| A box of cigarettes costs up to **€350 in Belarus** and sells for **3–4×** in the EU | LRT investigation |
| Latvia: intercepted balloons carried **~60,000 cigarettes each** on average | [LRT, weather-driven smuggling, 30 Nov 2025](https://www.lrt.lt/en/news-in-english/19/2759116/weather-driven-smuggling-how-wind-patterns-dictate-contraband-flows) |
| Oct–Dec 2025: **15 airport closures, ~350 flights disrupted, >50,000 passengers, longest closure 11 h, ~€2.5 M losses** | [LRT, 29 Jan 2026](https://www.lrt.lt/en/news-in-english/19/2821122/lithuania-seeks-eu-assistance-over-belarus-smuggler-balloons-but-what-does-it-need) |
| Lithuania closed all Belarus border crossings **29 Oct – 20 Nov 2025** and declared a **national emergency** in Dec 2025 | [Pozirk](https://pozirk.online/en/news/170703/), [Nasha Niva](https://nashaniva.com/en/388483) |
| Still ongoing in 2026: **45 balloons** by mid-Feb, the most intense wave in late Jan, interceptions still reported **10–11 Nov 2026** | [Charter97, 2026](https://charter97.org/en/news/2026/3/15/677006), [LRT, 28 Jan 2026](https://www.lrt.lt/en/news-in-english/19/2820090/smuggler-balloons-disrupt-vilnius-airport-again-most-intense-wave-this-year), [Charter97, 11 Nov 2026](https://charter97.org/en/news/2026/11/11/705168/) |
| Lithuania tripled funding to **€3 M** for businesses that develop technology to detect, track and neutralise smuggling balloons | [LRT, 9 Jul 2026](https://www.lrt.lt/en/news-in-english/19/2985199/lithuania-triples-funding-for-anti-smuggling-balloon-technology) |
| Terror angle: such balloons could be equipped with explosives or surveillance equipment | [Militarnyi, 22 Jan 2026](https://militarnyi.com/en/articles/the-lithuanian-weather-balloon-crisis-lessons-learned/) |

### What already exists (know this before judges ask)
- **The Lithuanian Hydrometeorological Service** produces wind forecasts at specific altitudes (e.g., 1.5–3 km) and shares likely trajectories with state institutions, usually the day before ([LRT, 30 Nov 2025](https://www.lrt.lt/en/news-in-english/19/2759116/weather-driven-smuggling-how-wind-patterns-dictate-contraband-flows)). This is single-trajectory forecasting.
- **Military radar** tracks balloons, but the data is classified ([LRT investigation](https://www.lrt.lt/en/news-in-english/19/2742115/lrt-investigation-lithuanian-sim-cards-used-to-track-smuggling-balloons-from-belarus)).
- **The €3 M call** focuses on detection, tracking and **neutralisation**, i.e. mostly hardware.
- The EU ran a **European hackathon on balloons** as part of its Drone Action Plan ([LRT](https://www.lrt.lt/en/news-in-english/19/2837157/brussels-unveils-drone-action-plan-european-hackathon-on-balloons-to-support-lithuania)). Check its outcomes if time allows.

### Our differentiation
1. **Probabilistic** landing zones (ensemble), not a single line.
2. **Ground-interception optimisation**: we answer "where do patrols go", not only "where does it fly".
3. **Back-tracking to launch sites**, which gives evidence for sanctions and intelligence.
4. **Learning and calibration from real historical finds.**
5. **Balloons and drones in one tool.**
6. Built on **EU Space data**: Copernicus ERA5, DEM, CORINE, Sentinel-2, plus Galileo for patrol navigation.

---

## 3. Users & use case

**Primary client:** the Lithuanian State Border Guard Service (VSAT). Secondary clients are police, the National Crisis Management Centre (NKVC), Latvian border guards (the problem is spreading there), and, for the airport-disruption angle, Lithuanian airports and air navigation.

**Nightly workflow:**
1. **About 18:00:** the duty officer opens the tool and sees tonight's risk. Is the wind blowing from Belarus? What is the balloon risk index? Which hours are worst?
2. The officer sees the **heat-map of probable balloon landing zones** and the **drone touchdown hotspots**.
3. The tool proposes **positions for the N available patrols** that maximise the expected number of intercepted cargos.
4. **During the night:** when a radar or eyewitness report of a crossing point and time comes in, the officer enters it. The forecast is **re-computed conditioned on that observation** (narrower zone), and the nearest patrol gets a route.
5. **After a find:** the officer logs it. A back-trajectory shows the likely launch area in Belarus, and the find is added to the history dataset that calibrates the model.

---

## 4. Feature list (all in scope; priority order)

| # | Feature | Priority |
|---|---|---|
| F1 | Balloon landing probability heat-map (ensemble trajectory simulation) | **P0, core** |
| F2 | Patrol placement & routing (interception planning) | **P0** |
| F3 | Historical validation & calibration on real finds | **P0** (the demo's credibility) |
| F4 | Back-trajectory → probable launch zones in Belarus (+ optional Sentinel check) | P1 |
| F5 | Drone touchdown hotspot scoring | P1 |
| F6 | "Nightly risk index" (is tonight a balloon night?) | P1 (cheap, falls out of F1) |
| F7 | Live update from a reported crossing (conditioning) | P2 |

### F1: Balloon landing heat-map
**Idea:** run a Monte-Carlo ensemble of 3D trajectories through a forecast wind field and aggregate the landing points into a probability grid.

**Per-run sampled parameters:** use exactly the values in **Section 4A** (researched, with sources). Do not invent new ones. Calibration in F3 may only tune the mixture weights and ranges listed there.

**Integration:** RK2 (midpoint) with dt = 30 s. Horizontal velocity (u, v) is interpolated in lon/lat/log-pressure/time, and vertical velocity comes from the ascent/descent rate. Convert altitude ↔ pressure with geopotential from the same dataset (height = z / 9.80665). Section 4A gives the details.

**Output:** a 1 km × 1 km (configurable) grid over Lithuania with P(landing in cell) and expected arrival time. Return it as GeoJSON or PNG tiles plus summary stats.

**Ensemble size:** 500–2000 runs. Vectorise with NumPy, and use the GPU or Numba only if needed.

**Reference implementation to borrow ideas from:** Tawhiri, the open-source high-altitude balloon predictor by Cambridge University Spaceflight (https://github.com/cuspaceflight/tawhiri). Check its license before copying code.

### F2: Interception planning
**Inputs:** the F1 grid, N patrol units with start positions (default: border-guard stations), road network, and the helpers' time distribution. All defaults are in Section 4A, under "Interception".

**Method (MVP):**
- Use the road graph from OSM (via `osmnx`) and travel time per edge.
- Value of positioning a patrol at node *k* = sum over cells of P(cell) × P(patrol reaches the cell before helpers | patrol at k). The second factor is a step or sigmoid function of travel time versus the helpers' time.
- **Greedy max-coverage** over candidate nodes picks N positions. It is good enough and explainable. Optionally improve it with ILP via `pulp`.
- For a live landing point (F7), compute the shortest path from the nearest free patrol.

**Output:** patrol positions, coverage % ("expected share of tonight's cargo reachable in time"), and routes as GeoJSON.

**Key pitch metric:** *expected interception rate* with the tool vs a baseline of "patrols at stations".

### F3: Historical validation
**Data:** build `data/history/finds.csv` by hand or by scraping VSAT and LRT press releases. Each row has date, night, district/village, count, cargo, and source URL. Most reports give the district only (e.g., Varėna, Šalčininkai, Trakai, Alytus, Vilnius district), so geocode to district polygons, and to a village point when a village is named.

**Procedure:** for each historical night, pull ERA5 winds for that night, run F1 in hindcast mode, and evaluate.

**Metrics:**
- Hit rate: share of finds inside the top-X% probability area (X = 10, 20, 30%).
- Area-normalised score: probability mass in the find's district / district area share.
- Comparison against baselines:
  - (a) **climatology**: a heat-map of all past finds;
  - (b) **single trajectory**: one run at 850 hPa, imitating the current practice.

**Demo moment:** "On the night of 3–4 Oct 2025 (the first Vilnius Airport closure), our forecast put X% of the probability mass on the districts where balloons were actually found."

### F4: Back-trajectory and launch zones
**Inputs:** find location, time window and a parameter prior.

**Method:** integrate the wind field backwards in time for the same parameter ensemble, and keep endpoints inside Belarus within 0–60 km of the border. The result is a density map of probable launch areas, aggregated over many finds to show **persistent launch hotspots**.

**Optional Sentinel check:** for the top hotspots, pull **Sentinel-2** (10 m) and **Sentinel-1** scenes before and after the launch dates from the Copernicus Data Space Ecosystem and look for new clearings, tracks or vehicle activity. This is a "wow" slide, not core.

**Output:** a launch-density GeoJSON and a per-find report.

### F5: Drone touchdown scoring
Drones are piloted, so wind matters less and terrain and logistics matter more. Score each 100–250 m grid cell in Lithuania within the drone range from the border.

**Features (all from EU space + OSM):**
- Distance from the Belarus border, as a range prior (exponential, mean 3 km, cap 15 km; see Section 4A).
- Land cover (CORINE / Sentinel-2): forest edge and clearing or field are good; urban and water are bad.
- Distance to the nearest drivable road (OSM): close is good for pickup, but not on a main road.
- Distance to settlements (OSM / CORINE urban): far is good.
- Distance from patrol roads, border infrastructure and known border-guard posts: far is good.
- Terrain (Copernicus DEM): slope (flat is good) and line-of-sight cover (valleys, forest) from the border.
- Historical drone landings: kernel density as a prior, where the data exists.
- Weather gate for the night: P_fly from 100 m wind and precipitation (thresholds in Section 4A).

**Model:** a weighted score with the default weights from Section 4A (kept in config) for the MVP. If labelled history exists, fit logistic regression or gradient boosting on finds vs random background points and show the feature importance.

**Output:** a drone hotspot layer and the night's drone-risk index.

### F6: Nightly risk index
Computed from the F1 ensemble: the share of runs that cross from BY into LT, plus mean wind direction and speed at 850/700/500 hPa. The result is a 0–100 index and a 7-day outlook from the forecast data. This is cheap and very useful for planning shifts.

### F7: Conditioning on observations
When a crossing point and time are known (radar or eyewitness), keep only the ensemble members whose trajectory passes within R km of the observation (importance re-weighting) and recompute F1/F2. The zone shrinks in front of the judges, which makes a great live demo.

---

## 4A. Physical & operational parameters (ready to use)

All values below were researched (sources in the last column). Rows marked **[A]** are engineering assumptions where no public data exists. They are chosen to be physically plausible, and they are the *only* knobs F3 calibration may tune. Put everything in `config/params.yaml` with these defaults.

### Balloons: what is known

| Fact | Value | Source |
|---|---|---|
| Type | Meteorological latex balloons, teardrop-shaped, ~3 m inflated, helium or hydrogen, with a rectangular crate + GPS tracker tethered below | [Reuters factbox via WKZO, 9 Dec 2025](https://wkzo.com/2025/12/09/factbox-what-are-the-smuggling-balloons-that-have-disrupted-air-traffic-in-lithuania/) |
| Crossing altitude | about **3–4 km** over the border | Reuters factbox |
| Max altitude | up to **10–11 km** (LRT); **~13 km** also reported | [LRT investigation](https://www.lrt.lt/en/news-in-english/19/2742115/lrt-investigation-lithuanian-sim-cards-used-to-track-smuggling-balloons-from-belarus), [RFE/RL via GlobalSecurity](https://www.globalsecurity.org/wmd/library/news/belarus/2025/belarus-251112-rferl01.htm) |
| Older flights | used to fly low, ~1–1.3 km | [LRT weather article](https://www.lrt.lt/en/news-in-english/19/2759116/weather-driven-smuggling-how-wind-patterns-dictate-contraband-flows) |
| Speed | up to **200 km/h** (≈55 m/s, i.e. jet-stream level) | [LRT chronology](https://www.lrt.lt/en/news-in-english/19/2771303/chronology-of-contraband-balloon-hybrid-attack-here-s-what-you-should-know) |
| Control | **Altitude can be controlled remotely**; smugglers track the balloon and **direct it to land**. Otherwise it drifts with the wind | Reuters factbox |
| "Black" balloons | newer silent balloons, no radar-type signal, drift on the wind | LRT investigation |
| Launch | border zone or **tens of km inside Belarus** | LRT investigation |
| Wrong forecast | launched against the forecast, balloons can drift **back into Belarus** (wind direction changes with altitude) | LRT weather article |
| Timing | balloons usually fly **at night** | LRT weather article |
| Penetration | flights **>100 km** inland became more frequent | [reform.news](https://reform.news/en/lithuania-seizes-record-amount-of-contraband-cigarettes-in-2025-border-guards-name-the-most-popular-brands) |
| Payload | **500–1,500 packs** per balloon | Reuters factbox |
| Payload mass | a carton (10 packs) weighs 226–283 g, so 500–1,500 packs ≈ **12–42 kg** | [Bluebox carton guide](https://www.blueboxpackaging.com/how-many-cigarettes-are-in-a-carton-a-complete-guide-2026/) |
| Value | ~€5.46 per pack incl. Lithuanian taxes (1,000 packs valued at €5,460) | [reform.news](https://reform.news/en/drone-carrying-cigarettes-intercepted-on-the-lithuanian-belarusian-border/amp) |
| Reference ascent rate | weather balloons rise at **~5 m/s** (Vaisala: 5–6 m/s) | [ECMWF/WMO](https://old.wmo.int/extranet/pages/prog/www/IMOP/documents/O3_5_Ingleby_CIMO_Descent_Oct2018.pdf), [Vaisala](https://www.vaisala.com/en/blog/2021-04/more-meteorological-data-descending-radiosondes) |
| Reference descent | a parachute payload falls at **~10 m/s**; right after a burst without a parachute it can exceed 50 m/s, then slows in denser air | [Ingleby et al. 2022, AMT](https://amt.copernicus.org/articles/15/165/2022/) |

### Balloons: simulation parameters (defaults)

| Parameter | Default | Notes |
|---|---|---|
| `launch_dist_km` | 70% Uniform(5, 40) + 30% Uniform(0, 5) km inside BY, measured perpendicular to the LT–BY border | "border zone or tens of km" |
| `launch_along_border` | Uniform over the LT–BY border segment from lon 23.5 to 27.0 E. F4 output replaces this with a hotspot prior once available | **[A]** |
| `launch_time_local` | Uniform 18:00–03:00 Europe/Vilnius (UTC+2 in winter, UTC+3 in summer) | night flights |
| `ascent_rate_ms` | Normal(5.0, 1.0), clipped to [3, 7] m/s | radiosonde reference |
| `cruise_alt` mixture | 50% "low" Uniform(1.5, 4.5) km · 40% "high" Uniform(4.5, 11) km · 10% "extreme" Uniform(11, 13) km | crossing 3–4 km; up to 11–13 km |
| `cruise_alt_jitter` | ±200 m random walk per 10 min | **[A]**; imitates remote altitude control |
| `landing_mode` | 60% **controlled**, 40% **passive** | **[A]**; reported remote control vs "black" drifting balloons |
| controlled: descent trigger | Each 60 s inside LT, P(start descent) ∝ `pickup_score(cell)` (same raster as F5, see below) × a distance factor, with `max_inland_km` = 150. Normalise so the mean flight inside LT is ~1–2 h | **[A]**; helpers "direct it to land" where pickup is easy |
| controlled: `descent_rate_ms` | Uniform(3, 6) m/s (venting) | **[A]** |
| passive: `float_duration_h` | Uniform(0.5, 4) h after reaching cruise altitude | **[A]** |
| passive: `descent_rate_ms` | Uniform(6, 12) m/s average | reference ~10 m/s with parachute |
| `wind_member` | Sample uniformly from the ENS members (control + 50 perturbed). If only deterministic data is available, add Gaussian noise σ = 2.5 m/s to u and v, correlated over 1 h | standard practice |
| `dt_s` | 30 s, RK2 | |
| sanity checks | Flag any run with horizontal speed > 70 m/s (wind-data bug). Drop landings outside LT and report the shares: "% back into BY", "% into LV/PL" | 200 km/h ≈ 55 m/s |
| `n_runs` | 1,000 for the UI and 5,000 for validation | |
| grid | 1 km × 1 km, EPSG:3346 (LKS-94) for metric work; export GeoJSON in EPSG:4326 | |

**Altitude ↔ pressure (standard atmosphere, for sanity checks only; use model geopotential in code):** 1000 hPa ≈ 0.1 km · 925 ≈ 0.8 · 850 ≈ 1.5 · 700 ≈ 3.0 · 600 ≈ 4.2 · 500 ≈ 5.6 · 400 ≈ 7.2 · 300 ≈ 9.2 · 250 ≈ 10.4 · 200 ≈ 11.8 · 150 ≈ 13.6 km.

### Drones: what is known

| Fact | Value | Source |
|---|---|---|
| Counts intercepted | 54 (2024), 52–59 (2025, sources differ), **61 by 5 Oct 2026** (a record) | [Charter97 Nov 2025](https://charter97.org/en/news/2025/11/11/662612/), [Pozirk](https://pozirk.online/en/wp-json/wp/v2/articles/195241), [Charter97 Oct 2026](https://charter97.org/en/news/2026/10/5/700818/) |
| Usual payload | **200–400 packs**; often 500–1,000; record "super drone" **3,000 packs** | [Charter97, super drone](https://charter97.org/en/news/2025/5/17/640934), [reform.news](https://reform.news/en/two-drones-carrying-belarusian-cigarettes-fly-into-lithuania) |
| Landing distance | many interceptions are **very close to the border** (e.g., 290 m, 500 m) | [Charter97 Oct 2026](https://charter97.org/en/news/2026/10/20/702484/), [reform.news](https://reform.news/en/drone-carrying-cigarettes-intercepted-on-the-lithuanian-belarusian-border/amp) |
| Hotspot district | **Šalčininkai** dominates reports; also Vilnius and Varėna districts | multiple VSAT reports above |
| Type | often **homemade**; brought down with anti-drone jamming | Charter97 Nov 2025 |
| Swarms | multiple drones per night happen (4 drones on 2–3 Jul 2026; 33,000 packs by drones in one night in Oct) | [reform.news](https://reform.news/en/four-cigarette-smuggling-drones-intercepted-in-lithuania), [reform.news](https://reform.news/en/contraband-smugglers-and-two-border-officers-to-stand-trial-in-lithuania-for-drone-based-cigarette-trafficking/) |

### Drones: scoring parameters (defaults)

| Feature | Default rule / weight | Notes |
|---|---|---|
| `dist_border` | Range prior P ∝ exp(−d / 3 km), hard cap at 15 km | **[A]**, fitted to the "mostly near border" evidence |
| land cover (CORINE) | forest edge or clearing ±100 m: +1.0 · agricultural field: +0.7 · pasture/meadow: +0.6 · urban: −1.0 · water: −∞ | **[A]** |
| `dist_minor_road` (OSM tertiary/unclassified/track) | best at 50–500 m (+1.0), decaying to 0 at 2 km; on a primary road or < 20 m: −0.5 | **[A]**; pickup by car |
| `dist_settlement` | < 300 m: −1.0; 300 m–1 km: 0; > 1 km: +0.3 | **[A]** |
| `dist_border_infra` (patrol road, posts) | < 300 m: −0.5 | **[A]** |
| slope (Copernicus DEM) | > 10°: −0.5 | **[A]** |
| historical KDE | + w_hist × KDE(finds), w_hist = 1.0 once ≥ 20 drone finds are geocoded | |
| weather gate (night) | P_fly = 1 if 100 m wind < 8 m/s and precipitation < 0.5 mm/h; 0.5 if 8–12 m/s; 0.1 if > 12 m/s or heavy rain | **[A]** |
| combine | score = sigmoid(Σ wᵢ·fᵢ) × range prior × P_fly; normalise to probability over the AOI | |
| grid | 250 m | |

The same `pickup_score` raster (land cover + minor-road + settlement + infra terms, without the range prior) drives the **controlled-descent trigger** for balloons.

### Interception: operational parameters (defaults)

| Parameter | Default | Notes |
|---|---|---|
| `n_patrols` | 6 | **[A]**, user-editable in the UI |
| `dispatch_delay_min` | 5 min | **[A]** |
| road speeds (km/h) | motorway 110 · trunk 90 · primary 80 · secondary 70 · tertiary 60 · unclassified/residential 40 · track 20 | **[A]**, standard routing defaults |
| `walk_last_leg` | from the nearest road node at 4 km/h, max 1 km | **[A]** |
| `helper_time_min` | Uniform(10, 45) min from landing to cargo pickup | **[A]**; helpers receive exact coordinates instantly, and in reported cases residents/helpers arrived before police ([LRT investigation](https://www.lrt.lt/en/news-in-english/19/2742115/lrt-investigation-lithuanian-sim-cards-used-to-track-smuggling-balloons-from-belarus)) |
| success rule | P(intercept) = P(patrol_time < helper_time), using the sampled helper distribution | |
| baseline | patrols parked at border-guard stations (OSM `amenity=police` / border posts in the AOI, or hand-picked points) | |
| current interception rate | ~33% (VSAT estimate), used to calibrate how "good" the baseline must look | LRT investigation |
| profitability threshold | smugglers profit if ~2/3 get through, so interception > ~33–40% hurts them | LRT investigation |

### Demo / validation nights (well documented)

| Night | What happened | Source |
|---|---|---|
| 3–4 Oct 2025 | 25 balloons, first Vilnius Airport closure (~30 flights, ~6,000 passengers), 11 recovered | [LRT](https://www.lrt.lt/en/news-in-english/19/2702118/smuggler-balloons-from-belarus-disrupt-flights-at-vilnius-airport), [Brussels Times](https://www.brusselstimes.com/1778867/lithuania-balarusian-contraband-balloons-disrupt-flights-at-vilnius-airport) |
| 21–22 Oct 2025 | second closure; reportedly ~200 balloons flew toward Lithuania, only a few dozen found | LRT chronology, LRT investigation |
| 26–27 Oct 2025 | up to **66** balloons on radar overnight, and shoot-down authorised | [TWZ](https://www.twz.com/news-features/lithuania-will-shoot-down-balloons-crossing-border-from-belarus-after-dozens-detected-overnight) |
| 28–29 Nov 2025 | record **~60** balloons on radar, airport shut 8 h | [Polskie Radio](https://polskieradio.pl/395/7785/Artykul/3614681,lithuania-urges-eu-help-to-free-trucks-stuck-in-belarus-seeks-new-sanctions-over-smuggler-balloons) |
| 27–28 Jan 2026 | most intense wave of 2026 | [LRT](https://www.lrt.lt/en/news-in-english/19/2820090/smuggler-balloons-disrupt-vilnius-airport-again-most-intense-wave-this-year) |

Download ERA5 for these nights first (18:00 the previous day to 08:00 local).

---

## 5. Data sources

| Data | What for | Access |
|---|---|---|
| **ERA5 reanalysis, pressure levels**: dataset `reanalysis-era5-pressure-levels`; variables `u_component_of_wind`, `v_component_of_wind`, `geopotential`; levels 1000, 975, 950, 925, 900, 875, 850, 825, 800, 775, 750, 700, 650, 600, 550, 500, 450, 400, 350, 300, 250, 225, 200, 175, 150 hPa; hourly; 0.25°; area [N 56.5, W 22.5, S 53.0, E 28.5] | Hindcast for F3, back-trajectories for F4, demo nights | Copernicus Climate Data Store, `cdsapi` (free account plus licence acceptance). Data appear with a ~5-day delay |
| **ERA5 single levels**: `reanalysis-era5-single-levels`; `10m_u/v_component_of_wind`, `100m_u/v_component_of_wind`, `total_precipitation` | Drone weather gate for F5 (historical nights) | same |
| **ECMWF open data, IFS** (0.25°, GRIB2, CC-BY-4.0): pressure-level u, v, z (also gh, t, w) on **1000, 925, 850, 700, 600, 500, 400, 300, 250, 200, 150** hPa (plus 100, 50, 10); available for HRES/control (`stream=oper`, `type=fc`) **and ENS perturbed members** (`stream=enfo`, `type=pf`); 4 runs/day (00/06/12/18 UTC); 3-hourly steps to 144 h | Tonight's and the 7-day forecast for F1, F6; ENS members give real wind uncertainty | `ecmwf-opendata` Python package. Source: [ECMWF open-data parameter list](https://www.ecmwf.int/node/28188), [ECMWF Open Data](https://www.ecmwf.int/en/forecasts/datasets/open-data). It's a rolling archive, so cache what you download. Fallback: ERA5 for demo nights |
| ECMWF open data, surface: 10u, 10v, 100u, 100v, tp | Drone weather gate for F5 (tonight) | same |
| **Copernicus DEM GLO-30** | Terrain for F5 | Copernicus Data Space Ecosystem (CDSE) / AWS open data |
| **CORINE Land Cover 2018** (100 m) | Land cover for F5 | Copernicus Land Monitoring Service |
| **Sentinel-2 L2A** (10 m) | Finer land cover for F5, change detection for F4 | CDSE (STAC / openEO / Sentinel Hub API) |
| **Sentinel-1 GRD** | Optional all-weather change detection for F4 | CDSE |
| **OpenStreetMap** (roads, settlements, LT-BY border) | Routing for F2, features for F5 | `osmnx`, Geofabrik extract for Lithuania + Belarus |
| **GISCO** (Eurostat) administrative boundaries | District polygons for F3 | https://ec.europa.eu/eurostat/web/gisco |
| **Galileo** | Patrol navigation in the field app; mention OSNMA anti-spoofing for trusted positions | Device GNSS. Mainly a pitch point, not a build task |
| **History of finds** | Calibration and validation for F3 | Manual dataset from VSAT (https://vsat.lrv.lt) and LRT English news. Every row must keep its source URL |

**Data reality check:** exact landing coordinates are **not public**, only districts and sometimes villages. Radar data is classified. Balloon physical parameters are unknown, so we model uncertainty with ensembles and say so openly in the pitch.

---

## 6. Architecture

```
React + Leaflet (frontend)
  ├─ Night selector / time slider
  ├─ Layers: balloon heat-map, drone hotspots, launch zones, finds, patrols, routes
  └─ Panels: risk index, coverage %, validation scores
        │  REST/JSON (GeoJSON)
FastAPI (backend, Python 3.11+)
  ├─ /api/forecast     → F1 + F6
  ├─ /api/patrols      → F2
  ├─ /api/backtrack    → F4
  ├─ /api/drones       → F5
  ├─ /api/validate     → F3
  └─ /api/observe      → F7
Core (Python package `core/`)
  ├─ wind/       ERA5 + ECMWF download, caching, 4D interpolation
  ├─ sim/        balloon trajectory ensemble (forward/backward)
  ├─ grid/       aggregation to probability grids, GeoJSON export
  ├─ routing/    OSM graph, travel times, max-coverage
  ├─ drones/     feature rasters + scoring
  └─ history/    finds dataset, geocoding, metrics
Data cache: data/ (NetCDF/GRIB for wind, GeoTIFF rasters, GeoJSON, CSV)
```

**Suggested libraries:** `fastapi`, `uvicorn`, `xarray`, `netCDF4`/`cfgrib`, `numpy`, `scipy`, `numba` (optional), `geopandas`, `shapely`, `rasterio`, `pyproj`, `osmnx`, `networkx`, `scikit-learn`, `cdsapi`, `ecmwf-opendata`, `pystac-client`. Frontend: `react`, `leaflet` / `react-leaflet`, `leaflet.heat` or a raster tile layer.

**Area of interest (AOI):** lon 22.5–28.5 E, lat 53.0–56.5 N (Lithuania plus a Belarus launch belt plus margins). Put this in config.

### API contracts (draft)
```
GET /api/forecast?night=2025-10-04&n_runs=1000
→ { "night": "...", "risk_index": 0-100,
    "grid": GeoJSON FeatureCollection (cells with p, eta_mean),
    "params_used": {...}, "wind_source": "ERA5|ECMWF-ENS|HRES" }

POST /api/patrols  { "night": "...", "units": [{"id":"A","lat":..,"lon":..}], "helper_minutes": 30 }
→ { "positions": [...], "routes": GeoJSON, "expected_coverage": 0.47, "baseline_coverage": 0.22 }

GET /api/backtrack?lat=..&lon=..&time=2025-10-05T02:00
→ { "launch_density": GeoJSON, "top_hotspots": [...] }

GET /api/drones?night=...
→ { "hotspots": GeoJSON, "drone_risk": 0-100, "weights": {...} }

GET /api/validate?from=2025-09-01&to=2025-12-31
→ { "nights": [...], "hit_rate_top20": 0.xx, "baseline_climatology": 0.xx, "baseline_single_traj": 0.xx }

POST /api/observe { "night": "...", "lat":.., "lon":.., "time": "...", "radius_km": 10 }
→ updated forecast grid
```

---

## 7. Risks, assumptions & honest limitations

- Balloon and drone parameters are fixed in Section 4A: researched where data exists, marked **[A]** where not. We mitigate with ensembles and calibration on history, and present ranges, not false precision. In the pitch, the controlled vs passive landing split is the key stated uncertainty.
- Historical finds are coarse (district-level) and biased toward where patrols already look. Note this in the validation.
- Real-time radar is unavailable to us. F7 simulates an observation.
- Drone behaviour is human-driven, so F5 is a risk score, not a trajectory forecast.
- ECMWF open data is a rolling archive (past forecasts disappear), so demo nights run on ERA5 and only "tonight" uses live forecasts.
- **Ethics/legal:** a defensive tool for law enforcement. No personal data. The SIM-card / telecom tracking idea (trackers use LT/PL/LV prepaid SIMs) is **future work** requiring a legal basis and cooperation with police and operators. Mention it on a "roadmap" slide only.

---

## 8. Roadmap after the hackathon
- Integration with VSAT / military radar feeds (under agreement).
- Telecom-assisted detection (legal framework needed).
- Expansion to Latvia and Poland.
- Mobile field app with Galileo OSNMA-authenticated positions for patrols.
- Applying to the Lithuanian €3 M counter-balloon technology call.

---

## 9. Key references
- LRT, SIM-card investigation: https://www.lrt.lt/en/news-in-english/19/2742115/lrt-investigation-lithuanian-sim-cards-used-to-track-smuggling-balloons-from-belarus
- LRT, weather-driven smuggling: https://www.lrt.lt/en/news-in-english/19/2759116/weather-driven-smuggling-how-wind-patterns-dictate-contraband-flows
- LRT, chronology of the balloon crisis: https://www.lrt.lt/en/news-in-english/19/2771303/chronology-of-contraband-balloon-hybrid-attack-here-s-what-you-should-know
- LRT, what Lithuania needs from the EU: https://www.lrt.lt/en/news-in-english/19/2821122/lithuania-seeks-eu-assistance-over-belarus-smuggler-balloons-but-what-does-it-need
- LRT, €3 M funding call: https://www.lrt.lt/en/news-in-english/19/2985199/lithuania-triples-funding-for-anti-smuggling-balloon-technology
- LRT, record seizures 2025: https://www.lrt.lt/en/news-in-english/19/2801186/lithuanian-border-guards-seize-record-number-of-contraband-cigarettes-last-year
- LRT, EU Drone Action Plan & balloon hackathon: https://www.lrt.lt/en/news-in-english/19/2837157/brussels-unveils-drone-action-plan-european-hackathon-on-balloons-to-support-lithuania
- Militarnyi, lessons learned: https://militarnyi.com/en/articles/the-lithuanian-weather-balloon-crisis-lessons-learned/
- CASSINI Hackathons: https://www.cassini.eu/hackathons/
- Copernicus Climate Data Store (ERA5): https://cds.climate.copernicus.eu
- ECMWF open data: https://www.ecmwf.int/en/forecasts/datasets/open-data
- Copernicus Data Space Ecosystem: https://dataspace.copernicus.eu
- Copernicus Land Monitoring (CORINE): https://land.copernicus.eu
- Tawhiri balloon predictor: https://github.com/cuspaceflight/tawhiri
