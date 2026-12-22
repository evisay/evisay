"""Deleting a project: every row of it, after a backup, in one transaction; other projects keep every row."""
from __future__ import annotations

import hashlib

import pytest

from evisay import config, hooks, paths
from evisay.bundle.delete import delete_project
from evisay.errors import Invalid, NotFound
from evisay.models import Step

SUB = {"agent_id": "a1", "agent_type": "general-purpose"}
OUTSIDER = {"agent_id": "o1", "agent_type": "general-purpose"}  # the user's own agent: no binding, not evisay:*
pytestmark = pytest.mark.usefixtures("sub_is_evisays_agent")  # SUB is one of Evisay's own agents (see conftest)


def _with_data(svc, key, shot: bytes):
    svc.create_project(key, key.title(), {"environments": {"local": "https://app.local"}})
    t = svc.draft_test(key, "Owner pays", "", [Step("Pay", "Paid")], story_ref=f"{key}-1")
    svc.approve_test(t.key, 1)
    svc.open_question(key, "who pays?")
    run = svc.start_run(t.key, 1, "local")
    folder = paths.tmp_dir() / str(run.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "s.png").write_bytes(shot)
    svc.add_evidence(run.id, folder / "s.png", "shot", 1, "screenshot")
    svc.sync_evidence(key)
    return t.key


def _count(db, sql, *args):
    with db.connect() as conn:
        return conn.execute(sql, args).fetchone()["n"]


def test_delete_removes_every_row_of_the_project_and_nothing_else(svc, db, tmp_path):
    _with_data(svc, "BAD", b"only-bad-bytes")
    other = _with_data(svc, "JETPROFILE", b"kept-bytes")
    out = delete_project(svc, "BAD", confirm="BAD", backup_dir=tmp_path)
    with pytest.raises(NotFound):
        svc.get_project("BAD")
    assert svc.get_test(other).key == other
    assert out["deleted"] == "BAD" and out["rows"]["tests"] == 1 and out["rows"]["projects"] == 1
    assert out["backup"].startswith(str(tmp_path)) and out["backup"].endswith(".evisay")
    assert _count(db, "select count(*) as n from evidence_blobs where sha256 = %s",
                  hashlib.sha256(b"only-bad-bytes").hexdigest()) == 0  # no project uses them any more
    assert _count(db, "select count(*) as n from evidence_blobs where sha256 = %s",
                  hashlib.sha256(b"kept-bytes").hexdigest()) == 1


def test_the_backup_restores_what_was_deleted(svc, tmp_path):
    from evisay.bundle.restore import restore
    key = _with_data(svc, "BAD", b"bytes")
    out = delete_project(svc, "BAD", confirm="BAD", backup_dir=tmp_path)
    restore(svc, out["backup"])
    assert svc.get_test(key).key == key


def test_the_key_must_be_typed_again(svc, tmp_path):
    svc.create_project("BAD", "Bad", {})
    for wrong in (None, "", "bad", "JETPROFILE"):
        with pytest.raises(Invalid, match="type the project key"):
            delete_project(svc, "BAD", confirm=wrong, backup_dir=tmp_path)
    assert svc.get_project("BAD").key == "BAD"


def test_an_archived_project_can_be_deleted(svc, tmp_path):
    _with_data(svc, "BAD", b"x-bytes")
    svc.archive_project("BAD", "made by mistake")
    delete_project(svc, "BAD", confirm="BAD", backup_dir=tmp_path)
    with pytest.raises(NotFound):
        svc.get_project("BAD")


def test_deleting_the_active_project_leaves_none_active(svc, tmp_path):
    svc.create_project("BAD", "Bad", {})
    config.set_value("active_project", "BAD")
    delete_project(svc, "BAD", confirm="BAD", backup_dir=None)
    assert not config.load().get("active_project")


def test_without_a_backup_nothing_is_written(svc, tmp_path):
    svc.create_project("BAD", "Bad", {})
    out = delete_project(svc, "BAD", confirm="BAD", backup_dir=None)
    assert out["backup"] is None and list(tmp_path.glob("*.evisay")) == []


def test_a_subagent_never_deletes_a_project():
    policy = hooks.load_policy()
    d = hooks.pre_tool_use({"tool_name": "Bash", "tool_input": {"command": "evisay project delete BAD --confirm BAD"},
                            **SUB}, policy, lambda: None)
    assert not d.allow


def test_cli_deletes_after_a_backup(svc, run_cli):
    svc.create_project("BAD", "Bad", {})
    out = run_cli("project", "delete", "BAD", "--confirm", "BAD")
    assert out["deleted"] == "BAD" and "backups" in out["backup"]
    with pytest.raises(NotFound):
        svc.get_project("BAD")
