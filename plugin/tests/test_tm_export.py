"""The export decision (evisay/tm/export.py) and `evisay tm export-check`."""
from __future__ import annotations

from evisay.models import Step
from evisay.tm import export
from evisay.tm import settings as tm_settings


def sync(**over):
    """A sync config: the defaults, with `export` rows and `automated` keys replaced as given."""
    cfg = tm_settings.sync_config(None)
    cfg["export"] = {**cfg["export"], **over.pop("export", {})}
    cfg["automated"] = {**cfg["automated"], **over.pop("automated", {})}
    return cfg


def test_defaults_export_only_approved():
    cfg = sync()
    out = export.decide("approved", False, False, cfg)
    assert (out["export"], out["action"], out["status"]) == (True, "create", None)
    for state in ("draft", "needs_change", "obsolete"):
        out = export.decide(state, False, False, cfg)
        assert (out["export"], out["action"]) == (False, "skip")
    out = export.decide("approved", True, False, cfg)
    assert (out["export"], out["action"]) == (False, "skip")
    assert out["reason"] == "automated — automated tests are not exported by Settings"


def test_automated_is_a_gate_not_a_state():
    on = sync(export={"obsolete": "Deprecated"}, automated={"export": True})
    out = export.decide("obsolete", True, True, on)
    assert (out["action"], out["status"]) == ("update", "Deprecated")
    off = sync(export={"obsolete": "Deprecated"}, automated={"export": False})
    out = export.decide("obsolete", True, True, off)
    assert (out["action"], out["export"]) == ("leave", False)


def test_dont_export_published_is_left_alone():
    out = export.decide("obsolete", False, True, sync())
    assert out["action"] == "leave" and out["export"] is False
    assert out["reason"] == "obsolete — not exported by Settings; left as it is in the tool"


def test_mapped_obsolete_updates_published_only():
    cfg = sync(export={"obsolete": "Deprecated"})
    out = export.decide("obsolete", False, True, cfg)
    assert (out["action"], out["status"]) == ("update", "Deprecated")
    out = export.decide("obsolete", False, False, cfg)
    assert (out["action"], out["export"]) == ("skip", False)
    assert out["reason"] == "obsolete — never published as new work"


def test_set_automated_only_when_turned_on():
    out = export.decide("approved", True, False, sync(automated={"export": True}))
    assert out["export"] is True and out["set_automated"] is False
    out = export.decide("approved", True, False, sync(automated={"export": True, "set_on_export": True}))
    assert out["set_automated"] is True
    out = export.decide("approved", False, False, sync(automated={"export": True, "set_on_export": True}))
    assert out["set_automated"] is False


def test_state_of_precedence():
    base = {"marks": {"obsolete": False, "needs_change": None}, "approved_version": 1}
    assert export.state_of(base) == "approved"
    assert export.state_of({**base, "approved_version": None}) == "draft"
    assert export.state_of({**base, "marks": {"obsolete": False, "needs_change": {"note": "x"}}}) == "needs_change"
    assert export.state_of({**base, "marks": {"obsolete": True, "needs_change": {"note": "x"}}}) == "obsolete"


def test_draft_exported_when_mapped_uses_latest_draft(svc, project, run_cli):
    t = svc.draft_test("ACME", "One", "", [Step("Open", "Opened")], story_ref="ACME-1")
    svc.approve_test(t.key, 1)
    svc.revise_test(t.key, 1, title="One, again")  # v2 is a draft
    out = run_cli("tm", "export-check", t.key, "--project", "ACME")["tests"][0]
    assert (out["key"], out["state"], out["version"]) == (t.key, "approved", 1)
    run_cli("tm", "sync-set", "export.draft", "", "--project", "ACME")
    run_cli("tm", "sync-set", "export.approved", "null", "--project", "ACME")
    d = svc.draft_test("ACME", "Two", "", [Step("Open", "Opened")], story_ref="ACME-1")
    svc.revise_test(d.key, 1, title="Two, again")  # never approved: the latest draft is v2
    out = {o["key"]: o for o in run_cli("tm", "export-check", d.key, t.key, "--project", "ACME")["tests"]}
    assert (out[d.key]["state"], out[d.key]["export"], out[d.key]["version"]) == ("draft", True, 2)
    assert out[t.key]["export"] is False and out[t.key]["version"] == 1  # approved row is now "don't export"


def test_draft_only_test_with_needs_change_mark_is_a_draft(svc, project):
    t = svc.draft_test("ACME", "One", "", [Step("Open", "Opened")], story_ref="ACME-1")
    svc.mark_needs_change(t.key, "label changed")
    data = {**svc.get_test(t.key).to_dict(), "approved_version": None}
    assert export.state_of(data) == "draft"


def test_published_test_is_updated_or_left_by_its_row(svc, project, run_cli):
    v = run_cli("project", "show", "ACME")["project"]["settings_version"]
    run_cli("project", "set", "ACME", "test_management.tool", "testrail", "--base-version", v)
    t = svc.draft_test("ACME", "One", "", [Step("Open", "Opened")], story_ref="ACME-1")
    svc.approve_test(t.key, 1)
    check = lambda: run_cli("tm", "export-check", t.key, "--project", "ACME")["tests"][0]  # noqa: E731
    assert check()["action"] == "create"
    run_cli("tm", "link", "--project", "ACME", "--tool", "testrail", "--kind", "test", "--evisay", t.key,
            "--tool-key", "C1", "--version", 1)
    assert check()["action"] == "update"
    run_cli("tm", "sync-set", "export.approved", "null", "--project", "ACME")
    out = check()
    assert out["action"] == "leave" and "left as it is in the tool" in out["reason"]


def test_retired_test_is_obsolete(svc, project):
    approved = svc.draft_test("ACME", "One", "", [Step("Open", "Opened")], story_ref="ACME-1")
    svc.approve_test(approved.key, 1)
    svc.retire_test(approved.key, 1)  # newest version is `retired`; v1 stays approved
    drafted = svc.draft_test("ACME", "Two", "", [Step("Open", "Opened")], story_ref="ACME-1")
    svc.retire_test(drafted.key, 1)
    for key, approved_version in ((approved.key, 1), (drafted.key, None)):
        data = {**svc.get_test(key).to_dict(), "approved_version": approved_version}
        assert data["status"] == "retired" and export.state_of(data) == "obsolete"


def test_export_check_refuses_a_test_of_another_project(svc, project, run_cli):
    svc.create_project("OTHER", "Other", {})
    t = svc.draft_test("ACME", "One", "", [Step("Open", "Opened")], story_ref="ACME-1")
    err = run_cli("tm", "export-check", t.key, "--project", "OTHER", ok=False)["error"]
    assert t.key in err["message"] and "OTHER" in err["message"]


def test_published_draft_only_obsolete_test_updates_with_its_latest_version(svc, project, run_cli):
    v = run_cli("project", "show", "ACME")["project"]["settings_version"]
    run_cli("project", "set", "ACME", "test_management.tool", "testrail", "--base-version", v)
    run_cli("tm", "sync-set", "export.obsolete", "Deprecated", "--project", "ACME")
    t = svc.draft_test("ACME", "One", "", [Step("Open", "Opened")], story_ref="ACME-1")
    svc.mark_obsolete(t.key)
    run_cli("tm", "link", "--project", "ACME", "--tool", "testrail", "--kind", "test", "--evisay", t.key,
            "--tool-key", "C1", "--version", 1)
    out = run_cli("tm", "export-check", t.key, "--project", "ACME")["tests"][0]
    assert (out["state"], out["action"], out["status"]) == ("obsolete", "update", "Deprecated")
    assert out["version"] == 1  # never approved: the latest version
