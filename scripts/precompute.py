"""Precompute V6 scenario results (JSON), one-at-a-time sensitivity table, and multi-seed NSGA-II benchmarks.
Run from project root:  python scripts/precompute.py [--quick]
"""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import numpy as np
import pandas as pd
from core import data as D, model as M, solvers as S, run as R

quick = "--quick" in sys.argv
pop, gens = (60, 40) if quick else (180, 300)
out = ROOT / "results"
out.mkdir(exist_ok=True)

for season in D.SEASONS:
    for case in D.CASES:
        r = R.run_scenario(season, case, steel_year=D.DEFAULT_STEEL_YEAR, nsga_pop=pop, nsga_gens=gens, seed=1)
        (out / f"{season}_{case}.json").write_text(json.dumps(r))
        print(season, case, "hv/LP", round(r["nsga2"]["hv_ratio_vs_lp"], 4),
              "nsga_d", round(r["nsga2"]["compromise_dist_ideal"], 4),
              "lp_d", round(r["nsga2"]["lp_compromise_dist_ideal"], 4),
              r["runtime_s"], "s", flush=True)

# ---- one-at-a-time sensitivity on the weighted-sum solution (2024-25 base scenario, V6 defaults) ----
P0 = D.Params.load()
net_base = M.build("2024-25", "base", steel_year=D.DEFAULT_STEEL_YEAR, params=P0)
base = R.summarize(net_base, S.weighted_sum(net_base, S.DEFAULT_WEIGHTS / S.DEFAULT_WEIGHTS.sum(), *S.payoff(net_base)[:2]))
rows = []
for name in P0.table.index:
    lo, hi = float(P0.table.loc[name, "low"]), float(P0.table.loc[name, "high"])
    if lo == hi or name in ("steel_scale_2024_25", "compat_threshold"):
        continue
    for tag, v in (("low", lo), ("high", hi)):
        P = D.Params(P0.table.copy())
        P.table.loc[name, "base"] = v
        n = M.build("2024-25", "base", steel_year=D.DEFAULT_STEEL_YEAR, params=P)
        i, nd, _ = S.payoff(n)
        s = R.summarize(n, S.weighted_sum(n, S.DEFAULT_WEIGHTS / S.DEFAULT_WEIGHTS.sum(), i, nd))
        rows.append({
            "parameter": name,
            "status": P0.status(name),
            "tier": P0.tier(name),
            "setting": tag,
            "value": v,
            "utilised_pct": s["utilised_pct_of_supply"],
            "net_benefit_inr": s["net_benefit_inr"],
            "net_co2_t": s["net_co2_t"],
            "mean_haul_km": s["mean_haul_km"],
            "d_util_pct": s["utilised_pct_of_supply"] - base["utilised_pct_of_supply"],
            "d_benefit_inr": s["net_benefit_inr"] - base["net_benefit_inr"],
            "d_co2_t": s["net_co2_t"] - base["net_co2_t"],
        })
df = pd.DataFrame(rows)
df.to_csv(out / "sensitivity_one_at_a_time.csv", index=False)
(out / "sensitivity_base.json").write_text(json.dumps(base))
print(df.assign(spread=df.d_util_pct.abs()).sort_values("spread", ascending=False).head(10)[["parameter", "tier", "setting", "d_util_pct", "d_benefit_inr", "d_co2_t"]].to_string(), flush=True)

# ---- multi-seed NSGA-II vs LP benchmark ----
bench_cases = [
    ("2024-25", "base", (1, 2, 3, 4, 5)),
    ("2024-25", "low",  (1, 2, 3, 4, 5)),
    ("2024-25", "high", (1, 2, 3, 4, 5)),
    ("2023-24", "low",  (1, 2, 3)),
    ("2025-26", "low",  (1, 2, 3)),
]
bench = []
for s, c, seeds in bench_cases:
    b = R.benchmark_nsga2(s, c, steel_year=D.DEFAULT_STEEL_YEAR, seeds=seeds, pop=pop, gens=gens)
    bench.append(b)
    ns = b["nsga2_summary"]
    print("BENCH", s, c, "seeds", len(seeds), "hv_mean", ns["hv_ratio_mean"], "std", ns["hv_ratio_std"],
          "min", ns["hv_ratio_min"], "max", ns["hv_ratio_max"], "feasible%", ns["feasible_pct"], flush=True)
(out / "nsga2_benchmark.json").write_text(json.dumps({"steel_year": D.DEFAULT_STEEL_YEAR, "benchmarks": bench}, indent=2))
