"""Stage 1: sweep SKY130 transistors in ngspice and save the lookup tables.

    python -m mizan.characterize           # build what is missing
    python -m mizan.characterize --width   # width scaling report

One "slice" is one device type, length and finger width. Its deck holds one transistor
per (VSB, VDS) pair, and all of them share a single VGS sweep. A second analysis runs
`.noise` at a set of VGS points; ngspice reports each transistor's channel thermal
noise and flicker noise separately.
"""
import argparse
import json
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy.interpolate import PchipInterpolator

from . import ngspice
from .pdk import DATA, DEVICES, FINGERS, geometry, header

VGS = np.round(np.arange(0.10, 1.8001, 0.02), 4)
VDS = np.array([.01, .04, .08, .12, .16, .2, .25, .3, .35, .4, .5, .6, .7, .8, .9,
                1., 1.1, 1.2, 1.35, 1.5, 1.65, 1.8])
VSB = np.array([0, .15, .3, .5, .75, 1.])
VGS_NOISE = np.round(np.concatenate([np.arange(.10, 1.2, .05), [1.2, 1.35, 1.55, 1.8]]), 3)

# Table columns. Everything is for one finger, divided by its width in um, so a device
# with m fingers has m*Wf times the value. ln = natural logarithm (smoother to interpolate).
Q = ["ln_id", "gmid", "ln_gds", "gmb_gm", "vdsat", "vth",
     "cgg", "cgd", "cgs", "cdg", "cdd", "cds", "csg", "csd", "css",   # charge matrix + overlap
     "cjd0", "cjd1", "cjs0", "cjs1",       # junction C = c0 + c1 * (diffusion share)
     "ln_sth", "ln_sfl"]                   # channel noise current PSD: thermal, flicker at 1 Hz
QI = {q: i for i, q in enumerate(Q)}
_SAVE = "id gm gds gmbs vdsat vth cgg cgd cgs cdg cdd cds csg csd css capbd capbs cgdo cgso".split()


def slice_deck(dev, L, wf, corner, noise):
    """Deck for one slice: the DC sweep, or (noise=True) the noise runs."""
    d = DEVICES[dev]
    s, model = d["pol"], d["model"]
    t = [f"slice {dev} L={L} Wf={wf}", header([dev], corner), "vg g 0 dc 0.1 ac 1"]
    t += [f"vb{i} b{i} 0 {-s*v}" for i, v in enumerate(VSB)]
    n, save = 0, []
    for i in range(len(VSB)):
        for v in VDS:
            t += [f"vd{n} d{n} 0 {s*v}", f"x{n} d{n} g 0 b{i} {model} {geometry(wf, 1, L)}"]
            if noise:
                t.append(f"f{n} 0 out vd{n} 1")
            else:
                # the same transistor with half the diffusion, to split the junction capacitance
                t.append(f"xh{n} d{n} g 0 b{i} {model} w={wf} l={L} nf=1 ad={wf*.145:.6g} "
                         f"as={wf*.145:.6g} pd={wf+.29:.6g} ps={wf+.29:.6g}")
                save += ["save " + " ".join(f"@m.x{n}.m{model}[{a}]" for a in _SAVE),
                         f"save @m.xh{n}.m{model}[capbd] @m.xh{n}.m{model}[capbs]"]
            n += 1
    if noise:
        t += ["rout out 0 1", ".option sparse", ".control", "set filetype=binary"]
        for k, v in enumerate(VGS_NOISE):   # ngspice numbers the noise plots 1, 3, 5, ...
            t += [f"alter vg dc={s*v}", "noise v(out) vg dec 1 1 10 1",
                  f"setplot noise{2*k+1}", f"write nz{k}.raw"]
    else:
        t += [".control", "set filetype=binary"] + save
        t += [f"dc vg {s*VGS[0]} {s*VGS[-1]} {s*0.02}", "write dc.raw"]
    return "\n".join(t + ["quit", ".endc", ".end"]) + "\n"


def run_slice(dev, L, wf, corner="tt"):
    """Simulate one slice; returns an array [VSB, VDS, VGS, Q]."""
    model = DEVICES[dev]["model"]
    outs = [f"nz{k}.raw" for k in range(len(VGS_NOISE))]
    fd = ngspice.run(slice_deck(dev, L, wf, corner, False), "slice", ["dc.raw"])
    fn = ngspice.run(slice_deck(dev, L, wf, corner, True), "slice", outs)
    p = ngspice.read_raw(fd / "dc.raw")[0]
    nz = [ngspice.read_raw(fn / o)[0] for o in outs]
    for f in (fd, fn):       # the compact table replaces these large raw files
        shutil.rmtree(f)
    T = np.empty((len(VSB), len(VDS), len(VGS), len(Q)))
    n = 0
    for i in range(len(VSB)):
        for j in range(len(VDS)):
            g = {a: p[f"@m.x{n}.m{model}[{a}]"] for a in _SAVE}
            h = {a: p[f"@m.xh{n}.m{model}[{a}]"] for a in ("capbd", "capbs")}
            idd = np.maximum(np.abs(g["id"]), 1e-18)
            ov_d, ov_s = g["cgdo"], g["cgso"]
            cols = {
                "ln_id": np.log(idd / wf), "gmid": np.abs(g["gm"]) / idd,
                "ln_gds": np.log(np.maximum(np.abs(g["gds"]), 1e-18) / wf),
                "gmb_gm": np.abs(g["gmbs"]) / np.maximum(np.abs(g["gm"]), 1e-18),
                "vdsat": np.abs(g["vdsat"]), "vth": np.abs(g["vth"]),
                "cgg": g["cgg"] + ov_d + ov_s, "cgd": g["cgd"] - ov_d, "cgs": g["cgs"] - ov_s,
                "cdg": g["cdg"] - ov_d, "cdd": g["cdd"] + ov_d, "cds": g["cds"],
                "csg": g["csg"] - ov_s, "csd": g["csd"], "css": g["css"] + ov_s,
                "cjd1": 2 * (g["capbd"] - h["capbd"]), "cjd0": 2 * h["capbd"] - g["capbd"],
                "cjs1": 2 * (g["capbs"] - h["capbs"]), "cjs0": 2 * h["capbs"] - g["capbs"],
            }
            for a, v in cols.items():
                T[i, j, :, QI[a]] = v / wf if a[0] == "c" else v
            # noise1 holds V/sqrt(Hz) across 1 ohm, so squaring gives A^2/Hz; row 0 is 1 Hz
            for a, key in (("ln_sth", "id"), ("ln_sfl", "1overf")):
                s = np.array([np.abs(z[f"onoise.m.x{n}.m{model}.{key}"][0]) ** 2 for z in nz])
                T[i, j, :, QI[a]] = PchipInterpolator(VGS_NOISE, np.log(np.maximum(s, 1e-60) / wf))(VGS)
            n += 1
    n = f"onoise.m.x20.m{model}.1overf"                      # flicker PSD ~ 1/f^ef
    ef = 2 * np.log10(nz[8][n][0] / nz[8][n][-1])
    return T, float(ef)


def all_slices():
    return [(d, L, w) for d in DEVICES for L in DEVICES[d]["L"] for w in FINGERS]


def paths(corner="tt"):
    return DATA / f"db_{corner}.npy", DATA / f"db_{corner}.json"


def build(corner="tt", progress=print):
    """Simulate every missing slice (two at a time) and write one table file."""
    cache = DATA / f"slices_{corner}"
    cache.mkdir(parents=True, exist_ok=True)
    todo = all_slices()
    t0, done, efs = time.time(), 0, {}

    def one(s):
        f = cache / f"{s[0]}_L{s[1]}_W{s[2]}.npz"
        if not f.exists():
            T, ef = run_slice(*s, corner)
            np.savez_compressed(f, T=T.astype("f4"), ef=ef)
        z = np.load(f)
        return z["T"], float(z["ef"])

    out = None
    with ThreadPoolExecutor(ngspice.MAX_JOBS) as ex:
        for k, (T, ef) in enumerate(ex.map(one, todo)):
            if out is None:
                out = np.empty((len(todo),) + T.shape, "f4")
            out[k] = T
            efs.setdefault(todo[k][0], ef)
            done += 1
            progress(f"{done}/{len(todo)} {todo[k]} {time.time()-t0:.0f}s")
    npy, js = paths(corner)
    np.save(npy, out)
    js.write_text(json.dumps(dict(slices=todo, VGS=VGS.tolist(), VDS=VDS.tolist(), VSB=VSB.tolist(),
                                  Q=Q, ef=efs, corner=corner, temp=27)))
    return npy


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--corner", default="tt")
    a.add_argument("--width", action="store_true", help="print the width scaling check")
    a = a.parse_args()
    if a.width:
        from .widthcheck import report
        print(report())
    else:
        build(a.corner, lambda s: (print(s), sys.stdout.flush()))
