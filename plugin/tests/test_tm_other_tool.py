"""A test-management tool outside the catalog (Qase, Zephyr, TestLink, ...): the user names it at setup and it works in
settings, custom servers and links like a catalog tool. A near-miss of a catalog name is refused, so a typo cannot
start a second, silent set of links."""
from __future__ import annotations

import pytest

from evisay import integrations
from evisay.errors import Invalid
from evisay.models import Step
from evisay.tm import settings

STATUSES = {"pass": "Passed", "fail": "Failed", "blocked": "Blocked"}


def test_check_tool_name():
    assert integrations.check_tool_name("qase") == "qase"
    assert integrations.check_tool_name("test-link2") == "test-link2"
    for key in integrations.tools("test_management"):
        assert integrations.check_tool_name(key) == key and integrations.is_catalog_tool(key)
    assert not integrations.is_catalog_tool("qase")
    for bad in ("Qase", "q", "qase tool", "", "2qase", "q" * 41, None):
        with pytest.raises(Invalid):
            integrations.check_tool_name(bad)


@pytest.mark.parametrize("name, suggested", [("xray", "xray-cloud"), ("my-xray", "xray-cloud"),
                                             ("testrail-cloud", "testrail"), ("allure", "allure-testops")])
def test_near_miss_tool_names_are_refused(name, suggested):
    with pytest.raises(Invalid) as err:
        integrations.check_tool_name(name)
    assert suggested in str(err.value)


@pytest.mark.parametrize("tracker", ["jira", "youtrack", "azure"])
def test_a_tracker_is_not_a_test_management_tool(tracker):
    with pytest.raises(Invalid) as err:
        integrations.check_tool_name(tracker)
    assert "tracker" in str(err.value)


def test_save_custom_accepts_other_tool(qa_home):
    entry = integrations.save_custom("test_management", "qase", "qase-mcp", {"create_test": "create_case"})
    assert entry["tool"] == "qase"
    assert integrations.custom("test_management")["qase-mcp"]["tool"] == "qase"
    with pytest.raises(Invalid):
        integrations.save_custom("test_management", "xray", "x-mcp", {"create_test": "create_case"})


def test_settings_accept_other_tool(qa_home):
    integrations.save_custom("test_management", "qase", "qase-mcp", {"create_test": "create_case"})
    integrations.save_custom("test_management", "zephyr", "zephyr-mcp", {"create_test": "create_case"})
    full = {"tool": "qase", "server": "qase-mcp", "project": "DEMO", "statuses": STATUSES}
    assert settings.validate(full, complete=True)["tool"] == "qase"
    without_blocked = {**full, "statuses": {"pass": "Passed", "fail": "Failed"}}
    settings.validate(without_blocked)  # incomplete settings are fine while setup is still filling them in
    with pytest.raises(Invalid) as err:
        settings.validate(without_blocked, complete=True)
    assert "test_management.statuses.blocked" in str(err.value)
    with pytest.raises(Invalid):
        settings.validate({**full, "server": "zephyr-mcp"})  # a server saved for another tool
    # a catalog tool keeps working without statuses
    assert settings.validate({"tool": "testrail", "server": "testrail-official", "project": "P"}, complete=True)


def test_link_tool_must_be_catalog_or_project_tool(svc, project):
    svc.draft_test("ACME", "One", "", [Step("Open", "Opened")], story_ref="ACME-1")
    p = svc.get_project("ACME")
    svc.update_project_settings("ACME", p.settings_version, {**p.settings, "test_management": {"tool": "qase"}})
    assert svc.tm_link("ACME", "qase", "test", "ACME-T1", "Q-1")["tool"] == "qase"
    assert svc.tm_link("ACME", "xray-cloud", "test", "ACME-T1", "QA-1")["tool"] == "xray-cloud"
    with pytest.raises(Invalid) as err:
        svc.tm_link("ACME", "zephyr", "test", "ACME-T1", "Z-1")
    assert "qase" in str(err.value)


# --- final review fixes ------------------------------------------------------------------------------------------------

def test_detect_shows_the_mapped_tool_names_of_a_custom_server(qa_home, monkeypatch):
    """The publisher of an Other tool has no reference doc: detect must name the mapped tools (and the reads)."""
    from evisay import plugin_config

    monkeypatch.setattr(plugin_config, "_mcp_servers", lambda: [("qase-mcp", "npx qase-mcp")])
    integrations.save_custom("test_management", "qase", "qase-mcp",
                             {"create_test": "create_case", "report_results": "add_result"}, read_tools=["get_case"])
    (found,) = integrations.detect("test_management")
    assert found["tools"] == {"create_test": "create_case", "report_results": "add_result"}
    assert found["read_tools"] == ["get_case"]


def _gated(tool):
    from evisay.tm import operation

    return operation.classify(tool)[0]


def test_the_projects_tm_server_is_gated_without_a_local_mapping(qa_home):
    """A machine with no mapping for the project's server tl-srv (an Other tool, or a teammate's machine). Once the
    project's settings were seen here (session start, setup check, project set, Settings), its plainly-read tools pass
    and every other tool is gated until a publish operation is open."""
    assert not _gated("mcp__tl-srv__create_case")
    integrations.remember_tm_server({"test_management": {"tool": "testlink", "server": "tl-srv"}})
    assert _gated("mcp__tl-srv__create_case") and not _gated("mcp__tl-srv__get_case")
    assert _gated("mcp__plugin_x_tl-srv__create_case")
    assert not _gated("mcp__playwright__browser_click")
    integrations.save_custom("test_management", "testlink", "tl-srv", {"create_test": "create_case"},
                             read_tools=["get_case"])
    assert _gated("mcp__tl-srv__create_case") and not _gated("mcp__tl-srv__get_case")


def test_a_tm_looking_server_is_gated_even_with_no_mapping_anywhere(qa_home):
    assert _gated("mcp__qase-io__create_case") and _gated("mcp__my-testlink__add_result")


def test_session_start_and_project_set_remember_the_server(run_cli, svc, qa_home):
    svc.create_project("ACME", "Acme", {})
    run_cli("project", "use", "ACME")
    v = run_cli("project", "show", "ACME")["project"]["settings_version"]
    integrations.save_custom("test_management", "qase", "qa-srv", {"create_test": "create_case"})
    for path, value in (("tool", "qase"), ("server", "qa-srv")):
        v = run_cli("project", "set", "ACME", f"test_management.{path}", value, "--base-version", v)[
            "project"]["settings_version"]
    assert "qa-srv" in integrations.remembered_tm_servers()


def test_tool_rename_refused_while_links_exist(run_cli, svc, qa_home):
    """Renaming the project's Other tool would hide every link under the old name: the next publish duplicates all."""
    svc.create_project("ACME", "Acme", {})
    svc.draft_test("ACME", "One", "", [Step("Open", "Opened")], story_ref="ACME-1")
    v = run_cli("project", "show", "ACME")["project"]["settings_version"]
    v = run_cli("project", "set", "ACME", "test_management.tool", "qase", "--base-version", v)["project"][
        "settings_version"]
    svc.tm_link("ACME", "qase", "test", "ACME-T1", "Q-1")
    res = run_cli("project", "set", "ACME", "test_management.tool", "qase-io", "--base-version", v, ok=False)
    assert "qase" in str(res) and "link" in str(res)


def test_other_tool_server_needs_no_mapping(qa_home):
    """No mapping step: an Other tool's server is any server name; Claude Code's agents read its tools themselves."""
    out = settings.validate({"tool": "qase", "server": "qase-mcp", "project": "SHOP", "statuses": STATUSES},
                            complete=True)
    assert out["server"] == "qase-mcp"


def test_other_tool_server_name_is_checked(qa_home):
    with pytest.raises(Invalid, match="server name"):
        settings.validate({"tool": "qase", "server": "qase mcp; rm"})


def test_other_tool_cannot_take_a_server_saved_for_another_tool(qa_home):
    integrations.save_custom("test_management", "zephyr", "zephyr-mcp", {"create_test": "create_case"})
    with pytest.raises(Invalid, match="zephyr"):
        settings.validate({"tool": "qase", "server": "zephyr-mcp"})


def test_catalog_tool_takes_another_mcp_server_by_name(qa_home):
    """A server outside the catalog (allure-testops-mcp from npx, named testops) is saved by name, as for an Other
    tool: its plain reads pass and every other tool waits for a publish operation."""
    for tool in integrations.tools("test_management"):  # every catalog tool, and an Other one
        assert settings.validate({"tool": tool, "server": "my-own-mcp"})["server"] == "my-own-mcp", tool
    assert settings.validate({"tool": "qase", "server": "my-own-mcp"})["server"] == "my-own-mcp"
    with pytest.raises(Invalid, match="server name"):
        settings.validate({"tool": "testrail", "server": "made up; rm"})
    integrations.save_custom("test_management", "zephyr", "zephyr-mcp", {"create_test": "create_case"})
    with pytest.raises(Invalid, match="zephyr"):
        settings.validate({"tool": "testrail", "server": "zephyr-mcp"})


def test_unmapped_project_server_plain_reads_pass(qa_home):
    integrations.remember_tm_server({"test_management": {"tool": "qase", "server": "qase-mcp"}})
    assert not _gated("mcp__qase-mcp__get_case") and not _gated("mcp__qase-mcp__list_runs")
    assert not _gated("mcp__plugin_x_qase-mcp__search_cases")


def test_unmapped_project_server_write_stays_gated(qa_home):
    integrations.remember_tm_server({"test_management": {"tool": "qase", "server": "qase-mcp"}})
    for tool in ("create_case", "get_or_create_run", "update_result", "run_query", "add_attachment"):
        assert _gated(f"mcp__qase-mcp__{tool}"), tool


def test_catalog_server_keeps_its_read_list(qa_home):
    assert _gated("mcp__testrail-mcp-server__add_results") and _gated("mcp__testrail-mcp-server__get_cases")
    assert not _gated("mcp__testrail-mcp-server__get_statuses")


def test_plain_reads_never_open_a_catalog_write_tool(qa_home):
    """Review I3: a catalog server the gate did not recognise (configured under a name without a hint) falls back to
    the plain-read rule; tools the catalog knows to write (get_cases can write a file) stay gated there too."""
    integrations.remember_tm_server({"test_management": {"tool": "testrail", "server": "tr"}})
    assert _gated("mcp__tr__get_cases") and _gated("mcp__tr__query_attachment")
    assert not _gated("mcp__tr__get_statuses")
