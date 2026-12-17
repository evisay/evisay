# Your data

Where Evisay keeps everything, how to use a shared database, how to back up, restore and merge, and how to give
a project to a teammate.

## Where it lives

Everything Evisay keeps lives in `~/.evisay` (or the folder in `EVISAY_HOME`): the database (`data/pg`), `config.yml`,
`secrets.yml`, your saved install answers and the evidence files. Uninstalling the plugin never touches it, so
after a reinstall Evisay finds your projects, tests and settings and keeps using them. If your new install answers
differ from the saved settings (database, browser driver, tracker URL, type or email, environments, active
project), Evisay changes nothing silently: the next session says so, and `/evisay:setup` asks whether to keep the
saved settings (`evisay setup reuse --keep`) or replace them (`evisay setup reuse --replace`, after copying them
to `~/.evisay/backups/`). Deleting `~/.evisay` deletes all of it; there is no other copy.

Evidence files (screenshots, logs, saved pages, video) are stored in the database itself; `~/.evisay/data/evidence`
is only a cache of them, so a remote database serves the same evidence to every machine that uses it. Database
commands (the `use` switch is yours to run, not a helper agent's):

- `evisay db status` shows which database Evisay uses: local or remote, its address (password never shown), server
  and schema versions, project count and size.
- `evisay db use local|remote --url <postgresql://…>|previous` switches databases after checking the target is
  reachable, new enough and not ahead of this Evisay. It first copies this machine's cached evidence into the
  database you are leaving. It never moves or merges data and never falls back to the other database; a lost
  connection is an error. `--allow-missing-evidence` switches even when some evidence has no bytes anywhere.
- `evisay evidence add <file> --label <text>` stores a file as evidence that belongs to no run (for example an
  explorer's screenshot); link it to a question with `evisay question open --evidence`. `--id-only` prints just the
  id, for `E=$(evisay evidence add …)`.
- `evisay question open … --session <key or story>` places a question asked outside an agent run in that session
  (a subagent's question takes its agent run's session). `evisay question link <id> --session <key or story>`
  places an existing question that has no session; a question already in another session is refused.
- `evisay evidence sync` copies evidence held only in this machine's cache into the database and lists what is lost.
  `db use remote` runs it for you: the first time, it copies the whole local evidence cache into the database
  you are leaving, which can take a while and needs that much free disk space there (later runs copy only what is new).
- `evisay backup --project KEY` (repeatable) or `--all`, with `--out file.evisay`, writes whole projects into one
  bundle: their rows, the users they reference (name and email only) and their evidence bytes. A bundle never
  contains secrets (`secrets.yml`, tokens, passwords) or this machine's config; `evisay backup` is refused if a stored
  secret value appears in any row. A login name (a secret whose name ends in `.user`, `.username`, `.email` or
  `.login`) is not counted as a secret: it may rightly appear in data, such as a user's email. When a secret really is
  in the data (a page imported before its login was saved, say), `--redact-secrets` writes the bundle with each one
  replaced by `[redacted secret]` and counts them per column in the manifest; the database itself is not changed.
  Pages imported from now on are stored with known secret values already replaced. Rows that point outside the chosen projects are left out and counted.
- `evisay restore file.evisay` loads a bundle into the current database in one transaction, checks row counts and
  every evidence hash, and rolls back on any mismatch. It is refused when a bundled project already exists there.
  To replace one project: `--replace-project KEY --confirm KEY` (the same key twice); other projects are never
  touched. `--dry-run` checks the bundle and the target and changes nothing.
- To move to a shared database: `evisay evidence sync`, `evisay backup --all --out x.evisay`,
  `evisay db use remote --url …`, `evisay restore x.evisay`. `db use`, `backup` and `restore` are for you to run, not a
  helper agent. That path loads one person's whole database into an empty shared one; when two or more people each
  have their own, use the cut-over below.

## Give a project to a teammate

This hands over a copy: from then on each of you works in your own database. To work on the same data together,
use a shared database instead (above, and the cut-over below).

On your machine:

1. `evisay evidence sync`, so every screenshot and video is in the database and goes into the bundle.
2. `evisay backup --project KEY --out KEY.evisay`. If it is refused because a secret value appears in the data, add
   `--redact-secrets`.
3. Send them the file. It holds the project's tests, knowledge, runs, evidence and the names and emails of the people
   who worked on it, but no secrets and none of your machine's settings. Treat it like any other work data.

On their machine, with a fresh install:

1. Install the plugin. In the install questions, **leave Project key empty** and answer the rest (tracker, browser
   driver). A Project key there creates an empty project with that key, and the restore is then refused because the
   project exists; if that already happened, restore with `--replace-project KEY --confirm KEY` in step 3.
2. Start a new Claude Code session, so the local database is set up, and check it with `evisay setup check`.
3. `evisay restore KEY.evisay --dry-run` to check the file, then `evisay restore KEY.evisay`.
4. `evisay project use KEY` to make it the active project.
5. Add what never travels in the file. Run `/evisay:setup`, or open Settings, and set each item it shows as missing:
   the tracker token (`evisay secret set <alias>`), the test logins (each one's values, `evisay secret set
   <login>.<field>`), the test-management server on this machine, and their own name.

## What an import from your test-management tool stores

An import keeps what the tool answered when the plan was built, as snapshot sources in the project (about fifty
tests each), so every imported test can be traced to what the tool said that day. Each link remembers the tool's
key, status, folder and address for the test, and a fingerprint of its text. Nothing is sent to the tool by an
import, and Evisay keeps no copy of the tool's login.

## Cut-over: several local databases into one shared database

You and a colleague each used Evisay on your own machine and now share one PostgreSQL. Each of you brings your own
projects in, one after the other. Nothing is overwritten and nothing is thrown away: what repeats or disagrees becomes a
mark for you to resolve later.

1. **Safety copy (optional).** `evisay backup --all --out mine.evisay` while you are still on your own database.
2. **Switch.** `evisay db use remote --url postgresql://…` checks the shared database and switches to it. Nothing is
   copied. It prints a report: the projects in the shared database, the projects of the database you left (key, name,
   tests, knowledge), whether your active project exists in the new one (if not, project commands refuse until you run
   `evisay project use KEY`), and one suggested dry run per project: onto the project with the same key, else the
   same name, else `--map SRC=new`. The UI shows the same summary the first time it sees the new address.
   `evisay db use previous` goes back.
3. **Dry run.** `evisay import --from previous --map SHOP=new --dry-run` (`--map SHOP=ACME` brings it into a project that
   exists; several sources can map to one project: `--map A=ACME --map B=ACME`). The preview lists, per kind of row,
   what would be created, what is already there, which areas fold onto the same-key or same-name area (the target's
   name and policy stay), which keys are renumbered, which pairs would be marked, what is left out and every conflict.
   Mapped onto an existing project, the target gets an `import_preview` artifact (the UI shows it as tables) with the
   counts per table and the rows that need a look (conflicts, marks, renumbered keys, left-out rows, appended
   revisions; long lists are cut with an "N more" count) and nothing else is written. With `=new` the project does not
   exist yet, so the preview is only printed and nothing is saved. When the incoming project has the same key as the
   target (`--map SHOP=SHOP`), an old key that is also a live key there (SHOP-T1) is not given an alias: the preview
   lists it ("SHOP-T1 in imported text now means the existing SHOP-T1; the imported item is SHOP-T6").
4. **Import.** The same command without `--dry-run`: one transaction per project, in dependency order. A key that is
   taken is renumbered with an alias, so old keys still work (commands print `OLD is now NEW`, UI pages and text
   links follow them). Rules that repeat, reword or contradict each other all stay, unchanged and still confirmed, and
   are marked `possible_duplicate`. Importing the same bundle again changes nothing. To bring in work done later in
   the same source, reopen it first (`evisay db use previous && evisay project unarchive SHOP`, then switch back), since
   `--from` refuses an archived project; then `--map SHOP=ACME` brings only what is new. Or use the file route
   described in step 6.
5. **Your local project is archived** right after its own import (note `imported into <address> ACME on <date>`), so
   work continues in the shared database only; `evisay db status` lists such projects with their note. Nothing is
   deleted: `evisay db use previous` shows them, `evisay project unarchive SHOP` undoes it. `--map SHOP=new` is refused
   for a project that was already imported (it names where it went); map it onto that project instead.
6. **A conflict** (the same row changed on both sides, for instance a session) needs a decision, which `--from`
   cannot carry. It refuses and shows the route: `evisay db use previous`, `evisay backup --project SHOP --out SHOP.evisay`,
   `evisay db use previous`, then `evisay import SHOP.evisay --map SHOP=ACME --dry-run`, which lists each conflict with an
   id. Put your choices in `decisions.json` as `{"bundle_sha": "<from the dry run>", "decisions": {"C-1234abcd":
   "keep_target"|"take_incoming"}}` and run the import with `--decisions decisions.json`. Archive the source project
   yourself afterwards (`evisay project archive SHOP --note …` on your own database).
7. **Resolve the marks.** `evisay mark list` and `evisay mark show ID` (or the Knowledge and test pages in the UI):
   `evisay mark dismiss ID --note …` when two are not the same (the pair is never marked again, not even by
   `evisay kb check`), `evisay mark close ID --note …` when you dealt with it, `evisay kb retire ITEM --into OTHER --note …` to fold a repeated
   rule into one. `evisay kb check` records the same marks for anything the import did not pair.
   On request only ("check the duplicates for contradictions"), an agent reads the open `possible_duplicate` pairs and
   relabels the ones that conflict as `possible_contradiction`, with a reason quoting both rules. It only flags; you decide.

`import` is yours to run, not a helper agent's; an agent may only `--dry-run` it.

Next: [Install](install.md) · [PR check in CI](pr-check.md)
