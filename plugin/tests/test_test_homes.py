"""The test suite's own hygiene: a local database a test starts under its EVISAY_HOME is stopped when the test ends.

Evisay keeps its local database running between commands on purpose; in tests that left one Postgres per such test
running after the suite, until the machine ran out of shared memory and later runs failed in initdb."""
from pgserver.utils import PostmasterInfo

from evisay import paths, procs
from evisay.storage.db import Database

from conftest import stop_home_database


def test_a_local_database_started_by_a_test_is_stopped_at_its_end(qa_home):
    Database.open({})
    info = PostmasterInfo.read_from_pgdata(paths.pg_dir())
    assert info is not None and procs.alive(info.pid)
    stop_home_database(qa_home)
    assert not procs.alive(info.pid)


def test_stopping_a_home_without_a_database_does_nothing(qa_home):
    stop_home_database(qa_home)  # no data/pg here: nothing to stop, no error
