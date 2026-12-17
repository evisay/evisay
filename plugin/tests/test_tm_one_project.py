"""One Evisay project per project in a test-management tool: two would publish and import the same tests twice."""
import pytest

from evisay.errors import Invalid

ALLURE_11 = {"tool": "allure-testops", "server": "allure-testops-builtin", "project": "11"}


def test_a_second_project_cannot_map_the_same_tool_project(svc):
    svc.create_project("JETPROFILE", "Jet", {"test_management": ALLURE_11})
    bad = svc.create_project("BAD", "Bad", {})
    with pytest.raises(Invalid, match="JETPROFILE"):
        svc.update_project_settings("BAD", bad.settings_version, {"test_management": dict(ALLURE_11)})


def test_a_new_project_cannot_take_a_mapped_tool_project(svc):
    svc.create_project("JETPROFILE", "Jet", {"test_management": ALLURE_11})
    with pytest.raises(Invalid, match="JETPROFILE"):
        svc.create_project("BAD", "Bad", {"test_management": {**ALLURE_11, "project": 11}})


def test_an_archived_project_still_holds_its_tool_project(svc):
    svc.create_project("JETPROFILE", "Jet", {"test_management": ALLURE_11})
    svc.archive_project("JETPROFILE", "done")
    with pytest.raises(Invalid, match="JETPROFILE.*archived"):
        svc.create_project("BAD", "Bad", {"test_management": ALLURE_11})


def test_another_tool_project_or_server_is_free(svc):
    svc.create_project("JETPROFILE", "Jet", {"test_management": ALLURE_11})
    svc.create_project("SHOP", "Shop", {"test_management": {**ALLURE_11, "project": "12"}})
    svc.create_project("OTHER", "Other", {"test_management": {**ALLURE_11, "server": "testops"}})


def test_a_project_keeps_saving_its_own_mapping(svc):
    p = svc.create_project("JETPROFILE", "Jet", {"test_management": ALLURE_11})
    svc.update_project_settings("JETPROFILE", p.settings_version, {"test_management": ALLURE_11, "roles": {}})
