"""Machines: where this user's drivers and browsers run (local config only). The checks live in evisay/machines.py,
shared with the Settings page; only `local` drives anything for screen and runner machines yet."""
from evisay import machines
from evisay.cli import arg, command
from evisay.cli._common import PROJECT_ARG, project_key

KINDS = machines.KINDS


@command("machine", "list", help="Your machines (local config): `local` and those you added")
def list_(args):
    return {"machines": machines.listing()}


@command("machine", "add", help="Add a machine: a Playwright server or browser in a VM (playwright-server, cdp), a "
         "Docker image, a remote screen (screen) or a runner",
         args=[arg("name"), arg("--kind", required=True), arg("--endpoint"), arg("--image"), arg("--network"),
               arg("--port", type=int, help="docker: the host port of its Playwright server (default 3000)"),
               arg("--host"), arg("--via", choices=["rdp", "vnc"])])
def add(args):
    return {"machine": machines.add(args.name, args.kind, **{k: getattr(args, k) for k in machines.FIELDS})}


@command("machine", "remove", help="Remove one of your machines (refused while an app uses it)", args=[arg("name")])
def remove(args):
    return machines.remove(args.name)


@command("machine", "use", help="Run an app of an environment on one of your machines (local resets)",
         args=[arg("name"), arg("--env", required=True), arg("--app", required=True), PROJECT_ARG])
def use(args):
    return machines.use(project_key(args), args.env, args.app, args.name)


_docker_machine = machines.docker_machine


@command("machine", "start", help="Start a docker machine's Playwright server (browser open also starts it)",
         args=[arg("name")])
def start(args):
    from evisay import browser_sessions
    return {"machine": args.name, "endpoint": browser_sessions.ensure_container(args.name, _docker_machine(args.name))}


@command("machine", "stop", help="Stop a docker machine's container", args=[arg("name")])
def stop(args):
    from evisay import browser_sessions
    _docker_machine(args.name)
    browser_sessions.stop_container(args.name)
    return {"machine": args.name, "stopped": True}
