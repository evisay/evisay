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

3. Start a new session and check it works: ask it to show your project, or run `evisay project show` in a terminal.
4. Remove the old plugin and its marketplace:

   ```
   /plugin uninstall assay@assay
   /plugin marketplace remove assay
   ```

To go back at any point before step 4, disable `evisay@evisay` and re-enable assay@assay.

## In a terminal

The command is now `evisay`. Evisay writes `~/.local/bin/evisay` at the first session start (on Windows,
`evisay.cmd`), and the old `assay` command it wrote becomes a short note that says to use `evisay`.

## The data folder

Evisay keeps using `~/.assay` as long as there is no `~/.evisay` with data in it. If you want the folder to carry the
new name, quit every Claude Code session first (the local database runs from that folder), then move `~/.assay` to
`~/.evisay`. There is no need to.

`ASSAY_HOME` is still read when it is set; `EVISAY_HOME` wins when both are set.

## CI (the PR check)

- **Nothing breaks on its own.** Pipelines and workflows that use the old repository's action or templates keep
  running the old version, because `assay-qa-helper/assay-qa` stays readable.
- **Switch when convenient** to the new action (`evisay/evisay/.github/actions/pr-check@<tag>`) or templates
  (`https://github.com/evisay/evisay`):
  - **GitHub Actions:** the old `assay-ref` input still works; the new one is `evisay-ref`.
  - **GitLab CI:** every `ASSAY_*` variable you set (for example ASSAY_DATABASE_URL, ASSAY_GITLAB_TOKEN,
    ASSAY_REF) is still read; rename them to `EVISAY_*` (for example EVISAY_DATABASE_URL) when convenient.
  - **Azure Pipelines:** the template passes variables to the job by name, so rename your pipeline variables from
    `ASSAY_*` to `EVISAY_*` (ASSAY_DATABASE_URL becomes EVISAY_DATABASE_URL, and so on) when you switch to the new
    template.

## Skills and agents

Skills are now `evisay:<name>` (`evisay:orchestrator`, `evisay:explorer`, …) and `/assay:setup` is `/evisay:setup`.
Saying what you want in plain words works as before.
