"""NSGA-II over the exchange network (pymoo) with LP-seeded initialisation and fast array decoder.

Encoding (every candidate is feasible by construction, with explicit floating-point feasibility guard):
For each (lane, source) row i the chromosome holds four genes in [0, 1]:
    u_i    fraction of the source's supply to place
    p_i    priority key; sources with higher p claim receiver capacity first
    rho_i  reach; maximum haul radius = 50 km + (R_max - 50 km) * rho_i^2
    m_i    arc ordering preference (< 0.5: shortest km first; >= 0.5: lowest transport cost first)

Initialisation combines:
  1. Inverse-encoded exact LP solutions (payoff corners, economic-only, weighted-sum, LP
     compromise, and diverse LP Pareto front samples) plus greedy baselines.
  2. Lane-selective boundary chromosomes (e.g., turning off cost-only molasses or low-margin lanes).
  3. Diverse stratified random sampling across supply/reach regimes (deterministic per seed).
"""
from __future__ import annotations
import numpy as np
from pymoo.core.problem import Problem
from pymoo.core.sampling import Sampling
from pymoo.algorithms.moo.nsga2 import NSGA2
from pymoo.operators.crossover.sbx import SBX
from pymoo.operators.mutation.pm import PM
from pymoo.optimize import minimize
from .model import Network, check_feasible, objectives, to_min
from . import solvers as S

G = 4  # genes per source row: (u, priority, rho, mode_order)


class _Decoder:
    def __init__(self, net: Network):
        self.net = net
        self.rows = net.src_rows
        self.n_rows = len(self.rows)
        self.supply = net.b_src.astype(float)
        self.rec_cap = net.b_rec.astype(float)
        self.n_arcs = len(net.arc_km)
        self.km = net.arc_km.astype(float)
        self.rmax = float(self.km.max()) if self.n_arcs else 50.0
        rec_map = {k: idx for idx, k in enumerate(net.rec_rows)}
        src_map = {k: idx for idx, k in enumerate(net.src_rows)}
        self.arc_r_idx = np.array([rec_map[(li, r)] for li, r in zip(net.arc_lane, net.arc_r)], dtype=np.int32)
        self.arc_s_idx = np.array([src_map[(li, s)] for li, s in zip(net.arc_lane, net.arc_s)], dtype=np.int32)

        self.arcs_km = []
        self.arcs_cost = []
        for (li, s) in self.rows:
            idx = np.nonzero((net.arc_lane == li) & (net.arc_s == s))[0]
            self.arcs_km.append(idx[np.argsort(net.arc_km[idx], kind="stable")])
            # cost order breaks rail-cliff ties (>500 km rail can be cheaper than ~450 km road)
            self.arcs_cost.append(idx[np.lexsort((net.arc_km[idx], net.arc_transport_cost[idx]))])
        self.n_var = self.n_rows * G

    def decode(self, z: np.ndarray) -> np.ndarray:
        x = np.zeros(self.n_arcs, dtype=float)
        left = self.rec_cap.copy()
        zz = np.clip(z, 0.0, 1.0).reshape(self.n_rows, G)
        km = self.km
        r_idx = self.arc_r_idx
        span = max(self.rmax - 50.0, 0.0)

        for i in np.argsort(-zz[:, 1], kind="stable"):
            amt = float(zz[i, 0] * self.supply[i])
            if amt <= 1e-9:
                continue
            radius = 50.0 + span * float(zz[i, 2]) ** 2
            use_cost = zz[i, 3] >= 0.5
            arc_list = self.arcs_cost[i] if use_cost else self.arcs_km[i]
            for a in arc_list:
                if km[a] > radius:
                    if not use_cost:
                        break
                    continue
                if amt <= 1e-9:
                    break
                ri = r_idx[a]
                avail = left[ri]
                if avail > 1e-9:
                    q = amt if amt <= avail else avail
                    x[a] += q
                    left[ri] = avail - q
                    amt -= q
        return x

    def repair_feasible(self, x: np.ndarray) -> np.ndarray:
        """Floating-point feasibility guard ensuring x >= 0 and zero supply/capacity violations."""
        x = np.maximum(x, 0.0)
        if not len(x):
            return x
        s_tot = self.net.A_src @ x
        if np.any(s_tot > self.net.b_src * (1.0 + 1e-12)):
            scale_s = np.where(s_tot > 0, np.minimum(1.0, self.net.b_src / np.maximum(s_tot, 1e-12)), 1.0)
            x = x * scale_s[self.arc_s_idx]
        r_tot = self.net.A_rec @ x
        if np.any(r_tot > self.net.b_rec * (1.0 + 1e-12)):
            scale_r = np.where(r_tot > 0, np.minimum(1.0, self.net.b_rec / np.maximum(r_tot, 1e-12)), 1.0)
            x = x * scale_r[self.arc_r_idx]
        return x


def _encode_flow(dec: _Decoder, x: np.ndarray, priority_mode: str = "dist_desc", mode_gene: float = 0.25) -> np.ndarray:
    """Inverse-map a feasible flow vector x into a chromosome z for warm-start seeding."""
    z = np.zeros((dec.n_rows, G), dtype=float)
    span = max(dec.rmax - 50.0, 1.0)
    dmax_arr = np.zeros(dec.n_rows, dtype=float)

    for i in range(dec.n_rows):
        arcs = dec.arcs_km[i]
        shipped = x[arcs]
        q = float(shipped.sum())
        sup = float(dec.supply[i])
        z[i, 0] = np.clip(q / sup, 0.0, 1.0) if sup > 0 else 0.0
        used = arcs[shipped > 1e-6]
        if len(used):
            dmax = float(dec.km[used].max())
            dmax_arr[i] = dmax
            z[i, 2] = np.sqrt(np.clip((dmax - 50.0) / span, 0.0, 1.0))
        else:
            dmax_arr[i] = 0.0
            z[i, 2] = 0.0
        z[i, 3] = mode_gene

    if priority_mode == "dist_asc":
        order = np.argsort(dmax_arr, kind="stable")
    elif priority_mode == "supply_desc":
        order = np.argsort(-dec.supply, kind="stable")
    else:
        order = np.argsort(-dmax_arr, kind="stable")
    ranks = np.empty(dec.n_rows, dtype=float)
    ranks[order] = np.linspace(0.95, 0.05, dec.n_rows) if dec.n_rows > 1 else [0.5]
    z[:, 1] = ranks
    return z.reshape(-1)


def _build_warm_seeds(dec: _Decoder, ideal: np.ndarray, nadir: np.ndarray,
                      extra_flows: list[np.ndarray] | None = None) -> list[np.ndarray]:
    """Generate deterministic LP-informed and lane-boundary chromosomes."""
    net = dec.net
    seeds = []

    _, _, payoff_xs = S.payoff(net)
    w_def = S.DEFAULT_WEIGHTS / S.DEFAULT_WEIGHTS.sum()
    base_flows = payoff_xs + [
        S.economic_only(net),
        S.weighted_sum(net, w_def, ideal, nadir),
        S.nearest_feasible(net),
        S.rule_based(net),
    ]
    if extra_flows is not None and len(extra_flows):
        lp_front = extra_flows
    else:
        lp_front = S.pareto_front_lp(net, ideal, nadir, step=0.2)

    # Also explicitly include the LP compromise solution from lp_front
    lp_norms = np.array([np.linalg.norm(S.normalise(to_min(objectives(net, xf)), ideal, nadir)) for xf in lp_front])
    lp_comp = lp_front[int(np.argmin(lp_norms))]

    for xf in [lp_comp] + base_flows + lp_front:
        seeds.append(_encode_flow(dec, xf, "dist_desc", 0.25))
        seeds.append(_encode_flow(dec, xf, "dist_asc", 0.75))

    lane_ids = [l.lane_id for l in net.lanes]
    mol_li = lane_ids.index("MOL_DIST") if "MOL_DIST" in lane_ids else -1
    row_lanes = np.array([r[0] for r in dec.rows])
    masks = [
        np.ones(dec.n_rows, dtype=float),
        np.where(row_lanes != mol_li, 1.0, 0.0),
        np.where(row_lanes == mol_li, 0.0, 0.5),
    ]
    for li_idx in range(len(net.lanes)):
        masks.append(np.where(row_lanes == li_idx, 1.0, 0.0))
    for mask in masks:
        for rho in (0.0, 0.15, 0.35, 0.65, 1.0):
            z = np.zeros((dec.n_rows, G), dtype=float)
            z[:, 0] = mask
            z[:, 1] = np.linspace(0.9, 0.1, dec.n_rows) if dec.n_rows > 1 else 0.5
            z[:, 2] = rho
            z[:, 3] = 0.25 if rho < 0.5 else 0.75
            seeds.append(z.reshape(-1))

    uniq, seen = [], set()
    for z in seeds:
        k = tuple(np.round(z, 3))
        if k not in seen:
            seen.add(k)
            uniq.append(z)
    return uniq


class _Sampling(Sampling):
    """Hybrid LP-seeded + stratified multi-regime sampling (deterministic per seed)."""
    def __init__(self, dec: _Decoder, warm_seeds: list[np.ndarray], seed: int = 1):
        super().__init__()
        self.dec = dec
        self.warm_seeds = warm_seeds
        self.seed = seed

    def _do(self, problem, n_samples, **kwargs):
        rng = np.random.default_rng(self.seed)
        n_rows = self.dec.n_rows
        X = np.empty((n_samples, n_rows * G), dtype=float)

        max_warm = max(1, int(0.45 * n_samples))
        if len(self.warm_seeds) <= max_warm:
            chosen = self.warm_seeds
        else:
            idx = np.linspace(0, len(self.warm_seeds) - 1, max_warm, dtype=int)
            chosen = [self.warm_seeds[i] for i in idx]
        n_warm = len(chosen)
        for j, z in enumerate(chosen):
            X[j] = z

        rem = n_samples - n_warm
        if rem > 0:
            R = rng.random((rem, n_rows, G))
            for k in range(rem):
                regime = k % 4
                if regime == 0:
                    mix = rng.random()
                    R[k, :, 0] = np.clip(R[k, :, 0] * (1 - mix) + mix * (1 - 0.15 * rng.random(n_rows)), 0, 1)
                elif regime == 1:
                    R[k, :, 2] = R[k, :, 2] ** 2 * 0.4
                elif regime == 2:
                    drop = rng.random(n_rows) < 0.35
                    R[k, drop, 0] *= 0.1
            X[n_warm:] = R.reshape(rem, -1)
        return X


class _Prob(Problem):
    def __init__(self, dec: _Decoder, ideal, nadir):
        super().__init__(n_var=dec.n_var, n_obj=4, xl=0.0, xu=1.0)
        self.dec, self.ideal, self.nadir = dec, ideal, nadir

    def _evaluate(self, X, out, *a, **k):
        F = np.empty((len(X), 4), dtype=float)
        span = self.nadir - self.ideal
        for j, z in enumerate(X):
            F[j] = (to_min(objectives(self.dec.net, self.dec.decode(z))) - self.ideal) / span
        out["F"] = F


def _nondominated_indices(F: np.ndarray) -> np.ndarray:
    """Return boolean mask of non-dominated points (for minimisation)."""
    n = len(F)
    keep = np.ones(n, dtype=bool)
    for i in range(n):
        if not keep[i]:
            continue
        dom = np.all(F <= F[i] + 1e-12, axis=1) & np.any(F < F[i] - 1e-12, axis=1)
        if np.any(dom):
            keep[i] = False
    return keep


def run_nsga2(net: Network, ideal, nadir, pop: int = 160, gens: int = 250, seed: int = 1,
              extra_flows: list[np.ndarray] | None = None):
    """Returns (list of flow vectors, normalised objective matrix). Deterministic for a given seed."""
    dec = _Decoder(net)
    warm = _build_warm_seeds(dec, ideal, nadir, extra_flows=extra_flows)
    prob = _Prob(dec, ideal, nadir)
    algo = NSGA2(
        pop_size=pop,
        sampling=_Sampling(dec, warm, seed=seed),
        crossover=SBX(prob=0.9, eta=15),
        mutation=PM(eta=20),
        eliminate_duplicates=True,
    )
    res = minimize(prob, algo, ("n_gen", gens), seed=seed, verbose=False)
    X = np.atleast_2d(res.X)
    F = np.atleast_2d(res.F)
    mask = _nondominated_indices(F)
    X, F = X[mask], F[mask]
    flows = [dec.repair_feasible(dec.decode(z)) for z in X]
    assert all(check_feasible(net, xf)["ok"] for xf in flows), "NSGA-II produced an infeasible flow"
    return flows, F
