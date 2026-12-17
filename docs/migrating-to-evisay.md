# Moving from Assay to Evisay

Assay is now called **Evisay**. Only the names change: the plugin, the command and the skills. Everything you made
with it stays.

## What stays

- **Your data stays where it is.** Evisay uses the `~/.assay` folder as it is: your projects, tests, knowledge,
  runs and evidence, your local database, your saved logins and your secrets. Nothing is copied or moved.
- **Your database** is the same one, with the same contents. A backup file made by Assay restores in Evisay.
- **Your settings** are read from the same place, so the install form Claude Code shows for Evisay may be left
  empty.

## Move over (a few minutes)

1. In Claude Code, turn the old plugin off: `/plugin` → `assay@assay` → disable.
2. Add the new marketplace and install the plugin:

   ```
   /plugin marketplace add evisay/evisay
   /plugin install evisay@evisay
   ```

3. Start a new session (not one that was open during the install) and check it works: it opens with
   "Evisay: project …". The `evisay` terminal command is written by the first session Evisay starts, so open a new
   terminal window after it and run `evisay project show`.
4. Remove the old plugin and its marketplace:

   ```
   /plugin uninstall assay@assay
   /plugin marketplace remove assay
   ```

To go back at any point before step 4, disable `evisay@evisay` and re-enable assay@assay. Going back works only
until Evisay first changes the database: from the version that adds cancelled executions on, Assay 0.15 no
longer opens it (a teammate still on Assay who shares your database needs to move too).

## In a terminal

The command is now `evisay`. Evisay writes `~/.local/bin/evisay` at the first session start (on Windows,
`evisay.cmd`). The old `assay` command keeps working while Assay is installed; once it is uninstalled, the next
session turns it into a short note that says to use `evisay`.

## The data folder

Evisay keeps using `~/.assay` for good; there is nothing to move. (`ASSAY_HOME` is still read when it is set;
`EVISAY_HOME` wins when both are set.)

## CI (the PR check)

The PR check's own CI setups (GitHub Actions, GitLab CI, Azure Pipelines) were moved to the new names together with
the rename. If you set one up yourself, point it at `evisay/evisay` and rename its `ASSAY_*` variables to `EVISAY_*`
(for example `ASSAY_DATABASE_URL` becomes `EVISAY_DATABASE_URL`); see [the PR check](pr-check.md).

## Skills and agents

Skills are now `evisay:<name>` (`evisay:orchestrator`, `evisay:explorer`, …) and `/assay:setup` is `/evisay:setup`.
Saying what you want in plain words works as before.
