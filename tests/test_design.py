"""Circuit sizing, the fast solver, filtering, Pareto fronts and refinement. No simulation needed."""
import numpy as np
import pytest

from mizan import explore
from mizan.topologies import TOPOLOGIES
from mizan.verify import Design


@pytest.mark.parametrize("tid", TOPOLOGIES)
def test_sizing_gives_whole_fingers_and_balanced_currents(sweeps, tid):
    r = sweeps[tid]
    good = np.nonzero(r.ok & (r["satm"] > 0.03))[0]
    assert len(good) > 20
    for i in good[:10]:
        d = {m["name"]: m for m in Design(r, i).table()}
        assert all(m["nf"] == int(m["nf"]) >= 1 for m in d.values())
        assert d["M1"]["nf"] == d["M2"]["nf"] and d["M3"]["nf"] == d["M4"]["nf"]
        assert d["M1"]["id"] + d["M2"]["id"] == pytest.approx(d["M5"]["id"], rel=1e-4)    # Kirchhoff at the tail


@pytest.mark.parametrize("tid", ["ota5t_n", "ota5t_p"])
def test_solver_agrees_with_the_textbook_gain(sweeps, tid):
    """gm1 / (gds2 + gds4), times gm6 / (gds6 + gds7) for the Miller OTA, at the solved operating point."""
    r = sweeps[tid]
    for i in np.nonzero(r.ok & (r["satm"] > 0.05))[0][:20]:
        d = {m["name"]: m for m in Design(r, i).table()}
        av = d["M1"]["gm"] / (d["M2"]["gds"] + d["M4"]["gds"])
        if tid.startswith("miller"):
            av *= d["M6"]["gm"] / (d["M6"]["gds"] + d["M7"]["gds"])
        assert r["gain_db"][i] == pytest.approx(20 * np.log10(av), abs=1.0)


def test_pareto_front_against_brute_force():
    x, y = np.random.default_rng(0).random((2, 300))
    mask = x > 0.1
    front = set(explore.pareto(x, y, "min", "max", mask))
    brute = {i for i in np.nonzero(mask)[0]
             if not np.any(mask & (x <= x[i]) & (y >= y[i]) & ((x < x[i]) | (y > y[i])))}
    assert front == brute


def test_filter_pick_and_refine(db, sweeps):
    r = sweeps["ota5t_n"]
    specs = [("gain_db", ">=", 35), ("pm", ">=", 60)]
    ok, alone = explore.passes(r, specs)
    assert np.all(r["gain_db"][ok] >= 35) and np.all(r["pm"][ok] >= 60)
    assert ok.sum() <= min(alone)
    i = explore.pick(r, specs, "power")
    assert ok[i] and r["power"][i] == r["power"][ok].min()
    lim = {k.key: (k.lo, k.hi) for k in r.topo.knobs}
    near = explore.sweep(r.topo, db, r.env, explore.refine(r, db, specs, lim, 1000))
    assert explore.passes(near, specs)[0].mean() > ok.mean()          # refinement finds more good designs
    assert explore.passes(r, [("gain_db", ">=", 500)])[0].sum() == 0
    assert explore.pick(r, [("gain_db", ">=", 500)], "margin") is None
