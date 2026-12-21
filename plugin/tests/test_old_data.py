"""What Assay (the old name) wrote keeps reading in Evisay, and Assay can still open what Evisay used: the database's
version, import ids, network evidence, a sync setting, PR-check comments, Docker machines and the shell forms of the
old command."""
import json

import pytest

from evisay import browser_sessions, ci, shell_forms
from evisay.storage import migrate
from evisay.tm import settings as tm_settings

ASSAY_SCHEMA = 42  # old name: the newest migration Assay 0.15.x knows


def test_the_first_schema_change_past_assay_is_the_cancelled_execution():
    """Decided 2026-12-17 (EVI-44): Evisay changes the database past what Assay 0.15 knows; the migration guide says
    going back works only until then. A new migration is a deliberate step: update this number with it.
    2026-12-18 (EVI-42): 0044, a test step's System Integration on recorded steps.
    2026-12-21: 0045, a test's automated property (not a mark)."""
    assert migrate.bundled_version() == ASSAY_SCHEMA + 3


def test_the_database_messages_name_the_evisay_command(svc):
    from evisay.errors import Invalid

    svc.create_project("ACME", "Acme", {})
    svc.archive_project("ACME", "done")
    with pytest.raises(Invalid) as e:
        svc.propose_area("ACME", "Checkout")
    assert "evisay project unarchive ACME" in e.value.message and "assay project" not in e.value.message


def test_import_ids_keep_the_seed_assay_used():
    from evisay.bundle import merge_plan

    source = open(merge_plan.__file__, encoding="utf-8").read()
    assert "md5('assay-import:'" in source and 'f"assay-import:{seed}"' in source  # old name: a stored identifier
    assert "evisay-import:" not in source


def test_network_evidence_written_by_assay_still_reads(tmp_path):
    from evisay import report
    from evisay.ui import queries

    old = {"assay_network": 1, "count": 1, "failed": 0, "requests": []}  # old name
    assert report.is_network_evidence(old) and queries.is_network_evidence(old)
    assert report.is_network_evidence({"evisay_network": 1, "requests": []})
    page = open(__import__("pathlib").Path(queries.__file__).parent / "static" / "pages-run.mjs").read()
    assert "assay_network" in page  # old name: the run page reads both


def test_a_sync_setting_saved_by_assay_still_validates():
    tm = {"tool": "testrail", "server": "uarlouski-testrail-mcp-server", "project": "1",
          "sync": {"direction": "from_tool", "source_of_truth": "assay"}}  # old name
    assert tm_settings.sync_config({"test_management": tm})["source_of_truth"] == "evisay"
    tm_settings.validate(tm)


def test_pr_check_comments_written_by_assay_are_found():
    import base64

    payload = base64.b64encode(json.dumps({"v": 1, "sha": "abc1234", "findings": [{"id": "D1"}]}).encode()).decode()
    old_review = (f"## Ready\n\n<!-- assay:findings {payload} -->\n<!-- assay:pr-check -->\n"  # old name
                  "<sub>reviewed abc1234</sub>")
    assert ci.is_review_comment(old_review) and ci.is_review_comment(f"x\n\n{ci.COMMENT_MARKER}\n")
    assert ci.is_questions_comment("Q1\n<!-- assay:pr-questions -->")  # old name
    found = ci.decode_findings(old_review)
    assert found["sha"] == "abc1234" and found["findings"] == [{"id": "D1"}]


def test_a_docker_machine_assay_started_is_stopped_or_reused(monkeypatch):
    calls = []

    def docker(*args, check=True):
        calls.append(args)
        if args[:1] == ("ps",):
            return "assay-m1\n" if "name=^assay-m1$" in " ".join(args) else ""  # old name: still running
        return ""

    monkeypatch.setattr(browser_sessions, "_docker", docker)
    monkeypatch.setattr(browser_sessions, "_wait_port", lambda port, timeout: None)
    monkeypatch.setattr(browser_sessions, "server_version", lambda image: "1.50.0")
    browser_sessions.ensure_container("m1", {"port": 9333, "image": "mcr.microsoft.com/playwright:v1.50.0-noble"})
    assert ("stop", "assay-m1") in calls  # old name: the old container is stopped before the new one starts
    browser_sessions.stop_container("m1")
    assert ("stop", "evisay-m1") in calls


@pytest.mark.parametrize("cmd", ["ASSAY test approve ACME-T1 --version 1", "/x/bin/Assay test approve ACME-T1",
                                 "ASSAY.CMD test approve ACME-T1",
                                 r"C:\Users\x\.claude\plugins\cache\assay\assay\0.15.0\bin\assay.cmd test approve ACME-T1"])  # old name
def test_the_old_command_in_any_case_or_windows_form_is_recognised(cmd):
    assert "assay test approve" in shell_forms.normalise(cmd)  # old name: the form the gate patterns match
    from test_hooks import SUB, bash, decide

    assert not decide(bash(cmd, **SUB)).allow  # and a subagent is refused it


def test_an_installed_package_without_its_source_folder_starts(monkeypatch):
    from evisay import plugin_config

    source = open(plugin_config.__file__, encoding="utf-8").read()
    assert 'metadata.distribution("evisay")' in source and 'distribution("evisay-qa")' not in source
