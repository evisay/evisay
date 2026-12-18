import json
from datetime import datetime, timezone

import pytest

from evisay.errors import Invalid
from evisay.models import Step


@pytest.fixture(autouse=True)
def acme(run_cli, svc, project):
    run_cli("project", "use", "ACME")
    run_cli("app", "add", "client", "--kind", "desktop", "--base-version", 1)


def _draft(run_cli, tmp_path, steps):
    f = tmp_path / "t.json"
    f.write_text(json.dumps({"title": "Share", "steps": steps, "story_ref": "ACME-1"}))
    return run_cli("test", "draft", "--file", f)


def test_step_without_app_unchanged_json():
    assert Step("Share", "Shared").to_dict() == {"action": "Share", "expected": "Shared", "basis": "rule",
                                                 "citation": None}
    assert Step("Share", "Shared", app="client").to_dict()["app"] == "client"


def test_draft_file_accepts_app(svc, run_cli, tmp_path):
    out = _draft(run_cli, tmp_path, [{"action": "Create notebook", "expected": "Created", "app": "client"},
                                     {"action": "Open shared", "expected": "Listed", "app": "web"}])
    steps = svc.get_test(out["test"]["key"]).steps
    assert [s.app for s in steps] == ["client", "web"]


def test_step_app_must_exist(svc):
    with pytest.raises(Invalid) as e:
        svc.draft_test("ACME", "Share", "", [Step("Share", "Shared", app="mobile")], story_ref="ACME-1")
    assert "mobile" in e.value.message and "client" in e.value.message


def test_ui_edit_accepts_app():
    from evisay.ui.api import _edit_steps
    out = _edit_steps({"steps": [{"action": "A", "expected": "B", "app": "client"}, {"action": "C", "expected": "D"}]})
    assert out[0]["app"] == "client" and "app" not in out[1]


def test_export_shows_app_prefix(svc):
    from evisay.export_md import _test_text
    t = svc.draft_test("ACME", "Share", "", [Step("Share it", "Shared", app="client"), Step("Look", "Seen")],
                       story_ref="ACME-1")
    text = _test_text(svc, svc.get_test(t.key), datetime.now(timezone.utc))[1]
    assert "| 1 | [client] Share it |" in text and "| 2 | Look |" in text


def test_unknown_step_keys_are_ignored_on_read():
    from evisay.service.tests import step_from
    s = step_from({"action": "A", "expected": "B", "basis": "rule", "citation": None, "app": "web", "later": 1})
    assert (s.action, s.app) == ("A", "web")


def test_steps_with_app_need_a_newer_client(svc):
    from evisay.bundle import transforms
    from evisay.storage import migrate
    latest = max(n for n, _, _ in migrate._migrations())
    assert latest >= 37 and 37 in transforms.NO_TRANSFORM_NEEDED


def _with_integration(run_cli, svc):
    run_cli("system-integration", "add", "warehouse", "--system", "Warehouse",
            "--base-version", svc.get_project("ACME").settings_version)


def test_step_may_act_in_a_system_integration(svc, run_cli, tmp_path):
    from evisay.export_md import step_action

    _with_integration(run_cli, svc)
    out = _draft(run_cli, tmp_path, [{"action": "Order", "expected": "Ordered"},
                                     {"action": "Find the reservation", "expected": "Reserved", "system": "warehouse"}])
    steps = svc.get_test(out["test"]["key"]).steps
    assert [s.system for s in steps] == [None, "warehouse"]
    assert "system" not in steps[0].to_dict() and steps[1].to_dict()["system"] == "warehouse"
    assert step_action(steps[1]) == "[→ warehouse] Find the reservation"
    revised = svc.revise_test(out["test"]["key"], 1, title="Order reserves stock")
    assert [s.system for s in revised.steps] == [None, "warehouse"]


def test_step_system_must_exist_and_not_with_app(svc, run_cli):
    with pytest.raises(Invalid) as e:
        svc.draft_test("ACME", "Share", "", [Step("Look", "Seen", system="payments")], story_ref="ACME-1")
    assert "payments" in e.value.message
    _with_integration(run_cli, svc)
    with pytest.raises(Invalid):
        svc.draft_test("ACME", "Share", "", [Step("Look", "Seen", app="client", system="warehouse")],
                       story_ref="ACME-1")


def test_ui_edit_keeps_system():
    from evisay.ui.api import _edit_steps
    out = _edit_steps({"steps": [{"action": "A", "expected": "B", "system": "warehouse"}]})
    assert out[0]["system"] == "warehouse"


def test_recorded_step_keeps_its_system(svc, run_cli):
    p = svc.get_project("ACME")
    svc.update_project_settings("ACME", p.settings_version,
                                {**p.settings, "environments": {"local": "http://127.0.0.1:3000"}})
    _with_integration(run_cli, svc)
    t = svc.draft_test("ACME", "Reserve", "", [Step("Order", "Ordered"), Step("Look", "Reserved", system="warehouse")],
                       story_ref="ACME-1")
    svc.approve_test(t.key, 1)
    run = svc.start_run(t.key, 1, "local", method="manual")
    svc.record_step(run.id, 2, "blocked", reason="check by hand in Warehouse")
    steps = {s["step"]: s for s in svc.get_run(run.id).to_dict()["steps"]}
    assert steps[2]["system"] == "warehouse" and "system" not in steps.get(1, {})
