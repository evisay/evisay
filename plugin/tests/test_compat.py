"""Evisay finds what Assay (its old name) left on a machine: the data folder in place, the old ASSAY_* variables, and
browser-login secret names written under the old prefix."""
import os
from pathlib import Path

import pytest

from evisay import compat, paths


@pytest.fixture(autouse=True)
def restore_environment():
    """Adopting old variables writes EVISAY_* straight into os.environ: put it back as it was after each test."""
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture
def tmp_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    for name in ("EVISAY_HOME", "ASSAY_HOME"):  # old name
        monkeypatch.delenv(name, raising=False)
    return home


def test_home_order(tmp_home):
    assert paths.home() == tmp_home / ".evisay" and not paths.home_is_old()  # nothing anywhere: a new install
    (tmp_home / ".assay").mkdir()                                            # old name
    assert paths.home() == tmp_home / ".assay" and paths.home_is_old()       # old name
    (tmp_home / ".evisay" / "data").mkdir(parents=True)
    assert paths.home() == tmp_home / ".evisay" and not paths.home_is_old()


def test_an_empty_new_home_does_not_hide_the_old_one(tmp_home):
    (tmp_home / ".assay" / "data").mkdir(parents=True)                       # old name
    (tmp_home / ".evisay").mkdir()  # created by hand, or by a first start that failed
    assert paths.home() == tmp_home / ".assay"                               # old name
    (tmp_home / ".evisay" / "config.yml").write_text("{}")
    assert paths.home() == tmp_home / ".evisay"


def test_variables_win_in_order(tmp_home, monkeypatch):
    (tmp_home / ".evisay" / "data").mkdir(parents=True)
    monkeypatch.setenv("ASSAY_HOME", str(tmp_home / "old"))                  # old name
    assert paths.home() == tmp_home / "old" and paths.home_is_old()
    monkeypatch.setenv("EVISAY_HOME", str(tmp_home / "new"))
    assert paths.home() == tmp_home / "new" and not paths.home_is_old()


def test_old_variables_are_read():
    env = {"ASSAY_DATABASE_URL": "postgresql://old", "ASSAY_SECRET_ACME_PASSWORD": "p", "OTHER": "x"}  # old name
    compat.adopt_old_environment(env)
    assert env["EVISAY_DATABASE_URL"] == "postgresql://old" and env["EVISAY_SECRET_ACME_PASSWORD"] == "p"
    env = {"ASSAY_DATABASE_URL": "postgresql://old", "EVISAY_DATABASE_URL": "postgresql://new"}  # old name
    compat.adopt_old_environment(env)
    assert env["EVISAY_DATABASE_URL"] == "postgresql://new"  # a new variable is never overwritten
    assert compat.env("DATABASE_URL", environ={"ASSAY_DATABASE_URL": "a"}) == "a"  # old name
    assert compat.env("DATABASE_URL", environ={}) is None


def test_every_entry_point_adopts_the_old_variables(run_cli, monkeypatch):
    monkeypatch.delenv("EVISAY_CI", raising=False)
    monkeypatch.setenv("ASSAY_CI", "1")  # old name
    run_cli("project", "list")
    assert os.environ.get("EVISAY_CI") == "1"


def test_secret_names_both_prefixes(tmp_home, monkeypatch):
    from evisay import config

    monkeypatch.setenv("ASSAY_SECRET_ACME_PASSWORD", "from-old-name")  # old name
    compat.adopt_old_environment(os.environ)
    assert config.secret("acme.password") == "from-old-name"


def test_secrets_file_with_old_names_is_rewritten(tmp_home, monkeypatch):
    from evisay import config, hooks, mcp_secrets

    old = tmp_home / ".assay"  # old name
    old.mkdir()
    config.set_secret("acme.password", "s3cret")
    mcp_secrets.path().parent.mkdir(parents=True, exist_ok=True)
    mcp_secrets.path().write_text("ASSAY_SECRET_ACME_PASSWORD=s3cret\n")  # old name
    hooks.refresh_mcp_secrets()
    text = mcp_secrets.path().read_text()
    assert "ASSAY_SECRET_" not in text  # old name
    assert "EVISAY_SECRET_ACME_PASSWORD=" in text and "s3cret" in text  # rewritten under the new name, not emptied


def test_child_processes_get_no_secret_under_either_prefix(monkeypatch):
    from evisay import secret_inject

    env = secret_inject.environment_without_secrets(
        {"PATH": "/bin", "EVISAY_SECRET_A": "1", "ASSAY_SECRET_B": "2"})  # old name
    assert env == {"PATH": "/bin"}
