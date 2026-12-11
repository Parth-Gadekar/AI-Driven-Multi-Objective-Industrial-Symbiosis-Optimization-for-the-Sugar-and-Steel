"""Flask API endpoint tests for V6."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import app


@pytest.fixture(scope="module")
def client():
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_home_and_views(client):
    r = client.get("/")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "user-view" in html and "dev-view" in html and "mode-dev" in html


def test_meta_and_precomputed_result(client):
    m = client.get("/api/meta").get_json()
    assert m["version"] == "v6" and m["default_steel_year"] == "2025-26"
    assert all(p["tier"] in ("Sourced", "Estimated", "Assumed") for p in m["params"])

    r = client.get("/api/result?season=2024-25&case=base")
    assert r.status_code == 200
    j = r.get_json()
    assert j["scenario"]["steel_year"] == "2025-26"
    assert j["nsga2"]["hv_ratio_vs_lp"] >= 1.0
    assert all(v["feasible"] for v in j["methods"].values())


def test_sensitivity_benchmark_and_forecast(client):
    sens = client.get("/api/sensitivity").get_json()
    assert len(sens) > 0 and "tier" in sens[0]

    b = client.get("/api/benchmark")
    assert b.status_code == 200
    bj = b.get_json()
    assert bj["benchmarks"][0]["nsga2_summary"]["feasible_pct"] == 100.0

    fc = client.get("/api/forecast").get_json()
    assert fc[0]["status"] == "insufficient_history"
    assert fc[1]["series"] == "crude_steel_national_mt" and fc[1]["status"] == "ok"


def test_user_and_pin_apis(client):
    opt = client.get("/api/user/options").get_json()
    assert opt["steel_year"] == "2025-26"

    adv = client.get("/api/user/advice?role=steel_plant&state=Odisha&tonnes=5000").get_json()
    assert adv["request"]["steel_year"] == "2025-26"
    assert adv["confidence"]["level"] == "medium"

    pin = client.get("/api/pin/analyse?material=STEEL_RAW&exp_lat=19.095&exp_lon=74.749&imp_lat=18.52&imp_lon=73.86&tonnes=1000").get_json()
    assert pin["request"]["steel_year"] == "2025-26"
    assert len(pin["sensitivity"]) >= 4

    bad = client.get("/api/pin/analyse?material=ASH_POZ&exp_lat=28.6&exp_lon=77.2&imp_lat=18.52&imp_lon=73.86")
    assert bad.status_code == 400


def test_live_run_lp_and_steel_years(client):
    r = client.post("/api/run", json={"season": "2024-25", "case": "base", "steel_year": "2024-25", "nsga": False})
    assert r.status_code == 200
    j = r.get_json()
    assert j["scenario"]["steel_year"] == "2024-25"
    assert abs(j["lanes"][0]["supply_t"] - 26.63e6) < 0.2e6
