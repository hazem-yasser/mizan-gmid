"""The local web app. Run `python -m mizan.server` and open http://127.0.0.1:8130"""
import argparse
import threading
import traceback
import webbrowser
from pathlib import Path

import numpy as np
import plotly
from flask import Flask, Response, abort, jsonify, request, send_file

from . import explore, export, verify
from .db import get_db
from .pdk import CORNERS, DEVICES, FINGERS, HAS_SIM, TECH_NAME
from .topologies import TOPOLOGIES
from .topologies.base import Env

app = Flask(__name__, static_folder="static")
app.json.sort_keys = False               # keep metrics in the order they are defined
PLOTLY = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
JOB = dict(state="idle", done=0, total=0, error="", run=0)
RUNS, SIMS = {}, {}                      # run id -> dict(r, ranges); (run, index, corner) -> simulation
LOCK = threading.Lock()


def clean(x):
    """Make numpy values JSON safe: arrays to lists, NaN to null, 5 significant digits."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, np.ndarray) and x.dtype.kind == "f":
        return [float(f"{v:.5g}") if np.isfinite(v) else None for v in x.tolist()]
    if isinstance(x, (list, tuple, np.ndarray)):
        return [clean(v) for v in x]
    if isinstance(x, (float, np.floating)):
        return float(f"{x:.6g}") if np.isfinite(x) else None
    if isinstance(x, np.integer):
        return int(x)
    return bool(x) if isinstance(x, np.bool_) else x


@app.before_request
def local_only():
    """Refuse requests that reach this server under another site's name."""
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        abort(403)


@app.errorhandler(Exception)
def on_error(e):
    code = getattr(e, "code", 400 if isinstance(e, (ValueError, KeyError)) else 500)
    if code == 500:
        traceback.print_exc()
    text = f"Missing value: {e}" if isinstance(e, KeyError) else getattr(e, "description", None) or str(e)
    return jsonify(error=text), code


@app.get("/")
def index():
    return send_file(Path(app.static_folder) / "index.html")


@app.get("/plotly.js")
def plotly_js():
    return send_file(PLOTLY, max_age=86400)


@app.get("/api/meta")
def meta():
    db = get_db()
    topos = {}
    for t in TOPOLOGIES.values():
        env = Env(**{**default_env(t)})
        topos[t.id] = dict(
            title=t.title, blurb=t.blurb, flip=t.flip,
            groups={g: dict(label=x.label, options=[d for d, i in DEVICES.items() if i["pol"] == x.pol * (-1 if t.flip else 1)],
                            flavor=t.flavor(env, g)) for g, x in t.groups.items()},
            knobs=[dict(key=k.key, label=k.label, unit=k.unit, lo=k.lo, hi=k.hi) for k in t.knobs],
            env=dict(vdd=env.vdd, vcm=env.vcm, vout=env.vout, iref=env.iref * 1e6, CL=env.CL * 1e12), draw=t.draw)
    return jsonify(clean(dict(
        tech=TECH_NAME, has_sim=HAS_SIM,
        devices={k: dict(label=d["label"], short=d["short"], L=d["L"], pol=d["pol"]) for k, d in DEVICES.items()}, fingers=FINGERS,
        topologies=topos, corners=CORNERS, vds_max=float(db.vds[-1]), vsb_max=float(db.vsb[-1]),
        metrics={k: dict(label=a, unit=u, better=b, spec=s) for k, (a, u, _, b, s) in explore.METRICS.items()})))


def default_env(t):
    return t.default_env.get("p" if t.flip else "n", {})


@app.post("/api/curves")
def curves():
    q = request.get_json()
    out = []
    for L in q["L"]:
        c = get_db().curves(q["dev"], float(L), float(q["wf"]), float(q["vds"]), float(q["vsb"]))
        # leave out deep subthreshold, where leakage bends the curves
        m = (c["jd"] > 1e-9) & (c["gmid"] > 1.5)
        out.append(dict(L=L, **{k: c[k][m] for k in ("vgs", "gmid", "jd", "av", "ft", "vdsat", "vstar", "vth",
                                                     "gamma", "fom", "va")}))
    return jsonify(clean(out))


@app.post("/api/size")
def size():
    q = request.get_json()
    return jsonify(clean(get_db().size(**q)))


def parse_env(q):
    e = q["env"]
    env = Env(vdd=float(e["vdd"]), vcm=float(e["vcm"]), vout=float(e["vout"]), iref=float(e["iref"]) * 1e-6,
              CL=float(e["CL"]) * 1e-12, flavors=q.get("flavors", {}))
    if not (0 < env.vdd <= 1.8 and 0 <= env.vcm <= env.vdd and 0 < env.vout < env.vdd and env.iref > 0 and env.CL > 0):
        raise ValueError("Check the conditions: VDD up to 1.8 V, voltages inside the supply, positive CL and current.")
    return env


def parse_specs(q):
    out = []
    for k, op, v in q.get("specs", []):
        if k not in explore.METRICS or op not in (">=", "<="):
            raise ValueError(f"Unknown spec: {k} {op}")
        out.append((k, op, float(v)))
    return out


def start_job(make):
    """Run make() in a background thread. It returns (result, ranges)."""
    with LOCK:
        if JOB["state"] == "running":
            raise ValueError("A sweep is already running.")
        JOB.update(state="running", done=0, total=0, error="")

    def work():
        try:
            r, ranges = make(lambda d, n: JOB.update(done=d, total=n))
            run = JOB["run"] + 1
            for old in [k for k in RUNS if k < run - 3]:       # keep the last few runs only
                del RUNS[old]
            RUNS[run] = dict(r=r, ranges=ranges)
            JOB.update(run=run, state="done")
        except Exception as e:
            if not isinstance(e, ValueError):
                traceback.print_exc()
            JOB.update(state="error", error=str(e))
    threading.Thread(target=work, daemon=True).start()
    return jsonify(ok=True)


@app.post("/api/sweep")
def sweep():
    q = request.get_json()
    topo, env = TOPOLOGIES[q["topo"]], parse_env(q)
    ranges = {k: (float(a), float(b)) for k, (a, b) in q["ranges"].items()}
    n = min(int(q.get("n", 10000)), 200_000)
    db = get_db()
    knobs = explore.sample(topo, db, env, ranges, n, q.get("mode", "random"))
    return start_job(lambda p: (explore.sweep(topo, db, env, knobs, p), ranges))


@app.post("/api/refine")
def refine():
    q = request.get_json()
    old, specs = RUNS[int(q["run"])], parse_specs(q)
    r, db = old["r"], get_db()

    def make(p):
        k = explore.refine(r, db, specs, old["ranges"], min(int(q.get("n", 5000)), 50_000), q.get("goal"), seed=len(r.ok))
        return explore.concat([r, explore.sweep(r.topo, db, r.env, k, p)]), old["ranges"]
    return start_job(make)


@app.get("/api/job")
def job():
    return jsonify(JOB)


def column(r, key):
    if key in explore.METRICS:
        return r[key] / explore.METRICS[key][2]
    k = next(k for k in r.topo.knobs if k.key == key)
    return r.knobs[key] / k.scale


@app.post("/api/view")
def view():
    """Points for the trade-off plot: passing designs, a sample of the rest, and the Pareto front."""
    q = request.get_json()
    r, specs = RUNS[int(q["run"])]["r"], parse_specs(q)
    ok, alone = explore.passes(r, specs)
    x, y = column(r, q["x"]), column(r, q["y"])
    best = lambda k: explore.METRICS[k][3] if k in explore.METRICS else "min"
    front = explore.pareto(x, y, best(q["x"]), best(q["y"]), ok)
    rng = np.random.default_rng(0)
    thin = lambda idx, n: np.sort(rng.choice(idx, n, replace=False)) if len(idx) > n else idx
    good, rest = thin(np.nonzero(ok)[0], 12000), thin(np.nonzero(r.ok & ~ok)[0], 6000)
    c = column(r, q["color"])
    pack = lambda i: dict(i=i, x=x[i], y=y[i], c=c[i])
    chosen = explore.pick(r, specs, q.get("goal", "margin")) if specs or q.get("goal", "margin") != "margin" else None
    return jsonify(clean(dict(total=len(r.ok), valid=int(r.ok.sum()), passing=int(ok.sum()), alone=alone,
                              good=pack(good), rest=pack(rest), front=pack(front), best=chosen)))


def design(q):
    if int(q["run"]) not in RUNS:
        raise ValueError("That search is no longer in memory. Run it again and pick the design from the new result.")
    return verify.Design(RUNS[int(q["run"])]["r"], int(q["i"]))


@app.post("/api/design")
def get_design():
    q = request.get_json()
    d = design(q)
    f = np.logspace(1, 10, 91)
    mag, ph = verify.predicted_curves(d, f)
    return jsonify(clean(dict(
        title=d.topo.title, topo=d.topo.id, devices=d.table(), passives=d.value, env=vars(d.env),
        metrics={k: d.pred[k] / m[2] for k, m in explore.METRICS.items()},
        knobs={k.key: d.knobs[k.key] / k.scale for k in d.topo.knobs}, netlist=d.subckt(),
        curve=dict(f=f, mag=mag, ph=ph))))


@app.post("/api/verify")
def run_verify():
    if not HAS_SIM:
        raise ValueError(f"{TECH_NAME} designs are simulated outside this app.")
    q = request.get_json()
    corner = q.get("corner", "tt")
    if corner not in CORNERS:
        raise ValueError("Unknown corner")
    d = design(q)
    s = verify.simulate(d, corner)
    SIMS[int(q["run"]), int(q["i"]), corner] = s
    mag, ph = verify.predicted_curves(d, s["_curves"]["f"])
    return jsonify(clean(dict(rows=verify.compare(d, s), curves=s["_curves"], pred=dict(mag=mag, ph=ph),
                              step=s.get("_step"), dev=s["_dev"], note=s.get("_note", ""), corner=corner)))


@app.post("/api/save")
def save():
    q = request.get_json()
    d = design(q)
    s = SIMS.get((int(q["run"]), int(q["i"]), "tt")) or verify.simulate(d)
    f = export.save(d, q.get("name") or d.topo.id, s, parse_specs(q))
    return jsonify(path=str(f), files=sorted(p.name for p in f.iterdir()))


@app.post("/api/netlist")
def netlist():
    q = request.get_json()
    return Response(design(q).subckt(), mimetype="text/plain")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--port", type=int, default=8130)
    a.add_argument("--no-browser", action="store_true")
    a = a.parse_args()
    get_db()
    if not a.no_browser:
        threading.Timer(1, webbrowser.open, [f"http://127.0.0.1:{a.port}"]).start()
    app.run("127.0.0.1", a.port, threaded=True)


if __name__ == "__main__":
    main()
