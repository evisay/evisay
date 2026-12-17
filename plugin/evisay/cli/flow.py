import re
import shlex
import shutil
import uuid

from evisay import agent_bindings, config, dispatch, route as routing
from evisay.cli import arg, command
from evisay.cli._common import PROJECT_ARG, backend, project_key
from evisay.errors import Invalid, NotFound


@command("route", "", help="Detect intent and story key from a user message", args=[arg("message")])
def route(args):
    return routing.route(args.message)


def _params(values):
    out = {}
    for v in values:
        if "=" not in v:
            raise Invalid(f"--param expects k=v, got '{v}'")
        k, val = v.split("=", 1)
        out[k] = val
    return out


def _browser_driver(svc, project):
    """The default app's driver as `evisay setup check` resolves it: personal config, then the app's, then the
    project's browser_driver."""
    from evisay import apps

    settings = svc.get_project(project).settings or {}
    return apps.effective_driver(config.load(), settings, apps.default_app(settings))


_PR_URL = re.compile(r"^https?://github\.com/([^/\s]+)/([^/\s]+)/pull/(\d+)(?:[/?#].*)?$")


def pr_subject(change: str, repo: str | None) -> str:
    """The pull request's subject as sessions know it: <owner>/<name>#<n>; a branch stays as given."""
    change = change.strip()
    m = _PR_URL.match(change)
    if m:
        return f"{m[1]}/{m[2]}#{m[3]}"
    if repo and change.isdigit():
        return f"{repo}#{change}"
    return change


def _dispatch_session(svc, args, project, params):
    """The session key a dispatched run belongs to (None for a survey with nothing to hang a session on)."""
    if args.mode == "pr":  # a pull-request check is about the pull request only: no story session needed
        if not params.get("change"):
            raise Invalid("a pr check needs --param change=<pull request URL, number or branch>")
        return svc.open_session(project, pr_subject(params["change"], params.get("repo")), flow="pr", mode="pr", subject_kind="pr").key
    if args.agent == "test-reviewer" and args.mode == "pairs":  # about the project's marks, not a story: no session
        return None
    from evisay.cli.session import _lookup

    ref = args.key
    if args.agent == "explorer" and args.mode == "survey":
        try:  # an exploration's own session, which for a story's exploration is the story's
            ref = svc.get_exploration(params.get("exploration_id") or args.key).session or args.key
        except (Invalid, NotFound):
            pass
    try:
        session = _lookup(args, ref, lambda r: svc.get_session(r, project))
        if session.lifecycle != "open":
            if session.subject_kind == "story" and session.lifecycle == "closed":
                # A story keeps one session for its life: session init reopens it; --new would make a second.
                how = f"reopen it with: evisay session init {shlex.quote(session.subject_ref)} --flow <flow> --mode <mode>"
            else:
                how = f"start a new one with: evisay session init {shlex.quote(args.key)} --new --flow <flow> --mode <mode>"
            raise Invalid(f"{args.key}'s newest session {session.key} is {session.lifecycle}; {how}")
        return session.key
    except NotFound:
        if not (args.agent == "explorer" and args.mode == "survey"):
            raise
        if not params.get("exploration_id"):
            return None
        return svc.open_session(project, params["exploration_id"], flow="exploration", mode="survey",
                                subject_kind="exploration").key


@command("dispatch", "start", help="Record a new agent run and build the subagent prompt for it",
         args=[arg("agent"), arg("key"), PROJECT_ARG, arg("--mode"), arg("--param", action="append", default=[])])
def start(args):
    svc = backend()
    params = _params(args.param)
    project = project_key(args)
    settings = dict(project_agents=(svc.get_project(project).settings or {}).get("agents"),
                    personal_agents=config.load().get("agents"))
    # Validate everything before a record exists: a refused dispatch leaves no run behind.
    dispatch.build(args.agent, args.key, project, args.mode, params, agent_run_id="-", **settings)
    session_key = _dispatch_session(svc, args, project, params)
    run_id = str(uuid.uuid4())
    browser = None
    if args.agent in ("explorer", "test-executor"):
        browser = "mcp" if _browser_driver(svc, project) == "mcp" else f"cli:evisay-{run_id[:8]}"
    run = svc.start_agent_run(project, args.agent, args.key, args.mode, session_key, browser, run_id=run_id)
    session_name = browser.split(":", 1)[1] if browser and browser.startswith("cli:") else None
    return dispatch.build(args.agent, args.key, project, args.mode, params, agent_run_id=str(run.id),
                          browser_session=session_name, **settings)


@command("dispatch", "bind", help="Show the agent run bound to this subagent (its first command)",
         args=[arg("agent_run_id")])
def bind(args):
    run = backend().get_agent_run(args.agent_run_id)
    if not run.claude_agent_id:
        raise Invalid(f"agent run {run.id} is not bound yet: run this as the subagent's first command, "
                      "from inside the subagent")
    return {"agent_run": run.to_dict()}


@command("dispatch", "done", help="Mark an agent run done after the subagent returned (id, or legacy: agent key)",
         args=[arg("agent"), arg("key", nargs="?"), PROJECT_ARG])
def done(args):
    svc = backend()
    run_id = args.agent
    if args.key:  # legacy form: dispatch done <agent> <key>
        project = getattr(args, "project", None) or config.load().get("active_project")
        matches = svc.find_running(args.agent, args.key, project)
        if not matches:
            raise NotFound(f"no running {args.agent} for {args.key}; list runs with: evisay dispatch status")
        if len(matches) > 1:
            raise Invalid(f"{len(matches)} {args.agent} runs are running for {args.key}: "
                          + ", ".join(str(m.id) for m in matches) + "; finish one with: evisay dispatch done <id>")
        run_id = matches[0].id
    return _finish(svc, run_id, "done")


def _finish(svc, run_id, status):
    """Finish a run and drop its bindings and legacy marker. A run that is already finished still has its
    bindings and marker removed, and is reported as already finished rather than refused."""
    try:
        run = svc.finish_agent_run(run_id, status)
        already = None
    except Invalid:
        run = svc.get_agent_run(run_id)
        if run.status == "running":
            raise
        already = run.status
    agent_bindings.remove_for_run(str(run.id))
    dispatch.clear_marker_for_run(str(run.id))
    out = {"agent_run": run.to_dict()}
    if already:
        out["note"] = f"agent run {run.id} was already {already}; its agent bindings were removed"
    return out


@command("dispatch", "status", help="List the running agents of the project, with stale ones flagged",
         args=[PROJECT_ARG])
def status(args):
    return {"agent_runs": [r.to_dict() for r in backend().list_agent_runs(project_key(args))]}


@command("dispatch", "list", help="List the project's agent runs", args=[PROJECT_ARG, arg("--status", default="running")])
def list_runs(args):
    st = None if args.status == "all" else args.status
    return {"agent_runs": [r.to_dict() for r in backend().list_agent_runs(project_key(args), st)]}


@command("dispatch", "abort", help="Abort an agent run by id (with no id: only list the stale runs)",
         args=[arg("agent_run_id", nargs="?"), PROJECT_ARG])
def abort(args):
    svc = backend()
    if not args.agent_run_id:
        stale = [r.to_dict() for r in svc.list_agent_runs(project_key(args)) if r.stale]
        return {"aborted": [], "stale": stale, "hint": "abort one with: evisay dispatch abort <agent_run_id>"}
    return _finish(svc, args.agent_run_id, "aborted")


@command("setup", "finish", help="Mark the install as complete and apply the plugin's install settings")
def finish(args):
    import os

    from evisay import plugin_config

    plugin_config.write_stamp()
    plugin_config.clear_failure()
    opts = plugin_config.current_options(os.environ)
    result = None
    # Answers already applied (or already decided with `setup reuse`) are not asked about again after an upgrade.
    if opts and plugin_config.options_changed(opts):
        result = plugin_config.apply(opts, backend)
        plugin_config.remember_options(opts)
    return {"plugin_config": result}


@command("setup", "reuse", help="Decide install answers that differ from your saved settings: keep or replace them",
         args=[arg("--keep", action="store_true", help="Keep the saved settings and drop the install answers"),
               arg("--replace", action="store_true",
                   help="Apply the install answers (a copy of the saved settings goes to ~/.evisay/backups first)")])
def reuse(args):
    import os

    from evisay import plugin_config
    from evisay.errors import Invalid

    if args.keep == args.replace:
        raise Invalid("choose exactly one of --keep or --replace")
    return plugin_config.reuse("keep" if args.keep else "replace", os.environ, backend)


@command("setup", "check", help="Report what is set up and what is missing")
def check(args):
    from evisay import setup_status

    return setup_status.check(backend)
