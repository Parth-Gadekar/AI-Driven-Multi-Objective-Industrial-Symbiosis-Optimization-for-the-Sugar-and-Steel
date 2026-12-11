import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
import pytest
from core import model as M, solvers as S, run as R, forecast as F, data as D


@pytest.fixture(scope="module")
def net():
    return M.build("2024-25", "base")


def test_supply_matches_source_files(net):
    # V6 defaults to FY25-26 PIB ~30 Mt/yr slag; 2020-21 matches raw CSV; molasses matches state rows (mid)
    import pandas as pd
    assert net.lanes[0].supply.sum() == pytest.approx(30.0e6, rel=1e-9)
    n20 = M.build("2024-25", "base", steel_year="2020-21")
    slag = pd.read_csv(D.DATA / "steel_slag_estimate_by_state_2020_21.csv").steelmaking_slag_t_mid.sum()
    assert n20.lanes[0].supply.sum() == pytest.approx(slag, rel=1e-9)
    n24 = M.build("2024-25", "base", steel_year="2024-25")
    assert n24.lanes[0].supply.sum() == pytest.approx(slag * D.steel_scale_2024_25(), rel=1e-9)
    df = D.load_sugar("2024-25")
    assert net.lanes[2].supply.sum() == pytest.approx(df.molasses_tonnes_mid.sum(), rel=1e-9)


def test_all_baselines_feasible(net):
    ideal, nadir, _ = S.payoff(net)
    w = S.DEFAULT_WEIGHTS / S.DEFAULT_WEIGHTS.sum()
    for x in (S.nearest_feasible(net), S.rule_based(net), S.economic_only(net), S.weighted_sum(net, w, ideal, nadir)):
        assert M.check_feasible(net, x)["ok"]


def test_economic_only_is_best_on_economics(net):
    xe = S.economic_only(net)
    for x in (S.nearest_feasible(net), S.rule_based(net)):
        assert M.objectives(net, xe)[0] >= M.objectives(net, x)[0] - 1e-3


def test_no_flow_without_supply_or_capacity(net):
    x = S.economic_only(net)
    for a in np.nonzero(x > 1e-6)[0]:
        l = net.lanes[net.arc_lane[a]]
        assert l.supply[net.arc_s[a]] > 0 and l.cap[net.arc_r[a]] > 0


def test_threshold_removes_lane():
    n = M.build("2024-25", "base", threshold=0.6)
    assert not n.lanes[0].eligible and set(n.arc_lane) == {1, 2}


def test_case_ordering_of_supply_and_utilisation():
    u = {c: R.summarize(M.build("2024-25", c), S.economic_only(M.build("2024-25", c)))["utilised_t"] for c in D.CASES}
    assert u["low"] <= u["base"] <= u["high"]


def test_rail_used_only_beyond_threshold(net):
    for km, mode in zip(net.arc_km, net.arc_mode):
        if mode == "rail":
            assert km >= net.params.get("rail_threshold_km")


def test_nsga_feasible_and_deterministic(net):
    ideal, nadir, _ = S.payoff(net)
    from core import nsga
    f1, F1 = nsga.run_nsga2(net, ideal, nadir, pop=40, gens=12, seed=3)
    f2, F2 = nsga.run_nsga2(net, ideal, nadir, pop=40, gens=12, seed=3)
    assert np.allclose(F1, F2)
    assert all(M.check_feasible(net, x)["ok"] for x in f1)


def test_forecast_refuses_short_history():
    res = F.forecast_series("cane_crushed_national_mt")
    assert res["status"] == "insufficient_history" and res["n_points"] == 3


def test_forecast_runs_on_crude_steel_series():
    res = F.forecast_series("crude_steel_national_mt")
    assert res["status"] == "ok"
    assert res["n_points"] == 11
    assert res["missing_years"] == [2015]
    assert res["beats_naive"] is True
    assert len(res["forecast"]) == 2 and res["forecast"][0] > 0


def test_forecast_backtest_harness_on_synthetic_trend():
    y = 100 + 5 * np.arange(20) + np.random.default_rng(0).normal(0, 1, 20)
    bt = F.backtest(y)
    assert bt.loc["drift", "mae_vs_naive"] < 1 and bt.loc["linear", "mae_vs_naive"] < 1


def test_parameter_provenance_tiers():
    P = D.Params.load()
    tiers = {P.tier(k) for k in P.table.index}
    assert tiers <= {"Sourced", "Estimated", "Assumed"}
    assert P.tier("inr_per_usd") == "Sourced" and P.get("inr_per_usd") == pytest.approx(92.715)
    assert P.tier("co2_road_kg_per_tkm") == "Sourced" and P.get("co2_road_kg_per_tkm") == pytest.approx(0.120)
    assert P.tier("co2_rail_kg_per_tkm") == "Sourced" and P.get("co2_rail_kg_per_tkm") == pytest.approx(0.0115)
    assert P.tier("cement_utilisation") == "Sourced" and P.get("cement_utilisation") == pytest.approx(0.70)
    assert P.tier("steel_slag_cement_share") == "Estimated" and P.get("steel_slag_cement_share") == pytest.approx(0.05)
    assert P.tier("bagasse_ash_value_inr_per_t") == "Estimated" and P.get("bagasse_ash_value_inr_per_t") == pytest.approx(125.0)
    assert P.tier("rail_first_last_mile_km") == "Assumed"
