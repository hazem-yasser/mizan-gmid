"""Checks against ngspice. Results are cached in data/runs, so only the first run is slow.

Skip these with:  pytest -m "not spice"      Skip only the 80 s one:  pytest -m "not full"
"""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from mizan import export, ngspice, widthcheck
from mizan.pdk import DEVICES, geometry, header, pdk_dir
from mizan.topologies import TOPOLOGIES
from mizan.verify import Design, compare, simulate

pytestmark = pytest.mark.spice


def currents(head, name):
    t = [name, head]
    for k, d in DEVICES.items():
        s = d["pol"]
        t += [f"vg{k} g{k} 0 {s*1.0}", f"vd{k} d{k} 0 {s*0.9}", f"x{k} d{k} g{k} 0 0 {d['model']} {geometry(2, 3, 0.5)}"]
    t += [".control", "set filetype=binary", "op", "write op.raw " + " ".join(f"i(vd{k})" for k in DEVICES), "quit", ".endc", ".end"]
    p = ngspice.read_raw(ngspice.run("\n".join(t) + "\n", name, ["op.raw"]) / "op.raw")[0]
    return np.array([abs(p[f"i(vd{k})"][0]) for k in DEVICES])


@pytest.mark.full
def test_small_deck_equals_full_library():
    """header() loads a few model files. The official library must give the same currents."""
    small = currents(header(DEVICES), "small")
    full = currents(f'.lib "{pdk_dir()}/libs.tech/ngspice/sky130.lib.spice" tt\n.temp 27\n', "full")
    assert np.all(small > 1e-7)
    np.testing.assert_allclose(small, full, rtol=1e-5)


@pytest.mark.parametrize("dev", DEVICES)
def test_fingers_scale_exactly(dev):
    m = widthcheck.measure(dev)
    for i in range(len(widthcheck.FINGERS)):
        for n in widthcheck.NFS:
            for q in ("id", "gm", "gds", "cgg"):
                assert m[f"f{i}_{n}"][q] == pytest.approx(n * m[f"f{i}_1"][q], rel=1e-4)


@pytest.mark.parametrize("dev", DEVICES)
def test_table_against_a_bias_that_was_not_characterised(db, dev):
    """Between grid points in VGS, VDS and VSB at once."""
    d = DEVICES[dev]
    s, model, bias = d["pol"], d["model"], (1.013 if dev == "pfet" else 0.713, 0.77, 0.13)
    t = ["point", header([dev]), f"vg g 0 {s*bias[0]}", f"vd d 0 {s*bias[1]}", f"vb b 0 {-s*bias[2]}",
         f"x1 d g 0 b {model} {geometry(2, 1, 0.5)}", ".control", "set filetype=binary",
         "save " + " ".join(f"@m.x1.m{model}[{q}]" for q in ("id", "gm", "gds")), "op", "write op.raw", "quit", ".endc", ".end"]
    p = ngspice.read_raw(ngspice.run("\n".join(t) + "\n", "point", ["op.raw"]) / "op.raw")[0]
    sim = [abs(p[f"@m.x1.m{model}[{q}]"][0]) for q in ("id", "gm", "gds")]
    r = db.size(dev, bias[1], bias[2], L=0.5, vgs=bias[0], W=2.0)
    assert [r["ID"], r["gm"]] == pytest.approx(sim[:2], rel=0.01)
    assert r["gds"] == pytest.approx(sim[2], rel=0.05)


LIMITS = dict(gain_db=0.5, ugf=2, pm=1, idd=0.5, vn100k=2)     # dB, %, degrees, %, %


@pytest.mark.parametrize("tid", TOPOLOGIES)
def test_prediction_against_simulation(sweeps, tid):
    """Six designs spread over the sweep, not picked for their result."""
    r = sweeps[tid]
    good = np.nonzero(r.ok & (r["satm"] > 0.05))[0]
    picks = good[np.linspace(0, len(good) - 1, 6).astype(int)]
    with ThreadPoolExecutor(ngspice.MAX_JOBS) as ex:
        results = list(ex.map(lambda i: compare(Design(r, i), simulate(Design(r, i))), picks))
    for i, rows in zip(picks, results):
        rows = {x["key"]: x for x in rows}
        assert set(LIMITS) <= set(rows)
        for k, limit in LIMITS.items():
            assert abs(rows[k]["err"]) < limit, (i, rows[k])


def test_saved_design_runs_again_from_its_files(sweeps, tmp_path):
    """Save a design, then simulate the saved files alone and compare the gain."""
    r = sweeps["ota5t_n"]
    d = Design(r, np.nonzero(r.ok & (r["satm"] > 0.05))[0][0])
    sim = simulate(d)
    specs = [("gain_db", ">=", 1), ("pm", ">=", 179)]
    f = export.save(d, "../my design!", sim, specs, root=tmp_path)
    assert f.parent == tmp_path                                       # a name cannot leave the folder
    assert {p.name for p in f.iterdir()} == {"ota.spice", "testbench.sp", "report.md", "design.json"}

    out = ngspice.run((f / "testbench.sp").read_text(), "saved", ["op.raw", "ac.raw"])
    ac = ngspice.read_raw(out / "ac.raw")[0]
    gain = 20 * np.log10(abs(ac["v(oa)"][0]))
    assert gain == pytest.approx(d.pred["gain_db"], abs=0.5)

    j = json.loads((f / "design.json").read_text())
    assert j["topology"] == "ota5t_n" and j["simulated"]["gain_db"] == pytest.approx(sim["gain_db"])
    text = (f / "report.md").read_text()
    row = lambda name: next(x for x in text.splitlines() if x.startswith(f"| {name} | >="))
    assert row("DC gain").endswith("| yes |") and row("Phase margin").endswith("| **no** |")

    # the bare netlist must load in someone else's deck too
    m1 = next(x for x in d.table() if x["name"] == "M1")
    deck = "\n".join(["user", header({x["dev"] for x in d.table()}), (f / "ota.spice").read_text(), "vdd vdd 0 1.8",
                      f"vp p 0 {d.env.vcm}", "x1 p o o vdd 0 ib ota", f"ib vdd ib {d.env.iref}",
                      ".control", "set filetype=binary", "op", "write op.raw v(o) i(vdd)", "quit", ".endc", ".end"]) + "\n"
    p = ngspice.read_raw(ngspice.run(deck, "user", ["op.raw"]) / "op.raw")[0]
    assert p["v(o)"][0] == pytest.approx(d.env.vcm, abs=0.1)          # buffer: output follows input
    assert abs(p["i(vdd)"][0]) == pytest.approx(2 * m1["id"] + d.env.iref, rel=0.1)


def test_failed_simulation_is_not_silent():
    with pytest.raises(ngspice.SpiceError):
        ngspice.run("bad\nr1 a 0 1k\n.control\nop\nquit\n.endc\n.end\n", "bad", ["missing.raw"])


def test_job_limit_holds():
    running, most, lock = [0], [0], threading.Lock()

    def job():
        with ngspice.job_slot():
            with lock:
                running[0] += 1
                most[0] = max(most[0], running[0])
            time.sleep(0.1)
            with lock:
                running[0] -= 1
    ts = [threading.Thread(target=job) for _ in range(3 * ngspice.MAX_JOBS)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert 1 <= most[0] <= ngspice.MAX_JOBS      # fewer if another program is simulating too


def test_corner_names_mean_what_the_app_says():
    """sf = NMOS fast, PMOS slow and fs = the opposite. A slow device needs more gate voltage."""
    def vgs(corner):
        t = ["corner", header(["nfet", "pfet"], corner), f"in 0 n 2u\nxn n n 0 0 {DEVICES['nfet']['model']} {geometry(2, 1, 0.5)}",
             f"ip p 0 2u\nxp p p 0 0 {DEVICES['pfet']['model']} {geometry(2, 1, 0.5)}",
             ".control", "set filetype=binary", "op", "write op.raw v(n) v(p)", "quit", ".endc", ".end"]
        p = ngspice.read_raw(ngspice.run("\n".join(t) + "\n", "corner", ["op.raw"]) / "op.raw")[0]
        return p["v(n)"][0], -p["v(p)"][0]
    sf, tt, fs = vgs("sf"), vgs("tt"), vgs("fs")
    assert sf[0] < tt[0] < fs[0] and fs[1] < tt[1] < sf[1]
