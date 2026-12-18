"""System Integrations (EVI-42): stored in the project's settings, checked against what exists, each environment paired
with the target's (same name unless listed; none = not followed there)."""
import pytest


@pytest.fixture(autouse=True)
def two_projects(run_cli, project, svc):
    run_cli("project", "use", "ACME")
    p = svc.get_project("ACME")
    svc.update_project_settings("ACME", p.settings_version, {
        **(p.settings or {}),
        "apps": {"web": {"kind": "web", "driver": None, "description": ""},
                 "admin": {"kind": "web", "driver": None, "description": ""}},
        "environments": {"dev1": "https://dev1.acme.invalid", "staging": "https://staging.acme.invalid",
                         "prod": "https://acme.invalid"}})
    pay = svc.create_project("PAY", "Payments", {})
    svc.update_project_settings("PAY", pay.settings_version, {
        "apps": {"payments-web": {"kind": "web", "driver": None, "description": ""}},
        "environments": {"sb4": {"url": "https://sb4.pay.invalid", "exploration": "allowed"}, "staging": "https://staging.pay.invalid",
                         "prod": "https://pay.invalid"}})


def ver(svc):
    return svc.get_project("ACME").settings_version


def test_add_to_another_projects_app_pairs_environments(run_cli, svc):
    out = run_cli("system-integration", "add", "payments", "--target-app", "payments-web", "--target-project", "PAY",
                  "--for", "order processing", "--env", "dev1=sb4", "--base-version", ver(svc))
    row = out["system_integration"]
    assert row["target"] == {"app": "payments-web", "project": "PAY"}
    assert row["app"] is None and row["for"] == "order processing"
    # dev1 listed; staging and prod pair by name
    assert row["pairs"] == {"dev1": "sb4", "staging": "staging", "prod": "prod"}
    stored = svc.get_project("ACME").settings["system_integrations"]["payments"]
    assert stored == {"target": {"app": "payments-web", "project": "PAY"}, "for": "order processing",
                      "environments": {"dev1": "sb4"}}


def test_no_pair_means_not_followed(run_cli, svc):
    run_cli("system-integration", "add", "payments", "--target-app", "payments-web", "--target-project", "PAY",
            "--env", "prod=none", "--base-version", ver(svc))
    (row,) = run_cli("system-integration", "list")["system_integrations"]
    assert row["pairs"] == {"dev1": None, "staging": "staging", "prod": None}


def test_named_system_is_manual_everywhere_but_where_switched_off(run_cli, svc):
    out = run_cli("system-integration", "add", "warehouse", "--system", "Warehouse", "--app", "web",
                  "--link", "https://wiki.invalid/wh", "--env", "dev1=none", "--base-version", ver(svc))
    row = out["system_integration"]
    assert row["target"] == {"system": "Warehouse", "link": "https://wiki.invalid/wh"} and row["app"] == "web"
    assert row["pairs"] == {"dev1": None, "staging": "manual", "prod": "manual"}


def test_named_system_cannot_pair_with_an_environment(run_cli, svc):
    out = run_cli("system-integration", "add", "warehouse", "--system", "Warehouse", "--env", "dev1=sb4",
                  "--base-version", ver(svc), ok=False)
    assert "named system" in out["error"]["message"]


@pytest.mark.parametrize("argv, words", [
    (("--target-app", "nope", "--target-project", "PAY"), "PAY has no app nope"),
    (("--target-app", "payments-web", "--target-project", "NOPE"), "NOPE"),
    (("--target-app", "payments-web", "--target-project", "PAY", "--env", "dev1=sb9"), "no environment sb9"),
    (("--target-app", "payments-web", "--target-project", "PAY", "--env", "qa=sb4"), "ACME has no environment qa"),
    (("--target-app", "payments-web", "--target-project", "PAY", "--app", "mobile"), "ACME has no app mobile"),
    (("--target-app", "web", "--app", "web"), "itself"),
    (("--target-app", "admin", "--system", "X"), "not both"),
    (("--system", "X", "--link", "ftp://x"), "http"),
    ((), "--target-app"),
])
def test_refused(run_cli, svc, argv, words):
    out = run_cli("system-integration", "add", "x", *argv, "--base-version", ver(svc), ok=False)
    assert words in out["error"]["message"]
    assert "system_integrations" not in (svc.get_project("ACME").settings or {})


def test_same_project_target_and_app_scope(run_cli, svc):
    out = run_cli("system-integration", "add", "backoffice", "--target-app", "admin", "--app", "web",
                  "--base-version", ver(svc))
    assert out["system_integration"]["target"] == {"app": "admin", "project": "ACME"}
    assert out["system_integration"]["pairs"] == {"dev1": "dev1", "staging": "staging", "prod": "prod"}
    assert [r["name"] for r in run_cli("system-integration", "list", "--app", "admin")["system_integrations"]] == []
    assert [r["name"] for r in run_cli("system-integration", "list", "--app", "web")["system_integrations"]] == [
        "backoffice"]


def test_set_changes_pairs_purpose_and_scope(run_cli, svc):
    run_cli("system-integration", "add", "payments", "--target-app", "payments-web", "--target-project", "PAY",
            "--app", "web", "--env", "dev1=sb4", "--env", "prod=none", "--base-version", ver(svc))
    out = run_cli("system-integration", "set", "payments", "--env", "prod=", "--env", "staging=sb4",
                  "--for", "authorization", "--app", "none", "--base-version", ver(svc))["system_integration"]
    assert out["environments"] == {"dev1": "sb4", "staging": "sb4"}
    assert out["pairs"] == {"dev1": "sb4", "staging": "sb4", "prod": "prod"}
    assert (out["for"], out["app"]) == ("authorization", None)


def test_set_switches_target_to_named_system(run_cli, svc):
    run_cli("system-integration", "add", "payments", "--target-app", "payments-web", "--target-project", "PAY",
            "--base-version", ver(svc))
    out = run_cli("system-integration", "set", "payments", "--system", "Payments core",
                  "--base-version", ver(svc))["system_integration"]
    assert out["target"] == {"system": "Payments core"}


def test_stale_base_version_refused(run_cli, svc):
    v = ver(svc)
    run_cli("system-integration", "add", "a", "--system", "A", "--base-version", v)
    out = run_cli("system-integration", "add", "b", "--system", "B", "--base-version", v, ok=False)
    assert out["error"]["code"] == "conflict"


def test_remove_and_duplicate(run_cli, svc):
    run_cli("system-integration", "add", "a", "--system", "A", "--base-version", ver(svc))
    assert run_cli("system-integration", "add", "a", "--system", "A", "--base-version", ver(svc), ok=False)
    run_cli("system-integration", "remove", "a", "--base-version", ver(svc))
    assert "system_integrations" not in svc.get_project("ACME").settings
    run_cli("system-integration", "remove", "a", "--base-version", ver(svc), ok=False)


def test_app_named_by_an_integration_cannot_be_removed(run_cli, svc):
    run_cli("system-integration", "add", "backoffice", "--target-app", "admin", "--base-version", ver(svc))
    out = run_cli("app", "remove", "admin", "--base-version", ver(svc), ok=False)
    assert "backoffice" in out["error"]["message"]


def test_project_set_checks_the_shape(run_cli, svc):
    bad = '{"target": {"app": "Web"}}'
    run_cli("project", "set", "ACME", "system_integrations.x", bad, "--base-version", ver(svc), ok=False)
    good = '{"target": {"system": "Warehouse"}, "for": "stock"}'
    run_cli("project", "set", "ACME", "system_integrations.wh", good, "--base-version", ver(svc))
    (row,) = run_cli("system-integration", "list")["system_integrations"]
    assert row["target"] == {"system": "Warehouse"} and row["for"] == "stock"


def _kb(run_cli, tmp_path, title, *extra):
    body = tmp_path / f"{title}.md"
    body.write_text(title)
    return run_cli("kb", "propose", "--type", "domain_rule", "--title", title, "--body-file", body, *extra)["revision"]


def test_follow_gives_the_paired_environment_address_and_linked_rules(run_cli, svc, tmp_path):
    run_cli("system-integration", "add", "payments", "--target-app", "payments-web", "--target-project", "PAY",
            "--for", "order processing", "--env", "dev1=sb4", "--base-version", ver(svc))
    _kb(run_cli, tmp_path, "A paid order shows in Payments within 1 min", "--integration", "payments")
    _kb(run_cli, tmp_path, "Unrelated rule")
    (item,) = run_cli("system-integration", "follow", "--env", "dev1")["system_integrations"]
    assert item["status"] == "follow" and item["environment"] == "sb4"
    assert item["address"] == {"url": "https://sb4.pay.invalid"} and item["exploration"] == "allowed"
    assert item["open"] == "evisay browser open --session <session> --project PAY --env sb4 --app payments-web"
    assert [r["title"] for r in item["rules"]] == ["A paid order shows in Payments within 1 min"]


def test_follow_never_opens_a_forbidden_target_environment(run_cli, svc):
    run_cli("system-integration", "add", "payments", "--target-app", "payments-web", "--target-project", "PAY",
            "--base-version", ver(svc))
    (item,) = run_cli("system-integration", "follow", "--env", "prod")["system_integrations"]
    assert item["status"] == "not_followed" and "forbidden" in item["note"]  # prod: not a safe name, no flag


def test_follow_without_pair_and_for_named_system(run_cli, svc):
    run_cli("system-integration", "add", "payments", "--target-app", "payments-web", "--target-project", "PAY",
            "--base-version", ver(svc))
    run_cli("system-integration", "add", "warehouse", "--system", "Warehouse", "--app", "admin",
            "--link", "https://wiki.invalid/wh", "--base-version", ver(svc))
    items = {i["name"]: i for i in run_cli("system-integration", "follow", "--env", "dev1")["system_integrations"]}
    assert items["payments"]["status"] == "not_followed" and "dev1" in items["payments"]["note"]
    assert items["warehouse"]["status"] == "manual" and "https://wiki.invalid/wh" in items["warehouse"]["note"]
    only_web = run_cli("system-integration", "follow", "--env", "dev1", "--app", "web")["system_integrations"]
    assert [i["name"] for i in only_web] == ["payments"]
    run_cli("system-integration", "follow", "--env", "nope", ok=False)


def test_knowledge_links_to_an_integration_and_unlinks(run_cli, svc, tmp_path):
    rev = _kb(run_cli, tmp_path, "Stock is reserved", "--integration", "warehouse")
    assert rev["structured"] == {"integration": "warehouse"}
    out = run_cli("kb", "revise", rev["item_id"], "--base-version", rev["version"], "--integration", "none")
    assert out["revision"]["structured"] == {}
    body = tmp_path / "b.md"
    body.write_text("x")
    run_cli("kb", "propose", "--type", "domain_rule", "--title", "Bad", "--body-file", body,
            "--integration", "Not A Name", ok=False)
