"""Five-transistor OTA: input pair, current-mirror load, tail current source."""
import numpy as np

from .base import Group, Mos, Topology, gmid_knob, length_knob, Knob

PI2 = 2 * np.pi


class OTA5T(Topology):
    key = "ota5t"
    name = "5T OTA"
    blurb = "One stage, no compensation. Moderate gain (30 to 45 dB), best power efficiency."
    groups = {"in": Group("Input pair", 1), "load": Group("Mirror load", -1), "tail": Group("Tail source", 1)}
    mos = [
        Mos("M1", "in", "x", "inp", "tail", own_well=True),
        Mos("M2", "in", "out", "inn", "tail", own_well=True),
        Mos("M3", "load", "x", "x", "vdd"),
        Mos("M4", "load", "out", "x", "vdd"),
        Mos("M5", "tail", "tail", "nb", "gnd"),
        Mos("MB", "tail", "nb", "nb", "gnd"),
    ]
    internal = ["x", "tail", "nb"]
    knobs = [
        Knob("iss", "Tail current", "uA", 5, 40, 4, log=True, scale=1e-6),
        gmid_knob("gmid_in", "gm/ID input pair", "in", 8, 24),
        length_knob("L_in", "L input pair", "in", 0.35, 2),
        gmid_knob("gmid_load", "gm/ID mirror load", "load", 6, 18, 4),
        length_knob("L_load", "L mirror load", "load", 0.35, 2),
        gmid_knob("gmid_tail", "gm/ID tail source", "tail", 8, 18, 3),
        length_knob("L_tail", "L tail source", "tail", 0.5, 2, 3),
    ]

    default_env = {"n": dict(vcm=1.1, vout=1.0),
                   "p": dict(vcm=0.5, vout=0.55, flavors={"in": "pfet_lvt", "load": "nfet_lvt"})}
    draw = dict(
        w=[-1, 10], h=11, mos=dict(M1=(3, 6, -1), M2=(7, 6, 1), M3=(3, 2, 1), M4=(7, 2, -1), M5=(5, 8.6, -1), MB=(0, 8.6, 1)),
        wires=[[3, 0, 3, 1], [7, 0, 7, 1], [4, 2, 6, 2], [5, 2, 5, 3.4, 3, 3.4], [3, 3, 3, 5], [7, 3, 7, 5],
               [3, 7, 3, 7.4, 7, 7.4, 7, 7], [5, 7.4, 5, 7.6], [5, 9.6, 5, 11], [0, 9.6, 0, 11],
               [1, 8.6, 4, 8.6], [1, 8.6, 1, 7.3, 0, 7.3], [0, 6.6, 0, 7.6],
               [7, 4, 9, 4]],
        dots=[[5, 2], [3, 3.4], [5, 7.4], [0, 7.3], [1, 8.6], [7, 4]],
        labels=[[1.9, 6, "in+", "end"], [8.1, 6, "in-", "start"], [9.1, 4, "out", "start"], [0, 6.4, "Iref", "middle"]])

    def size(self, c):
        k = c.k
        i = k["iss"] / 2
        v3 = c.place(["M3", "M4"], k["gmid_load"], k["L_load"], i, c.diode("load", k["gmid_load"], k["L_load"]))
        vx = c.vdd - v3
        v1 = c.follower("in", k["gmid_in"], k["L_in"], c.vcm, vx, self.flip)
        vt = np.maximum(c.vcm - v1, 0.02)
        c.place(["M1", "M2"], k["gmid_in"], k["L_in"], i, np.maximum(vx - vt, 0.05), 0.0 if self.flip else vt)
        vb = c.mirror("MB", {"M5": k["iss"]}, k["gmid_tail"], k["L_tail"], c.env.iref)
        c.start = {"x": vx, "tail": vt, "nb": vb}

    def limits(self, o, x):
        m1, m2, m3, m4, m5 = (o[f"M{i}"] for i in range(1, 6))
        # As a buffer the tail current also has to charge the gate of an input device, not only CL.
        cout = m2["cdd"] + m2["cjd"] + m4["cdd"] + m4["cjd"] + m2["cgg"]
        return dict(cm_lo=m1["vgs"] + m5["vdsat"],
                    cm_hi=x["vdd"] - m3["vgs"] + m1["vgs"] - m1["vdsat"],
                    out_lo=x["vcm"] - m2["vgs"] + m2["vdsat"], out_hi=x["vdd"] - m4["vdsat"],
                    sr=m5["id"] / (x["CL"] + cout))

    def hand(self, o, x):
        m1, m2, m3, m4, m5 = (o[f"M{i}"] for i in range(1, 6))
        gain = m1["gm"] / (m2["gds"] + m4["gds"])
        fu = m1["gm"] / (PI2 * x["CL"])
        fm = m3["gm"] / (PI2 * (m3["cgg"] + m4["cgg"]))          # mirror pole; its zero is at 2*fm
        return dict(gain_db=20 * np.log10(gain), ugf=fu,
                    pm=90 - np.degrees(np.arctan(fu / fm) - np.arctan(fu / 2 / fm)),
                    cmrr_db=20 * np.log10(gain * 2 * m3["gm"] / m5["gds"]),
                    vnwhite=np.sqrt(2 * 1.657e-20 * (2 / 3) / m1["gm"] * (1 + m3["gm"] / m1["gm"])),
                    sr=m5["id"] / x["CL"])
