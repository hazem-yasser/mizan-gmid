"""Where the settings come from: environment variable, then config.ini, then the default."""
import configparser

import pytest

from mizan import config

NAMES = ("PDK_ROOT", "NGSPICE", "MIZAN_JOBS")


@pytest.fixture
def ini(tmp_path, monkeypatch):
    """Point the app at an empty settings place; returns a function that writes config.ini there."""
    for n in NAMES:
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setattr(config, "FILE", tmp_path / "config.ini")
    return (tmp_path / "config.ini").write_text


def fake_pdk(root):
    (root / "sky130A/libs.tech/ngspice").mkdir(parents=True)
    return root


def fake_program(path):
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


def test_defaults_without_a_file(ini, tmp_path, monkeypatch):
    fake_program(tmp_path / "ngspice")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert config.max_jobs() == 2
    assert config.ngspice_path() == str(tmp_path / "ngspice")        # the one on PATH
    with pytest.raises(FileNotFoundError, match="PDK_ROOT.*config.ini"):
        config.pdk_dir()


def test_file_then_environment(ini, tmp_path, monkeypatch):
    a, b = fake_pdk(tmp_path / "a"), fake_pdk(tmp_path / "b")
    p, q = fake_program(tmp_path / "ng_file"), fake_program(tmp_path / "ng_env")
    ini(f"[paths]\npdk_root = {a}\nngspice = {p}\n[limits]\njobs = 3\n")
    assert (config.pdk_dir(), config.ngspice_path(), config.max_jobs()) == (a / "sky130A", str(p), 3)
    for n, v in zip(NAMES, (b, q, 5)):
        monkeypatch.setenv(n, str(v))
    assert (config.pdk_dir(), config.ngspice_path(), config.max_jobs()) == (b / "sky130A", str(q), 5)


def test_pdk_root_may_be_the_sky130A_folder_itself(ini, tmp_path, monkeypatch):
    monkeypatch.setenv("PDK_ROOT", str(fake_pdk(tmp_path / "a") / "sky130A"))
    assert config.pdk_dir() == tmp_path / "a/sky130A"


def test_empty_values_and_missing_sections_fall_back(ini):
    ini("[paths]\npdk_root =\nngspice =\n")
    assert config.setting("NGSPICE", "paths", "ngspice", "ngspice") == "ngspice"
    assert config.max_jobs() == 2


def test_wrong_paths_give_a_readable_error(ini, tmp_path):
    ini(f"[paths]\npdk_root = {tmp_path}/nowhere\nngspice = {tmp_path}/no_such_program\n")
    with pytest.raises(FileNotFoundError, match="no_such_program.*NGSPICE.*config.ini"):
        config.ngspice_path()
    with pytest.raises(FileNotFoundError, match="nowhere.*PDK_ROOT.*config.ini"):
        config.pdk_dir()


def test_at_least_one_job(ini, monkeypatch):
    monkeypatch.setenv("MIZAN_JOBS", "0")
    assert config.max_jobs() == 1


def test_example_file_has_every_setting():
    c = configparser.ConfigParser()
    assert c.read(config.APP / "config.example.ini")
    assert {k for s in c.sections() for k in c[s]} == {"pdk_root", "ngspice", "jobs"}
    assert c["limits"]["jobs"] == "2"
