# Industrial Symbiosis Optimiser (V6)

State-level and Maharashtra pin-to-pin industrial symbiosis exchange model for India (steelmaking slag, bagasse fly ash, and molasses), upgraded to **V6** using verified Indian industrial datasets, provenance tracking (`Sourced`, `Estimated`, `Assumed`), an improved LP-seeded NSGA-II multi-objective solver, and national crude steel / cane crushed forecasts.

## Run

```bash
pip install -r requirements.txt
python scripts/precompute.py        # optional: regenerates results/ (scenarios, sensitivity, NSGA-II benchmarks)
python app.py                       # http://localhost:5000
python -m pytest tests -q           # runs 38 unit and API tests
```

## Two modes (switch at the top right; `#dev` opens Developer directly)

- **User mode** (`/`): Plant-manager workflow for `sugar_mill`, `steel_plant`, `cement_plant`, and `distillery` across active Indian states. Produces a partner match ranking (technical fit 30%, economics 25%, CO2 25%, use of waste 20%), per-tonne economics with low/high range, transport mode, Leaflet corridor map, national plan summary, plant-to-plant checklist, and three-tier parameter provenance (`Sourced` / `Estimated` / `Assumed`) confidence badge. Code: `core/advise.py`, `static/user.js`, endpoints `/api/user/options`, `/api/user/advice`.
- **Pin to pin (Maharashtra pilot)** (`/` -> Pin to pin tab): Interactive source/destination pin placement inside Maharashtra. Computes OSRM routed road distance and geometry when reachable (otherwise straight line x 1.3), rail eligibility beyond threshold, per-tonne economics with low/high band, CO2 savings, break-even distance (base and range), net-vs-distance curve, pair-level parameter sensitivity table, and confidence breakdown. Code: `core/pin.py`, `static/pin.js`, endpoints `/api/pin/meta`, `/api/pin/analyse`.
- **Developer mode** (`/#dev`): Scenario controls (sugar season, supply/utilisation case, steel year `2020-21` / `2024-25` / `2025-26`, compatibility threshold, objective weights, live LP/NSGA-II run), method comparison table, Pareto front projection, active flow table, lane summary, multi-seed NSGA-II vs LP benchmark table, one-at-a-time sensitivity, provenance-tagged parameters, and Holt/seasonal-naive time-series forecasts. Code: `core/model.py`, `core/solvers.py`, `core/nsga.py`, `core/run.py`, `core/forecast.py`, `static/app.js`, endpoints `/api/meta`, `/api/result`, `/api/run`, `/api/sensitivity`, `/api/benchmark`, `/api/forecast`.

## What it models (V6)

Three eligible material lanes across 22 state-hub nodes:
1. `STEEL_RAW`: Steelmaking (LD/EAF) slag to cement plants as raw-meal CaO source (`compat = 0.54`, `30.0 Mt/yr` national slag default for `2025-26`).
2. `ASH_POZ`: Bagasse fly ash to cement plants as pozzolan (`compat = 0.70`, `2.25 Mt/yr` in `2024-25 base`).
3. `MOL_DIST`: Molasses to fuel-ethanol distilleries (`compat = 0.94`, `12.23 Mt/yr` supply vs `3.85 Mt/yr` capped `31.5%` ethanol offtake). Commodity price is treated as an internal economic transfer; only transport cost enters system net benefit.

Objectives: net economic benefit (INR), waste utilised (t), transport work (t-km), net CO2 avoided (t CO2). Constraints: node supply, receiver absorption cap, compatibility cutoff (`>= 0.50`).

## Methods compared

- `nearest_feasible`, `rule_based`, `economic_only` (LP), `weighted_sum` (LP), and `nsga2_compromise` (pymoo NSGA-II).
- V6 NSGA-II uses a fast 4-gene `(u, p, rho, mode_order)` matrix decoder, LP-front + directional warm starts, floating-point feasibility repair, and multi-regime boundary initialization. Across all 5 benchmarked scenarios (21 multi-seed runs), NSGA-II achieves `100%` feasibility and hypervolume ratios of `1.021–1.109x` vs the discrete 46-point weighted-sum LP reference front.

## Documentation & provenance caveat

See [`docs/V6_CHANGELOG_AND_PROVENANCE.md`](docs/V6_CHANGELOG_AND_PROVENANCE.md) for the complete V6 dataset provenance table, mathematical changes, multi-seed benchmark results, sensitivity shifts, and open data gaps (`steel_slag_processing_inr_per_t`, `bagasse_ash_processing_inr_per_t`, `rail_first_last_mile_km` remain `Assumed` placeholders; sugarcane crushed national history has only 3 sourced annual points so cane forecasting refuses to extrapolate).
