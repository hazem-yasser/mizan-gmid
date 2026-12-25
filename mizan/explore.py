"""Stage 3: the design database. Sample design choices, evaluate them all, filter and rank."""
from itertools import product

import numpy as np
from scipy.stats import qmc

from .topologies.base import Result, evaluate

# key: label, unit, display scale, which way is better, suggested spec value (display units)
METRICS = {
    "gain_db": ("DC gain", "dB", 1, "max", 40), "ugf": ("GBW (unity-gain frequency)", "MHz", 1e6, "max", 5),
    "pm": ("Phase margin", "deg", 1, "max", 60), "power": ("Power", "uW", 1e-6, "min", 100),
    "idd": ("Supply current", "uA", 1e-6, "min", 50), "area": ("Active area", "um2", 1, "min", 500),
    "vn1k": ("Input noise at 1 kHz", "nV/rtHz", 1e-9, "min", 500),
    "vn100k": ("Input noise at 100 kHz", "nV/rtHz", 1e-9, "min", 100),
    "vnrms": ("Buffer output noise", "uVrms", 1e-6, "min", 200),
    "sr": ("Slew rate", "V/us", 1e6, "max", 5), "cmrr_db": ("CMRR at DC", "dB", 1, "max", 60),
    "psrr_db": ("PSRR at DC", "dB", 1, "max", 50), "cm_lo": ("Input range, low", "V", 1, "min", 0.2),
    "cm_hi": ("Input range, high", "V", 1, "max", 1.1), "swing": ("Output swing", "V", 1, "max", 1.0),
    "out_lo": ("Output range, low", "V", 1, "min", 0.2), "out_hi": ("Output range, high", "V", 1, "max", 1.5),
    "fom": ("GBW x CL / current", "MHz pF/uA", 1.0, "max", 1), "satm": ("Smallest VDS - VDSAT", "mV", 1e-3, "max", 50),
    "vos_abs": ("Systematic offset", "mV", 1e-3, "min", 5),
}


def sample(topo, db, env, ranges, n, mode="random", seed=1):
    """Knob arrays in SI units. `ranges` maps knob key -> (lo, hi) in display units.

    random: n quasi-random points that cover the space evenly. grid: every combination of a
    few values per knob. Lengths always come from the characterised list.
    """
    axes = {}
    for k in topo.knobs:
        lo, hi = ranges.get(k.key, (k.lo, k.hi))
        if not 0 < lo <= hi:
            raise ValueError(f"{k.label}: the range must be positive, with low <= high")
        if k.unit == "um":
            v = np.array([x for x in db.lengths(topo.flavor(env, k.group)) if lo - 1e-9 <= x <= hi + 1e-9])
            if not len(v):
                raise ValueError(f"{k.label}: no characterised length between {lo} and {hi} um. "
                                 f"Available: {db.lengths(topo.flavor(env, k.group))}")
        else:
            v = (lo, hi)
        axes[k.key] = (k, v)
    if mode == "grid":
        vals = []
        for k, v in axes.values():
            if k.unit == "um":
                vals.append(v[np.unique(np.linspace(0, len(v) - 1, min(k.n, len(v))).round().astype(int))])
            else:
                vals.append(np.unique((np.geomspace if k.log else np.linspace)(v[0], v[1], k.n)))
        total = int(np.prod([len(v) for v in vals]))
        if total > 400_000:
            raise ValueError(f"This grid has {total:,} designs. Fix some knobs or use random sampling.")
        cols = np.array(list(product(*vals))).T
        return {key: c * k.scale for (key, (k, _)), c in zip(axes.items(), cols)}
    u = qmc.Halton(len(axes), seed=seed).random(int(n))
    out = {}
    for j, (key, (k, v)) in enumerate(axes.items()):
        if k.unit == "um":
            x = v[np.minimum((u[:, j] * len(v)).astype(int), len(v) - 1)]
        elif k.log:
            x = v[0] * (v[1] / v[0]) ** u[:, j]
        else:
            x = v[0] + (v[1] - v[0]) * u[:, j]
        out[key] = x * k.scale
    return out


def concat(parts):
    r = Result({k: np.concatenate([p[k] for p in parts]) for k in parts[0]})
    for a in ("ok", "op", "V", "nf", "wf", "L"):
        setattr(r, a, np.concatenate([getattr(p, a) for p in parts]))
    for a in ("value", "knobs", "hand"):
        setattr(r, a, {k: np.concatenate([np.broadcast_to(getattr(p, a)[k], len(p.ok)) for p in parts])
                       for k in getattr(parts[0], a)})
    r.topo, r.env = parts[0].topo, parts[0].env
    return r


def sweep(topo, db, env, knobs, progress=lambda done, total: None, chunk=1000):
    """Evaluate all designs in chunks, so that progress can be shown."""
    n = len(next(iter(knobs.values())))
    parts = []
    for a in range(0, n, chunk):
        parts.append(evaluate(topo, db, env, {k: v[a:a + chunk] for k, v in knobs.items()}))
        progress(min(a + chunk, n), n)
    r = concat(parts)
    r["vos_abs"] = np.abs(r["vos"])
    return r


def passes(r, specs):
    """Which designs meet every spec, and how many meet each one alone.

    specs: list of (metric key, ">=" or "<=", value in display units).
    """
    ok = r.ok.copy()
    alone = []
    for key, op, val in specs:
        v = r[key] / METRICS[key][2]
        with np.errstate(invalid="ignore"):
            m = r.ok & ((v >= val) if op == ">=" else (v <= val))
        alone.append(int(m.sum()))
        ok &= m
    return ok, alone


def pareto(x, y, xbest, ybest, mask):
    """Indices on the 2-D Pareto front: no other design is better on one axis without being worse on the other."""
    idx = np.nonzero(mask & np.isfinite(x) & np.isfinite(y))[0]
    if not len(idx):
        return idx
    sx, sy = (-1 if b == "max" else 1 for b in (xbest, ybest))
    order = idx[np.lexsort((sy * y[idx], sx * x[idx]))]
    ys = sy * y[order]
    best = np.minimum.accumulate(ys)
    keep = np.r_[True, ys[1:] < best[:-1]]
    return order[keep]


def violation(r, specs):
    """Total spec miss of every design, each spec scaled by its own spread. 0 means all specs met."""
    t = np.zeros(len(r.ok))
    for key, op, val in specs:
        v = r[key] / METRICS[key][2]
        good = v[r.ok & np.isfinite(v)]
        spread = np.subtract(*np.percentile(good, [75, 25])) or 1.0 if len(good) else 1.0
        miss = (val - v if op == ">=" else v - val) / spread
        t += np.where(np.isfinite(miss), np.maximum(miss, 0), 10)
    return np.where(r.ok, t, np.inf)


def pick(r, specs, goal):
    """Best passing design. goal: a metric key, or "margin" for the largest worst-case spec margin."""
    ok, _ = passes(r, specs)
    if not ok.any():
        return None
    if goal != "margin":
        s = -r[goal] if METRICS[goal][3] == "max" else r[goal]
    else:
        s = np.full(len(ok), -np.inf)
        for key, op, val in specs:
            v = r[key] / METRICS[key][2]
            spread = np.subtract(*np.percentile(v[r.ok & np.isfinite(v)], [75, 25])) or 1.0
            s = np.maximum(s, -(v - val if op == ">=" else val - v) / spread)
    return int(np.argmin(np.where(ok & np.isfinite(s), s, np.inf)))


def refine(r, db, specs, ranges, n, goal=None, seed=2):
    """New knob values close to the best designs so far (a simple evolutionary step)."""
    rng = np.random.default_rng(seed)
    v = violation(r, specs)
    order = np.argsort(v, kind="stable")
    if goal and goal != "margin":            # among passing designs, prefer the better ones
        s = r[goal] * (-1 if METRICS[goal][3] == "max" else 1)
        order = np.lexsort((np.where(np.isfinite(s), s, np.inf), v))
    parents = order[:max(20, min(300, int((v == 0).sum()) // 4))]
    parents = parents[np.isfinite(v[parents])]
    if not len(parents):
        raise ValueError("No valid design to refine. Widen the ranges first.")
    p = rng.choice(parents, n)
    out = {}
    for k in r.topo.knobs:
        lo, hi = ranges.get(k.key, (k.lo, k.hi))
        x = r.knobs[k.key][p] / k.scale
        if k.unit == "um":
            L = np.array([a for a in db.lengths(r.topo.flavor(r.env, k.group)) if lo - 1e-9 <= a <= hi + 1e-9])
            j = np.argmin(np.abs(x[:, None] - L), 1) + rng.choice([-1, 0, 0, 1], n)
            x = L[np.clip(j, 0, len(L) - 1)]
        elif k.log:
            x = np.clip(x * np.exp(rng.normal(0, 0.12, n) * np.log(max(hi / lo, 1.0001))), lo, hi)
        else:
            x = np.clip(x + rng.normal(0, 0.12, n) * (hi - lo), lo, hi)
        out[k.key] = x * k.scale
    return out
