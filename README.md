# <img src="docs/images/brand/evisay-app-icon.svg" alt="" width="44" align="absmiddle"> Evisay

Evisay (formerly Assay). Moving from Assay? See [docs/migrating-to-evisay.md](docs/migrating-to-evisay.md).

[![CI](https://github.com/evisay/evisay/actions/workflows/ci.yml/badge.svg)](https://github.com/evisay/evisay/actions/workflows/ci.yml)
[![License: FSL-1.1-ALv2](https://img.shields.io/badge/license-FSL--1.1--ALv2-blue)](LICENSE)
![Free](https://img.shields.io/badge/price-free-brightgreen)

**Generating tests with AI is easy. Knowing what to test, and why, is not.**

Evisay works on that second part, with you rather than instead of you. It investigates the story, the docs and the
code, challenges assumptions (yours included), points out what nobody knows yet, asks instead of guessing, and waits
for your approval before anything counts as known.

Every investigation, review and exploratory session leaves something behind: product knowledge backed by evidence,
written down and kept current, so the next task starts from what the team already knows instead of from scratch.

It's free, it runs on your machine, and it's a work in progress that keeps growing.

## How it works

Evisay is a free plugin for Claude Code. You talk to it in plain language ("analyse ACME-12", "explore the sharing
dialog", "check PR 45") and it does the slow parts of QA with you: reads the story, the docs and the code, explores
the app, designs and reviews test cases, runs them in a real browser or desktop app, and reviews pull requests
against the story.

- **It remembers.** Everything it learns about your product is kept as knowledge, each rule quoting the document,
  story, interview answer or screen it came from, so you can always see why it believes something.
- **It asks instead of guessing.** When the story, the docs and the app disagree, you get a question, not an
  invented requirement.
- **It proves.** Every run is pinned to the exact test version it executed, with a screenshot per step and, for
  failures, the page snapshot, console errors, failed requests and a video.
- **You decide.** Knowledge, tests, bugs, tracker writes and PR comments all wait for your yes. This is enforced by
  hooks, not by good intentions: a helper agent cannot approve its own work.
- **Your data stays yours.** Tests, runs, evidence and knowledge live in a database on your machine (or a
  PostgreSQL you run). No Evisay cloud, no account.

## What you can ask it

| You say | Evisay does |
|---|---|
| "analyse ACME-12" | Reads the story from your tracker, checks it against what it knows, lists ambiguities and risks, opens questions |
| "load docs from ./specs", "interview me about sharing" | Turns documents, Confluence pages and expert answers into sourced product rules you confirm |
| "explore the app", "learn how sharing works" | Walks the application safely, maps pages, roles and workflows into areas, notes what looks odd on the way (errors, slow pages, signs of a security problem) as anomalies you dismiss or turn into bugs, then drafts and reviews tests for what it found |
| "create tests for ACME-12" | Designs test cases from the analysis and the knowledge, scoped against the tests you already have; a reviewer checks them before you approve |
| "run tests ACME-T1 on staging" | Runs approved tests step by step and records the evidence |
| "triage the failures", "report a bug: …" | Validates the failure, searches the tracker for duplicates, drafts the bug with evidence and files it on your yes |
| "check PR 45" | Says whether the change is safe to merge without manual QA: each criterion against the code, missing tests, likely defects, regression risk |
| "impact analysis ACME-12" | Reads your repositories and says what the change touches, with file and line for every claim |
| "automate ACME-T1" | Writes a tool-neutral scenario spec an automation engineer (or agent) can implement |
| "publish ACME-T1 to Xray" | Sends approved tests and results to Xray, TestRail or Allure TestOps |
| "import the tests from TestRail" | Brings your existing tests in from Xray, TestRail or Allure TestOps, linked and word for word; you map the tool's statuses and folders once |

More: [Using Evisay](docs/using-evisay.md).

## A look inside

`evisay ui` opens a local page in your own browser — served only on `127.0.0.1` — where you browse, review and
decide. The screenshots below are from a real project: a notes web app and its Windows desktop client, explored and
tested by Evisay in one go.

**Tests, organised by area.** Search titles, steps and expected results; group by area, set or plan; see each test's
version and last result.

![Tests grouped by area](docs/images/tests.png)

**Everything waiting for you, in one place.** Draft tests, proposed knowledge, open questions, areas and bug drafts —
each with the evidence you need to decide.

![Approvals: a draft test and open questions with their screenshots](docs/images/approvals.png)

**Runs you can trust.** Each step shows what was expected, what actually happened and the rule it rests on, with the
screenshot, the page, the console and the requests. One test can cross from a desktop client to the website.

![A run: the failed step with expected, actual, the rule and its evidence](docs/images/run.png)

![A step's screenshot, full size](docs/images/run-step.png)

**Drafts are tried before you approve them.** A trial round runs the drafted tests and tells you which ran as written
and where the app did something else.

![A trial round: 19 runnable, 5 mismatch](docs/images/trial-rounds.png)

**Questions instead of assumptions.** Where the app contradicts a confirmed rule, Evisay asks — and shows the rule,
the run and the screenshots side by side. Your answer becomes knowledge, with its source.

![Questions with the contradicted rule and the evidence](docs/images/questions.png)

**Bugs that arrive with proof.** Bugs live next to the tests that found them and are filed in your tracker only
after you approve the draft.

![Bugs with their tracker issues and tests](docs/images/bugs.png)

![A bug: steps to reproduce, actual and expected result, found by](docs/images/bug-detail.png)

**Knowledge you can audit.** Rules, pages and flows, each confirmed by a person, with its sources, its revisions and
the tests that cite it.

![The knowledge base](docs/images/knowledge.png)

![A knowledge item: a desktop window with its controls](docs/images/knowledge-detail.png)

**Sessions.** Work on a story, a bug or an exploration is one session: what was asked, which agents ran, what they
found, what you decided.

![A session with its timeline](docs/images/session.png)

**All your projects side by side.**

![Projects with tests, open executions and waiting approvals](docs/images/projects.png)

## See it on a real pull request

Evisay reviews a pull request against its story and posts one short comment — only what is wrong:

```markdown
## ❌ Needs QA or changes — RND-915
4 of 8 criteria met · 5 defects (4 criteria not met, 1 other) · 8 tests missing · 1 regression risk

### Since the last review
- Criterion 5 → fixed (`server.py:246`)

### Defects
**Criteria not met**
**4.** At most 3 pins, the 4th returns 400 — off by one: with 3 notes pinned, pinning a 4th returns 200 (`server.py:251`)
**Other**
**1.** PUT with `{"title": "   "}` returns 200 and saves an empty title; this commit removed the check (`server.py:253`)
```

Developers can answer in the thread. Evisay reads the replies on the next run — and even a reply from a trusted
teammate does not wave a finding away when the code says otherwise. See the review, the answered question and the
re-review after a fix on the [demo pull request](https://github.com/evisay/acme-notes-demo/pull/7).

Run it by hand ("check PR 45") or on every pull request in CI — GitHub Actions, Azure Pipelines or GitLab CI. The check is
advisory: it never blocks a merge. [PR check in CI →](docs/pr-check.md)

## Knowledge that does not rot

Most QA tools forget everything between sessions. Evisay treats product knowledge like code: sourced, reviewed,
versioned and checked.

- A story that changes behaviour gets a *planned* revision of the rule; it becomes current when the story ships.
- Every change is a new revision; nothing is overwritten.
- `evisay kb check` flags duplicates, contradictions, rules whose source has a newer version, and tests that cite
  retired rules — for a person to resolve.
- Parts of the app that changed are explored again.

[How knowledge grows →](docs/how-knowledge-grows.md)

## Works with your tools

| | |
|---|---|
| **Trackers** | Jira (Cloud, Server, Data Center), YouTrack, Azure Boards, GitLab issues, GitHub Issues — by API token or through the tracker's MCP server |
| **Apps under test** | Web apps (Playwright MCP or CLI); Electron and WebView2 apps; native macOS apps (Peekaboo); native Windows apps (FlaUI-MCP) |
| **Where apps run** | This computer, a VM with a Playwright server, a browser with a debugging port, a Docker container |
| **Code and pull requests** | GitHub, Azure Repos, GitLab (merge requests) |
| **CI** | GitHub Actions, Azure Pipelines, GitLab CI — hosted or self-hosted runners |
| **Test management** | Xray Cloud, TestRail, Allure TestOps, or another tool with an MCP server |
| **Knowledge sources** | Markdown, text, CSV, HTML and Word files; Confluence pages; YouTrack articles |
| **Database** | Built-in local PostgreSQL, or any PostgreSQL you run; verified `.evisay` backups you can move and merge |
| **Runs on** | macOS, Linux and Windows |

Details and what is coming: [Integrations](docs/integrations.md).

### GitHub Issues

Choose tracker `github` at install to read and write stories as GitHub issues.

- **Keys:** `owner/repo#12`, or `#12` when `tracker.default_repo` is set to `owner/repo`. Owner and repository are
  lower-cased. A number that is a pull request is not an issue: it goes to the PR check.
- **Settings:** `tracker.type github`, `tracker.base_url` (`https://github.com`, or your GitHub Enterprise Server
  host), `tracker.default_repo`, `tracker.token_alias github`; optional `tracker.repos`, `bugs.project`, `bugs.labels`,
  `bugs.type`.
- **Token:** `evisay secret set github` in your terminal, never in the chat. A fine-grained personal access token with
  **Issues: Read and write** (and **Pull requests: Read**) on the repository, or a classic token with `repo`.
- **MCP:** GitHub's own MCP server instead of a token; it reads its own token from the environment variable
  `GITHUB_PERSONAL_ACCESS_TOKEN` (or an `Authorization: Bearer <token>` header, or OAuth through `/mcp` on the remote
  server). The remote server also serves ghe.com; Enterprise Server needs the local one. `/evisay:setup` checks it against the
  verified map.
- **Approvals:** `evisay story comment` and `evisay story tag`, a write to an issue through GitHub's MCP server and
  one through `gh` need your approval for that issue in the main session
  (`evisay gate approve owner/repo#12 tracker_write`, recorded on the story's Evisay session); helper agents are
  refused. Filing a bug (`evisay bug create`) is the approved-draft path: bug triage shows you the draft first.
  `add_issue_comment` also posts pull request comments, so it is always an issue write.
- **Pull requests:** `evisay pr view` and `evisay pr diff` need `GITHUB_TOKEN` or `GH_TOKEN` in the environment, or
  `gh auth login`; the token stored with `evisay secret set github` is not used for them.

Known limits:

- A `gh` line that hides what `gh` runs or which issue it names is refused: rewrite it with literal arguments and
  `-R owner/repo`. Without `-R`, a bare issue number is read in `tracker.default_repo`; `gh` itself uses the working
  directory's repository. A refused line that is not about issues and runs gh with a script or a shell
  (`bash x.sh && gh pr list`) runs once the gh part is on its own line; some lines that only name gh (a script called
  `gh-release.sh`, `apt install gh`, text mentioning gh sent to a file) stay refused; run those in your own terminal.
  The gate reads commands as written and does not claim to stop a command built to hide `gh` from it, nor direct API
  calls with `curl`. The rules: [Integrations](docs/integrations.md#github-the-gh-command-line).
- Over MCP, `update_issue_comment`, `sub_issue_write` and the other tools that name a comment or a sub-issue instead of
  an issue are refused.
- The sprint and fix version are the issue's milestone. The status is Open (with the issue status name when GitHub
  returns one) or Closed with its reason. Projects boards and issue fields are not read.
  GitHub Enterprise Server served under a path prefix is not supported, and `*.ghe.com` is not covered (only GitHub's remote MCP server reaches it).
- Evidence files are not uploaded to GitHub; a bug's body names them. Labels, assignees, a milestone or a type that
  GitHub dropped for lack of push access are reported after the create.

## Quick start

In Claude Code:

```
/plugin marketplace add evisay/evisay
/plugin install evisay@evisay
```

Answer the install questions (your tracker, browser driver, test environments), start a new session, then say
"analyse <a story key>" — or, with no story at hand, "explore the app".

Tokens and passwords never go into the chat: you store them yourself in a terminal with `evisay secret set <alias>`,
and Evisay types them into login forms without showing them to the agent. Details: [Install](docs/install.md).

**Just want to try it?** The [Acme Notes example](examples/acme-notes/README.md) is a small runnable app with known
bugs, a half-done pull request and an answer key for grading what Evisay finds.

## Safe by default

- Exploration looks but never deletes, pays, sends or invites; it refuses production unless you open it, and stops
  after 20 minutes or 40 pages.
- Each role logs in once; Evisay reuses the saved session and never sees the password.
- Environment rules ("reserve dev1 first", "no runs 12:00–13:00") are kept by Evisay and checked before every run.
- The local UI never runs anything; it gives you the command to paste.

## Read more

- [Using Evisay](docs/using-evisay.md) — stories, tests, runs, bugs, exploration, the local UI
- [How knowledge grows](docs/how-knowledge-grows.md) — where Evisay's knowledge comes from and how it stays current
- [PR check in CI](docs/pr-check.md) — the GitHub Action, the Azure Pipelines and GitLab CI templates, triggers, replies and verdicts
- [Integrations](docs/integrations.md) — what Evisay works with today, and what is coming
- [Install](docs/install.md) — prerequisites, setup, tokens
- [Your data](docs/your-data.md) — where it lives, shared databases, backups, moving between machines
- [Develop](docs/develop.md) — run the tests, contribute
- [Roadmap](ROADMAP.md)

## Free, and fair source

Evisay is free to use, including at work. It is fair source under the
[Functional Source License 1.1, Apache 2.0 future license](LICENSE) (FSL-1.1-ALv2): use, modify and share it for any
purpose except offering a competing commercial product or service. Each release becomes Apache 2.0 two years after
it is published.

Something missing? [Open an issue](https://github.com/evisay/evisay/issues).
