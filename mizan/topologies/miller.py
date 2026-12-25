"""Two-stage Miller OTA: a 5T first stage, then a common-source stage."""
import numpy as np

from .base import Group, Knob, Mos, Topology, gmid_knob, length_knob

PI2 = 2 * np.pi


class MillerOTA(Topology):
    key = "miller"
    name = "Two-stage Miller OTA"
    blurb = "Two gain stages with a Miller capacitor and nulling resistor. High gain, wide swing."
    groups = {"in": Group("Input pair", 1), "load": Group("Mirror load", -1),
              "drv": Group("Second-stage driver", -1), "tail": Group("Current sources", 1)}
    mos = [
        Mos("M1", "in", "x", "inn", "tail", own_well=True),
        Mos("M2", "in", "o1", "inp", "tail", own_well=True),
        Mos("M3", "load", "x", "x", "vdd"),
        Mos("M4", "load", "o1", "x", "vdd"),
        Mos("M5", "tail", "tail", "nb", "gnd"),
        Mos("M6", "drv", "out", "o1", "vdd"),
        Mos("M7", "tail", "out", "nb", "gnd"),
        Mos("MB", "tail", "nb", "nb", "gnd"),
    ]
    internal = ["x", "tail", "nb", "o1", "z"]
    passives = [("rz", "R", "o1", "z"), ("cc", "C", "z", "out")]
    knobs = [
        Knob("iss", "Tail current", "uA", 5, 40, 3, log=True, scale=1e-6),
        Knob("i2", "Second-stage current", "uA", 20, 200, 4, log=True, scale=1e-6),
        Knob("cc", "Miller capacitor", "pF", 0.5, 4, 4, log=True, scale=1e-12),
        Knob("rzk", "Rz x gm6 (1 = zero at infinity)", "x", 1, 1, 1),
        gmid_knob("gmid_in", "gm/ID input pair", "in", 8, 22, 3),
        length_knob("L_in", "L input pair", "in", 0.35, 2, 3),
        gmid_knob("gmid_load", "gm/ID mirror load", "load", 6, 16, 3),
        length_knob("L_load", "L mirror load", "load", 0.35, 2, 2),
        gmid_knob("gmid_drv", "gm/ID driver M6", "drv", 6, 18, 3),
        length_knob("L_drv", "L driver M6", "drv", 0.18, 1, 3),
        gmid_knob("gmid_tail", "gm/ID current sources", "tail", 8, 16, 2),
        length_knob("L_tail", "L current sources", "tail", 0.5, 2, 2),
    ]

    default_env = {"n": dict(vcm=1.1, vout=0.9),
                   "p": dict(vcm=0.5, vout=0.9, flavors={"in": "pfet_lvt", "tail": "pfet_lvt"})}
    draw = dict(
        w=[-1, 14], h=11, mos=dict(M1=(3, 6, -1), M2=(7, 6, 1), M3=(3, 2, 1), M4=(7, 2, -1), M5=(5, 8.6, -1),
                                   MB=(0, 8.6, 1), M6=(12, 2, -1), M7=(12, 8.6, -1)),
        wires=[[3, 0, 3, 1], [7, 0, 7, 1], [4, 2, 6, 2], [5, 2, 5, 3.4, 3, 3.4], [3, 3, 3, 5], [7, 3, 7, 5],
               [3, 7, 3, 7.4, 7, 7.4, 7, 7], [5, 7.4, 5, 7.6], [5, 9.6, 5, 11], [0, 9.6, 0, 11],
               [1, 8.6, 4, 8.6], [1, 8.6, 1, 7.3, 0, 7.3], [0, 6.6, 0, 7.6],
               [7, 4, 9, 4, 9, 2, 11, 2], [9, 4, 9, 4.8, 9.2, 4.8], [11.7, 4.8, 12, 4.8], [12, 0, 12, 1],
               [12, 3, 12, 7.6], [12, 9.6, 12, 11], [12, 4.8, 13, 4.8], [2.5, 8.6, 2.5, 10.4, 10.4, 10.4, 10.4, 8.6, 11, 8.6]],
        dots=[[5, 2], [3, 3.4], [5, 7.4], [0, 7.3], [1, 8.6], [7, 4], [9, 4], [12, 4.8], [2.5, 8.6]], r=[["rz", 9.2, 4.8, 10.6, 4.8]], c=[["cc", 10.6, 4.8, 11.7, 4.8]],
        labels=[[1.9, 6, "in-", "end"], [8.1, 6, "in+", "start"], [13.1, 4.8, "out", "start"], [0, 6.4, "Iref", "middle"]])

    def size(self, c):
        k = c.k
        i = k["iss"] / 2
        v3 = c.place(["M3", "M4"], k["gmid_load"], k["L_load"], i, c.diode("load", k["gmid_load"], k["L_load"]))
        vx = c.vdd - v3
        v1 = c.follower("in", k["gmid_in"], k["L_in"], c.vcm, vx, self.flip)
        vt = np.maximum(c.vcm - v1, 0.02)
        c.place(["M1", "M2"], k["gmid_in"], k["L_in"], i, np.maximum(vx - vt, 0.05), 0.0 if self.flip else vt)
        v6 = c.place(["M6"], k["gmid_drv"], k["L_drv"], k["i2"], c.vdd - c.vout)
        vb = c.mirror("MB", {"M5": k["iss"], "M7": k["i2"]}, k["gmid_tail"], k["L_tail"], c.env.iref)
        gm6 = k["gmid_drv"] * k["i2"]
        c.value = {"cc": k["cc"], "rz": np.maximum(k["rzk"] / gm6, 1.0)}
        o1 = c.vdd - v6
        c.start = {"x": vx, "tail": vt, "nb": vb, "o1": o1, "z": o1}

    def limits(self, o, x):
        m1, m3, m5, m6, m7 = (o[n] for n in ("M1", "M3", "M5", "M6", "M7"))
        cout = x["CL"] + sum(m["cdd"] + m["cjd"] for m in (m6, m7))
        return dict(cm_lo=m1["vgs"] + m5["vdsat"],
                    # M1's drain sits VGS3 below the supply, M2's drain sits VGS6 below it
                    cm_hi=x["vdd"] - np.maximum(m3["vgs"], m6["vgs"]) + m1["vgs"] - m1["vdsat"],
                    out_lo=m7["vdsat"], out_hi=x["vdd"] - m6["vdsat"],
                    # limited by the tail charging Cc, or by M7 sinking Cc and CL together
                    sr=np.minimum(m5["id"] / x["cc"], m7["id"] / (x["cc"] + cout)))

    def hand(self, o, x):
        m = o
        a1 = m["M1"]["gm"] / (m["M2"]["gds"] + m["M4"]["gds"])
        a2 = m["M6"]["gm"] / (m["M6"]["gds"] + m["M7"]["gds"])
        fu = m["M1"]["gm"] / (PI2 * x["cc"])
        p2 = m["M6"]["gm"] / (PI2 * x["CL"])
        return dict(gain_db=20 * np.log10(a1 * a2), ugf=fu, pm=90 - np.degrees(np.arctan(fu / p2)),
                    cmrr_db=20 * np.log10(a1 * 2 * m["M3"]["gm"] / m["M5"]["gds"]),
                    vnwhite=np.sqrt(2 * 1.657e-20 * (2 / 3) / m["M1"]["gm"] * (1 + m["M3"]["gm"] / m["M1"]["gm"])),
                    sr=m["M5"]["id"] / x["cc"])
