"""Write a chosen design to disk: netlist, testbench, sizes and the error report."""
import json
import re
from pathlib import Path

from .pdk import APP
from .verify import compare


def fmt(v, digits=4):
    return "-" if v is None or v != v else f"{v:.{digits}g}"


def report_md(d, sim=None, specs=(), note=""):
    """Plain Markdown report for one design."""
    from .explore import METRICS
    e = d.env
    t = [f"# {d.topo.title}", ""]
    if note:
        t += [note, ""]
    t += [f"Conditions: VDD = {e.vdd} V, input common mode = {e.vcm} V, output = {e.vout} V, "
          f"CL = {e.CL*1e12:g} pF, reference current = {e.iref*1e6:g} uA, typical corner, 27 C.", "",
          "## Sizes", "", "| Device | Role | Type | Fingers x width (um) | L (um) | ID (uA) | gm/ID | gm/gds | VDS - VDSAT (mV) |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in d.table():
        t.append(f"| {r['name']} | {r['role']} | {r['dev']} | {r['nf']} x {r['wf']:g} | {r['L']:g} | "
                 f"{r['id']*1e6:.2f} | {r['gmid']:.1f} | {r['av']:.0f} | {(r['vds']-r['vdsat'])*1e3:.0f} |")
    for n, kind, *_ in d.topo.passives:
        size = f"{d.value[n]*1e12:.2f} pF" if kind == "C" else f"{d.value[n]:.0f} ohm"
        t.append(f"| {n} | {'capacitor' if kind == 'C' else 'resistor'} | ideal | {size} | | | | | |")
    if sim:
        rows = compare(d, sim)
        if specs:
            t += ["", "## Specs", "", "| Spec | Target | Predicted | Simulated | Met in simulation |", "|---|---|---|---|---|"]
            for key, op, val in specs:
                label, unit, scale, *_ = METRICS[key]
                base = "vos" if key == "vos_abs" else key
                p = d.pred[key] / scale
                m = sim.get(base)
                m = None if m is None else (abs(m) if key == "vos_abs" else m) / scale
                met = "not simulated" if m is None or m != m else "yes" if (m >= val if op == ">=" else m <= val) else "**no**"
                t.append(f"| {label} | {op} {val:g} {unit} | {fmt(p)} | {fmt(m)} | {met} |")
        t += ["", "## Predicted against simulated", "",
              "| Quantity | Unit | Predicted | ngspice | Error | Hand formula | Hand error |", "|---|---|---|---|---|---|---|"]
        for r in rows:
            u = r["err_unit"]
            t.append(f"| {r['label']} | {r['unit']} | {fmt(r['pred'])} | {fmt(r['sim'])} | "
                     f"{'-' if r['err'] != r['err'] else format(r['err'], '+.2f') + ' ' + u} | {fmt(r['hand'])} | "
                     f"{'-' if r['hand_err'] is None or r['hand_err'] != r['hand_err'] else format(r['hand_err'], '+.1f') + ' ' + u} |")
    return "\n".join(t) + "\n"


def save(d, name, sim=None, specs=(), root=None, note=""):
    """Save netlist, testbench, JSON and report in designs/<name>/."""
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "design"
    f = Path(root or APP / "designs") / name
    f.mkdir(parents=True, exist_ok=True)
    (f / "ota.spice").write_text(d.subckt())
    (f / "testbench.sp").write_text(d.deck())
    (f / "report.md").write_text(report_md(d, sim, specs, note))
    (f / "design.json").write_text(json.dumps(dict(
        topology=d.topo.id, knobs=d.knobs, devices=d.table(), passives=d.value, env=vars(d.env),
        predicted=d.pred, simulated={k: float(v) for k, v in (sim or {}).items() if k[0] != "_"}), indent=1))
    return f
