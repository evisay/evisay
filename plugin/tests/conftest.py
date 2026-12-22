import pytest


@pytest.fixture(autouse=True)
def no_tracker_mcp(monkeypatch):
    """Tests never see this machine's Claude Code configuration (its MCP servers and plugins)."""
    from evisay import plugin_config

    monkeypatch.setattr(plugin_config, "_mcp_servers", lambda: [])


@pytest.fixture(autouse=True)
def no_ambient_github_token(monkeypatch):
    """A developer's GitHub token never makes a test reach the network; a test that needs one sets it."""
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)


@pytest.fixture(autouse=True)
def never_the_real_user_path(monkeypatch):
    """Windows: tests may read the user's Path in the registry, never change it."""
    from evisay import launcher

    def refuse(*a, **k):
        raise AssertionError("a test tried to change the real user Path")

    monkeypatch.setattr(launcher, "_write_user_path", refuse)
    monkeypatch.setattr(launcher, "_broadcast_env_change", lambda: None)


def stop_home_database(home) -> None:
    """Stop the local database a test started under its EVISAY_HOME (Evisay keeps it running between commands on
    purpose; a test must not leave it running, or the machine runs out of shared memory over many runs)."""
    import os

    if not (home / "data" / "pg").exists():
        return
    from evisay.ci import stop_local_database

    before = os.environ.get("EVISAY_HOME")
    os.environ["EVISAY_HOME"] = str(home)
    try:
        stop_local_database(wait_s=15)
    finally:
        if before is None:
            os.environ.pop("EVISAY_HOME", None)
        else:
            os.environ["EVISAY_HOME"] = before


@pytest.fixture(autouse=True)
def qa_home(tmp_path, monkeypatch):
    """Every test runs against its own EVISAY_HOME; a local database started there is stopped when the test ends."""
    home = tmp_path / "qa-home"
    monkeypatch.setenv("EVISAY_HOME", str(home))
    monkeypatch.setenv("EVISAY_LAUNCHER_DIR", str(tmp_path / "launcher-bin"))  # never the real ~/.local/bin
    for k in list(__import__("os").environ):
        if k.startswith("EVISAY_SECRET_"):
            monkeypatch.delenv(k)
    yield home
    stop_home_database(home)


@pytest.fixture
def sub_is_evisays_agent(qa_home):
    """The gate tests' SUB payload ({"agent_id": "a1", "agent_type": "general-purpose"}) stands for one of Evisay's own
    agents: a run binding whose agent name is unknown (no item, no project), so it gets every subagent rule. Unbound,
    the same payload is the user's own agent (the outsider), which Evisay's gates leave alone."""
    from evisay import agent_bindings

    agent_bindings.write("a1", {"agent_run_id": "r-sub", "agent": "unknown-agent", "item": None, "mode": None,
                                "project": None})


@pytest.fixture(scope="session")
def pg_data(tmp_path_factory):
    """The data directory of the session's Postgres."""
    return tmp_path_factory.mktemp("pg") / "data"


@pytest.fixture(scope="session")
def pg_uri(pg_data):
    """One real Postgres per test session (pgserver), torn down at the end."""
    import pgserver

    srv = pgserver.get_server(pg_data, cleanup_mode="stop")
    yield srv.get_uri()
    srv.cleanup()


@pytest.fixture(scope="session")
def pg_uri_b(tmp_path_factory):
    """A second, independent Postgres (its own data dir): the 'remote' of the acceptance tests."""
    import pgserver

    srv = pgserver.get_server(tmp_path_factory.mktemp("pg_b") / "data", cleanup_mode="stop")
    yield srv.get_uri()
    srv.cleanup()


@pytest.fixture
def db_b(pg_uri_b):
    """Server B's database, emptied before and after the test (server A's `db` fixture never touches it)."""
    from evisay.storage.db import Database

    def wipe():
        with Database.open({"database_url": pg_uri_b}).connect() as conn:
            tables = [r["tablename"] for r in conn.execute(
                "select tablename from pg_tables where schemaname='public' "
                "and tablename not in ('schema_migrations', 'assay_meta')")]
            if tables:
                conn.execute("truncate " + ", ".join(tables) + " cascade")

    wipe()
    database = Database.open({"database_url": pg_uri_b})
    yield database
    wipe()


@pytest.fixture
def db(pg_uri):
    from evisay.storage.db import Database

    database = Database.open({"database_url": pg_uri})
    with database.connect() as conn:
        tables = [r["tablename"] for r in conn.execute(
            "select tablename from pg_tables where schemaname='public' and tablename <> 'schema_migrations'")]
        if tables:
            conn.execute("truncate " + ", ".join(tables) + " cascade")
    return database


@pytest.fixture
def svc(db):
    from evisay.service import Service

    return Service.for_local_user(db, "tester")


@pytest.fixture
def project(svc):
    return svc.create_project("ACME", "Acme Notes", {})


@pytest.fixture
def run_cli(db, capsys):
    """Run `evisay ...` in-process against the test database; returns the parsed JSON."""
    import json

    from evisay import cli, config

    config.set_value("database_url", db.uri)
    config.set_value("user.name", "tester")

    def _run(*argv, ok=True):
        code = cli.main([str(a) for a in argv])
        out = json.loads(capsys.readouterr().out)
        assert (code == 0) == ok, out
        return out

    return _run


def pass_steps(svc, run_id):
    """Record every step of the run's pinned version as passed (a pass or runnable verdict needs that)."""
    run = svc.get_run(run_id)
    for n in range(1, len(svc.get_test(run.test_key, run.test_version).steps) + 1):
        if run.method == "manual":  # manual runs are exempt from the proof rails
            svc.record_step(run_id, n, "passed", "as expected")
        else:
            pass_step(svc, run_id, n, "as expected")


PNG_1X1 = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
           b"\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xa0\xa0\x00\x00\x00\x00IEND\xaeB`\x82")


def start_video(svc, run_id):
    """Say the run's video is started (an agent run's steps are refused until the video state is set)."""
    if svc.get_run(run_id).video is None:
        svc.set_run_video(run_id, "started")


def attach_proof(svc, run_id, n):
    """Attach a 1x1 PNG screenshot to step n (sets the video state if unset)."""
    import tempfile
    from pathlib import Path

    start_video(svc, run_id)
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / f"step-{n}.png"
        f.write_bytes(PNG_1X1)
        svc.add_evidence(run_id, f, f"step {n}", n, "screenshot")


def pass_step(svc, run_id, n, actual="saw it"):
    """Attach a screenshot to step n, then record it passed, as an executor must."""
    attach_proof(svc, run_id, n)
    return svc.record_step(run_id, n, "passed", actual)


@pytest.fixture
def fake_tracker_hash_keys_format():
    """A KeyFormat for '#<n>' references, normalised to 'o/r#<n>' (no registration)."""
    import re

    from evisay.trackers.keys import KeyMatch

    class HashKeys:
        _find = re.compile(r"(?<![\w/])#(\d+)\b")

        def find(self, text, ctx=None):
            return [KeyMatch(m.start(), m.group(), f"o/r#{m.group(1)}") for m in self._find.finditer(text)]

        def at_start(self, text):
            m = re.match(r"#(\d+)\b", text.strip())
            return f"o/r#{m.group(1)}" if m else None

        def parse(self, raw, ctx=None):
            m = re.fullmatch(r"(?:o/r)?#(\d+)", raw.strip())
            return f"o/r#{m.group(1)}" if m else None

        def display(self, key):
            return "#" + key.rpartition("#")[2]

        def url(self, base_url, key):
            return base_url.rstrip("/") + "/o/r/issues/" + key.rpartition("#")[2]

        def from_url(self, url, ctx=None):
            return None

        def branch_pattern(self, key):
            return re.compile(rf"^{re.escape(key.rpartition('#')[2])}-")

        def commit_needle(self, key):  # the pattern matches the bare number, so the needle is the number
            return key.rpartition("#")[2]

        def commit_pattern(self, key, repo_host=None, repo=None):
            return re.compile(rf"(?<![A-Za-z0-9]){re.escape(key.rpartition('#')[2])}(?![A-Za-z0-9])")

        def cli_key(self, command, ctx=None):
            found = self.find(command)
            return found[0].key if found else None

    return HashKeys()


@pytest.fixture
def fake_tracker_hash_keys(qa_home, fake_tracker_hash_keys_format):
    """Registers tracker type 'faketr' with '#<n>' keys and makes it the active tracker of project ACME."""
    from evisay import config, trackers
    from evisay.trackers import active

    trackers.register(trackers.TrackerType(
        name="faketr", label="Fake", default_token_alias="faketr", default_base_url=None, needs_email=False,
        mcp_hints=(), keys=fake_tracker_hash_keys_format, make_connector=lambda settings, token: None, api=False))
    try:
        config.set_value("active_project", "ACME")
        active.remember("ACME", "faketr")
        yield fake_tracker_hash_keys_format
    finally:
        trackers.unregister("faketr")
