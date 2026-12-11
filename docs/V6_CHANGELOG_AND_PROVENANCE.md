# Industrial Symbiosis Model — V5 to V6 Changelog, Provenance & Benchmarks

## 1. Summary of Dataset & Provenance Changes (`data/`)

V6 replaces V5 placeholders with sourced Indian data and explicit three-tier provenance columns (`tier`: `Sourced`, `Estimated`, `Assumed`, plus `source_date` and `basis`) in `data/model_parameters.csv`.

### Parameter Updates (`data/model_parameters.csv`)

| Parameter | V5 Base (Low–High) | V6 Base (Low–High) | Tier | Basis & Source Notes |
|---|---|---|---|---|
| `rail_cost_inr_per_tkm` | `1.50` (`1.30–1.70`) | `1.65` (`1.25–1.90`) | `Sourced` | IRCA Goods Tariff No. 49 Part-II Class 120 base (`1.25` low), Class 130 + 15% Busy Season Surcharge & NTDPC/KPMG/NCAER 2025 (`1.65` base, `1.90` high) |
| `rail_first_last_mile_km` | `100` (`50–150`) | `100` (`50–150`) | `Assumed` | Analyst placeholder for road haul at rail ends (open data gap) |
| `co2_road_kg_per_tkm` | `0.100` (`0.080–0.120`) | `0.120` (`0.101–0.140`) | `Sourced` | RMI & NITI Aayog (2021) India real-world freight mix (`101–140 g CO2/t-km`) |
| `co2_rail_kg_per_tkm` | `0.025` (`0.015–0.035`) | `0.0115` (`0.0095–0.0120`) | `Sourced` | RMI & NITI Aayog (2021) `11.5 g/t-km`; India GHG Program (2015) `9.5 g/t-km` low; `12.0 g/t-km` high |
| `cement_utilisation` | `0.70` (`0.60–0.80`) | `0.70` (`0.68–0.73`) | `Sourced` | ICRA Research FY24–FY27 (`70–71%`); CRISIL Nov 2025; NITI Aayog Jan 2026 |
| `steel_slag_cement_share` | `0.03` (`0.01–0.08`) | `0.05` (`0.02–0.10`) | `Estimated` | IBM IMYB 2015 & MoEFCC Cement TGM raw-mix cap (`10%` high), iron-corrective baseline (`2%` low), industrial ARM midpoint (`5%`); IS 269 `MgO <= 6%` |
| `bagasse_ash_cement_share` | `0.05` (`0.01–0.10`) | `0.05` (`0.02–0.10`) | `Estimated` | GCCA/CMA 2022 & BIS IS 1489/455/16415/18189 (no commercial factory PPC route yet); IJSR Sept 2025 SCBA review (`2% / 5% / 10%`) |
| `ash_cement_replacement_ratio` | `1.00` (`0.50–1.00`) | `0.80` (`0.50–1.00`) | `Estimated` | Pozzolanic efficiency / beneficiation mass yield after LOI & grinding |
| `steel_slag_value_inr_per_t` | `800` (`300–1500`) | `400` (`150–650`) | `Estimated` | Interim proxy (no open MSTC LD slag clearing price); Tata Steel BF slag contract `270–516 INR/t` & IBM IMYB range (`150–650 INR/t` band) |
| `steel_slag_processing_inr_per_t` | `200` (`100–400`) | `150` (`100–250`) | `Assumed` | No official source found (metal recovery/ageing/crushing assumption) |
| `bagasse_ash_value_inr_per_t` | `500` (`200–1200`) | `125` (`0–250`) | `Estimated` | Raw-ash band: `0 INR/t` ex-mill (concrete preprint) to `54–291 INR/t` NTPC/SgTPP fly-ash auctions; midpoint `125 INR/t` |
| `bagasse_ash_processing_inr_per_t` | `200` (`100–400`) | `200` (`100–300`) | `Assumed` | No official source found (calcination 500–700C / drying / grinding assumption) |
| `inr_per_usd` | `83` (`80–86`) | `92.715` (`88.7–96.0`) | `Sourced` | FBIL / RBI spot reference rate `92.715` (10 Dec 2026 via CEIC/NSE); Oct 2025–Oct 2026 band `88.7–96.0` |
| `distillery_offtake_share` | `0.35` (`0.20–0.60`) | `0.315` (`0.252–0.378`) | `Estimated` | Dataful #24164 / MoPNG / AIDA ESY 2025-26 (`26.48%` sugar-based ethanol of `1088.91 Cr L`, policy-volatile under ESY 2026-27 C-heavy rule) |

### Time-Series & Recent Indicators (`data/history_*.csv` & `data/recent_*.csv`)

- `data/history_crude_steel_national_mt.csv`: Populated with 11 sourced annual figures (`2014`: `88.98 Mt`, `2015`: blank/missing rather than interpolated, `2016–2025`: `97.94`, `103.13`, `110.92`, `109.14`, `103.55`, `120.29`, `127.20`, `144.30`, `152.18`, `170.15 Mt`). Enables Holt forecasting (`n_points = 11 >= 10`).
- `data/history_cane_crushed_national_mt.csv`: Populated with 3 verified ISMA/ChiniMandi national points (`2023`: `318.0 Mt`, `2024`: `282.1 Mt`, `2025`: `306.5 Mt`). Correctly returns `insufficient_history` (`3 < 10`) in `core/forecast.py` rather than extrapolating sparse points.
- `data/recent_steel_slag_and_cogeneration_indicators_2023_26.csv` & `data/molasses_demand_by_state_dfpd_sanctioned_2018_22.csv`: Added FY25-26 crude steel (`170.15 Mt`), national ~30 Mt/yr slag indicator (PIB), and ESY 2025-26 AIDA ethanol / molasses allocation context.

---

## 2. Mathematical, Solver & Application Upgrades

1. **Multi-Year Steel Supply Scaling (`core/data.py`, `core/model.py`):**
   - Added `STEEL_YEARS = ["2020-21", "2024-25", "2025-26"]` with `DEFAULT_STEEL_YEAR = "2025-26"` scaling state-wise LD/EAF slag proportionally to PIB's ~`30.0 Mt/yr` national slag estimate.
   - `Network` tracks `cost_case` separately from supply/utilisation `case`.
   - With `bagasse_ash_value_inr_per_t = 125 INR/t` and `bagasse_ash_processing_inr_per_t = 200 INR/t`, `ASH_POZ` carries a base gate deficit (`-75 INR/t`, improving up to `+150 INR/t` under high value / low processing), so raw ash incurs net transport/processing cost at base assumptions (`break_even_km = 0.0`, range `0–58.1 km`) while remaining environmentally valuable (`0.674 t CO2/t` avoided before transport). `STEEL_RAW` (`400 - 150 = +250 INR/t`) has base break-even `78.6 km` (range `0–213.2 km`).
2. **NSGA-II Architecture (`core/nsga.py`, `core/run.py`):**
   - Replaced slow `scipy.sparse` per-evaluation construction with precomputed flat index structures and NumPy vectorized repair/decode over a 4-gene genome `(u_i, p_i, rho_i, mode_order)`.
   - Added `repair_feasible()` floating-point slack projection ensuring 100% hard satisfaction of supply and receiver capacity bounds.
   - Added `_encode_flow()` warm-start sampling seeding the initial population with exact LP Pareto front solutions, corner payoff solutions, lane-selective subsets, and random exploratory diversity.
   - Added `benchmark_nsga2()` running multi-seed convergence checks and computing hypervolume ratios, compromise distance to ideal, and feasibility rate.
3. **Provenance Tiers & Uncertainty Propagation (`core/advise.py`, `core/pin.py`):**
   - `assumptions_block()` classifies every lane parameter into `sourced`, `estimated`, and `assumed` counts (`confidence = "low"` only if `n_assumed >= 2`, `"medium"` when `n_assumed == 1` or `n_estimated >= 1`, `"high"` when all are sourced). In V6, `STEEL_RAW`, `ASH_POZ`, and `MOL_DIST` advance from `"low"` to `"medium"` confidence.
   - `core/pin.py` adds `break_even_km_range` (`min–max km` across parameter bounds), `_pin_sensitivity()` (pair-level delta on net INR/t and net CO2 kg/t), and full provenance badges in JSON output.
4. **Frontend & API (`app.py`, `templates/index.html`, `static/*.js`, `static/style.css`):**
   - Restored `.modeswitch` (`User` / `Developer`) and `#dev-view` with the V6 editorial layout, added `#/api/benchmark` multi-seed table, provenance tier pills, `steel_year` selector, Pin-to-Pin pair sensitivity table (`#p-sens`), and OSRM road-geometry polyline drawing (`overview=full&geometries=geojson`).

---

## 3. Verified Precomputation, NSGA-II vs LP Benchmark & Sensitivity Results

Executed `python scripts/precompute.py` (`pop = 180`, `gens = 300`, default `steel_year = "2025-26"`):

### 9 Precomputed Scenario Fronts (`results/202*.json`)

| Season & Case | LP Compromise Dist | NSGA-II Compromise Dist | HV Ratio vs LP | NSGA-II Compromise Utilised (%) |
|---|---|---|---|---|
| `2023-24 low` | `0.4810` | `0.4887` | `1.0211` | `25.93%` |
| `2023-24 base` | `0.4906` | `0.4937` | `1.0447` | `43.40%` |
| `2023-24 high` | `0.4571` | `0.4613` | `1.1076` | `59.35%` |
| `2024-25 low` | `0.4690` | `0.4781` | `1.0381` | `25.50%` |
| `2024-25 base` | `0.4975` | `0.5113` | `1.0391` | `44.07%` |
| `2024-25 high` | `0.4635` | `0.4700` | `1.1112` | `60.46%` |
| `2025-26 low` | `0.4734` | `0.5170` | `1.0163` | `22.38%` |
| `2025-26 base` | `0.4952` | `0.5142` | `1.0296` | `42.23%` |
| `2025-26 high` | `0.4614` | `0.4659` | `1.1081` | `59.34%` |

### Multi-Seed NSGA-II vs Exact LP Benchmark (`results/nsga2_benchmark.json`)

| Scenario (`steel_year = 2025-26`) | Seeds | LP Ref HV | HV Ratio Mean ± Std (Min–Max) | LP Compromise Dist | NSGA-II Dist Mean (Min) | Feasible % |
|---|---|---|---|---|---|---|
| `2024-25 base` | 5 (`1..5`) | `0.843352` | `1.038051 ± 0.002475` (`1.035582–1.042431`) | `0.497465` | `0.502232` (`0.497554`) | `100.0%` |
| `2024-25 low` | 5 (`1..5`) | `0.846808` | `1.029607 ± 0.006145` (`1.023603–1.038067`) | `0.468977` | `0.494141` (`0.478079`) | `100.0%` |
| `2024-25 high` | 5 (`1..5`) | `0.795016` | `1.109366 ± 0.004596` (`1.100247–1.112589`) | `0.463523` | `0.473670` (`0.468916`) | `100.0%` |
| `2023-24 low` | 3 (`1..3`) | `0.841056` | `1.023495 ± 0.003405` (`1.021084–1.028310`) | `0.481000` | `0.493868` (`0.488739`) | `100.0%` |
| `2025-26 low` | 3 (`1..3`) | `0.844716` | `1.021039 ± 0.007931` (`1.014617–1.032214`) | `0.473407` | `0.497919` (`0.474924`) | `100.0%` |

### Sensitivity Highlights (`results/sensitivity_one_at_a_time.csv`, Base = `2024-25 base`)

- Base compromise utilisation: `41.24%` (`18.34 Mt` of `44.47 Mt` eligible supply), net CO2 avoided: `6.40 Mt CO2`, net benefit: `-194.67M INR`.
- Top drivers of utilised waste share (`d_util_pct`):
  1. `steel_slag_cement_share` (`Estimated`): `-13.27 pp` at `0.02` / `+14.09 pp` at `0.10` (`±2.4–2.5 Mt CO2`)
  2. `distillery_offtake_share` (`Estimated`): `±1.73 pp` (`0.252–0.378`)
  3. `bagasse_ash_cement_share` (`Estimated`): `-1.22 pp` at `0.02`
  4. `bagasse_ash_yield` (`Sourced`): `-0.90 pp` / `+0.80 pp`
  5. `cement_utilisation` (`Sourced`): `-0.57 pp` / `+0.85 pp`
- Top drivers of economic net benefit (`d_benefit_inr`):
  1. `steel_slag_value_inr_per_t` (`Estimated`, `150–650 INR/t`): `-3.06B` to `+2.93B INR`
  2. `steel_slag_processing_inr_per_t` (`Assumed`, `100–250 INR/t`): `-1.22B` to `+0.61B INR`
  3. `road_cost_inr_per_tkm` (`Sourced`, `2.58–3.78`): `-582.7M` to `+441.1M INR`

---

## 4. Remaining Limitations & Open Data Gaps

1. **Unresolved `Assumed` Placeholders:** `steel_slag_processing_inr_per_t` (`150 INR/t`), `bagasse_ash_processing_inr_per_t` (`200 INR/t`), and `rail_first_last_mile_km` (`100 km`) still have no open public dataset in India and remain marked `Assumed` / `PLACEHOLDER`.
2. **Interim Material Valuation Proxies:** `steel_slag_value_inr_per_t` (`400 INR/t` derived band using BF contract + IMYB proxy because no open MSTC LD-slag clearing archive is public) and `bagasse_ash_value_inr_per_t` (`125 INR/t` raw-ash midpoint) remain `Estimated`.
3. **Policy Volatility in Ethanol:** `distillery_offtake_share` (`31.5%` / `26.48%` actual ESY 2025-26 sugar share) reflects feedstock policy swings (ESY 2026-27 allocates exclusively from C-heavy molasses in the sugar basket).
4. **Cane Crushed History Length:** `data/history_cane_crushed_national_mt.csv` contains 3 verified annual totals (`2023–2025`), below the `MIN_POINTS = 10` safeguard in `core/forecast.py`, so sugarcane forecasting intentionally refuses to extrapolate.
5. **Spatial Resolution & Excluded Streams:** State-level flows still use hub centroids (`straight line x 1.3`); plant-level OSRM routing is live only in Maharashtra Pin-to-Pin (falling back to `1.3x` offline). Press mud, BF slag (>90% already used), and in-plant bagasse cogeneration remain excluded due to missing state-level buyer demand / unallocated surplus data.
