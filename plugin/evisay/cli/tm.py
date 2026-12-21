from evisay.cli import arg, command
from evisay.cli._common import PROJECT_ARG, backend, project_key

_KINDS = ["test", "set", "plan", "execution"]


@command("tm", "link", help="Record which test-management tool key an Evisay test, set, plan or execution was published as "
                            "(republishing updates the link; --version records a published test version)",
         args=[PROJECT_ARG, arg("--tool", required=True, help="xray-cloud, testrail, allure-testops, or the project's own test_management.tool"),
               arg("--kind", required=True, choices=_KINDS), arg("--evisay", required=True, help="the Evisay key"),
               arg("--tool-key", required=True, help="the key in the tool"),
               arg("--version", type=int, help="the test version published (tests only)")])
def link(args):
    return {"link": backend().tm_link(project_key(args), args.tool, args.kind, args.evisay, args.tool_key, args.version)}


@command("tm", "unlink", help="Remove a wrong test-management link and its published versions (main session only)",
         args=[PROJECT_ARG, arg("--tool", required=True, help="xray-cloud, testrail, allure-testops, or the project's own test_management.tool"),
               arg("--kind", required=True, choices=_KINDS), arg("--evisay", required=True, help="the Evisay key")])
def unlink(args):
    return {"unlinked": backend().tm_unlink(project_key(args), args.tool, args.kind, args.evisay)}


_FORMATS = {  # format -> (integration tool name of the links, default limit in MB, writer name)
    "xray-json": ("xray-cloud", 25, "write_xray_json"),  # the plugin's import tool takes up to 25 MB
    "testrail": ("testrail", 25, "write_testrail"),
    "allure": ("allure-testops", 25, "write_allure"),
    # a tool outside the catalog: the tool is the project's test_management.tool, its statuses are required
    "generic": (None, 25, "write_generic"),
}


@command("tm", "results", help="Write one execution as the results file of a test-management tool, with evidence "
                               "per policy; the MCP server uploads the file by path (evidence over the limit is "
                               "left out and named in the item's comment)",
         args=[arg("--execution", required=True, help="the Evisay execution key"),
               arg("--format", required=True, choices=list(_FORMATS)),
               arg("--out", required=True, help="the file to write (a directory for allure)"),
               arg("--limit-mb", type=float, help="size limit in MB (default 25)"),
               arg("--no-evidence", action="store_true",
                   help="statuses only: no evidence and no size notes (the server cannot upload files by path)")])
def results_cmd(args):
    from pathlib import Path

    from evisay.errors import Invalid
    from evisay.tm import results
    from evisay.tm import settings as tm_settings

    tool, default_mb, writer = _FORMATS[args.format]
    svc = backend()
    setting = tm_settings.resolve(svc.get_project(svc.get_execution(args.execution).project_key).settings)
    policy, statuses = results.EVIDENCE_DEFAULT, None
    if tool is None:  # generic: whatever tool this project publishes to
        tool = (setting or {}).get("tool")
        if not tool:
            raise Invalid("format generic writes results for the project's test-management tool: set "
                          "test_management.tool first (evisay project set KEY test_management.tool <name>)")
    if setting:
        if setting.get("tool") not in (None, tool):
            raise Invalid(f"format {args.format} writes {tool} results, but the project's test_management.tool is "
                          f"{setting['tool']}")
        policy, statuses = setting["evidence"], setting.get("statuses") or None
    if args.no_evidence:
        policy = {"passed": "none", "failed": "none", "video": "never"}
    items = results.collect(svc, args.execution, policy, tool=tool)
    limit = int((args.limit_mb if args.limit_mb is not None else default_mb) * 1024 * 1024)
    if writer == "write_generic":
        return results.write_generic(items, Path(args.out), limit, statuses or {}, tool=tool)
    return getattr(results, writer)(items, Path(args.out), limit, statuses=statuses)


@command("tm", "links", help="List the test-management links: Evisay key to tool key, with published versions",
         args=[PROJECT_ARG, arg("--tool"), arg("--kind", choices=_KINDS), arg("--evisay", help="the Evisay key")])
def links(args):
    return {"links": backend().tm_links(project_key(args), args.tool, args.kind, args.evisay)}


def _status(op):
    if op is None:
        return {"open": False}
    import time

    return {"open": True, "scope": op["scope"], "expires_at": op["expires_at"],
            "minutes_left": max(0, int((op["expires_at"] - time.time()) // 60))}


@command("tm", "approve", help="Open the publish operation: writes to a test-management MCP server are allowed for "
                               "30 minutes (or until `evisay tm done`). Main session only, after the user said yes",
         args=[arg("--scope", required=True, help="what the user approved publishing"),
               arg("--minutes", type=int, default=30, help="how long it stays open (default 30)")])
def approve(args):
    from evisay.tm import operation

    operation.open(args.scope, args.minutes)
    return _status(operation.current())


@command("tm", "done", help="Close the publish operation")
def done(args):
    from evisay.tm import operation

    return {"open": False, "was_open": operation.close()}


@command("tm", "status", help="Is a publish operation open, for what, and for how long")
def status(args):
    from evisay.tm import operation

    return _status(operation.current())


@command("tm", "reach", help="Can Evisay read the project's test-management tool itself? direct: it starts the MCP "
                             "server and reads it in code; carried: an agent makes the read calls and hands the "
                             "answers over. No token is asked for either way",
         args=[PROJECT_ARG, arg("--tools", action="store_true", help="also list the server's tools and their inputs")])
def reach_(args):
    from evisay.tm import reach

    return reach.reach(backend().get_project(project_key(args)).settings, with_tools=args.tools)


@command("tm", "export-check", help="For each test: whether and how to export it to the test-management tool by the "
                                     "project's export settings (create, update, leave as it is, or skip), with the "
                                     "status to set and the version to publish",
         args=[arg("keys", nargs="+", help="Evisay test keys"), PROJECT_ARG])
def export_check(args):
    from evisay.errors import Invalid
    from evisay.tm import export
    from evisay.tm import settings as tm_settings

    svc, key = backend(), project_key(args)
    project = svc.get_project(key)
    sync =tm_settings.sync_config(project.settings)
    tool = (project.settings.get("test_management") or {}).get("tool")
    tests = []
    for test_key in args.keys:
        test = svc.get_test(test_key)
        if test.project_key != key:
            raise Invalid(f"{test_key} belongs to project {test.project_key}, not {key}")
        approved = [v.version for v in svc.test_history(test_key) if v.status == "approved"]
        data = {**test.to_dict(), "approved_version": max(approved) if approved else None}
        published = bool(tool) and bool(svc.tm_links(key, tool=tool, kind="test", evisay_key=test_key))
        state = export.state_of(data)
        out = export.decide(state, bool(data.get("automated")), published, sync)
        if (state == "draft" and out["export"]) or data["approved_version"] is None:
            version = test.version  # a draft, or no approved version to publish: the latest one
        else:
            version = data["approved_version"]
        tests.append({"key": test_key, "version": version, **out})
    return {"tests": tests}


@command("tm", "sync-show", help="The project's sync configuration: direction, source of truth, on or off, status "
                                 "and folder mappings, and whether it was set up yet",
         args=[PROJECT_ARG])
def sync_show(args):
    from evisay.tm import settings as tm_settings

    return {"sync": tm_settings.sync_config(backend().get_project(project_key(args)).settings)}


@command("tm", "sync-set", help="Change one sync setting (user decision; main session only), e.g. direction from_tool, "
                                "source_of_truth ask, enabled true, statuses.Deprecated obsolete, folders./Shop ACME-A1, "
                                "export.draft null, export.obsolete Deprecated, automated.export true",
         args=[arg("path"), arg("value"), PROJECT_ARG])
def sync_set(args):
    import copy

    from evisay.tm import settings as tm_settings

    svc, key = backend(), project_key(args)
    project = svc.get_project(key)
    path = f"test_management.sync.{args.path}"
    value = tm_settings.coerce_value(path, args.value)
    tm_settings.check_setting(path, value, project.settings)
    settings = tm_settings.set_sync_value(copy.deepcopy(project.settings), path, value)
    updated = svc.update_project_settings(key, project.settings_version, settings)
    return {"sync": tm_settings.sync_config(updated.settings)}


@command("tm", "import", help="Import tests from the test-management tool, in two steps. --plan reads the tool and "
                              "writes a plan file (nothing is created); --apply FILE creates what an approved plan "
                              "says (user decision; main session only). Without direct access, --from-answers DIR "
                              "reads answers an agent saved there, and names the calls still to make",
         args=[PROJECT_ARG, arg("--plan", action="store_true"), arg("--apply", metavar="FILE"),
               arg("--out", help="where --plan writes the plan file"),
               arg("--folder", action="append", default=[], help="a folder to import, with its subfolders (repeatable)"),
               arg("--all", action="store_true", help="the whole tool project"),
               arg("--from-answers", metavar="DIR", help="the carried way: saved answers of the server's read tools")])
def import_(args):
    import json
    from pathlib import Path

    from evisay.cli._common import read_text
    from evisay.errors import Invalid
    from evisay.tm import importer, reach, readers
    from evisay.tm import settings as tm_settings

    svc = backend()
    if bool(args.plan) == bool(args.apply):
        raise Invalid("say --plan (with --out FILE) or --apply FILE, not both")
    if args.apply:
        return importer.apply_plan(svc, json.loads(read_text(args.apply)))
    if not args.out or (bool(args.folder) == bool(args.all)):
        raise Invalid("--plan needs --out FILE and either --folder PATH (repeatable) or --all")
    key = project_key(args)
    settings = svc.get_project(key).settings or {}
    tm = settings.get("test_management") or {}
    if tm.get("tool") and not tm.get("project"):
        raise Invalid("set test_management.project first: the tool's project id or key (Settings → Test management, "
                      "or evisay project set KEY test_management.project <id> --base-version N)")
    reader = readers.reader_for(tm.get("server") or "")
    if reader is None:
        raise Invalid(f"no reader for {tm.get('server') or 'this project'} yet: its tests cannot be imported until "
                      "its read tools are confirmed (evisay tm reach)")
    if hasattr(reader, "site_url"):
        reader.site_url = (settings.get("tracker") or {}).get("base_url")
    scope = readers.Scope(None if args.all else tuple(args.folder))
    rule = tm_settings.sync_config(settings)["automated"]  # how this project's tool marks automated tests
    if args.from_answers:
        folder = Path(args.from_answers).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        allowed = [*reach.read_tools(tm["server"]), *reach.READER_ONLY_TOOLS.get(tm["server"], {})]
        try:
            tests = readers.read_all(reader, readers.AnswerFiles(folder, allowed), str(tm.get("project")), scope,
                                     automated=rule)
        except readers.NeedAnswers as need:
            return {"way": "carried", "answers_dir": str(folder), "need": need.calls,
                    "next": "make each call through the server's MCP tools, save its answer unchanged to its file "
                            "in answers_dir, then run this command again"}
        way = "carried"
    else:
        with reach.open_reader_client(settings) as client:
            tests = readers.read_all(reader, client, str(tm.get("project")), scope, automated=rule)
        way = "direct"
    plan = importer.build_plan(svc, key, scope, tests, way)
    out = Path(args.out).expanduser()
    out.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"plan_file": str(out), "way": way, "counts": plan["counts"],
            "unmapped_statuses": plan["unmapped_statuses"], "undecided_folders": plan["undecided_folders"],
            "possible_matches": sum(1 for i in plan["items"] if i["candidates"])}

