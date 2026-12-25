"""The project is published, so it must not contain anything from one person's computer."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {"data", "designs", "__pycache__", ".git"}
PRIVATE = re.compile(rb"/" + rb"Users/|/" + rb"home/\w|[\w.+-]+@[\w-]+(\.[\w-]+)*\.[A-Za-z]{2,}\b")


def test_the_pattern_finds_what_it_should():
    for bad in (b"see /" + b"Users/someone/x", b"mail me" + b"@example.com"):
        assert PRIVATE.search(bad)
    assert not PRIVATE.search(b"save @m.x1.mfoo[id] and i(@m.xa.xm1.msky130_fd_pr__nfet_01v8[gm])")


def test_local_settings_are_not_published():
    """config.ini holds paths of this computer, so git must ignore it."""
    ignore = ROOT / ".gitignore"
    assert ignore.is_file() and "config.ini" in ignore.read_text().split()


def test_no_personal_paths_or_addresses():
    found = []
    for f in ROOT.rglob("*"):
        if not f.is_file() or f == ROOT / "config.ini" or SKIP & set(f.relative_to(ROOT).parts):
            continue
        if f.suffix in (".png", ".pdf", ".npy"):
            if PRIVATE.search(f.read_bytes()) and b"/" + b"Users/" in f.read_bytes():
                found.append(str(f.relative_to(ROOT)))
            continue
        for n, line in enumerate(f.read_bytes().splitlines(), 1):
            if PRIVATE.search(line):
                found.append(f"{f.relative_to(ROOT)}:{n}")
    assert not found, found
