"""Locations under the home folder: EVISAY_HOME, else ASSAY_HOME, else ~/.evisay — or ~/.assay (formerly Assay) when
that holds a machine's data and ~/.evisay does not. The old folder is used in place, never copied or moved: its local
database may be running from it."""
from __future__ import annotations

import os
from pathlib import Path


def _holds_data(folder: Path) -> bool:
    return (folder / "config.yml").exists() or (folder / "data").exists()


def _home() -> tuple[Path, bool]:
    """(home, is it the old name's)."""
    if os.environ.get("EVISAY_HOME"):
        return Path(os.environ["EVISAY_HOME"]).expanduser(), False
    if os.environ.get("ASSAY_HOME"):  # old name
        return Path(os.environ["ASSAY_HOME"]).expanduser(), True
    new, old = Path.home() / ".evisay", Path.home() / ".assay"  # old name
    if _holds_data(new):
        return new, False
    if old.exists():
        return old, True
    return new, False


def home() -> Path:
    return _home()[0]


def home_is_old() -> bool:
    """The home in use is the one Assay made (formerly Assay)."""
    return _home()[1]


def config_file() -> Path:
    return home() / "config.yml"


def secrets_file() -> Path:
    return home() / "secrets.yml"


IS_WINDOWS = os.name == "nt"


def venv_python() -> Path:
    """The venv's interpreter: Scripts/python.exe on Windows, bin/python elsewhere."""
    return venv_dir() / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")


def venv_dir() -> Path:
    return home() / "venv"


def pg_dir() -> Path:
    return home() / "data" / "pg"


def evidence_dir() -> Path:
    return home() / "data" / "evidence"


def tmp_dir() -> Path:
    return home() / "tmp"
def marker_file() -> Path:
    return home() / "state" / "active-agent.json"


def browser_state_dir() -> Path:
    """Saved browser sessions (Playwright storage state) per project, environment and role. Secrets."""
    return home() / "state" / "browser"


def ui_state_file() -> Path:
    """The running local UI's port, pid and instance id (mode 0600). Nothing secret: the login key is never stored."""
    return home() / "state" / "ui.json"


def agent_bindings_dir() -> Path:
    """One small file per bound subagent: its Claude id -> its agent run (mode 0600). Nothing secret."""
    return home() / "state" / "agents"


def exports_dir() -> Path:
    return home() / "exports"
