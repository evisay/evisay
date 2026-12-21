"""Readers turn a test-management server's answers into one shape, word for word; the same reader code serves the
direct way (a client) and the carried way (answers an agent saved to files)."""
import json
import sys
from pathlib import Path

import pytest

from evisay.errors import Invalid
from evisay.mcp_client import McpClient
from evisay.tm import readers
from evisay.tm.readers import AnswerFiles, NeedAnswers, Scope, ToolTest, fingerprint
from evisay.tm.readers import testrail
from evisay.tm.readers.testrail import TestRailReader

FAKE = Path(__file__).parent / "fake_mcp_server.py"
FIXTURE = Path(__file__).parent / "tm_fixtures" / "testrail.json"


@pytest.fixture
def client():
    with McpClient.stdio([sys.executable, str(FAKE), str(FIXTURE)]) as c:
        yield c


def by_key(tests):
    return {t.key: t for t in tests}


def test_reads_tests_into_the_one_shape(client):
    tests = by_key(TestRailReader().read_scope(client, "1", Scope()))
    assert sorted(tests) == ["C101", "C102", "C103", "C104", "C105"]
    t = tests["C101"]
    assert (t.title, t.folder, t.status, t.kind) == ("Pay with a saved card", "/Shop/Checkout", None, "manual")
    assert t.preconditions == "A user with one saved card.  \r\nThe cart has an item."  # the tool's text, untouched
    assert t.steps == [{"action": "Open the cart", "data": "", "expected": "The cart shows 1 item"},
                       {"action": "Press **Pay**", "data": "card: 4111 1111 1111 1111",
                        "expected": "The order is <b>confirmed</b>"}]
    assert (t.labels, t.story_refs) == (["smoke"], ["SHOP-12", "SHOP-15"])
    assert t.url == "https://shop.testrail.invalid/index.php?/cases/view/101"
    assert t.updated_at.startswith("2025-12-14T") or t.updated_at.endswith("+00:00")
    assert t.raw["id"] == 101 and t.raw["custom_steps_separated"][1]["additional_info"] == "card: 4111 1111 1111 1111"
    assert tests["C102"].folder == "/Shop/Checkout/Refunds"  # a section three levels down
    assert tests["C102"].steps == [{"action": "Open the order and press Refund", "data": "",
                                    "expected": "The refund is listed"}]  # the one-text template is one step


def test_automated_and_stepless_tests_are_marked(client):
    tests = by_key(TestRailReader().read_scope(client, "1", Scope()))
    assert (tests["C103"].kind, tests["C103"].steps) == ("unknown", [])   # an exploratory session: no steps
    assert (tests["C104"].kind, tests["C104"].steps) == ("automated", [])  # a BDD scenario
    assert tests["C102"].kind == "automated"  # the "is automated" box wins over the written steps


def test_lists_a_folder_with_its_subfolders(client):
    reader = TestRailReader()
    assert sorted(t.key for t in reader.read_scope(client, "1", Scope(("/Shop/Checkout",)))) == ["C101", "C102", "C104"]
    assert [t.key for t in reader.read_scope(client, "1", Scope(("Returns/",)))] == ["C103"]
    assert reader.read_scope(client, "1", Scope(("/Shop/Check",))) == []  # a name prefix is not a subfolder
    refs = reader.list_scope(client, "1", Scope(("/Shop",)))
    assert sorted((r.key, r.folder) for r in refs) == [("C101", "/Shop/Checkout"), ("C102", "/Shop/Checkout/Refunds"),
                                                       ("C104", "/Shop/Checkout"), ("C105", "/Shop")]
    assert all(r.updated_at for r in refs)


def test_reader_keeps_text_verbatim_and_safe(client):
    t = by_key(TestRailReader().read_scope(client, "1", Scope()))["C105"]
    assert t.steps[0]["action"] == "Type \u0007 a name <script>alert(1)</script>"  # stored as text, never run
    assert json.loads(json.dumps(t.to_dict()))["steps"] == t.steps
    assert ToolTest.from_dict(t.to_dict()) == t


def test_fingerprint_ignores_status_folder_and_whitespace_at_line_ends():
    a = ToolTest("C1", "Pay", "One  \r\nTwo", [{"action": "Open ", "data": "", "expected": "Shown"}], status="Ready",
                 folder="/A", labels=["x"])
    b = ToolTest("C1", "Pay", "One\nTwo", [{"action": "Open", "data": "", "expected": "Shown"}], status="Draft",
                 folder="/B")
    assert fingerprint(a) == fingerprint(b)
    for changed in (ToolTest("C1", "Pay!", "One\nTwo", b.steps), ToolTest("C1", "Pay", "One\nTwo!", b.steps),
                    ToolTest("C1", "Pay", "One\nTwo", [{"action": "Open", "data": "d", "expected": "Shown"}]),
                    ToolTest("C1", "Pay", "One\nTwo", [{"action": "Open", "data": "", "expected": "Shown."}]),
                    ToolTest("C1", "Pay", "One\nTwo", [*b.steps, *b.steps])):
        assert fingerprint(changed) != fingerprint(b)


def _carry(folder, call):
    """What the agent does in the carried way: make the call, save the answer unchanged to the named file."""
    answers = json.loads(FIXTURE.read_text())["answers"][call["tool"]]
    for answer in answers:
        if all(call["arguments"].get(k) == v for k, v in answer["when"].items()):
            (folder / call["file"]).write_text(answer["text"])
            return
    raise AssertionError(f"no canned answer for {call}")


def test_saved_answers_give_the_same_tests_as_reading_directly(client, tmp_path):
    direct = TestRailReader().read_scope(client, "1", Scope())
    allowed = ["query_project", "query_suite", "query_section", "get_cases"]
    rounds, made = 0, []
    while True:
        files = AnswerFiles(tmp_path, allowed)
        try:
            carried = readers.read_all(TestRailReader(), files, "1", Scope())
            break
        except NeedAnswers as need:
            rounds += 1
            assert rounds < 10 and need.calls
            assert all(c["tool"] in allowed for c in need.calls)
            for call in need.calls:
                _carry(tmp_path, call)
                made.append(call["file"])
    assert carried == direct and rounds >= 2
    assert len(made) == len(set(made))  # no call is asked for twice
    assert rounds <= 4  # project, suites, sections and their trees, cases


def test_saved_answers_refuse_a_write_tool_and_a_broken_file(tmp_path):
    files = AnswerFiles(tmp_path, ["query_project"])
    with pytest.raises(Invalid) as e:
        files.call("update_case", {"case_id": "1"})
    assert e.value.code == "tm_write_refused"
    (tmp_path / readers.answer_file("query_project", {"payload": 1})).write_text("the server said: ok")
    with pytest.raises(Invalid):
        files.call("query_project", {"payload": 1}).json()


def test_reader_for():
    assert isinstance(readers.reader_for("uarlouski-testrail-mcp-server"), TestRailReader)
    assert readers.reader_for("pestrail") is None


# ---- Xray Cloud (the xray-cloud plugin's server) ----

XRAY = Path(__file__).parent / "tm_fixtures" / "xray_cloud.json"


@pytest.fixture
def xray():
    with McpClient.stdio([sys.executable, str(FAKE), str(XRAY)]) as c:
        yield c


def _xray_reader():
    from evisay.tm.readers.xray_cloud import XrayCloudReader

    reader = XrayCloudReader()
    reader.site_url = "https://shop.atlassian.invalid/"
    return reader


def test_xray_reads_folders_pages_and_tests(xray):
    tests = by_key(_xray_reader().read_scope(xray, "SHOP", Scope()))
    assert len(tests) == 122  # 1 at the root, 120 in /Checkout over two pages, 1 in /Checkout/Refunds
    t = tests["SHOP-1"]
    assert (t.title, t.folder, t.status, t.kind, t.preconditions) == ("Search by name", "/", "Ready", "manual", "")
    assert t.steps == [{"action": "Type a name", "data": "", "expected": "Matches are listed"}]
    assert t.url == "https://shop.atlassian.invalid/browse/SHOP-1"
    assert tests["SHOP-219"].folder == "/Checkout" and tests["SHOP-219"].status == "In Review"


def test_xray_called_test_steps_are_written_out(xray):
    t = by_key(_xray_reader().read_scope(xray, "SHOP", Scope(("/Checkout/Refunds",))))["SHOP-300"]
    assert (t.status, t.labels, t.preconditions) == ("Deprecated", ["regression"], "An order that was paid.")
    assert t.steps == [{"action": "Open the order", "data": "order: 1001", "expected": "The order page opens"},
                       {"action": "Type a name", "data": "", "expected": "Matches are listed"}]
    assert t.updated_at == "2026-12-01T10:00:00.000+0000"


def test_xray_automated_and_stepless_tests_are_marked(xray):
    tests = by_key(_xray_reader().read_scope(xray, "SHOP", Scope(("/Checkout",))))
    assert (tests["SHOP-101"].kind, tests["SHOP-102"].kind) == ("automated", "automated")
    assert (tests["SHOP-103"].kind, tests["SHOP-103"].steps) == ("unknown", [])
    assert tests["SHOP-104"].kind == "manual"


def test_xray_scope_and_listing(xray):
    reader = _xray_reader()
    assert [t.key for t in reader.read_scope(xray, "SHOP", Scope(("/Sprint 12",)))] == []
    refs = reader.list_scope(xray, "SHOP", Scope(("/Checkout",)))
    assert len(refs) == 121 and {r.folder for r in refs} == {"/Checkout", "/Checkout/Refunds"}


def test_xray_saved_answers_give_the_same_tests(xray, tmp_path):
    direct = _xray_reader().read_scope(xray, "SHOP", Scope(("/Checkout/Refunds", "/Sprint 12")))
    answers = json.loads(XRAY.read_text())["answers"]
    allowed = ["list_folders", "get_tests_in_folder", "get_test", "get_test_steps"]
    for rounds in range(1, 10):
        files = AnswerFiles(tmp_path, allowed)
        try:
            carried = readers.read_all(_xray_reader(), files, "SHOP", Scope(("/Checkout/Refunds", "/Sprint 12")))
            break
        except NeedAnswers as need:
            for call in need.calls:
                text = next(x["text"] for x in answers[call["tool"]]
                            if all(call["arguments"].get(k) == v for k, v in x["when"].items()))
                (tmp_path / call["file"]).write_text(text)
    assert carried == direct and rounds <= 5
    assert isinstance(readers.reader_for("xray-cloud-plugin"), type(_xray_reader()))


def test_xray_follows_an_incomplete_folder_listing_and_lists_a_test_once(tmp_path):
    def a(when, obj):
        return {"when": when, "text": json.dumps(obj)}

    node = lambda path, kids=(): {"name": path.rsplit("/", 1)[-1] or "/", "path": path, "testsCount": 1,  # noqa: E731
                                  "children": list(kids)}
    one = lambda key: {"key": key, "summary": key, "status": "Ready", "testType": "Manual", "labels": [],  # noqa: E731
                       "description": "", "steps": [{"action": "Do", "data": "", "result": "Done"}]}
    page = lambda path, keys: a({"projectKey": "SHOP", "path": path, "start": 0},  # noqa: E731
                                {"path": path, "total": len(keys), "start": 0,
                                 "tests": [{"key": k, "summary": k} for k in keys]})
    fixture = {"tools": [], "answers": {
        "list_folders": [
            a({"projectKey": "SHOP", "path": "/"}, {"tree": node("/", [node("/A")]), "complete": False,
                                                     "pendingPaths": ["/B", "/C"]}),
            a({"projectKey": "SHOP", "path": "/B"}, {"tree": node("/B", [node("/B/Deep")]), "complete": True}),
            a({"projectKey": "SHOP", "path": "/C"}, {"tree": node("/C"), "complete": False, "pendingPaths": ["/C"]})],
        "get_tests_in_folder": [page("/", []), page("/A", ["SHOP-1"]), page("/B", ["SHOP-2", "SHOP-1"]),
                                page("/B/Deep", ["SHOP-3"]), page("/C", [])],
        "get_test": [a({"projectKey": "SHOP", "testKey": k, "detail": True}, one(k)) for k in
                     ("SHOP-1", "SHOP-2", "SHOP-3")]}}
    f = tmp_path / "x.json"
    f.write_text(json.dumps(fixture))
    with McpClient.stdio([sys.executable, str(FAKE), str(f)]) as c:
        with pytest.raises(Invalid, match="/C"):  # a folder that never completes is said, not dropped
            _xray_reader().read_scope(c, "SHOP", Scope())
        tests = _xray_reader().read_scope(c, "SHOP", Scope(("/A", "/B")))
    assert [(t.key, t.folder) for t in tests] == [("SHOP-1", "/A"), ("SHOP-2", "/B"), ("SHOP-3", "/B/Deep")]


# ---- Allure TestOps (lucius-mcp) ----

ALLURE = Path(__file__).parent / "tm_fixtures" / "allure_testops.json"


@pytest.fixture
def allure():
    with McpClient.stdio([sys.executable, str(FAKE), str(ALLURE)]) as c:
        yield c


def _allure_reader():
    from evisay.tm.readers.allure_testops import AllureTestOpsReader

    return AllureTestOpsReader()


def test_allure_reads_pages_suites_and_nested_steps(allure):
    tests = by_key(_allure_reader().read_scope(allure, "7", Scope()))
    assert sorted(tests) == ["1", "2", "3", "4"]
    t = tests["1"]
    assert (t.title, t.status, t.folder, t.preconditions, t.labels) == (
        "Pay with a saved card", "Active", "/Checkout", "A user with one saved card.", ["smoke"])
    assert t.steps == [{"action": "Open the cart", "data": "", "expected": "The cart shows 1 item"},
                       {"action": "Pay", "data": "", "expected": ""},
                       {"action": "Press Pay", "data": "", "expected": "A spinner shows"},
                       {"action": "Wait", "data": "", "expected": "The order is confirmed"}]
    assert t.url == "https://allure.invalid/project/7/test-cases/1" and t.kind == "manual"
    assert (tests["2"].folder, tests["3"].folder, tests["4"].folder) == ("/Checkout/Refunds", "/Legacy", "/")
    assert (tests["3"].status, tests["4"].kind, tests["4"].steps) == ("Outdated", "unknown", [])


def test_allure_scope_listing_and_saved_answers(allure, tmp_path):
    reader = _allure_reader()
    assert [t.key for t in reader.read_scope(allure, "7", Scope(("/Checkout",)))] == ["1", "2"]
    assert sorted((r.key, r.folder) for r in reader.list_scope(allure, "7", Scope())) == [
        ("1", "/Checkout"), ("2", "/Checkout/Refunds"), ("3", "/Legacy"), ("4", "/")]
    direct = reader.read_scope(allure, "7", Scope())
    answers = json.loads(ALLURE.read_text())["answers"]
    allowed = ["list_test_cases", "get_test_case_details", "list_test_suites", "get_test_suite_contents"]
    for rounds in range(1, 10):
        files = AnswerFiles(tmp_path, allowed)
        try:
            carried = readers.read_all(_allure_reader(), files, "7", Scope())
            break
        except NeedAnswers as need:
            for call in need.calls:
                obj = next(x["structured"] for x in answers[call["tool"]]
                           if all(call["arguments"].get(k) == v for k, v in x["when"].items()))
                (tmp_path / call["file"]).write_text(json.dumps(obj))
    assert carried == direct and rounds <= 5
    assert isinstance(readers.reader_for("lucius-mcp"), type(_allure_reader()))


class _Answers:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def call(self, tool, arguments=None):
        self.calls.append((tool, arguments))
        value = self.answers[tool]
        return type("R", (), {"json": lambda _self: value})()


def test_testrail_lists_projects_and_statuses():
    c = _Answers({"query_project": {"projects": [{"id": 1, "name": "Shop", "suite_mode": 1}]},
                  "get_statuses": [{"id": 1, "name": "passed", "label": "Passed"}, {"id": 5, "name": "failed"}]})
    assert TestRailReader().list_projects(c) == [{"id": "1", "name": "Shop"}]
    assert c.calls[0] == ("query_project", {"payload": {"action": "many"}})
    assert TestRailReader().list_statuses(c) == ["Passed", "failed"]
    bare = _Answers({"query_project": [{"id": 2, "name": "Admin"}], "get_statuses": {"statuses": [{"label": "Blocked"}]}})
    assert TestRailReader().list_projects(bare) == [{"id": "2", "name": "Admin"}]
    assert TestRailReader().list_statuses(bare) == ["Blocked"]


def test_testrail_lists_automation_fields():
    c = _Answers({"get_case_fields": [
        {"system_name": "custom_automation_type", "label": "Automation type", "type_id": 6,
         "configs": [{"options": {"items": "1, None\n2, Automated"}}]},
        {"system_name": "custom_is_auto", "label": "Is automated", "type_id": 5, "configs": []},
        {"system_name": "custom_notes", "label": "Notes", "type_id": 3, "configs": [{"options": {}}]}]})
    assert TestRailReader().list_automation_fields(c, "7") == [
        {"field": "custom_automation_type", "label": "Automation type",
         "options": [{"value": "1", "label": "None"}, {"value": "2", "label": "Automated"}]},
        {"field": "custom_is_auto", "label": "Is automated",
         "options": [{"value": "true", "label": "yes"}, {"value": "false", "label": "no"}]}]
    assert c.calls == [("get_case_fields", {"project_id": 7})]  # only the project's fields
    c.calls.clear()
    TestRailReader().list_automation_fields(c)
    assert c.calls == [("get_case_fields", {})]


# ---- the automated rule ----

STEP = [{"content": "Do", "expected": "Done"}]


class _One:
    """A client that answers each call with the next canned answer."""

    def __init__(self, *answers):
        self.seq = iter(answers)

    def call(self, tool, arguments=None):
        value = next(self.seq)
        return type("R", (), {"json": lambda _s: value})()


def _testrail_with(monkeypatch, cases, rule=None):
    reader = TestRailReader()
    asked = []

    def cases_(client, project, fields):
        asked.append(fields)
        return [(c, "/") for c in cases]

    monkeypatch.setattr(reader, "_cases", cases_)
    reader._case_url = None
    return by_key(reader.read_scope(None, "1", Scope(), automated=rule)), asked


def test_testrail_rule_matches_int_values(monkeypatch):
    rule = {"field": "custom_automation_type", "values": ["2"]}
    cases = [{"id": 1, "title": "A", "custom_automation_type": 2, "custom_steps_separated": STEP},
             {"id": 2, "title": "B", "custom_automation_type": 1, "custom_steps_separated": STEP}]
    tests, asked = _testrail_with(monkeypatch, cases, rule)
    assert (tests["C1"].kind, tests["C2"].kind) == ("automated", "manual")
    assert "custom_automation_type" in asked[0] and "custom_case_is_automated" in asked[0]  # the rule's field is asked for
    plain, asked = _testrail_with(monkeypatch, cases)
    assert asked[0] == testrail.FIELDS and plain["C1"].kind == "manual"  # no rule: today's fields and logic


def test_testrail_is_automated_checkbox_by_default(client):
    tests = by_key(TestRailReader().read_scope(client, "1", Scope()))
    assert tests["C102"].steps and tests["C102"].kind == "automated"  # the box is ticked, though steps are written
    assert tests["C101"].kind == "manual"  # unticked with steps stays manual


def test_xray_custom_steps_type_is_manual(monkeypatch):
    from evisay.tm.readers import ToolRef

    steps = [{"action": "Do", "data": "", "result": "Done"}]
    detail = lambda t: {"summary": "x", "testType": t, "steps": steps}  # noqa: E731
    reader = _xray_reader()
    monkeypatch.setattr(reader, "_refs", lambda *a: [ToolRef(f"S-{n}", "/") for n in (1, 2, 3, 4)])
    c = _One(detail({"name": "Regression", "kind": "Steps"}), detail({"name": "API", "kind": "Unstructured"}),
             detail({"name": "BDD", "kind": "Gherkin"}), detail("Manual"))
    tests = by_key(reader.read_scope(c, "SHOP", Scope()))
    assert [tests[k].kind for k in ("S-1", "S-2", "S-3", "S-4")] == ["manual", "automated", "automated", "manual"]


def test_xray_rule_on_the_type_name(monkeypatch):
    from evisay.tm.readers import ToolRef

    reader = _xray_reader()
    monkeypatch.setattr(reader, "_refs", lambda *a: [ToolRef("S-1", "/")])
    d = {"summary": "x", "testType": {"name": "Smoke", "kind": "Steps"},
         "steps": [{"action": "Do", "data": "", "result": "Done"}]}
    rule = {"field": "testType.name", "values": ["smoke"]}
    assert by_key(reader.read_scope(_One(d), "SHOP", Scope(), automated=rule))["S-1"].kind == "automated"


def test_allure_automated_flag(monkeypatch):
    reader = _allure_reader()
    monkeypatch.setattr(reader, "_refs", lambda *a: [({"id": 1, "name": "A"}, "/"), ({"id": 2, "name": "B"}, "/")])
    c = _One({"name": "A", "automated": True, "steps": STEP}, {"name": "B", "automated": False, "steps": STEP})
    tests = by_key(reader.read_scope(c, "7", Scope()))
    assert (tests["1"].kind, tests["2"].kind) == ("automated", "manual")


def test_is_automated_decisions():
    from evisay.tm.automation import is_automated

    assert is_automated("testrail", {"custom_case_is_automated": True}, None) is True
    assert is_automated("testrail", {"custom_testrail_bdd_scenario": "Given"}, None) is True
    assert is_automated("testrail", {"custom_case_is_automated": False}, None) is None
    assert is_automated("testrail", {"flag": True}, {"field": "flag", "values": ["true"]}) is True
    assert is_automated("testrail", {"flag": False}, {"field": "flag", "values": ["true"]}) is False
    assert is_automated("testrail", {}, {"field": "flag", "values": ["true"]}) is None
    assert is_automated("allure-testops", {"automated": "yes"}, None) is None
    assert is_automated("xray-cloud", {"testType": "Cucumber"}, None) is True
    assert is_automated("xray-cloud", {}, None) is False
    assert is_automated("other", {"automated": True}, None) is None
