"""The product is Evisay (formerly Assay). The old name is left only where it is kept on purpose: the database's own
object names, the migration files, the compatibility layer that still reads what Assay left on a machine, and text
that names the old name on purpose (marked "formerly Assay" or "old name")."""
import json
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# Names inside the database: renaming them gains nothing and would break a database an older version still uses.
DB_NAMES = ("assay_refuse_archived", "assay_archived_guard", "assay_check_archived", "assay_guards_bypassed",
            "assay_refuse_retired", "assay_retired_guard", "assay_meta", "assay.bypass_guards")
# Identifiers stored outside the database's schema that data written before the rename carries: still read.
STORED = ("assay-import:", "assay_network", "assay:pr-check", "assay:pr-questions", "assay:findings")
KEPT = DB_NAMES + STORED
# Files whose job is to know the old name: they read what Assay left behind, or tell people about the move.
COMPAT_FILES = ("plugin/evisay/compat.py", "plugin/evisay/paths.py", "plugin/evisay/policy/gates.yml",
                "plugin/evisay/launcher.py", "plugin/bin/evisay", "plugin/bin/evisay.cmd", "plugin/bin/evisay-setup",
                "docs/migrating-to-evisay.md", "plugin/tests/test_name.py",
                "plugin/tests/test_old_data.py")  # tests that what the old name wrote still reads
# Text that names the old name on purpose: a note, a pattern for both commands, a shell fallback to an old variable.
MARKERS = ("formerly Assay", "old name", "(?:evisay|assay)", "(?:EVISAY|ASSAY)", "${ASSAY_")


def read(path: str) -> str:
    return (REPO / path).read_text(encoding="utf-8")


def manifest(path: str) -> dict:
    return json.loads(read(path))


def tracked_hits() -> list[tuple[str, str]]:
    """(path, line) of every tracked text line that contains the old name, in any case, plus every tracked path
    that contains it."""
    out = subprocess.run(["git", "grep", "-I", "-n", "-i", "assay"], cwd=REPO, capture_output=True, text=True).stdout
    hits = []
    for row in out.splitlines():
        path, _num, text = row.split(":", 2)
        hits.append((path, text))
    names = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True).stdout.splitlines()
    hits += [(p, "<path>") for p in names if "assay" in p.lower()]
    return hits


def is_allowed(path: str, text: str) -> bool:
    if path.startswith("plugin/evisay/storage/migrations/"):
        return True
    if path in COMPAT_FILES:
        return True
    if any(m in text for m in MARKERS):
        return True
    rest = text
    for name in KEPT:
        rest = rest.replace(name, "")
    return "assay" not in rest.lower()


def test_no_old_name_is_left():
    hits = tracked_hits()
    left = [f"{p}: {t.strip()[:120]}" for p, t in hits if not is_allowed(p, t)]
    assert left == [], f"{len(left)} lines still say assay; first ones:\n" + "\n".join(left[:40])


def test_plugin_and_marketplace_are_evisay():
    assert manifest("plugin/.claude-plugin/plugin.json")["name"] == "evisay"
    market = manifest(".claude-plugin/marketplace.json")
    assert market["name"] == "evisay" and market["plugins"][0]["name"] == "evisay"
    pyproject = read("plugin/pyproject.toml")
    assert 'name = "evisay"' in pyproject and 'evisay = "evisay.cli:main"' in pyproject
    hooks = read("plugin/hooks/hooks.json")
    assert "/bin/evisay" in hooks and "/bin/assay" not in hooks


def test_the_database_keeps_its_own_names():
    migrations = (REPO / "plugin/evisay/storage/migrations")
    sql = "".join(p.read_text(encoding="utf-8") for p in sorted(migrations.glob("*.sql")))
    for name in DB_NAMES:
        assert name in sql, name
    code = "".join(p.read_text(encoding="utf-8") for p in (REPO / "plugin/evisay").rglob("*.py"))
    for wrong in ("evisay_refuse_archived", "evisay_guards_bypassed", "evisay_meta", "evisay_check_archived",
                  "evisay.bypass_guards"):  # the session setting the database's guard function reads
        assert wrong not in code and wrong not in sql, wrong
