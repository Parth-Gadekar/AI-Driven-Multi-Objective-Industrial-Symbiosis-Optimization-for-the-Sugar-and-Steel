"""Build clean Maharashtra rail station and track routing files from BharAtlas IRGIS & CRIS exports."""
from __future__ import annotations
import json
import math
from collections import defaultdict
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SCRATCH = Path(r"C:\Users\userm\.gemini\antigravity\brain\ee9a0fa6-868a-4f60-a15f-a72f7e744089\scratch")

MH_BBOX = (15.6, 22.1, 72.6, 80.9)


def in_mh(lon: float, lat: float) -> bool:
    return MH_BBOX[0] <= lat <= MH_BBOX[1] and MH_BBOX[2] <= lon <= MH_BBOX[3]


def hav_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def dp_simplify(pts: list, eps: float = 0.0022) -> list:
    if len(pts) <= 2:
        return pts
    a, b = pts[0], pts[-1]
    dx, dy = b[0] - a[0], b[1] - a[1]
    denom = math.hypot(dx, dy)
    best_i, best_d = 0, -1.0
    for i in range(1, len(pts) - 1):
        d = abs(dy * pts[i][0] - dx * pts[i][1] + b[0] * a[1] - b[1] * a[0]) / denom if denom > 1e-12 else math.hypot(pts[i][0] - a[0], pts[i][1] - a[1])
        if d > best_d:
            best_d, best_i = d, i
    if best_d > eps:
        return dp_simplify(pts[:best_i + 1], eps)[:-1] + dp_simplify(pts[best_i:], eps)
    return [a, b]


def main():
    tr_gj = json.loads((SCRATCH / "IR_Tracks.geojson").read_text(encoding="utf-8"))
    st_gj = json.loads((SCRATCH / "IR_Stations_Merged.geojson").read_text(encoding="utf-8"))

    mh_lines = []
    for ft in tr_gj["features"]:
        g = ft.get("geometry")
        if not g:
            continue
        lines = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
        for ln in lines:
            if len(ln) >= 2 and any(in_mh(p[0], p[1]) for p in ln):
                mh_lines.append(dp_simplify(ln, 0.0022))

    # Deduplicate vertices within 0.004 deg (~440m)
    all_pts = [pt for ln in mh_lines for pt in ln]
    tree = cKDTree(np.array(all_pts))
    parent = list(range(len(all_pts)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j in tree.query_pairs(0.004):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    roots = sorted({find(i) for i in range(len(all_pts))})
    rmap = {r: k for k, r in enumerate(roots)}
    clusters = defaultdict(list)
    idx = 0
    for ln in mh_lines:
        for pt in ln:
            clusters[rmap[find(idx)]].append(pt)
            idx += 1

    nodes = {k: (sum(p[0] for p in v) / len(v), sum(p[1] for p in v) / len(v)) for k, v in clusters.items()}
    adj: dict[int, dict[int, float]] = defaultdict(dict)
    idx = 0
    for ln in mh_lines:
        for m in range(len(ln) - 1):
            u, v = rmap[find(idx + m)], rmap[find(idx + m + 1)]
            if u != v:
                w = hav_km(nodes[u][0], nodes[u][1], nodes[v][0], nodes[v][1])
                if v not in adj[u] or w < adj[u][v]:
                    adj[u][v] = adj[v][u] = w
        idx += len(ln)

    # Bridge residual IRGIS yard / missing-block gaps iteratively so track corridors unite
    def get_comps():
        seen = set()
        comps = []
        for n in nodes:
            if n in seen:
                continue
            q = [n]
            seen.add(n)
            c = []
            while q:
                cur = q.pop()
                c.append(cur)
                for nb in adj[cur]:
                    if nb not in seen:
                        seen.add(nb)
                        q.append(nb)
            comps.append(c)
        comps.sort(key=len, reverse=True)
        return comps

    for max_deg in (0.04, 0.12, 0.25, 0.45):
        while True:
            comps = get_comps()
            if len(comps) <= 1:
                break
            comp_id = {n: ci for ci, c in enumerate(comps) for n in c}
            all_n = list(nodes.keys())
            ntree = cKDTree(np.array([nodes[n] for n in all_n]))
            best_edge = {}
            for i, j in ntree.query_pairs(max_deg):
                u, v = all_n[i], all_n[j]
                cu, cv = comp_id[u], comp_id[v]
                if cu != cv:
                    pair = (min(cu, cv), max(cu, cv))
                    d = hav_km(nodes[u][0], nodes[u][1], nodes[v][0], nodes[v][1])
                    if pair not in best_edge or d < best_edge[pair][0]:
                        best_edge[pair] = (d, u, v)
            if not best_edge:
                break
            for d, u, v in best_edge.values():
                adj[u][v] = adj[v][u] = d

    comps = get_comps()
    main_set = set(comps[0])

    # Keep all non-halt Maharashtra stations (plus state-blank stations inside MH_BBOX on main railways)
    mh_st = {}
    for ft in st_gj["features"]:
        g = ft.get("geometry")
        if not g or g["type"] != "Point":
            continue
        lon, lat = float(g["coordinates"][0]), float(g["coordinates"][1])
        if not in_mh(lon, lat):
            continue
        p = ft["properties"]
        st_str = (p.get("state") or "").strip().lower()
        if not ("mah" in st_str or st_str == ""):
            continue
        code = (p.get("sttncode") or p.get("stn_code") or p.get("code") or "").strip()
        if not code:
            continue
        cat = (p.get("category") or "").strip().upper()
        typ = (p.get("sttntype") or "").strip().upper()
        if "HALT" in typ or cat.startswith("HG") or cat.startswith("SG3") or cat.startswith("SG-3") or cat == "SG 3":
            continue
        mh_st[code] = {
            "code": code,
            "name": (p.get("sttnname") or p.get("label") or code).strip().title(),
            "region": (p.get("district") or p.get("division") or "Maharashtra").strip().title(),
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "railway": (p.get("railway") or "").strip(),
            "category": cat,
            "sttntype": typ,
            "source": "BharAtlas (CRIS/GatiShakti/Wikidata)",
            "tier": "Sourced",
        }

    # Snap stations to main IRGIS track component (<= 10 km covers small GIS gaps like Solapur 6.3 km)
    main_list = sorted(main_set)
    mtree = cKDTree(np.array([nodes[n] for n in main_list]))
    kept_stations = []
    anchor_nodes = set()
    for s in sorted(mh_st.values(), key=lambda x: x["code"]):
        _, idx_m = mtree.query([s["lon"], s["lat"]])
        gnode = main_list[idx_m]
        dkm = hav_km(s["lon"], s["lat"], nodes[gnode][0], nodes[gnode][1])
        if dkm <= 10.0:
            s["node_id"] = gnode
            kept_stations.append(s)
            anchor_nodes.add(gnode)

    # Also add Konkan Railway Ratnagiri (KR missing from IRGIS) linked to Panvel (PNVL)
    pnvl = next((s for s in kept_stations if s["code"] == "PNVL"), None)
    if pnvl and not any(s["code"] == "RN" for s in kept_stations):
        rn_nid = max(nodes.keys()) + 1
        nodes[rn_nid] = (73.35806, 17.00333)
        d_rn = hav_km(nodes[pnvl["node_id"]][0], nodes[pnvl["node_id"]][1], nodes[rn_nid][0], nodes[rn_nid][1]) * 1.15
        adj[pnvl["node_id"]][rn_nid] = adj[rn_nid][pnvl["node_id"]] = d_rn
        anchor_nodes.add(rn_nid)
        kept_stations.append({
            "code": "RN", "name": "Ratnagiri", "region": "Ratnagiri", "lat": 17.00333, "lon": 73.35806,
            "railway": "KR", "category": "", "sttntype": "JUNCTION",
            "source": "Wikipedia (KR corridor)", "tier": "Sourced", "node_id": rn_nid,
        })

    # Contract degree-2 vertices that are NOT station anchors
    keep_graph = main_set | {s["node_id"] for s in kept_stations}
    deg = {n: len(adj[n]) for n in keep_graph}
    essential = {n for n in keep_graph if deg[n] != 2 or n in anchor_nodes}

    visited_edges = set()
    new_edges = []
    for u in sorted(essential):
        for v_start in list(adj[u].keys()):
            path = [u, v_start]
            prev, cur = u, v_start
            dist = adj[u][v_start]
            while cur not in essential:
                nbs = [nb for nb in adj[cur] if nb != prev]
                if not nbs:
                    break
                nxt = nbs[0]
                dist += adj[cur][nxt]
                path.append(nxt)
                prev, cur = cur, nxt
            v_end = path[-1]
            if v_end == u:
                continue
            ekey = (min(u, v_end), max(u, v_end), len(path))
            if ekey in visited_edges:
                continue
            visited_edges.add(ekey)
            coords = dp_simplify([[round(nodes[n][1], 4), round(nodes[n][0], 4)] for n in path], 0.0025)
            new_edges.append((u, v_end, round(dist, 3), coords))

    # Re-index essential nodes tightly 0..M-1
    used_nodes = sorted({u for u, v, _, _ in new_edges} | {v for u, v, _, _ in new_edges} | {s["node_id"] for s in kept_stations})
    id_map = {old: i for i, old in enumerate(used_nodes)}
    for s in kept_stations:
        s["node_id"] = id_map[s["node_id"]]

    pd.DataFrame(kept_stations).to_csv(DATA / "maharashtra_rail_terminals.csv", index=False)
    net_obj = {
        "source": "BharAtlas IR_Tracks (IRGIS) & IR_Stations_Merged (CRIS/GatiShakti/Wikidata) + Wikipedia (KR Ratnagiri)",
        "nodes": [[round(nodes[old][1], 4), round(nodes[old][0], 4)] for old in used_nodes],
        "edges": [[id_map[u], id_map[v], d, c] for u, v, d, c in new_edges],
    }
    (DATA / "maharashtra_rail_network.json").write_text(json.dumps(net_obj, separators=(",", ":")))
    print(
        f"Saved {len(kept_stations)} stations -> data/maharashtra_rail_terminals.csv\n"
        f"Saved {len(used_nodes)} graph nodes, {len(new_edges)} contracted edges -> data/maharashtra_rail_network.json "
        f"({(DATA / 'maharashtra_rail_network.json').stat().st_size:,} bytes)"
    )


if __name__ == "__main__":
    main()
