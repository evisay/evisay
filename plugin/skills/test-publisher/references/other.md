# A test-management tool outside the catalog ("Other")

The project's `test_management.tool` is a name the user gave at setup (`qase`, `testlink`, …) and
`test_management.server` names its MCP server. No mapping is needed. Choose the server's tool for each operation below
from its own tool list (names and descriptions in Claude Code), and read each tool's input schema before the first
call. When a mapping was saved on this machine (`evisay integrations detect` shows the custom entry's `tools`), use the
tools it names. The preview names the tool chosen for every operation, so the user approves them with the publish.
Never call a tool you have not named in the preview. Reads (get_, list_, search_, …) pass Evisay's gate; every other
tool of the server needs the publish operation open (`evisay tm approve`).

## Contract operations
Each operation is named as in a saved mapping; without one, it is the server's tool that does it.
- Create / update test: the server's tools for `create_test` / `update_test` (and `add_steps` when steps are separate). Then
  `evisay tm link --tool <the project's test_management.tool> --kind test --evisay <KEY> --tool-key <key> --version N`.
- Story link: the server's tool for `link_requirement` when there is one; otherwise the description names the story key as plain
  text and the preview says `not linked: server cannot link`.
- Sets and plans: only through the server's tools for `create_set` / `add_to_set` / `create_plan` / `add_to_plan`. When the server
  has no tools for them, the preview says they are not available for this tool.
- Execution: the server's tool for `create_execution` when there is one, then `evisay tm link … --kind execution`.
- Results: `evisay tm results --execution <KEY> --format generic --out <file>`. This file holds no evidence bytes, so
  read it. For each entry in `items`, call the server's tool for `report_results` with its `tool_key` and `status` (the tool's own
  status name from `test_management.statuses`) and its `comment`. Entries in `not_sent` are not reported (not
  published, or not run without a `not_run` status); name them in the report to the user.
- Evidence: through the server's tool for `attach_evidence`, only when its input schema takes a file path (`path`, `file_path`
  or `filepath`): pass the path from the entry's `evidence` list, one call per file. Never
  read, encode or paste an evidence file. When no tool takes a file path, the preview says
  `statuses only: this server cannot upload files`, and the results command gets `--no-evidence`.
- Status and obsolete: only when `evisay tm export-check` gives a `status` for the test (the obsolete row included), and
  only through the server's tool for `mark_obsolete` or its update tool; otherwise leave the test and say so. Set an
  automated field only when `set_automated` is true and a server tool takes it.
