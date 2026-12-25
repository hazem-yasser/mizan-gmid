"""Stage 4: write a design as an ngspice netlist, simulate it, and compare with the prediction."""
import numpy as np

from . import kernel as K
from . import ngspice
from .pdk import DEVICES, geometry, header

# key, label, unit, display scale, how the error is given
METRICS = [
    ("gain_db", "DC gain", "dB", 1, "diff"), ("ugf", "Unity-gain frequency", "MHz", 1e6, "%"),
    ("f3db", "Bandwidth (-3 dB)", "kHz", 1e3, "%"),
    ("pm", "Phase margin", "deg", 1, "diff"), ("cmrr_db", "CMRR at DC", "dB", 1, "diff"),
    ("psrr_db", "PSRR at DC", "dB", 1, "diff"), ("idd", "Supply current (no reference)", "uA", 1e-6, "%"),
    ("power", "Power (no reference)", "uW", 1e-6, "%"),
    ("vn1k", "Input noise at 1 kHz", "nV/rtHz", 1e-9, "%"),
    ("vn100k", "Input noise at 100 kHz", "nV/rtHz", 1e-9, "%"),
    ("vnrms", "Buffer output noise, total", "uVrms", 1e-6, "%"),
    ("vos", "Systematic offset", "mV", 1e-3, "diff"), ("sr", "Slew rate", "V/us", 1e6, "%"),
    ("cm_lo", "Input range, low", "V", 1, "diff"), ("cm_hi", "Input range, high", "V", 1, "diff"),
    ("out_lo", "Output range, low", "V", 1, "diff"), ("out_hi", "Output range, high", "V", 1, "diff"),
]

# Ideal DC feedback with a gain of 100, limited to +-80 mV. Without the limit the solver can
# settle in a false state with the input far outside the supply.
SERVO = "b{0} n{0} vcm v = 0.08*tanh(1250*(v(o{0})-v(vt)))"


class Design:
    """One sized circuit, taken from row i of a Result."""

    def __init__(self, r, i=0):
        self.topo, self.env = r.topo, r.env
        self.nf, self.wf, self.L = (a[i].copy() for a in (r.nf, r.wf, r.L))
        self.value = {k: float(np.broadcast_to(v, (len(r.ok),))[i]) for k, v in r.value.items()}
        self.V, self.op = r.V[i].copy(), r.op[i].copy()
        self.pred = {k: float(v[i]) for k, v in r.items()}
        self.hand = {k: float(v[i]) for k, v in r.hand.items()}
        self.knobs = {k: float(v[i]) for k, v in r.knobs.items()}

    def table(self):
        """Sizes and predicted operating point, one dict per transistor."""
        rows = []
        for j, m in enumerate(self.topo.mos):
            o = dict(zip(K.OP, map(float, self.op[j])))
            rows.append(dict(name=m.name, role=self.topo.groups[m.group].label,
                             dev=self.topo.flavor(self.env, m.group), nf=int(self.nf[j]), wf=float(self.wf[j]),
                             W=float(self.nf[j] * self.wf[j]), L=float(self.L[j]),
                             gmid=o["gm"] / o["id"], av=o["gm"] / o["gds"], ft=o["gm"] / (2 * np.pi * o["cgg"]), **o))
        return rows

    def subckt(self, name="ota"):
        t = self.topo
        out = [f"* {t.title}. Sizes in um. Port ib takes the {self.env.iref*1e6:g} uA reference current",
               "* (pull it out of ib if MB is a PMOS, push it in if MB is an NMOS).",
               f".subckt {name} inp inn out vdd gnd ib"]
        ib = self._ib()
        for j, m in enumerate(t.mos):
            d, g, s, b = ("ib" if x == ib else x for x in t.term[j])
            dev = DEVICES[t.flavor(self.env, m.group)]["model"]
            out.append(f"X{m.name} {d} {g} {s} {b} {dev} {geometry(self.wf[j], self.nf[j], self.L[j])}")
        for n, kind, a, b in t.passives:
            out.append(f"{kind}{n} {t._node(a)} {t._node(b)} {self.value[n]:.6g}")
        return "\n".join(out + [f".ends {name}"]) + "\n"

    def _ib(self):
        t = self.topo
        return t.term[[m.name for m in t.mos].index(t.ref)][0]

    def _xm(self, inst, j):
        """ngspice name of transistor j inside instance `inst`."""
        m = self.topo.mos[j]
        model = DEVICES[self.topo.flavor(self.env, m.group)]["model"]
        return f"@m.x{inst}.x{m.name.lower()}.m{model}"

    def _instance(self, k, supply="vdd"):
        i = [m.name for m in self.topo.mos].index(self.topo.ref)
        flow = f"{supply} ib{k}" if self.topo.pol[i] > 0 else f"ib{k} 0"
        inner = {n: float(self.V[self.topo.ix[n]]) for n in self.topo.internal}
        ns = " ".join(f"v({'ib'+k if n == self._ib() else 'x'+k+'.'+n})={v:.5g}" for n, v in inner.items())
        return [f"x{k} p{k} n{k} o{k} {supply} 0 ib{k} ota", f"i{k} {flow} {self.env.iref:.6g}",
                f"cl{k} o{k} 0 {self.env.CL:.6g}",
                f".nodeset v(o{k})={self.env.vout} v(n{k})={self.V[3]:.6g} {ns}"]

    def deck(self, corner="tt", temp=27):
        """Operating point, AC and noise in one run.

        An open-loop OTA needs the right input offset, or its output sits at a rail. Instance z
        finds that offset with an ideal DC feedback loop. The other instances then get it from a
        plain voltage source, so no feedback part disturbs the AC and noise results.
        """
        e = self.env
        t = [f"Mizan verification: {self.topo.title}", header(
            {self.topo.flavor(e, m.group) for m in self.topo.mos}, corner, temp), self.subckt(),
            f"vdd vdd 0 {e.vdd}", f"vcm vcm 0 {e.vcm}", f"vt vt 0 {e.vout}", ".option sparse"]
        t += ["* z: finds the offset"] + self._instance("z") + ["vpz pz vcm 0", SERVO.format("z")]
        t += ["* a: differential drive"] + self._instance("a") + ["vpa pa vcm dc 0 ac 0.5", "vna na vcm dc 0 ac -0.5"]
        t += ["* b: common-mode drive"] + self._instance("b") + ["vpb pb vcm dc 0 ac 1", "vnb nb vcm dc 0 ac 1"]
        t += ["* c: supply drive", f"vddc vddc 0 {e.vdd} ac 1"] + self._instance("c", "vddc")
        t += ["vpc pc vcm 0", "vnc nc vcm 0"]
        t += ["* f: unity-gain buffer, for the total noise"] + self._instance("f")
        t += ["vpf pf vcm dc 0 ac 1", "vnf nf of 0"]
        save = [f"save {self._xm('z', j)}[{q}]" for j in range(len(self.topo.mos))
                for q in ("id", "gm", "gds", "vgs", "vds", "vdsat", "vth")]
        t += [".control", "set filetype=binary", "save all"] + save
        t += ["op", "write op.raw", "let off = v(nz) - v(pz)", "let lift = v(nz) - v(oz)",
              "alter vna dc = off", "alter vnb dc = off", "alter vnc dc = off", "alter vnf dc = lift",
              "ac dec 40 1 1e10", "write ac.raw v(oa) v(ob) v(oc)",
              "noise v(oa) vpa dec 40 1 1e10", "setplot noise1", "write nzo.raw onoise_spectrum",
              "noise v(of) vpf dec 40 1 1e10", "setplot noise3", "write nzc.raw onoise_spectrum",
              "quit", ".endc", ".end"]
        return "\n".join(t) + "\n"

    def range_deck(self, corner="tt", temp=27):
        """Sweep the input common mode, then the output voltage, and record saturation."""
        e = self.env
        t = ["ranges", header({self.topo.flavor(e, m.group) for m in self.topo.mos}, corner, temp), self.subckt(),
             f"vdd vdd 0 {e.vdd}", f"vcm vcm 0 {e.vcm}", f"vt vt 0 {e.vout}", ".option sparse"]
        t += self._instance("a") + ["vpa pa vcm 0", SERVO.format("a")]
        t += [".control", "set filetype=binary"]
        t += [f"save {self._xm('a', j)}[{q}]" for j in range(len(self.topo.mos)) for q in ("vds", "vdsat")]
        for src, nom in (("vcm", e.vcm), ("vt", e.vout)):
            t += [f"dc {src} {nom} 0 -0.01", f"write {src}_dn.raw", f"dc {src} {nom} {e.vdd} 0.01", f"write {src}_up.raw"]
        return "\n".join(t + ["quit", ".endc", ".end"]) + "\n"

    def step_deck(self, corner="tt", temp=27):
        """Unity-gain buffer with a step input, or None if the usable range is too small."""
        e, p = self.env, self.pred
        lo, hi = max(p["cm_lo"], p["out_lo"]) + 0.03, min(p["cm_hi"], p["out_hi"]) - 0.03
        if not hi - lo > 0.25:
            return None, 0, 0, 0
        mid, half = (lo + hi) / 2, min((hi - lo) / 2, 0.4)
        lo, hi = mid - half, mid + half
        T = 15 / p["ugf"] + 4 * (hi - lo) / p["sr"]
        t = ["step", header({self.topo.flavor(e, m.group) for m in self.topo.mos}, corner, temp), self.subckt(),
             f"vdd vdd 0 {e.vdd}", ".option sparse"] + self._instance("a")
        t += ["vfb na oa 0", f"vpa pa 0 pulse({lo:.4f} {hi:.4f} {T/10:.4g} {T/1e4:.4g} {T/1e4:.4g} {T:.4g} 1)",
              ".control", "set filetype=binary", f"tran {T/1000:.4g} {2.1*T:.4g}", "write tr.raw v(oa) v(pa)",
              "quit", ".endc", ".end"]
        return "\n".join(t).replace(f"v(oa)={e.vout}", f"v(oa)={lo:.4f}", 1) + "\n", lo, hi, T


def _cross(x, y, level):
    """First x where falling y crosses level (log-log interpolation)."""
    k = np.nonzero((y[:-1] >= level) & (y[1:] < level))[0]
    if not len(k):
        return np.nan
    k = k[0]
    f = np.log(y[k] / level) / np.log(y[k] / y[k + 1])
    return x[k] * (x[k + 1] / x[k]) ** f


def _slope(t, v, lo, hi, shortest=0.0):
    """Slope of a rising edge between 20% and 50% of the step.

    Below 20% the input step couples straight through the gate capacitance. Above 50% the
    input pair is no longer fully switched, so the output settles instead of slewing.
    A rise quicker than `shortest` seconds is the input step itself, coupled through large input
    gates, so there is no slew rate to report.
    """
    a, b = lo + 0.2 * (hi - lo), lo + 0.5 * (hi - lo)
    top = np.maximum.accumulate(v)
    if top[-1] <= b:
        return np.nan
    dt = np.interp(b, top, t) - np.interp(a, top, t)
    return (b - a) / dt if dt > shortest else np.nan


def _edge(plot, names):
    """Swept voltage at which the first of the named devices leaves saturation."""
    x = next(v.real for k, v in plot.items() if "sweep" in k)
    m = np.min([plot[n + "[vds]"] * np.sign(plot[n + "[vds]"][0]) - np.abs(plot[n + "[vdsat]"]) for n in names], 0)
    bad = np.nonzero(m < 0)[0]
    if not len(bad):
        return x[-1]
    k = bad[0]
    return np.nan if k == 0 else x[k - 1] + (x[k] - x[k - 1]) * m[k - 1] / (m[k - 1] - m[k])


def simulate(d: Design, corner="tt", temp=27, ranges=True, step=True):
    """Run the testbenches and return measured values with the same keys as the prediction."""
    f = ngspice.run(d.deck(corner, temp), "verify", ["op.raw", "ac.raw", "nzo.raw", "nzc.raw"])
    op, ac = ngspice.read_raw(f / "op.raw")[0], ngspice.read_raw(f / "ac.raw")[0]
    no, nc = ngspice.read_raw(f / "nzo.raw")[0], ngspice.read_raw(f / "nzc.raw")[0]
    freq = ac["frequency"].real
    h = ac["v(oa)"]
    mag, ph = np.abs(h), np.degrees(np.unwrap(np.angle(h)))
    s = dict(gain=mag[0], gain_db=20 * np.log10(mag[0]))
    s["ugf"] = _cross(freq, mag, 1.0)
    s["f3db"] = _cross(freq, mag, mag[0] / np.sqrt(2))
    s["pm"] = 180 + np.interp(np.log(s["ugf"]), np.log(freq), ph) - round(ph[0] / 360) * 360
    s["cmrr_db"] = 20 * np.log10(mag[0] / abs(ac["v(ob)"][0]))
    s["psrr_db"] = 20 * np.log10(mag[0] / abs(ac["v(oc)"][0]))
    fn = no["frequency"].real
    # refer noise to the differential input. (ngspice's own inoise uses the gain from one input
    # pin only, which also contains half the common-mode gain.)
    vn = no["onoise_spectrum"].real / np.interp(np.log(fn), np.log(freq), mag)
    s["vn1k"], s["vn100k"] = (np.interp(np.log(x), np.log(fn), vn) for x in (1e3, 1e5))
    on = nc["onoise_spectrum"].real
    s["vnrms"] = np.sqrt(np.trapz(on ** 2 * fn, np.log(fn)))
    s["vos"] = float(op["v(nz)"][0] - op["v(pz)"][0])
    names = [m.name for m in d.topo.mos]
    dev = {}
    for j, n in enumerate(names):
        x = d._xm("z", j)
        dev[n] = {q: abs(float(op[f"{x}[{q}]"][0])) for q in ("id", "gm", "gds", "vgs", "vds", "vdsat", "vth")}
        dev[n]["gmid"] = dev[n]["gm"] / dev[n]["id"]
    s["idd"] = sum(dev[m.name]["id"] for m, t in zip(d.topo.mos, d.topo.term) if t[2] == "vdd" and m.name != d.topo.ref)
    s["power"] = s["idd"] * d.env.vdd
    s["satm"] = min(x["vds"] - x["vdsat"] for x in dev.values())
    keep = slice(None, None, 4)
    s["_curves"] = dict(f=freq[keep], mag=20 * np.log10(mag[keep]), ph=(ph - round(ph[0] / 360) * 360)[keep],
                        fn=fn[keep], vn=vn[keep])
    s["_dev"] = dev
    if ranges:
        try:
            r = ngspice.run(d.range_deck(corner, temp), "ranges", ["vcm_dn.raw", "vcm_up.raw", "vt_dn.raw", "vt_up.raw"])
            tail = [d._xm("a", j) for j, m in enumerate(d.topo.mos) if m.d == "tail"]
            inp = [d._xm("a", j) for j, m in enumerate(d.topo.mos) if m.group == "in" and m.d != "out"]
            out = [d._xm("a", j) for j, m in enumerate(d.topo.mos) if m.d == "out"]
            for key, file, n in (("cm_lo", "vcm_dn", tail + inp), ("cm_hi", "vcm_up", tail + inp),
                                 ("out_lo", "vt_dn", out), ("out_hi", "vt_up", out)):
                s[key] = _edge(ngspice.read_raw(r / f"{file}.raw")[0], n)
            s["swing"] = s["out_hi"] - s["out_lo"]
        except (ngspice.SpiceError, StopIteration, KeyError) as err:
            s["_note"] = f"Range sweep failed: {err}"
    if step:
        deck, lo, hi, T = d.step_deck(corner, temp)
        if deck:
            p = ngspice.read_raw(ngspice.run(deck, "step", ["tr.raw"]) / "tr.raw")[0]
            t, v = p["time"], p["v(oa)"]
            s["_step"] = dict(t=t[::3], v=v[::3], vin=p["v(pa)"][::3])
            half = 1.1 * T + T / 1e4
            up, down = (t > T / 10) & (t < half), t > half
            s["sr"] = np.fmin(_slope(t[up], v[up], lo, hi, T / 1000),               # slower edge that slews
                               _slope(t[down], -v[down], -hi, -lo, T / 1000))
    return s


def predicted_curves(d: Design, f):
    """Predicted Bode plot from the small-signal model."""
    G, C, term, cap, res = matrices(d)
    n = len(d.V) - 4
    A, b = np.empty((n, n), complex), np.empty((n, 3), complex)
    h = np.array([K.ac_point(G, C, n, 2 * np.pi * x, A, b) for x in f])
    return 20 * np.log10(np.abs(h)), np.degrees(np.unwrap(np.angle(h)))


def matrices(d):
    t = d.topo
    term = np.array([[t.ix[x] for x in q] for q in t.term], "i8")
    el = {"R": [], "C": [(4, 0, d.env.CL)]}
    for n, k, a, b in t.passives:
        el[k].append((t.ix[t._node(a)], t.ix[t._node(b)], 1 / d.value[n] if k == "R" else d.value[n]))
    res, cap = (np.array(el[k], float).reshape(-1, 3) for k in "RC")
    nn = len(d.V)
    G, C = np.empty((nn, nn)), np.empty((nn, nn))
    K.small_signal(d.op, term, d.nf * d.wf, res, cap, nn, G, C)
    return G, C, term, cap, res


def compare(d: Design, s: dict):
    """Predicted, hand-formula and simulated values, with the errors against simulation."""
    rows = []
    for key, label, unit, scale, how in METRICS:
        p, m, h = d.pred.get(key), s.get(key), d.hand.get(key)
        if m is None:
            m = np.nan
        err = (p - m) / scale if how == "diff" else 100 * (p / m - 1)
        herr = None if h is None else ((h - m) / scale if how == "diff" else 100 * (h / m - 1))
        rows.append(dict(key=key, label=label, unit=unit, pred=p / scale, sim=m / scale, err=err,
                         hand=None if h is None else h / scale, hand_err=herr,
                         err_unit=unit if how == "diff" else "%"))
    return rows
