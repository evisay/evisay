# Command reference

Every `evisay` command, by group. This page is generated from the commands themselves
(`python -m evisay.cli_reference > ../docs/cli.md`, from `plugin/`), so it always matches the installed version.

Most of the time you don't type these: you talk to Evisay in Claude Code and it runs them. They are here for when
you want to check or do something yourself. A few are yours only (switching databases, restore, delete, approvals):
a helper agent is refused them. `evisay <group> <command> --help` shows the same for one command in the terminal.

Every command prints one line of JSON: `{"ok": true, ...}` or `{"ok": false, "error": {...}}`.

## Groups

[anomaly](#anomaly) · [app](#app) · [area](#area) · [artifact](#artifact) · [backup](#backup) · [browser](#browser) · [bug](#bug) · [ci](#ci) · [config](#config) · [coverage](#coverage) · [credential](#credential) · [db](#db) · [dispatch](#dispatch) · [doctor](#doctor) · [env](#env) · [evidence](#evidence) · [execution](#execution) · [explore](#explore) · [export](#export) · [flag](#flag) · [frontier](#frontier) · [gate](#gate) · [import](#import) · [integrations](#integrations) · [kb](#kb) · [machine](#machine) · [mark](#mark) · [plan](#plan) · [pr](#pr) · [project](#project) · [question](#question) · [ref](#ref) · [report](#report) · [restore](#restore) · [review](#review) · [role](#role) · [route](#route) · [run](#run) · [secret](#secret) · [session](#session) · [set](#set) · [setup](#setup) · [source](#source) · [story](#story) · [system-integration](#system-integration) · [test](#test) · [tm](#tm) · [tmp](#tmp) · [trial](#trial) · [ui](#ui)

## anomaly

**`evisay anomaly bug <key> --bug <bug>`**  
Link an anomaly to the bug drafted or filed from it (user decision; main session only)

- `--bug`: the Evisay bug key, e.g. ACME-B3

**`evisay anomaly dismiss <key> --note <note>`**  
Dismiss an anomaly with the user's reason (user decision; main session only)

- `--note`: the user's reason

**`evisay anomaly list [--project <project>] [--status {open|dismissed|bug|all}] [--category {error|slow|security|other}] [--area <area>] [--exploration <exploration>] [--session <session>]`**  
List anomalies, most seen first (default: the open ones)

- `--project`: project key (default: active project)
- `--area`: an area key
- `--exploration`: an exploration id
- `--session`: a session key or story key: what was recorded in that session

**`evisay anomaly record --file <file> [--evidence <evidence> (repeatable)] [--session <session>] [--project <project>] [--agent-run <agent_run>]`**  
Record something odd seen in the app (JSON: category error|slow|security|other, title, detail, url, message, and optionally area, role, environment, numbers, repro, repeated, exploration_id, source_id). The same cause seen again in one exploration raises its count; secrets are masked before storing

- `--evidence`: an evidence id from `evisay evidence add` (repeatable)
- `--session`: the session this belongs to
- `--project`: project key (default: active project)
- `--agent-run`: the agent run this record comes from (subagents only)

**`evisay anomaly reopen <key>`**  
Take back a decision on an anomaly (user decision; main session only)

**`evisay anomaly show <key>`**  
Show an anomaly: what happened, where, its numbers, evidence and status

## app

**`evisay app add <name> --kind {web|desktop} [--driver <driver>] [--description <description>] --base-version <base_version> [--project <project>]`**  
Add an app (a web app or a desktop client) to the project

- `--project`: project key (default: active project)

**`evisay app list [--project <project>]`**  
Apps of the project (without any set: one app, web)

- `--project`: project key (default: active project)

**`evisay app remove <name> --base-version <base_version> [--project <project>]`**  
Remove an app (refused while test steps name it, and for the last app)

- `--project`: project key (default: active project)

**`evisay app set <name> [--driver <driver>] [--description <description>] --base-version <base_version> [--project <project>]`**  
Change an app's driver or description

- `--project`: project key (default: active project)

## area

**`evisay area accept <id> [--note <note>]`**  
Accept an area suggestion: adds the test to the area

**`evisay area confirm <key> --base-version <base_version>`**  
Confirm a proposed area (user decision)

**`evisay area dismiss <id> [--note <note>]`**  
Dismiss an area suggestion

**`evisay area list [--project <project>] [--status <status>] [--tree] [--include-retired]`**  
List areas (retired ones with --include-retired; --tree nests children under parents)

- `--project`: project key (default: active project)

**`evisay area merge <key> --into <into> --base-version <base_version>`**  
Merge an area into another: tests, pages, frontier and child areas move; the source retires

**`evisay area policy <key> --policy <policy> --base-version <base_version>`**  
Set an area's action policy: look | submit_safe | all (user decision)

**`evisay area propose <name> [--project <project>] [--description <description>] [--parent <parent>]`**  
Propose a feature area (a named part of the app)

- `--project`: project key (default: active project)

**`evisay area retire <key> --base-version <base_version>`**  
Retire an area with no live child areas; its tests stay in it

**`evisay area revise <key> --base-version <base_version> [--name <name>] [--description <description>] [--parent <parent>]`**  
New revision of an area (name, description, parent); its status stays as it is

**`evisay area show <key>`**  
Show an area

**`evisay area suggest <test> [<area>] [--new <new>] --reason <reason>`**  
Suggest that a test belongs in an area (existing key, or --new NAME); a person decides

**`evisay area suggestions [--project <project>] [--status {open|accepted|dismissed|all}]`**  
List area suggestions (default: open)

- `--project`: project key (default: active project)

## artifact

**`evisay artifact approve <key> --version <version> [--note <note>]`**  
Approve a version (main session only); an earlier approved one is superseded

**`evisay artifact export <key> [--version <version>] [--out <out>]`**  
Export an artifact version as Markdown, with its references

- `--out`: folder to write to (default ~/.evisay/exports/)

**`evisay artifact history <key>`**  
Every version of an artifact

**`evisay artifact import-drafts [--project <project>] [--assign <assign> (repeatable)] [--skip <skip> (repeatable)] [--dry-run]`**  
Import PR comment drafts from the temp folder as pr_check artifacts

- `--project`: project key (default: active project)
- `--assign`: FILE=owner/name#n, repeatable
- `--skip`: a draft file name to ignore from now on, repeatable

**`evisay artifact list [--project <project>] [--session <session>] [--kind <kind>]`**  
Artifacts of a project, optionally of one session or kind

- `--project`: project key (default: active project)

**`evisay artifact posted <key> --version <version> --file <file> --target <target> [--url <url>]`**  
Record that a version was posted; the file must be that version's text exactly

- `--target`: owner/name#n or a tracker key

**`evisay artifact save [--project <project>] [--session <session>] [--kind <kind>] [--artifact <artifact>] [--title <title>] --file <file> [--data <data>] [--ref <ref> (repeatable)] [--agent-run <agent_run>]`**  
Save a document: a new artifact (--session and --kind) or a new version (--artifact KEY); the same content again saves nothing

- `--project`: project key (default: active project)
- `--title`: required for a new artifact; a new version keeps the latest title by default
- `--file`: Markdown body ('-' for stdin)
- `--data`: a JSON file, or inline JSON starting with { (an object: structured data, e.g. findings)
- `--ref`: kind:id[@version][#step][:rel], repeatable
- `--agent-run`: agent run id

**`evisay artifact show <key> [--version <version>]`**  
Show an artifact's newest (or a given) version

## backup

**`evisay backup [--project <project> (repeatable)] [--all] --out <out> [--allow-missing-evidence] [--force] [--redact-secrets]`**  
Export whole projects (--project KEY, repeatable, or --all) into a .evisay bundle: their rows, the users they reference (name and email only), and their evidence bytes. Refs and rows that point outside the chosen projects are left out and counted. Refused when a stored secret value (not a login name) appears in any row, unless --redact-secrets replaces each one in the bundle. Main session only.

- `--project`: project key; repeat for several
- `--all`: every project in the database
- `--out`: the bundle file to write, e.g. acme.evisay
- `--allow-missing-evidence`: back up even though some evidence rows have no bytes anywhere
- `--force`: overwrite --out if it already exists
- `--redact-secrets`: write each stored secret value found in a row as [redacted secret] instead of refusing; the database is not changed, and the manifest counts what was redacted per column

## browser

**`evisay browser close --session <session>`**  
Close a session Evisay opened, or detach from one it attached to

**`evisay browser open --session <session> --env <env> [--app <app>] [--headed] [--project <project>]`**  
Open the Playwright CLI session for an app of an environment, on your machine for it

- `--project`: project key (default: active project)

## bug

**`evisay bug create [<key>] [--file <file>] [--project <project>] [--agent-run <agent_run>]`**  
File an approved bug in the tracker (main session only): a saved draft by its key, or a JSON draft file; Evisay keeps it with the tracker key

- `<key>`: a saved draft, e.g. ACME-B3
- `--project`: project key (default: active project)
- `--agent-run`: the agent run this record comes from (subagents only)

**`evisay bug dismiss <key> [--note <note>]`**  
Dismiss a bug draft (not a bug after all)

**`evisay bug draft --file <file> [--project <project>] [--agent-run <agent_run>]`**  
Save a bug draft (JSON: summary, description, runs, tests, and for filing: project, fields, links, attachments); it waits for the user

- `--project`: project key (default: active project)
- `--agent-run`: the agent run this record comes from (subagents only)

**`evisay bug fields [--type <type>] [--project <project>]`**  
Fields of the tracker's bug type (required ones and allowed values) to fill before creating a bug

- `--type`: issue type name (default: the tracker's bug type, Bug)
- `--project`: project key (default: active project)

**`evisay bug import [--dry-run] [--project <project>]`**  
Keep bugs filed before Evisay kept them: fetched tracker issues that name the tests that found them ('Found by ACME-T5'); --dry-run lists them without saving

- `--project`: project key (default: active project)

**`evisay bug link [<key>] --tracker-key <tracker_key> [--summary <summary>] [--run <run> (repeatable)] [--test <test> (repeatable)] [--project <project>] [--agent-run <agent_run>]`**  
Record a tracker issue filed another way (by hand, or through the tracker's MCP): for a saved draft, or as a new bug with --summary and the runs and tests it came from

- `--project`: project key (default: active project)
- `--agent-run`: the agent run this record comes from (subagents only)

**`evisay bug list [--status <status>] [--test <test>] [--run <run>] [--project <project>]`**  
List bugs (newest first), by status, test or run

- `--project`: project key (default: active project)

**`evisay bug show <key>`**  
Show a bug: its text, status, tracker issue, runs and tests

**`evisay bug update <key> --file <file>`**  
Change a bug draft from a JSON file (any of the draft's fields; runs and tests are added)

## ci

**`evisay ci cleanup`**  
Stop the throwaway local database this CI run started (for self-hosted runners, where the machine outlives the job). Does nothing when none is running.

**`evisay ci outdated --repo <repo> --pr <pr>`**  
Mark the PR's Evisay review outdated after new commits: its reviewed line gets the commit count and the 'Evisay verdict' status turns pending. Reads GITHUB_TOKEN. No database, no AI.

- `--repo`: OWNER/NAME of the repository
- `--pr`: pull request number

**`evisay ci prepare --workspace <workspace> --repo <repo> --pr <pr> --head-sha <head_sha> [--host {azure|gitlab|github}] [--host-url <host_url>]`**  
Make Evisay ready for a headless CI run: use the shared database when EVISAY_DATABASE_URL is usable for the project, else a throwaway local one; set the project, tracker and code checkout from the CLAUDE_PLUGIN_OPTION_* variables; write the CI state file.

- `--workspace`: the checked-out repository folder
- `--repo`: OWNER/NAME of the repository
- `--pr`: pull request number
- `--head-sha`: the pull request's head commit
- `--host`: the code host of the repository
- `--host-url`: the code host's organization or collection URL (Azure: $(System.CollectionUri)); not used for GitHub

**`evisay ci publish --out <out> [--failure <failure>] [--host-url <host_url>]`**  
Post the PR check artifact from this CI run as the pull request's one Evisay comment (edited in place), and write the posted Markdown into --out. Reads the code host's token variable (GitHub: GITHUB_TOKEN, else GH_TOKEN). Never fails because of Evisay or Claude: without an artifact from this run it posts a 'could not complete' comment.

- `--out`: folder for pr-check.md and pr-check-artifact.md
- `--failure`: why the run did not produce a PR check, for the 'could not complete' comment
- `--host-url`: the code host's organization or collection URL, when the CI state has none (Azure: $(System.CollectionUri))

**`evisay ci react --repo <repo> --comment-id <comment_id> --kind {conversation|inline}`**  
Put an eyes reaction on the comment that started the PR check. Reads GITHUB_TOKEN.

- `--repo`: OWNER/NAME of the repository
- `--comment-id`: the comment's id
- `--kind`: a conversation comment or an inline review comment

**`evisay ci resolve --event-path <event_path> [--event-name <event_name>] [--no-api-key] [--github-output <github_output>]`**  
Decide what the PR check action does for this GitHub event: mode review, outdated or skip (with the reason), the PR, its head and the triggering comment. Holds the whole gate: drafts, forks, bots, Evisay's own comments, the trigger (/evisay review, evisay:, a quote of Evisay's comment) and the commenter's write access. Reads GITHUB_TOKEN for comment events.

- `--event-path`: the event JSON ($GITHUB_EVENT_PATH)
- `--event-name`: the event name; default $GITHUB_EVENT_NAME
- `--no-api-key`: there is no Anthropic API key: a review becomes a skip
- `--github-output`: also append the fields as name=value lines to this file ($GITHUB_OUTPUT)

## config

**`evisay config set <key> <value>`**  
Set a per-user setting (e.g. user.name, browser_driver)

**`evisay config show`**  
Show the effective per-user configuration

## coverage

**`evisay coverage area <key>`**  
Every inventoried control and option of an area, with the tests that mention it

## credential

**`evisay credential add <alias> --type {login|login_totp|api_token|api_key|oauth_client|other} [--description <description>] [--purpose <purpose>] [--field <field> (repeatable)] [--project <project>]`**  
Register a credential alias (metadata only; set values with `evisay secret set`)

- `--project`: project key (default: active project)

**`evisay credential list [--project <project>]`**  
List credential aliases and which fields are set on this machine

- `--project`: project key (default: active project)

**`evisay credential remove <alias> [--project <project>]`**  
Remove a credential alias (local secret values stay)

- `--project`: project key (default: active project)

## db

**`evisay db status`**  
Show which database Evisay uses: mode, redacted address, server and schema versions, projects, size and evidence blob bytes. Never prints a password.

**`evisay db use {local|remote|previous} [--url <url>] [--allow-missing-evidence]`**  
Switch the database to local, remote (--url) or previous after checking the target (reachable, PostgreSQL 14 or newer, schema not newer than this Evisay, can create a temp table). Data is never moved or merged; there is no fallback to the other database. Switching to a remote first copies cached evidence into the current database.

- `--url`: the remote PostgreSQL connection string (required for remote)
- `--allow-missing-evidence`: switch to a remote even though some evidence rows have no bytes anywhere

## dispatch

**`evisay dispatch abort [<agent_run_id>] [--project <project>]`**  
Abort an agent run by id (with no id: only list the stale runs)

- `--project`: project key (default: active project)

**`evisay dispatch bind <agent_run_id>`**  
Show the agent run bound to this subagent (its first command)

**`evisay dispatch done <agent> [<key>] [--project <project>]`**  
Mark an agent run done after the subagent returned (id, or legacy: agent key)

- `--project`: project key (default: active project)

**`evisay dispatch list [--project <project>] [--status <status>]`**  
List the project's agent runs

- `--project`: project key (default: active project)

**`evisay dispatch start <agent> <key> [--project <project>] [--mode <mode>] [--param <param> (repeatable)]`**  
Record a new agent run and build the subagent prompt for it

- `--project`: project key (default: active project)

**`evisay dispatch status [--project <project>]`**  
List the running agents of the project, with stale ones flagged

- `--project`: project key (default: active project)

## doctor

**`evisay doctor imports`**  
Drop the staging schemas (evisay_import_*) that bundle imports left behind more than an hour ago, and list them. Never touches project data or a staging schema an import may still be using.

## env

**`evisay env app-set <env> <app> [--url <url>] [--build <build>] [--server <server>] --base-version <base_version> [--project <project>]`**  
Set an app's address in an environment: --url for a web app, --build (and --server) for a desktop app

- `--project`: project key (default: active project)

**`evisay env checkin <env> --done <done> (repeatable) [--project <project>]`**  
Record before rules of an environment as carried out (lasts 12 hours)

- `--project`: project key (default: active project)

**`evisay env checkout <env> [--undone <undone> (repeatable)] [--project <project>]`**  
Record undo steps as carried out; lists those still pending

- `--project`: project key (default: active project)

**`evisay env rule-add <env> --id <id> --when {before|while} --do <do> [--undo <undo>] [--ci {auto}] [--kind {explore|run|trial} (repeatable)] [--area <area> (repeatable)] [--role <role> (repeatable)] [--local] [--base-version <base_version>] [--project <project>]`**  
Add a rule to an environment (--local: only you; --base-version: the team)

- `--project`: project key (default: active project)

**`evisay env rule-remove <env> <id> [--local] [--base-version <base_version>] [--project <project>]`**  
Remove a rule from an environment (--local or --base-version as when added)

- `--project`: project key (default: active project)

**`evisay env rules <env> [--kind {explore|run|trial}] [--area <area> (repeatable)] [--role <role> (repeatable)] [--project <project>]`**  
The rules of an environment that apply to this work: before steps in order, while rules

- `--project`: project key (default: active project)

**`evisay env show <env> [--project <project>]`**  
An environment: its url and each app's address

- `--project`: project key (default: active project)

**`evisay env status [--all] [--project <project>]`**  
Environments you are checked in to, with undo steps still pending

- `--all`: every project, not only the active one
- `--project`: project key (default: active project)

## evidence

**`evisay evidence add <file> --label <label> [--kind <kind>] [--project <project>] [--agent-run <agent_run>] [--id-only]`**  
Store a file as evidence that belongs to no run (e.g. an explorer screenshot); link it with `question open --evidence`.

- `--project`: project key (default: active project)
- `--agent-run`: the agent run this evidence comes from (subagents only)
- `--id-only`: print only the evidence id (for `E=$(evisay evidence add …)`)

**`evisay evidence attach <run_id> [<file>] [--step <step>] [--kind <kind>] [--label <label>] [--network]`**  
Attach an unattached file from a finished run's tmp folder (see evidence sweep), or --network to redact and attach its raw network files. Marked as attached after the run.

- `--step`: step number; default: from a step-NN file name
- `--network`: attach the run's net/ folder as redacted network evidence

**`evisay evidence sweep [--project <project>] [--run <run>]`**  
List files in run tmp folders that were never attached as evidence. Files are listed only: nothing is read for display, copied or deleted; attaching comes later.

- `--project`: only runs of this project
- `--run`: only this run id

**`evisay evidence sync [--project <project>]`**  
Copy evidence bytes held only in this machine's cache into the database; lists what is lost.

- `--project`: project key (default: active project)

## execution

**`evisay execution cancel <key> --reason <reason>`**  
Cancel an open execution, saying why (items not run stay not_run)

**`evisay execution finish <key>`**  
Finish an execution (items not run stay not_run)

**`evisay execution list [--plan <plan>] [--status {open|finished}] [--project <project>]`**  
List the project's executions, newest first

- `--project`: project key (default: active project)

**`evisay execution reopen <key>`**  
Open a finished or cancelled execution again, to record more runs

**`evisay execution rerun <key> [--not-run] [--tests <tests>…] [--env <env>] [--title <title>]`**  
Rerun part of an execution's round as a sub-execution of its top-level execution (failed and blocked by default; it needs its own `execution` gate)

- `--not-run`: rerun the tests still not run
- `--tests`: rerun these tests of the round

**`evisay execution show <key>`**  
Show an execution: its items, each with verdict and runs

**`evisay execution start <keys>… --env <env> [--title <title>] [--project <project>]`**  
Start an execution from tests, sets and plans (pins approved versions; the user then approves the `execution` gate on its key)

- `--project`: project key (default: active project)

## explore

**`evisay explore approve <exploration_id> [--note <note>]`**  
Approve an exploration (user decision; gate explore)

**`evisay explore finish <exploration_id> [--counts <counts>] [--unchecked {console|network|timing} (repeatable)]`**  
Finish an exploration with its counts (JSON object)

- `--unchecked`: a check the driver could not make (repeatable); recorded so that silence is not read as clean

**`evisay explore start [--project <project>] --env <env> --role <role> (repeatable) [--area <area> (repeatable)] [--minutes <minutes>] [--entries <entries>] [--goal <goal>] [--story <story>]`**  
Start an exploration (awaits the user's approval)

- `--project`: project key (default: active project)
- `--goal`: what the user wants learned, in their words
- `--story`: run inside this story's session (without it: a survey with a session of its own)

**`evisay explore status <exploration_id>`**  
Show an exploration and its remaining budget

## export

**`evisay export md {artifact|run|execution|questions|session|source|test|tests|tests-doc} [<ref>] [--version <version>] [--out <out>] [--project <project>] [--area <area>] [--with-evidence]`**  
Export a document as Markdown (kind: artifact, run, execution, questions, session, test, tests). Secrets are masked and listed

- `<ref>`: artifact/test/execution/session key, or run id; for `tests` a session key
- `--version`: artifact or test version (default: newest, for a test the newest approved)
- `--out`: folder to write to (default ~/.evisay/exports/)
- `--project`: tests: every test of this project, written to <out>/<project>/tests/
- `--area`: tests: the tests of this area
- `--with-evidence`: copy a run's screenshots to assets/ and link them

## flag

**`evisay flag list [<flag>] [--project <project>]`**  
The latest state of each flag per environment

- `--project`: project key (default: active project)

**`evisay flag set <flag> {on|off|partial} [--project <project>] [--env <env>] [--note <note>] [--observed-run <observed_run>] [--agent-run <agent_run>]`**  
Record a feature flag's state in an environment (declared, or observed in a run)

- `--project`: project key (default: active project)
- `--env`: the environment (taken from --observed-run when given)
- `--note`: what you know about it
- `--observed-run`: the run that showed this state: it is the evidence
- `--agent-run`: agent run id (subagents only): the evidence run must be in its session

## frontier

**`evisay frontier add <exploration_id> <locator> [--title <title>] [--area <area>]`**  
Add a place to explore (a URL or a named state); outside the scope it is off_limits

**`evisay frontier claim <exploration_id> [--limit <limit>] [--area <area> (repeatable)]`**  
Claim the next places to explore for an approved exploration (--area: only in these areas and their sub-areas)

**`evisay frontier exclude <entry_id> --reason <reason>`**  
Never explore this place again (user decision)

**`evisay frontier list [--project <project>] [--area <area>] [--status <status>]`**  
List places to explore with their status

- `--project`: project key (default: active project)

**`evisay frontier mark <entry_id> --exploration <exploration> [--source <source> (repeatable)]`**  
Mark a claimed place explored, linking the observation sources recorded there

**`evisay frontier stale <area>`**  
Mark an area's explored places for re-exploration

## gate

**`evisay gate approve <key> <gate> [--project <project>] [--note <note>]`**  
Record the user's approval of a gate (main session only)

- `--project`: project key (default: active project)

**`evisay gate clear <key> <gate> [--project <project>]`**  
Withdraw a gate approval

- `--project`: project key (default: active project)

**`evisay gate status <key> [--project <project>]`**  
Approved gates for a session

- `--project`: project key (default: active project)

## import

**`evisay import [<file>] [--from {local|previous}] [--into-project <into_project>] [--map <SRC=DST> (repeatable)] [--dry-run] [--decisions <decisions>]`**  
Merge projects from a .evisay bundle, or straight from the other configured database (--from local|previous), into this database without overwriting anything: new rows are added, differing rows are conflicts you decide (--decisions FILE, naming the bundle's sha256), keys that clash are renumbered with an alias. Each source project goes in with --map SRC=DST (DST an existing project key, or 'new'; repeatable, several sources may share a DST) or, for a bundle of one project, --into-project KEY. --dry-run shows the plan and saves it as an import_preview artifact. Archives the source project afterwards: in this database when the file's project also lives here (a same-database merge), in the source database with --from. Main session only.

- `<file>`: the bundle file; or use --from
- `--from`: import from the database `db use local|previous` would switch to (it is not switched to)
- `--into-project`: the existing project a one-project bundle goes into
- `--map`: where a source project goes: an existing project key or 'new'; repeat per project
- `--dry-run`: plan and report, change nothing but the preview artifact
- `--decisions`: a JSON file of conflict decisions (keep_target|take_incoming)

## integrations

**`evisay integrations compare [--category <category>] --server <server> --tools-file <tools_file>`**  
Compare a connected server's tool names with the catalog entry's verified map (--tools-file: JSON list of tool names or {name, ...} objects); a difference means mapping it the Other way

- `--category`: integration category (test_management or trackers)
- `--server`: the catalog server id, e.g. azure-devops-mcp

**`evisay integrations detect [--category <category>]`**  
List the known MCP servers configured in Claude Code, with their capabilities

- `--category`: integration category (test_management or trackers)

**`evisay integrations map-other [--category <category>] --server <server> --tools-file <tools_file>`**  
Propose how an unlisted MCP server's tools map to the contract (--tools-file: JSON list of tool names or {name, inputSchema} objects; for trackers also their annotations)

- `--category`: integration category (test_management or trackers)

**`evisay integrations save-custom [--category <category>] --tool <tool> --server <server> --mapping <mapping> [--read-tools <read_tools>] [--unverified <unverified>] [--verified <verified>] [--read-actions <read_actions>] [--key-args <key_args>] [--create-tools <create_tools>] [--scope-tools <scope_tools>] [--action-args <action_args>] [--tools-file <tools_file>]`**  
Save an approved Other-server mapping in the local Evisay config (never in the shared project)

- `--category`: integration category (test_management or trackers)
- `--tool`: the tool it serves: xray-cloud, testrail, allure-testops or a tool outside the catalog (qase); for trackers azure (the trackers with a catalog map; Jira and YouTrack keep their own rules)
- `--mapping`: JSON {operation: tool name}
- `--read-tools`: JSON list of tools that only read
- `--unverified`: JSON list of mapped operations that are not verified
- `--verified`: JSON list of evidence operations (upload_results_file, attach_evidence) whose schema was confirmed to take a file path; evidence operations are unverified otherwise
- `--read-actions`: trackers: JSON {tool: [actions that only read]}
- `--key-args`: trackers: JSON {tool: [work item id argument paths]}
- `--create-tools`: trackers: JSON {tool: [creating actions]} ([] for every action)
- `--scope-tools`: trackers: JSON list of writes that are not tracker writes
- `--action-args`: trackers: JSON {tool: argument that holds the action} (default: action)
- `--tools-file`: trackers: the server's tool list (as for compare); refused when it matches a verified map, which needs no custom mapping

## kb

**`evisay kb accept <item> --version <version> [--note <note>] [--planned]`**  
Accept a pending proposal as the new confirmed knowledge (user approval required)

- `--planned`: approve a planned revision without making it current yet

**`evisay kb activate <item> --version <version> [--note <note>]`**  
Make an approved planned revision current, because its story shipped (user approval required)

**`evisay kb article <id> [--project <project>] [--children]`**  
Store a tracker knowledge base article (YouTrack article or Confluence page id/URL) as a source; --children adds its sub-articles

- `--project`: project key (default: active project)

**`evisay kb check [--project <project>] [--session <session>] [--agent-run <agent_run>]`**  
Look for duplicate, contradicted and outdated knowledge; saves a kb_check artifact when a session is known

- `--project`: project key (default: active project)
- `--session`: the session (key or story) to save the check in
- `--agent-run`: the agent run this check comes from (subagents only)

**`evisay kb confirm <item> --base-version <base_version>`**  
Confirm a knowledge item (user approval required)

**`evisay kb dispute <item> --base-version <base_version>`**  
Mark a knowledge item disputed

**`evisay kb history <item>`**  
All revisions of a knowledge item

**`evisay kb import <dir> [--project <project>]`**  
Import a Markdown KB tree (<category>/...md) as proposed knowledge

- `--project`: project key (default: active project)

**`evisay kb ingest <path> [--project <project>] [--title <title>] [--origin <origin>]`**  
Store a document (Markdown, text, CSV, HTML, Word) as a source; a folder ingests every one in it

- `--project`: project key (default: active project)

**`evisay kb list [--project <project>] [--type <type>] [--status <status>] [--area <area>] [--for-story <KEY>]`**  
List current knowledge

- `--project`: project key (default: active project)
- `--for-story`: show the knowledge planned and approved for this story in place of current

**`evisay kb proposals <item>`**  
Proposals waiting for a decision on a knowledge item, oldest first

**`evisay kb propose [--project <project>] --type <type> --title <title> --body-file <body_file> [--cite <SOURCE_ID::QUOTE> (repeatable)] [--area <area>] [--structured-file <structured_file>] [--agent-run <agent_run>] [--basis <basis>] [--session <session>] [--derived-from <REF> (repeatable)] [--integration <NAME>]`**  
Propose a knowledge item (status proposed)

- `--project`: project key (default: active project)
- `--cite`: exact quote from a source; repeatable
- `--agent-run`: the agent run this record comes from (subagents only)
- `--basis`: how it is known: documented, answered, observed or inferred (default: from the citations)
- `--session`: the session (key or story) this knowledge came from
- `--derived-from`: what it was derived from, e.g. artifact:ACME-D1; repeatable
- `--integration`: the System Integration this rule is about: what to check in the system it hands work to (none: unlink)

**`evisay kb reject <item> --version <version> --reason <reason>`**  
Reject a pending proposal, with the reason

**`evisay kb retire <item> [--into <ITEM>] --note <note>`**  
Retire a knowledge item (it leaves current knowledge; its history stays); --into names the item that replaces it

- `--into`: the knowledge item that replaces it
- `--note`: why it is retired

**`evisay kb revise <item> --base-version <base_version> [--title <title>] [--body-file <body_file>] [--cite <SOURCE_ID::QUOTE> (repeatable)] [--area <area>] [--structured-file <structured_file>] [--agent-run <agent_run>] [--basis <basis>] [--session <session>] [--derived-from <REF> (repeatable)] [--planned-for <KEY>] [--planned-when <planned_when>] [--flag <flag>] [--planned-removal] [--integration <NAME>]`**  
Create a new revision of a knowledge item

- `--cite`: exact quote from a source; repeatable
- `--agent-run`: the agent run this record comes from (subagents only)
- `--basis`: how it is known: documented, answered, observed or inferred (default: from the citations)
- `--session`: the session (key or story) this knowledge came from
- `--derived-from`: what it was derived from, e.g. artifact:ACME-D1; repeatable
- `--planned-for`: the story this change is planned for (not shipped yet)
- `--planned-when`: when it applies: a flag or a fix version
- `--flag`: the feature flag it is behind
- `--planned-removal`: the story removes this rule
- `--integration`: the System Integration this rule is about: what to check in the system it hands work to (none: unlink)

**`evisay kb search <query> [--project <project>] [--limit <limit>]`**  
Full-text search over sources and current knowledge

- `--project`: project key (default: active project)

**`evisay kb unretire <item>`**  
Bring a retired knowledge item back

## machine

**`evisay machine add <name> --kind <kind> [--endpoint <endpoint>] [--image <image>] [--network <network>] [--port <port>] [--host <host>] [--via {rdp|vnc}]`**  
Add a machine: a Playwright server or browser in a VM (playwright-server, cdp), a Docker image, a remote screen (screen) or a runner

- `--port`: docker: the host port of its Playwright server (default 3000)

**`evisay machine list`**  
Your machines (local config): `local` and those you added

**`evisay machine remove <name>`**  
Remove one of your machines (refused while an app uses it)

**`evisay machine start <name>`**  
Start a docker machine's Playwright server (browser open also starts it)

**`evisay machine stop <name>`**  
Stop a docker machine's container

**`evisay machine use <name> --env <env> --app <app> [--project <project>]`**  
Run an app of an environment on one of your machines (local resets)

- `--project`: project key (default: active project)

## mark

**`evisay mark add {knowledge|test} <a> <b> [--project <project>] --note <note>`**  
Mark two items as possible duplicates (user decision)

- `<a>`: knowledge item id, or test key
- `<b>`: knowledge item id, or test key
- `--project`: project key (default: active project)
- `--note`: why they look alike

**`evisay mark close <id> --note <note>`**  
Close a mark that was dealt with by other means (user decision)

- `--note`: what was done

**`evisay mark dismiss <id> --note <note>`**  
Dismiss a mark: not the same, or no conflict; the pair is never raised again (user decision)

- `--note`: why

**`evisay mark list [--project <project>] [--label {possible_duplicate|possible_contradiction}] [--status {open|dismissed|closed}] [--kind {knowledge|test}]`**  
List pair marks (possible duplicates and contradictions); open ones by default

- `--project`: project key (default: active project)

**`evisay mark relabel <id> --contradiction [--reason <reason>] [--reason-file <reason_file>] [--agent-run <agent_run>]`**  
Relabel a mark as a possible contradiction, with the reason

- `--contradiction`: the pair conflicts rather than repeats
- `--reason`: how the two conflict, quoting both rules
- `--reason-file`: read the reason from a UTF-8 file instead (safe for quotes and $ signs)
- `--agent-run`: agent run id (subagents only)

**`evisay mark show <id>`**  
Show one pair mark

## plan

**`evisay plan add <plan_key> <keys>…`**  
Add tests to a plan (a set key adds a copy of its current tests)

**`evisay plan archive <plan_key>`**  
Archive a plan (it leaves the list; history stays)

**`evisay plan create --name <name> [--description <description>] [--link <link> (repeatable)] [--project <project>]`**  
Create a test plan (tests, optionally linked to stories or bugs)

- `--link`: KEY[:story|bug|other], repeatable
- `--project`: project key (default: active project)

**`evisay plan history <plan_key>`**  
The plan's rounds, newest first, with each test's first and final verdict

**`evisay plan link <plan_key> <key> [--kind {story|bug|other}]`**  
Link a plan to a story or bug key

**`evisay plan list [--project <project>]`**  
List the project's unarchived plans

- `--project`: project key (default: active project)

**`evisay plan remove <plan_key> <keys>…`**  
Remove tests from a plan

**`evisay plan rename <plan_key> --name <name> [--description <description>]`**  
Rename a plan (the description stays unless --description is given)

**`evisay plan show <plan_key>`**  
Show a plan, its resolved tests and where it stands (each test's final verdict in the latest round that had it)

**`evisay plan unlink <plan_key> <key>`**  
Remove a link from a plan

## pr

**`evisay pr diff [<ref>] [--repo <repo>] [--number <number>] [--host <host>]`**  
Print a pull request's (or a GitLab merge request's) unified diff as plain text. Same reference and token rules as `pr view`.

- `<ref>`: a pull request URL or owner/name#n (omit it to give --repo and --number)
- `--repo`: the repository on its code host (OWNER/NAME on GitHub)
- `--number`: the pull request number
- `--host`: the code host type (default: github)

**`evisay pr discussion --repo <repo> --pr <pr> --out <out> [--on-reply {keep|accept|accept-from}] [--accept-from <accept_from>] [--authors {collaborators|all}] [--host {github|azure|gitlab}] [--host-url <host_url>]`**  
Write the pull request's discussion (comments, reviews, the previous Evisay review) to --out as Markdown, each comment tagged trusted or untrusted by code. Token: GITHUB_TOKEN, GH_TOKEN, else `gh auth token`.

- `--repo`: OWNER/NAME of the repository
- `--pr`: pull request number
- `--out`: file to write
- `--on-reply`: whose replies may answer earlier findings: nobody (keep), anyone with write access (accept), or only --accept-from
- `--accept-from`: comma-separated logins and team:ORG/SLUG entries
- `--authors`: whose comment text is shown: collaborators (OWNER, MEMBER, COLLABORATOR; anyone else's body is withheld, the header kept) or all
- `--host`: the code host (default: github). Azure Repos: --repo is PROJECT/REPO; the organization URL is --host-url, else the project's settings or this CI run's; the token is SYSTEM_ACCESSTOKEN or EVISAY_AZURE_TOKEN in CI, else the configured alias. GitLab: --repo is the project path (group/project); the instance URL is --host-url, else the project's settings or this CI run's; the token is EVISAY_GITLAB_TOKEN in CI, else the configured alias
- `--host-url`: the Azure DevOps organization or collection URL, or the GitLab instance URL

**`evisay pr post --repo <repo> --pr <pr> --artifact <artifact> [--version <version>]`**  
Post an artifact version as the pull request's one Evisay comment (edited in place, with the findings block and the verdict check), the same path CI uses. Token: GITHUB_TOKEN, GH_TOKEN, else `gh auth token`.

- `--repo`: OWNER/NAME of the repository
- `--pr`: pull request number
- `--artifact`: the pr_check artifact key
- `--version`: the version to post (default: the newest)

**`evisay pr view [<ref>] [--repo <repo>] [--number <number>] [--host <host>]`**  
Show a pull request as JSON under `gh pr view --json` field names (number, title, body, url, state, isDraft, baseRefName, headRefName, baseRefOid, headRefOid, files, commits). With a URL the API is that URL's host; otherwise the project's code_hosts.github.base_url, else github.com. Token: GITHUB_TOKEN, GH_TOKEN, else `gh auth token`. Azure Repos and GitLab merge requests read the same way (--host azure|gitlab; GitLab: group/project!n or a merge request URL on the configured GitLab host, gitlab.com when none is configured).

- `<ref>`: a pull request URL or owner/name#n (omit it to give --repo and --number)
- `--repo`: the repository on its code host (OWNER/NAME on GitHub)
- `--number`: the pull request number
- `--host`: the code host type (default: github)

## project

**`evisay project archive <key> --note <note>`**  
Make a project read-only for everyone; reads and backup still work (user decision, main session only)

- `--note`: why it is archived (shown in every refusal)

**`evisay project create <key> --name <name>`**  
Create a project

**`evisay project delete <key> --confirm <confirm> [--no-backup]`**  
Delete a project and everything in it (user decision, main session only). A backup is written to ~/.evisay/backups first (restore it with evisay restore); on a shared database it is gone for everyone

- `--confirm`: the project key again
- `--no-backup`: skip the backup written before deleting

**`evisay project list [--archived]`**  
List projects (archived ones only with --archived)

- `--archived`: include archived projects

**`evisay project reset <key> --exploration [--yes]`**  
Forget what exploration produced (areas, places visited, app-map knowledge, story-less tests and their runs). Without --yes it only shows what would be deleted.

- `--yes`: really delete (user decision, main session only)

**`evisay project set <key> <path> <value> --base-version <base_version>`**  
Set a project setting, e.g. tracker.base_url or browser_driver

**`evisay project show [<key>]`**  
Show a project (default: active project)

**`evisay project unarchive <key>`**  
Make an archived project writable again (user decision, main session only)

**`evisay project use <key>`**  
Make a project the active one

## question

**`evisay question link <id> --session <session>`**  
Place a question that has no session in a session, so its session page lists it

- `--session`: a session key or story, e.g. ACME-W3

**`evisay question list [--project <project>] [--all]`**  
List open questions (--all for every question)

- `--project`: project key (default: active project)

**`evisay question open <text> [--project <project>] [--source <source> (repeatable)] [--knowledge <knowledge> (repeatable)] [--ref <ref> (repeatable)] [--evidence <evidence> (repeatable)] [--agent-run <agent_run>] [--session <session>]`**  
Open a question about a discrepancy or unknown

- `--project`: project key (default: active project)
- `--ref`: kind:id[@version][#step][:rel] (repeatable; rel defaults to about)
- `--evidence`: evidence id to link (repeatable)
- `--agent-run`: the agent run this record comes from (subagents only)
- `--session`: the session (key or story) the question belongs to; an agent run's own session wins

**`evisay question resolve <id> --resolution <resolution> [--revision <revision>]`**  
Resolve a question, optionally linking the knowledge revision that answers it

## ref

**`evisay ref add <from_> <rel> <to> [--project <project>] [--note <note>]`**  
Link two records: FROM REL TO, each kind:id[@version][#step] (ids or keys like ACME-T3)

- `--project`: project key (default: active project)

**`evisay ref check [--project <project>]`**  
List refs whose target no longer exists

- `--project`: project key (default: active project)

**`evisay ref list <kind> <id> [--project <project>] [--direction {from|to|both}]`**  
Links of a record, from the refs table and the older link tables

- `--project`: project key (default: active project)

## report

**`evisay report area <key> [--open]`**  
Write a local HTML report of an area: tests, runs, evidence, coverage and open questions

- `--open`: open it in the browser

**`evisay report run <key> [--open]`**  
Write a local HTML report of one run with its evidence

- `--open`: open it in the browser

**`evisay report story <key> [--open]`**  
Write a local HTML report of a story's tests, runs and evidence

- `--open`: open it in the browser

**`evisay report test <key> [--open]`**  
Write a local HTML report of one test with all its runs

- `--open`: open it in the browser

## restore

**`evisay restore <file> [--dry-run] [--replace-project <replace_project>] [--confirm <confirm>]`**  
Load a .evisay bundle into this database in one transaction, verified against its manifest (row counts and evidence hashes) and rolled back on any mismatch. Refused when a bundled project already exists here, unless it is the one named by --replace-project KEY and confirmed with --confirm KEY. Other projects are never touched. --dry-run reports what would happen. Main session only.

- `<file>`: the bundle file, e.g. acme.evisay
- `--dry-run`: check the bundle and the target, change nothing
- `--replace-project`: the one existing project to replace with the bundle's
- `--confirm`: the key of the project being replaced here, to confirm

## review

**`evisay review area <key> [--session <session>]`**  
What exploration proposed for an area, grouped for one review

- `--session`: a story's session: its approved planned knowledge stands in for current

**`evisay review confirm <key> --base-version <base_version> --reviewed-at <reviewed_at> [--except <ITEM_ID> (repeatable)]`**  
Confirm an area and its proposed knowledge in one decision (user only)

- `--reviewed-at`: the reviewed_at value of the `review area` the user saw

## role

**`evisay role forget <role> --env <env> [--project <project>]`**  
Delete a role's saved browser session (user decision)

- `--project`: project key (default: active project)

**`evisay role list [--project <project>]`**  
Roles of the project with their saved browser session per environment

- `--project`: project key (default: active project)

**`evisay role state-path <role> --env <env> [--project <project>]`**  
Where the browser driver saves and loads this role's session (never its content)

- `--project`: project key (default: active project)

## route

**`evisay route <message>`**  
Detect intent and story key from a user message

## run

**`evisay run bugs <run_id> {add|remove|list} [<values>…] [--step <step>] [--note <note>]`**  
Link bugs to a run by hand: add <link-or-key>… [--step n] [--note …] | remove <key> | list (the run's verdict never changes; main session only for add and remove)

**`evisay run evidence <run_id> <file> --label <label> [--step <step>] [--kind {screenshot|page_html|a11y|network|video|console}]`**  
Attach a file (screenshot, snapshot, log) to a running run

**`evisay run finish <run_id> --verdict <verdict> --actual-file <actual_file> [--observation <observation> (repeatable)]`**  
Finish a run: pass|fail|blocked|data_issue (official) or runnable|mismatch|not_runnable|data_issue (trial)

**`evisay run list [--project <project>] [--test <test>] [--kind {official|trial|all}]`**  
List runs (official by default)

- `--project`: project key (default: active project)

**`evisay run network <run_id> --dir <dir> [--keep-raw] [--cli-session <cli_session>] [--list-indexes] [--scripts]`**  
Turn the driver's raw network files into redacted network evidence (deletes the raw files)

- `--cli-session`: Playwright CLI session: Evisay fetches each request's details itself
- `--list-indexes`: only print the request numbers to fetch (MCP driver)
- `--scripts`: only put the two capture scripts of the Playwright MCP driver into --dir and print their paths

**`evisay run show <run_id>`**  
Show a run with its pinned test version and evidence

**`evisay run start <key> --version <version> --env <env> [--method <method>] [--driver <driver>] [--trial] [--execution <execution>] [--round <round>] [--agent-run <agent_run>]`**  
Start a run of an approved test version

- `--trial`: trial run of a draft (never an official result)
- `--execution`: the execution this run belongs to (its `execution` gate must be approved)
- `--round`: the trial round this trial run belongs to (from `evisay trial start`)
- `--agent-run`: the agent run this record comes from (subagents only)

**`evisay run step <run_id> <n> --status <status> [--expected <expected>] [--actual-file <actual_file>] [--actual <actual>] [--reason <reason>] [--credential <credential>] [--data-note <data_note>] [--capture] [--session <session>] [--label <label>]`**  
Record one step's result: status, expected/actual, reason, credential

- `--capture`: Evisay takes and attaches the step's evidence from the Playwright CLI session first (screenshot, network list; page HTML with evidence.steps full or on a failure; snapshot and console errors on a failure)
- `--session`: the Playwright CLI browser session (with --capture)
- `--label`: what the step's evidence shows (with --capture)

**`evisay run video <run_id> {started|unavailable} [--reason <reason>]`**  
Say whether the run's video is started or unavailable (needed before step 1)

**`evisay run void <run_id> --reason <reason> [--replaced-by <replaced_by>]`**  
Void a finished run with a reason: it stops counting but stays visible (main session only)

## secret

**`evisay secret capture-totp <alias> [--session <session>] [--from-text <from_text>] [--project <project>]`**  
Store a login_totp credential's authenticator key, read from the 2FA setup page of a Playwright CLI session (never printed); --from-text only with the project's opt-in

- `--project`: project key (default: active project)

**`evisay secret code <alias> [--env <env>] [--project <project>]`**  
The current authenticator (TOTP) code of a registered login_totp credential; the secret itself is never printed

- `--env`: the environment the login is used on: its own values when it has them, else the shared ones
- `--project`: project key (default: active project)

**`evisay secret env [--project <project>] [--env <env>] <alias> <cmd>`**  
Run a command with a registered credential in its environment; output is scrubbed

- `--project`: project key (default: active project)
- `--env`: the environment the login is used on: its own values when it has them, else the shared ones

**`evisay secret fill <alias> [--target <target>] --session <session> [--field <field>] [--app <app>] [--window <window>] [--env <env>] [--project <project>]`**  
Fill a field with a registered credential's value (never printed): a browser field (--target, Playwright CLI) or the focused field of a native app (--app, Peekaboo or FlaUI)

- `--app`: the app of a Peekaboo or FlaUI session: fill its focused field
- `--window`: with --app, Peekaboo only: the window title from your latest see
- `--env`: the environment the login is used on: its own values when it has them, else the shared ones
- `--project`: project key (default: active project)

**`evisay secret forget <alias>`**  
Delete the secret stored under an alias

**`evisay secret list`**  
List stored secret aliases (never values)

**`evisay secret name <alias> [--field <field>] [--env <env>] [--project <project>]`**  
The name to type for a credential field with the Playwright MCP driver (browser_type or browser_fill_form); the MCP types the value and never shows it

- `--env`: the environment the login is used on: its own values when it has them, else the shared ones
- `--project`: project key (default: active project)

**`evisay secret set <alias>`**  
Store a secret under an alias; the value is read from stdin

**`evisay secret status <alias> [--project <project>]`**  
Show whether a secret is stored under an alias (never the value)

- `--project`: project key (default: active project)

## session

**`evisay session cancel <key> [--project <project>]`**  
Cancel a session and abort its running agents (main session only)

- `--project`: project key (default: active project)

**`evisay session close <key> [--project <project>]`**  
Close a session (main session only)

- `--project`: project key (default: active project)

**`evisay session init <key> [--project <project>] --flow <flow> --mode <mode> [--kind {story|pr|exploration|bug|adhoc}] [--new] [--title <title>]`**  
Start (or return) a subject's working session: a story's latest session (reopened when closed), otherwise the newest open one

- `--project`: project key (default: active project)
- `--new`: start another session even if one is open

**`evisay session list [--project <project>] [--days <days>] [--status {Running|Waiting|Ongoing|Done|Cancelled}] [--kind {story|pr|exploration|bug|execution|adhoc}]`**  
Sessions updated in the last N days

- `--project`: project key (default: active project)

**`evisay session phase <key> <phase> [--project <project>] [--step <step>] [--done] [--agent-run <agent_run>]`**  
Log that you entered a phase of the session (who is doing what); a new phase ends your previous one

- `--project`: project key (default: active project)
- `--step`: what you are doing within the phase
- `--done`: the phase is finished
- `--agent-run`: agent run id (subagents only)

**`evisay session set <key> [--project <project>] --base-version <base_version> <pairs>…`**  
Update session state: dotted.path=value pairs (value null deletes)

- `--project`: project key (default: active project)

**`evisay session show <key> [--project <project>]`**  
Show a session (by key or subject) and its approved gates

- `--project`: project key (default: active project)

## set

**`evisay set add <set_key> <test_keys>…`**  
Add tests to a set (already-members are left alone)

**`evisay set archive <set_key>`**  
Archive a set (it leaves the list; history stays)

**`evisay set create --name <name> [--description <description>] [--area <area>] [--project <project>]`**  
Create a test set (a named group of tests)

- `--project`: project key (default: active project)

**`evisay set list [--area <area>] [--project <project>]`**  
List the project's unarchived sets

- `--project`: project key (default: active project)

**`evisay set remove <set_key> <test_keys>…`**  
Remove tests from a set

**`evisay set rename <set_key> --name <name> [--description <description>]`**  
Rename a set (the description stays unless --description is given)

**`evisay set show <set_key>`**  
Show a set and its tests

**`evisay set suggest [--project <project>]`**  
Propose one set per area that has tests and no set yet (creates nothing)

- `--project`: project key (default: active project)

## setup

**`evisay setup check`**  
Report what is set up and what is missing

**`evisay setup finish`**  
Mark the install as complete and apply the plugin's install settings

**`evisay setup reuse [--keep] [--replace]`**  
Decide install answers that differ from your saved settings: keep or replace them

- `--keep`: Keep the saved settings and drop the install answers
- `--replace`: Apply the install answers (a copy of the saved settings goes to ~/.evisay/backups first)

## source

**`evisay source add [--project <project>] --kind <kind> --title <title> --origin <origin> --content-file <content_file> [--agent-run <agent_run>]`**  
Store an immutable source (document, observation, interview answer, ...)

- `--project`: project key (default: active project)
- `--agent-run`: the agent run this record comes from (subagents only)

**`evisay source find [--project <project>] --origin <origin>`**  
Find sources by exact origin, oldest first (e.g. code-analysis:KEY); the last one is the newest

- `--project`: project key (default: active project)

**`evisay source show <id>`**  
Show a source verbatim

## story

**`evisay story changes <key> [--project <project>] [--no-search]`**  
Branches and pull requests of a story: tracker links, the story's branch/PR fields, and a search of the project's repos for the story key

- `--project`: project key (default: active project)
- `--no-search`: skip the repo search

**`evisay story comment <key> [--project <project>] --body-file <body_file>`**  
Post a comment (needs gate tracker_write)

- `--project`: project key (default: active project)

**`evisay story fetch <key> [--project <project>]`**  
Fetch a story from the tracker and store a snapshot source

- `--project`: project key (default: active project)

**`evisay story keys --text-file <text_file> [--repo <repo>] [--host <host>] [--project <project>]`**  
Tracker issue keys found in a text file, in text order, with the form to write each in (display, e.g. #1234 for Azure Boards) and its web address (urls; null without a tracker URL)

- `--host`: the code host of --repo (github, azure, gitlab); default: the host of the project's repository with that remote, else this CI run's host
- `--project`: project key (default: active project)

**`evisay story process [--project <project>]`**  
Azure Boards: the project's process and whether it has the Bug type (bugs.type Issue when not)

- `--project`: project key (default: active project)

**`evisay story search <query> [--project <project>] [--limit <limit>]`**  
Search the tracker

- `--project`: project key (default: active project)

**`evisay story snapshot <key> --title <title> --url <url> --content-file <content_file> [--project <project>]`**  
Store a story read through the tracker's MCP server as a snapshot source

- `--project`: project key (default: active project)

**`evisay story tag <key> <tag> [--project <project>]`**  
Tag a story (needs gate tracker_write)

- `--project`: project key (default: active project)

## system-integration

**`evisay system-integration add <name> [--target-app <target_app>] [--target-project <target_project>] [--system <system>] [--link <link>] [--app <app>] [--for <for>] [--env <env> (repeatable)] --base-version <base_version> [--project <project>]`**  
Add a System Integration: the project (or --app) hands work to another app or system

- `--target-app`: the app it hands work to (an app Evisay knows)
- `--target-project`: the project of the target app (default: this project)
- `--system`: a named system with no UI Evisay can open: checked by hand
- `--link`: for a named system: where to look (an http(s) address)
- `--app`: only this app of the project uses it (default: all)
- `--for`: what flows through it, e.g. order processing
- `--env`: ours=theirs: pair our environment with the target's (repeatable); ours=none: not followed there; ours= : back to the same-named environment
- `--project`: project key (default: active project)

**`evisay system-integration follow --env <env> [--app <app>] [--project <project>]`**  
What to follow on an environment: each System Integration's paired environment, address, driver and linked knowledge rules, or why it is not followed

- `--app`: only the project's and this app's own
- `--project`: project key (default: active project)

**`evisay system-integration list [--app <app>] [--project <project>]`**  
The project's System Integrations, each environment's pair

- `--app`: only those of this app (and the project's own)
- `--project`: project key (default: active project)

**`evisay system-integration remove <name> --base-version <base_version> [--project <project>]`**  
Remove a System Integration

- `--project`: project key (default: active project)

**`evisay system-integration set <name> [--target-app <target_app>] [--target-project <target_project>] [--system <system>] [--link <link>] [--app <app>] [--for <for>] [--env <env> (repeatable)] --base-version <base_version> [--project <project>]`**  
Change a System Integration's target, app, purpose or environment pairs

- `--target-app`: the app it hands work to (an app Evisay knows)
- `--target-project`: the project of the target app (default: this project)
- `--system`: a named system with no UI Evisay can open: checked by hand
- `--link`: for a named system: where to look (an http(s) address)
- `--app`: only this app uses it; none: the whole project
- `--env`: ours=theirs: pair our environment with the target's (repeatable); ours=none: not followed there; ours= : back to the same-named environment
- `--project`: project key (default: active project)

## test

**`evisay test approve <key> --version <version> [--accept-observed]`**  
Approve the latest version of a test (user approval required)

- `--accept-observed`: approve although some steps only describe current behaviour (observed)

**`evisay test area-add <key> <areas>…`**  
Add a test to areas (organising: no new version, no approval)

**`evisay test area-move <key> --from <from> --to <to>`**  
Move a test from one area to another

**`evisay test area-remove <key> <areas>…`**  
Remove a test from areas

**`evisay test areas <key>`**  
List the areas a test belongs to, and every change to them (who, when)

**`evisay test automate <key> [--ref <ref>] [--clear]`**  
Set a test's automated property (it still runs by hand), or clear it

- `--ref`: where the automation is (a link or a path)

**`evisay test draft [--project <project>] --file <file> [--agent-run <agent_run>]`**  
Draft a new test from a JSON file {title, preconditions, steps:[{action,expected,basis,citation,app}], story_ref, areas:[area keys], knowledge, origin: "exploration" (drafted from exploration)}

- `--project`: project key (default: active project)
- `--agent-run`: the agent run drafting this (its id from the dispatch prompt)

**`evisay test executions <key>`**  
Every execution a test was an item of, newest first, with verdict and runs

**`evisay test history <key>`**  
All versions of a test, and its area changes (no versions of their own)

**`evisay test list [--project <project>] [--status <status>] [--area <area>] [--marks {obsolete|needs_change}] [--automated] [--not-automated]`**  
List tests (latest version of each)

- `--project`: project key (default: active project)
- `--automated`: only tests marked automated
- `--not-automated`: only tests not marked automated

**`evisay test needs-change <key> [--note <note>] [--clear]`**  
Mark a test as needing a change (it still runs, with a warning), or clear the mark

- `--note`: what must change

**`evisay test obsolete <key>`**  
Mark a test obsolete: it is never run (user decision)

**`evisay test origin <key> --session <session>`**  
Say which session a test came from (user decision; fixes a wrong guess)

- `--session`: a session key, e.g. ACME-W3

**`evisay test restore <key>`**  
Remove a test's obsolete mark

**`evisay test retire <key> --base-version <base_version>`**  
Retire a test

**`evisay test review-skip <keys>… [--note <note>] [--session <session>]`**  
Record that the user said to skip the review of these tests (user decision; main session only)

- `--note`: the user's words
- `--session`: the session this was said in

**`evisay test reviewed <keys>… --agent-run <agent_run>`**  
Record the tests a test-reviewer run reviewed in full (the reviewer, before its report)

- `--agent-run`: the reviewer's agent run id

**`evisay test revise <key> --base-version <base_version> --file <file> [--agent-run <agent_run>]`**  
Create a new draft version from a JSON file with the fields to change

- `--agent-run`: the agent run revising this (its id from the dispatch prompt)

**`evisay test show <key> [--version <version>]`**  
Show a test version (default: latest)

## tm

**`evisay tm approve --scope <scope> [--minutes <minutes>]`**  
Open the publish operation: writes to a test-management MCP server are allowed for 30 minutes (or until `evisay tm done`). Main session only, after the user said yes

- `--scope`: what the user approved publishing
- `--minutes`: how long it stays open (default 30)

**`evisay tm done`**  
Close the publish operation

**`evisay tm export-check <keys>… [--project <project>]`**  
For each test: whether and how to export it to the test-management tool by the project's export settings (create, update, leave as it is, or skip), with the status to set and the version to publish

- `<keys>`: Evisay test keys
- `--project`: project key (default: active project)

**`evisay tm import [--project <project>] [--plan] [--apply <FILE>] [--out <out>] [--folder <folder> (repeatable)] [--all] [--from-answers <DIR>]`**  
Import tests from the test-management tool, in two steps. --plan reads the tool and writes a plan file (nothing is created); --apply FILE creates what an approved plan says (user decision; main session only). Without direct access, --from-answers DIR reads answers an agent saved there, and names the calls still to make

- `--project`: project key (default: active project)
- `--out`: where --plan writes the plan file
- `--folder`: a folder to import, with its subfolders (repeatable)
- `--all`: the whole tool project
- `--from-answers`: the carried way: saved answers of the server's read tools

**`evisay tm link [--project <project>] --tool <tool> --kind {test|set|plan|execution} --evisay <evisay> --tool-key <tool_key> [--version <version>]`**  
Record which test-management tool key an Evisay test, set, plan or execution was published as (republishing updates the link; --version records a published test version)

- `--project`: project key (default: active project)
- `--tool`: xray-cloud, testrail, allure-testops, or the project's own test_management.tool
- `--evisay`: the Evisay key
- `--tool-key`: the key in the tool
- `--version`: the test version published (tests only)

**`evisay tm links [--project <project>] [--tool <tool>] [--kind {test|set|plan|execution}] [--evisay <evisay>]`**  
List the test-management links: Evisay key to tool key, with published versions

- `--project`: project key (default: active project)
- `--evisay`: the Evisay key

**`evisay tm reach [--project <project>] [--tools]`**  
Can Evisay read the project's test-management tool itself? direct: it starts the MCP server and reads it in code; carried: an agent makes the read calls and hands the answers over. No token is asked for either way

- `--project`: project key (default: active project)
- `--tools`: also list the server's tools and their inputs

**`evisay tm results --execution <execution> --format {xray-json|testrail|allure|generic} --out <out> [--limit-mb <limit_mb>] [--no-evidence]`**  
Write one execution as the results file of a test-management tool, with evidence per policy; the MCP server uploads the file by path (evidence over the limit is left out and named in the item's comment)

- `--execution`: the Evisay execution key
- `--out`: the file to write (a directory for allure)
- `--limit-mb`: size limit in MB (default 25)
- `--no-evidence`: statuses only: no evidence and no size notes (the server cannot upload files by path)

**`evisay tm status`**  
Is a publish operation open, for what, and for how long

**`evisay tm sync-set <path> <value> [--project <project>]`**  
Change one sync setting (user decision; main session only), e.g. direction from_tool, source_of_truth ask, enabled true, statuses.Deprecated obsolete, folders./Shop ACME-A1, export.draft null, export.obsolete Deprecated, automated.export true

- `--project`: project key (default: active project)

**`evisay tm sync-show [--project <project>]`**  
The project's sync configuration: direction, source of truth, on or off, status and folder mappings, and whether it was set up yet

- `--project`: project key (default: active project)

**`evisay tm unlink [--project <project>] --tool <tool> --kind {test|set|plan|execution} --evisay <evisay>`**  
Remove a wrong test-management link and its published versions (main session only)

- `--project`: project key (default: active project)
- `--tool`: xray-cloud, testrail, allure-testops, or the project's own test_management.tool
- `--evisay`: the Evisay key

## tmp

**`evisay tmp file <prefix>`**  
Create an empty, private (0600) file with a unique name in Evisay's tmp directory and print its path: <tmp>/PREFIX-<6 characters>. PREFIX is letters, digits, '.', '_' and '-' only.

- `<prefix>`: the file name's prefix, e.g. pr-check-acme-web-42

## trial

**`evisay trial finish <key>`**  
Finish a trial round once its drafts were tried

**`evisay trial show <key>`**  
Show a trial round: its drafts, environment, goal, runs and each draft's review state

**`evisay trial start --env <env> --test <test> (repeatable) [--goal <goal>] [--exploration <exploration>] [--project <project>]`**  
Start a trial round: the draft tests it tries on one environment, and why (the exploration it follows, or a goal); prints its key for `run start --round`. Refused with review_pending until each draft was reviewed or its review skipped by the user

- `--project`: project key (default: active project)

## ui

**`evisay ui [--project <project>] [--port <port>] [--stop]`**  
Open the local web UI in your browser (starts a fresh server; --stop stops it)

- `--project`: open this project's tests
- `--port`: port for a new server (default: any free port)
- `--stop`: stop the running UI server
