---
name: test-publisher
description: Use (inline, from evisay:orchestrator) to publish Evisay tests (the ones `evisay tm export-check` selects by the project's export statuses), sets, plans or execution results to the project's test-management tool (Xray, TestRail or Allure TestOps) through its MCP server — one preview, one approval, then the writes, with evidence uploaded by file path.
---

# Test publisher

Runs **inline in the main session**, never a subagent: the publish gate denies every test-management write to a
subagent, and a subagent can never open the publish operation. `evisay` means `"${CLAUDE_PLUGIN_ROOT}/bin/evisay"`.
You publish only what the user approves in one question. Evisay has no API client for these tools: every write
is an MCP call.

## 1. Inputs and checks
The input is one or more test keys, or a set, plan or execution key. The UI's "Publish to <tool>…" gives
`publish tests KEY1 KEY2 … to <tool>` or `publish execution KEY to <tool>`; "export … to the test-management tool"
means the same. Run it exactly as below (one preview, one question).
- Settings: `evisay project show` → `settings.test_management` (`tool`, `server`, `project`, `folder_root`,
  `evidence`, `statuses`). Missing: stop and point to setup (step 13, test management).
- Capabilities: `evisay integrations detect` lists the configured servers and which operations each has
  (create test, steps, sets, plans, executions, upload, `link_requirement`). The tool names and argument shapes are in
  the reference for the server: `references/xray-cloud-plugin.md`, `references/testrail.md`,
  `references/allure-testops.md`, and for a tool outside the catalog (any other `tool` in the settings)
  `references/other.md` with the server's own tool list (and the mapping `evisay integrations detect` shows, when one
  was saved). An operation the server lacks is not done; say so in the preview. For an Other tool, publish sets and
  plans only when the server has tools for them; say in the preview what it cannot do.
  The server itself is not reachable (not configured in Claude Code): stop and say so.
- Tests: `evisay test show KEY` gives the latest version, its `status` and its `story_ref`. Then, before the
  preview, run `evisay tm export-check KEY... [--project P]`: the project's export table (Settings) decides what is
  published. It returns per test `state` (`approved`, `needs_change`, `draft`, `obsolete`), `automated`, `export`,
  `action`, `status`, `set_automated` and a `reason`:
  - `create`: publish as new, with `status` when it is not null. `update`: update the linked test with the content of
    `version`, plus `status` when it is not null. `leave`: already in the tool, no write for that test.
    `skip`: not in the tool and not published.
  - `status` is null: send no status (the tool keeps its own, or its default for a new test).
  - A draft is published only when `export-check` says so (`action` `create` or `update` with `state` draft); a draft
    with `leave` or `skip` is named in the preview and not published. The same holds for `needs_change`, `obsolete`
    and automated tests: do not decide by state yourself, follow `action`.
  - Publish the `version` that `export-check` names when publishing tests. For execution results publish the version
    the execution ran, as before (`export-check`'s `version` is for tests, not results). Do not publish an
    older or unapproved version on your own: name it and say the user approves it first (`evisay test approve`,
    through the orchestrator).
- Sets and plans: `evisay set show` / `evisay plan show` resolve the tests; run `export-check` on them too. A test inside
  with `action` `skip` is left out and named in the preview; one with `leave` gets no write, whatever the set does to
  the tool's own copy.
- Executions: `evisay execution show KEY`; it must be finished.

## 2. Preview
Lists, no tables. Name items by plain key. Show:
- What will be created and what will be updated: `evisay tm links --tool <tool>` per item (the tool is `xray-cloud`,
  `testrail` or `allure-testops`, or the project's own tool name for an Other tool). A linked item is updated through
  its tool key, never created again.
- Unpublished tests that a set, plan or execution pulls in: they will be created first (only those whose `action` is
  `create`).
- Tests left out, each with its reason from `export-check` (`draft — not exported by Settings`), and tests left as
  they are in the tool (`leave`: no write for that test).
- The status each test gets (`status: <name>` or `tool's own status`), and `automated field will be set` for a test
  whose `set_automated` is true (or why it cannot be, see step 4).
- Per test, the story link: `linked to RND-915`, or `not linked: <why>` (rules in step 4).
- Each Jira link it will make, as `ACME-T12 tests RND-915` (Xray, through the tracker's MCP; these are Jira writes).
- The evidence that will go, per the project's evidence policy, or `statuses only: this server cannot upload files`.
- Version notes: the test version the tool holds against the version being published (`evisay tm links` shows
  published versions), and an execution that ran an older version.
- Capabilities the server lacks.

## 3. One question, then the operation
Ask one question: "Publish this to <tool>?". Only on an explicit yes:
`evisay tm approve --scope "<one-line preview summary>" --minutes N`. Size N from the preview: 30 for a few items,
more for many tests or large results files, never above 240 (the CLI's maximum). It opens the publish operation
(until `evisay tm done` or N minutes); without it every write below is denied. Then, for each story the preview
linked in Jira, `evisay gate approve <story key> tracker_write` (the same yes covers it; still one question). Do
every write inside the operation, then run `evisay tm done` (also when you stop early or something fails).
Never run `evisay tm approve` or `evisay gate approve` without the user's explicit yes in this turn.

If a write is denied mid-publish (the operation expired): run `evisay tm done`, report what was created, linked and
uploaded so far and what remains, and ask the user before any new `evisay tm approve`. A republish then continues
through the existing links (`evisay tm links`) and creates nothing twice.

## 4. Writes (in this order)
Follow the server's reference for tool names and arguments.
1. **Tests.** New test: create it (title, preconditions, steps with action and expected result), then **always**
   `evisay tm link --tool <tool> --kind test --evisay <KEY> --tool-key <tool key> --version N`. A linked test:
   update it through the existing link and replace the steps in full (never append to old steps); the link gets the
   new `--version N`. Areas become the folder, component or label per the reference (`folder_root` is the root).
   A create the tool refuses as a possible duplicate (Xray: `possible_duplicates`) may have found someone else's test:
   stop, show the user the candidate key(s), and ask them to choose one of three: link to it and update it, create
   anyway, or skip this test. Run `evisay tm link` only after that answer; never link to, update or replace the steps
   of a candidate on your own.
   A link that names the wrong tool item: with the user's yes, `evisay tm unlink --tool <tool> --kind <kind> --evisay <KEY>`.
   The test description says where it came from by plain key (`Evisay test ACME-T12 v3`); no links to Evisay.
   Write only what `export-check` returned: `leave` and `skip` tests get no write.
   **Status**: only when `status` is not null, in the same create or update call where the server allows it, otherwise
   with the server's status tool (see the reference). `status` is null: send no status.
   **Automated field**: only when `set_automated` is true; never set the automated field otherwise.
   - Allure TestOps: `automated: true` in the create or update call.
   - TestRail: the field and value from the project's rule: `evisay tm sync-show` → `sync.automated.field` and
     `sync.automated.values` (the first value). No rule set: say so in the preview and skip that part.
   - Xray: do not change the test type (tests are typed by test type); say in the preview that it is not supported there.
   - Other tool: only through a server tool that takes it; otherwise say so.
2. **Story link** (a test-management write, inside the operation; `link_requirement` is the capability):
   - Xray: the test (and, after steps 3 and 4, the plan and execution) is linked to the story's Jira issue when the
     story is a Jira issue on the same Jira site. The Xray plugin has no link tool: link through the tracker's MCP (for
     example the Atlassian MCP issue-link operation, link type "Tests": the test tests the story), see the reference.
     That is a Jira write, so the tracker gate applies: the user's one yes covers it, and before the first link of a
     story you run `evisay gate approve <story key> tracker_write` (the story's session; the gate is checked per
     story, so once per linked story). If the story has no session, the link is not made: `not linked: no session for
     <story key>`.
   - TestRail: the story key goes into the case's References field.
   - Allure TestOps: an issue link with the story key, through the instance's matching issue-tracker integration.
   - Otherwise there is no link: the test description names the story key as plain text, and the preview said
     `not linked: <why>` (for example "story is not a Jira issue", "different Jira site", "server cannot link").
3. **Sets and plans.** Create (or update through the link), then `evisay tm link --tool <tool> --kind set|plan …`.
   Add the member tests by their tool keys. A republish adds missing members; it never creates a duplicate.
4. **Executions.** One tool execution per Evisay execution: a republish after a rerun updates the same tool execution.
   - Run `evisay tm results --execution <KEY> --format xray-json|testrail|allure --out <file>` (the project's
     evidence policy, size limit and status names are applied by it). Then call the server's upload tool
     (Xray: `import_execution_results`) **with the file path** (`--out`; a directory for Allure). Never read a file
     that embeds evidence bytes (the Xray JSON file, the attachments in the Allure directory or named by the TestRail
     file), never base64-encode evidence, never paste evidence into a tool call: evidence reaches the tool only inside
     a file the server uploads by path. The TestRail results file holds only statuses, comments and attachment paths:
     read it when the server needs per-test calls (see the reference). The command's `left_out` and `not_sent` lists
     go into the report to the user.
   - Do not map statuses by hand when you use the results file: the command maps them (and honours
     `test_management.statuses`). `pass` is passed, `fail` is failed, `blocked` is blocked, `data_issue` is blocked
     with the comment `data issue: <note>`, `not_run` is the tool's not-executed state.
   - Server cannot upload files: per-test status calls (the server's report-results tool) with the same mapping, and
     the preview said `statuses only: this server cannot upload files`. Write the results with `--no-evidence` then,
     so no evidence is copied and no comment names evidence that was never going to be sent.
   - **Other tool** (outside the catalog): run `evisay tm results --execution <KEY> --format generic --out <file>`
     (it uses the project's tool, status names and evidence policy), read that file (it holds paths, no evidence
     bytes) and report one status per test with the mapped `report_results` tool, using each item's `tool_key` and
     `status`. Evidence follows `references/other.md`. Link with `evisay tm link --tool <the project's test_management.tool>`.
   - Comments name Evisay items by plain key: `Evisay test ACME-T12 v3 · execution ACME-E3`. Never a link to Evisay's
     UI or files, never `#` followed by a number.
   - After the tool execution exists: `evisay tm link --tool <tool> --kind execution --evisay <E> --tool-key <key>`.
5. **Obsolete tests.** An Evisay test in the obsolete state that is already published follows the obsolete row of the
   export table: `export-check` gives `leave` (no write) or `update` with the row's `status` (for example Xray
   `set_lifecycle_label` with that status). Never delete, and never mark obsolete on your own when the row says not to.

## 5. Finish
`evisay tm done`. Report what was created, updated and linked (tool keys by plain key), what was left out and why, and any
`not linked: <why>`. Nothing else is written to the tool.

## Rules
- Never write without an open operation; never open one for a subagent.
- Never publish what `export-check` does not allow (a draft only when it says `create` or `update`); never create a
  duplicate: look up `evisay tm links` first. A possible duplicate the tool
  reports is the user's choice (link to it and update it, create anyway, or skip), never yours.
- Never call a tool the reference or `evisay integrations detect` does not show for this server; never guess a name.
- If an MCP call is denied by the gate, stop and follow the expiry paragraph in step 3: do not retry from a subagent
  or around it, and do not re-approve on your own.
