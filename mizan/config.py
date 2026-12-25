"""Settings that depend on the computer: where the PDK and ngspice are, and how many jobs may run.

An environment variable wins over `config.ini` in the project folder, which wins over the default.
See `config.example.ini`.
"""
import configparser
import os
import shutil
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
FILE = APP / "config.ini"


def setting(env, section, key, default=None, file=None):
    if os.environ.get(env):
        return os.environ[env]
    c = configparser.ConfigParser(interpolation=None)
    c.read(file or FILE)
    return c.get(section, key, fallback="").strip() or default


def pdk_dir() -> Path:
    """The sky130A folder. PDK_ROOT may be that folder or the one that holds it."""
    root = setting("PDK_ROOT", "paths", "pdk_root")
    for p in (Path(root).expanduser() / "sky130A", Path(root).expanduser()) if root else ():
        if (p / "libs.tech" / "ngspice").is_dir():
            return p
    raise FileNotFoundError("SKY130 models not found" + (f" in {root}" if root else "") +
                            ". Set PDK_ROOT, or pdk_root in config.ini, to the folder that contains sky130A.")


def ngspice_path() -> str:
    name = str(Path(setting("NGSPICE", "paths", "ngspice", "ngspice")).expanduser())
    found = shutil.which(name)
    if not found:
        raise FileNotFoundError(f"ngspice not found ({name}). Set NGSPICE, or ngspice in config.ini, to the program.")
    return found


def max_jobs() -> int:
    return max(1, int(setting("MIZAN_JOBS", "limits", "jobs", 2)))
