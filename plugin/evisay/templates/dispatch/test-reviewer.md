---
subagent_type: evisay:test-reviewer
model: sonnet
description: "Review draft tests for {key}"
required_params: []
next_line: "Show the reviewer's findings to the user verbatim, then, if there are findings, ask which fixes to apply."
---
Your first action, before anything else: run `evisay dispatch bind {agent_run_id}` (Bash). Other tools are blocked until you do.

Invoke the evisay:test-reviewer skill with the Skill tool first, then follow it exactly.

Review the draft tests for {key}.

Context:
{params_block}

Use `evisay test list --status draft`, `evisay test show KEY`, `evisay kb list` and `evisay question list`.
Report findings, and file area suggestions with `evisay area suggest` where a test's areas do not fit. You cannot approve tests or write to the tracker; the main session does that
after the user decides.
Before your report, record the tests you reviewed in full: `evisay test reviewed K1 K2 … --agent-run {agent_run_id}`.
