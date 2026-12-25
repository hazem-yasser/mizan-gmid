"""What a topology is, and the generic code that evaluates any of them.

A topology file (see ota5t.py) contains only what is special about the circuit:
  * its transistors and the nodes they connect to,
  * its knobs (gm/ID, L, currents ...) and their ranges,
  * `size()`: how knob values become widths and start voltages,
  * `limits()` and `hand()`: input range, swing, slew rate, and textbook formulas.
Everything else (DC solution, gain, phase margin, noise, CMRR, netlist, testbench) is generic.

Each circuit is written once with an NMOS input pair. With flip=True the same description
becomes the PMOS-input version: N and P swap, and voltages are measured from the other rail.
"""
from dataclasses import dataclass, field

import numpy as np

from .. import kernel as K
from ..pdk import DEVICES, DIFF

CAP_DENSITY = 2.0e-15    # F/um^2, SKY130 MiM capacitor, used for the area estimate


@dataclass
class Mos:
    name: str
    group: str
    d: str
    g: str
    s: str
    own_well: bool = False     # PMOS version ties the body to the source (separate n-well)


@dataclass
class Group:
    label: str
    pol: int                   # +1 NMOS, -1 PMOS, in the NMOS-input version


@dataclass
class Knob:
    key: str
    label: str
    unit: str                  # "1/V", "um", "uA", "pF" or "x"
    lo: float
    hi: float
    n: int = 5                 # points for a full grid sweep
    group: str = ""
    log: bool = False
    scale: float = 1.0         # displayed value * scale = SI value


def gmid_knob(key, label, group, lo, hi, n=5):
    return Knob(key, label, "1/V", lo, hi, n, group)


def length_knob(key, label, group, lo, hi, n=4):
    return Knob(key, label, "um", lo, hi, n, group, log=True)


@dataclass
class Env:
    """Test conditions: the same for every design in a sweep."""
    vdd: float = 1.8
    vcm: float = 0.9
    vout: float = 0.9
    iref: float = 10e-6
    CL: float = 5e-12
    flavors: dict = field(default_factory=dict)     # group -> device key


class Topology:
    key = name = blurb = ""
    groups: dict = {}
    mos: list = []
    internal: list = []        # internal node names
    passives: list = []        # (name, "R" or "C", node, node)
    knobs: list = []
    ref = "MB"                 # diode that receives the reference current
    default_env: dict = {}     # "n" and "p": Env values for each input type
    # Optional drawing for the app, in grid units with y pointing down (NMOS-input version).
    # mos: name -> (x, y, side of the gate: -1 left, +1 right). Pins are 1 unit away.
    draw: dict = {}

    def __init__(self, flip=False):
        self.flip = flip
        self.id = f"{self.key}_{'p' if flip else 'n'}"
        self.title = f"{self.name}, {'PMOS' if flip else 'NMOS'} input"
        self.nodes = ["gnd", "vdd", "inp", "inn", "out"] + self.internal
        self.ix = {n: i for i, n in enumerate(self.nodes)}
        self.term, self.pol = [], []
        for m in self.mos:
            p = self.groups[m.group].pol * (-1 if flip else 1)
            d, g, s = (self._node(x) for x in (m.d, m.g, m.s))
            b = s if (m.own_well and p < 0) else ("gnd" if p > 0 else "vdd")
            self.term.append((d, g, s, b))
            self.pol.append(p)

    def _node(self, n):
        return {"gnd": "vdd", "vdd": "gnd"}.get(n, n) if self.flip else n

    def flavor(self, env, group):
        p = self.groups[group].pol * (-1 if self.flip else 1)
        f = env.flavors.get(group)
        if f not in DEVICES:             # not chosen, or this technology has no such device
            f = "nfet" if p > 0 else "pfet"
        if DEVICES[f]["pol"] != p:
            raise ValueError(f"{self.groups[group].label} needs {'an NMOS' if p > 0 else 'a PMOS'} device")
        return f

    # methods each topology provides -----------------------------------------------------
    def size(self, c):
        raise NotImplementedError

    def limits(self, o, x):
        """Return cm_lo, cm_hi, out_lo, out_hi, sr for the NMOS-input version."""
        raise NotImplementedError

    def hand(self, o, x):
        return {}


class Sizer:
    """Helper handed to `size()`. All voltages are for the NMOS-input version."""

    def __init__(self, topo, db, env, knobs):
        self.t, self.db, self.env = topo, db, env
        self.k = knobs
        self.N = len(next(iter(knobs.values())))
        self.vdd = env.vdd
        self.vcm = env.vdd - env.vcm if topo.flip else env.vcm
        self.vout = env.vdd - env.vout if topo.flip else env.vout
        n = len(topo.mos)
        self.nf, self.wf = np.ones((self.N, n)), np.full((self.N, n), 2.0)
        self.L = np.ones((self.N, n))
        self.value, self.start = {}, {}
        self.bad = np.zeros(self.N, bool)       # a wanted gm/ID that the device cannot reach
        self.pos = {m.name: i for i, m in enumerate(topo.mos)}

    def dev(self, group):
        return self.t.flavor(self.env, group)

    def vgs(self, group, gmid, L, vds, vsb=0.0, wf=2.0):
        z = np.zeros(self.N)
        return self.db.vgs_of(self.dev(group), L + z, wf + z, vds + z, vsb + z, gmid=gmid + z)

    def diode(self, group, gmid, L, wf=2.0):
        """VGS of a diode-connected device (VDS = VGS)."""
        v = np.full(self.N, 0.7)
        for _ in range(4):
            v = np.nan_to_num(self.vgs(group, gmid, L, v, wf=wf), nan=1.0)
        return v

    def follower(self, group, gmid, L, vg, vd, body_tied):
        """VGS of a device whose source floats below its gate. Handles the body effect."""
        v = np.full(self.N, 0.6)
        for _ in range(5):
            vs = np.clip(vg - v, 0.0, None)
            v = np.nan_to_num(self.vgs(group, gmid, L, np.maximum(vd - vs, 0.05),
                                       0.0 if body_tied else vs), nan=1.0)
        return v

    def place(self, names, gmid, L, ID, vds, vsb=0.0):
        """Choose finger width and count so the devices carry ID at this gm/ID."""
        g = self.t.mos[self.pos[names[0]]].group
        wf = np.full(self.N, 2.0)
        for _ in range(2):                    # the first pass only picks the finger width
            v = self.vgs(g, gmid, L, vds, vsb, wf)
            z = np.zeros(self.N)
            jd = np.exp(self.db.at(self.dev(g), L + z, wf, v, vds + z, vsb + z)["ln_id"])
            W = np.nan_to_num(ID / jd, nan=1.0)
            wf_used, wf = wf, np.where(W < 4, 1.0, np.where(W < 40, 2.0, 5.0))
        self.bad |= ~np.isfinite(v)
        W = np.nan_to_num(ID / jd, nan=1.0)
        nf = np.clip(np.round(W / wf_used), 1, 2000)
        for n in names:
            i = self.pos[n]
            self.nf[:, i], self.wf[:, i], self.L[:, i] = nf, wf_used, L
        return v

    def mirror(self, ref, outs, gmid, L, iref):
        """Size the bias diode for iref, and each output as a whole-number finger ratio."""
        g = self.t.mos[self.pos[ref]].group
        v = self.diode(g, gmid, L)
        v = self.place([ref], gmid, L, iref, v)
        r = self.pos[ref]
        for name, i in outs.items():
            j = self.pos[name]
            self.wf[:, j], self.L[:, j] = self.wf[:, r], L
            self.nf[:, j] = np.clip(np.round(self.nf[:, r] * i / iref), 1, 4000)
        return v


class Result(dict):
    """Arrays with one entry per design, plus `.op` device operating points."""


def evaluate(topo, db, env, knobs, full=True):
    """Size and solve every design. `knobs` maps knob key -> array of SI values (L in um)."""
    knobs = {k: np.atleast_1d(np.asarray(v, float)) for k, v in knobs.items()}
    c = Sizer(topo, db, env, knobs)
    topo.size(c)
    r = solve_sized(topo, db, env, c.nf, c.wf, c.L, c.value, c.start, knobs, full)
    r.ok &= ~c.bad
    return r


def solve_sized(topo, db, env, nf, wf, L, value, start, knobs=None, full=True):
    """Solve designs whose sizes are already known."""
    N, nd = nf.shape
    z = np.zeros(N)
    sid = np.stack([db.slice_id(topo.flavor(env, m.group), L[:, i], wf[:, i])
                    for i, m in enumerate(topo.mos)], 1)
    nn = len(topo.nodes)
    V = np.zeros((N, nn))
    V[:, 1], V[:, 2], V[:, 3], V[:, 4] = env.vdd, env.vcm, env.vcm, env.vout
    for n in topo.internal:
        s = start.get(n, env.vdd / 2) + z
        V[:, topo.ix[n]] = env.vdd - s if topo.flip else s

    def elems(kind):
        rows = [(a, b, value[n] + z) for n, k, a, b in topo.passives if k == kind]
        if kind == "C":
            rows.append(("out", "gnd", env.CL + z))
        out = np.zeros((N, len(rows), 3))
        for j, (a, b, v) in enumerate(rows):
            out[:, j, 0], out[:, j, 1] = topo.ix[topo._node(a)], topo.ix[topo._node(b)]
            out[:, j, 2] = 1 / v if kind == "R" else v
        return out

    # the reference current always flows into an NMOS diode, or out of a PMOS diode
    i = [m.name for m in topo.mos].index(topo.ref)
    nb = topo.ix[topo.term[i][0]]
    a, b = (1, nb) if topo.pol[i] > 0 else (nb, 0)
    idc = np.tile(np.array([[a, b, env.iref]], float), (N, 1, 1))
    term = np.array([[topo.ix[x] for x in t] for t in topo.term], "i8")
    pol = np.array(topo.pol, float)
    efs = np.array([db.ef(topo.flavor(env, m.group)) for m in topo.mos])
    ok, op = np.zeros(N, bool), np.zeros((N, nd, K.NOP))
    met = np.full((N, len(K.MET)), np.nan)
    res, cap = elems("R"), elems("C")
    K.evaluate(*db.grid, efs, term, pol, sid, nf, wf, idc, res, cap, V, full, ok, op, met)

    r = Result({k: met[:, j] for j, k in enumerate(K.MET)})
    r.ok, r.op, r.V = ok, op, V
    r.nf, r.wf, r.L, r.value, r.knobs, r.topo, r.env = nf, wf, L, value, knobs or {}, topo, env
    o = {m.name: {q: op[:, j, k] for q, k in K.OPI.items()} for j, m in enumerate(topo.mos)}
    x = dict(vdd=env.vdd, vcm=env.vdd - env.vcm if topo.flip else env.vcm, CL=env.CL,
             iref=env.iref, **value)
    lim = topo.limits(o, x)
    if topo.flip:
        lim |= dict(cm_lo=env.vdd - lim["cm_hi"], cm_hi=env.vdd - lim["cm_lo"],
                    out_lo=env.vdd - lim["out_hi"], out_hi=env.vdd - lim["out_lo"])
    r.update({k: np.broadcast_to(v, (N,)) for k, v in lim.items()})
    r["gain_db"] = 20 * np.log10(r["gain"])
    r["cmrr_db"] = 20 * np.log10(r["cmrr"])
    r["psrr_db"] = 20 * np.log10(r["psrr"])
    r["idd"] = sum(o[m.name]["id"] for m, t in zip(topo.mos, topo.term)
                   if t[2] == "vdd" and m.name != topo.ref)
    r["power"] = r["idd"] * env.vdd
    r["satm"] = np.min(op[:, :, K.OPI["vds"]] - op[:, :, K.OPI["vdsat"]], axis=1)
    r["vos"] = V[:, 3] - V[:, 2]
    r["area"] = (nf * wf * (L + DIFF) + wf * DIFF).sum(1) + sum(
        value[n] / CAP_DENSITY for n, k, *_ in topo.passives if k == "C")
    r["fom"] = r["ugf"] * env.CL / r["idd"]          # Hz*F/A, shown as MHz*pF/uA
    r["swing"] = r["out_hi"] - r["out_lo"]
    r.hand = {k: np.broadcast_to(v, (N,)) for k, v in topo.hand(o, x).items()}
    return r
