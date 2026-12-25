"""The only place that starts ngspice: `run(deck)` for a folder of results, `read_raw(file)` to read them.

The program path and the job limit come from config.py. The limit holds over all running
copies of the app, and results are cached.
"""
import fcntl
import hashlib
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from .config import max_jobs, ngspice_path
from .pdk import DATA

MAX_JOBS = max_jobs()
RUNS = DATA / "runs"
SPICEINIT = ("set ngbehavior=hsa\nset skywaterpdk\nset ng_nomodcheck\n"
             "set num_threads=1\noption noinit\n")


class SpiceError(RuntimeError):
    pass


@contextmanager
def job_slot():
    """Wait for one of MAX_JOBS lock files, so the limit holds across processes too."""
    d = DATA / "locks"
    d.mkdir(parents=True, exist_ok=True)
    files = [open(d / f"slot{i}", "w") for i in range(MAX_JOBS)]
    try:
        while True:
            for f in files:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    continue
                yield
                return
            time.sleep(0.05)
    finally:
        for f in files:
            f.close()          # closing also releases the lock


def run(deck: str, name="run", outputs=(), timeout=300, keep=True) -> Path:
    """Run `deck` and return its folder. The same deck is never simulated twice.

    `outputs` are the files the deck must write; a missing one raises SpiceError.
    """
    key = hashlib.sha256((SPICEINIT + deck).encode()).hexdigest()[:16]
    folder = RUNS / f"{name}_{key}"
    if (folder / "done").exists() and all((folder / o).exists() for o in outputs):
        return folder
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".spiceinit").write_text(SPICEINIT)
    (folder / "deck.sp").write_text(deck)
    with job_slot():
        r = subprocess.run([ngspice_path(), "-b", "deck.sp"], cwd=folder, capture_output=True,
                           text=True, timeout=timeout)
    log = r.stdout + r.stderr
    (folder / "log.txt").write_text(log)
    missing = [o for o in outputs if not (folder / o).exists()]
    if missing or "aborted" in log:         # an aborted analysis can leave a stale plot behind
        errors = [x for x in log.splitlines() if any(w in x for w in ("rror", "could not", "not found", "aborted"))]
        raise SpiceError(f"ngspice failed (missing files: {missing or 'none'}): " + " | ".join(errors[:5]))
    (folder / "done").touch()
    return folder


def read_raw(path) -> list:
    """Read an ngspice binary raw file. Returns one {name: array} per plot."""
    blob = Path(path).read_bytes()
    plots, pos = [], 0
    while True:
        mark = blob.find(b"Binary:\n", pos)
        if mark < 0:
            return plots
        head = blob[pos:mark].decode("latin1").splitlines()
        pos = mark + 8
        info, names, in_vars = {}, [], False
        for line in head:
            if in_vars and line.startswith("\t"):
                name = line.split("\t")[2].lower()
                # ngspice wraps device values as i(@m...[id]) or v(@m...[vth]); unwrap them
                names.append(name[2:-1] if name[1:3] == "(@" else name)
            elif line.startswith("Variables:"):
                in_vars = True
            elif ":" in line:
                k, v = line.split(":", 1)
                info[k.strip()] = v.strip()
        nv, npt = int(info["No. Variables"]), int(info["No. Points"])
        cplx = "complex" in info.get("Flags", "")
        n = nv * npt * (2 if cplx else 1)
        a = np.frombuffer(blob, "<f8", n, pos)
        pos += 8 * n
        if cplx:
            a = a[0::2] + 1j * a[1::2]
        a = a.reshape(npt, nv)
        plots.append({"_name": info.get("Plotname", ""), **{k: a[:, i] for i, k in enumerate(names)}})
