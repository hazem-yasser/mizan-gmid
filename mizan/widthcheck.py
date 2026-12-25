"""How width scaling was checked.

A transistor of total width W can be one wide finger or many narrow ones. The SKY130 models
are split into bins by finger width, so the two do not give the same current. This
script measures (a) the error of the app's rule, "nf fingers = nf times one finger", and
(b) the error of the common shortcut, "ID/W does not depend on W".
"""
import numpy as np

from . import ngspice
from .pdk import DATA, DEVICES, FINGERS, geometry, header

NFS = [1, 2, 3, 4, 7, 10, 20, 50]
SHORTCUT_W = [1.0, 2.0, 5.0, 10.0, 20.0, 50.0]
BIAS = {"nfet": 0.75, "pfet": 1.10, "nfet_lvt": 0.60, "pfet_lvt": 0.60}
COLS = ["id", "gm", "gds", "cgg", "capbd"]


def measure(dev, L=0.5):
    d = DEVICES[dev]
    s, model = d["pol"], d["model"]
    cards = {f"f{i}_{n}": geometry(w, n, L) for i, w in enumerate(FINGERS) for n in NFS}
    cards |= {f"w{i}": geometry(w, 1, L) for i, w in enumerate(SHORTCUT_W)}
    t = [f"width {dev}", header([dev]), f"vg g 0 {s*BIAS[dev]}", f"vd d 0 {s*0.9}"]
    t += [f"x{k} d g 0 0 {model} {c}" for k, c in cards.items()]
    t += [".control", "set filetype=binary"]
    t += ["save " + " ".join(f"@m.x{k}.m{model}[{q}]" for q in COLS) for k in cards]
    t += ["op", "write op.raw", "quit", ".endc", ".end"]
    p = ngspice.read_raw(ngspice.run("\n".join(t) + "\n", "width", ["op.raw"]) / "op.raw")[0]
    return {k: {q: abs(p[f"@m.x{k}.m{model}[{q}]"][0]) for q in COLS} for k in cards}


def report():
    out = ["Width scaling check, L = 0.5 um, |VDS| = 0.9 V", "",
           "(a) App rule: nf fingers against nf times one finger, worst error over",
           f"    nf = {NFS} and finger widths {FINGERS} um", ""]
    worst = {}
    shortcut = {}
    for dev in DEVICES:
        m = measure(dev)
        worst[dev] = {q: max(abs(m[f"f{i}_{n}"][q] / (n * m[f"f{i}_1"][q]) - 1)
                             for i in range(len(FINGERS)) for n in NFS) for q in COLS[:4]}
        out.append(f"    {dev:9}" + "  ".join(f"{q} {100*v:.4f}%" for q, v in worst[dev].items()))
        ref = m["w1"]["id"] / SHORTCUT_W[1]
        shortcut[dev] = [m[f"w{i}"]["id"] / w / ref - 1 for i, w in enumerate(SHORTCUT_W)]
    out += ["", "(b) Shortcut: ID/W of ONE finger of width W, relative to a 2 um finger, same VGS", "",
            "    W (um)   " + "".join(f"{w:>8g}" for w in SHORTCUT_W)]
    out += [f"    {d:9}" + "".join(f"{100*v:+7.1f}%" for v in s) for d, s in shortcut.items()]
    text = "\n".join(out) + "\n"
    (DATA / "width_check.txt").write_text(text)
    return text


if __name__ == "__main__":
    print(report())
