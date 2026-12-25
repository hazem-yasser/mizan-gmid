"""The web server, through Flask's test client. No simulation needed."""
import time

import pytest

from mizan import server


@pytest.fixture(scope="module")
def web():
    return server.app.test_client()


def post(web, path, **body):
    r = web.post("/api/" + path, json=body)
    return r.status_code, r.get_json()


def test_pages_and_curves(web):
    assert web.get("/").status_code == 200 and web.get("/plotly.js").status_code == 200
    code, c = post(web, "curves", dev="nfet", L=[0.5, 1], wf=2, vds=0.9, vsb=0)
    assert code == 200 and len(c) == 2 and len(c[0]["gmid"]) == len(c[0]["av"]) > 20


def test_sweep_view_and_design(web):
    m = web.get("/api/meta").get_json()["topologies"]["ota5t_n"]
    body = dict(topo="ota5t_n", env=m["env"], n=500, ranges={k["key"]: [k["lo"], k["hi"]] for k in m["knobs"]})
    assert post(web, "sweep", **body)[0] == 200
    for _ in range(300):
        j = web.get("/api/job").get_json()
        if j["state"] != "running":
            break
        time.sleep(0.1)
    assert j["state"] == "done", j
    code, v = post(web, "view", run=j["run"], specs=[["gain_db", ">=", 30]], x="power", y="ugf", color="gain_db")
    assert code == 200 and v["total"] == 500 and v["passing"] == len(v["good"]["i"]) > 0
    code, d = post(web, "design", run=j["run"], i=v["best"])
    assert code == 200 and d["metrics"]["gain_db"] >= 30 and ".subckt" in d["netlist"].lower()


def test_errors_are_readable(web):
    assert post(web, "size", dev="nfet", vds=0.9, L=0.5, gmid=60, ID=1e-5)[0] == 400
    code, e = post(web, "design", run=9999, i=0)
    assert code == 400 and "no longer in memory" in e["error"]
    assert web.get("/api/meta", headers={"Host": "example.com"}).status_code == 403
