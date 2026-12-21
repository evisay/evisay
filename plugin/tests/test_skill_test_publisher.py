"""test-publisher skill text: refuses drafts, one preview and one approval, writes only inside the publish operation,
results uploaded by file path, links after every create, story-link rules, and the server reference docs."""
import re
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
SKILL_DIR = PLUGIN / "skills" / "test-publisher"
REFS = SKILL_DIR / "references"


def _skill():
    return (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")


def _ref(name):
    return (REFS / name).read_text(encoding="utf-8")


def test_skill_has_front_matter_and_references():
    text = _skill()
    assert text.startswith("---\nname: test-publisher\ndescription: Use ")
    for name in ("xray-cloud-plugin.md", "testrail.md", "allure-testops.md"):
        assert (REFS / name).is_file()
        assert f"references/{name}" in text


def test_runs_inline_and_refuses_drafts():
    text = _skill()
    assert "inline" in text and "never a subagent" in text.lower()
    assert "evisay test show" in text and "draft" in text and "approved" in text
    assert "refuse" in text.lower()


def test_preview_lists_create_update_links_and_evidence():
    text = _skill()
    for needle in ("evisay tm links", "will be created", "will be updated", "linked to ", "not linked: ",
                   "statuses only: this server cannot upload files", "evisay integrations detect"):
        assert needle in text, needle
    assert "no tables" in text.lower()


def test_one_approval_then_operation_then_done():
    text = _skill()
    assert 'evisay tm approve --scope "' in text
    assert text.index("evisay tm approve") < text.index("evisay tm link --tool") < text.rindex("evisay tm done")
    assert "one question" in text.lower()


def test_results_uploaded_by_path_never_inline():
    text = _skill()
    assert "evisay tm results --execution" in text and "--out" in text
    assert "import_execution_results" in text
    assert "by file path" in text
    assert "base64" in text
    assert "same Evisay execution" in text or "same tool execution" in text


def test_never_read_rule_is_scoped_to_files_with_evidence_bytes():
    """The Xray JSON and the Allure attachments embed evidence bytes and are never read; the TestRail results file
    holds only statuses, comments and paths, and the TestRail reference relies on reading it."""
    flat = " ".join(_skill().split())
    assert "Never read a file that embeds evidence bytes (the Xray JSON file, the attachments in the Allure" in flat
    assert "Never read the file," not in flat
    assert "The TestRail results file holds only statuses, comments and attachment paths: read it" in flat
    ref = " ".join(_ref("testrail.md").split())
    assert "This file holds no evidence bytes, so read it" in ref and "add_results_for_cases" in ref


def test_possible_duplicate_is_the_users_choice():
    """A same-summary test may be someone else's: stop, show the candidates, ask link+update / create anyway / skip,
    and link only after the answer."""
    flat = " ".join(_skill().split())
    for phrase in ("possible duplicate", "candidate key", "link to it and update it", "create anyway", "skip",
                   "Run `evisay tm link` only after that answer"):
        assert phrase in flat, phrase
    ref = " ".join(_ref("xray-cloud-plugin.md").split())
    assert "already exists; find it with" not in ref and "do not pass `allowDuplicates`" not in ref
    for phrase in ("possible_duplicates", "candidate key", "link to it and update it", "create anyway",
                   "`allowDuplicates: true`", "skip", "only after that answer"):
        assert phrase in ref, phrase


def test_link_after_each_create_with_canonical_names_and_version():
    text = _skill()
    assert "evisay tm link --tool" in text and "--version" in text
    for tool in ("xray-cloud", "testrail", "allure-testops"):
        assert tool in text
    assert "never creates a duplicate" in text.lower() or "never create a duplicate" in text.lower()


def test_story_link_rules():
    text = _skill()
    assert "link_requirement" in text
    assert "References" in _ref("testrail.md") and "References" in text
    assert "same Jira site" in text
    assert "not linked: " in text
    ref = _ref("xray-cloud-plugin.md")
    assert "no link tool" in ref.lower() and "Tests" in ref and "same publish operation" in ref


def test_tracker_gate_approved_before_jira_link():
    text = _skill()
    assert "evisay gate approve <story key> tracker_write" in text
    assert "ACME-T12 tests RND-915" in text
    assert text.index("evisay gate approve <story key> tracker_write") < text.index("## 4. Writes")
    assert "tracker_write" in _ref("xray-cloud-plugin.md")
    assert "ACME-T12 tests RND-915" in _ref("xray-cloud-plugin.md")
    assert "after steps 3 and 4" in text


def test_expiry_is_handled_without_self_approval():
    text = _skill()
    assert "--minutes N" in text and "240" in text
    assert "expired" in text and "ask the user before any new `evisay tm approve`" in text
    assert "without the user's explicit yes" in text
    assert "ask again with `evisay tm approve`" not in text


def test_verdict_mapping_comes_from_results_command():
    text = _skill()
    assert "pass" in text and "data issue: <note>" in text
    assert "do not map statuses by hand" in text.lower()


def test_comments_use_plain_keys():
    text = _skill()
    assert "Evisay test ACME-T12 v3 · execution ACME-E3" in text
    assert not re.search(r"#\d", text)


def test_obsolete_tests_use_lifecycle():
    assert "obsolete" in _skill() and "lifecycle" in _skill().lower()


def test_xray_reference_names_tools_and_shapes():
    ref = _ref("xray-cloud-plugin.md")
    for tool in ("create_test", "edit_test", "add_test_steps", "set_lifecycle_label", "create_test_set",
                 "add_tests_to_test_set", "create_test_plan", "add_tests_to_test_plan", "create_test_execution",
                 "import_execution_results", "update_test_run", "add_tests_to_folder"):
        assert tool in ref, tool
    assert "filePath" in ref and "testExecKey" in ref and 'format: "xray"' in ref
    assert "projectKey" in ref


def test_other_references_state_known_servers_and_unconfirmed_upload():
    ref = _ref("allure-testops.md")
    assert "known" in ref and "to be confirmed at setup" in ref


def test_testrail_reference_uses_the_verified_server():
    """TestRail's recommended server is verified: evidence by file path on the result, story key in refs, statuses
    by id from get_statuses, no plan or set tools."""
    ref = " ".join(_ref("testrail.md").split())
    for phrase in ("@uarlouski/testrail-mcp-server", "add_case", "update_case", "mutate_run", "get_statuses",
                   'add_attachment {entity_type: "result"', "file_path", "`refs`", "Sets and plans: not available",
                   "evisay tm link --tool testrail", "Never read or encode the evidence file"):
        assert phrase in ref, phrase


def test_orchestrator_routes_publish():
    text = (PLUGIN / "skills" / "orchestrator" / "SKILL.md").read_text(encoding="utf-8")
    assert "evisay:test-publisher" in text
    assert re.search(r"publish[^|\n]*(Xray|TestRail|Allure)", text, re.I)


def test_publisher_generic_flow():
    flat = " ".join(_skill().split())
    for phrase in ("references/other.md", "`evisay tm results --execution <KEY> --format generic --out <file>`",
                   "one status per test with the mapped `report_results` tool",
                   "`evisay tm link --tool <the project's test_management.tool>`",
                   "plans only when the server has tools for them"):
        assert phrase in flat, phrase
    assert (Path(__file__).resolve().parent.parent / "skills" / "test-publisher" / "references" / "other.md").is_file()


def test_publisher_generic_evidence_only_by_verified_path():
    """Review Focus 5: evidence goes through the server's attach tool only when its schema takes a file path;
    otherwise the preview says statuses only."""
    ref = " ".join(_ref("other.md").split())
    for phrase in ("only when its input schema takes a file path", "`statuses only: this server cannot upload files`",
                   "pass the path", "This file holds no evidence bytes, so read it"):
        assert phrase in ref, phrase
    assert "base64" not in ref.lower().replace("never base64", "")


def test_publisher_follows_export_check():
    """The export table decides what is published: export-check runs before the preview, the preview lists the tests
    left out with the reason, a draft goes only when export-check says so, and the obsolete step is the obsolete row."""
    flat = " ".join(_skill().split())
    assert "evisay tm export-check" in flat
    assert flat.index("evisay tm export-check") < flat.index("## 2. Preview")
    for phrase in ("left out", "reason", "`create`", "`update`", "`leave`", "`skip`",
                   "A draft is published only when `export-check` says so",
                   "no write for that test", "the obsolete row"):
        assert phrase in flat, phrase
    assert "Never publish a draft;" not in flat
    assert "**Refuse** a draft" not in flat


def test_status_and_automated_only_as_export_check_sets():
    flat = " ".join(_skill().split())
    for phrase in ("`status` is null: send no status", "`set_automated` is true",
                   "never set the automated field otherwise", "sync-show", "sync.automated.field",
                   "Xray: do not change the test type"):
        assert phrase in flat, phrase


def test_references_say_how_each_tool_sets_status_and_automated():
    xray = " ".join(_ref("xray-cloud-plugin.md").split())
    assert "set_lifecycle_label" in xray and "update_test_type" in xray and "not supported" in xray
    testrail = " ".join(_ref("testrail.md").split())
    assert "sync.automated.field" in testrail and "type_id" in testrail
    allure = " ".join(_ref("allure-testops.md").split())
    assert "`automated: true`" in allure and "status_id" in allure
    assert "export-check" in " ".join(_ref("other.md").split())


def test_testrail_status_is_never_guessed():
    flat = " ".join(_ref("testrail.md").split())
    start = flat.index("- Status (only when")
    status = flat[start:flat.index("- Automated (only when")]
    assert "type_id" not in status
    assert "names in the preview and confirms" in status
    assert "status not written: TestRail has no status field" in status
    assert "Obsolete" in status and "no write unless a user-confirmed status field exists" in status
    assert "does not know the label" in " ".join(_ref("xray-cloud-plugin.md").split())
    assert "or `leave`, when it is not in the tool" not in " ".join(_skill().split())


def test_description_and_results_wording_follow_export_check():
    skill = _skill()
    description = skill.split("\n")[2]
    assert "export-check" in description and "publish approved Evisay tests" not in description
    flat = " ".join(skill.split())
    assert "For execution results publish the version the execution ran" in flat
    assert "(the one an execution ran, for results)" not in flat
