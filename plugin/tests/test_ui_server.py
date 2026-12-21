"""The local web UI server: one-time login, Host/Origin/X-Evisay checks, the JSON API, and `evisay ui`."""
import http.client
import json
import os
import signal
import subprocess
import sys
import time

import pytest

import re

from evisay import config, paths, secrets
from evisay.models import Step
from evisay.ui.server import UIServer
from conftest import pass_step, pass_steps, start_video

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
def ui(svc):
    srv = UIServer(lambda: svc)
    port = srv.start()
    yield srv, port
    srv.stop()


def call(port, method, path, body=None, *, host=None, cookie=None, origin=None, xevisay=None, raw=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"Host": host or f"127.0.0.1:{port}"}
    if cookie:
        headers["Cookie"] = cookie
    if origin:
        headers["Origin"] = origin
    if xevisay:
        headers["X-Evisay"] = xevisay
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    if data is not None:
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=headers)
    resp = conn.getresponse()
    payload = resp.read()
    conn.close()
    return resp, payload


def js(payload):
    return json.loads(payload)


def login(srv, port, key=None):
    key = key or srv.new_login_key()
    resp, _ = call(port, "POST", "/login", {"key": key}, origin=f"http://127.0.0.1:{port}")
    assert resp.status == 204
    return resp.getheader("Set-Cookie").split(";", 1)[0]


def get(port, path, cookie, **kw):
    return call(port, "GET", path, cookie=cookie, **kw)


def post(port, path, body, cookie, **kw):
    kw.setdefault("origin", f"http://127.0.0.1:{port}")
    kw.setdefault("xevisay", "1")
    return call(port, "POST", path, body, cookie=cookie, **kw)


def mk(svc, title="Owner shares", basis="rule", approve=True):
    t = svc.draft_test("ACME", title, "", [Step("Share", "Shared", basis=basis)], story_ref="ACME-1")
    return svc.approve_test(t.key, 1) if approve else t


def test_api_requires_cookie(ui, project):
    srv, port = ui
    resp, payload = get(port, "/api/projects", None)
    assert resp.status == 401 and js(payload)["ok"] is False
    resp, _ = get(port, "/api/projects", "evisay_%d=forged" % port)
    assert resp.status == 401
    cookie = login(srv, port)
    resp, payload = get(port, "/api/projects", cookie)
    assert resp.status == 200 and [p["key"] for p in js(payload)["projects"]] == ["ACME"]


def test_login_cookie_flags(ui):
    srv, port = ui
    resp, _ = call(port, "POST", "/login", {"key": srv.new_login_key()}, origin=f"http://127.0.0.1:{port}")
    flags = [f.strip().lower() for f in resp.getheader("Set-Cookie").split(";")]
    assert "httponly" in flags and "samesite=strict" in flags and "path=/" in flags


def test_login_key_is_one_time(ui, project):
    srv, port = ui
    key = srv.new_login_key()
    login(srv, port, key)
    resp, payload = call(port, "POST", "/login", {"key": key}, origin=f"http://127.0.0.1:{port}")
    assert resp.status == 403 and resp.getheader("Set-Cookie") is None
    assert js(payload)["ok"] is False
    resp, _ = call(port, "POST", "/login", {"key": "made-up"}, origin=f"http://127.0.0.1:{port}")
    assert resp.status == 403
    resp, _ = call(port, "POST", "/login", {"key": srv.new_login_key()})  # no Origin: refused
    assert resp.status == 403


def test_login_page_reads_fragment(ui):
    _, port = ui
    resp, payload = call(port, "GET", "/login")
    assert resp.status == 200 and b"location.hash" in payload
    assert "script-src" in resp.getheader("Content-Security-Policy")


def test_wrong_host_refused(ui, project):
    srv, port = ui
    cookie = login(srv, port)
    resp, _ = get(port, "/api/projects", cookie, host=f"localhost:{port}")
    assert resp.status == 200
    for host in (f"evil.example:{port}", "127.0.0.1", f"127.0.0.1:{port + 1}", f"attacker.localhost:{port}"):
        resp, _ = get(port, "/api/projects", cookie, host=host)
        assert resp.status == 403, host
    resp, _ = call(port, "GET", "/", host=f"evil.example:{port}")
    assert resp.status == 403
    resp, _ = call(port, "POST", "/login", {"key": srv.new_login_key()}, host=f"evil.example:{port}",
                   origin=f"http://evil.example:{port}")
    assert resp.status == 403


def test_write_needs_origin_and_x_evisay(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    body = {"name": "Smoke"}
    resp, _ = post(port, "/api/p/ACME/sets", body, cookie, origin=None)
    resp2, _ = call(port, "POST", "/api/p/ACME/sets", body, cookie=cookie, xevisay="1")
    assert resp.status == resp2.status == 403
    resp, _ = post(port, "/api/p/ACME/sets", body, cookie, origin="http://evil.example")
    assert resp.status == 403
    resp, _ = post(port, "/api/p/ACME/sets", body, cookie, origin=f"http://localhost:{port}")  # Host is 127.0.0.1
    assert resp.status == 403
    resp, _ = post(port, "/api/p/ACME/sets", body, cookie, xevisay="0")
    assert resp.status == 403
    resp, _ = call(port, "POST", "/api/p/ACME/sets", body, cookie=cookie, origin=f"http://127.0.0.1:{port}")
    assert resp.status == 403
    resp, _ = post(port, "/api/p/ACME/sets", body, None)
    assert resp.status == 401
    assert svc.list_sets("ACME") == []
    resp, payload = post(port, "/api/p/ACME/sets", body, cookie)
    assert resp.status == 200 and js(payload)["set"]["key"] == "ACME-S1"
    resp, _ = post(port, "/api/p/ACME/sets", None, cookie, raw=b"not json")
    assert resp.status == 400


def _approval_note(svc, key, version):
    with svc.db.connect() as conn:
        return conn.execute("""select a.note from approvals a join test_versions v on v.id = a.subject_id
                               join tests t on t.id = v.test_id where t.key = %s and v.version = %s""",
                            (key, version)).fetchone()["note"]


def test_approve_via_ui_records_note(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    plain = mk(svc, "Plain", approve=False)
    observed = mk(svc, "Observed", basis="observed", approve=False)
    resp, payload = post(port, f"/api/tests/{plain.key}/approve", {"version": 1}, cookie)
    assert resp.status == 200 and js(payload)["test"]["status"] == "approved"
    assert _approval_note(svc, plain.key, 1) == "via: ui"
    resp, payload = post(port, f"/api/tests/{observed.key}/approve", {"version": 1, "accept_observed": False}, cookie)
    assert resp.status == 403 and js(payload)["error"]["code"] == "not_approved"
    assert svc.get_test(observed.key).status == "draft"
    resp, _ = post(port, f"/api/tests/{observed.key}/approve", {"version": 1, "accept_observed": True}, cookie)
    assert resp.status == 200
    assert _approval_note(svc, observed.key, 1).startswith("via: ui")
    resp, payload = post(port, "/api/tests/ACME-T99/approve", {"version": 1}, cookie)
    assert resp.status == 404 and js(payload)["error"]["code"] == "not_found"
    resp, payload = post(port, f"/api/tests/{plain.key}/approve", {"version": "1"}, cookie)
    assert resp.status == 400


def test_approvals_decide_many_each_via_ui_and_reports_skipped(ui, svc, project):
    """Bulk decisions from the Approvals page: each item goes through the same decision as one click, with via: ui. An
    item that cannot be decided (observed steps not accepted, changed meanwhile) is skipped with its reason; the rest
    still are."""
    srv, port = ui
    cookie = login(srv, port)
    plain = mk(svc, "Plain", approve=False)
    observed = mk(svc, "Observed", basis="observed", approve=False)
    kb = svc.propose_knowledge("ACME", "domain_rule", "Currency", "Prices show a currency", [])
    area = svc.propose_area("ACME", "Checkout")
    sugg = svc.suggest_area(plain.key, None, "Sharing", "shares things")
    items = [{"kind": "test", "ref": plain.key, "version": 1, "verb": "approve"},
             {"kind": "test", "ref": observed.key, "version": 1, "verb": "approve"},
             {"kind": "knowledge", "ref": str(kb.item_id), "version": 1, "verb": "confirm"},
             {"kind": "area", "ref": area.key, "version": area.version, "verb": "confirm"},
             {"kind": "suggestion", "ref": str(sugg.id), "verb": "dismiss"},
             {"kind": "knowledge", "ref": str(kb.item_id), "version": 1, "verb": "confirm"}]
    resp, payload = post(port, "/api/p/ACME/approvals/decide", {"items": items}, cookie)
    assert resp.status == 200, payload
    out = js(payload)
    assert [d["ref"] for d in out["done"]] == [plain.key, str(kb.item_id), area.key, str(sugg.id)]
    assert [s["item"]["ref"] for s in out["skipped"]] == [observed.key, str(kb.item_id)]
    assert "observed" in out["skipped"][0]["reason"]
    assert svc.get_test(plain.key).status == "approved" and _approval_note(svc, plain.key, 1) == "via: ui"
    assert svc.get_test(observed.key).status == "draft"
    assert [r.note for r in svc.knowledge_history(kb.item_id)] == [None, "via: ui"]
    resp, payload = post(port, "/api/p/ACME/approvals/decide",
                         {"items": [items[1]], "accept_observed": True}, cookie)
    assert resp.status == 200 and [d["ref"] for d in js(payload)["done"]] == [observed.key]
    for bad in ({"items": []}, {"items": [{"kind": "question", "ref": "x", "verb": "answer"}]},
                {"items": [{"kind": "test", "ref": plain.key, "verb": "dispute", "version": 1}]},
                {"items": [{"kind": "test", "ref": plain.key, "verb": "approve"}]}):
        assert post(port, "/api/p/ACME/approvals/decide", bad, cookie)[0].status == 400, bad


def test_sessions_close_many_and_cancel_many(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    a, b, c = (svc.open_session("ACME", f"ACME-{n}", "A", "analysis") for n in (11, 12, 13))
    svc.close_session(c.key)
    resp, payload = post(port, "/api/p/ACME/sessions/close-many", {"keys": [a.key, c.key]}, cookie)
    assert resp.status == 200, payload
    out = js(payload)
    assert out["done"] == [a.key] and out["skipped"][0]["key"] == c.key and "already" in out["skipped"][0]["reason"]
    assert svc.get_session(a.key).display_status == "Done"
    resp, payload = post(port, "/api/p/ACME/sessions/close-many", {"keys": [b.key], "cancel": True}, cookie)
    assert js(payload)["done"] == [b.key] and svc.get_session(b.key).display_status == "Cancelled"
    assert post(port, "/api/p/ACME/sessions/close-many", {"keys": []}, cookie)[0].status == 400


def test_cli_approval_note_unchanged(svc, project):
    t = mk(svc, "Cli", basis="observed", approve=False)
    svc.approve_test(t.key, 1, accept_observed=True)
    assert _approval_note(svc, t.key, 1) == "accept_observed"


def test_bulk_endpoint_all_matching(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    for title in ("Price list", "Price tag", "Cart"):
        mk(svc, title)
    svc.create_set("ACME", "Smoke")
    sel = {"filter": {"q": "price", "group": "none"}}
    resp, payload = post(port, "/api/p/ACME/bulk", {"action": "add_to_set", "selection": sel, "target": "ACME-S1"},
                         cookie)
    assert resp.status == 200 and js(payload)["applied"] == 2
    assert svc.get_set("ACME-S1").test_keys == ["ACME-T1", "ACME-T2"]
    resp, payload = post(port, "/api/p/ACME/bulk",
                         {"action": "add_to_set", "selection": {"keys": ["ACME-T3", "ACME-T404"]}, "target": "ACME-S1"},
                         cookie)
    assert resp.status == 404 and "ACME-T404" in js(payload)["error"]["message"]
    assert svc.get_set("ACME-S1").test_keys == ["ACME-T1", "ACME-T2"]
    resp, payload = get(port, "/api/p/ACME/tests?q=price&size=50&page=1&group=none", cookie)
    assert js(payload)["total"] == 2
    resp, _ = get(port, "/api/p/ACME/tests?size=75", cookie)
    assert resp.status == 400
    resp, payload = get(port, "/api/p/ACME/groups?group=set", cookie)
    assert [g["key"] for g in js(payload)["groups"]] == ["ACME-S1"]


def test_evidence_served_by_id_only(ui, svc, project, tmp_path):
    srv, port = ui
    cookie = login(srv, port)
    t = mk(svc)
    run = svc.start_run(t.key, 1, "local")
    f = tmp_path / "shot.png"
    f.write_bytes(PNG)
    ev = svc.add_evidence(run.id, f, "after share")
    resp, payload = get(port, f"/api/evidence/{ev.id}", cookie)
    assert resp.status == 200 and payload == PNG and resp.getheader("Content-Type") == "image/png"
    resp, _ = get(port, f"/api/evidence/{ev.id}", None)
    assert resp.status == 401
    resp, _ = get(port, "/api/evidence/00000000-0000-0000-0000-000000000000", cookie)
    assert resp.status == 404
    for bad in ("not-a-uuid", f"{ev.id}/../../secrets.yml", "..%2F..%2Fsecrets.yml", str(f)):
        resp, _ = get(port, f"/api/evidence/{bad}", cookie)
        assert resp.status in (400, 404), bad
    resp, payload = get(port, f"/api/runs/{run.id}", cookie)
    assert resp.status == 200 and js(payload)["run"]["evidence"][0]["label"] == "after share"


def _page_html_evidence(svc, tmp_path):
    t = mk(svc)
    run = svc.start_run(t.key, 1, "local")
    f = tmp_path / "page.html"
    f.write_text("<html><body><h1>Saved</h1><script>alert(1)</script></body></html>")
    return run, svc.add_evidence(run.id, f, "saved page")


def test_page_html_view_headers(ui, svc, project, tmp_path):
    srv, port = ui
    cookie = login(srv, port)
    _, ev = _page_html_evidence(svc, tmp_path)
    resp, payload = get(port, f"/api/evidence/{ev.id}/view", cookie)
    assert resp.status == 200
    assert resp.getheader("Content-Security-Policy") == (
        "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'")
    assert resp.getheader("Content-Type") == "text/html; charset=utf-8"
    assert resp.getheader("X-Content-Type-Options") == "nosniff"
    assert resp.getheader("Content-Disposition") is None and resp.getheader("Accept-Ranges") is None
    text = payload.decode()
    assert text.startswith("<p style=") and "Saved page HTML, redacted by Evisay." in text.split("</p>")[0]
    assert "<h1>Saved</h1>" in text.split("</p>", 1)[1] and "alert(1)" not in text  # stored redacted
    resp, _ = get(port, f"/api/evidence/{ev.id}/view", None)
    assert resp.status == 401


def test_view_refuses_non_page_html(ui, svc, project, tmp_path):
    srv, port = ui
    cookie = login(srv, port)
    t = mk(svc)
    run = svc.start_run(t.key, 1, "local")
    shot = tmp_path / "shot.png"
    shot.write_bytes(PNG)
    log = tmp_path / "console.txt"
    log.write_text("log line")
    s = svc.add_evidence(run.id, shot, "shot")
    c = svc.add_evidence(run.id, log, "console", kind="console")
    for ev in (s, c):
        resp, payload = get(port, f"/api/evidence/{ev.id}/view", cookie)
        assert resp.status == 404 and b"not page HTML" in payload
    resp, _ = get(port, "/api/evidence/00000000-0000-0000-0000-000000000000/view", cookie)
    assert resp.status == 404


def test_legacy_null_kind_html_counts_as_page_html(ui, svc, project, tmp_path):
    srv, port = ui
    cookie = login(srv, port)
    _, ev = _page_html_evidence(svc, tmp_path)
    with svc.db.connect() as conn:
        conn.execute("update evidence set kind = null where id = %s", (ev.id,))
    resp, _ = get(port, f"/api/evidence/{ev.id}/view", cookie)
    assert resp.status == 200


def test_plain_route_still_downloads_page_html(ui, svc, project, tmp_path):
    srv, port = ui
    cookie = login(srv, port)
    _, ev = _page_html_evidence(svc, tmp_path)
    resp, _ = get(port, f"/api/evidence/{ev.id}", cookie)
    assert resp.status == 200 and resp.getheader("Content-Disposition") == "attachment"
    assert resp.getheader("Content-Security-Policy").startswith("sandbox")


def _evidence(svc, tmp_path, data=b"0123456789"):
    t = mk(svc)
    run = svc.start_run(t.key, 1, "local")
    f = tmp_path / "log.txt"
    f.write_bytes(data)
    return svc.add_evidence(run.id, f, "log").id


def _range(port, path, cookie, rng):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"Host": f"127.0.0.1:{port}", "Cookie": cookie}
    if rng:
        headers["Range"] = rng
    conn.request("GET", path, headers=headers)
    resp = conn.getresponse()
    payload = resp.read()
    conn.close()
    return resp, payload


@pytest.mark.parametrize("rng,status,body,crange", [
    (None, 200, b"0123456789", None),
    ("bytes=2-5", 206, b"2345", "bytes 2-5/10"),
    ("bytes=7-", 206, b"789", "bytes 7-9/10"),
    ("bytes=-3", 206, b"789", "bytes 7-9/10"),
    ("bytes=5-99", 206, b"56789", "bytes 5-9/10"),
    ("bytes=10-", 416, b"", "bytes */10"),
    ("bytes=-0", 416, b"", "bytes */10"),
    ("bytes=5-2", 416, b"", "bytes */10"),
    ("bytes=0-1,4-5", 200, b"0123456789", None),
    ("items=0-1", 200, b"0123456789", None),
])
def test_evidence_byte_ranges(ui, svc, project, tmp_path, rng, status, body, crange):
    srv, port = ui
    cookie = login(srv, port)
    eid = _evidence(svc, tmp_path)
    resp, payload = _range(port, f"/api/evidence/{eid}", cookie, rng)
    assert resp.status == status
    if status != 416:
        assert payload == body
    assert resp.getheader("Content-Range") == crange
    assert resp.getheader("Accept-Ranges") == "bytes"
    assert resp.getheader("X-Content-Type-Options") == "nosniff"
    assert "sandbox" in resp.getheader("Content-Security-Policy")
    if status == 206:
        assert resp.getheader("Content-Length") == str(len(body))


def test_evidence_outside_store_refused(ui, svc, project, tmp_path):
    srv, port = ui
    cookie = login(srv, port)
    t = mk(svc)
    run = svc.start_run(t.key, 1, "local")
    f = tmp_path / "shot.png"
    f.write_bytes(PNG)
    ev = svc.add_evidence(run.id, f, "after share")
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"SECRET")
    with svc.db.connect() as conn:  # the stored path is never read for serving
        conn.execute("update evidence set path = %s where id = %s", (str(outside), ev.id))
    resp, body = get(port, f"/api/evidence/{ev.id}", cookie)
    assert resp.status == 200 and body != b"SECRET" and body == PNG


def test_agent_written_evidence_cannot_script_the_ui(ui, svc, project, tmp_path):
    srv, port = ui
    cookie = login(srv, port)
    t = mk(svc)
    run = svc.start_run(t.key, 1, "local")
    f = tmp_path / "page.html"
    f.write_text("<script>fetch('/api/tests/ACME-T1/approve', {method: 'POST'})</script>")
    ev = svc.add_evidence(run.id, f, "saved page")
    resp, _ = get(port, f"/api/evidence/{ev.id}", cookie)
    assert resp.status == 200
    assert resp.getheader("Content-Security-Policy").startswith("sandbox")
    assert resp.getheader("Content-Disposition") == "attachment"
    assert resp.getheader("X-Content-Type-Options") == "nosniff"


def test_static_only_from_package(ui):
    _, port = ui
    resp, payload = call(port, "GET", "/")
    assert resp.status == 200 and b"<html" in payload.lower()
    for bad in ("/static/../server.py", "/static/..%2Fserver.py", "/static/%2e%2e/server.py", "/static//etc/passwd",
                "/static/../../ui/server.py", "/static/", "/static/nope.js", "/server.py"):
        resp, _ = call(port, "GET", bad)
        assert resp.status == 404, bad
    resp, payload = call(port, "GET", "/static/index.html")
    assert resp.status == 200


def test_read_routes(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    t = mk(svc)
    svc.revise_test(t.key, 1, title="Owner shares twice")
    s = svc.create_set("ACME", "Smoke")
    svc.add_to_set(s.key, [t.key])
    p = svc.create_plan("ACME", "Release")
    svc.add_to_plan(p.key, [t.key])
    item = svc.propose_knowledge("ACME", "domain_rule", "Sharing", "Owners share", [])
    question = svc.open_question("ACME", "Who may share?")
    body = js(get(port, f"/api/tests/{t.key}", cookie)[1])
    assert body["test"]["version"] == 2
    assert body["versions"] == [{"version": 1, "status": "approved"}, {"version": 2, "status": "draft"}]
    assert body["sets"] == [s.key] and body["plans"] == [p.key]
    assert body["marks"] == {"obsolete": False, "needs_change": None}
    assert js(get(port, f"/api/tests/{t.key}/versions/1", cookie)[1])["test"]["title"] == "Owner shares"
    assert get(port, f"/api/tests/{t.key}/versions/9", cookie)[0].status == 404
    assert get(port, f"/api/tests/{t.key}/versions/x", cookie)[0].status == 404
    assert js(get(port, f"/api/tests/{t.key}/executions", cookie)[1])["executions"] == []
    assert js(get(port, "/api/p/ACME/summary", cookie)[1])["summary"]["tests"] == 1
    assert [x["key"] for x in js(get(port, "/api/p/ACME/sets", cookie)[1])["sets"]] == [s.key]
    assert js(get(port, f"/api/sets/{s.key}", cookie)[1])["set"]["test_keys"] == [t.key]
    assert [x["key"] for x in js(get(port, "/api/p/ACME/plans", cookie)[1])["plans"]] == [p.key]
    plan = js(get(port, f"/api/plans/{p.key}", cookie)[1])
    assert plan["plan"]["key"] == p.key and plan["standing"][0]["verdict"] == "not_run" and plan["history"] == []
    assert js(get(port, "/api/p/ACME/executions", cookie)[1])["executions"] == []
    assert get(port, "/api/executions/ACME-E9", cookie)[0].status == 404
    inbox = js(get(port, "/api/p/ACME/approvals", cookie)[1])
    assert [x["key"] for x in inbox["tests"]] == [t.key] and len(inbox["knowledge"]) == 1
    assert get(port, "/api/p/NOPE/summary", cookie)[0].status == 404
    assert get(port, "/api/nothing", cookie)[0].status == 404
    # knowledge and questions from the inbox
    resp, payload = post(port, f"/api/knowledge/{item.item_id}/confirm", {"base_version": 1}, cookie)
    assert resp.status == 200 and js(payload)["knowledge"]["status"] == "confirmed"
    resp, _ = post(port, f"/api/knowledge/{item.item_id}/dispute", {"base_version": 1}, cookie)
    assert resp.status == 409
    resp, payload = post(port, f"/api/questions/{question.id}/answer", {"resolution": "Owners only"}, cookie)
    assert resp.status == 200 and js(payload)["question"]["status"] == "resolved"


def test_write_routes(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    area = svc.propose_area("ACME", "Cart")
    t = svc.draft_test("ACME", "Add", "", [Step("a", "b")], story_ref="ACME-1", area_ref=area.key)
    svc.approve_test(t.key, 1)
    ok = lambda r: (r[0].status, js(r[1]))  # noqa: E731
    st, b = ok(post(port, f"/api/tests/{t.key}/mark", {"mark": "needs_change", "note": "wording"}, cookie))
    assert st == 200 and b["marks"]["needs_change"]["note"] == "wording"
    st, b = ok(post(port, f"/api/tests/{t.key}/mark", {"mark": "clear_needs_change"}, cookie))
    assert b["marks"]["needs_change"] is None
    assert ok(post(port, f"/api/tests/{t.key}/mark", {"mark": "obsolete"}, cookie))[1]["marks"]["obsolete"] is True
    assert ok(post(port, f"/api/tests/{t.key}/mark", {"mark": "restore"}, cookie))[1]["marks"]["obsolete"] is False
    assert ok(post(port, f"/api/tests/{t.key}/mark", {"mark": "approve"}, cookie))[0] == 400
    st, b = ok(post(port, "/api/p/ACME/sets/suggested", {"area_keys": [area.key]}, cookie))
    assert st == 200 and b["sets"][0]["test_keys"] == [t.key] and b["sets"][0]["name"] == "Cart"
    set_key = b["sets"][0]["key"]
    assert ok(post(port, f"/api/sets/{set_key}/rename", {"name": "Cart smoke"}, cookie))[1]["set"]["name"] == "Cart smoke"
    assert ok(post(port, f"/api/sets/{set_key}/archive", {}, cookie))[1]["set"]["archived"] is True
    st, b = ok(post(port, "/api/p/ACME/plans", {"name": "Release", "links": [{"key": "ACME-1", "kind": "story"}]},
                    cookie))
    assert st == 200 and b["plan"]["links"] == [{"key": "ACME-1", "kind": "story"}]
    plan_key = b["plan"]["key"]
    assert ok(post(port, f"/api/plans/{plan_key}/rename", {"name": "R2"}, cookie))[1]["plan"]["name"] == "R2"
    assert len(ok(post(port, f"/api/plans/{plan_key}/link", {"key": "ACME-2", "kind": "bug"}, cookie))[1]["plan"]["links"]) == 2
    assert len(ok(post(port, f"/api/plans/{plan_key}/unlink", {"key": "ACME-2"}, cookie))[1]["plan"]["links"]) == 1
    assert ok(post(port, "/api/p/ACME/sets/suggested", {"area_keys": "x"}, cookie))[0] == 400


def test_no_route_runs_tests(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    # Manual runs are the only runs the UI records (POST /api/p/ACME/executions and /manual-runs, see the manual
    # execution tests); nothing here starts an agent or a rerun.
    for path in ("/api/executions/ACME-E1/rerun", "/api/runs", "/api/tests/ACME-T1/run", "/api/runs/start"):
        assert post(port, path, {}, cookie)[0].status == 404, path
    assert call(port, "PUT", "/api/p/ACME/sets", {}, cookie=cookie)[0].status in (404, 405)


def test_no_control_routes_and_instance_grants_nothing(ui, svc):
    srv, port = ui
    for path in ("/control/login-key", "/control/stop"):
        assert call(port, "POST", path)[0].status == 404, path
    resp, payload = call(port, "GET", "/instance")
    assert resp.status == 200 and js(payload)["instance"] == srv.instance and len(srv.instance) == 32
    assert call(port, "GET", "/api/projects", cookie=f"evisay_{port}={srv.instance}")[0].status == 401
    assert call(port, "GET", "/instance", host=f"evil.example:{port}")[0].status == 403


# ---- `evisay ui` ----

@pytest.fixture
def opened(monkeypatch):
    import webbrowser

    urls = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: urls.append(url) or True)
    return urls


def _ui_json():
    return json.loads(paths.ui_state_file().read_text())


def _alive(pid):
    try:
        os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.fixture
def stop_ui():
    yield
    f = paths.ui_state_file()
    if f.exists():
        pid = json.loads(f.read_text())["pid"]
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


def test_ui_command_prints_no_key(run_cli, project, opened, capsys, stop_ui):
    out = run_cli("ui", "--project", "ACME")
    st = _ui_json()
    assert out == {"ok": True, "url": f"http://127.0.0.1:{st['port']}/", "running": True}
    assert len(opened) == 1
    url = opened[0]
    assert url.startswith(f"http://127.0.0.1:{st['port']}/login?project=ACME#")
    key = url.split("#", 1)[1]
    assert len(key) >= 32
    assert key not in json.dumps(out)
    assert oct(paths.ui_state_file().stat().st_mode & 0o777) == "0o600"
    assert set(st) == {"port", "pid", "instance"}
    ps = subprocess.run(["ps", "-p", str(st["pid"]), "-o", "command="], capture_output=True, text=True).stdout
    assert "evisay.ui.server" in ps and key not in ps  # never in the server's argv
    for f in paths.home().rglob("*"):
        if f.is_file() and f.stat().st_size < 10_000_000:
            assert key.encode() not in f.read_bytes(), f
    # the key works once, from the browser
    resp, _ = call(st["port"], "POST", "/login", {"key": key}, origin=f"http://127.0.0.1:{st['port']}")
    assert resp.status == 204
    cookie = resp.getheader("Set-Cookie").split(";", 1)[0]
    resp, payload = get(st["port"], "/api/projects", cookie)  # the detached server reaches the configured database
    assert resp.status == 200 and [p["key"] for p in js(payload)["projects"]] == ["ACME"]


def test_ui_without_a_browser_says_so_and_still_hides_the_key(run_cli, project, monkeypatch, stop_ui):
    import webbrowser

    urls = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: urls.append(url) or False)
    out = run_cli("ui")
    st = _ui_json()
    assert out == {"ok": True, "url": f"http://127.0.0.1:{st['port']}/", "running": True, "opened": False,
                   "hint": "No browser could be opened; run evisay ui on a machine with a browser"}
    assert urls[0].split("#", 1)[1] not in json.dumps(out)


def test_second_ui_replaces_server_and_old_session_ends(run_cli, project, opened, stop_ui):
    run_cli("ui")
    first = _ui_json()
    old_key = opened[0].split("#", 1)[1]
    origin = f"http://127.0.0.1:{first['port']}"
    resp, _ = call(first["port"], "POST", "/login", {"key": old_key}, origin=origin)
    old_cookie = resp.getheader("Set-Cookie").split(";", 1)[0]
    run_cli("ui")
    second = _ui_json()
    assert second["pid"] != first["pid"] and second["instance"] != first["instance"]
    for _ in range(50):
        if not _alive(first["pid"]):
            break
        time.sleep(0.1)
    assert not _alive(first["pid"])
    assert len(opened) == 2 and opened[0] != opened[1]
    assert opened[1].startswith(f"http://127.0.0.1:{second['port']}/login#")
    resp, _ = get(second["port"], "/api/projects", old_cookie)
    assert resp.status == 401
    new_key = opened[1].split("#", 1)[1]
    resp, _ = call(second["port"], "POST", "/login", {"key": new_key}, origin=f"http://127.0.0.1:{second['port']}")
    assert resp.status == 204


def test_ui_never_signals_a_pid_that_is_not_its_server(run_cli, project, opened, stop_ui):
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        f = paths.ui_state_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"port": 1, "pid": other.pid, "instance": "x" * 32}))
        run_cli("ui")
        assert other.poll() is None  # a recycled pid is left alone
        assert _ui_json()["pid"] != other.pid
    finally:
        other.kill()
        other.wait()


def test_stale_ui_json_is_replaced(run_cli, project, opened, stop_ui):
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    f = paths.ui_state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"port": 1, "pid": dead.pid, "instance": "old"}))
    run_cli("ui")
    st = _ui_json()
    assert st["pid"] != dead.pid and st["instance"] != "old" and st["port"] != 1
    assert _alive(st["pid"])
    assert opened[0].startswith(f"http://127.0.0.1:{st['port']}/login#")


def test_ui_stop(run_cli, project, opened):
    run_cli("ui")
    st = _ui_json()
    out = run_cli("ui", "--stop")
    assert out["ok"] is True and out["running"] is False
    assert not paths.ui_state_file().exists()
    for _ in range(50):
        if not _alive(st["pid"]):
            break
        time.sleep(0.1)
    assert not _alive(st["pid"])
    assert run_cli("ui", "--stop")["running"] is False  # nothing running: still fine


def test_session_expires_when_idle(ui, project, monkeypatch):
    from evisay.ui import server as server_mod

    srv, port = ui
    cookie = login(srv, port)
    now = server_mod._now()
    monkeypatch.setattr(server_mod, "_now", lambda: now + server_mod.SESSION_IDLE_SECONDS - 60)
    assert get(port, "/api/projects", cookie)[0].status == 200  # use refreshes the session
    monkeypatch.setattr(server_mod, "_now", lambda: now + 2 * server_mod.SESSION_IDLE_SECONDS - 120)
    assert get(port, "/api/projects", cookie)[0].status == 200
    monkeypatch.setattr(server_mod, "_now", lambda: now + 4 * server_mod.SESSION_IDLE_SECONDS)
    assert get(port, "/api/projects", cookie)[0].status == 401
    monkeypatch.setattr(server_mod, "_now", lambda: now)
    assert get(port, "/api/projects", cookie)[0].status == 401  # an expired session is gone for good


def test_content_length_must_be_ascii_digits(ui, project):
    srv, port = ui
    cookie = login(srv, port)
    for bad in ("\u0661\u0662", "+5", "1e3", "999999999"):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.putrequest("POST", "/api/p/ACME/sets", skip_host=True)
        conn.putheader("Host", f"127.0.0.1:{port}")
        conn.putheader("Cookie", cookie)
        conn.putheader("Origin", f"http://127.0.0.1:{port}")
        conn.putheader("X-Evisay", "1")
        conn.putheader("Content-Length", bad.encode("utf-8"))
        conn.endheaders()
        resp = conn.getresponse()
        assert resp.status in (400, 413), bad
        conn.close()


def test_evidence_media_type_is_sanitised(ui, svc, project, tmp_path):
    srv, port = ui
    cookie = login(srv, port)
    t = mk(svc)
    run = svc.start_run(t.key, 1, "local")
    f = tmp_path / "shot.png"
    f.write_bytes(PNG)
    ev = svc.add_evidence(run.id, f, "after share")
    with svc.db.connect() as conn:
        conn.execute("update evidence set media_type = %s where id = %s", ("text/html; x=\"y\"", ev.id))
    resp, _ = get(port, f"/api/evidence/{ev.id}", cookie)
    assert resp.status == 200 and resp.getheader("Content-Type") == "application/octet-stream"
    assert resp.getheader("Content-Disposition") == "attachment"


def test_ui_files_are_private(run_cli, project, opened, stop_ui):
    run_cli("ui")
    assert oct(paths.ui_state_file().stat().st_mode & 0o777) == "0o600"
    assert oct((paths.home() / "state" / "ui.log").stat().st_mode & 0o777) == "0o600"
    assert [p.name for p in paths.ui_state_file().parent.iterdir() if p.name.startswith(".ui")] == []


def test_ui_json_temp_never_follows_a_symlink(run_cli, project, opened, stop_ui, monkeypatch, tmp_path):
    from evisay.cli import ui as ui_cli

    target = tmp_path / "victim"
    target.write_text("keep")
    monkeypatch.setattr(ui_cli.secrets, "token_hex", lambda n=8: "fixed")
    link = paths.ui_state_file().with_name(".ui.json.fixed.tmp")
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target)
    with pytest.raises(OSError):
        ui_cli._write_state({"port": 1, "pid": 1, "instance": "c"})
    assert target.read_text() == "keep"


# ---- areas ----

def _area_world(svc):
    cart = svc.propose_area("ACME", "Cart")
    sell = svc.propose_area("ACME", "Sellers")
    t1, t2 = mk(svc, "Add item"), mk(svc, "List item")
    svc.add_test_areas(t1.key, [cart.key])
    svc.add_test_areas(t2.key, [cart.key, sell.key])
    return cart, sell, t1, t2


def test_area_read_routes(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    cart, sell, t1, t2 = _area_world(svc)
    mk(svc, "Loose")
    svc.retire_area(sell.key, sell.version)
    body = js(get(port, "/api/p/ACME/areas", cookie)[1])
    assert [(a["key"], a["name"], a["parent"], a["status"], a["policy"], a["tests"], a["version"])
            for a in body["areas"]] == [(cart.key, "Cart", None, "proposed", "look", 2, 1)]
    assert body["no_area"] == 1 and body["retired"] == 1
    body = js(get(port, "/api/p/ACME/areas?include_retired=true", cookie)[1])
    assert [a["key"] for a in body["areas"]] == [cart.key, sell.key]
    assert get(port, "/api/p/ACME/areas?include_retired=maybe", cookie)[0].status == 400
    assert get(port, "/api/p/NOPE/areas", cookie)[0].status == 404
    d = js(get(port, f"/api/areas/{cart.key}", cookie)[1])
    assert d["area"]["key"] == cart.key and d["tests"] == 2 and d["pages"] == [] and d["knowledge"] == []
    assert {"suggestions", "children"} <= set(d)
    assert get(port, "/api/areas/ACME-A99", cookie)[0].status == 404
    tests = js(get(port, f"/api/p/ACME/tests?group=area&group_key={sell.key}", cookie)[1])
    assert [i["key"] for i in tests["items"]] == [t2.key]
    assert [a["key"] for a in tests["items"][0]["areas"]] == [cart.key, sell.key]
    sub = svc.propose_area("ACME", "Cart totals", parent=cart.key)
    t3 = mk(svc, "Totals")
    svc.add_test_areas(t3.key, [sub.key])
    url = f"/api/p/ACME/tests?group=area&group_key={cart.key}"
    assert js(get(port, url, cookie)[1])["total"] == 2
    assert js(get(port, url + "&include_sub_areas=true", cookie)[1])["total"] == 3
    detail = js(get(port, f"/api/tests/{t2.key}", cookie)[1])
    assert [a["key"] for a in detail["areas"]] == [cart.key, sell.key]
    s = svc.suggest_area(t1.key, sub.key, None, "checks the total")
    sugs = js(get(port, "/api/p/ACME/area-suggestions", cookie)[1])["suggestions"]
    assert [(x["id"], x["test_key"], x["area"]) for x in sugs] == [(str(s.id), t1.key, sub.key)]
    assert js(get(port, "/api/p/ACME/area-suggestions?status=dismissed", cookie)[1])["suggestions"] == []
    inbox = js(get(port, "/api/p/ACME/approvals", cookie)[1])
    assert [a["key"] for a in inbox["areas"]] == [cart.key, sub.key] and len(inbox["area_suggestions"]) == 1


def test_area_write_routes(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    cart, sell, t1, t2 = _area_world(svc)
    ok = lambda r: (r[0].status, js(r[1]))  # noqa: E731
    st, b = ok(post(port, "/api/p/ACME/areas", {"name": "Checkout", "description": "Pay", "parent": cart.key}, cookie))
    assert st == 200 and b["area"]["name"] == "Checkout" and b["area"]["parent_key"] == cart.key
    # an area the person creates in the UI is their decision: confirmed at once, via: ui
    assert (b["area"]["status"], b["area"]["version"], b["area"]["note"]) == ("confirmed", 1, "via: ui")
    co = b["area"]["key"]
    assert ok(post(port, "/api/p/ACME/areas", {"name": " "}, cookie))[0] == 400
    st, b = ok(post(port, f"/api/areas/{co}/rename", {"name": "Checkout flow", "base_version": 1}, cookie))
    assert st == 200 and b["area"]["name"] == "Checkout flow" and b["area"]["description"] == "Pay"
    assert ok(post(port, f"/api/areas/{co}/rename", {"name": "X", "base_version": 1}, cookie))[0] == 409
    st, b = ok(post(port, f"/api/areas/{co}/move", {"parent": None, "base_version": 2}, cookie))
    assert st == 200 and b["area"]["parent_key"] is None
    st, b = ok(post(port, f"/api/areas/{co}/move", {"parent": sell.key, "base_version": 3}, cookie))
    assert b["area"]["parent_key"] == sell.key
    # an area cannot move under itself or below itself
    assert ok(post(port, f"/api/areas/{sell.key}/move", {"parent": co, "base_version": 1}, cookie))[0] == 400
    assert ok(post(port, f"/api/areas/{co}/move", {"parent": co, "base_version": 4}, cookie))[0] == 400
    st, b = ok(post(port, f"/api/areas/{co}/confirm", {"base_version": 4}, cookie))
    assert st == 200 and b["area"]["status"] == "confirmed"
    st, b = ok(post(port, f"/api/areas/{co}/policy", {"policy": "submit_safe", "base_version": 5}, cookie))
    assert st == 200 and b["area"]["action_policy"] == "submit_safe"
    assert ok(post(port, f"/api/areas/{co}/policy", {"policy": "everything", "base_version": 6}, cookie))[0] == 400
    st, b = ok(post(port, f"/api/areas/{co}/exclusions", {"exclusions": ["Never press Pay"], "base_version": 6},
                    cookie))
    assert st == 200 and b["area"]["exclusions"] == ["Never press Pay"]
    assert ok(post(port, f"/api/areas/{co}/exclusions", {"exclusions": "Pay", "base_version": 7}, cookie))[0] == 400
    # test membership: add and remove in one call, no new version
    st, b = ok(post(port, f"/api/tests/{t1.key}/areas", {"add": [sell.key], "remove": [cart.key]}, cookie))
    assert st == 200 and [a["key"] for a in b["areas"]] == [sell.key]
    assert svc.get_test(t1.key).version == 1
    st, _ = ok(post(port, f"/api/tests/{t1.key}/areas", {"add": [co], "remove": [cart.key]}, cookie))
    assert st == 400 and [a["key"] for a in svc.test_areas(t1.key)] == [sell.key]  # all or nothing
    assert ok(post(port, f"/api/tests/{t1.key}/areas", {}, cookie))[0] == 400
    assert ok(post(port, f"/api/tests/{t1.key}/areas", {"add": "x"}, cookie))[0] == 400
    # bulk through /bulk
    st, b = ok(post(port, "/api/p/ACME/bulk", {"action": "move_area", "selection": {"keys": [t2.key]},
                                                "target": {"from": cart.key, "to": co}}, cookie))
    assert st == 200 and b["applied"] == 1 and [a["key"] for a in svc.test_areas(t2.key)] == [sell.key, co]
    st, b = ok(post(port, "/api/p/ACME/bulk", {"action": "add_area", "selection": {"keys": [t1.key]},
                                                "target": cart.key}, cookie))
    assert st == 200 and b["applied"] == 1
    # merge and retire
    st, b = ok(post(port, f"/api/areas/{co}/merge", {"into": sell.key, "base_version": 7}, cookie))
    assert st == 200 and b["area"]["status"] == "retired" and b["area"]["merged_into"] == sell.key
    assert [a["key"] for a in svc.test_areas(t2.key)] == [sell.key]
    # a merged area is history: confirming it would revive it
    st, b = ok(post(port, f"/api/areas/{co}/confirm", {"base_version": 8}, cookie))
    assert st == 400 and "retired" in b["error"]["message"]
    assert svc.get_area(co).status == "retired"
    st, b = ok(post(port, f"/api/areas/{cart.key}/retire", {"base_version": 1}, cookie))
    assert st == 200 and b["area"]["status"] == "retired"
    assert ok(post(port, f"/api/areas/{cart.key}/retire", {"base_version": "2"}, cookie))[0] == 400
    # suggestions
    s1 = svc.suggest_area(t2.key, None, "Coupons", "applies a coupon")
    s2 = svc.suggest_area(t1.key, sell.key, None, "lists an item")
    st, b = ok(post(port, f"/api/area-suggestions/{s1.id}/accept", {}, cookie))
    assert st == 200 and b["suggestion"]["status"] == "accepted"
    assert [a["name"] for a in svc.test_areas(t2.key)] == ["Sellers", "Coupons"]
    st, b = ok(post(port, f"/api/area-suggestions/{s2.id}/dismiss", {}, cookie))
    assert st == 200 and b["suggestion"]["status"] == "dismissed"
    assert ok(post(port, f"/api/area-suggestions/{s2.id}/accept", {}, cookie))[0] == 400


def test_area_decisions_need_x_evisay(ui, svc, project):
    """Every new area write goes through the write checks: without X-Evisay it is refused and nothing changes."""
    srv, port = ui
    cookie = login(srv, port)
    cart, sell, t1, t2 = _area_world(svc)
    s = svc.suggest_area(t1.key, sell.key, None, "lists an item")
    writes = [("/api/p/ACME/areas", {"name": "Checkout"}),
              (f"/api/areas/{cart.key}/rename", {"name": "Basket", "base_version": 1}),
              (f"/api/areas/{cart.key}/move", {"parent": sell.key, "base_version": 1}),
              (f"/api/areas/{cart.key}/merge", {"into": sell.key, "base_version": 1}),
              (f"/api/areas/{cart.key}/retire", {"base_version": 1}),
              (f"/api/areas/{cart.key}/confirm", {"base_version": 1}),
              (f"/api/areas/{cart.key}/policy", {"policy": "all", "base_version": 1}),
              (f"/api/areas/{cart.key}/exclusions", {"exclusions": ["Pay"], "base_version": 1}),
              (f"/api/tests/{t1.key}/areas", {"add": [sell.key]}),
              (f"/api/area-suggestions/{s.id}/accept", {}),
              (f"/api/area-suggestions/{s.id}/dismiss", {}),
              ("/api/p/ACME/bulk", {"action": "add_area", "selection": {"keys": [t1.key]}, "target": sell.key})]
    for path, body in writes:
        resp, _ = call(port, "POST", path, body, cookie=cookie, origin=f"http://127.0.0.1:{port}")
        assert resp.status == 403, path
        resp, _ = post(port, path, body, cookie, origin="http://evil.example")
        assert resp.status == 403, path
        resp, _ = post(port, path, body, None)
        assert resp.status == 401, path
    assert [(a.key, a.version) for a in svc.list_areas("ACME")] == [(cart.key, 1), (sell.key, 1)]
    assert [a["key"] for a in svc.test_areas(t1.key)] == [cart.key]
    assert svc.list_area_suggestions("ACME")[0].status == "open"


def test_ui_area_decisions_record_via_ui(ui, svc, project):
    """Confirm, policy and exclusions record via: ui on the area revision; accept and dismiss on the suggestion."""
    srv, port = ui
    cookie = login(srv, port)
    cart, sell, t1, t2 = _area_world(svc)
    for path, body in ((f"/api/areas/{cart.key}/confirm", {"base_version": 1}),
                       (f"/api/areas/{cart.key}/policy", {"policy": "submit_safe", "base_version": 2}),
                       (f"/api/areas/{cart.key}/exclusions", {"exclusions": ["Pay"], "base_version": 3})):
        resp, payload = post(port, path, body, cookie)
        assert resp.status == 200 and js(payload)["area"]["note"] == "via: ui", path
    resp, payload = post(port, f"/api/areas/{sell.key}/rename", {"name": "Sellers page", "base_version": 1}, cookie)
    assert js(payload)["area"]["note"] is None  # organising is not a decision
    with svc.db.connect() as conn:
        notes = [r["note"] for r in conn.execute(
            """select r.note from area_revisions r join areas a on a.id = r.area_id where a.key = %s
               order by r.version""", (cart.key,))]
    assert notes == [None, "via: ui", "via: ui", "via: ui"]
    assert svc.confirm_area(sell.key, 2).note is None  # the CLI leaves it empty
    s1 = svc.suggest_area(t1.key, sell.key, None, "lists an item")
    s2 = svc.suggest_area(t1.key, None, "Coupons", "applies a coupon")
    assert js(post(port, f"/api/area-suggestions/{s1.id}/accept", {}, cookie)[1])["suggestion"]["decision_note"] == "via: ui"
    assert js(post(port, f"/api/area-suggestions/{s2.id}/dismiss", {}, cookie)[1])["suggestion"]["decision_note"] == "via: ui"
    assert {s.decision_note for s in svc.list_area_suggestions("ACME", "all")} == {"via: ui"}


def test_failed_start_reports_exit_code_and_log_tail(monkeypatch):
    """When the server process dies before announcing its port, the error says why (exit code, log tail)."""
    from evisay.cli import ui as ui_cli
    from evisay.errors import Unavailable

    real_popen = subprocess.Popen

    def broken(args, **kw):
        return real_popen([sys.executable, "-c",
                           "import sys; sys.stderr.write('boom: cannot bind\\n'); sys.exit(3)"], **kw)

    monkeypatch.setattr(ui_cli.subprocess, "Popen", broken)
    with pytest.raises(Unavailable) as e:
        ui_cli._spawn(0, "k" * 40)
    msg = str(e.value)
    assert "exit code 3" in msg and "boom: cannot bind" in msg and "k" * 40 not in msg


def test_server_start_skips_slow_hostname_lookup(monkeypatch):
    """HTTPServer.server_bind calls socket.getfqdn, which can take 30 s+ on some macOS hosts; the UI never needs it."""
    import socket

    def hang(*a, **k):
        raise AssertionError("getfqdn must not be called")

    monkeypatch.setattr(socket, "getfqdn", hang)
    srv = UIServer(lambda: None, 0)
    try:
        assert srv.start() > 0
    finally:
        srv.stop()


def test_ui_bug_link_routes(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    t = mk(svc)
    run = svc.start_run(t.key, 1, "local")
    pass_step(svc, run.id, 1, "the notebook was shared")
    svc.finish_run(run.id, "Shared", "pass")
    path = f"/api/runs/{run.id}/bugs"
    resp, payload = post(port, path, {"add": ["WEB-1", "https://x.atlassian.net/browse/WEB-2"], "step": 1,
                                      "note": "after login"}, cookie)
    body = js(payload)
    assert resp.status == 200 and [r["created"] for r in body["results"]] == [True, True]
    assert [(b["tracker_key"], b["step"], b["note"]) for b in body["linked_bugs"]] == [
        ("WEB-1", 1, "after login"), ("WEB-2", 1, "after login")]
    resp, payload = post(port, path, {"add": ["WEB-1", "nonsense"]}, cookie)
    assert resp.status == 400 and "nonsense" in js(payload)["error"]["message"]
    resp, _ = post(port, path, {"add": ["WEB-9"], "step": 9}, cookie)
    assert resp.status == 400
    resp, _ = post(port, path, {"add": []}, cookie)
    assert resp.status == 400
    resp, _ = call(port, "POST", path, {"add": ["WEB-3"]}, cookie=cookie)  # no X-Evisay: refused
    assert resp.status in (400, 403)
    page = js(get(port, f"/api/runs/{run.id}", cookie)[1])
    assert [b["tracker_key"] for b in page["linked_bugs"]] == ["WEB-1", "WEB-2"]
    assert page["run"]["verdict"] == "pass"
    resp, payload = post(port, path + "/remove", {"bug": "WEB-1"}, cookie)
    assert resp.status == 200 and js(payload)["removed"] is True
    assert [b["tracker_key"] for b in js(payload)["linked_bugs"]] == ["WEB-2"]
    resp, _ = post(port, path + "/remove", {}, cookie)
    assert resp.status == 400


def _question_in_session(svc, db, text="Is zero allowed?"):
    s = svc.open_session("ACME", "ACME-7", "A", "analysis")
    qn = svc.open_question("ACME", text)
    with db.connect() as conn:
        conn.execute("update questions set session_id = %s where id = %s", (s.id, qn.id))
    return s, qn


def _sources(db):
    with db.connect() as conn:
        return conn.execute("select * from sources where kind = 'interview_answer'").fetchall()


def test_sessions_api_list_and_page(ui, svc, project, db):
    srv, port = ui
    cookie = login(srv, port)
    s, qn = _question_in_session(svc, db)
    done = svc.open_session("ACME", "ACME-8", "A", "analysis")
    svc.close_session(done.key)
    rows = js(get(port, "/api/p/ACME/sessions", cookie)[1])["sessions"]
    assert [r["key"] for r in rows] == [s.key]
    assert rows[0]["display_status"] == "Waiting" and rows[0]["waiting"]["open_questions"] == 1
    assert rows[0]["created_by"] == "tester" and rows[0]["last_activity"]
    assert {r["key"] for r in js(get(port, "/api/p/ACME/sessions?status=Done", cookie)[1])["sessions"]} == {done.key}
    assert get(port, "/api/p/ACME/sessions?status=Bogus", cookie)[0].status == 400
    page = js(get(port, f"/api/sessions/{s.key}", cookie)[1])
    assert [x["id"] for x in page["questions"]] == [str(qn.id)]


def test_answer_records_source_and_resolves(ui, svc, project, db):
    srv, port = ui
    cookie = login(srv, port)
    s, qn = _question_in_session(svc, db)
    resp, payload = post(port, f"/api/questions/{qn.id}/answer", {"resolution": "Zero is refused"}, cookie)
    assert resp.status == 200
    got = js(payload)["question"]
    assert got["status"] == "resolved" and got["resolution"] == "Zero is refused" and got["resolved_by"] == "tester"
    [src] = _sources(db)
    assert src["title"] == "Is zero allowed?" and src["content"] == "Q: Is zero allowed?\n\nA: Zero is refused"
    assert src["origin"].startswith("ui: tester, ") and src["session_id"] == s.id
    refs = js(get(port, f"/api/refs/question/{qn.id}", cookie)[1])
    assert [(r["rel"], r["to_kind"], r["to_id"]) for r in refs["from"]] == [("evidence", "source", str(src["id"]))]
    q2 = svc.open_question("ACME", "Another?")
    resp, _ = post(port, f"/api/questions/{q2.id}/answer", {"resolution": "No", "record": False}, cookie)
    assert resp.status == 200 and len(_sources(db)) == 1


def test_second_answer_conflicts_without_side_effects(ui, svc, project, db):
    srv, port = ui
    cookie = login(srv, port)
    _, qn = _question_in_session(svc, db)
    assert post(port, f"/api/questions/{qn.id}/answer", {"resolution": "First"}, cookie)[0].status == 200
    resp, payload = post(port, f"/api/questions/{qn.id}/answer", {"resolution": "Second"}, cookie)
    assert resp.status == 409 and "already resolved" in js(payload)["error"]["message"]
    assert len(_sources(db)) == 1
    assert svc.list_questions("ACME", "all")[0].resolution == "First"


def test_another_user_answers_from_ui(svc, project, db):
    from evisay.service import Service

    _, qn = _question_in_session(svc, db)
    svc2 = Service.for_local_user(db, "other")
    srv = UIServer(lambda: svc2)
    port = srv.start()
    try:
        cookie = login(srv, port)
        resp, payload = post(port, f"/api/questions/{qn.id}/answer", {"resolution": "Yes"}, cookie)
        assert resp.status == 200 and js(payload)["question"]["resolved_by"] == "other"
        assert _sources(db)[0]["origin"].startswith("ui: other, ")
    finally:
        srv.stop()


def test_session_gate_artifact_close_cancel_writes(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    s = svc.open_session("ACME", "ACME-7", "A", "analysis")
    art, _ = svc.save_artifact("ACME", session=s.key, kind="analysis", title="Analysis", body_md="Body")
    resp, payload = post(port, f"/api/sessions/{s.key}/gates/analysis/approve", {"note": "looks right"}, cookie)
    assert resp.status == 200 and js(payload)["gate"]["note"] == "looks right"
    resp, _ = post(port, f"/api/sessions/{s.key}/gates/analysis/approve", {}, cookie)
    assert resp.status == 200 and svc.gate_status(s.key)["analysis"].note == "via: ui"
    resp, payload = post(port, f"/api/artifacts/{art.key}/approve", {"version": 1}, cookie)
    assert resp.status == 200 and js(payload)["artifact"]["approved_version"] == 1
    assert post(port, f"/api/artifacts/{art.key}/approve", {"version": 5}, cookie)[0].status == 404
    resp, payload = post(port, f"/api/sessions/{s.key}/close", {}, cookie)
    assert resp.status == 200 and js(payload)["session"]["display_status"] == "Done"
    assert post(port, f"/api/sessions/{s.key}/close", {}, cookie)[0].status == 400
    s2 = svc.open_session("ACME", "ACME-9", "A", "analysis")
    resp, payload = post(port, f"/api/sessions/{s2.key}/cancel", {}, cookie)
    assert resp.status == 200 and js(payload)["session"]["display_status"] == "Cancelled"


def test_session_writes_need_x_evisay(ui, svc, project, db):
    srv, port = ui
    cookie = login(srv, port)
    s, qn = _question_in_session(svc, db)
    art, _ = svc.save_artifact("ACME", session=s.key, kind="analysis", title="Analysis", body_md="Body")
    for path, body in ((f"/api/sessions/{s.key}/close", {}), (f"/api/sessions/{s.key}/cancel", {}),
                       (f"/api/sessions/{s.key}/gates/analysis/approve", {}),
                       (f"/api/artifacts/{art.key}/approve", {"version": 1}),
                       (f"/api/questions/{qn.id}/answer", {"resolution": "x"})):
        resp, _ = call(port, "POST", path, body, cookie=cookie, origin=f"http://127.0.0.1:{port}")
        assert resp.status == 403, path
    assert svc.get_session(s.key).lifecycle == "open" and svc.gate_status(s.key) == {}
    assert svc.list_questions("ACME")[0].status == "open" and _sources(db) == []


def test_artifact_page_api_versions_and_summary_count(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    s = svc.open_session("ACME", "ACME-7", "A", "analysis")
    art, _ = svc.save_artifact("ACME", session=s.key, kind="review", title="Review", body_md="One",
                               data={"findings": [{"id": "F1", "text": "x"}]})
    svc.save_artifact("ACME", artifact=art.key, title="Review", body_md="Two")
    page = js(get(port, f"/api/artifacts/{art.key}", cookie)[1])
    assert page["version"]["version"] == 2 and page["version"]["body_md"] == "Two"
    assert [(h["version"], h["status"]) for h in page["history"]] == [(1, "draft"), (2, "draft")]
    assert page["artifact"]["session"] == s.key and page["refs"] == {"from": [], "to": []}
    assert js(get(port, f"/api/artifacts/{art.key}?v=1", cookie)[1])["version"]["body_md"] == "One"
    assert get(port, f"/api/artifacts/{art.key}?v=9", cookie)[0].status == 404
    assert js(get(port, "/api/p/ACME/summary", cookie)[1])["summary"]["sessions"] == 1
    svc.close_session(s.key)
    assert js(get(port, "/api/p/ACME/summary", cookie)[1])["summary"]["sessions"] == 0


# ---- approve from an execution or a trial round ----

def _staging(svc):
    p = svc.get_project("ACME")
    svc.update_project_settings("ACME", p.settings_version, {"environments": {"staging": "https://staging.app.local"}})


def _draft_execution(svc, *specs):
    """An execution of tests, each (title, how): "pass", "fail" or "void". Their versions are made drafts again (an
    execution pins approved versions; this is the state the approval has to cope with) and run."""
    _staging(svc)
    keys = [mk(svc, title).key for title, _ in specs]
    e = svc.start_execution("ACME", keys, "staging")["execution"]
    svc.approve_gate(e.key, "execution")
    for key, (_, how) in zip(keys, specs):
        r = svc.start_run(key, 1, "staging", execution=e.key)
        if how == "fail":
            svc.finish_run(r.id, "bad", "fail", ["x"])
        else:
            pass_steps(svc, r.id)
            svc.finish_run(r.id, "ok", "pass")
        if how == "void":
            svc.void_run(r.id, "wrong environment")
    with svc.db.connect() as conn:
        conn.execute("delete from approvals where subject_kind = 'test_version' and subject_id in (select v.id "
                     "from test_versions v join tests t on t.id = v.test_id where t.key = any(%s))", (keys,))
        conn.execute("update test_versions set status = 'draft' where test_id in "
                     "(select id from tests where key = any(%s))", (keys,))
    return e.key, keys


def _from_runs(port, cookie, source, keys, **kw):
    resp, payload = post(port, "/api/p/ACME/approve-from-runs", {"source": source, "tests": keys}, cookie, **kw)
    return resp.status, js(payload)


def test_approve_from_execution_approves_passed_drafts(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    source, (a, b) = _draft_execution(svc, ("Alpha", "pass"), ("Beta", "pass"))
    status, out = _from_runs(port, cookie, source, [a, b])
    assert status == 200
    assert out["approved"] == [{"test": a, "version": 1}, {"test": b, "version": 1}] and out["skipped"] == []
    assert svc.get_test(a).status == "approved" and svc.get_test(b).status == "approved"


def test_approve_skips_newer_version(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    source, (a, b) = _draft_execution(svc, ("Alpha", "pass"), ("Beta", "pass"))
    svc.revise_test(a, 1, title="Alpha, reworded")
    status, out = _from_runs(port, cookie, source, [a, b])
    assert out["skipped"] == [{"test": a, "reason": "a newer version exists (v2)"}]
    assert out["approved"] == [{"test": b, "version": 1}]
    assert svc.get_test(a, 1).status == "draft" and svc.get_test(a).status == "draft"


def test_approve_skips_failed_and_voided(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    source, (ok, bad, gone) = _draft_execution(svc, ("Alpha", "pass"), ("Beta", "fail"), ("Gamma", "void"))
    status, out = _from_runs(port, cookie, source, [ok, bad, gone, "ACME-T99"])
    assert out["approved"] == [{"test": ok, "version": 1}]
    assert out["skipped"] == [{"test": bad, "reason": "run did not pass"}, {"test": gone, "reason": "voided run"},
                              {"test": "ACME-T99", "reason": f"not part of {source}"}]
    assert svc.get_test(bad).status == "draft" and svc.get_test(gone).status == "draft"


def test_approve_skips_already_approved(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    source, (a, b) = _draft_execution(svc, ("Alpha", "pass"), ("Beta", "pass"))
    svc.approve_test(a, 1)
    status, out = _from_runs(port, cookie, source, [a, b])
    assert out["skipped"] == [{"test": a, "reason": "already approved"}]
    assert out["approved"] == [{"test": b, "version": 1}]
    status, again = _from_runs(port, cookie, source, [b])  # a second click approves nothing twice
    assert (again["approved"], again["skipped"]) == ([], [{"test": b, "reason": "already approved"}])


def test_approve_skips_observed_steps_with_their_message(ui, svc, project):
    srv, port = ui
    _staging(svc)
    cookie = login(srv, port)
    t = mk(svc, "Seen", basis="observed", approve=False)
    svc.skip_test_reviews([t.key])
    rnd = svc.start_trial_round("ACME", "staging", [t.key])["key"]
    r = svc.start_run(t.key, 1, "staging", kind="trial", trial_round=rnd)
    pass_steps(svc, r.id)
    svc.finish_run(r.id, "ok", "runnable")
    status, out = _from_runs(port, cookie, rnd, [t.key])
    assert out["approved"] == [] and "observed" in out["skipped"][0]["reason"]
    assert svc.get_test(t.key).status == "draft"


def test_approve_from_trial_round_runnable(ui, svc, project):
    srv, port = ui
    _staging(svc)
    cookie = login(srv, port)
    ok, mismatch, untried = (mk(svc, n, approve=False) for n in ("Alpha", "Beta", "Gamma"))
    svc.skip_test_reviews([ok.key, mismatch.key, untried.key])
    rnd = svc.start_trial_round("ACME", "staging", [ok.key, mismatch.key, untried.key])["key"]
    r = svc.start_run(ok.key, 1, "staging", kind="trial", trial_round=rnd)
    pass_steps(svc, r.id)
    svc.finish_run(r.id, "ok", "runnable")
    r = svc.start_run(mismatch.key, 1, "staging", kind="trial", trial_round=rnd)
    svc.finish_run(r.id, "other", "mismatch")
    status, out = _from_runs(port, cookie, rnd, [ok.key, mismatch.key, untried.key])
    assert status == 200 and out["approved"] == [{"test": ok.key, "version": 1}]
    assert out["skipped"] == [{"test": mismatch.key, "reason": "run did not pass"},
                              {"test": untried.key, "reason": "run did not pass"}]
    assert _approval_note(svc, ok.key, 1) == f"via: ui, from {rnd}"


def test_approve_note_names_source(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    source, (a,) = _draft_execution(svc, ("Alpha", "pass"))
    _from_runs(port, cookie, source, [a])
    assert _approval_note(svc, a, 1) == f"via: ui, from {source}"


def test_approve_from_runs_needs_x_evisay(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    source, (a,) = _draft_execution(svc, ("Alpha", "pass"))
    body = {"source": source, "tests": [a]}
    resp, _ = call(port, "POST", "/api/p/ACME/approve-from-runs", body, cookie=cookie, origin=f"http://127.0.0.1:{port}")
    assert resp.status == 403
    assert _from_runs(port, cookie, source, [a], xevisay="0")[0] == 403
    assert _from_runs(port, cookie, source, [a], origin="http://evil.example")[0] == 403
    assert svc.get_test(a).status == "draft"
    assert _from_runs(port, cookie, source, [])[0] == 400
    assert _from_runs(port, cookie, "ACME-E99", [a])[0] == 404


def _pending(svc, body="Owners and editors can share"):
    from evisay.models import Citation
    src = svc.add_source("ACME", "observation", "Notes", "The owner can share notes", "https://app.local")
    rev = svc.propose_knowledge("ACME", "domain_rule", "Share rule", "Owners share", [Citation(src.id, "owner can share")])
    svc.revise_knowledge(rev.item_id, 1, status="confirmed")
    svc.revise_knowledge(rev.item_id, 2, body=body)
    return str(rev.item_id)


def test_accept_reject_routes_need_post_guard(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    iid = _pending(svc)
    path = f"/api/knowledge/{iid}/proposals/3/accept"
    resp, _ = call(port, "POST", path, {}, cookie=cookie, origin=f"http://127.0.0.1:{port}")
    assert resp.status == 403
    assert svc.knowledge_history(iid)[-1].decided_at is None
    resp, payload = post(port, path, {"note": "looks right"}, cookie)
    assert resp.status == 200 and js(payload)["knowledge"]["status"] == "confirmed"
    h = svc.knowledge_history(iid)
    assert h[2].decided_at and h[2].decision_note == "looks right" and h[3].body == "Owners and editors can share"
    iid2 = _pending(svc, "Another")
    rpath = f"/api/knowledge/{iid2}/proposals/3/reject"
    assert call(port, "POST", rpath, {"reason": "no"}, cookie=cookie, origin=f"http://127.0.0.1:{port}")[0].status == 403
    assert post(port, rpath, {}, cookie)[0].status == 400  # a reason is needed
    resp, _ = post(port, rpath, {"reason": "no"}, cookie)
    assert resp.status == 200
    last = svc.knowledge_history(iid2)[2]
    assert last.status == "disputed" and last.decision_note == "no"
    # the default note says it came from the UI
    iid3 = _pending(svc, "Third")
    post(port, f"/api/knowledge/{iid3}/proposals/3/accept", {}, cookie)
    assert svc.knowledge_history(iid3)[2].decision_note == "via: ui"


def test_planned_proposal_fields_and_routes(ui, svc, project):
    from evisay.models import Citation
    from evisay.ui import queries as q
    srv, port = ui
    cookie = login(srv, port)
    iid = _pending(svc)
    svc.reject_proposal(iid, 3, "replace")
    svc.revise_knowledge(iid, 2, body="Planned wording", planned_for="ACME-9", planned_when="flag x")
    p = q.knowledge_detail(svc, iid)["proposals"][0]
    assert (p["planned_for"], p["planned_when"], p["approved_planned"]) == ("ACME-9", "flag x", False)
    assert p["label"] == "Planned for ACME-9"
    path = f"/api/knowledge/{iid}/proposals/4"
    resp, payload = post(port, path + "/accept", {"planned": True}, cookie)
    assert resp.status == 200 and js(payload)["knowledge"]["status"] == "confirmed"
    p = q.knowledge_detail(svc, iid)["proposals"][0]
    assert p["approved_planned"] is True and p["label"] == "Approved, planned for ACME-9"
    assert q.knowledge_detail(svc, iid)["item"]["version"] == 2
    resp, _ = post(port, path + "/activate", {}, cookie)
    assert resp.status == 200
    d = q.knowledge_detail(svc, iid)
    assert d["item"]["body"] == "Planned wording" and d["proposals"] == []


def test_from_sessions_and_confirm_many_routes(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    svc.open_session("ACME", "ACME-1", "A", "analysis")
    iid = _pending(svc)
    svc.revise_knowledge(iid, 2, body="Session wording", session="ACME-W1")
    resp, payload = get(port, "/api/p/ACME/knowledge/from-sessions", cookie)
    assert resp.status == 200
    prop = js(payload)["sessions"][0]["proposals"]
    assert any(x["item_id"] == iid for x in prop)
    items = [{"item_id": x["item_id"], "version": x["version"]} for x in prop if x["item_id"] == iid][:1]
    path = "/api/p/ACME/knowledge/confirm-many"
    assert call(port, "POST", path, {"items": items}, cookie=cookie, origin=f"http://127.0.0.1:{port}")[0].status == 403
    assert post(port, path, {"items": []}, cookie)[0].status == 400
    resp, payload = post(port, path, {"items": items}, cookie)
    assert resp.status == 200 and js(payload)["confirmed"][0]["status"] == "confirmed"
    assert post(port, path, {"items": items}, cookie)[0].status == 409


def test_confirm_many_refuses_other_project(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    svc.create_project("OTHER", "Other", {})
    iid = _pending(svc)
    items = [{"item_id": iid, "version": 3}]
    resp, _ = post(port, "/api/p/OTHER/knowledge/confirm-many", {"items": items}, cookie)
    assert resp.status == 400
    assert svc.knowledge_history(iid)[-1].version == 3 and svc.knowledge_history(iid)[-1].decided_at is None


def test_api_db_status(ui, project):
    srv, port = ui
    cookie = login(srv, port)
    resp, payload = get(port, "/api/db", cookie)
    body = js(payload)
    assert resp.status == 200 and body["mode"] == "local" and body["size_bytes"] > 0
    assert "password" not in payload.decode().lower()


def _kb_marked(svc):
    svc.create_project("ACME", "Acme", {})
    a = svc.propose_knowledge("ACME", "domain_rule", "Price positive", "A price is positive", [])
    b = svc.propose_knowledge("ACME", "domain_rule", "Price above zero", "A price is above zero", [])
    return a, b, svc.add_pair_mark("ACME", "knowledge", a.item_id, b.item_id, "same rule")


def test_dismiss_route_requires_header(ui, svc):
    srv, port = ui
    _, _, mark = _kb_marked(svc)
    cookie = login(srv, port)
    for route in ("dismiss", "close"):
        resp, _ = post(port, f"/api/marks/{mark['id']}/{route}", {"note": "x"}, cookie, xevisay="")
        assert resp.status == 403
        resp, _ = post(port, f"/api/marks/{mark['id']}/{route}", {"note": "x"}, cookie, origin="http://evil.invalid")
        assert resp.status == 403
    assert svc.show_pair_mark(mark["id"])["status"] == "open"
    resp, payload = get(port, f"/api/marks/{mark['id']}", cookie)
    assert resp.status == 200 and js(payload)["mark"]["status"] == "open"
    resp, _ = post(port, f"/api/marks/{mark['id']}/dismiss", {"note": ""}, cookie)
    assert resp.status == 400  # a decision needs its note
    resp, payload = post(port, f"/api/marks/{mark['id']}/dismiss", {"note": "different rules"}, cookie)
    assert resp.status == 200 and js(payload)["mark"]["status"] == "dismissed"
    resp, _ = post(port, f"/api/marks/{mark['id']}/close", {"note": "again"}, cookie)
    assert resp.status == 400  # no longer open


def test_retire_route_closes_marks(ui, svc):
    srv, port = ui
    a, b, mark = _kb_marked(svc)
    cookie = login(srv, port)
    resp, _ = post(port, f"/api/knowledge/{a.item_id}/retire", {"into": str(b.item_id), "note": "dup"}, cookie,
                   xevisay="")
    assert resp.status == 403
    resp, payload = post(port, f"/api/knowledge/{a.item_id}/retire", {"into": str(b.item_id), "note": "dup"}, cookie)
    assert resp.status == 200
    body = js(payload)
    assert body["closed_marks"] == 1 and body["into"] == str(b.item_id)
    assert svc.show_pair_mark(mark["id"])["status"] == "closed"
    resp, payload = get(port, f"/api/knowledge/{a.item_id}", cookie)
    assert js(payload)["item"]["retired_into"] == str(b.item_id)


def test_projects_archived_toggle_route(ui, svc):
    srv, port = ui
    svc.create_project("ACME", "Acme", {})
    svc.create_project("OLD", "Old", {})
    svc.archive_project("OLD", "done")
    cookie = login(srv, port)
    assert [p["key"] for p in js(get(port, "/api/projects", cookie)[1])["projects"]] == ["ACME"]
    shown = js(get(port, "/api/projects?archived=1", cookie)[1])["projects"]
    assert [p["key"] for p in shown] == ["ACME", "OLD"]
    summary = js(get(port, "/api/p/OLD/summary", cookie)[1])["project"]
    assert summary["archived_at"] and summary["archive_note"] == "done"


def test_api_db_report(ui, project):
    srv, port = ui
    cookie = login(srv, port)
    resp, payload = get(port, "/api/db/report", cookie)
    body = js(payload)
    assert resp.status == 200 and [p["key"] for p in body["projects"]["here"]] == ["ACME"]
    assert body["projects"]["left"] == [] and body["suggestions"] == [] and body["active_project_missing"] is False


# --- Windows: no selectors on pipes, no os.fchmod before Python 3.13 -------------------------------------------------

def test_read_line_reads_first_line():
    from evisay.cli import ui as ui_cli

    proc = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdout.write('4321 abc\\nrest'); sys.stdout.flush()"],
                            stdout=subprocess.PIPE)
    try:
        assert ui_cli._read_line(proc.stdout, 10) == b"4321 abc\n"
    finally:
        proc.wait()


def test_read_line_timeout_returns_partial():
    from evisay.cli import ui as ui_cli

    proc = subprocess.Popen([sys.executable, "-c", "import sys, time; sys.stdout.write('12'); sys.stdout.flush(); "
                             "time.sleep(5)"], stdout=subprocess.PIPE)
    try:
        started = time.monotonic()
        assert ui_cli._read_line(proc.stdout, 0.5) == b"12"
        assert time.monotonic() - started < 3
    finally:
        proc.kill()
        proc.wait()


def test_spawn_does_not_use_selectors_or_require_fchmod():
    from pathlib import Path

    from evisay.cli import ui as ui_cli

    src = Path(ui_cli.__file__).read_text(encoding="utf-8")
    assert "selectors" not in src
    assert 'hasattr(os, "fchmod")' in src


def test_ui_gate_approve_on_an_execution_session(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    ex = svc.open_session("ACME", "ACME-E8", "execution", "execution", subject_kind="execution")
    resp, _ = post(port, f"/api/sessions/{ex.key}/gates/execution/approve", {}, cookie)
    assert resp.status == 200 and "execution" in svc.gate_status(ex.key)

# ---- manual execution from the UI ----

def test_manual_execution_start_run_steps_finish(ui, svc, project):
    """The user starts an execution in the UI (their click approves it), runs a test by hand step by step, finishes
    the test and the execution. Unapproved tests are skipped with the reason, as in the chat."""
    srv, port = ui
    cookie = login(srv, port)
    _staging(svc)
    ok, other = mk(svc, "Share"), mk(svc, "Unshare")
    draft = mk(svc, "Draft only", approve=False)
    resp, payload = post(port, "/api/p/ACME/executions",
                         {"keys": [ok.key, other.key, draft.key], "environment": "staging", "title": "By hand"}, cookie)
    assert resp.status == 200, payload
    out = js(payload)
    e = out["execution"]["key"]
    assert [s["test_key"] for s in out["skipped"]] == [draft.key]
    assert svc.gate_status(e)["execution"].note == "via: ui"
    resp, payload = post(port, f"/api/executions/{e}/manual-runs", {"test": ok.key}, cookie)
    assert resp.status == 200, payload
    run = js(payload)["run"]
    assert run["method"] == "manual"
    again = js(post(port, f"/api/executions/{e}/manual-runs", {"test": ok.key}, cookie)[1])["run"]
    assert again["id"] == run["id"]  # my running manual run of this item is resumed, not doubled
    rid = run["id"]
    assert post(port, f"/api/runs/{rid}/steps", {"step": 1, "status": "assertion_failed"}, cookie)[0].status == 400
    resp, _ = post(port, f"/api/runs/{rid}/steps", {"step": 1, "status": "assertion_failed", "actual": "Not shared",
                                                    "reason": "Not shared"}, cookie)
    assert resp.status == 200
    resp, _ = post(port, f"/api/runs/{rid}/steps", {"step": 1, "status": "passed"}, cookie)  # changed my mind
    assert resp.status == 200
    assert post(port, f"/api/runs/{rid}/steps", {"step": 1, "status": "data_issue", "reason": "x"}, cookie)[0].status == 400
    resp, payload = post(port, f"/api/runs/{rid}/finish", {"verdict": "pass", "note": ""}, cookie)
    assert resp.status == 200, payload
    assert js(payload)["run"]["verdict"] == "pass"
    resp, payload = post(port, f"/api/executions/{e}/finish", {}, cookie)
    assert resp.status == 200 and js(payload)["execution"]["status"] == "finished"


def test_manual_run_writes_refuse_agent_runs_and_approve_a_chat_execution(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    _staging(svc)
    t = mk(svc, "Share")
    e = svc.start_execution("ACME", [t.key], "staging")["execution"].key  # started in the chat, not approved yet
    resp, payload = post(port, f"/api/executions/{e}/manual-runs", {"test": t.key}, cookie)
    assert resp.status == 200, payload  # the user's Start approves it
    assert svc.gate_status(e)["execution"].note == "via: ui"
    agent = svc.start_run(t.key, 1, "staging", execution=e)  # an agent's run of the same item
    for path, body in ((f"/api/runs/{agent.id}/steps", {"step": 1, "status": "passed"}),
                       (f"/api/runs/{agent.id}/finish", {"verdict": "pass"})):
        resp, payload = post(port, path, body, cookie)
        assert resp.status == 400 and "manual" in js(payload)["error"]["message"], path
    assert post(port, "/api/p/ACME/executions", {"keys": [t.key], "environment": "nowhere"}, cookie)[0].status == 404



def _two_step(svc, title):
    t = svc.draft_test("ACME", title, "", [Step("Share", "Shared"), Step("Unshare", "Unshared")], story_ref="ACME-1")
    return svc.approve_test(t.key, 1)


def test_manual_pass_all_steps_and_the_execution_finishes_when_every_test_passed(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    _staging(svc)
    a, b = _two_step(svc, "Share"), _two_step(svc, "Unshare")
    e = js(post(port, "/api/p/ACME/executions", {"keys": [a.key, b.key], "environment": "staging"}, cookie)[1])
    e = e["execution"]["key"]
    ra = js(post(port, f"/api/executions/{e}/manual-runs", {"test": a.key}, cookie)[1])["run"]["id"]
    assert post(port, f"/api/runs/{ra}/steps", {"step": 1, "status": "passed"}, cookie)[0].status == 200
    resp, payload = post(port, f"/api/runs/{ra}/pass", {}, cookie)  # the rest pass in one click
    assert resp.status == 200, payload
    out = js(payload)
    assert out["run"]["verdict"] == "pass" and out["execution_finished"] is False
    assert [s.status for s in svc.get_run(ra).steps] == ["passed", "passed"]
    rb = js(post(port, f"/api/executions/{e}/manual-runs", {"test": b.key}, cookie)[1])["run"]["id"]
    post(port, f"/api/runs/{rb}/steps", {"step": 1, "status": "blocked", "reason": "No stand"}, cookie)
    resp, payload = post(port, f"/api/runs/{rb}/pass", {}, cookie)
    assert resp.status == 400 and "step 1" in js(payload)["error"]["message"]
    post(port, f"/api/runs/{rb}/steps", {"step": 1, "status": "passed"}, cookie)
    post(port, f"/api/runs/{rb}/steps", {"step": 2, "status": "passed"}, cookie)
    resp, payload = post(port, f"/api/runs/{rb}/finish", {"verdict": "pass"}, cookie)
    assert resp.status == 200 and js(payload)["execution_finished"] is True
    assert svc.get_execution(e).status == "finished"


def test_manual_finish_leaves_the_execution_open_after_a_fail(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    _staging(svc)
    t = mk(svc, "Share")
    e = js(post(port, "/api/p/ACME/executions", {"keys": [t.key], "environment": "staging"}, cookie)[1])
    e = e["execution"]["key"]
    rid = js(post(port, f"/api/executions/{e}/manual-runs", {"test": t.key}, cookie)[1])["run"]["id"]
    post(port, f"/api/runs/{rid}/steps", {"step": 1, "status": "assertion_failed", "actual": "No", "reason": "No"},
         cookie)
    out = js(post(port, f"/api/runs/{rid}/finish", {"verdict": "fail"}, cookie)[1])
    assert out["execution_finished"] is False and svc.get_execution(e).status == "open"


def test_pass_all_refuses_an_agents_run(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    _staging(svc)
    t = mk(svc, "Share")
    e = svc.start_execution("ACME", [t.key], "staging")["execution"].key
    svc.approve_gate(e, "execution")
    agent = svc.start_run(t.key, 1, "staging", execution=e)
    resp, payload = post(port, f"/api/runs/{agent.id}/pass", {}, cookie)
    assert resp.status == 400 and "manual" in js(payload)["error"]["message"]


def test_execution_cancel_and_reopen_from_the_ui(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    _staging(svc)
    t = mk(svc, "Share")
    e = svc.start_execution("ACME", [t.key], "staging")["execution"].key
    assert post(port, f"/api/executions/{e}/cancel", {"reason": ""}, cookie)[0].status == 400
    resp, payload = post(port, f"/api/executions/{e}/cancel", {"reason": "Stand down"}, cookie)
    assert resp.status == 200, payload
    assert js(payload)["execution"]["status"] == "cancelled"
    assert js(payload)["execution"]["cancel_reason"] == "Stand down"
    resp, payload = post(port, f"/api/executions/{e}/reopen", {}, cookie)
    assert resp.status == 200 and js(payload)["execution"]["status"] == "open"


# ---- settings ----

def _settings_post(port, cookie, path, body):
    resp, payload = post(port, f"/api/p/ACME/settings/{path}", body, cookie)
    return resp.status, js(payload)


def test_settings_apps_addresses_and_rules(ui, svc, project):
    """Apps (kind, driver, description) are added, changed and removed with the CLI's checks; each environment holds
    each app's address; before/while rules are added for the team (in the project) or only for me (local)."""
    from evisay import config
    srv, port = ui
    cookie = login(srv, port)
    p = svc.get_project("ACME")
    svc.update_project_settings("ACME", p.settings_version, {"environments": {"dev1": "https://dev1.test"}})
    d = js(get(port, "/api/p/ACME/settings", cookie)[1])
    assert [a["name"] for a in d["apps"]] == ["web"] and d["apps"][0]["default"]
    assert d["app_choices"]["drivers"]["desktop"] == ["cdp", "peekaboo", "flaui"]
    v = d["settings_version"]
    status, out = _settings_post(port, cookie, "app", {"base_version": v, "name": "admin", "kind": "desktop",
                                                        "driver": "flaui", "description": "the Windows admin client"})
    assert status == 200, out
    v += 1
    assert svc.get_project("ACME").settings["apps"]["admin"] == {"kind": "desktop", "driver": "flaui",
                                                                 "description": "the Windows admin client"}
    assert _settings_post(port, cookie, "app", {"base_version": v, "name": "admin", "kind": "desktop",
                                                "driver": "mcp"})[0] == 400  # not a desktop driver
    status, out = _settings_post(port, cookie, "environment/app", {"base_version": v, "env": "dev1", "app": "admin",
                                                                   "build": "C:/builds/admin.exe"})
    assert status == 200, out
    v += 1
    assert svc.get_project("ACME").settings["environments"]["dev1"]["apps"]["admin"] == {"build": "C:/builds/admin.exe"}
    assert _settings_post(port, cookie, "environment/app", {"base_version": v, "env": "dev1", "app": "admin",
                                                            "url": "https://x.test"})[0] == 400  # desktop: a build
    d = js(get(port, "/api/p/ACME/settings", cookie)[1])
    dev1 = next(e for e in d["environments"] if e["name"] == "dev1")
    assert dev1["addresses"] == {"web": {"url": "https://dev1.test"}, "admin": {"build": "C:/builds/admin.exe"}}
    status, out = _settings_post(port, cookie, "environment/rule", {
        "base_version": v, "env": "dev1", "level": "team", "id": "reserve", "when": "before",
        "do": "Reserve dev1 in the stand calendar", "undo": "Release the reservation", "kinds": ["run", "explore"]})
    assert status == 200, out
    v += 1
    assert svc.get_project("ACME").settings["environments"]["dev1"]["rules"][0]["id"] == "reserve"
    status, out = _settings_post(port, cookie, "environment/rule", {
        "env": "dev1", "level": "personal", "id": "vpn", "when": "while", "do": "Stay on the VPN"})
    assert status == 200, out
    assert config.local_env_rules("ACME", "dev1")[0]["id"] == "vpn"
    assert _settings_post(port, cookie, "environment/rule", {"env": "dev1", "level": "personal", "id": "reserve",
                                                             "when": "while", "do": "x"})[0] == 400  # a team id
    assert _settings_post(port, cookie, "environment/rule", {"base_version": v, "env": "dev1", "level": "team",
                                                             "id": "bad", "when": "while", "do": "x",
                                                             "undo": "y"})[0] == 400  # undo only before
    d = js(get(port, "/api/p/ACME/settings", cookie)[1])
    dev1 = next(e for e in d["environments"] if e["name"] == "dev1")
    assert [(r["id"], r["level"]) for r in dev1["rules"]] == [("reserve", "team"), ("vpn", "personal")]
    assert _settings_post(port, cookie, "environment/rule/remove", {"env": "dev1", "level": "personal",
                                                                    "id": "vpn"})[0] == 200
    assert _settings_post(port, cookie, "environment/rule/remove", {"base_version": v, "env": "dev1",
                                                                    "level": "team", "id": "reserve"})[0] == 200
    v += 1
    svc.draft_test("ACME", "Admin", "", [Step("Open the client", "Shown", app="admin")])
    status, out = _settings_post(port, cookie, "app/remove", {"base_version": v, "name": "admin"})
    assert status == 400 and "test steps still act on admin" in out["error"]["message"]
    assert _settings_post(port, cookie, "app/remove", {"base_version": v, "name": "web"})[0] == 400  # the default


def test_settings_login_values_per_environment(ui, svc, project):
    """Each login shows its shared values and each environment's own, as set or missing; a value is set or forgotten
    for one environment, and only for an environment the project has."""
    from evisay import secrets
    srv, port = ui
    cookie = login(srv, port)
    p = svc.get_project("ACME")
    svc.update_project_settings("ACME", p.settings_version, {"environments": {"dev1": "https://dev1.test",
                                                                              "staging": "https://staging.test"}})
    svc.add_credential("ACME", "shop-admin", "login")
    secrets.provider().set("shop-admin.username", "shared-user")
    status, out = _settings_post(port, cookie, "secret", {"alias": "shop-admin", "field": "password", "env": "dev1",
                                                          "value": "dev1-pw"})
    assert status == 200 and out["alias"] == "shop-admin@dev1.password", out
    assert secrets.provider().get("shop-admin@dev1.password") == "dev1-pw"
    assert _settings_post(port, cookie, "secret", {"alias": "shop-admin", "field": "password", "env": "nowhere",
                                                   "value": "x"})[0] in (400, 404)
    resp, payload = get(port, "/api/p/ACME/settings", cookie)
    assert b"dev1-pw" not in payload and b"shared-user" not in payload
    cred = next(x for x in js(payload)["secrets"] if x["alias"] == "shop-admin")
    assert cred["envs"] == {"dev1": {"username": False, "password": True}, "staging": {"username": False, "password": False}}
    assert cred["fields"] == [{"field": "username", "set": True}, {"field": "password", "set": False}]
    assert _settings_post(port, cookie, "secret/forget", {"alias": "shop-admin", "field": "password",
                                                          "env": "dev1"})[0] == 200
    assert secrets.provider().get("shop-admin@dev1.password") is None


def test_settings_lists_every_other_stored_secret_by_name(ui, svc, project):
    """Stored secrets no login or tracker token of this project shows are listed by name (never value), marked
    when they are a login name, and can be forgotten; a name not stored is still refused."""
    from evisay import secrets
    srv, port = ui
    cookie = login(srv, port)
    svc.add_credential("ACME", "shop-admin", "login")
    secrets.provider().set("shop-admin.username", "shared-user")
    secrets.provider().set("sales.bypass.user", "someone@example.com")
    secrets.provider().set("zendesk.token", "zd-token-value")
    resp, payload = get(port, "/api/p/ACME/settings", cookie)
    assert b"someone@example.com" not in payload and b"zd-token-value" not in payload
    assert js(payload)["other_secrets"] == [{"alias": "sales.bypass.user", "login_name": True},
                                            {"alias": "zendesk.token", "login_name": False}]
    assert _settings_post(port, cookie, "secret/forget", {"alias": "zendesk.token"})[0] == 200
    assert secrets.provider().get("zendesk.token") is None
    assert _settings_post(port, cookie, "secret/forget", {"alias": "never.stored"})[0] == 400
    assert secrets.provider().get("sales.bypass.user") == "someone@example.com"


def test_settings_add_and_remove_a_login(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    status, out = _settings_post(port, cookie, "login", {"alias": "shop-admin", "type": "login_totp",
                                                         "description": "Shop admin", "purpose": "admin pages"})
    assert status == 200, out
    cred = svc.list_credentials("ACME")[0]
    assert (cred.alias, cred.type, cred.fields) == ("shop-admin", "login_totp", ["username", "password", "totp"])
    assert _settings_post(port, cookie, "login", {"alias": "shop-admin", "type": "login"})[0] in (400, 409)
    assert _settings_post(port, cookie, "login", {"alias": "bad alias", "type": "login"})[0] == 400
    assert _settings_post(port, cookie, "login", {"alias": "x", "type": "nope"})[0] == 400
    d = js(get(port, "/api/p/ACME/settings", cookie)[1])
    assert "login_totp" in d["login_types"]
    assert _settings_post(port, cookie, "login/remove", {"alias": "shop-admin"})[0] == 200
    assert svc.list_credentials("ACME") == []
def test_settings_tracker_fields_follow_the_tracker_type(ui, svc, project):
    """The tracker form names only the fields its type uses (Azure: team project; GitLab: default repository; Jira:
    account email); saving drops fields the type does not use, so a YouTrack project carries no stray repo or email."""
    srv, port = ui
    cookie = login(srv, port)
    p = svc.get_project("ACME")
    svc.update_project_settings("ACME", p.settings_version, {"tracker": {
        "type": "youtrack", "access": "api", "base_url": "https://yt.example.test", "email": "me@example.test",
        "default_repo": "g/p"}})
    d = js(get(port, "/api/p/ACME/settings", cookie)[1])
    fields = d["tracker"]["fields"]
    assert [f["name"] for f in fields["youtrack"]] == ["base_url"]
    assert [f["name"] for f in fields["azure"]] == ["base_url", "project"]
    assert [f["name"] for f in fields["gitlab"]] == ["base_url", "default_repo"]
    assert [f["name"] for f in fields["jira"]] == ["base_url", "email"]
    assert all(f["help"] for t in fields.values() for f in t)
    v = d["settings_version"]
    resp, payload = post(port, "/api/p/ACME/settings/tracker", {"base_version": v, "type": "youtrack", "access": "api",
                                                                "base_url": "https://yt.example.test"}, cookie)
    assert resp.status == 200, payload
    assert svc.get_project("ACME").settings["tracker"] == {"type": "youtrack", "access": "api",
                                                           "base_url": "https://yt.example.test"}


def test_settings_test_management_set_up_and_change(ui, svc, project):
    """Test management can be set up and changed here, checked like `evisay project set`: a known tool and one of its
    servers, evidence choices; a tool change that would orphan links already made is refused."""
    srv, port = ui
    cookie = login(srv, port)
    d = js(get(port, "/api/p/ACME/settings", cookie)[1])
    assert d["test_management"] == {}
    assert "testrail" in d["tm_choices"]["tools"]
    assert "uarlouski-testrail-mcp-server" in d["tm_choices"]["servers"]["testrail"]
    assert d["tm_choices"]["evidence_kinds"][0] == "final_screenshot"
    v = d["settings_version"]

    def save(body):
        resp, payload = post(port, "/api/p/ACME/settings/test-management", {"base_version": v, **body}, cookie)
        return resp.status, js(payload)

    status, out = save({"tool": "testrail", "server": "uarlouski-testrail-mcp-server", "project": "1",
                        "evidence": {"passed": "steps"}})
    assert status == 200, out
    tm = svc.get_project("ACME").settings["test_management"]
    assert tm["tool"] == "testrail" and tm["project"] == "1" and tm["evidence"]["passed"] == ["step_screenshots"]
    v += 1
    assert save({"tool": "testrail", "server": "xray-cloud-plugin", "project": "1"})[0] == 400  # Xray's server
    assert save({"tool": "testrail", "server": "uarlouski-testrail-mcp-server", "project": "1",
                 "evidence": {"passed": "maybe"}})[0] == 400
    t = mk(svc, "Linked")
    svc.tm_link("ACME", "testrail", "test", t.key, "C1")
    status, out = save({"tool": "xray-cloud", "server": "xray-cloud-plugin", "project": "SHOP"})
    assert status == 400 and "link" in out["error"]["message"]
    status, out = save({"tool": "testrail", "server": "testrail-official", "project": "2", "folder_root": "Evisay"})
    assert status == 200, out
    assert svc.get_project("ACME").settings["test_management"]["folder_root"] == "Evisay"



def test_settings_show_everything_but_secret_values(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    from evisay import secrets
    p = svc.get_project("ACME")
    svc.update_project_settings("ACME", p.settings_version, {
        "environments": {"dev1": "https://dev1.example.test", "prod": {"url": "https://example.test",
                                                                      "exploration": "forbidden"}},
        "tracker": {"type": "youtrack", "access": "api", "base_url": "https://yt.example.test", "project": "SHOP"}})
    secrets.provider().set("youtrack", "TOKEN-VALUE-1")
    svc.add_credential("ACME", "shop-admin", "login")
    secrets.provider().set("shop-admin.username", "admin@example.test")
    resp, payload = get(port, "/api/p/ACME/settings", cookie)
    assert resp.status == 200, payload
    assert b"TOKEN-VALUE-1" not in payload and b"admin@example.test" not in payload
    d = js(payload)
    assert [(e["name"], e["url"], e["exploration"]) for e in d["environments"]] == [
        ("dev1", "https://dev1.example.test", "forbidden"), ("prod", "https://example.test", "forbidden")]
    assert [e["exploration_set"] for e in d["environments"]] == [False, True]  # dev1 has the default
    assert d["tracker"]["base_url"] == "https://yt.example.test" and d["tracker"]["token"] == "set"
    cred = next(s for s in d["secrets"] if s["alias"] == "shop-admin")
    assert cred["fields"] == [{"field": "username", "set": True}, {"field": "password", "set": False}]
    assert "browser_driver" in d["machine"]


def test_settings_change_environments_tracker_secrets_and_driver(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    from evisay import config, secrets
    p = svc.get_project("ACME")
    svc.update_project_settings("ACME", p.settings_version, {
        "environments": {"dev1": {"url": "https://dev1.example.test", "apps": {"admin": {"url": "https://a.test"}}}},
        "tracker": {"type": "youtrack", "access": "api", "base_url": "https://yt.example.test", "project": "SHOP"}})
    v = svc.get_project("ACME").settings_version

    def save(path, body):
        resp, payload = post(port, path, body, cookie)
        return resp.status, js(payload)

    status, out = save("/api/p/ACME/settings/environment", {"base_version": v, "name": "dev1",
                                                              "url": "https://dev1b.example.test",
                                                              "exploration": "disposable"})
    assert status == 200, out
    env = svc.get_project("ACME").settings["environments"]["dev1"]
    assert env == {"url": "https://dev1b.example.test", "exploration": "disposable",
                   "apps": {"admin": {"url": "https://a.test"}}}  # the rest of the entry is kept
    assert save("/api/p/ACME/settings/environment", {"base_version": v, "name": "x", "url": "https://x.test"})[0] == 409
    v += 1
    for bad in ({"name": "bad name", "url": "https://x.test"}, {"name": "x", "url": "x.test"},
                {"name": "x", "url": "https://x.test", "exploration": "maybe"}):
        status, out = save("/api/p/ACME/settings/environment", {"base_version": v, **bad})
        assert status == 400, bad
    assert save("/api/p/ACME/settings/environment", {"base_version": v, "name": "stage",
                                                      "url": "https://stage.test"})[0] == 200
    v += 1
    assert save("/api/p/ACME/settings/environment/remove", {"base_version": v, "name": "stage"})[0] == 200
    v += 1
    assert "stage" not in svc.get_project("ACME").settings["environments"]
    status, out = save("/api/p/ACME/settings/tracker", {"base_version": v, "type": "azure",
                                                         "base_url": "https://dev.azure.com/acme", "project": "Shop"})
    assert status == 200, out
    tr = svc.get_project("ACME").settings["tracker"]
    assert tr == {"type": "azure", "access": "api", "base_url": "https://dev.azure.com/acme", "project": "Shop"}
    v += 1
    assert save("/api/p/ACME/settings/tracker", {"base_version": v, "base_url": "ftp://x"})[0] == 400
    assert save("/api/p/ACME/settings/secret", {"alias": "youtrack", "value": "x"})[0] == 400  # no longer its tracker
    assert save("/api/p/ACME/settings/secret", {"alias": "azure", "value": "NEW-TOKEN"})[0] == 200
    assert secrets.provider().get("azure") == "NEW-TOKEN"
    assert save("/api/p/ACME/settings/secret", {"alias": "database-password", "value": "x"})[0] == 400
    svc.add_credential("ACME", "shop-admin", "login")
    assert save("/api/p/ACME/settings/secret", {"alias": "shop-admin", "field": "password", "value": "pw"})[0] == 200
    assert secrets.provider().get("shop-admin.password") == "pw"
    assert save("/api/p/ACME/settings/secret", {"alias": "shop-admin", "field": "nope", "value": "pw"})[0] == 400
    assert save("/api/p/ACME/settings/secret/forget", {"alias": "shop-admin", "field": "password"})[0] == 200
    assert secrets.provider().get("shop-admin.password") is None
    assert save("/api/settings/machine", {"name": "browser_driver", "value": "cli"})[0] == 200
    assert config.load()["browser_driver"] == "cli"
    assert save("/api/settings/machine", {"name": "database_url", "value": "postgres://x"})[0] == 400


def _base(svc):
    return {"base_version": svc.get_project("ACME").settings_version}


def test_settings_simple_sections_write_and_refuse(ui, svc, project):
    """Roles, evidence, exploration limits, code, automation, agent models and the project's browser driver are
    written with the CLI's checks (evisay.setting_checks)."""
    srv, port = ui
    cookie = login(srv, port)
    sp = lambda path, body: _settings_post(port, cookie, path, {**_base(svc), **body})  # noqa: E731
    assert sp("roles", {"name": "admin", "description": "Admins", "login_url": "https://acme.test/login"})[0] == 200
    assert svc.get_project("ACME").settings["roles"]["admin"] == {"description": "Admins",
                                                                  "login_url": "https://acme.test/login"}
    status, out = sp("roles", {"name": "bad name", "description": "x"})
    assert status == 400 and "role name" in out["error"]["message"]
    assert sp("roles", {"name": "admin", "login_url": "ftp://x"})[0] == 400
    assert sp("roles/remove", {"name": "admin"})[0] == 200
    assert "admin" not in (svc.get_project("ACME").settings.get("roles") or {})
    assert sp("evidence", {"video": "always", "steps": "full"})[0] == 200
    assert svc.get_project("ACME").settings["evidence"] == {"video": "always", "steps": "full"}
    assert sp("evidence", {"video": "sometimes"})[0] == 400
    assert sp("exploration", {"values": {"budget_minutes": 30, "action_policy": "submit_safe"}})[0] == 200
    assert svc.get_project("ACME").settings["exploration"] == {"budget_minutes": 30, "action_policy": "submit_safe"}
    assert sp("exploration", {"values": {"sso_origins": ["login.acme"]}})[0] == 400
    assert sp("code", {"name": "web", "path": "/r/web", "remote": "acme/web", "host": "github"})[0] == 200
    assert svc.get_project("ACME").settings["code"]["repos"]["web"] == {"path": "/r/web", "remote": "acme/web",
                                                                        "host": "github"}
    assert sp("code", {"name": "web", "path": "/r/web", "host": "bitbucket"})[0] == 400
    assert sp("automation", {"repo": "/r/e2e"})[0] == 200
    assert svc.get_project("ACME").settings["automation"] == {"repo": "/r/e2e"}
    assert sp("code/remove", {"name": "web"})[0] == 200
    assert "code" not in svc.get_project("ACME").settings  # the last repo gone, the empty section goes too
    assert sp("agents", {"agent": "explorer", "model": "opus", "effort": "high"})[0] == 200
    assert svc.get_project("ACME").settings["agents"]["explorer"] == {"model": "opus", "effort": "high"}
    assert sp("agents", {"agent": "explorer", "model": "gpt"})[0] == 400
    assert sp("browser-driver", {"driver": "cli"})[0] == 200
    assert svc.get_project("ACME").settings["browser_driver"] == "cli"
    assert sp("browser-driver", {"driver": "selenium"})[0] == 400
    d = js(get(port, "/api/p/ACME/settings", cookie)[1])
    assert d["evidence"]["values"] == {"video": "always", "steps": "full"}
    assert d["evidence"]["defaults"] == {"video": "failures", "steps": "light", "network": "full"}
    assert d["exploration"]["values"]["budget_minutes"] == 30 and d["exploration"]["defaults"]["budget_entries"] == 40
    assert d["code"]["automation_repo"] == "/r/e2e" and d["agents"]["values"]["explorer"]["model"] == "opus"
    assert "opus" in d["agents"]["choices"]["models"] and d["browser_driver"] == "cli"


def test_settings_simple_sections_stale_version(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    assert _settings_post(port, cookie, "roles", {"base_version": 0, "name": "admin", "description": "x"})[0] == 409
    assert "roles" not in svc.get_project("ACME").settings


def test_settings_evidence_cleared_back_to_default(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    _settings_post(port, cookie, "evidence", {**_base(svc), "video": "always", "steps": "full"})
    assert _settings_post(port, cookie, "evidence", {**_base(svc), "video": None, "steps": "full"})[0] == 200
    assert svc.get_project("ACME").settings["evidence"] == {"steps": "full"}
    _settings_post(port, cookie, "exploration", {**_base(svc), "values": {"budget_minutes": 30}})
    _settings_post(port, cookie, "exploration", {**_base(svc), "values": {"budget_minutes": None}})
    assert "budget_minutes" not in (svc.get_project("ACME").settings.get("exploration") or {})


def test_settings_include_setup_steps(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    d = js(get(port, "/api/p/ACME/settings", cookie)[1])
    steps = d["setup"]["steps"]
    assert [s["id"] for s in steps][:3] == ["user", "project", "tracker"]
    assert all("evisay " not in (s["hint"] or "") for s in steps)
    assert {s["id"]: s["status"] for s in steps}["environments"] == "missing"


def test_setup_deletes_a_project_after_a_backup(ui, svc):
    from evisay import paths
    srv, port = ui
    cookie = login(srv, port)
    svc.create_project("BAD", "Bad", {})
    assert post(port, "/api/projects/delete", {"key": "BAD", "confirm": "bad"}, cookie)[0].status == 400
    resp, payload = post(port, "/api/projects/delete", {"key": "BAD", "confirm": "BAD"}, cookie)
    assert resp.status == 200, payload
    out = js(payload)
    assert out["deleted"] == "BAD" and out["backup"].startswith(str(paths.home() / "backups"))
    assert post(port, "/api/projects/delete", {"key": "BAD", "confirm": "BAD"}, cookie)[0].status == 404


def test_setup_create_project_and_make_it_active(ui, svc):
    """A machine with no project: the Setup page shows the steps, creates a project and makes it the active one."""
    from evisay import config

    srv, port = ui
    cookie = login(srv, port)
    d = js(get(port, "/api/setup", cookie)[1])
    assert {s["id"]: s["status"] for s in d["steps"]}["project"] == "missing"
    assert d["projects"] == [] and d["active_project"] is None and "user.name" in d["machine"]["values"]
    assert post(port, "/api/projects/create", {"key": "SHOP", "name": "Shop"}, cookie)[0].status == 200
    assert post(port, "/api/projects/create", {"key": "SHOP", "name": "Shop"}, cookie)[0].status == 409
    assert post(port, "/api/projects/create", {"key": "shop", "name": "x"}, cookie)[0].status == 400
    assert post(port, "/api/projects/create", {"key": "NONAME", "name": " "}, cookie)[0].status == 400
    assert post(port, "/api/projects/active", {"key": "NOPE"}, cookie)[0].status == 404
    assert post(port, "/api/projects/active", {"key": "SHOP"}, cookie)[0].status == 200
    assert config.load()["active_project"] == "SHOP"
    d = js(get(port, "/api/setup", cookie)[1])
    assert d["projects"] == [{"key": "SHOP", "name": "Shop", "active": True}] and d["active_project"] == "SHOP"
    assert {s["id"]: s["status"] for s in d["steps"]}["project"] == "ok"


def test_settings_new_project_renders_defaults(ui, svc):
    srv, port = ui
    cookie = login(srv, port)
    post(port, "/api/projects/create", {"key": "NEW", "name": "New"}, cookie)
    d = js(get(port, "/api/p/NEW/settings", cookie)[1])
    assert d["evidence"]["defaults"] == {"video": "failures", "steps": "light", "network": "full"} and d["roles"] == {}
    assert d["code"]["repos"] == {} and d["setup"]["steps"]
    assert d["project"] == {"key": "NEW", "name": "New", "active": False}
    assert d["setup"]["commands"] == {}  # no Playwright MCP or desktop tool to install: nothing to copy


def test_settings_role_and_repo_by_name_even_with_a_dot(ui, svc, project):
    """Review I2/I3: entries are addressed by name (a dot stays in the name); a role saved with only its name is kept;
    blanking a description keeps the role; Remove removes exactly that entry."""
    srv, port = ui
    cookie = login(srv, port)
    p = svc.get_project("ACME")
    svc.update_project_settings("ACME", p.settings_version, {"code": {"repos": {"acme.web": {"path": "/r/a"}}},
                                                             "roles": {"admin": {"description": "Admins"}}})
    sp = lambda path, body: _settings_post(port, cookie, path, {**_base(svc), **body})  # noqa: E731
    assert sp("code", {"name": "acme.web", "path": "/r/b"})[0] == 200
    assert svc.get_project("ACME").settings["code"]["repos"] == {"acme.web": {"path": "/r/b"}}
    assert sp("code/remove", {"name": "acme.web"})[0] == 200
    assert "code" not in svc.get_project("ACME").settings
    assert sp("roles", {"name": "guest"})[0] == 200
    assert svc.get_project("ACME").settings["roles"]["guest"] == {}
    assert sp("roles", {"name": "admin", "description": ""})[0] == 200
    assert svc.get_project("ACME").settings["roles"]["admin"] == {}


def test_settings_say_what_default_means(ui, svc, project):
    """'default' is shown with what applies: each agent's own model and effort, and evidence.network full."""
    srv, port = ui
    cookie = login(srv, port)
    d = js(get(port, "/api/p/ACME/settings", cookie)[1])
    assert d["agents"]["defaults"]["explorer"] == {"model": "sonnet", "effort": "high"}
    assert d["agents"]["defaults"]["tech-analyst"] == {"model": "opus", "effort": None}
    assert d["evidence"]["defaults"] == {"video": "failures", "steps": "light", "network": "full"}


def _tm(svc, **tm):
    p = svc.get_project("ACME")
    svc.update_project_settings("ACME", p.settings_version, {**p.settings, "test_management": tm})


def test_tm_choices_say_what_the_server_can_attach(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    for tm, attach in (({"tool": "testrail", "server": "uarlouski-testrail-mcp-server"}, "yes"),
                       ({"tool": "xray-cloud", "server": "xray-cloud-plugin"}, "no"),
                       ({"tool": "qase", "server": "qase-mcp"}, "depends"), ({}, None)):
        _tm(svc, **tm)
        d = js(get(port, "/api/p/ACME/settings", cookie)[1])
        assert d["tm_choices"]["attach"] == attach, tm
    c = d["tm_choices"]
    assert c["evidence_kinds"] == ["final_screenshot", "step_screenshots", "video", "console", "network", "a11y"]
    assert c["captures"]["flaui"] == ["screenshot"] and "video" in c["captures"]["peekaboo"]
    assert c["default_statuses"]["xray-cloud"]["pass"]


def test_tm_servers_lists_found_catalog_and_configured(ui, svc, project, monkeypatch):
    from evisay import integrations, plugin_config
    monkeypatch.setattr(plugin_config, "_mcp_servers", lambda: [("qase-mcp", "npx qase"), ("playwright", "npx pw")])
    monkeypatch.setattr(integrations, "detect", lambda category: [])
    srv, port = ui
    cookie = login(srv, port)
    d = js(get(port, "/api/p/ACME/settings/test-management/servers?tool=testrail", cookie)[1])
    assert d["found"] == [] and d["configured"] == ["playwright", "qase-mcp"]
    assert any(s["id"] == "uarlouski-testrail-mcp-server" and s["install"] for s in d["catalog"])
    assert js(get(port, "/api/p/ACME/settings/test-management/servers?tool=qase", cookie)[1])["catalog"] == []


def test_reach_and_lists_redact_what_the_server_says(ui, svc, project, monkeypatch):
    from evisay.errors import Unavailable
    from evisay.tm import reach

    def refuse(settings, timeout=60.0):
        raise Unavailable("server said TESTRAIL_API_KEY=abc123secretvalue and stopped")
    monkeypatch.setattr(reach, "open_reader_client", refuse)
    _tm(svc, tool="testrail", server="uarlouski-testrail-mcp-server", project="1")
    srv, port = ui
    cookie = login(srv, port)
    status, out = _settings_post(port, cookie, "test-management/reach", {})
    assert status == 200 and out["way"] == "carried" and "abc123" not in json.dumps(out)
    status, out = _settings_post(port, cookie, "test-management/lists", {})
    assert status == 200 and out["projects"] == [] and "abc123" not in json.dumps(out) and out["reason"]


def test_lists_from_testrail(ui, svc, project, monkeypatch):
    from contextlib import contextmanager
    from evisay.tm import reach

    class Fake:
        def call(self, tool, arguments=None):
            value = {"query_project": {"projects": [{"id": 1, "name": "Shop"}]},
                     "get_statuses": [{"label": "Passed"}, {"label": "Failed"}]}[tool]
            return type("R", (), {"json": lambda _s: value})()

    @contextmanager
    def fake(settings, timeout=60.0):
        yield Fake()
    monkeypatch.setattr(reach, "open_reader_client", fake)
    _tm(svc, tool="testrail", server="uarlouski-testrail-mcp-server", project="1")
    srv, port = ui
    cookie = login(srv, port)
    status, out = _settings_post(port, cookie, "test-management/lists", {})
    assert status == 200 and out["projects"] == [{"id": "1", "name": "Shop"}] and out["statuses"] == ["Passed", "Failed"]
    assert out["automation_fields"] == [] and "could not list the tool's fields" in out["automation_reason"]


def test_lists_for_other_servers_say_type_it(ui, svc, project):
    _tm(svc, tool="xray-cloud", server="xray-cloud-plugin", project="SHOP")
    srv, port = ui
    cookie = login(srv, port)
    status, out = _settings_post(port, cookie, "test-management/lists", {})
    assert status == 200 and out["projects"] == [] and "type" in out["reason"]


def test_sync_saves_scalars_and_item_statuses(ui, svc, project):
    _tm(svc, tool="testrail", server="uarlouski-testrail-mcp-server", project="1")
    srv, port = ui
    cookie = login(srv, port)
    status, out = _settings_post(port, cookie, "test-management/sync", {
        **_base(svc), "enabled": True, "direction": "both", "source_of_truth": "evisay", "interval_hours": 8,
        "statuses": {"Ready": "ready", "Draft": "skip", "Old": ""}})
    assert status == 200, out
    sync = svc.get_project("ACME").settings["test_management"]["sync"]
    assert (sync["enabled"], sync["direction"], sync["source_of_truth"], sync["interval_hours"]) == \
        (True, "both", "evisay", 8)
    assert sync["statuses"] == {"Ready": "ready", "Draft": "skip"}


def test_sync_saves_export_and_automated_merged_over_current(ui, svc, project):
    _tm(svc, tool="testrail", server="uarlouski-testrail-mcp-server", project="1")
    srv, port = ui
    cookie = login(srv, port)
    status, out = _settings_post(port, cookie, "test-management/sync", {
        **_base(svc), "export": {"draft": "Draft"}, "automated": {"field": "custom_automation_type"}})
    assert status == 200, out
    status, out = _settings_post(port, cookie, "test-management/sync", {
        **_base(svc), "export": {"obsolete": "Deprecated", "approved": None},
        "automated": {"values": ["2"], "export": True}})
    assert status == 200, out
    sync = svc.get_project("ACME").settings["test_management"]["sync"]
    assert sync["export"] == {"draft": "Draft", "obsolete": "Deprecated", "approved": None}
    assert sync["automated"] == {"field": "custom_automation_type", "values": ["2"], "export": True}
    assert _settings_post(port, cookie, "test-management/sync", {**_base(svc), "export": {"retired": "x"}})[0] == 400
    assert _settings_post(port, cookie, "test-management/sync", {**_base(svc), "automated": {"values": "x"}})[0] == 400
    assert _settings_post(port, cookie, "test-management/sync", {**_base(svc), "export": "x"})[0] == 400


def test_sync_refuses_what_tm_sync_set_refuses(ui, svc, project):
    _tm(svc, tool="testrail", server="uarlouski-testrail-mcp-server", project="1")
    srv, port = ui
    cookie = login(srv, port)
    assert _settings_post(port, cookie, "test-management/sync", {**_base(svc), "direction": "sideways"})[0] == 400
    assert _settings_post(port, cookie, "test-management/sync", {**_base(svc), "statuses": {"X": "maybe"}})[0] == 400
    assert _settings_post(port, cookie, "test-management/sync", {"direction": "both"})[0] == 400  # no base_version


def test_evidence_saves_as_kinds(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    status, out = _settings_post(port, cookie, "test-management", {
        **_base(svc), "tool": "testrail", "server": "uarlouski-testrail-mcp-server", "project": "1",
        "evidence": {"passed": [], "failed": ["video"]}})
    assert status == 200, out
    assert svc.get_project("ACME").settings["test_management"]["evidence"] == {"passed": [], "failed": ["video"]}


def test_tool_change_with_links_names_how_many(ui, svc, project):
    _tm(svc, tool="testrail", server="uarlouski-testrail-mcp-server", project="1")
    for n in (1, 2):
        svc.tm_link("ACME", "testrail", "test", mk(svc, f"Linked {n}").key, f"C{n}")
    srv, port = ui
    cookie = login(srv, port)
    status, out = _settings_post(port, cookie, "test-management", {
        **_base(svc), "tool": "xray-cloud", "server": "xray-cloud-plugin", "project": "SHOP"})
    assert status == 400 and "2 test-management link" in out["error"]["message"]


def test_nothing_starts_a_server_on_show(ui, svc, project, monkeypatch):
    from evisay.tm import reach

    def boom(*a, **k):
        raise AssertionError("a server was started")
    monkeypatch.setattr(reach, "open_reader_client", boom)
    monkeypatch.setattr(reach, "reach", boom)
    _tm(svc, tool="testrail", server="uarlouski-testrail-mcp-server", project="1")
    srv, port = ui
    cookie = login(srv, port)
    assert get(port, "/api/p/ACME/settings", cookie)[0].status == 200


def test_tm_servers_offers_custom_servers_and_only_valid_names(ui, svc, project, monkeypatch):
    """Review I1: a catalog tool's custom-mapped server is offered; plugin ids (name@plugin) are not server names."""
    from evisay import integrations, plugin_config
    monkeypatch.setattr(plugin_config, "_mcp_servers", lambda: [("qase-mcp", "npx"), ("playwright@anthropic-x", "p")])
    monkeypatch.setattr(integrations, "detect", lambda category: [])
    integrations.save_custom("test_management", "xray-cloud", "my-xray", {"create_test": "create_test"})
    srv, port = ui
    cookie = login(srv, port)
    d = js(get(port, "/api/p/ACME/settings/test-management/servers?tool=xray-cloud", cookie)[1])
    assert "my-xray" in [s["id"] for s in d["catalog"]]
    assert d["configured"] == ["qase-mcp"]


def test_lists_redact_the_servers_own_token(ui, svc, project, monkeypatch):
    from evisay.errors import Unavailable
    from evisay.tm import reach
    token = "Zx9fK2LmQp7RtY4w"
    monkeypatch.setattr(reach, "find_server_entry", lambda server_id: {"env": {}, "headers": {"X-Key": token}})

    def refuse(settings, timeout=60.0):
        raise Unavailable(f"bad key {token}")
    monkeypatch.setattr(reach, "open_reader_client", refuse)
    _tm(svc, tool="testrail", server="uarlouski-testrail-mcp-server", project="1")
    srv, port = ui
    cookie = login(srv, port)
    status, out = _settings_post(port, cookie, "test-management/lists", {})
    assert status == 200 and token not in json.dumps(out)


def test_settings_test_management_tool_can_be_cleared(ui, svc, project):
    """No tool: the tool's server, project, folder root, statuses and sync go with it; what to attach stays."""
    srv, port = ui
    cookie = login(srv, port)
    p = svc.get_project("ACME")
    svc.update_project_settings("ACME", p.settings_version, {**p.settings, "test_management": {
        "tool": "testrail", "server": "uarlouski-testrail-mcp-server", "project": "1", "folder_root": "Evisay",
        "statuses": {"pass": "Passed"}, "sync": {"enabled": True}, "evidence": {"passed": [], "failed": ["video"]}}})
    v = svc.get_project("ACME").settings_version
    resp, payload = post(port, "/api/p/ACME/settings/test-management",
                         {"base_version": v, "tool": "", "server": "", "project": ""}, cookie)
    assert resp.status == 200, payload
    assert svc.get_project("ACME").settings["test_management"] == {"evidence": {"passed": [], "failed": ["video"]}}


# ---- machines and 2FA keys ----

TOTP_KEY = "JBSWY3DPEHPK3PXP"


def test_settings_machines_add_use_and_remove(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    _staging(svc)
    d = js(get(port, "/api/p/ACME/settings", cookie)[1])
    assert [m["name"] for m in d["machine"]["machines"]] == ["local"] and d["machine_for"] == {}
    add = lambda body: post(port, "/api/settings/machines/add", body, cookie)  # noqa: E731
    assert add({"name": "grid", "kind": "playwright-server", "endpoint": "ws://grid:3000"})[0].status == 200
    assert add({"name": "vm", "kind": "cdp", "endpoint": ""})[0].status == 400
    assert add({"name": "box", "kind": "docker", "port": "3001"})[0].status == 200
    assert config.machines()["box"] == {"kind": "docker", "port": 3001}
    use = lambda body: post(port, "/api/p/ACME/settings/machines/use", body, cookie)  # noqa: E731
    assert use({"env": "staging", "app": "web", "machine": "grid"})[0].status == 200
    assert use({"env": "nowhere", "app": "web", "machine": "grid"})[0].status in (400, 404)
    assert use({"env": "staging", "app": "mobile", "machine": "grid"})[0].status in (400, 404)
    d = js(get(port, "/api/p/ACME/settings", cookie)[1])
    assert d["machine_for"] == {"staging": {"web": "grid"}}
    resp, payload = post(port, "/api/settings/machines/remove", {"name": "grid"}, cookie)
    assert resp.status == 400 and "in use" in js(payload)["error"]["message"]
    resp, payload = post(port, "/api/settings/machines/start", {"name": "grid"}, cookie)
    assert resp.status == 400 and "docker" in js(payload)["error"]["message"]
    use({"env": "staging", "app": "web", "machine": "local"})
    assert post(port, "/api/settings/machines/remove", {"name": "grid"}, cookie)[0].status == 200


def _totp_login(port, cookie):
    status, out = _settings_post(port, cookie, "login", {"alias": "shop-admin", "type": "login_totp"})
    assert status == 200, out


def test_settings_totp_key_is_read_from_a_link_and_shows_only_the_code(ui, svc, project):
    srv, port = ui
    cookie = login(srv, port)
    _totp_login(port, cookie)
    status, out = _settings_post(port, cookie, "secret", {"alias": "shop-admin", "field": "totp",
                                                          "value": f"otpauth://totp/Shop:qa?secret={TOTP_KEY}"})
    assert status == 200, out
    assert secrets.provider().get("shop-admin.totp") == TOTP_KEY
    status, out = _settings_post(port, cookie, "secret", {"alias": "shop-admin", "field": "totp", "value": "hello"})
    assert status == 400 and "authenticator key" in out["error"]["message"]
    status, out = _settings_post(port, cookie, "secret/code", {"alias": "shop-admin"})
    assert status == 200, out
    assert re.fullmatch(r"\d{6}", out["code"]) and 0 < out["valid_for_seconds"] <= 30
    assert TOTP_KEY not in json.dumps(out)


def test_settings_totp_key_read_from_a_browser_session(ui, svc, project, tmp_path, monkeypatch):
    srv, port = ui
    cookie = login(srv, port)
    _totp_login(port, cookie)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    script = bindir / "playwright-cli"
    script.write_text('#!/bin/sh\nout=""\nprev=""\nfor a in "$@"; do\n'
                      '  if [ "$prev" = "--filename" ]; then out="$a"; fi\n  prev="$a"\ndone\n'
                      '[ -n "$out" ] && cat "$FAKE_PAGE" > "$out"\nexit 0\n')
    script.chmod(0o755)
    page = tmp_path / "page.txt"
    page.write_text(f'<a href="otpauth://totp/Shop:qa?secret={TOTP_KEY}">scan</a>')
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    monkeypatch.setenv("FAKE_PAGE", str(page))
    status, out = _settings_post(port, cookie, "secret/capture", {"alias": "shop-admin", "session": "default"})
    assert status == 200, out
    assert secrets.provider().get("shop-admin.totp") == TOTP_KEY and TOTP_KEY not in json.dumps(out)
    status, out = _settings_post(port, cookie, "secret/capture", {"alias": "shop-admin", "session": "bad name!"})
    assert status == 400
