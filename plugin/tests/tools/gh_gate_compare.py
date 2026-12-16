"""The gate's decisions on `gh` command lines, before (origin/main) and after (this checkout). A tool run by hand, not a
test: pytest does not collect it.

For every line of the corpus (plugin/tests/fixtures/gh_commands.txt) it asks each checkout's own hook and shipped
policy for the decision, in a Jira project and in a GitHub-tracker project (default repository o/r), for the main
session, a general subagent and the tech-analyst. Each checkout runs in its own Python process (PYTHONPATH set to its
plugin folder) with its own empty EVISAY_HOME and a stand-in backend that approves every gate and records the keys
it was asked about: a gated write shows as `gate <keys>`.

    git worktree add --detach <scratch>/main-copy origin/main
    .venv-dev/bin/python plugin/tests/tools/gh_gate_compare.py --main <scratch>/main-copy/plugin
    git worktree remove <scratch>/main-copy

It prints, per column, the decisions counted on each side and every line decided differently; then, for the GitHub
project, the corpus sections checked against what they must get: `read` lines that are refused (known over-matches),
`write` lines the main session does not gate on exactly their listed keys, `write`/`refuse` lines a subagent may run
and `refuse` lines that pass. Exit status 1 when a Jira column differs or a write or refuse line is misread.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve()
PLUGIN = HERE.parents[2]
CORPUS = PLUGIN / "tests" / "fixtures" / "gh_commands.txt"
TRACKERS = ("jira", "github")
WHO = ("main", "subagent", "tech-analyst")
NEED_KEY = "could not read which issue this command writes to"


SEP = "  ==> "


def read_corpus(path: Path) -> list[tuple[str, str, str]]:
    """(section kind, command, expected keys) of each corpus line; `{NL}` is a newline inside the command; a `write`
    line ends with `  ==> <keys>` (comma-separated, in the order the parser reads them)."""
    kind, out = "read", []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# section:"):
            kind = line[len("# section:"):].split()[0]
        elif line.strip() and not line.startswith("#"):
            command, _, keys = line.partition(SEP)
            if kind == "write" and not keys:
                raise SystemExit(f"write line without expected keys: {line!r}")
            out.append((kind, command.replace("{NL}", "\n"), keys.strip()))
    return out


def classify(decision, asked: list[str]) -> str:
    if decision.allow:
        return "gate " + ",".join(asked) if asked else "allow"
    msg = decision.message or ""
    if NEED_KEY in msg:
        return "refuse: need key"
    if "through bug triage" in msg:
        return "refuse: create"
    if "Writing to GitHub issues is reserved for the main session" in msg:
        return "refuse: subagent gh rule"
    if "reserved for the main session (pattern" in msg:
        return "refuse: deny_bash pattern"
    return "refuse: " + msg.split(": ", 1)[-1][:70]


def decide_all(corpus: Path) -> dict:
    """Child mode: the decisions of the checkout on PYTHONPATH."""
    import evisay
    from evisay import agent_bindings, config, hooks
    from evisay.trackers import active

    policy = hooks.load_policy()

    class StandIn:
        """Approves every gate and records the keys it was asked about; anything else fails (and is not used)."""

        def __init__(self):
            self.asked = []

        def gate_status(self, key, project=None, kind="story"):
            self.asked.append(key)
            return ["tracker_write"]

        def __getattr__(self, name):
            raise RuntimeError(f"stand-in backend has no {name}")

    agent_bindings.write("t1", {"agent_run_id": "r-t1".ljust(36, "0"), "agent": "tech-analyst", "item": "ACME-12",
                                "mode": None, "project": "ACME"})
    payloads = {"main": {}, "subagent": {"agent_id": "a1", "agent_type": "general-purpose"},
                "tech-analyst": {"agent_id": "t1", "agent_type": "evisay:tech-analyst"}}
    decisions: dict[str, list[str]] = {}
    for tracker in TRACKERS:
        config.set_value("active_project", "ACME")
        active.remember("ACME", tracker, "o/r" if tracker == "github" else None)
        for who in WHO:
            column = decisions.setdefault(f"{tracker}/{who}", [])
            for _kind, command, _keys in read_corpus(corpus):
                svc = StandIn()
                payload = {"tool_name": "Bash", "tool_input": {"command": command}, **payloads[who]}
                column.append(classify(hooks.pre_tool_use(payload, policy, lambda: svc), svc.asked))
    return {"evisay": evisay.__file__, "decisions": decisions}


def run_side(plugin_dir: Path, corpus: Path) -> dict:
    with tempfile.TemporaryDirectory() as home:
        env = {k: v for k, v in os.environ.items() if not k.startswith("EVISAY_")}
        env.update(PYTHONPATH=str(plugin_dir), EVISAY_HOME=home, EVISAY_LAUNCHER_DIR=os.path.join(home, "bin"))
        done = subprocess.run([sys.executable, str(HERE), "--decide", str(corpus)], env=env, capture_output=True,
                              text=True, check=True)
    data = json.loads(done.stdout)
    if not Path(data["evisay"]).resolve().is_relative_to(plugin_dir.resolve()):
        raise SystemExit(f"{plugin_dir}: the child imported evisay from {data['evisay']}")
    return data["decisions"]


def bucket(decision: str) -> str:
    return "gate <keys>" if decision.startswith("gate ") else decision


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--main", type=Path, help="the plugin folder of an origin/main checkout")
    parser.add_argument("--corpus", type=Path, default=CORPUS)
    parser.add_argument("--all", action="store_true", help="also print every line's decision in the GitHub project")
    parser.add_argument("--decide", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.decide:
        json.dump(decide_all(args.decide), sys.stdout)
        return 0
    if not args.main:
        parser.error("--main is required")
    corpus = read_corpus(args.corpus)
    before, after = run_side(args.main, args.corpus), run_side(PLUGIN, args.corpus)
    print(f"{len(corpus)} command lines; before = {args.main}, after = {PLUGIN}\n")
    failed = False
    for column in before:
        diffs = [(cmd, b, a) for (_k, cmd, _e), b, a in zip(corpus, before[column], after[column]) if b != a]
        print(f"== {column}: {len(diffs)} lines decided differently")
        for side, decisions in (("before", before[column]), ("after", after[column])):
            counts = Counter(bucket(d) for d in decisions)
            print(f"   {side:6}: " + "; ".join(f"{k} {v}" for k, v in sorted(counts.items())))
        if column.startswith("jira/") and diffs:
            failed = True
            for cmd, b, a in diffs:
                print(f"   JIRA DIFFERENCE {cmd!r}: {b} -> {a}")
        print()
    gh_main = after["github/main"]
    if args.all:
        print("== every line, GitHub project: kind | main | subagent | tech-analyst")
        for i, (kind, cmd, _e) in enumerate(corpus):
            print(f"   {kind:6} {cmd!r}: {gh_main[i]} | {after['github/subagent'][i]} | "
                  f"{after['github/tech-analyst'][i]}")
        print()
    rows = list(zip(corpus, gh_main, after["github/subagent"]))
    checks = {  # title: (rows, a failure when not empty)
        "github/main, read lines refused (known over-matches)": (
            [(c, m) for (k, c, _e), m, _s in rows if k == "read" and m.startswith("refuse")], False),
        "github/subagent, read lines refused (known over-matches)": (
            [(c, s) for (k, c, _e), _m, s in rows if k == "read" and s.startswith("refuse")], False),
        "github/main, write lines not gated on exactly their keys (FAILING OPEN or misread)": (
            [(c, f"{m} (expected gate {e})") for (k, c, e), m, _s in rows if k == "write" and m != f"gate {e}"],
            True),
        "github/main, refuse lines that pass (FAILING OPEN)": (
            [(c, m) for (k, c, _e), m, _s in rows if k == "refuse" and not m.startswith("refuse")], True),
        "github/subagent, write or refuse lines that pass (FAILING OPEN)": (
            [(c, s) for (k, c, _e), _m, s in rows if k in ("write", "refuse") and not s.startswith("refuse")], True),
    }
    for title, (found, fatal) in checks.items():
        print(f"== {title}: {len(found)}")
        for cmd, d in found:
            print(f"   {cmd!r}: {d}")
        failed = failed or (fatal and bool(found))
    refused = Counter(m for (k, _c, _e), m, _s in rows if k == "refuse")
    print("== github/main, how the refuse lines are refused: " + "; ".join(f"{k} {v}" for k, v in
                                                                         sorted(refused.items())))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
