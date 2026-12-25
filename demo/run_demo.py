"""Stage 5: size two OTAs from specs, from the first sweep to the ngspice check.

    python demo/run_demo.py

The 5T OTA specs follow a 180 nm example in Dr. Hesham Omran's Analog IC Design course (lecture 14).
The Miller OTA specs are my own. Results: demo/RESULTS.md and the netlists in demo/netlists/.
All design files, with testbenches, go to designs/.
"""
import shutil
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from mizan import explore, export, verify  # noqa: E402
from mizan.db import get_db  # noqa: E402
from mizan.topologies import TOPOLOGIES  # noqa: E402
from mizan.topologies.base import Env  # noqa: E402

SPECS = [("gain_db", ">=", 32), ("ugf", ">=", 5), ("pm", ">=", 70), ("idd", "<=", 20),
           ("cmrr_db", ">=", 70), ("cm_lo", "<=", 0.2), ("cm_hi", ">=", 1.1), ("satm", ">=", 30)]
MILLER = [("gain_db", ">=", 70), ("ugf", ">=", 10), ("pm", ">=", 60), ("sr", ">=", 8),
          ("cmrr_db", ">=", 70), ("swing", ">=", 1.4), ("vn100k", "<=", 150), ("satm", ">=", 50)]
NAMES = {"nfet": "standard", "pfet": "standard", "nfet_lvt": "low-VTH", "pfet_lvt": "low-VTH"}


def search(tid, env, specs, n=20000, rounds=2, goal="margin", extra=5000):
    """Random sweep, then two refinement rounds, then the design with the most margin."""
    db, topo = get_db(), TOPOLOGIES[tid]
    t = time.time()
    r = explore.sweep(topo, db, env, explore.sample(topo, db, env, {}, n))
    first = int(explore.passes(r, specs)[0].sum())
    for k in range(rounds):
        r = explore.concat([r, explore.sweep(topo, db, env, explore.refine(r, db, specs, {}, extra, seed=k + 5))])
    ok, alone = explore.passes(r, specs)
    return r, explore.pick(r, specs, goal), dict(first=first, passing=int(ok.sum()), total=len(ok),
                                                 valid=int(r.ok.sum()), alone=alone, seconds=time.time() - t)


def story(st):
    return (f"First sweep: {st['first']} designs met every spec. After two refinement rounds: "
            f"{st['passing']} of {st['total']} designs. Search time {st['seconds']:.0f} s.")


def main():
    out = ["# Demo results", "", "Written by `demo/run_demo.py`. All simulated numbers are from ngspice.", ""]

    # 1. Which transistor types can meet the specs at all?
    out += ["## Choosing the transistor types", "",
            "The example behind these specs used a 180 nm process with |VTH| near 0.45 V. The standard SKY130 PMOS has |VTH| near 1 V, "
            "so the type has to be chosen again. Each row is a separate search: 8,000 random designs and two "
            "refinement rounds of 4,000. \"Best\" is over all valid designs of that search, not in one design.", "",
            "| Input pair (PMOS) | Load (NMOS) | Best input range, high (V) | Best input range, low (V) | Best CMRR (dB) | Designs that meet every spec |",
            "|---|---|---|---|---|---|"]
    for a in ("pfet", "pfet_lvt"):
        for b in ("nfet", "nfet_lvt"):
            env = Env(vcm=0.5, vout=0.55, CL=5e-12, flavors={"in": a, "load": b})
            r, _, st = search("ota5t_p", env, SPECS, 8000, 2, extra=4000)
            best = {k: f(r[k][r.ok]) for k, f in (("cm_hi", np.nanmax), ("cm_lo", np.nanmin), ("cmrr_db", np.nanmax))}
            out.append(f"| {NAMES[a]} | {NAMES[b]} | {best['cm_hi']:.2f} (need 1.1) | {best['cm_lo']:.2f} (need 0.2) | "
                       f"{best['cmrr_db']:.0f} (need 70) | {st['passing']} |")
    out.append("")

    # 2. The full search and the ngspice check, for both circuits
    for name, tid, env, specs, text in (
        ("demo_5t_ota", "ota5t_p", Env(vcm=0.5, vout=0.55, CL=5e-12, flavors={"in": "pfet_lvt", "load": "nfet_lvt"}), SPECS,
         "Specs: 5 pF load, 20 uA, 32 dB, 5 MHz, 70 degrees, 70 dB CMRR, input range 0.2 to 1.1 V."),
        ("demo_miller_ota", "miller_n", Env(vcm=1.1, vout=0.9, CL=5e-12), MILLER,
         "Own example specs, for more gain and swing than one stage can give.")):
        r, i, st = search(tid, env, specs)
        if i is None:
            raise SystemExit(f"{name}: no design met every spec.")
        d = verify.Design(r, i)
        s = verify.simulate(d)
        note = text + " " + story(st)
        folder = export.save(d, name, s, specs, note=note)
        (HERE / "netlists").mkdir(exist_ok=True)
        shutil.copy(folder / "ota.spice", HERE / "netlists" / f"{name}.spice")
        md = export.report_md(d, s, specs, note).replace("\n## ", "\n### ").replace("# ", "## ", 1)
        out += [md, ""]
        print(name, st, "index", i)
        ss = {c: verify.simulate(d, c, ranges=False, step=False) for c in ("ss", "ff", "sf", "fs")}
        out += ["### Process corners (ngspice only)", "",
                "The search used the typical corner only, so nothing guarantees the specs at the other corners.", "",
                "| Corner | Gain (dB) | GBW (MHz) | Phase margin (deg) | Supply current (uA) | CMRR (dB) | Specs missed |",
                "|---|---|---|---|---|---|---|"]
        for c, x in {"tt": s, **ss}.items():
            shown = ("gain_db", "ugf", "pm", "idd", "cmrr_db")
            miss = [explore.METRICS[k][0] for k, op, v in specs if k in shown and
                    not (x[k] / explore.METRICS[k][2] >= v if op == ">=" else x[k] / explore.METRICS[k][2] <= v)]
            out.append(f"| {c} | {x['gain_db']:.1f} | {x['ugf']/1e6:.2f} | {x['pm']:.1f} | {x['idd']*1e6:.1f} | "
                       f"{x['cmrr_db']:.1f} | {', '.join(miss) or 'none of these five'} |")
        out.append("")
    (HERE / "RESULTS.md").write_text("\n".join(out))


if __name__ == "__main__":
    main()
