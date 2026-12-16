# Install

Evisay runs inside Claude Code on your machine. Setup takes a few minutes.

## Prerequisites

- **Claude Code.**
- **Python 3.** Evisay's database needs 3.11 or 3.12. When the machine has neither, setup installs uv and a Python 3.12
  inside `~/.evisay` by itself, changing nothing else.
- **Node.js 20+** for the browser driver.

## Install the plugin

```
/plugin marketplace add evisay/evisay
/plugin install evisay@evisay
```

Claude Code asks for:

- your tracker (YouTrack, Jira, Azure Boards, GitLab or GitHub Issues), and whether Evisay reaches it with a token or through the tracker's MCP server;
- its URL and token, and your project;
- your browser driver (Playwright MCP or Playwright CLI, whichever your company approves);
- your test environments, as `name=url` pairs.

On the next start Evisay installs itself in the background: a private Python environment and a local PostgreSQL
database (`pgserver`) under `~/.evisay/`. Run `/evisay:setup` to finish anything still missing, such as the browser
driver install. Your install answers are kept, so it never asks for them again, even after a failed first install.

If Claude Code already reaches your tracker through its MCP server (YouTrack's, the Atlassian plugin for Jira, Microsoft's Azure DevOps server, or GitLab's or GitHub's own),
Evisay uses that and needs no token. Change your answers with `/plugin configure evisay@evisay`. That form is Claude Code's: after a reinstall it can come up
empty although Evisay still has your answers. Fill in only what you want to change; the fields you leave blank keep
their values.

## Tokens and passwords

Tokens stay on your machine, in `~/.evisay/secrets.yml` (mode 0600), and never enter the chat or the database.

You store one yourself, in a terminal (not in the Claude Code chat): `evisay secret set <alias>`, then paste the token
and press Enter. On macOS and Linux, Evisay keeps that command at `~/.local/bin/evisay`; after `/plugin update` it runs the
new version at once, without a new Claude Code session; a file there that Evisay did not write is left alone. If `~/.local/bin` is not on
your `PATH`, `evisay setup check` (and `/evisay:setup`) gives you the line to add to `~/.zprofile` (zsh) or `~/.bashrc`
(bash). Set `EVISAY_LAUNCHER_DIR` to put the command in another folder.

For GitHub Issues the alias is `github`: `evisay secret set github`. The token is a fine-grained personal access token
with **Issues: Read and write** (and **Pull requests: Read**) on the repository, or a classic token with the `repo`
scope. GitHub's own MCP server reads a separate token, the one in the environment variable
`GITHUB_PERSONAL_ACCESS_TOKEN`, which you set in your own environment.

**Logging in with the Playwright MCP driver.** Evisay keeps a copy of your stored credential fields (passwords and
usernames, not tokens or authenticator keys) in `~/.evisay/playwright-mcp-secrets.env` (mode 0600), the format
Playwright MCP reads. Add it once to `~/.claude/settings.json`; `/evisay:setup` offers to do it, and `evisay setup
check` shows the exact entry:

```json
"env": { "PLAYWRIGHT_MCP_SECRETS_FILE": "/Users/you/.evisay/playwright-mcp-secrets.env" }
```

Start a new Claude Code session afterwards. Agents then log in by typing a credential's name
(`EVISAY_SECRET_ACME_PASSWORD`, from `evisay secret name acme --field password`); Playwright MCP types the value and
shows `<secret>EVISAY_SECRET_ACME_PASSWORD</secret>` wherever it would appear. Playwright MCP reads the file when it
starts, so after `evisay secret set` reconnect it (`/mcp` → playwright → Reconnect) or start a new session.

To use your own PostgreSQL instead of the built-in one, enter its URL in the install form
(`postgresql://user:password@host:5432/db`). Evisay keeps the password in `secrets.yml`, not in its settings file. A URL
without a password uses `PGPASSWORD` or `~/.pgpass`. More in [Your data](your-data.md).

## Updating

`/plugin marketplace update`, then `/plugin update evisay@evisay`. When a shared database is newer than your plugin,
Evisay refuses to work on it and tells you to update; when it is older, your plugin upgrades it and tells you once that
teammates on older versions must update.

Next: [Using Evisay](using-evisay.md) · [Integrations](integrations.md)
