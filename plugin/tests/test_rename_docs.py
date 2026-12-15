"""After the rename (formerly Assay): install lines name the new marketplace, the migration note tells a teammate how
to move, and CI set up before the rename keeps its old variable names."""
import re
from pathlib import Path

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
                   "ASSAY_DATABASE_URL", "EVISAY_DATABASE_URL", "Azure Pipelines"):  # old name
        assert phrase in note, phrase
    assert "docs/migrating-to-evisay.md" in read("README.md")


def test_templates_read_old_variables():
    gitlab = read("ci-templates/gitlab/evisay-pr-check.yml")
    assert "${EVISAY_REF:-${ASSAY_REF:-main}}" in gitlab  # old name
    assert "$env:ASSAY_REF" in gitlab  # old name: the Windows job too
    action = read(".github/actions/pr-check/action.yml")
    assert "assay-ref:" in action and "inputs.assay-ref" in action  # old name: a workflow written before the rename


def test_the_ci_runner_adopts_old_variables_before_it_reads_any():
    from evisay import ci_runner

    env = {"ASSAY_DATABASE_URL": "postgresql://old", "EVISAY_ON_REPLY": "keep", "ASSAY_ON_REPLY": "resolve"}  # old name
    ci_runner.adopt_old_environment(env)
    assert env["EVISAY_DATABASE_URL"] == "postgresql://old" and env["EVISAY_ON_REPLY"] == "keep"
    source = read("plugin/evisay/ci_runner.py")
    body = source[source.index("def main("):]
    assert re.search(r"def main\([^)]*\)[^:]*:\n(\s+\"\"\".*?\"\"\"\n)?\s+adopt_old_environment\(", body, re.S)


def test_version():
    import evisay

    assert evisay.__version__ == "0.16.0"
    assert 'version = "0.16.0"' in read("plugin/pyproject.toml")
