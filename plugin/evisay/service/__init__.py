"""The domain service: the only code that enforces Evisay's rules."""
from __future__ import annotations

from evisay.models import User
from evisay.service.agent_runs import AgentRunsMixin
from evisay.service.anomalies import AnomaliesMixin
from evisay.service.areas import AreasMixin
from evisay.service.artifacts import ArtifactsMixin
from evisay.service.bugs import BugsMixin
from evisay.service.coverage import CoverageMixin
from evisay.service.credentials import CredentialsMixin
from evisay.service.executions import ExecutionsMixin
from evisay.service.exploration import ExplorationMixin
from evisay.service.flags import FlagsMixin
from evisay.service.frontier import FrontierMixin
from evisay.service.kbcheck import KbCheckMixin
from evisay.service.knowledge import KnowledgeMixin
from evisay.service.pairmarks import PairMarksMixin
from evisay.service.projects import ProjectsMixin
from evisay.service.questions import QuestionsMixin
from evisay.service.refs import RefsMixin
from evisay.service.reset import ResetMixin
from evisay.service.review import ReviewMixin
from evisay.service.runs import RunsMixin
from evisay.service.sets import SetsPlansMixin
from evisay.service.sessions import SessionsMixin
from evisay.service.sources import SourcesMixin
from evisay.service.test_reviews import TestReviewsMixin
from evisay.service.tests import TestsMixin
from evisay.service.tm_links import TmLinksMixin
from evisay.service.trials import TrialsMixin
from evisay.storage.db import Database


class Service(ProjectsMixin, SourcesMixin, KnowledgeMixin, QuestionsMixin, TestsMixin, RunsMixin, SessionsMixin,
              AreasMixin, AgentRunsMixin, ExplorationMixin, FrontierMixin, ReviewMixin, CoverageMixin,
              SetsPlansMixin, ExecutionsMixin, ResetMixin, BugsMixin, TrialsMixin, RefsMixin,
              CredentialsMixin, ArtifactsMixin, KbCheckMixin, FlagsMixin, PairMarksMixin,
              TmLinksMixin, TestReviewsMixin, AnomaliesMixin):
    @classmethod
    def for_local_user(cls, db: Database, name: str, email: str | None = None) -> "Service":
        with db.connect() as conn:
            row = conn.execute("select * from users where is_local and name = %s", (name,)).fetchone()
            if not row:
                row = conn.execute("""insert into users (name, email, is_local) values (%s, %s, true)
                                      on conflict (name) where is_local do update set email = coalesce(excluded.email, users.email)
                                      returning *""", (name, email)).fetchone()
        return cls(db, User(row["id"], row["name"], row["email"]))
