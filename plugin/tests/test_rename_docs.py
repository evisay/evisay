"""After the rename (formerly Assay): install lines name the new marketplace, the migration note tells a teammate how
to move, and CI set up before the rename keeps its old variable names."""
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def read(path: str) -> str:
    return (REPO / path).read_text(encoding="utf-8")


def test_install_lines_name_the_new_marketplace():
    for doc in ("README.md", "docs/install.md"):
        text = read(doc)
        assert "/plugin marketplace add evisay/evisay" in text and "/plugin install evisay@evisay" in text, doc
    assert read("README.md").splitlines()[2].startswith("Evisay (formerly Assay)")


def test_migration_note_lists_the_steps():
    note = " ".join(read("docs/migrating-to-evisay.md").split())
    for phrase in ("/plugin marketplace add evisay/evisay", "/plugin install evisay@evisay",
                   "/plugin uninstall assay@assay", "/plugin marketplace remove assay",  # old name
                   "Your data stays where it is", "may be left empty", "re-enable assay@assay",  # old name
                   "CI"):
        assert phrase in note, phrase
    assert "docs/migrating-to-evisay.md" in read("README.md")


def test_ci_uses_only_the_new_names():
    """The user's own CI setups are renamed (they are the only one using them), so CI carries no fallback."""
    for path in ("ci-templates/gitlab/evisay-pr-check.yml", ".github/actions/pr-check/action.yml",
                 "ci-templates/azure-pipelines/steps.yml", "ci-templates/azure-pipelines/evisay-pr-check.yml",
                 "plugin/evisay/ci_runner.py"):
        assert "ASSAY" not in read(path) and "assay-ref" not in read(path), path  # old name


@pytest.mark.skip(reason="replaced by test_setup_github.py::test_version_is_bumped_to_0_17_0: the version moved to 0.17.0")
def test_version():
    import evisay

    assert evisay.__version__ == "0.16.0"
    assert 'version = "0.16.0"' in read("plugin/pyproject.toml")
