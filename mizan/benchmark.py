"""Measure prediction accuracy on random designs, not hand-picked ones.

    python -m mizan.benchmark [designs per circuit]

Designs are drawn from each circuit's default ranges. The only condition is that every
transistor is at least 30 mV into saturation. Results go to data/benchmark.md and .json.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import explore
from .db import get_db
from .ngspice import MAX_JOBS, SpiceError
from .pdk import DATA
from .server import default_env
from .topologies import TOPOLOGIES
from .topologies.base import Env
from .verify import METRICS, Design, compare, simulate

KEYS = [m[0] for m in METRICS if m[0] != "power"]


def run(n=16, ids=None, seed=11):
    db, out = get_db(), {}
    for tid in ids or TOPOLOGIES:
        topo = TOPOLOGIES[tid]
        env = Env(**default_env(topo))
        r = explore.sweep(topo, db, env, explore.sample(topo, db, env, {}, 4000, seed=seed))
        pick = np.random.default_rng(seed).permutation(np.nonzero(r.ok & (r["satm"] > 0.03))[0])[:n]

        def one(i):
            d = Design(r, i)
            try:
                return {x["key"]: (x["err"], x["hand_err"]) for x in compare(d, simulate(d))}
            except SpiceError as e:
                return str(e)
        with ThreadPoolExecutor(MAX_JOBS) as ex:
            res = list(ex.map(one, pick))
        out[tid] = dict(rows=[x for x in res if isinstance(x, dict)], failed=[x for x in res if isinstance(x, str)])
        print(tid, "designs", len(out[tid]["rows"]), "failed", len(out[tid]["failed"]), flush=True)
    return out


def summary(out):
    units = {k: (label, "%" if how == "%" else unit) for k, label, unit, _, how in METRICS}
    rows = [x for v in out.values() for x in v["rows"]]
    t = [f"Error of the prediction against ngspice, {len(rows)} random designs over {len(out)} circuits. "
         "Typical = median of the absolute error; 90% = nine designs in ten are better than this.", "",
         "| Quantity | Error in | Typical | 90% | Worst | Hand formula, typical | Not measured |", "|---|---|---|---|---|---|---|"]
    for k in KEYS:
        e = np.array([x[k][0] for x in rows], float)
        h = np.array([np.nan if x[k][1] is None else x[k][1] for x in rows], float)
        g = np.abs(e[np.isfinite(e)])
        if not len(g):
            continue
        hand = f"{np.nanmedian(np.abs(h)):.3g}" if np.isfinite(h).any() else "-"
        t.append(f"| {units[k][0]} | {units[k][1]} | {np.median(g):.2g} | {np.percentile(g, 90):.2g} | {g.max():.2g} "
                 f"| {hand} | {int((~np.isfinite(e)).sum())} |")
    fails = sum(len(v["failed"]) for v in out.values())
    t += ["", f"ngspice did not finish for {fails} further designs."]
    return "\n".join(t) + "\n"


if __name__ == "__main__":
    o = run(int(sys.argv[1]) if len(sys.argv) > 1 else 16)
    (DATA / "benchmark.json").write_text(json.dumps(o))
    (DATA / "benchmark.md").write_text(summary(o))
    print(summary(o))
