# Integrations

What Evisay works with today, how it connects, and what is coming.

## Supported today

| Area | Works with | How |
|---|---|---|
| AI agent | Claude Code | Evisay is a Claude Code plugin: skills, helper agents, and hooks that enforce human approvals |
| Trackers | Jira (Cloud, Server and Data Center), YouTrack, Azure Boards, GitLab issues, GitHub Issues | By API token, or through the tracker's MCP server — no token needed then. Details per tracker are listed under the table |
| Knowledge sources | Markdown, text, CSV, HTML and Word files; Confluence pages; YouTrack articles; a Markdown knowledge-base folder | "load docs from …", "import the article …", `evisay kb import` |
| Browser | Playwright MCP or Playwright CLI | Chosen at install — whichever your company approves; both log in with your stored credentials without showing them to the agent ([Playwright MCP setup](install.md#tokens-and-passwords)) |
| Desktop apps | Electron and WebView2 apps through Playwright over CDP; native macOS apps through Peekaboo; native Windows apps through FlaUI-MCP (or WinPilot.Mcp) | Evisay runs on the computer with the app's screen |
| Where apps run | This computer, a Playwright server in a VM, a CDP browser, a Docker container | Your own setting (`evisay machine`); the Playwright CLI driver |
| Code and pull requests | GitHub, Azure Repos, GitLab (merge requests) | Reads pull requests (merge requests) and diffs; posts the review comment, the questions comment and the "Evisay verdict" status (on GitLab off unless turned on) |
| CI | GitHub Actions, on GitHub's hosted runners or your own self-hosted runners; Azure Pipelines; GitLab CI | For GitHub, the `evisay/evisay/.github/actions/pr-check` action — see [PR check in CI](pr-check.md); self-hosted runners reach trackers and databases inside your network ([how](pr-check.md#self-hosted-runners)). Copyable templates in `ci-templates/` for Azure Pipelines and GitLab CI — see [PR check in CI](pr-check.md) |
| Database | Built-in local PostgreSQL, or any PostgreSQL you run | `evisay db use`; backups as `.evisay` bundles — see [Your data](your-data.md) |
| Test management | Xray Cloud, TestRail, Allure TestOps, or another tool with an MCP server | Through the tool's MCP server, chosen at setup — see [Test management](#test-management) |

Tracker details:

- **Jira:** an API token, or the Atlassian plugin's MCP server.
- **YouTrack:** an API token, or YouTrack's built-in MCP.
- **Azure Boards:** an API token (a personal access token with Work Items read & write), or Microsoft's Azure DevOps MCP server (Azure DevOps Services only).
- **GitLab issues:** an API token (a personal access token with `api`), or GitLab's own MCP server at `/api/v4/mcp`. GitLab's MCP server signs in with OAuth through `/mcp` and rejects legacy personal access tokens; MCP access must be allowed on the top-level group (GitLab.com) or the instance (self-managed). Issue keys are `group/project#12`, or `#12` with `tracker.default_repo`.
- **GitHub Issues (API):** an API token (a fine-grained personal access token with Issues read and write on the repository, or a classic token with `repo`), stored with `evisay secret set github`. Issue keys are `owner/repo#12`, or `#12` with `tracker.default_repo`. Setup: [GitHub Issues setup](#github-issues-setup).
- **GitHub Issues (MCP):** GitHub's own MCP server, verified at v2.3.0: remote at `https://api.githubcopilot.com/mcp/` (GitHub.com and ghe.com, which only this remote server supports, with OAuth through `/mcp` or an `Authorization: Bearer <token>` header; not Enterprise Server), or local with `docker run -i --rm -e GITHUB_PERSONAL_ACCESS_TOKEN -e GITHUB_HOST ghcr.io/github/github-mcp-server` (`GITHUB_HOST` for Enterprise Server). An empty token variable shows as "Authorization header is badly formatted": set it and restart Claude Code. The default toolsets are enough. Evisay gates the server's issue writes by issue (`owner/repo#12`): `issue_write`, `add_issue_comment`, `update_issue_state`, the granular `update_issue_*` tools, `set_issue_fields`, issue reactions, `assign_copilot_to_issue`, `issue_artifact_write` and `issue_dependency_write` need that issue's `tracker_write` approval in the main session; creating an issue (`issue_write` with `method: create`, `create_issue`) goes through bug triage; the comment-id and sub-issue-id tools (`update_issue_comment`, `hide_issue_comment`, comment reactions, `sub_issue_write`, `add_sub_issue`, `remove_sub_issue`, `reprioritize_sub_issue`) name a comment or a sub-issue, not an issue, and are refused; pull request, repository, label and Projects tools are not tracker writes. `add_issue_comment` is the one tool for both issue and pull request conversations; the gate cannot tell them apart without a network call, so it is always a tracker write (a subagent cannot post a pull request conversation comment through it; review comments and the other pull request tools are not affected). The deprecated `@modelcontextprotocol/server-github` is recognised as GitHub's server: the tools it shares with GitHub's server are read by that map, and every other tool of it counts as a tracker write.

The tracker and the code host are chosen separately, so Jira or YouTrack with code on GitLab or Azure Repos works.

Helper agents and a tracker's MCP server (Azure DevOps, GitLab, GitHub), in every project whatever its tracker: a
write to the tracker's issues or work items is denied to a helper agent. A repository write on the same server (pull
or merge requests, branches, files, review comments) is not a tracker write and is not denied by the tracker gate,
except for the `tech-analyst` agent and in CI. On a server of a vendor other than the project's tracker, only a tool
that vendor's verified map names counts as a tracker write. On GitHub's server `add_issue_comment` is always a tracker write: it also posts pull
request conversation comments and the gate cannot tell the two apart, so a helper agent cannot use it anywhere.

### GitHub: the `gh` command line

Evisay does not need `gh` for issues. If it is installed, Claude may use it, and when GitHub Issues is the
project's tracker Evisay reads every `gh` command line and treats an issue write through it like a write through the
API or the MCP server. (Reading pull requests with `evisay pr view` and `evisay pr diff` takes its token from
`GITHUB_TOKEN` or `GH_TOKEN` in the environment, or from `gh auth login`; the token stored with
`evisay secret set github` is not used for that.)

| Situation | What Evisay does |
|---|---|
| Reads, and commands that are not about issues: `gh issue view` or `list`, `gh pr ...` (pull request commands are repository writes, not tracker writes), `gh repo`, `gh run`, `gh api` reads | Not refused by the GitHub issue rule, except `gh repo set-default`, `gh config set`, `gh alias set\|import\|delete`, `gh extension exec\|install`, `gh copilot`, aliases and extensions, which are refused as unreadable. (CI and the `tech-analyst` agent still refuse repository writes.) |
| Writing to an issue: `gh issue comment`, `edit`, `close`, `reopen`, `delete`, `transfer`, `pin`, `unpin`, `lock`, `unlock`, `develop`, or the same through `gh api` | The main session needs `tracker_write` approval for each issue the command names first: `evisay gate approve owner/repo#12 tracker_write`. Helper agents are refused. |
| Creating an issue: `gh issue create` | Refused. Bugs are filed through bug triage, which shows you the draft first. |
| A line Evisay cannot read | Refused. Rewrite it with literal arguments and `-R owner/repo`. |

With another tracker, `gh` is decided exactly as before. A bare issue number is read in `tracker.default_repo`, while
`gh` itself uses the working directory's repository.

Known limits. A line that hides what `gh` runs or which issue it names is refused: in a `gh issue` or `gh api`
command, a variable or substitution outside a quoted body, title, comment or field value; a variable as gh's first
word; `xargs`, `sh -c`, `eval`, a shell or script run in the same line, aliases and extensions, shell settings that
change what a command means (`alias`, `PATH=...`), function definitions, and any word naming `PATH`, `GH_REPO`,
`GH_HOST` and the like other than a `GH_REPO=`/`GH_HOST=` prefix on gh itself; a line that only mentions gh as text
but writes it to a file, pipes it to something other than a plain reader, or sits in a loop or group; a bare issue
number after `cd` or `git -C`, `gh api graphql` mutations and queries read from a file, an issue URL on another host,
more than 64 words `gh` in one line, or a very long line (over 32,768 characters). Rewrite it with literal arguments
and `-R owner/repo`; put long text in a file (`--body-file`). A body given as a quoted-delimiter heredoc
(`--body "$(cat <<'EOF' ... EOF)"`) is read as plain text for `--body`, `--title`, `--comment` and `--notes`, not for
`gh api` fields; a body holding `$'` or `$"` is not. The gate reads commands as written: it does not claim to stop a
command built to hide `gh` from it (for example a script written earlier and run later), nor direct API calls with
`curl`. It does not recognise a variable name the line builds and passes to `getopts`, `let`, `((…))`, zsh
`print -v` or a nameref (`declare -n`), nor trace output rewritten into a script by `sed`.

### GitLab: the `glab` command line

Evisay does not need `glab`, GitLab's command line. If it is installed, Claude may use it, and when GitLab is the
project's tracker Evisay treats an issue write through `glab` like a write through the API or the MCP server:

| Situation | What Evisay does |
|---|---|
| Plain reads: `glab issue view` or `list`, `glab mr view`, `list` or `diff`, `glab ci view`, `list` or `status`, `glab work-items list` | Allowed for everyone. |
| Writing to an issue, incident or work item: `note`, `update`, `close`, `reopen` or `delete`, or the same through `glab api` (a POST, PUT, PATCH or DELETE under `projects/<group%2Fproject>/issues/<number>`) | The main session needs the story's approval first: `evisay gate approve <key> tracker_write`. Helper agents and the CI run are refused. |
| Creating an issue or a work item: `glab issue create`, `glab work-items create`, or a POST to `projects/<project>/issues` | Refused. Bugs are filed through bug triage, which shows you the draft first. |
| A write whose issue Evisay cannot read: no issue number, two numbers, a numeric project ID or a `:fullpath` placeholder in `glab api`, a `glab api graphql` call whose text in the command is a mutation naming a work item, issue or note, a group's work item | Refused, with the fix: give the issue number and `-R group/project`, then approve that key. |
| Any other `glab` command: merge request and pipeline writes, `glab api` reads | Not a tracker write, so allowed in the main session. Helper agents and the CI run may use only the plain reads above. |

Limits:

- With no `-R`, Evisay takes the issue to be in the project's default repository (`tracker.default_repo`), even when
  Claude runs `glab` inside another project's checkout.
- A GraphQL mutation that `glab api` reads from a file or a variable (`--input`, `-F query=@file`, `$QUERY`) is not
  seen, so it is not gated in the main session.
- The `glab` program itself is recognised when it is quoted or escaped (`"glab"`, `$'glab'`, `g\lab`), in capitals,
  as `glab.exe`, with a path, and after `env`, `command`, `sudo`, `time`, `nohup`, `exec`, `xargs`, `nice`,
  `timeout`, `stdbuf`, `ionice` or `caffeinate` (also when those are given with a path, such as `/usr/bin/env`). A
  command line whose issue Evisay cannot read safely is refused rather than guessed.
- Quoting tricks inside the arguments (for example `cl''ose` or `iss''ues`) can still hide a write from the main
  session's rules. Helper agents and the CI run are not affected: they may use only the plain read forms above.
- These rules apply only when GitLab is the project's tracker. With Jira, YouTrack or Azure Boards as the tracker,
  `glab issue` commands are not gated in the main session, and helper agents and the CI run are still limited to the
  plain reads.

Tests, runs and evidence live in Evisay's own database; bugs are filed in your tracker on your yes.

## Test management

Evisay publishes approved tests, sets, plans and execution results to Xray Cloud, TestRail or Allure TestOps. It has no
API client for any of them: every write is a call to the tool's MCP server, which you install and approve yourself.
Setup ("Test management" step) looks for a server in Claude Code's MCP list, shows the recommended and known ones with
install steps if none is configured, and maps a server it does not list ("Other") from its tool list. The result is
saved as the project's `test_management` setting. See [Using Evisay](using-evisay.md#publishing-to-your-test-management-tool)
for how publishing works.

- **Xray Cloud:** the recommended server is the `xray-cloud-plugin`. It creates and updates tests with steps, sets,
  plans and executions, and uploads an execution's results file by path. It has no link tool, so a test is linked to
  its Jira story through the tracker's MCP (an issue link of type "Tests"). Other Xray servers (c4m3lblue-star/xray-mcp,
  @triparc/xray-mcp, the hosted Xray server) are known, to confirm.
- **TestRail:** the recommended server is @uarlouski/testrail-mcp-server. It creates and updates cases with their
  steps, puts the story key into References, creates runs, records results and attaches evidence to each result by file
  path. It has no tools for test plans, so sets and plans are not published to TestRail. The official TestRail MCP
  server (closed beta), pestrail and the hosted TestRail server are known, to confirm.
- **Allure TestOps:** the built-in MCP of TestOps (release 26.1.1 or later, public beta), lucius-mcp and
  mshegolev/allure-testops-mcp are known, to confirm. Upload by file path is confirmed at setup; until then
  publishing sends statuses only.
- **Other server:** Evisay reads its tool names and input schemas, shows the mapping and what it cannot do (for
  example "no file upload: results without evidence"), and saves it on this machine only after your yes.
- **Another test-management tool** (Qase, TestLink and others with an MCP server): choose "Other" at setup and give
  the tool a short name (`qase`). Setup maps its server as above and stores the tool's status names for passed,
  failed and blocked (read from the server when it can list them, otherwise you say them). Publishing then works as
  for the tools above: tests, story links, sets and plans as far as the server's tools allow, results one status per
  test, and evidence by file path when the server's attach tool takes a path (otherwise statuses only).

### Importing existing tests

Evisay reads the tool's manual tests through the same MCP server and imports them, linked to their keys in the tool.
Readers exist for Xray Cloud (the xray-cloud plugin), TestRail (uarlouski's server) and Allure TestOps (lucius-mcp);
other servers and tools follow once their read tools are confirmed. `evisay tm reach` says whether Evisay can start the server itself
(direct) or Claude carries the answers (carried); neither needs a token. See
[Using Evisay](using-evisay.md#importing-tests-from-your-test-management-tool).

## Azure DevOps

Choose tracker `azure` at install. Two ways in:

- **API:** the tracker URL is the organization URL (`https://dev.azure.com/<org>`; on Azure DevOps Server the
  collection URL, for example `https://tfs.corp/tfs/DefaultCollection`), the tracker project is the team project
  (`tracker.project`), and the token is a personal access token (User settings › Personal access tokens) with scopes
  **Work Items (Read & write)** and **Code (Read & write)**, stored with `evisay secret set azure`. On the Basic
  process `/evisay:setup` files bugs as Issues (`evisay story process` shows the process).
- **MCP:** Microsoft's Azure DevOps MCP server, for Azure DevOps Services only:
  `claude mcp add --transport stdio azure-devops -- npx -y @azure-devops/mcp <org>`. `/evisay:setup` checks its tools
  against the verified map.

Repositories on Azure Repos go in `code.repos` with `host: azure` and `remote` set to `project/repo`.

For the pull-request check on Azure Repos, copy
[`ci-templates/azure-pipelines/evisay-pr-check.yml`](../ci-templates/azure-pipelines/evisay-pr-check.yml) and create a
pipeline from it. Setup, variables and permissions: [PR check in CI](pr-check.md#azure-pipelines-pr-check).

## GitLab setup

Choose tracker `gitlab` at install. Two ways in:

- **API:** the tracker URL is the instance URL (`https://gitlab.com`, or your self-managed host), the default project
  is `tracker.default_repo` (`group/project`), and the token is a personal access token with the `api` scope (or
  `read_api` for read-only use), stored with `evisay secret set gitlab`.
- **MCP:** GitLab's own MCP server: `claude mcp add -s user --transport http GitLab https://<host>/api/v4/mcp`, then
  sign in with OAuth through `/mcp`. The server rejects legacy personal access tokens. MCP access must be allowed on
  the top-level group (GitLab.com) or on the instance (self-managed). `/evisay:setup` checks its tools against the
  verified map.

Issue keys are written `group/project#12`, or `#12` when `tracker.default_repo` is set. Merge requests are
`group/project!7`. Repositories on GitLab go in `code.repos` with `host: gitlab` and `remote` set to `group/project`.

If `glab` is installed, issue writes through it need the same approval as any other tracker write: see
[GitLab: the `glab` command line](#gitlab-the-glab-command-line).

Code on GitLab with Jira or YouTrack as the tracker: give each repository `host: gitlab` and `remote: group/project`
in `code.repos`, and add a `code_hosts.gitlab` block with `base_url` (the instance URL) and `token_alias`; store
the GitLab token with `evisay secret set <alias>`. The tracker keeps its own URL and token.

For the merge-request check on GitLab, copy [`ci-templates/gitlab/evisay-pr-check.yml`](../ci-templates/gitlab/evisay-pr-check.yml) into your
`.gitlab-ci.yml`, or include it from its raw GitHub URL with an `integrity` hash. It runs on merge request pipelines.
Variables, the token and the verdict status: [PR check in CI](pr-check.md#gitlab-ci-pr-check).

## GitHub Issues setup

Choose tracker `github` at install. Two ways in:

- **API** (the default access): the tracker URL is empty for github.com or your GitHub Enterprise Server host (for
  Enterprise Server also set `code_hosts.github.base_url` to the same host so pull request reads and the branch
  search use it), the default repository is `tracker.default_repo` (`owner/repo`, lower-cased), and the token is a personal
  access token stored with `evisay secret set github`: fine-grained with **Issues: Read and write** on the
  repository (Read for read-only use), **Pull requests: Read** (the pull requests linked to an issue) and, for the
  organisation's issue types, **Issue Types** read access (without it the type is left out), or a classic token with
  the `repo` scope.
- **MCP:** GitHub's own MCP server (remote at `https://api.githubcopilot.com/mcp/`, or the local
  `ghcr.io/github/github-mcp-server` image). It needs its own token in the environment variable
  `GITHUB_PERSONAL_ACCESS_TOKEN` (or OAuth through `/mcp` on the remote server), with the same permissions; it is
  separate from the token of `evisay secret set github`. `/evisay:setup` checks its tools against the verified map
  (`github-mcp`).

Issue keys are written `owner/repo#12`, or `#12` when `tracker.default_repo` is set; owner and repository are
lower-cased. Optional settings: `tracker.repos` (more repositories to search), `bugs.project` (the repository bugs are
filed in), `bugs.labels` and `bugs.type`. The sprint and fix version are the issue's milestone. The status is Open
(with the issue status name when GitHub returns one) or Closed with its reason (completed, not planned, duplicate).
Pull requests in CI: with `tracker: github` on GitHub the check uses the workflow's own token, see
[PR check in CI](pr-check.md#github-issues-as-the-tracker).

Pull request reads (`evisay pr view`, `evisay pr diff`) need `GITHUB_TOKEN` or `GH_TOKEN` in the environment, or
`gh auth login`; the stored `github` token is not used for them.

If `gh` is installed, issue writes through it need the same approval as any other tracker write: see
[GitHub: the `gh` command line](#github-the-gh-command-line).

`evisay gate approve owner/repo#12 tracker_write` records the approval on the story's Evisay session.

Known limits:

- The sprint and fix version are the issue's milestone. The status is Open (with the issue status name when GitHub returns one) or Closed with its reason. Projects boards and issue fields are not read.
- GitHub Enterprise Server served under a path prefix is not supported, and `*.ghe.com` hosts are not covered by the API connector or the CI check (only GitHub's remote MCP server reaches ghe.com).
- Over MCP, the sub-issue tools (`sub_issue_write`) and the comment-edit tools (`update_issue_comment` and the like) are refused;
  with `gh`, write the line with literal arguments and `-R owner/repo`.
- Evidence files are not uploaded to GitHub: a bug's body names them.
- When a token without push access files a bug, GitHub drops the labels, assignees, milestone or type it cannot set; Evisay reports what was dropped after the create.
- The `gh` limits above.

## Coming next

- More trackers and code hosts: Bitbucket
- Insight from your automated test results
- More AI agents and CI systems
- Test-management servers confirmed beyond Xray Cloud's, and more tools
- Team features: a shared server with personal accounts

Something you need that is not listed? Open an issue in the
[evisay-qa repository](https://github.com/evisay/evisay/issues).

Next: [Install](install.md) · [Roadmap](../ROADMAP.md)
