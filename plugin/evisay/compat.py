"""What Evisay keeps reading from its old name, Assay (formerly Assay), so a machine set up before the rename keeps
working without changes: the old data folder (paths.home), the old ASSAY_* variables (adopted here at every entry
point), and secret variables under the old prefix."""
from __future__ import annotations

import os

OLD_PREFIX = "ASSAY_"  # old name
NEW_PREFIX = "EVISAY_"
SECRET_PREFIXES = ("EVISAY_SECRET_", "ASSAY_SECRET_")  # old name: a child process gets neither


def adopt_old_environment(environ=None) -> None:
    """Copy every ASSAY_<NAME> variable to EVISAY_<NAME> where that is not set. Called first by every entry point
    (the command and the hooks), so all code below reads only EVISAY_* and child processes inherit both."""
    environ = os.environ if environ is None else environ
    for name, value in list(environ.items()):
        if name.startswith(OLD_PREFIX):
            new = NEW_PREFIX + name[len(OLD_PREFIX):]
            if new not in environ:
                environ[new] = value


def env(name: str, default: str | None = None, environ=None) -> str | None:
    """EVISAY_<name>, else ASSAY_<name> (old name), else `default`."""
    environ = os.environ if environ is None else environ
    return environ.get(NEW_PREFIX + name) or environ.get(OLD_PREFIX + name) or default


def is_secret_variable(name: str) -> bool:
    return name.startswith(SECRET_PREFIXES)
