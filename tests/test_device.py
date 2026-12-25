"""The transistor tables and the sizing calculator. No simulation needed."""
import numpy as np
import pytest

from mizan.pdk import DEVICES


@pytest.mark.parametrize("dev", DEVICES)
def test_curves_behave_like_a_transistor(db, dev):
    c = db.curves(dev, 0.5, 2.0, 0.9, 0.0)
    m = c["jd"] > 1e-8
    assert np.all(np.diff(c["jd"][m]) > 0)                    # more VGS, more current
    assert 20 < c["gmid"].max() < 38.7                        # below the physical limit q/kT
    i = np.nonzero(m)[0]
    assert c["gmid"][i[0]] > c["gmid"][i[-1]]                 # gm/ID falls toward strong inversion


@pytest.mark.parametrize("dev", DEVICES)
def test_longer_channel_gives_more_gain_and_less_speed(db, dev):
    a, b = (db.size(dev, 0.9, L=L, gmid=15, ID=10e-6) for L in (0.35, 2.0))
    assert b["av"] > a["av"] and b["ft"] < a["ft"]


def test_every_way_of_asking_gives_the_same_transistor(db):
    ref = db.size("nfet", 0.9, L=0.5, gmid=15, ID=10e-6)
    assert ref["gm"] == pytest.approx(150e-6, rel=2e-3)
    for inv in ("vgs", "jd", "vstar", "ft"):
        for mag in ("ID", "W", "gm"):
            r = db.size("nfet", 0.9, L=0.5, **{inv: ref[inv], mag: ref[mag]})
            for k in ("W", "ID", "gm", "av"):
                assert r[k] == pytest.approx(ref[k], rel=0.01), (inv, mag, k)


def test_wanted_gain_uses_the_shortest_length(db):
    r = db.size("nfet", 0.9, gain=60, gmid=15, ID=10e-6)
    assert r["av"] >= 60
    shorter = [L for L in db.lengths("nfet") if L < r["L"]]
    assert all(db.size("nfet", 0.9, L=L, gmid=15, ID=10e-6)["av"] < 60 for L in shorter)


def test_bad_requests_are_refused(db):
    for bad in (dict(L=0.5, gmid=15), dict(L=0.5, gmid=15, vgs=0.7, ID=1e-5), dict(gmid=15, ID=1e-5),
                dict(L=0.5, gmid=60, ID=1e-5), dict(L=0.5, gmid=15, ID=-1e-5)):
        with pytest.raises(ValueError):
            db.size("nfet", 0.9, **bad)
