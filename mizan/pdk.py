"""Where the SKY130 models are, and the smallest ngspice deck header that loads them.

The official `sky130.lib.spice` loads every device in the PDK, which takes more than
a minute in ngspice. A deck here needs only a few transistor files, so `header()`
includes just those. `tests/test_ngspice.py` checks the result against the full library.
"""
import json
import os
import re
from functools import lru_cache

from pathlib import Path

from .config import APP, pdk_dir

DATA = APP / "data"
TECH_NAME = "SKY130"
HAS_SIM = True      # ngspice can simulate designs in this technology


# Finger widths that are characterised (um). Every transistor is built from whole
# fingers of one of these widths; see README "Bins and width".
FINGERS = [1.0, 2.0, 5.0]

_L = [0.15, 0.18, 0.25, 0.35, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0]

DEVICES = {
    # key: label, SPICE model, polarity (+1 NMOS, -1 PMOS), lengths in um, flicker exponent
    "nfet":     dict(label="NMOS 1.8 V", short="NMOS", model="sky130_fd_pr__nfet_01v8", pol=1, L=_L),
    "pfet":     dict(label="PMOS 1.8 V", short="PMOS", model="sky130_fd_pr__pfet_01v8", pol=-1, L=_L),
    "nfet_lvt": dict(label="NMOS 1.8 V low-VTH", short="NMOS LVT", model="sky130_fd_pr__nfet_01v8_lvt", pol=1, L=_L),
    "pfet_lvt": dict(label="PMOS 1.8 V low-VTH", short="PMOS LVT", model="sky130_fd_pr__pfet_01v8_lvt", pol=-1,
                     L=[x for x in _L if x >= 0.35]),   # the PDK has no shorter model
}
CORNERS = ["tt", "ss", "ff", "sf", "fs"]   # in this PDK sf = NMOS fast, PMOS slow; fs = NMOS slow, PMOS fast
DIFF = 0.29   # length of a contacted source/drain diffusion (um), as in the PDK's xschem symbols

# Another technology: MIZAN_TECH is a folder with tech.json and its tables (db_tt.npy, db_tt.json).
# The tables can come from any simulator. Designs are then checked in that simulator, not here.
if os.environ.get("MIZAN_TECH"):
    DATA = Path(os.environ["MIZAN_TECH"]).expanduser()
    _t = json.loads((DATA / "tech.json").read_text())
    TECH_NAME, DEVICES, FINGERS, DIFF = _t["name"], _t["devices"], _t["fingers"], _t["diff"]
    CORNERS, HAS_SIM = ["tt"], False


@lru_cache(None)
def _corner_files(corner: str):
    text = (pdk_dir() / "libs.tech/ngspice/corners" / f"{corner}.spice").read_text()
    return re.findall(r'\.include\s+"[^"]*/([^"/]+)"', text)


def header(devices, corner="tt", temp=27) -> str:
    """Deck lines that load only the models of `devices`."""
    p = pdk_dir()
    spice = p / "libs.ref/sky130_fd_pr/spice"
    lines = [".option scale=1.0u", f".temp {temp}", ".param mc_mm_switch=0 mc_pr_switch=0",
             f'.include "{p}/libs.tech/ngspice/parameters/lod.spice"']
    for key in sorted(set(devices)):
        m = DEVICES[key]["model"]
        lines.append(f".param {m}__dlc_rotweak=0")
        for f in _corner_files(corner):
            if f.startswith(m + "__"):
                lines.append(f'.include "{spice}/{f}"')
    return "\n".join(lines) + "\n"


def drain_share(nf):
    """Drain area relative to unshared fingers, sum over nf fingers: int((nf+1)/2)/nf."""
    return ((nf + 1) // 2) / nf


def source_share(nf):
    return ((nf + 2) // 2) / nf


def geometry(wf, nf, L) -> str:
    """Instance parameters for nf fingers of width wf, with shared diffusions."""
    nf = int(nf)
    nd, ns = (nf + 1) // 2, (nf + 2) // 2
    return (f"w={wf*nf:.6g} l={L:.6g} nf={nf} ad={nd*wf*DIFF:.6g} as={ns*wf*DIFF:.6g} "
            f"pd={2*nd*(wf+DIFF):.6g} ps={2*ns*(wf+DIFF):.6g}")
