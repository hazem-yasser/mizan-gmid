"""The device database: loads the tables, answers lookups, and runs the sizing calculator."""
import json
from functools import lru_cache

import numpy as np

from . import kernel as K
from .characterize import Q, QI, paths
from .pdk import DEVICES, DIFF, FINGERS, drain_share


class DeviceDB:
    def __init__(self, corner="tt"):
        npy, js = paths(corner)
        if not npy.exists():
            raise FileNotFoundError("No device database yet. Run: python -m mizan.characterize")
        self.meta = json.loads(js.read_text())
        self.T = np.load(npy)
        self.vgs, self.vds, self.vsb = (np.array(self.meta[a]) for a in ("VGS", "VDS", "VSB"))
        self._id = {(d, L, w): i for i, (d, L, w) in enumerate(map(tuple, self.meta["slices"]))}
        self.grid = (self.T, self.vgs, self.vds, self.vsb)

    def lengths(self, dev):
        return DEVICES[dev]["L"]

    def slice_id(self, dev, L, wf):
        """Table index for arrays of L and finger width (values must be characterised)."""
        L, wf = np.broadcast_arrays(np.round(L, 4), np.round(wf, 4))
        out = np.empty(L.shape, "i8")
        for a, b in {(float(x), float(y)) for x, y in zip(L.ravel(), wf.ravel())}:
            if (dev, a, b) not in self._id:
                raise ValueError(f"{dev} L={a} um, finger={b} um is not in the database")
            out[(L == a) & (wf == b)] = self._id[dev, a, b]
        return out

    def ef(self, dev):
        return self.meta["ef"][dev]

    def _args(self, dev, L, wf, *v):
        a = np.broadcast_arrays(self.slice_id(dev, L, wf), *[np.asarray(x, float) for x in v])
        return [np.ascontiguousarray(x).ravel() for x in a]

    def at(self, dev, L, wf, vgs, vds, vsb=0.0):
        """All table columns at given voltages (per um of width), as a dict of arrays."""
        r = K.lookup_many(*self.grid, *self._args(dev, L, wf, vgs, vds, vsb))
        return {q: r[:, i] for q, i in QI.items()}

    def vgs_of(self, dev, L, wf, vds, vsb=0.0, gmid=None, jd=None, vdsat=None):
        """VGS for a wanted gm/ID, current density ID/W (A/um) or VDSAT."""
        what, val = (("gmid", gmid) if gmid is not None else
                     ("ln_id", np.log(jd)) if jd is not None else ("vdsat", vdsat))
        s, t, vd, vb = self._args(dev, L, wf, val, vds, vsb)
        return K.vgs_for_many(*self.grid, s, QI[what], t, vd, vb)

    def curves(self, dev, L, wf, vds, vsb=0.0):
        """Chart data along the inversion axis for one L."""
        v = np.arange(self.vgs[0], self.vgs[-1] + 1e-9, 0.01)
        c = self.at(dev, L, wf, v, vds, vsb)
        k = int(np.argmax(c["gmid"]))         # left of the gm/ID peak is only leakage
        c = {q: x[k:] for q, x in c.items()}
        return derived(c) | {"vgs": v[k:]}

    # ---- sizing calculator -------------------------------------------------------------

    def size(self, dev, vds, vsb=0.0, L=None, wf=2.0, gain=None,
             gmid=None, vgs=None, jd=None, vstar=None, ft=None,
             ID=None, W=None, gm=None):
        """Size one transistor.

        Give one inversion choice (gmid, vgs, jd, vstar or ft), one size choice (ID, W or gm),
        and either L or a wanted intrinsic gain (the shortest L that reaches it is used).
        Returns the exact width and, separately, the nearest whole number of fingers.
        """
        inv = {k: v for k, v in dict(gmid=gmid, vgs=vgs, jd=jd, vstar=vstar, ft=ft).items() if v is not None}
        mag = {k: v for k, v in dict(ID=ID, W=W, gm=gm).items() if v is not None}
        if len(inv) != 1 or len(mag) != 1:
            raise ValueError("Give exactly one inversion value and exactly one of ID, W, gm.")
        if (L is None) == (gain is None):
            raise ValueError("Give L, or a wanted gain gm/gds, but not both.")
        if L is None:
            for L in self.lengths(dev):
                try:
                    r = self.size(dev, vds, vsb, L, wf, **inv, **mag)
                except ValueError:
                    continue
                if r["av"] >= gain:
                    return r
            raise ValueError(f"No characterised length reaches gm/gds = {gain:g} at this bias.")
        (kind, val), = inv.items()
        if val <= 0 or min(mag.values()) <= 0:
            raise ValueError("Values must be positive.")
        if kind == "vgs":
            v = val
        elif kind == "ft":                        # fT rises with VGS up to its peak
            c = self.curves(dev, L, wf, vds, vsb)
            top = int(np.argmax(c["ft"]))
            if not c["ft"][0] <= val <= c["ft"][top]:
                raise ValueError(f"fT = {val/1e9:.3g} GHz is out of reach at L = {L} um "
                                 f"(maximum {c['ft'][top]/1e9:.3g} GHz).")
            v = np.interp(val, c["ft"][:top + 1], c["vgs"][:top + 1])
        else:
            a = {"gmid": dict(gmid=val), "vstar": dict(gmid=2 / val), "jd": dict(jd=val)}[kind]
            v = self.vgs_of(dev, L, wf, vds, vsb, **a)[0]
        if not np.isfinite(v) or not self.vgs[0] < v < self.vgs[-1] - 1e-3:
            raise ValueError(f"That inversion level is out of reach for L = {L} um at this VDS.")
        c = {q: float(x[0]) for q, x in derived(self.at(dev, L, wf, v, vds, vsb)).items()}
        (k2, m), = mag.items()
        w = {"ID": lambda: m / c["jd"], "W": lambda: m, "gm": lambda: m / (c["jd"] * c["gmid"])}[k2]()
        idd = w * c["jd"]
        nf = max(1, round(w / wf))
        g = idd * c["gmid"]
        return dict(dev=dev, L=L, wf=wf, W=w, nf=nf, W_fingers=nf * wf, ID=idd, gm=g, vgs=float(v),
                    vds=vds, vsb=vsb, ro=1 / (w * c["gds_w"]), gds=w * c["gds_w"], gmb=g * c["gmb_gm"],
                    **{q: c[q] for q in ("gmid", "jd", "av", "ft", "vdsat", "vth", "vstar", "gamma")},
                    fco=(c["sfl_w"] / c["sth_w"]) ** (1 / self.ef(dev)),   # flicker corner
                    cgg=c["cgg"] * w, cgd=-c["cgd"] * w, cgs=-c["cgs"] * w,
                    cdb=(c["cjd0"] + c["cjd1"] * drain_share(nf)) * w,
                    vn_white=float(np.sqrt(c["sth_w"] * w)) / g,
                    vn_1k=float(np.sqrt((c["sth_w"] + c["sfl_w"] * 1e3 ** -self.ef(dev)) * w)) / g,
                    area=nf * wf * (L + DIFF))


def derived(c):
    """Add the usual gm/ID figures of merit to raw table columns."""
    jd = np.exp(c["ln_id"])
    gm, gds = jd * c["gmid"], np.exp(c["ln_gds"])
    sth, sfl = np.exp(c["ln_sth"]), np.exp(c["ln_sfl"])
    return c | dict(jd=jd, gm_w=gm, gds_w=gds, av=gm / gds, ft=gm / (2 * np.pi * c["cgg"]),
                    vstar=2 / c["gmid"], va=jd / gds, sth_w=sth, sfl_w=sfl,
                    gamma=sth / (K.KT4 * gm), fom=c["gmid"] * gm / (2 * np.pi * c["cgg"]))


@lru_cache(None)
def get_db(corner="tt"):
    return DeviceDB(corner)
