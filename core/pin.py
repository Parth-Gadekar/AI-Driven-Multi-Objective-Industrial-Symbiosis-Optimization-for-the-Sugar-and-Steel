"""Pin-to-pin analysis (Maharashtra pilot): one exporter location and one importer location, both dropped on a map.

No plant register is needed: the user supplies the two points. For that single pair this module gives the same kind of
answer as the state-level advice: distance and mode, per-tonne economics with a low/high cost range, CO2, a 0-100
match score built like the original prototype's (fit 30, economics 25, CO2 25, use of waste 20), break-even
distance (with optimistic/pessimistic sensitivity range), a net-versus-distance curve, pair-level parameter sensitivity,
and provenance-tagged assumptions.

Rules are the model's own (core/model.py `_transport`: road, or rail when the haul is long and rail is cheaper) and
the prices, shares and CO2 factors come from the same V6 parameter table. Road distance is a straight line x 1.3
circuity unless the browser supplies a routed road distance (OSRM).
"""
from __future__ import annotations
from functools import lru_cache
import heapq
import json
import math
import numpy as np
import pandas as pd
from . import advise as A, data as D, model as M

# lat_min, lat_max, lon_min, lon_max: approximate bounding box of Maharashtra (it also covers slivers of neighbouring states)
MH_BBOX = (15.6, 22.1, 72.6, 80.9)
CIRCUITY = 1.3
DIRECT_RAIL_KM = 5.0
MH = "Maharashtra"

MATERIALS = {
    "ASH_POZ":   {"exporter": "Sugar mill", "importer": "Cement plant"},
    "MOL_DIST":  {"exporter": "Sugar mill", "importer": "Distillery"},
    "STEEL_RAW": {"exporter": "Steel plant", "importer": "Cement plant"},
}

SENS_PARAMS = {
    "STEEL_RAW": [
        "steel_slag_value_inr_per_t", "steel_slag_processing_inr_per_t",
        "road_cost_inr_per_tkm", "rail_cost_inr_per_tkm", "rail_first_last_mile_km",
        "co2_road_kg_per_tkm", "co2_rail_kg_per_tkm", "steel_slag_cao_fraction",
    ],
    "ASH_POZ": [
        "bagasse_ash_value_inr_per_t", "bagasse_ash_processing_inr_per_t",
        "road_cost_inr_per_tkm", "rail_cost_inr_per_tkm", "rail_first_last_mile_km",
        "co2_road_kg_per_tkm", "co2_rail_kg_per_tkm", "ash_cement_replacement_ratio", "opc_co2_t_per_t",
    ],
    "MOL_DIST": [
        "road_cost_inr_per_tkm", "rail_cost_inr_per_tkm", "rail_first_last_mile_km",
        "co2_road_kg_per_tkm", "co2_rail_kg_per_tkm", "molasses_price_usd_per_t", "inr_per_usd",
    ],
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


@lru_cache(maxsize=1)
def load_rail_terminals() -> list[dict]:
    df = pd.read_csv(D.DATA / "maharashtra_rail_terminals.csv", keep_default_na=False)
    return df.to_dict("records")


@lru_cache(maxsize=1)
def _rail_graph() -> tuple[list[list[float]], dict[int, list[tuple[int, float, list[list[float]]]]], list[list[list[float]]]]:
    raw = json.loads((D.DATA / "maharashtra_rail_network.json").read_text(encoding="utf-8"))
    nodes = raw["nodes"]
    adj: dict[int, list[tuple[int, float, list[list[float]]]]] = {i: [] for i in range(len(nodes))}
    all_lines = []
    for u, v, d, coords in raw["edges"]:
        adj[u].append((v, float(d), coords))
        adj[v].append((u, float(d), list(reversed(coords))))
        all_lines.append(coords)
    return nodes, adj, all_lines


def _nearest_terminal(lat: float, lon: float) -> dict:
    best = None
    best_d = float("inf")
    for t in load_rail_terminals():
        d = haversine_km(lat, lon, float(t["lat"]), float(t["lon"]))
        if d < best_d:
            best_d = d
            best = t
    return {
        **best,
        "lat": float(best["lat"]),
        "lon": float(best["lon"]),
        "node_id": int(best["node_id"]),
        "straight_km": float(best_d),
        "est_road_km": float(best_d * CIRCUITY),
    }


def _shortest_rail_path(src_node: int, dst_node: int, src_term: dict, dst_term: dict) -> tuple[float, list[list[float]], list[dict]]:
    nodes, adj, _ = _rail_graph()
    if src_node == dst_node:
        pts = [[src_term["lat"], src_term["lon"]]]
        via = [{"code": src_term["code"], "name": src_term["name"], "lat": src_term["lat"], "lon": src_term["lon"]}]
        return 0.0, pts, via
    dist = {src_node: 0.0}
    prev = {}
    pq = [(0.0, src_node)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == dst_node:
            break
        if d > dist.get(u, float("inf")):
            continue
        for v, w, coords in adj[u]:
            nd = d + w
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                prev[v] = (u, coords)
                heapq.heappush(pq, (nd, v))
    if dst_node not in dist:
        straight = haversine_km(src_term["lat"], src_term["lon"], dst_term["lat"], dst_term["lon"])
        pts = [[src_term["lat"], src_term["lon"]], [dst_term["lat"], dst_term["lon"]]]
        via = [
            {"code": src_term["code"], "name": src_term["name"], "lat": src_term["lat"], "lon": src_term["lon"]},
            {"code": dst_term["code"], "name": dst_term["name"], "lat": dst_term["lat"], "lon": dst_term["lon"]},
        ]
        return float(straight * 1.15), pts, via

    track_pts: list[list[float]] = []
    node_seq = []
    cur = dst_node
    while cur in prev:
        u, coords = prev[cur]
        track_pts = coords[:-1] + track_pts
        node_seq.append(cur)
        cur = u
    node_seq.append(src_node)
    node_seq.reverse()
    track_pts.append(nodes[dst_node])

    # Prepend/append exact station anchor if snapped slightly off track vertex
    if track_pts and haversine_km(src_term["lat"], src_term["lon"], track_pts[0][0], track_pts[0][1]) > 0.2:
        track_pts = [[round(src_term["lat"], 4), round(src_term["lon"], 4)]] + track_pts
    if track_pts and haversine_km(dst_term["lat"], dst_term["lon"], track_pts[-1][0], track_pts[-1][1]) > 0.2:
        track_pts = track_pts + [[round(dst_term["lat"], 4), round(dst_term["lon"], 4)]]

    via = [
        {"code": src_term["code"], "name": src_term["name"], "lat": src_term["lat"], "lon": src_term["lon"]},
        {"code": dst_term["code"], "name": dst_term["name"], "lat": dst_term["lat"], "lon": dst_term["lon"]},
    ]
    return float(dist[dst_node]), track_pts, via


def _plausible_road(km: float | None, straight: float) -> bool:
    return km is not None and math.isfinite(km) and 0.98 * straight <= km <= 3.0 * straight + 25.0


@lru_cache(maxsize=1)
def _mh_boundary() -> dict | None:
    p = D.DATA / "maharashtra_boundary.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def meta() -> dict:
    _, _, all_lines = _rail_graph()
    terms = load_rail_terminals()
    return {
        "bbox": MH_BBOX,
        "circuity": CIRCUITY,
        "materials": [{"id": m, "name": A.LANE_INFO[m]["name"], **v} for m, v in MATERIALS.items()],
        "seasons": D.SEASONS,
        "cases": D.CASES,
        "rail_station_count": len(terms),
        "rail_tracks": all_lines,
        "state_boundary": _mh_boundary(),
    }


def _point(name: str, p) -> tuple[float, float]:
    try:
        lat, lon = float(p[0]), float(p[1])
    except (TypeError, ValueError, IndexError):
        raise ValueError(f"{name} location is missing or not a number")
    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise ValueError(f"{name} location is not a number")
    la0, la1, lo0, lo1 = MH_BBOX
    if not (la0 <= lat <= la1 and lo0 <= lon <= lo1):
        raise ValueError(f"The {name} pin is outside the Maharashtra pilot area. Drop it inside Maharashtra.")
    return lat, lon


def _clip01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def _pair_eval(material: str, km: float, P: D.Params, case: str = "base"):
    """Evaluate single-pair (net_inr_t, transport_cost_inr_t, co2_net_t, co2_avoided_t, co2_transport_t, rail_used, gross_val, top)."""
    cost_arr, co2_arr, rail_arr = M._transport(np.array([km], float), P, "base")
    t_cost, t_co2, rail = float(cost_arr[0]), float(co2_arr[0]), bool(rail_arr[0])
    if material == "STEEL_RAW":
        val = P.get("steel_slag_value_inr_per_t")
        proc = P.get("steel_slag_processing_inr_per_t")
        avoided = P.get("steel_slag_cao_fraction", case) * P.get("calcination_co2_per_t_cao", case)
        gross = val
    elif material == "ASH_POZ":
        val = P.get("bagasse_ash_value_inr_per_t")
        proc = P.get("bagasse_ash_processing_inr_per_t")
        avoided = P.get("opc_co2_t_per_t", case) * P.get("ash_cement_replacement_ratio", case)
        gross = val
    else:
        val, proc, avoided = 0.0, P.get("molasses_processing_inr_per_t"), 0.0
        gross = P.get("molasses_price_usd_per_t") * P.get("inr_per_usd")
    top = val - proc
    return top - t_cost, t_cost, avoided - t_co2, avoided, t_co2, rail, gross, top


def _break_even_for(P: D.Params, val: float, proc: float) -> float:
    fine = np.arange(0, 5001, 1.0)
    t_cost, _, _ = M._transport(fine, P, "base")
    fn = (val - proc) - t_cost
    neg = np.nonzero(fn <= 0)[0]
    return float(fine[neg[0]]) if len(neg) else 5000.0


def _pin_sensitivity(material: str, km: float, P0: D.Params, case: str, is_rail: bool, cost_only: bool) -> list[dict]:
    """One-at-a-time parameter sensitivity for the specific pin pair."""
    rows = []
    for pname in SENS_PARAMS[material]:
        if pname in ("rail_cost_inr_per_tkm", "rail_first_last_mile_km", "co2_rail_kg_per_tkm") and not is_rail:
            continue
        if pname == "road_cost_inr_per_tkm" and is_rail:
            # road_cost still enters first/last mile on rail, so keep it
            pass
        lo, bv, hi = float(P0.table.loc[pname, "low"]), float(P0.table.loc[pname, "base"]), float(P0.table.loc[pname, "high"])
        if lo == hi:
            continue
        label, unit, mult = A.PLAIN.get(pname, (pname, str(P0.table.loc[pname, "unit"]), 1))
        res = {}
        for tag, v in (("low", lo), ("high", hi)):
            P = D.Params(P0.table.copy())
            P.table.loc[pname, "base"] = v
            P.table.loc[pname, case] = v
            net_v, cost_v, co2_v, _, _, _, _, top_v = _pair_eval(material, km, P, case)
            be_v = None if cost_only else _break_even_for(
                P,
                P.get("steel_slag_value_inr_per_t") if material == "STEEL_RAW" else P.get("bagasse_ash_value_inr_per_t"),
                P.get("steel_slag_processing_inr_per_t") if material == "STEEL_RAW" else P.get("bagasse_ash_processing_inr_per_t"),
            )
            res[tag] = (net_v, cost_v, co2_v, be_v)
        rows.append({
            "parameter": pname,
            "label": label,
            "unit": unit,
            "tier": P0.tier(pname),
            "low": round(lo * mult, 3),
            "base": round(bv * mult, 3),
            "high": round(hi * mult, 3),
            "net_low_inr_t": round(res["low"][0], 1),
            "net_high_inr_t": round(res["high"][0], 1),
            "co2_low_t_t": round(res["low"][2], 4),
            "co2_high_t_t": round(res["high"][2], 4),
            "break_even_low_km": res["low"][3],
            "break_even_high_km": res["high"][3],
        })
    return rows


def analyse(material: str, exporter, importer, tonnes: float | None = None, importer_capacity_t: float | None = None,
            road_km: float | None = None, first_mile_road_km: float | None = None, last_mile_road_km: float | None = None,
            season: str = "2024-25", case: str = "base") -> dict:
    if material not in MATERIALS:
        raise ValueError(f"unknown material '{material}'")
    if season not in D.SEASONS or case not in D.CASES:
        raise ValueError("bad season or case")
    for nm, v in (("tonnes", tonnes), ("importer capacity", importer_capacity_t)):
        if v is not None and (not math.isfinite(v) or v <= 0):
            raise ValueError(f"{nm} must be a positive number")
    e_lat, e_lon = _point("exporter", exporter)
    i_lat, i_lon = _point("importer", importer)

    straight = haversine_km(e_lat, e_lon, i_lat, i_lon)
    est = straight * CIRCUITY
    km, source = est, "estimate"
    if _plausible_road(road_km, straight):
        km, source = float(road_km), "routed"

    info = A.LANE_INFO[material]
    nets = {cc: A._net(season, case, cc) for cc in D.CASES}
    base = nets["base"]
    li = next(i for i, l in enumerate(base.lanes) if l.lane_id == material)
    lane = base.lanes[li]
    if not lane.eligible:
        raise ValueError(f"The {info['name'].lower()} route is switched off at the current compatibility threshold.")
    cost_only = abs(lane.value_inr_t - lane.processing_inr_t) < 1e-9

    def per_tonne(kms: np.ndarray, cc: str):
        l = nets[cc].lanes[li]
        cost, co2, rail = M._transport(np.asarray(kms, float), nets[cc].params, cc)
        return (l.value_inr_t - l.processing_inr_t) - cost, cost, co2, rail

    net_b, cost_b, co2_b, rail_b = (float(x[0]) for x in per_tonne([km], "base"))
    rng = [float(per_tonne([km], cc)[0][0]) for cc in D.CASES]
    avoided = float(lane.co2_avoided_t_per_t)
    co2_net = avoided - co2_b
    gross = A._gross_value(base, lane, cost_only)
    top_base = float(lane.value_inr_t - lane.processing_inr_t)

    # ---- station-to-station multimodal Train + Truck route ----
    P0 = base.params
    origin_term = _nearest_terminal(e_lat, e_lon)
    dest_term = _nearest_terminal(i_lat, i_lon)
    fm_km = float(first_mile_road_km) if _plausible_road(first_mile_road_km, origin_term["straight_km"]) else origin_term["est_road_km"]
    fm_src = "routed" if _plausible_road(first_mile_road_km, origin_term["straight_km"]) else "estimate"
    lm_km = float(last_mile_road_km) if _plausible_road(last_mile_road_km, dest_term["straight_km"]) else dest_term["est_road_km"]
    lm_src = "routed" if _plausible_road(last_mile_road_km, dest_term["straight_km"]) else "estimate"
    rail_km, rail_track_coords, rail_path = _shortest_rail_path(origin_term["node_id"], dest_term["node_id"], origin_term, dest_term)
    same_term = origin_term["code"] == dest_term["code"]

    r_road = P0.get("road_cost_inr_per_tkm")
    r_rail = P0.get("rail_cost_inr_per_tkm")
    c_road = P0.get("co2_road_kg_per_tkm") / 1000.0
    c_rail = P0.get("co2_rail_kg_per_tkm") / 1000.0

    direct_road_cost = r_road * km
    direct_road_co2 = c_road * km
    direct_road_net = top_base - direct_road_cost

    transfer_km = fm_km + lm_km
    mm_truck_cost = r_road * transfer_km
    mm_rail_cost = r_rail * rail_km
    mm_total_cost = mm_truck_cost + mm_rail_cost
    mm_co2_transport = c_road * transfer_km + c_rail * rail_km
    mm_co2_net = avoided - mm_co2_transport
    mm_net = top_base - mm_total_cost
    mm_cheaper = (not same_term) and (mm_total_cost < direct_road_cost)

    routes = {
        "recommended_mode": "rail_multimodal" if mm_cheaper else "road",
        "road": {
            "km": km,
            "source": source,
            "cost_inr_t": direct_road_cost,
            "net_inr_t": direct_road_net,
            "co2_transport_t": direct_road_co2,
            "co2_net_t": avoided - direct_road_co2,
        },
        "rail_multimodal": {
            "available": not same_term,
            "same_terminal": same_term,
            "cheaper_than_road": mm_cheaper,
            "cost_diff_vs_road_inr_t": mm_total_cost - direct_road_cost,
            "co2_saved_vs_road_t": direct_road_co2 - mm_co2_transport,
            "origin_terminal": {
                **origin_term,
                "truck_km": fm_km,
                "truck_source": fm_src,
                "direct_rail_accessible": origin_term["straight_km"] <= DIRECT_RAIL_KM,
            },
            "dest_terminal": {
                **dest_term,
                "truck_km": lm_km,
                "truck_source": lm_src,
                "direct_rail_accessible": dest_term["straight_km"] <= DIRECT_RAIL_KM,
            },
            "first_mile_truck_km": fm_km,
            "rail_km": rail_km,
            "last_mile_truck_km": lm_km,
            "truck_transfer_km": transfer_km,
            "total_km": transfer_km + rail_km,
            "path": rail_path,
            "track_coords": rail_track_coords,
            "truck_transfer_cost_inr_t": mm_truck_cost,
            "rail_haul_cost_inr_t": mm_rail_cost,
            "cost_inr_t": mm_total_cost,
            "net_inr_t": mm_net,
            "co2_transport_t": mm_co2_transport,
            "co2_net_t": mm_co2_net,
        },
    }

    # ---- match score: same four factors and weights as state-level advice ----
    compat = float(lane.compat)
    util = None
    if tonnes and importer_capacity_t:
        util = _clip01(_clip01(importer_capacity_t / tonnes) * compat + (1 - compat) * 0.1)
    f = {"compatibility": compat,
         "economic": _clip01((gross - lane.processing_inr_t - cost_b) / gross) if gross > 0 else None,
         "co2": _clip01(co2_net / avoided) if avoided > 0 else None,
         "utilization": util}
    used = {k: v for k, v in f.items() if v is not None}
    score = 100 * sum(A.MATCH_WEIGHTS[k] * v for k, v in used.items()) / sum(A.MATCH_WEIGHTS[k] for k in used)

    # ---- verdict, break-even distance (with range) and net-versus-distance curve ----
    grid = np.arange(0, max(900.0, 1.6 * km, 1.2 * (transfer_km + rail_km)) + 1, 5.0)
    gn, gc, _, gr = per_tonne(grid, "base")
    rail_pair_cost_grid = r_road * transfer_km + r_rail * grid
    rail_pair_val_grid = rail_pair_cost_grid if cost_only else (top_base - rail_pair_cost_grid)
    if not cost_only:
        val_p = "steel_slag_value_inr_per_t" if material == "STEEL_RAW" else "bagasse_ash_value_inr_per_t"
        proc_p = "steel_slag_processing_inr_per_t" if material == "STEEL_RAW" else "bagasse_ash_processing_inr_per_t"
        cost_hi = M._transport(grid, P0, "high")[0]
        cost_lo = M._transport(grid, P0, "low")[0]
        gn_lo = (P0.get(val_p, "low") - P0.get(proc_p, "high")) - cost_hi
        gn_hi = (P0.get(val_p, "high") - P0.get(proc_p, "low")) - cost_lo
    else:
        gn_lo = M._transport(grid, P0, "low")[0]
        gn_hi = M._transport(grid, P0, "high")[0]
    curve = [{
        "km": float(k),
        "value": float(c if cost_only else n),
        "rail_value": float(rv),
        "low": float(min(lo, hi)),
        "high": float(max(lo, hi)),
        "mode": "rail" if r else "road",
    } for k, n, c, rv, lo, hi, r in zip(grid, gn, gc, rail_pair_val_grid, gn_lo, gn_hi, gr)]
    break_even = None
    break_even_range = None
    if not cost_only:
        fine = np.arange(0, 5001, 1.0)
        fn = per_tonne(fine, "base")[0]
        neg = np.nonzero(fn <= 0)[0]
        break_even = float(fine[neg[0]]) if len(neg) else None
        top = lane.value_inr_t - lane.processing_inr_t
        verdict = "pays" if (top > 0 and net_b > 0.25 * top) else "marginal" if net_b > 0 else "loses"

        # Optimistic (max value, min processing, low freight) and pessimistic (min value, max processing, high freight) break-even
        be_vals = []
        for vc, pc, fc in (("low", "high", "high"), ("high", "low", "low")):
            top_ext = P0.get(val_p, vc) - P0.get(proc_p, pc)
            cost_ext, _, _ = M._transport(fine, P0, fc)
            neg_ext = np.nonzero((top_ext - cost_ext) <= 0)[0]
            be_vals.append(float(fine[neg_ext[0]]) if len(neg_ext) else 5000.0)
        break_even_range = [min(be_vals), max(be_vals)]
    else:
        share = cost_b / gross
        verdict = "pays" if share < 0.05 else "marginal" if share < 0.15 else "loses"

    assumptions, n_assumed, n_estimated, n_sourced, confidence = A.assumptions_block(base.params, info)
    sens = _pin_sensitivity(material, km, base.params, case, bool(rail_b), cost_only)
    si = base.nodes.index(MH)
    out = {
        "request": {"material": material, "tonnes": tonnes, "importer_capacity_t": importer_capacity_t,
                    "season": season, "case": case, "steel_year": base.steel_year},
        "material": {"id": material, "name": info["name"], "short": info["short"], "use": info["use"], "partner": info["partner"],
                     "value_note": info.get("value_note"), "cost_only": cost_only, **MATERIALS[material]},
        "exporter": {"lat": e_lat, "lon": e_lon}, "importer": {"lat": i_lat, "lon": i_lon},
        "distance": {"km": km, "source": source, "straight_km": straight, "estimate_km": est, "mode": "rail" if rail_b else "road"},
        "routes": routes,
        "per_tonne": {"gross_value_inr": gross, "value_after_handling_inr": top_base,
                      "transport_inr": cost_b, "net_inr": net_b, "net_inr_range": [min(rng), max(rng)],
                      "co2_avoided_t": avoided, "co2_transport_t": co2_b, "co2_net_t": co2_net},
        "compatibility": round(compat, 3), "factors": {k: (round(v, 3) if v is not None else None) for k, v in f.items()},
        "score": round(score, 1), "verdict": verdict, "break_even_km": break_even,
        "break_even_km_range": break_even_range, "curve": curve, "sensitivity": sens,
        "maharashtra": {"supply_t": float(lane.supply[si]), "receiver_capacity_t": float(lane.cap[si])},
        "confidence": {"level": confidence, "placeholders": n_assumed, "assumed": n_assumed,
                       "estimated": n_estimated, "sourced": n_sourced, "assumptions": assumptions},
        "questions": info["questions"],
    }
    if tonnes:
        matched = float(min(tonnes, importer_capacity_t) if importer_capacity_t else tonnes)
        out["annual"] = {
            "tonnes": tonnes,
            "matched_tonnes": matched,
            "net_inr": tonnes * net_b,
            "net_inr_range": [tonnes * min(rng), tonnes * max(rng)],
            "transport_inr": tonnes * cost_b,
            "co2_t": tonnes * co2_net,
            "matched_net_inr": matched * net_b,
            "matched_net_inr_range": [matched * min(rng), matched * max(rng)],
            "matched_transport_inr": matched * cost_b,
            "matched_co2_t": matched * co2_net,
            "fits_capacity": (importer_capacity_t >= tonnes) if importer_capacity_t else None,
        }
    return out
