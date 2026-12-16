"""`gate approve` and `gate clear` of a subject ref act on the story session, not on a pull request session."""


def _sessions(svc):
    story = svc.open_session("ACME", "acme/web#5", "A", "analysis")
    pr = svc.open_session("ACME", "acme/web#5", "pr", "pr", subject_kind="pr")
    return story, pr


def test_cli_approve_and_clear_target_the_story_session(svc, project, run_cli):
    story, pr = _sessions(svc)
    run_cli("gate", "approve", "acme/web#5", "tracker_write", "--project", "ACME")
    assert "tracker_write" in svc.gate_status(story.key)
    assert "tracker_write" not in svc.gate_status(pr.key)
    assert run_cli("gate", "clear", "acme/web#5", "tracker_write", "--project", "ACME")["cleared"] is True
    assert "tracker_write" not in svc.gate_status(story.key)


def test_service_kind_selects_the_session_and_none_keeps_the_old_pick(svc, project):
    story, pr = _sessions(svc)
    svc.approve_gate("acme/web#5", "analysis", project="ACME", kind="pr")
    assert "analysis" in svc.gate_status(pr.key) and "analysis" not in svc.gate_status(story.key)
    assert svc.clear_gate("acme/web#5", "analysis", project="ACME", kind="story") is False
    assert svc.clear_gate("acme/web#5", "analysis", project="ACME", kind="pr") is True


def test_jira_keys_behave_as_before(svc, project, run_cli):
    s = svc.open_session("ACME", "ACME-12", "A", "analysis")
    run_cli("gate", "approve", "ACME-12", "tracker_write", "--project", "ACME")
    assert "tracker_write" in svc.gate_status(s.key)
    assert run_cli("gate", "clear", "ACME-12", "tracker_write", "--project", "ACME")["cleared"] is True
    run_cli("gate", "approve", s.key, "tracker_write")  # a session key ignores the kind
    assert "tracker_write" in svc.gate_status(s.key)
