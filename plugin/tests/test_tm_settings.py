"""The project's test_management setting (Task 6): validation, defaults, `evisay project set`, and the setup step text."""
from __future__ import annotations

from pathlib import Path

import pytest

from evisay import integrations
from evisay.errors import Invalid
from evisay.tm import settings

DEFAULTS = {"passed": ["final_screenshot"], "failed": ["step_screenshots", "video", "console", "network", "a11y"]}


def test_defaults_equal_the_writers():
    from evisay.tm import results

    assert settings.EVIDENCE_DEFAULT == results.EVIDENCE_DEFAULT  # the old words; stored as kinds:
    assert settings.evidence_kinds(results.EVIDENCE_DEFAULT) == DEFAULTS


def test_valid_setting_fills_evidence_defaults():
    out = settings.validate({"tool": "xray-cloud", "server": "xray-cloud-plugin", "project": "QA",
                             "evidence": {"video": "never"}})
    assert out["evidence"] == {"passed": ["final_screenshot"], "failed": ["step_screenshots", "console", "network", "a11y"]}
    assert settings.validate({"tool": "testrail"})["evidence"] == DEFAULTS


@pytest.mark.parametrize("bad", [
    {"tool": "xray"}, {"tool": "Zephyr"}, {"tool": "jira"}, {"server": "xray-cloud-plugin"},
    {"tool": "testrail", "server": "xray-cloud-plugin"}, {"project": ""}, {"folder_root": 3},
    {"evidence": {"passed": "all"}}, {"evidence": {"failed": "steps"}}, {"evidence": {"video": "always"}},
    {"evidence": {"colour": "x"}}, {"statuses": {"pass": ""}}, {"statuses": {"skip": "X"}}, {"statuses": {"fail": 3}},
    {"bogus": 1}, "xray",
])
def test_invalid_settings_refused(bad):
    with pytest.raises(Invalid):
        settings.validate(bad)


def test_complete_requires_tool_server_project():
    with pytest.raises(Invalid):
        settings.validate({"tool": "testrail"}, complete=True)


def test_custom_server_accepted_for_its_tool(qa_home):
    integrations.save_custom("test_management", "xray-cloud", "my-xray", {"list_projects": "get_projects"})
    assert settings.validate({"tool": "xray-cloud", "server": "my-xray"})["server"] == "my-xray"
    with pytest.raises(Invalid):
        settings.validate({"tool": "testrail", "server": "my-xray"})


def test_resolve_none_when_unset():
    assert settings.resolve({}) is None and settings.resolve({"test_management": None}) is None


def _set(run_cli, version, path, value, ok=True):
    out = run_cli("project", "set", "ACME", path, value, "--base-version", version, ok=ok)
    return out["project"]["settings_version"] if ok else version


def test_project_set_validates(run_cli, svc):
    svc.create_project("ACME", "Acme", {})
    v = run_cli("project", "show", "ACME")["project"]["settings_version"]
    v = _set(run_cli, v, "test_management.tool", "testrail")
    _set(run_cli, v, "test_management.server", "xray-cloud-plugin", ok=False)
    _set(run_cli, v, "test_management.evidence.failed", "steps", ok=False)
    _set(run_cli, v, "test_management.tool", "jira", ok=False)
    v = _set(run_cli, v, "test_management.evidence.video", "never")
    shown = run_cli("project", "show", "ACME")["project"]["settings"]["test_management"]
    assert shown == {"tool": "testrail", "evidence": {"passed": ["final_screenshot"], "failed": ["step_screenshots", "console", "network", "a11y"]}}
    v = _set(run_cli, v, "test_management.server", "testrail-official")
    _set(run_cli, v, "test_management.tool", "xray-cloud", ok=False)  # would leave an unknown server
    _set(run_cli, v, "tracker.base_url", "https://x.example")  # other settings are unaffected


def test_project_set_keeps_none_as_text_and_null_clears(run_cli, svc):
    svc.create_project("ACME", "Acme", {})
    v = run_cli("project", "show", "ACME")["project"]["settings_version"]
    v = _set(run_cli, v, "test_management.tool", "xray-cloud")
    v = _set(run_cli, v, "test_management.evidence.passed", "none")
    v = _set(run_cli, v, "test_management.project", "123")
    shown = run_cli("project", "show", "ACME")["project"]["settings"]["test_management"]
    assert shown["evidence"]["passed"] == [] and shown["project"] == "123"  # "none" stays a word, stored as no kinds
    v = _set(run_cli, v, "test_management.project", "null")
    assert "project" not in run_cli("project", "show", "ACME")["project"]["settings"]["test_management"]
    v = _set(run_cli, v, "test_management.statuses", '{"fail": "FAILED_X"}')
    assert settings.resolve(run_cli("project", "show", "ACME")["project"]["settings"])["statuses"] == {"fail": "FAILED_X"}


def _skill() -> str:
    return (Path(__file__).resolve().parent.parent / "skills" / "setup" / "SKILL.md").read_text(encoding="utf-8")


def test_setup_maps_a_known_server_like_other():
    """A detected `known` server (unverified catalog map) is explored and mapped like Other, under its configured
    name; the model checks the name-based proposal against the schemas before the user approves."""
    flat = " ".join(_skill().split())
    for phrase in ("A `recommended` server is used as it is", "A `known` server is recognised but its catalog map is "
                   "not verified", "explore and map it exactly as in step 4", "under its configured name",
                   "check it against the schemas", "Save it only after the user's approval, under the server's "
                   "configured name"):
        assert phrase in flat, phrase


def test_setup_skill_has_test_management_step():
    text = _skill()
    assert "**Test management" in text
    step = text.split("**Test management")[1].split("\n## ")[0]
    for phrase in ("Which test-management tool does your team use?", "Xray (Cloud)", "TestRail", "Allure TestOps", "None",
                   "Other", "evisay integrations detect", "recommended", "install", "alternatives",
                   "evisay integrations map-other", "approval", "evisay integrations save-custom", "--verified",
                   "list_projects", "evisay project set KEY test_management.tool", "test_management.server",
                   "test_management.project", "test_management.evidence", "test_management.statuses",
                   "no file upload: results without evidence", "tests ✓ sets ✓ plans ✓ executions ✓ evidence ✓",
                   "path", "file_path", "filepath"):
        assert phrase in step, phrase


def test_setup_other_tool_flow():
    """Other: a tool outside the catalog. The name comes first, then the server mapping saved under that tool, then
    the status names (read from the server when it has a plainly-read status tool, else asked), then the check."""
    flat = " ".join(_skill().split())
    order = ["ask for a short lowercase name for the tool", "evisay integrations save-custom --tool <name> --server <server name>",
             "a plainly-read status tool", "otherwise ask the user",
             "`test_management.statuses.pass`, `test_management.statuses.fail` and `test_management.statuses.blocked` "
             "are required"]
    for phrase in order:
        assert phrase in flat, phrase
    assert [flat.index(p) for p in order] == sorted(flat.index(p) for p in order)


def test_setup_reuses_the_projects_other_tool_name():
    flat = " ".join(_skill().split())
    assert ("When the project already has a `test_management.tool` that is not a catalog tool, reuse that name and "
            "its `test_management.server`") in flat


@pytest.mark.parametrize("old, kinds", [
    ({"passed": "final", "failed": "full", "video": "failed"},
     {"passed": ["final_screenshot"], "failed": ["step_screenshots", "video", "console", "network", "a11y"]}),
    ({"passed": "steps", "failed": "screenshots", "video": "never"},
     {"passed": ["step_screenshots"], "failed": ["step_screenshots"]}),
    ({"passed": "none", "failed": "none", "video": "all"}, {"passed": [], "failed": []}),  # none: nothing, no video
    ({"passed": "final", "video": "all"},
     {"passed": ["final_screenshot", "video"], "failed": ["step_screenshots", "video", "console", "network", "a11y"]}),
    (None, {"passed": ["final_screenshot"], "failed": ["step_screenshots", "video", "console", "network", "a11y"]}),
    ({"passed": ["video", "final_screenshot"], "failed": "none"}, {"passed": ["final_screenshot", "video"], "failed": []}),
])
def test_old_evidence_reads_as_kinds(old, kinds):
    assert settings.evidence_kinds(old) == kinds


def test_new_evidence_is_checked():
    settings.validate({"evidence": {"passed": ["video"], "failed": []}})
    with pytest.raises(Invalid, match="unknown evidence kind 'gif'"):
        settings.validate({"evidence": {"passed": ["gif"]}})


def test_evidence_is_stored_as_kinds():
    out = settings.validate({"evidence": {"passed": "final"}})
    assert out["evidence"] == {"passed": ["final_screenshot"],
                               "failed": ["step_screenshots", "video", "console", "network", "a11y"]}


def test_cli_takes_a_comma_list_of_kinds():
    assert settings.coerce_value("test_management.evidence.passed", "final_screenshot,video") == \
        ["final_screenshot", "video"]
    assert settings.coerce_value("test_management.evidence.failed", "full") == "full"


def test_video_word_is_refused_once_verdicts_are_lists():
    """Review I5: evidence.video does nothing to lists, so it is refused there with what to use instead."""
    with pytest.raises(Invalid, match="test_management.evidence.failed"):
        settings.validate({"evidence": {"passed": ["final_screenshot"], "failed": ["video"], "video": "never"}})
    settings.validate({"evidence": {"passed": "final", "video": "never"}})  # the old form still takes it


def test_setup_check_says_when_the_project_is_missing(monkeypatch):
    """Review I4: a tool and server without the tool's project is not ready to publish, and the line says so."""
    monkeypatch.setattr(integrations, "detect", lambda category: [])
    line = integrations.status_line({"tool": "testrail", "server": "uarlouski-testrail-mcp-server"})
    assert "project not set" in line


def _sync(**sync):
    return {"test_management": {"tool": "testrail", "sync": sync}}


def test_old_sync_settings_get_defaults():
    cfg = settings.sync_config({"test_management": {"tool": "testrail", "sync": {"enabled": True}}})
    assert cfg["export"] == settings.SYNC_DEFAULTS["export"]
    assert cfg["export"] == {"approved": "", "needs_change": None, "draft": None, "obsolete": None}
    assert cfg["automated"]["export"] is False and cfg["automated"]["set_on_export"] is False
    assert cfg["automated"] == {"field": None, "values": [], "export": False, "set_on_export": False}


def test_export_rows_checked():
    assert settings.sync_config(_sync(export={"draft": "Draft"}))["export"]["draft"] == "Draft"
    with pytest.raises(Invalid, match="approved, needs_change, draft, obsolete"):
        settings.sync_config(_sync(export={"retired": None}))
    for bad in ({"automated": None}, {"draft": 3}, {"draft": True}):
        with pytest.raises(Invalid):
            settings.sync_config(_sync(export=bad))
    with pytest.raises(Invalid):
        settings.sync_config(_sync(export=["draft"]))
    with pytest.raises(Invalid):
        settings.sync_config(_sync(export={"draft": "   "}))  # a blank status name is no status ("" stays: keep it)
    assert settings.sync_config(_sync(export={"draft": ""}))["export"]["draft"] == ""


def test_sync_config_does_not_share_the_defaults():
    cfg = settings.sync_config(None)
    cfg["automated"]["values"].append("x")
    cfg["scopes"].append("/x")
    cfg["statuses"]["a"] = "ready"
    fresh = settings.sync_config(None)
    assert (fresh["automated"]["values"], fresh["scopes"], fresh["statuses"]) == ([], [], {})
    given = {"test_management": {"sync": {"automated": {"field": "f", "values": ["A"]}}}}
    settings.sync_config(given)["automated"]["values"].append("B")
    assert given["test_management"]["sync"]["automated"]["values"] == ["A"]


def test_partial_export_keeps_other_defaults():
    export = settings.sync_config(_sync(export={"obsolete": "Deprecated"}))["export"]
    assert (export["approved"], export["obsolete"], export["draft"], export["needs_change"]) == \
        ("", "Deprecated", None, None)
    # an explicit null on a row whose default is not null stays null
    assert settings.sync_config(_sync(export={"approved": None}))["export"]["approved"] is None
    # a partial automated mapping keeps the other defaults
    auto = settings.sync_config(_sync(automated={"field": "custom_automation_type"}))["automated"]
    assert auto == {"field": "custom_automation_type", "values": [], "export": False, "set_on_export": False}


def test_automated_rule_checked():
    for bad in ({"values": "Automated"}, {"set_on_export": "yes"}, {"export": "true"}, {"field": ""}, {"field": 3},
                {"values": ["a", ""]}, {"kind": "x"}):
        with pytest.raises(Invalid):
            settings.sync_config(_sync(automated=bad))
    with pytest.raises(Invalid, match="field, values, export, set_on_export"):
        settings.sync_config(_sync(automated={"kind": "x"}))
    ok = settings.sync_config(_sync(automated={"field": "f", "values": ["Automated"], "export": True,
                                               "set_on_export": True}))["automated"]
    assert ok["values"] == ["Automated"] and ok["export"] is True


def test_sync_set_export_null_and_values_json():
    path = "test_management.sync."
    assert settings.coerce_value(path + "export.draft", "null") is None
    assert settings.coerce_value(path + "export.obsolete", "Deprecated") == "Deprecated"
    assert settings.coerce_value(path + "automated.values", '["Automated","2"]') == ["Automated", "2"]
    assert settings.coerce_value(path + "automated.export", "true") is True
    assert settings.coerce_value(path + "automated.set_on_export", "false") is False
    assert settings.coerce_value(path + "automated.field", "null") is None
    assert settings.coerce_value(path + "automated.field", "custom_automation_type") == "custom_automation_type"
    assert settings.coerce_value(path + "export", '{"draft": "Draft"}') == {"draft": "Draft"}
    assert settings.coerce_value(path + "automated", '{"export": true}') == {"export": True}


def test_set_sync_value_keeps_an_explicit_null_export_row():
    """set_dotted drops a key set to null; for an export row that would bring the default back (approved is "")."""
    s = {"test_management": {"tool": "testrail"}}
    s = settings.set_sync_value(s, "test_management.sync.export.approved", None)
    assert settings.sync_config(s)["export"]["approved"] is None
    s = settings.set_sync_value(s, "test_management.sync.export.draft", "Draft")
    assert settings.sync_config(s)["export"] == {"approved": None, "needs_change": None, "draft": "Draft",
                                                 "obsolete": None}
    settings.check_setting("test_management.sync.export.approved", None, {"test_management": {"tool": "testrail"}})
