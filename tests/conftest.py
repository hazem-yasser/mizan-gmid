import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(scope="session")
def db():
    from mizan.db import get_db
    return get_db()


@pytest.fixture(scope="session")
def sweeps(db):
    """A small sweep of every circuit, shared by the tests."""
    from mizan import explore
    from mizan.server import default_env
    from mizan.topologies import TOPOLOGIES
    from mizan.topologies.base import Env
    out = {}
    for k, t in TOPOLOGIES.items():
        env = Env(**default_env(t))
        out[k] = explore.sweep(t, db, env, explore.sample(t, db, env, {}, 1000, seed=5))
    return out
