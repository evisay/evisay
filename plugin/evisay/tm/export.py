"""What each Evisay test becomes in the test-management tool, by the project's export settings.

Pure: the CLI (`evisay tm export-check`) gathers a test's state, whether it is automated and whether it is already
published, and the publisher skill follows the answer. Nothing here reads the database or the tool."""
from __future__ import annotations


def state_of(test: dict) -> str:
    """obsolete (marked, or retired: the latest version's status) > needs_change > approved (the test has an approved
    version) > draft. `test` is `get_test(...).to_dict()` plus `approved_version`: the newest approved version number,
    or None."""
    marks = test.get("marks") or {}
    if marks.get("obsolete") or test.get("status") == "retired":
        return "obsolete"
    if test.get("approved_version") is None:
        return "draft"  # needs_change means approved and marked, so a draft-only test is a draft
    return "needs_change" if marks.get("needs_change") else "approved"


def decide(state: str, automated: bool, published: bool, sync: dict) -> dict:
    """The action for one test: create, update (content, with the row's status if it names one), leave (published,
    not exported: left as it is in the tool) or skip (not published, not exported). `sync` is `sync_config(...)`."""
    row = sync["export"].get(state)
    gated = automated and not sync["automated"]["export"]  # automated is a gate on top of the state's row
    if gated or row is None:
        reason = ("automated — automated tests are not exported by Settings" if gated
                  else f"{state} — not exported by Settings" + ("; left as it is in the tool" if published else ""))
        return _out(state, automated, False, "leave" if published else "skip", None, False, reason)
    if state == "obsolete" and not published:
        return _out(state, automated, False, "skip", None, False, "obsolete — never published as new work")
    action = "update" if published else "create"
    reason = (f"{state} — {action} with status {row}" if row
              else f"{state} — {action}, keeping the tool's status")
    return _out(state, automated, True, action, row or None,
                automated and sync["automated"]["set_on_export"], reason)


def _out(state, automated, export, action, status, set_automated, reason) -> dict:
    return {"state": state, "automated": automated, "export": export, "action": action, "status": status,
            "set_automated": bool(set_automated), "reason": reason}
