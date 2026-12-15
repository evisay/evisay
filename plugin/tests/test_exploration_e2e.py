"""The story-less path through the CLI only, as a separate process per command."""
import json
import subprocess
import sys
from pathlib import Path

from conftest import PNG_1X1

PLUGIN = Path(__file__).resolve().parent.parent


def test_story_less_path(db, qa_home, tmp_path):
    env = {"EVISAY_HOME": str(qa_home), "PATH": "/usr/bin:/bin"}

    def evisay(*argv, ok=True):
        p = subprocess.run([sys.executable, "-m", "evisay", *map(str, argv)], cwd=PLUGIN, env=env,
                           capture_output=True, text=True, timeout=120)
        out = json.loads(p.stdout)
        assert (p.returncode == 0) == ok, (argv, out, p.stderr)
        return out

    def write(name, data):
        f = tmp_path / name
        f.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return f

    evisay("config", "set", "database_url", db.uri)
    evisay("config", "set", "user.name", "tester")
    evisay("project", "create", "ACME", "--name", "Acme Notes")
    evisay("project", "use", "ACME")
    evisay("project", "set", "ACME", "environments.staging", "https://staging.app.local", "--base-version", 1)
    evisay("project", "set", "ACME", "roles.member.description", "regular user", "--base-version", 2)

    e = evisay("explore", "start", "--env", "staging", "--role", "member")["exploration"]
    assert e["status"] == "awaiting_approval"
    assert evisay("frontier", "claim", e["id"], ok=False)["error"]["code"] == "not_approved"
    evisay("explore", "approve", e["id"])

    evisay("frontier", "add", e["id"], "/notebooks", "--title", "Notebooks")
    evisay("frontier", "add", e["id"], "/notebooks/1/share", "--title", "Share dialog")
    outside = evisay("frontier", "add", e["id"], "https://help.example.test/", "--title", "Help")["entries"]
    assert outside[0]["status"] == "off_limits"
    claimed = evisay("frontier", "claim", e["id"], "--limit", 5)["entries"]
    assert [c["title"] for c in claimed] == ["Notebooks", "Share dialog"]

    obs = evisay("source", "add", "--kind", "observation", "--title", "Share dialog",
                "--origin", "https://staging.app.local/notebooks/1/share (staging, member)",
                "--content-file", write("obs.txt", "Share with: [email] [Share]\nShared with 1 person"))["source"]["id"]
    for c in claimed:
        evisay("frontier", "mark", c["id"], "--exploration", e["id"], "--source", obs)

    area = evisay("area", "propose", "Sharing", "--description", "Sharing notebooks")["area"]
    page = evisay("kb", "propose", "--type", "page", "--title", "Share dialog", "--body-file", write("b.md", "Shares a notebook"),
                 "--cite", f"{obs}::Shared with 1 person", "--area", area["key"],
                 "--structured-file", write("s.json", {"how_to_reach": "Notebook › Share"}))["revision"]

    test = evisay("test", "draft", "--file", write("t.json", {
        "title": "Share list shows recipients", "area_ref": area["key"],
        "steps": [{"action": "Open the share dialog", "expected": "Shows 'Shared with 1 person'", "basis": "observed"}]}))["test"]
    evisay("test", "review-skip", test["key"])
    rnd = evisay("trial", "start", "--env", "staging", "--test", test["key"], "--goal", "learn sharing")["round"]
    run = evisay("run", "start", test["key"], "--version", 1, "--env", "staging", "--trial", "--round", rnd["key"])["run"]
    evisay("run", "video", run["id"], "unavailable", "--reason", "staging has no recorder")
    shot = tmp_path / "s.png"
    shot.write_bytes(PNG_1X1)
    evisay("run", "evidence", run["id"], shot, "--label", "share dialog", "--step", 1, "--kind", "screenshot")
    evisay("run", "step", run["id"], 1, "--status", "passed", "--actual", "the dialog showed Shared with 1 person")
    evisay("run", "finish", run["id"], "--verdict", "runnable", "--actual-file", write("a.txt", "Shared with 1 person"))

    assert evisay("test", "approve", test["key"], "--version", 1, ok=False)["error"]["code"] == "not_approved"
    assert evisay("test", "approve", test["key"], "--version", 1, "--accept-observed")["test"]["status"] == "approved"

    review = evisay("review", "area", area["key"])
    assert review["knowledge"]["page"][0]["title"] == "Share dialog"
    assert review["tests"][0]["latest_trial"] == "runnable"
    out = evisay("review", "confirm", area["key"], "--base-version", 1, "--reviewed-at", review["reviewed_at"])
    assert out["confirmed"] == [page["item_id"]]
    assert evisay("area", "show", area["key"])["area"]["status"] == "confirmed"

    assert evisay("run", "list")["runs"] == []
    evisay("explore", "finish", e["id"], "--counts", '{"explored": 2}')
