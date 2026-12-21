// #/p/KEY/settings: the project's settings and this machine's. Every change goes through the same checks as setup
// and the CLI; secrets are shown only as set or missing, and can be replaced or forgotten, never read.
import { useRef, useState } from "./vendor/htm-preact-standalone.mjs";
import { get, post } from "./api.mjs";
import { html, enc, useFetch, useGuard, Loading, notify, confirmDialog, openDialog } from "./components.mjs";
import { CopyCommand, SetupOverview, TextBody } from "./pages-setup.mjs";

const FLAG_WORDS = { forbidden: "no exploration", allowed: "exploration allowed", disposable: "disposable (anything goes)" };
// exploration.* limits: label, and how the dialog's text becomes the stored value
const EXPLORATION = [
  ["action_policy", "What explorers may do"], ["budget_minutes", "Time limit (minutes)", "int"],
  ["budget_entries", "Page limit", "int"], ["stale_days", "Map is stale after (days)", "int"],
  ["sso_origins", "Sign-in addresses (SSO)", "list"], ["allowed_origins", "Other addresses explorers may open", "list"],
  ["exclude_paths", "Paths never opened", "list"], ["slow_page_ms", "A page is slow after (ms)", "int"],
  ["slow_action_ms", "An action is slow after (ms)", "int"],
];
const VIDEO_DRIVERS = ["cli", "cdp", "peekaboo"];  // record video as they are; mcp needs --caps devtools
const EVIDENCE_WORDS = { video: "Video", steps: "Steps", network: "Network" };
const POLICY_WORDS = { look: "look only", submit_safe: "safe submits" };
const shown = (v) => (Array.isArray(v) ? v.join(", ") || "none" : POLICY_WORDS[v] || String(v));
const fromText = (kind, text) => {
  if (text === "") return null;
  if (kind === "int") return /^\d+$/.test(text) ? Number(text) : text;  // not a number: the server says why
  if (kind === "list") return text.split(/[\s,]+/).filter(Boolean);
  return text;
};
const Scope = ({ project }) => (project
  ? html`<span class="muted small scope" title="Shared with everyone on this database; on a local database, only you">project</span>`
  : html`<span class="muted small scope">only you</span>`);
const MACHINE_LABELS = {
  browser_driver: "Browser driver", "user.name": "Your name", "user.email": "Your email",
  "ui.base_url": "Link base for exports",
};

function EnvBody({ env, flags, close }) {
  const [name, setName] = useState(env ? env.name : "");
  const [url, setUrl] = useState(env ? env.url : "");
  const [flag, setFlag] = useState(env && env.exploration_set ? env.exploration : "");
  const submit = (e) => { e.preventDefault(); if (name.trim() && url.trim()) close({ name: name.trim(), url: url.trim(), exploration: flag }); };
  return html`<form onSubmit=${submit}>
    <h3>${env ? `Edit ${env.name}` : "Add environment"}</h3>
    <label class="field">Name <input aria-label="Name" value=${name} disabled=${!!env}
      placeholder="dev1" onInput=${(e) => setName(e.target.value)} /></label>
    <label class="field">URL <input aria-label="URL" value=${url} placeholder="the full address, starting with https"
      onInput=${(e) => setUrl(e.target.value)} /></label>
    <p class="muted small">The address the app opens at: the stand's root, not a page under it.</p>
    <label class="field">Exploration <select aria-label="Exploration" value=${flag} onChange=${(e) => setFlag(e.target.value)}>
      <option value="">default for this name</option>
      ${flags.map((f) => html`<option key=${f} value=${f}>${FLAG_WORDS[f] || f}</option>`)}</select></label>
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${!name.trim() || !url.trim()}>Save</button>
    </div>
  </form>`;
}

// Only the fields the chosen tracker type uses, each with what it is for (the server drops the others on save).
function TrackerBody({ tracker, close }) {
  const [v, setV] = useState({ type: tracker.type || (tracker.types[0] || {}).name || "", access: tracker.access || "api",
    base_url: tracker.base_url || "", project: tracker.project || "", default_repo: tracker.default_repo || "",
    email: tracker.email || "" });
  const fields = tracker.fields[v.type] || [];
  const submit = (e) => {
    e.preventDefault();
    close({ type: v.type, access: v.access, ...Object.fromEntries(fields.map((f) => [f.name, v[f.name]])) });
  };
  return html`<form onSubmit=${submit}>
    <h3>Tracker</h3>
    <label class="field">Type <select aria-label="Type" value=${v.type} onChange=${(e) => { const x = e.target.value; setV((now) => ({ ...now, type: x })); }}>
      ${tracker.types.map((t) => html`<option key=${t.name} value=${t.name}>${t.label}</option>`)}</select></label>
    <label class="field">Access <select aria-label="Access" value=${v.access} onChange=${(e) => { const x = e.target.value; setV((now) => ({ ...now, access: x })); }}>
      ${tracker.accesses.map((t) => html`<option key=${t} value=${t}>${t === "mcp" ? "MCP server" : "API token"}</option>`)}</select></label>
    ${fields.map((f) => html`<label class="field" key=${f.name}>${f.label} <input aria-label=${f.label} value=${v[f.name]}
        onInput=${(e) => { const x = e.target.value; setV((now) => ({ ...now, [f.name]: x })); }} />
      <span class="muted small">${f.help}</span></label>`)}
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary">Save</button>
    </div>
  </form>`;
}

// A new secret value: typed into a password field, sent once, never shown back.
function SecretBody({ title, close }) {
  const [value, setValue] = useState("");
  return html`<form onSubmit=${(e) => { e.preventDefault(); if (value) close(value); }}>
    <h3>${title}</h3>
    <label class="field">New value <input type="password" aria-label="New value" autocomplete="off" value=${value}
      onInput=${(e) => setValue(e.target.value)} /></label>
    <p class="muted small">Stored on this machine only. It is never shown again, here or anywhere.</p>
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${!value}>Save</button>
    </div>
  </form>`;
}

export function SettingsPage({ project }) {
  const state = useFetch(`/api/p/${enc(project)}/settings`);
  const [busy, guard] = useGuard();
  const sections = useRef({});
  const d = state.data;
  if (!d) return html`<${Loading} state=${state} />`;
  const base = { base_version: d.settings_version };
  const at = (id) => (el) => { if (el) sections.current[id] = el; };
  const fix = (id) => { const el = sections.current[id]; if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); };
  const editEnv = (env) => guard(async () => {
    const v = await openDialog(EnvBody, { env, flags: d.exploration_flags });
    if (!v) return;
    await post(`/api/p/${enc(project)}/settings/environment`, { ...base, ...v });
    notify(`${v.name} saved`);
  });
  const removeEnv = (env) => guard(async () => {
    const ok = await confirmDialog({ title: `Remove ${env.name}`, okLabel: "Remove", danger: true,
      message: "Runs and executions on it stay; new ones cannot use it." });
    if (!ok) return;
    await post(`/api/p/${enc(project)}/settings/environment/remove`, { ...base, name: env.name });
    notify(`${env.name} removed`);
  });
  const editTracker = guard(async () => {
    const v = await openDialog(TrackerBody, { tracker: d.tracker });
    if (!v) return;
    await post(`/api/p/${enc(project)}/settings/tracker`, { ...base, ...v });
    notify("Tracker saved");
  });
  // env: null for the value used on every environment, else that environment's own value.
  const where = (s, f, env) => [s.alias, f.field, env ? `on ${env}` : (f.field ? "for all environments" : "")]
    .filter(Boolean).join(" · ");
  const target = (s, f, env) => ({ alias: s.alias, ...(f.field ? { field: f.field } : {}), ...(env ? { env } : {}) });
  const replace = (s, f, env) => guard(async () => {
    const value = await openDialog(SecretBody, { title: where(s, f, env) });
    if (!value) return;
    await post(`/api/p/${enc(project)}/settings/secret`, { ...target(s, f, env), value });
    notify("Saved");
  });
  const forget = (s, f, env) => guard(async () => {
    const ok = await confirmDialog({ title: `Forget ${where(s, f, env)}`, okLabel: "Forget",
      danger: true, message: "It is deleted from this machine; anything that needs it asks for it again." });
    if (!ok) return;
    await post(`/api/p/${enc(project)}/settings/secret/forget`, target(s, f, env));
    notify("Forgotten");
  });
  // An authenticator key: read from the 2FA setup page open in a browser session; the current code, never the key.
  const capture = (s, env) => guard(async () => {
    const session = await openDialog(SessionBody, { title: where(s, { field: "totp" }, env), sessions: d.machine.sessions });
    if (!session) return;
    await post(`/api/p/${enc(project)}/settings/secret/capture`, { alias: s.alias, ...(env ? { env } : {}), session });
    notify("Authenticator key saved");
  });
  const showCode = (s, env) => guard(async () => {
    const r = await post(`/api/p/${enc(project)}/settings/secret/code`, { alias: s.alias, ...(env ? { env } : {}) });
    notify(`Code for ${s.alias}: ${r.code} (valid ${r.valid_for_seconds} s more)`);
  });
  // Set / Change and Forget for one value; the hidden words name it for screen readers (and for the page tests).
  const cellButtons = (s, f, env) => {
    const named = html`<span class="sr-only"> ${f.field || "token"} ${env ? `on ${env}` : "for all environments"}</span>`;
    return html`<button type="button" class="btn small" disabled=${busy} onClick=${replace(s, f, env)}>${
        f.set ? "Change…" : "Set…"}${named}</button>
      ${f.set ? html`<button type="button" class="btn small" disabled=${busy} onClick=${forget(s, f, env)}>Forget…${named}</button>` : null}
      ${f.field === "totp" ? html`<button type="button" class="btn small" disabled=${busy} onClick=${capture(s, env)}
          title="Read the key from the 2FA setup page open in a Playwright CLI session">Read from browser…${named}</button>
        ${f.set ? html`<button type="button" class="btn small" disabled=${busy} onClick=${showCode(s, env)}>Show code${named}</button>` : null}` : null}`;
  };
  // Machines: this user's, every project. Where each app of this project runs on this machine's user.
  const addMachine = guard(async () => {
    const v = await openDialog(MachineAddBody, { kinds: d.machine.machine_kinds });
    if (!v) return;
    await post(`/api/settings/machines/add`, v);
    notify(`Machine ${v.name} added`);
  });
  const removeMachine = (name) => guard(async () => {
    const ok = await confirmDialog({ title: `Remove ${name}`, okLabel: "Remove", danger: true,
      message: "Refused while an app of any project runs on it." });
    if (!ok) return;
    await post(`/api/settings/machines/remove`, { name });
    notify(`${name} removed`);
  });
  const startMachine = (name) => guard(async () => {
    notify(`Starting ${name}…`);
    await post(`/api/settings/machines/start`, { name });
    notify(`${name} started`);
  });
  const stopMachine = (name) => guard(async () => {
    await post(`/api/settings/machines/stop`, { name });
    notify(`${name} stopped`);
  });
  const useMachine = (env, app, machine) => guard(async () => {
    await post(`/api/p/${enc(project)}/settings/machines/use`, { env, app, machine });
    notify(`${app} on ${env} runs on ${machine}`);
  });
  const setMachine = (name, value) => guard(async () => {
    await post(`/api/settings/machine`, { name, value });
    notify(`${MACHINE_LABELS[name] || name} saved`);
  });
  const editMachine = (name) => guard(async () => {
    const v = await openDialog(MachineTextBody, { label: MACHINE_LABELS[name] || name, value: d.machine.values[name] || "" });
    if (v === null) return;
    await post(`/api/settings/machine`, { name, value: v });
    notify(`${MACHINE_LABELS[name] || name} saved`);
  });
  const tr = d.tracker;
  const driverName = (x) => (x ? d.app_choices.driver_names[x] || x : "");
  const editApp = (a) => guard(async () => {
    const v = await openDialog(AppBody, { app: a, choices: d.app_choices });
    if (v) { await post(`/api/p/${enc(project)}/settings/app`, { ...base, ...v }); notify(`${v.name} saved`); }
  });
  const removeApp = (a) => guard(async () => {
    const ok = await confirmDialog({ title: `Remove ${a.name}`, okLabel: "Remove", danger: true,
      message: "Refused while test steps act on it." });
    if (ok) { await post(`/api/p/${enc(project)}/settings/app/remove`, { ...base, name: a.name }); notify(`${a.name} removed`); }
  });
  // System Integrations: the other systems the project or one app hands work to, each environment's pair.
  const editIntegration = (row) => guard(async () => {
    const v = await openDialog(IntegrationBody, { row, apps: d.apps.map((a) => a.name), project,
      ours: d.environments.map((e) => e.name), targets: d.integration_targets });
    if (v) { await post(`/api/p/${enc(project)}/settings/system-integration`, { ...base, ...v }); notify(`${v.name} saved`); }
  });
  const removeIntegration = (row) => guard(async () => {
    const ok = await confirmDialog({ title: `Remove ${row.name}`, okLabel: "Remove", danger: true,
      message: "The explorer stops following it; knowledge rules linked to it stay." });
    if (ok) { await post(`/api/p/${enc(project)}/settings/system-integration/remove`, { ...base, name: row.name }); notify(`${row.name} removed`); }
  });
  const setAddress = (e, a) => guard(async () => {
    const v = await openDialog(AddressBody, { env: e.name, app: a, current: e.addresses[a.name] || {} });
    if (v) { await post(`/api/p/${enc(project)}/settings/environment/app`, { ...base, env: e.name, app: a.name, ...v }); notify(`${a.name} on ${e.name} saved`); }
  });
  const addRule = (e) => guard(async () => {
    const v = await openDialog(RuleBody, { env: e.name, choices: d.rule_choices });
    if (v) { await post(`/api/p/${enc(project)}/settings/environment/rule`, { ...(v.level === "team" ? base : {}), env: e.name, ...v }); notify(`Rule ${v.id} added`); }
  });
  const removeRule = (e, r) => guard(async () => {
    const ok = await confirmDialog({ title: `Remove rule ${r.id}`, okLabel: "Remove", danger: true,
      message: r.level === "team" ? "It is removed for the whole team." : "It is removed for you on this machine." });
    if (!ok) return;
    await post(`/api/p/${enc(project)}/settings/environment/rule/remove`, { ...(r.level === "team" ? base : {}),
                                                                           env: e.name, level: r.level, id: r.id });
    notify(`Rule ${r.id} removed`);
  });
  const addLogin = guard(async () => {
    const v = await openDialog(LoginBody, { types: d.login_types });
    if (v) { await post(`/api/p/${enc(project)}/settings/login`, v); notify(`${v.alias} added: set its values below`); }
  });
  const agentKeys = Object.keys(d.machine.values).filter((k) => k.startsWith("agents."));
  // what applies on this machine without your own choice: the team's, else the agent's own
  const teamDefault = (key) => {
    const [, agent, field] = key.split(".");
    const team = (d.agents.values[agent] || {})[field];
    if (team) return `project's (${team})`;
    const own = (d.agents.defaults[agent] || {})[field];
    return `default (${own || "Claude Code's"})`;
  };
  const setDriver = (driver) => guard(async () => {
    await post(`/api/p/${enc(project)}/settings/browser-driver`, { ...base, driver: driver || null });
    notify("Browser driver saved");
  });
  const makeActive = guard(async () => {
    await post(`/api/projects/active`, { key: project });
    notify(`${project} is the active project`);
  });
  const editRole = (name) => guard(async () => {
    const r = (name && d.roles[name]) || {};
    const v = await openDialog(TextBody, { title: name ? `Role ${name}` : "Add role", fields: [
      { name: "name", label: "Role name", value: name || "", locked: !!name },
      { name: "description", label: "Role description", value: r.description },
      { name: "login_url", label: "Login page", value: r.login_url }] });
    if (!v) return;
    await post(`/api/p/${enc(project)}/settings/roles`, { ...base, name: name || v.name, description: v.description,
                                                          login_url: v.login_url });
    notify(`Role ${name || v.name} saved`);
  });
  const removeRole = (name) => guard(async () => {
    const ok = await confirmDialog({ title: `Remove role ${name}`, okLabel: "Remove", danger: true,
      message: "Its saved browser sessions stay until forgotten." });
    if (ok) { await post(`/api/p/${enc(project)}/settings/roles/remove`, { ...base, name }); notify(`Role ${name} removed`); }
  });
  const ex = d.exploration;
  const editExploration = guard(async () => {
    const text = (k) => (ex.values[k] === undefined ? "" : Array.isArray(ex.values[k]) ? ex.values[k].join(", ") : String(ex.values[k]));
    const v = await openDialog(TextBody, { title: "Exploration limits", fields: EXPLORATION.map(([k, label]) => (
      k === "action_policy" ? { name: k, label, value: ex.values[k] || "", choices: ["", ...ex.action_policies] }
        : { name: k, label, value: text(k) })) });
    if (!v) return;
    const values = {};
    for (const [k, , kind] of EXPLORATION) if (v[k] !== text(k)) values[k] = fromText(kind, v[k]);
    if (!Object.keys(values).length) return;
    await post(`/api/p/${enc(project)}/settings/exploration`, { ...base, values });
    notify("Exploration limits saved");
  });
  const ev = d.evidence;
  // video per driver (test-executor driver guides): FlaUI never; Playwright MCP only with --caps devtools
  const drivers = new Set(d.apps.map((a) => a.driver || a.effective_driver).filter(Boolean));
  if (d.browser_driver) drivers.add(d.browser_driver);
  const records = [...drivers].filter((x) => VIDEO_DRIVERS.includes(x));
  const videoNote = [
    drivers.size && !records.length ? "No driver of this project records video, so video settings change nothing." : "",
    drivers.has("mcp") ? "Playwright MCP records video only with --caps devtools." : ""].filter(Boolean).join(" ");
  const setEvidence = (k, value) => guard(async () => {
    await post(`/api/p/${enc(project)}/settings/evidence`, { ...base, [k]: value || null });
    notify("Evidence saved");
  });
  const code = d.code;
  const editRepo = (name) => guard(async () => {
    const r = (name && code.repos[name]) || {};
    const v = await openDialog(TextBody, { title: name ? `Repo ${name}` : "Add repo", fields: [
      { name: "name", label: "Repo name", value: name || "", locked: !!name },
      { name: "path", label: "Local path", value: r.path }, { name: "remote", label: "Remote", value: r.remote },
      { name: "host", label: "Host", value: r.host || "", choices: ["", ...code.hosts] }] });
    if (!v) return;
    await post(`/api/p/${enc(project)}/settings/code`, { ...base, name: name || v.name, path: v.path, remote: v.remote,
                                                         host: v.host });
    notify(`Repo ${name || v.name} saved`);
  });
  const removeRepo = (name) => guard(async () => {
    const ok = await confirmDialog({ title: `Remove repo ${name}`, okLabel: "Remove", danger: true,
      message: "Code analysis stops reading it; the clone on disk stays." });
    if (ok) { await post(`/api/p/${enc(project)}/settings/code/remove`, { ...base, name }); notify(`Repo ${name} removed`); }
  });
  const editAutomation = guard(async () => {
    const v = await openDialog(TextBody, { title: "Automation code", fields: [
      { name: "repo", label: "Automation code (local path)", value: code.automation_repo }] });
    if (!v) return;
    await post(`/api/p/${enc(project)}/settings/automation`, { ...base, repo: v.repo });
    notify("Automation code saved");
  });
  const ag = d.agents;
  const setAgent = (agent, key, value) => guard(async () => {
    const now = ag.values[agent] || {};
    await post(`/api/p/${enc(project)}/settings/agents`, { ...base, agent, model: now.model || null,
                                                           effort: now.effort || null, [key]: value || null });
    notify(`${agent} saved`);
  });
  return html`<div class="detail settings">
    <div class="headline"><h1>Settings</h1><span class="muted">${project} · version ${d.settings_version}</span></div>

    <section><h2>Setup</h2>
      <${SetupOverview} setup=${d.setup} onFix=${fix} />
      <p class="muted small">Fix opens the section that sets it up.</p>
    </section>

    <section ref=${at("project")}><h2>Project</h2>
      <table class="tbl kv"><tbody>
        <tr><th>Key</th><td>${d.project.key}</td></tr><tr><th>Name</th><td>${d.project.name}</td></tr>
        <tr><th>Active in Claude Code</th><td>${d.project.active ? "yes" : html`no
          <button type="button" class="btn small" disabled=${busy} onClick=${makeActive}>Make active</button>`}</td></tr>
      </tbody></table>
      <div class="actions"><button type="button" class="btn" onClick=${() => { location.hash = "#/setup"; }}>All projects…</button></div>
    </section>

    <section ref=${at("tracker")}><h2>Tracker <${Scope} project /></h2>
      ${tr.type ? html`<table class="tbl kv"><tbody>
        <tr><th>Type</th><td>${tr.type}</td></tr>
        <tr><th>Access</th><td>${tr.access === "mcp" ? "MCP server" : tr.access === "api" ? "API token" : tr.access || "—"}</td></tr>
        ${(tr.fields[tr.type] || []).map((f) => html`<tr key=${f.name}><th>${f.label}</th>
          <td>${tr[f.name] || "—"}</td></tr>`)}
        <tr><th>Token</th><td>${tr.token === "set" ? "•••••••• set" : html`<span class="warn">missing</span>`}</td></tr>
      </tbody></table>` : html`<p class="muted">No tracker set.</p>`}
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editTracker}>Edit tracker…</button></div>
    </section>

    <section ref=${at("test-management")}><h2>Test management <${Scope} project /></h2>
      <${TmSection} d=${d} project=${project} base=${base} busy=${busy} guard=${guard} />
    </section>

    <section ref=${at("apps")}><h2>Apps <${Scope} project /></h2>
      <p class="muted">What is tested and what drives it: a web app in a browser, or a desktop client.</p>
      <table class="tbl">
        <thead><tr><th>App</th><th>Kind</th><th>Driver</th><th>Description</th><th></th></tr></thead>
        <tbody>${d.apps.map((a) => html`<tr key=${a.name}>
          <td><b>${a.name}</b>${a.default ? html` <span class="muted small">(default)</span>` : null}</td>
          <td>${a.kind}</td>
          <td>${driverName(a.driver) || html`<span class="muted">${a.effective_driver
            ? `${driverName(a.effective_driver)} (this machine's)` : "not set"}</span>`}</td>
          <td>${a.description || html`<span class="muted">—</span>`}${(() => {
            const mine = d.system_integrations.filter((r) => r.app === a.name);
            return mine.length ? html`<div class="muted small">System Integrations: ${mine.map((r) => r.name).join(", ")}</div>` : null;
          })()}</td>
          <td class="buttons"><button type="button" class="btn small" disabled=${busy} onClick=${editApp(a)}>Edit…</button>
            ${a.default ? null : html`<button type="button" class="btn small" disabled=${busy} onClick=${removeApp(a)}>Remove…</button>`}</td>
        </tr>`)}</tbody></table>
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editApp(null)}>Add app…</button></div>
      <label class="field">Browser driver for the project <select value=${d.browser_driver || ""} disabled=${busy}
          onChange=${(e) => setDriver(e.target.value)()}>
        <option value="">each person's own (This machine)</option>
        ${d.machine.choices.browser_driver.map((c) => html`<option key=${c} value=${c}>${driverName(c)}</option>`)}
      </select></label>
      ${Object.entries(d.setup.commands).map(([id, text]) => html`<div key=${id}>
        <p class="muted small">${id === "playwright_mcp" ? "So the Playwright MCP driver can log in by itself, in Claude Code's settings:"
          : "To drive the desktop app, on this machine:"}</p><${CopyCommand} text=${text} /></div>`)}
    </section>

    <section ref=${at("environments")}><h2>Environments <${Scope} project /></h2>
      ${d.environments.map((e) => html`<div class="card env" key=${e.name}>
        <div class="headline"><h3>${e.name}</h3>
          <span class="muted">${FLAG_WORDS[e.exploration] || e.exploration}${e.exploration_set ? "" : " (default)"}</span>
          <span class="buttons"><button type="button" class="btn small" disabled=${busy} onClick=${editEnv(e)}>Edit…</button>
            <button type="button" class="btn small" disabled=${busy} onClick=${removeEnv(e)}>Remove…</button></span></div>
        <table class="tbl kv"><tbody>${d.apps.map((a) => html`<tr key=${a.name}><th>${a.name}</th>
          <td>${addressText(e.addresses[a.name]) || html`<span class="warn">no address</span>`}
            <button type="button" class="btn small" disabled=${busy} onClick=${setAddress(e, a)}>Set address…</button></td></tr>`)}
        </tbody></table>
        <h4>Rules</h4>
        ${e.rules.length ? html`<table class="tbl">
          <thead><tr><th>When</th><th>What to do</th><th>Undo after</th><th>Applies to</th><th>For</th><th></th></tr></thead>
          <tbody>${e.rules.map((r) => html`<tr key=${r.level + r.id}>
            <td>${r.when}</td><td><b>${r.id}</b> ${r.do}</td><td>${r.undo || html`<span class="muted">—</span>`}</td>
            <td>${scopeText(r.for)}</td><td>${r.level === "team" ? "project" : "only you"}</td>
            <td class="buttons"><button type="button" class="btn small" disabled=${busy} onClick=${removeRule(e, r)}>Remove…</button></td>
          </tr>`)}</tbody></table>` : html`<p class="muted small">No rules: nothing to do before or while using ${e.name}.</p>`}
        <div class="actions"><button type="button" class="btn small" disabled=${busy} onClick=${addRule(e)}>Add rule…</button></div>
      </div>`)}
      ${!d.environments.length ? html`<p class="muted">No environments yet.</p>` : null}
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editEnv(null)}>Add environment</button></div>
    </section>

    <section ref=${at("system-integrations")}><h2>System Integrations <${Scope} project /></h2>
      <p class="muted">Other systems the project, or one app, hands work to. On an environment with a pair, the explorer
        also checks the effect there, with that system's own login and driver; a named system is checked by hand.</p>
      ${d.system_integrations.length ? html`<table class="tbl">
        <thead><tr><th>Name</th><th>Used by</th><th>Target</th><th>For</th><th>Environments</th><th></th></tr></thead>
        <tbody>${d.system_integrations.map((r) => html`<tr key=${r.name}>
          <td><b>${r.name}</b></td>
          <td>${r.app || "the project"}</td>
          <td>${targetText(r.target, project)}</td>
          <td>${r.for || html`<span class="muted">—</span>`}</td>
          <td>${Object.entries(r.pairs).map(([ours, theirs]) => html`<div key=${ours} class="small">${ours} → ${
            theirs === "manual" ? "check manually" : theirs || html`<span class="muted">not followed</span>`}</div>`)}</td>
          <td class="buttons"><button type="button" class="btn small" disabled=${busy} onClick=${editIntegration(r)}>Edit…</button>
            <button type="button" class="btn small" disabled=${busy} onClick=${removeIntegration(r)}>Remove…</button></td>
        </tr>`)}</tbody></table>` : html`<p class="muted small">None yet.</p>`}
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editIntegration(null)}>Add System Integration…</button></div>
    </section>

    <section ref=${at("secrets")}><h2>Secrets <${Scope} /></h2>
      <p class="muted">Logins and tokens. Their values are stored on this machine only and never shown: set, replace or
        forget them here.</p>
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${addLogin}>Add login…</button></div>
      ${d.secrets.filter((s) => s.kind === "tracker").map((s) => html`<table class="tbl kv" key=${s.alias}><tbody>
        <tr><th>${s.label}</th><td>${s.fields[0].set ? "•••••••• set" : html`<span class="warn">missing</span>`}
          ${cellButtons(s, s.fields[0], null)}</td></tr></tbody></table>`)}
      ${d.secrets.filter((s) => s.kind === "credential").map((s) => html`<div class="card login" key=${s.alias}>
        <div class="headline"><h3>${s.alias}</h3><span class="muted">${s.label}</span></div>
        <table class="tbl grid">
          <thead><tr><th></th><th>All environments</th>${d.environments.map((e) => html`<th key=${e.name}>${e.name} only</th>`)}</tr></thead>
          <tbody>${s.fields.map((f) => html`<tr key=${f.field}><th>${f.field}</th>
            <td>${f.set ? "••••••" : html`<span class="warn">missing</span>`} ${cellButtons(s, f, null)}</td>
            ${d.environments.map((e) => {
              const own = (s.envs[e.name] || {})[f.field];
              return html`<td key=${e.name}>${own ? "••••••" : html`<span class="muted">${f.set ? "uses all" : "missing"}</span>`}
                ${cellButtons(s, { field: f.field, set: own }, e.name)}</td>`;
            })}</tr>`)}</tbody></table>
        <p class="muted small">A run on an environment uses its own value when it has one, else the one for all
          environments.</p>
      </div>`)}
      ${!d.secrets.length ? html`<p class="muted">No secrets for this project.</p>` : null}
      ${(d.other_secrets || []).length ? html`<h3>Other secrets on this machine</h3>
        <p class="muted small">Stored here but not shown above: another project, a tool or an older name may still
          use them, so forget one only when you know nothing needs it.</p>
        <table class="tbl kv"><tbody>${d.other_secrets.map((o) => {
          const s = { alias: o.alias }, f = { field: null, set: true };
          const named = html`<span class="sr-only"> ${o.alias}</span>`;
          return html`<tr key=${o.alias}><th>${o.alias}</th><td>••••••
            ${o.login_name ? html`<span class="muted small">login name, not treated as a secret</span>` : null}
            <button type="button" class="btn small" disabled=${busy} onClick=${replace(s, f, null)}>Change…${named}</button>
            <button type="button" class="btn small" disabled=${busy} onClick=${forget(s, f, null)}>Forget…${named}</button>
          </td></tr>`;
        })}</tbody></table>` : null}
    </section>

    <section ref=${at("roles")}><h2>Roles <${Scope} project /></h2>
      <p class="muted">Who uses the app (admin, member, guest): explorers and runs log in as one of them.</p>
      ${Object.keys(d.roles).length ? html`<table class="tbl">
        <thead><tr><th>Role</th><th>Description</th><th>Login page</th><th></th></tr></thead>
        <tbody>${Object.entries(d.roles).map(([name, r]) => html`<tr key=${name}><td><b>${name}</b></td>
          <td>${r.description || html`<span class="muted">—</span>`}</td>
          <td>${r.login_url || html`<span class="muted">the app's start page</span>`}</td>
          <td class="buttons"><button type="button" class="btn small" disabled=${busy} onClick=${editRole(name)}>Edit…</button>
            <button type="button" class="btn small" disabled=${busy} onClick=${removeRole(name)}>Remove…</button></td>
        </tr>`)}</tbody></table>` : html`<p class="muted">No roles yet.</p>`}
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editRole(null)}>Add role…</button></div>
    </section>

    <section ref=${at("exploration")}><h2>Exploration <${Scope} project /></h2>
      <p class="muted">Safety limits for explorers, on every environment that allows exploration.</p>
      <table class="tbl kv"><tbody>${EXPLORATION.map(([k, label]) => html`<tr key=${k}><th>${label}</th>
        <td>${ex.values[k] !== undefined ? shown(ex.values[k])
          : html`<span class="muted">${shown(ex.defaults[k] === undefined ? [] : ex.defaults[k])} (default)</span>`}</td></tr>`)}
      </tbody></table>
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editExploration}>Edit limits…</button></div>
    </section>

    <section ref=${at("evidence")}><h2>Evidence <${Scope} project /></h2>
      ${Object.entries(ev.choices).map(([k, choices]) => html`<label class="field" key=${k}>${EVIDENCE_WORDS[k] || k}
        <select value=${ev.values[k] || ""} disabled=${busy} onChange=${(e) => setEvidence(k, e.target.value)()}>
          <option value="">${ev.defaults[k]} (default)</option>
          ${choices.map((c) => html`<option key=${c} value=${c}>${c}</option>`)}</select></label>`)}
      ${videoNote ? html`<p class="warn small">${videoNote}</p>` : null}
      <p class="muted small">Video: failures keeps a run's video only when it fails. Steps: full keeps the page's HTML after
        every step, for audits. Network: full keeps each step's network list.</p>
    </section>

    <section ref=${at("code")}><h2>Code <${Scope} project /></h2>
      <p class="muted">Local clones for code analysis, and where the automation code lives.</p>
      ${Object.keys(code.repos).length ? html`<table class="tbl">
        <thead><tr><th>Repo</th><th>Local path</th><th>Remote</th><th>Host</th><th></th></tr></thead>
        <tbody>${Object.entries(code.repos).map(([name, r]) => html`<tr key=${name}><td><b>${name}</b></td>
          <td>${r.path || html`<span class="muted">—</span>`}</td><td>${r.remote || html`<span class="muted">—</span>`}</td>
          <td>${r.host || html`<span class="muted">GitHub</span>`}</td>
          <td class="buttons"><button type="button" class="btn small" disabled=${busy} onClick=${editRepo(name)}>Edit…</button>
            <button type="button" class="btn small" disabled=${busy} onClick=${removeRepo(name)}>Remove…</button></td>
        </tr>`)}</tbody></table>` : html`<p class="muted">No repos yet.</p>`}
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editRepo(null)}>Add repo…</button></div>
      <table class="tbl kv"><tbody><tr><th>Automation code</th>
        <td>${code.automation_repo || html`<span class="muted">not set</span>`}
          <button type="button" class="btn small" disabled=${busy} onClick=${editAutomation}>Edit…<span class="sr-only"> automation code</span></button></td>
      </tr></tbody></table>
    </section>

    <section ref=${at("agents")}><h2>Agent models <${Scope} project /></h2>
      <p class="muted">The project's model and effort for each agent; your own choice under This machine wins.</p>
      <table class="tbl"><tbody>${ag.choices.agents.map((a) => html`<tr key=${a}><th>${a}</th>
        <td><label class="field">${a} model <select value=${(ag.values[a] || {}).model || ""} disabled=${busy}
            onChange=${(e) => setAgent(a, "model", e.target.value)()}>
          <option value="">default (${ag.defaults[a].model})</option>${ag.choices.models.map((c) => html`<option key=${c} value=${c}>${c}</option>`)}
        </select></label></td>
        <td><label class="field">${a} effort <select value=${(ag.values[a] || {}).effort || ""} disabled=${busy}
            onChange=${(e) => setAgent(a, "effort", e.target.value)()}>
          <option value="">default (${ag.defaults[a].effort || "Claude Code's"})</option>${ag.choices.efforts.map((c) => html`<option key=${c} value=${c}>${c}</option>`)}
        </select></label></td></tr>`)}</tbody></table>
    </section>

    <section ref=${at("who")}><h2>This machine <${Scope} /></h2>
      <p class="muted">Your own settings on this computer, for every project: who is testing, and your own choices.</p>
      <table class="tbl kv"><tbody>
        <tr><th>Browser driver</th><td><select aria-label="Browser driver" value=${d.machine.values.browser_driver || ""}
            disabled=${busy} onChange=${(e) => setMachine("browser_driver", e.target.value)()}>
          <option value="">not set</option>
          ${d.machine.choices.browser_driver.map((c) => html`<option key=${c} value=${c}>${c === "cli" ? "playwright-cli" : "Playwright MCP"}</option>`)}
        </select></td></tr>
        ${["user.name", "user.email", "ui.base_url"].map((k) => html`<tr key=${k}><th>${MACHINE_LABELS[k]}</th>
          <td>${d.machine.values[k] || html`<span class="muted">—</span>`}
            <button type="button" class="btn small" disabled=${busy} onClick=${editMachine(k)}>Edit…</button></td></tr>`)}
        ${agentKeys.map((k) => html`<tr key=${k}><th>${k.replace("agents.", "").replace(".", " · ")}</th>
          <td><select aria-label=${k} value=${d.machine.values[k] || ""} disabled=${busy}
              onChange=${(e) => setMachine(k, e.target.value)()}>
            <option value="">${teamDefault(k)}</option>
            ${d.machine.choices[k].map((c) => html`<option key=${c} value=${c}>${c}</option>`)}</select></td></tr>`)}
      </tbody></table>
      <h3>Machines</h3>
      <p class="muted">Where your browsers and drivers run: this computer (local), a Playwright server, a browser over
        CDP, or a Docker container Evisay starts. Only you see them.</p>
      <table class="tbl"><thead><tr><th>Machine</th><th>Kind</th><th>Where</th><th></th></tr></thead><tbody>
        ${d.machine.machines.map((m) => html`<tr key=${m.name}><td>${m.name}</td>
          <td>${m.kind}${m.drivable ? "" : html` <span class="muted small">not drivable yet (EVI-39)</span>`}</td>
          <td class="muted">${m.builtin ? "this computer" : [m.endpoint, m.image, m.network, m.port && `port ${m.port}`,
              m.host && `${m.host}${m.via ? ` via ${m.via}` : ""}`].filter(Boolean).join(" · ") || "—"}</td>
          <td class="buttons">${m.kind === "docker" ? html`
            <button type="button" class="btn small" disabled=${busy} onClick=${startMachine(m.name)}>Start<span class="sr-only"> ${m.name}</span></button>
            <button type="button" class="btn small" disabled=${busy} onClick=${stopMachine(m.name)}>Stop<span class="sr-only"> ${m.name}</span></button>` : null}
            ${m.builtin ? null : html`<button type="button" class="btn small" disabled=${busy}
              onClick=${removeMachine(m.name)}>Remove…<span class="sr-only"> ${m.name}</span></button>`}</td></tr>`)}
      </tbody></table>
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${addMachine}>Add machine…</button></div>
      <h3>Where ${project}'s apps run</h3>
      <p class="muted small">For you only; local unless you choose a machine.</p>
      <table class="tbl"><thead><tr><th>Environment</th>${d.apps.map((a) => html`<th key=${a.name}>${a.name}</th>`)}</tr></thead>
        <tbody>${d.environments.map((e) => html`<tr key=${e.name}><th>${e.name}</th>${d.apps.map((a) => html`<td key=${a.name}>
          <label><span class="sr-only">Machine for ${a.name} on ${e.name}</span><select aria-label=${`Machine for ${a.name} on ${e.name}`} disabled=${busy}
            value=${((d.machine_for || {})[e.name] || {})[a.name] || "local"}
            onChange=${(ev) => useMachine(e.name, a.name, ev.target.value)()}>
            ${d.machine.machines.filter((m) => m.drivable || m.name === ((d.machine_for || {})[e.name] || {})[a.name])
              .map((m) => html`<option key=${m.name} value=${m.name} disabled=${!m.drivable}>${m.name}${m.drivable ? ""
                : " (not drivable yet)"}</option>`)}
          </select></label></td>`)}</tr>`)}</tbody></table>
    </section>
  </div>`;
}

const MACHINE_KIND_LABELS = { "playwright-server": "Playwright server", cdp: "Browser over CDP", docker: "Docker container",
  screen: "Remote screen (not drivable yet)", runner: "Runner (not drivable yet)" };
const MACHINE_FIELDS = { "playwright-server": ["endpoint"], cdp: ["endpoint"], docker: ["image", "network", "port"],
  screen: ["host", "via"], runner: ["host", "via"] };
const MACHINE_FIELD_LABELS = { endpoint: "Endpoint", image: "Image", network: "Network", port: "Port", host: "Host", via: "Via" };
const MACHINE_FIELD_HINTS = { endpoint: "the ws or http address of the server or browser", image: "default: Evisay's Playwright image",
  network: "a Docker network to join (optional)", port: "host port of its Playwright server (default 3000)" };

function MachineAddBody({ kinds, close }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState(kinds[0]);
  const [values, setValues] = useState({});
  const fields = MACHINE_FIELDS[kind] || [];
  const body = { name: name.trim(), kind,
    ...Object.fromEntries(fields.map((f) => [f, (values[f] || "").trim()]).filter(([, v]) => v)) };
  return html`<form onSubmit=${(e) => { e.preventDefault(); if (body.name) close(body); }}>
    <h3>Add machine</h3>
    <label class="field">Name <input aria-label="Machine name" value=${name} placeholder="grid"
      onInput=${(e) => setName(e.target.value)} /><span class="muted small">Lower-case letters, digits, '-' or '_'.</span></label>
    <label class="field">Kind <select aria-label="Kind" value=${kind} onChange=${(e) => setKind(e.target.value)}>
      ${kinds.map((k) => html`<option key=${k} value=${k}>${MACHINE_KIND_LABELS[k] || k}</option>`)}</select></label>
    ${fields.map((f) => f === "via"
      ? html`<label class="field" key=${f}>Via <select aria-label="Via" value=${values.via || ""}
          onChange=${(e) => setValues({ ...values, via: e.target.value })}><option value="">—</option>
          <option value="rdp">rdp</option><option value="vnc">vnc</option></select></label>`
      : html`<label class="field" key=${f}>${MACHINE_FIELD_LABELS[f]} <input aria-label=${MACHINE_FIELD_LABELS[f]}
          value=${values[f] || ""} onInput=${(e) => setValues({ ...values, [f]: e.target.value })} />
          ${MACHINE_FIELD_HINTS[f] ? html`<span class="muted small">${MACHINE_FIELD_HINTS[f]}</span>` : null}</label>`)}
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${!body.name}>Save</button>
    </div>
  </form>`;
}

function SessionBody({ title, sessions, close }) {
  const [session, setSession] = useState((sessions || [])[0] || "");
  return html`<form onSubmit=${(e) => { e.preventDefault(); if (session.trim()) close(session.trim()); }}>
    <h3>Read the authenticator key: ${title}</h3>
    <p class="muted small">Open the 2FA setup page (the one with the QR code) in a Playwright CLI session; Evisay reads
      the key from it and stores it on this machine. The key is never shown.</p>
    <label class="field">Session <input aria-label="Session" list="browser-sessions" value=${session}
      placeholder="default" onInput=${(e) => setSession(e.target.value)} />
      <datalist id="browser-sessions">${(sessions || []).map((n) => html`<option key=${n} value=${n} />`)}</datalist></label>
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${!session.trim()}>Read the key</button>
    </div>
  </form>`;
}

function MachineTextBody({ label, value: v0, close }) {
  const [value, setValue] = useState(v0);
  return html`<form onSubmit=${(e) => { e.preventDefault(); close(value.trim()); }}>
    <h3>${label}</h3>
    <label class="field">${label} <input aria-label=${label} value=${value} onInput=${(e) => setValue(e.target.value)} /></label>
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary">Save</button>
    </div>
  </form>`;
}

// Test management, in steps that each save on their own: tool, server, project, statuses, what is attached to
// results, reach and sync. A later step says what it waits for. Checks are the server's (as `evisay project set`).
const KIND_WORDS = { final_screenshot: "Final screenshot", step_screenshots: "Screenshot of every step", video: "Video",
                     console: "Console log", network: "Network list", a11y: "Accessibility snapshot" };
const KIND_NEEDS = { final_screenshot: "screenshot", step_screenshots: "screenshot", video: "video", console: "console",
                     network: "network", a11y: "a11y" };
const RESULT_WORDS = { pass: "Passed", fail: "Failed", blocked: "Blocked", data_issue: "Data issue", not_run: "Not run" };
// what an imported test becomes (the stored names are older: ready is approved, needs_work is a draft)
const GROUP_WORDS = { ready: "approved", needs_work: "draft", needs_change: "approved, marked needs change",
  obsolete: "obsolete", skip: "skip (not imported)" };
const DIRECTION_WORDS = { from_tool: "from the tool", to_tool: "to the tool", both: "both ways" };
const TRUTH_WORDS = { tool: "the tool", evisay: "Evisay", ask: "ask each time" };
const waiting = (text) => html`<span class="muted">${text}</span>`;
// what each Evisay state exports as (null: not exported, "": keep the tool's status, else the tool's status name)
const EXPORT_WORDS = { approved: "approved", needs_change: "approved, marked needs change", draft: "draft", obsolete: "obsolete" };
const DEFAULT_EXPORT = { approved: "", needs_change: null, draft: null, obsolete: null };
const DEFAULT_AUTOMATED = { field: null, values: [], export: false, set_on_export: false };
const TOOL_AUTOMATED = { "allure-testops": 'TestOps "automated" flag', "xray-cloud": "test type kind (Gherkin, Unstructured)",
                         testrail: "not set — BDD scenarios without steps are skipped" };
const exportText = (rows) => {
  const r = { ...DEFAULT_EXPORT, ...(rows || {}) };
  const mapped = Object.keys(EXPORT_WORDS).filter((k) => r[k] !== null && r[k] !== undefined)
    .map((k) => `${EXPORT_WORDS[k]} → ${r[k] === "" ? "keep the tool's status" : r[k]}`);
  const some = Object.keys(EXPORT_WORDS).some((k) => r[k] === null || r[k] === undefined);
  return [...mapped, ...(some ? [mapped.length ? "others not exported" : "nothing exported"] : [])].join(" · ");
};
const automatedText = (rule, tool) => {
  const a = { ...DEFAULT_AUTOMATED, ...(rule || {}) };
  const how = a.field ? `${a.field}${a.values.length ? ` = ${a.values.join(", ")}` : ""}` : (TOOL_AUTOMATED[tool] || "not set");
  return `${how} · ${a.export ? "exported" : "not exported"}${a.set_on_export ? " and marked automated in the tool" : ""}`;
};

function TmSection({ d, project, base, busy, guard }) {
  const [lists, setLists] = useState(null);
  const [reached, setReached] = useState(null);
  const tm = d.test_management;
  const c = d.tm_choices;
  const other = tm.tool && !c.tools.includes(tm.tool);
  const save = (body, done) => guard(async () => {
    await post(`/api/p/${enc(project)}/settings/test-management`, { ...base, ...body });
    notify(done);
  });
  const saveSync = (body, done) => guard(async () => {
    await post(`/api/p/${enc(project)}/settings/test-management/sync`, { ...base, ...body });
    notify(done);
  });
  const chooseTool = guard(async () => {
    const v = await openDialog(ToolBody, { tool: tm.tool || "", tools: c.tools });
    if (!v || v.tool === tm.tool) return;
    await post(`/api/p/${enc(project)}/settings/test-management`, { ...base, tool: v.tool, server: "", project: "" });
    notify(v.tool ? `Tool: ${v.tool}` : "No test-management tool");
  });
  const chooseServer = guard(async () => {
    for (;;) {
      const found = await get(`/api/p/${enc(project)}/settings/test-management/servers?tool=${enc(tm.tool)}`);
      const v = await openDialog(ServerBody, { tool: tm.tool, server: tm.server || "", found, other });
      if (!v) return;
      if (v.again) continue;
      await post(`/api/p/${enc(project)}/settings/test-management`, { ...base, server: v.server });
      notify(`Server: ${v.server}`);
      return;
    }
  });
  const loadLists = async () => {
    const v = await post(`/api/p/${enc(project)}/settings/test-management/lists`, {});
    setLists(v);
    return v;
  };
  const editProject = guard(async () => {
    const v = await openDialog(ProjectBody, { tm, lists, load: loadLists });
    if (v) { await post(`/api/p/${enc(project)}/settings/test-management`, { ...base, ...v }); notify("Project saved"); }
  });
  const editResults = guard(async () => {
    const v = await openDialog(ResultStatusBody, { statuses: tm.statuses || {}, defaults: c.default_statuses[tm.tool] || {},
                                                   required: other, offered: (lists && lists.statuses) || [] });
    if (v) { await post(`/api/p/${enc(project)}/settings/test-management`, { ...base, statuses: v }); notify("Result statuses saved"); }
  });
  const sync = { enabled: false, direction: "from_tool", source_of_truth: "ask", interval_hours: 4, statuses: {}, folders: {},
                 ...(tm.sync || {}) };
  const editItems = guard(async () => {
    const v = await openDialog(ItemStatusBody, { statuses: sync.statuses || {} });
    if (v) { await post(`/api/p/${enc(project)}/settings/test-management/sync`, { ...base, statuses: v }); notify("Item statuses saved"); }
  });
  const withLists = async () => lists || (await loadLists().catch(() => null)) || {};
  const editExport = guard(async () => {
    const l = await withLists();
    // TestRail's list is its result statuses (Passed, Failed…), not statuses a test can have: offer none, type one
    const offered = tm.tool === "testrail" ? [] : l.statuses || [];
    const v = await openDialog(ExportStatusesBody, { rows: sync.export || DEFAULT_EXPORT, offered });
    if (v) { await post(`/api/p/${enc(project)}/settings/test-management/sync`, { ...base, export: v }); notify("Export statuses saved"); }
  });
  const editAutomated = guard(async () => {
    const l = await withLists();
    const v = await openDialog(AutomatedBody, { tool: tm.tool, rule: sync.automated || DEFAULT_AUTOMATED, fields: l.automation_fields || [],
                                                                reason: l.automation_reason || "" });
    if (v) { await post(`/api/p/${enc(project)}/settings/test-management/sync`, { ...base, automated: v }); notify("Automated tests saved"); }
  });
  const checkReach = guard(async () => {
    setReached(await post(`/api/p/${enc(project)}/settings/test-management/reach`, {}));
  });
  // what the project's drivers capture: each app's driver, else the project's browser driver
  const appDrivers = d.apps.map((a) => [a.name, a.driver || a.effective_driver || d.browser_driver]).filter(([, x]) => x);
  const lacking = (k) => appDrivers.filter(([, x]) => !(c.captures[x] || []).includes(KIND_NEEDS[k])).map(([n]) => n);
  const evidence = tm.evidence || { passed: [], failed: [] };
  const toggle = (verdict, k) => {
    const now = new Set(evidence[verdict] || []);
    if (now.has(k)) now.delete(k); else now.add(k);
    const next = { ...evidence, [verdict]: c.evidence_kinds.filter((x) => now.has(x)) };
    return save({ evidence: { passed: next.passed || [], failed: next.failed || [] } }, "Attachments saved");
  };
  const hasMcp = appDrivers.some(([, x]) => x === "mcp");
  const attachNote = { unverified: "Not yet confirmed with this server.",
                       depends: "Depends on the server: the publisher says in its preview if it can't attach." }[c.attach];
  const statusText = (m) => Object.entries(m || {}).map(([k, v]) => `${RESULT_WORDS[k] || k} → ${v}`).join(" · ");
  const items = Object.entries(sync.statuses || {});
  const noServer = !tm.server ? waiting(tm.tool ? "Choose a server first" : "Choose a tool first") : null;
  return html`${tm.server && !tm.project ? html`<p class="warn">Not ready to publish: the tool's project is not set.</p>` : null}
    <table class="tbl kv"><tbody>
      <tr><th>Tool</th><td>${tm.tool || waiting("not set")}
        <button type="button" class="btn small" disabled=${busy} onClick=${chooseTool}>Choose tool…</button></td></tr>
      <tr><th>Server</th><td>${!tm.tool ? waiting("Choose a tool first") : html`${tm.server || waiting("not set")}
        <button type="button" class="btn small" disabled=${busy} onClick=${chooseServer}>Choose server…</button>`}</td></tr>
      <tr><th>Project in the tool</th><td>${noServer || html`${tm.project || waiting("not set")}${tm.folder_root
          ? html` <span class="muted small">folder ${tm.folder_root}</span>` : null}
        <button type="button" class="btn small" disabled=${busy} onClick=${editProject}>Edit project…</button>`}</td></tr>
      <tr><th>Result statuses</th><td>${!tm.tool ? waiting("Choose a tool first") : html`${statusText(tm.statuses) ||
          waiting(other ? "needed: the tool's names for passed, failed and blocked" : "the tool's own")}
        <button type="button" class="btn small" disabled=${busy} onClick=${editResults}>Edit result statuses…</button>`}
        <div class="muted small">What a run's verdict becomes in the tool.</div></td></tr>
    </tbody></table>

    <h3>Attach to results</h3>
    ${noServer || (c.attach === "no"
      ? html`<p class="muted">This server can't attach files. Results go as text: verdict, actual result, comments.</p>`
      : html`${attachNote ? html`<p class="muted small">${attachNote}</p>` : null}
        <table class="tbl grid"><thead><tr><th></th><th>Passed</th><th>Failed</th><th></th></tr></thead><tbody>
          <tr><td>Step results and actual text</td><td>always</td><td>always</td><td></td></tr>
          ${c.evidence_kinds.map((k) => {
            const missing = lacking(k);
            const none = appDrivers.length > 0 && missing.length === appDrivers.length;
            const note = none ? "None of this project's drivers captures it"
              : missing.length ? `Not captured by: ${missing.join(", ")}`
              : k === "video" && hasMcp ? "Playwright MCP records video only with --caps devtools." : "";
            return html`<tr key=${k}><td>${KIND_WORDS[k]}</td>
              ${["passed", "failed"].map((verdict) => html`<td key=${verdict}><input type="checkbox"
                aria-label=${`${KIND_WORDS[k]} when ${verdict}`} disabled=${busy || none}
                checked=${(evidence[verdict] || []).includes(k)} onChange=${toggle(verdict, k)} /></td>`)}
              <td class="muted small">${note}</td></tr>`;
          })}
        </tbody></table>`)}

    <h3>Reach</h3>
    ${noServer || html`<p>${reached ? html`<b>${reached.way === "direct" ? "Evisay reads it itself"
        : reached.way === "carried" ? "Claude Code relays it" : "Not set up"}</b>
        <span class="muted small"> ${reached.reason || ""}</span>` : waiting("Not checked yet.")}
      <button type="button" class="btn small" disabled=${busy} onClick=${checkReach}>Check again</button></p>
      <p class="muted small">Direct: Evisay starts the server itself to import and list. Relayed: an agent in Claude Code
        reads it for Evisay. Checking starts the server once.</p>`}

    <h3>Sync</h3>
    ${noServer || (!tm.project ? waiting("Set the project first") : null) || html`<div class="field-row">
      <label><input type="checkbox" aria-label="Sync on" checked=${!!sync.enabled} disabled=${busy}
        onChange=${saveSync({ enabled: !sync.enabled }, sync.enabled ? "Sync off" : "Sync on")} /> Sync on</label>
      <label class="field">Direction <select aria-label="Direction" value=${sync.direction} disabled=${busy}
          onChange=${(e) => saveSync({ direction: e.target.value }, "Sync direction saved")()}>
        ${Object.entries(DIRECTION_WORDS).map(([k, w]) => html`<option key=${k} value=${k}>${w}</option>`)}</select></label>
      <label class="field">Source of truth <select aria-label="Source of truth" value=${sync.source_of_truth} disabled=${busy}
          onChange=${(e) => saveSync({ source_of_truth: e.target.value }, "Source of truth saved")()}>
        ${Object.entries(TRUTH_WORDS).map(([k, w]) => html`<option key=${k} value=${k}>${w}</option>`)}</select></label>
      <label class="field">Every (hours) <input aria-label="Sync every hours" value=${String(sync.interval_hours)}
          disabled=${busy} onChange=${(e) => saveSync({ interval_hours: Number(e.target.value) || e.target.value },
                                                       "Sync interval saved")()} /></label>
    </div>
    <table class="tbl kv"><tbody>
      <tr><th>Item statuses</th><td>${items.length ? items.map(([k, g]) => `${k} → ${GROUP_WORDS[g] || g}`).join(" · ")
          : waiting("none")}
        <button type="button" class="btn small" disabled=${busy} onClick=${editItems}>Edit item statuses…</button>
        <div class="muted small">What a test's status in the tool means to Evisay (import).</div></td></tr>
      <tr><th>Export statuses</th><td>${exportText(sync.export)}
        <button type="button" class="btn small" disabled=${busy} onClick=${editExport}>Edit export statuses…</button>
        <div class="muted small">Which Evisay tests go to the tool, and with what status (export).</div></td></tr>
      <tr><th>Automated tests</th><td>${automatedText(sync.automated, tm.tool)}
        <button type="button" class="btn small" disabled=${busy} onClick=${editAutomated}>Edit automated tests…</button>
        <div class="muted small">How the tool marks a test as automated.</div></td></tr>
    </tbody></table>
    ${Object.keys(sync.folders || {}).length ? html`<p class="muted small">Folders: ${Object.entries(sync.folders)
      .map(([f, a]) => `${f} → ${a}`).join(" · ")} (changed in Claude Code: "set up test sync")</p>` : null}`}`;
}

function ToolBody({ tool, tools, close }) {
  const known = !tool || tools.includes(tool);
  const [pick, setPick] = useState(known ? tool : "other");
  const [name, setName] = useState(known ? "" : tool);
  const chosen = pick === "other" ? name.trim() : pick;
  const clear = !chosen && pick !== "other" && !!tool;  // set back to no tool
  return html`<form onSubmit=${(e) => { e.preventDefault(); if (chosen || clear) close({ tool: chosen }); }}>
    <h3>Test-management tool</h3>
    <label class="field">Tool <select aria-label="Tool" value=${pick} onChange=${(e) => setPick(e.target.value)}>
      <option value="">${tool ? "No test-management tool" : "choose…"}</option>
      ${tools.map((t) => html`<option key=${t} value=${t}>${t}</option>`)}
      <option value="other">Other…</option></select></label>
    ${pick === "other" ? html`<label class="field">Tool name <input aria-label="Tool name" value=${name}
        placeholder="qase" onInput=${(e) => setName(e.target.value)} />
      <span class="muted small">Lowercase letters, digits and dashes. Evisay's agents use its MCP server's own tools.</span></label>` : null}
    <p class="muted small">Changing the tool is refused while tests are linked to the current one.</p>
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${!chosen && !clear}>Save</button>
    </div>
  </form>`;
}

function ServerBody({ tool, server, found, other, close }) {
  const here = new Set(found.found.map((f) => f.id));
  const options = found.catalog.map((s) => [s.id, `${s.label}${here.has(s.id) ? " ✓ in Claude Code" : ""}`]);
  if (server && !options.some(([id]) => id === server)) options.unshift([server, server]);  // always the stored one
  const [v, setV] = useState(server || (other ? "" : (options[0] || [""])[0]));
  // a catalog tool may also go through a server outside the catalog: any server Claude Code has, saved by name
  const [own, setOwn] = useState(false);
  const [name, setName] = useState("");
  const chosen = own ? name.trim() : v;
  const recommended = found.catalog[0];
  const typed = (label, value, onInput) => html`<label class="field">${label} <input aria-label=${label}
      list="tm-configured" value=${value} placeholder="the MCP server's name in Claude Code" onInput=${onInput} />
    <datalist id="tm-configured">${found.configured.map((n) => html`<option key=${n} value=${n} />`)}</datalist>
    <span class="muted small">Its name as Claude Code lists it; a teammate's server may be named here before it is added.</span></label>`;
  return html`<form onSubmit=${(e) => { e.preventDefault(); if (chosen) close({ server: chosen }); }}>
    <h3>${tool} server</h3>
    ${other ? typed("Server", v, (e) => setV(e.target.value.trim()))
    : html`<label class="field">Server <select aria-label="Server" value=${own ? "other" : v}
        onChange=${(e) => { const x = e.target.value; setOwn(x === "other"); if (x !== "other") setV(x); }}>
      ${options.map(([id, label]) => html`<option key=${id} value=${id}>${label}</option>`)}
      <option value="other">Another server in Claude Code…</option></select></label>
      ${own ? html`${typed("Server name", name, (e) => setName(e.target.value))}
        <p class="muted small">Agents read through it freely; anything else it does waits for your approval.</p>` : null}`}
    ${!other && !own && !found.found.length && recommended ? html`<p class="warn small">No ${tool} server in Claude Code.</p>
      <p class="muted small">Add the recommended one, then Check again:</p><${CopyCommand} text=${recommended.install} />` : null}
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close({ again: true })}>Check again</button>
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${!chosen}>Save</button>
    </div>
  </form>`;
}

function ProjectBody({ tm, lists, load, close }) {
  const [v, setV] = useState({ project: tm.project || "", folder_root: tm.folder_root || "" });
  const [got, setGot] = useState(lists);
  const set = (k) => (e) => { const x = e.target.value; setV((now) => ({ ...now, [k]: x })); };
  const projects = (got && got.projects) || [];
  return html`<form onSubmit=${(e) => { e.preventDefault(); if (v.project.trim()) close({ project: v.project.trim(), folder_root: v.folder_root.trim() }); }}>
    <h3>Project in ${tm.tool}</h3>
    ${projects.length ? html`<label class="field">Project in the tool <select aria-label="Project in the tool" value=${v.project}
        onChange=${set("project")}><option value="">choose…</option>
        ${projects.map((p) => html`<option key=${p.id} value=${p.id}>${p.name} (${p.id})</option>`)}</select></label>`
      : html`<label class="field">Project in the tool <input aria-label="Project in the tool" value=${v.project}
          onInput=${set("project")} /><span class="muted small">The tool's project id or key, e.g. 1 in TestRail or SHOP in Xray.</span></label>`}
    <button type="button" class="btn small" onClick=${async () => setGot(await load())}>Load from the server</button>
    ${got && got.reason ? html`<p class="muted small">${got.reason}</p>` : null}
    <label class="field">Folder for Evisay's tests (optional) <input aria-label="Folder" value=${v.folder_root}
      onInput=${set("folder_root")} /></label>
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${!v.project.trim()}>Save</button>
    </div>
  </form>`;
}

function ResultStatusBody({ statuses, defaults, required, offered, close }) {
  const [v, setV] = useState(Object.fromEntries(Object.keys(RESULT_WORDS).map((k) => [k, statuses[k] || ""])));
  const missing = required && ["pass", "fail", "blocked"].some((k) => !v[k].trim());
  return html`<form onSubmit=${(e) => { e.preventDefault(); if (!missing) close(Object.fromEntries(
      Object.entries(v).map(([k, x]) => [k, x.trim()]).filter(([, x]) => x))); }}>
    <h3>Result statuses (Evisay → tool)</h3>
    <datalist id="tm-offered">${offered.map((o) => html`<option key=${o} value=${o} />`)}</datalist>
    ${Object.entries(RESULT_WORDS).map(([k, word]) => html`<label class="field" key=${k}>${word}${
        required && ["pass", "fail", "blocked"].includes(k) ? " *" : ""} <input aria-label=${word} list="tm-offered"
        value=${v[k]} placeholder=${defaults[k] || ""} onInput=${(e) => { const x = e.target.value; setV((now) => ({ ...now, [k]: x })); }} /></label>`)}
    <p class="muted small">Empty: the tool's own name${required ? " (an Other tool needs passed, failed and blocked)" : ""}.</p>
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${missing}>Save</button>
    </div>
  </form>`;
}

function ItemStatusBody({ statuses, close }) {
  const [rows, setRows] = useState(Object.entries(statuses).map(([name, group]) => ({ name, group })));
  const put = (i, k, x) => setRows((now) => now.map((r, j) => (j === i ? { ...r, [k]: x } : r)));
  return html`<form onSubmit=${(e) => { e.preventDefault(); close(Object.fromEntries(
      rows.filter((r) => r.name.trim() && r.group).map((r) => [r.name.trim(), r.group]))); }}>
    <h3>Item statuses (tool → Evisay)</h3>
    <p class="muted small">Each of the tool's test statuses, and what it means to Evisay when syncing.</p>
    ${rows.map((r, i) => html`<div class="field-row" key=${i}>
      <label class="field">Tool status ${i + 1} <input aria-label=${`Tool status ${i + 1}`} value=${r.name}
        onInput=${(e) => put(i, "name", e.target.value)} /></label>
      <label class="field">Means ${i + 1} <select aria-label=${`Means ${i + 1}`} value=${r.group}
          onChange=${(e) => put(i, "group", e.target.value)}><option value="">choose…</option>
        ${Object.entries(GROUP_WORDS).map(([k, w]) => html`<option key=${k} value=${k}>${w}</option>`)}</select></label>
      <button type="button" class="btn small" onClick=${() => setRows((now) => now.filter((_, j) => j !== i))}>Remove</button>
    </div>`)}
    <button type="button" class="btn small" onClick=${() => setRows((now) => [...now, { name: "", group: "" }])}>Add row</button>
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary">Save</button>
    </div>
  </form>`;
}

const NONE = "__none", KEEP = "__keep", OTHER = "__other";

function ExportStatusesBody({ rows, offered, close }) {
  const start = (k) => {
    const x = rows[k];
    if (x === null || x === undefined) return { pick: NONE, text: "" };
    if (x === "") return { pick: KEEP, text: "" };
    return offered.includes(x) ? { pick: x, text: "" } : { pick: OTHER, text: x };
  };
  const [v, setV] = useState(Object.fromEntries(Object.keys(EXPORT_WORDS).map((k) => [k, start(k)])));
  const put = (k, part) => setV((now) => ({ ...now, [k]: { ...now[k], ...part } }));
  const value = (k) => (v[k].pick === NONE ? null : v[k].pick === KEEP ? "" : v[k].pick === OTHER ? v[k].text.trim() : v[k].pick);
  const missing = Object.keys(EXPORT_WORDS).some((k) => v[k].pick === OTHER && !v[k].text.trim());
  return html`<form onSubmit=${(e) => { e.preventDefault(); if (!missing) close(Object.fromEntries(
      Object.keys(EXPORT_WORDS).map((k) => [k, value(k)]))); }}>
    <h3>Export statuses (Evisay → tool)</h3>
    <p class="muted small">What each kind of Evisay test is exported as. "Don't export" never creates a test in the tool and
      leaves one already there as it is.</p>
    ${Object.entries(EXPORT_WORDS).map(([k, word]) => html`<div class="field-row" key=${k}>
      <label class="field">${word} <select aria-label=${`Export ${word}`} value=${v[k].pick}
          onChange=${(e) => put(k, { pick: e.target.value })}>
        <option value=${NONE}>don't export</option><option value=${KEEP}>keep the tool's status</option>
        ${offered.map((s) => html`<option key=${s} value=${s}>${s}</option>`)}
        <option value=${OTHER}>${offered.length ? "another status…" : "a status named…"}</option></select></label>
      ${v[k].pick === OTHER ? html`<label class="field">Status for ${word} <input aria-label=${`Status for ${word}`}
        value=${v[k].text} onInput=${(e) => put(k, { text: e.target.value })} /></label>` : null}
    </div>`)}
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${missing}>Save</button>
    </div>
  </form>`;
}

function AutomatedBody({ tool, rule, fields, reason, close }) {
  const fixed = tool === "allure-testops" || tool === "xray-cloud";  // the tool marks them its own way: not configurable
  const [v, setV] = useState({ ...rule, values: [...(rule.values || [])] });
  const [text, setText] = useState((rule.values || []).join(", "));
  const [other, setOther] = useState(!!rule.field && !fields.some((f) => f.field === rule.field));  // a field not in the list
  const listed = other ? undefined : fields.find((f) => f.field === v.field);
  const put = (part) => setV((now) => ({ ...now, ...part }));
  const flip = (x) => put({ values: v.values.includes(x) ? v.values.filter((y) => y !== x) : [...v.values, x] });
  const typed = (s) => s.split(",").map((x) => x.trim()).filter(Boolean);
  const body = fixed ? { field: null, values: [], export: !!v.export, set_on_export: tool !== "xray-cloud" && !!v.set_on_export }
    : { field: v.field ? v.field.trim() : null, values: v.field ? (listed ? v.values : typed(text)) : [],
        export: !!v.export, set_on_export: !!v.set_on_export };
  if (!body.field) body.field = null;
  const noValues = !!body.field && !body.values.length;  // a field with no values would never match a test
  const pick = (value) => {
    if (value === OTHER) { setOther(true); put({ field: null, values: [] }); setText(""); }
    else { setOther(false); put({ field: value || null, values: [] }); }
  };
  return html`<form onSubmit=${(e) => { e.preventDefault(); if (!noValues) close(body); }}>
    <h3>Automated tests</h3>
    ${fixed ? html`<p class="muted small">How this tool marks automated tests: ${TOOL_AUTOMATED[tool]}. This is not configurable.
        ${tool === "xray-cloud" ? " Xray marks automated tests by test type; Evisay doesn't change it." : ""}</p>`
      : html`<p class="muted small">Which field of the tool marks a test as automated, and which of its values mean it is.</p>`}
    ${!fixed && fields.length ? html`<label class="field">Automated field <select aria-label="Automated field"
          value=${other ? OTHER : v.field || ""} onChange=${(e) => pick(e.target.value)}>
        <option value="">Use the tool's default</option>
        ${fields.map((f) => html`<option key=${f.field} value=${f.field}>${f.label}</option>`)}
        <option value=${OTHER}>another field…</option></select></label>
      ${listed ? html`<div class="field">Values that mean automated ${listed.options.map((o) => html`<label key=${o.value}>
        <input type="checkbox" aria-label=${`Automated value ${o.label}`} checked=${v.values.includes(o.value)}
          onChange=${() => flip(o.value)} /> ${o.label}</label>`)}</div>` : null}` : null}
    ${!fixed && (other || !fields.length) ? html`<label class="field">Field name <input aria-label="Field name" value=${v.field || ""}
          placeholder="empty: the tool's default" onInput=${(e) => put({ field: e.target.value || null })} /></label>` : null}
    ${!fixed && v.field && !listed ? html`<label class="field">Values (comma-separated) <input aria-label="Values"
        value=${text} onInput=${(e) => setText(e.target.value)} /></label>` : null}
    ${!fixed && !listed && reason ? html`<p class="muted small">${reason}</p>` : null}
    ${noValues ? html`<p class="warn small">Choose at least one value.</p>` : null}
    <label><input type="checkbox" aria-label="Export automated tests too" checked=${!!v.export}
      onChange=${() => put({ export: !v.export })} /> Export automated tests too</label>
    ${tool === "xray-cloud" ? null : html`<label><input type="checkbox" aria-label="When exporting an automated test, also mark it automated in the tool"
      checked=${!!v.set_on_export} onChange=${() => put({ set_on_export: !v.set_on_export })} />
      When exporting an automated test, also mark it automated in the tool</label>`}
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${noValues}>Save</button>
    </div>
  </form>`;
}

const addressText = (x) => (!x ? "" : x.url || [x.build && `build ${x.build}`, x.server && `server ${x.server}`]
  .filter(Boolean).join(" · "));
const scopeText = (scope) => {
  const parts = Object.entries(scope || {}).map(([k, v]) => `${k}: ${v.join(", ")}`);
  return parts.length ? parts.join(" · ") : "everything";
};

// An app: a name, its kind (fixed once added) and the driver that operates it.
function AppBody({ app, choices, close }) {
  const [v, setV] = useState({ name: app ? app.name : "", kind: app ? app.kind : "web", driver: app ? app.driver || "" : "",
                               description: app ? app.description || "" : "" });
  const put = (k) => (e) => { const x = e.target.value; setV((now) => ({ ...now, [k]: x, ...(k === "kind" ? { driver: "" } : {}) })); };
  return html`<form onSubmit=${(e) => { e.preventDefault(); if (v.name.trim()) close({ ...v, name: v.name.trim() }); }}>
    <h3>${app ? `Edit ${app.name}` : "Add app"}</h3>
    <label class="field">App name <input aria-label="App name" value=${v.name} disabled=${!!app} onInput=${put("name")} />
      <span class="muted small">Lower-case, e.g. web, admin, mobile. Test steps name it.</span></label>
    <label class="field">Kind <select aria-label="Kind" value=${v.kind} disabled=${!!app} onChange=${put("kind")}>
      ${choices.kinds.map((k) => html`<option key=${k} value=${k}>${k === "web" ? "web (a browser)" : "desktop (a client app)"}</option>`)}</select></label>
    <label class="field">Driver <select aria-label="Driver" value=${v.driver} onChange=${put("driver")}>
      <option value="">${v.kind === "web" ? "this machine's browser driver" : "not set"}</option>
      ${choices.drivers[v.kind].map((x) => html`<option key=${x} value=${x}>${choices.driver_names[x] || x}</option>`)}</select></label>
    <label class="field">Description <input aria-label="Description" value=${v.description} onInput=${put("description")} /></label>
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${!v.name.trim()}>Save</button>
    </div>
  </form>`;
}

const targetText = (t, project) => (t.system
  ? html`${t.system} <span class="muted small">(no UI: check manually)</span>${t.link ? html` <a href=${t.link} target="_blank" rel="noopener">link</a>` : null}`
  : html`${t.project && t.project !== project ? `${t.project} / ` : ""}${t.app}`);

// A System Integration, whole: who uses it, the target (an app Evisay knows, or a named system), what flows through it,
// and each of our environments' pair. Only the pairs that differ from the same-named environment are sent.
function IntegrationBody({ row, apps, project, ours, targets, close }) {
  const t0 = row ? row.target : { project, app: "" };
  const [v, setV] = useState({ name: row ? row.name : "", app: row ? row.app || "" : "", for: row ? row.for : "",
    kind: t0.system ? "system" : "app", project: t0.project || project, tapp: t0.app || "",
    system: t0.system || "", link: t0.link || "", envs: row ? { ...row.environments } : {} });
  const put = (k) => (e) => { const x = e.target.value; setV((now) => ({ ...now, [k]: x, ...(k === "project" ? { tapp: "", envs: {} } : {}),
    ...(k === "kind" ? { envs: {} } : {}) })); };
  const tp = targets.find((x) => x.project === v.project) || { apps: [], environments: [] };
  const pick = (env) => (e) => { const x = e.target.value; setV((now) => {
    const envs = { ...now.envs };
    if (x === "") delete envs[env]; else envs[env] = x === "-" ? null : x;
    return { ...now, envs };
  }); };
  const chosen = (env) => (env in v.envs ? (v.envs[env] === null ? "-" : v.envs[env]) : "");
  const ready = v.name.trim() && (v.kind === "system" ? v.system.trim() : v.tapp);
  const submit = (e) => {
    e.preventDefault();
    if (!ready) return;
    const target = v.kind === "system" ? { system: v.system.trim(), link: v.link.trim() }
      : { app: v.tapp, ...(v.project !== project ? { project: v.project } : {}) };
    const environments = Object.fromEntries(Object.entries(v.envs).filter(([k, x]) => x !== k && (v.kind === "app" || x === null)));
    close({ name: v.name.trim(), app: v.app, for: v.for.trim(), target, environments, ...(row ? {} : { new: true }) });
  };
  return html`<form onSubmit=${submit}>
    <h3>${row ? `Edit ${row.name}` : "Add System Integration"}</h3>
    <label class="field">Integration name <input aria-label="Integration name" value=${v.name} disabled=${!!row} onInput=${put("name")} />
      <span class="muted small">Lower-case, e.g. payments.</span></label>
    <label class="field">Used by <select aria-label="Used by" value=${v.app} onChange=${put("app")}>
      <option value="">the whole project</option>
      ${apps.map((a) => html`<option key=${a} value=${a}>${a} only</option>`)}</select></label>
    <label class="field">Target <select aria-label="Target" value=${v.kind} onChange=${put("kind")}>
      <option value="app">an app Evisay knows</option><option value="system">a named system (no UI)</option></select></label>
    ${v.kind === "app" ? html`
      <label class="field">Target project <select aria-label="Target project" value=${v.project} onChange=${put("project")}>
        ${targets.map((x) => html`<option key=${x.project} value=${x.project}>${x.project} · ${x.name}</option>`)}</select></label>
      <label class="field">Target app <select aria-label="Target app" value=${v.tapp} onChange=${put("tapp")}>
        <option value="">choose…</option>
        ${tp.apps.map((a) => html`<option key=${a} value=${a}>${a}</option>`)}</select></label>` : html`
      <label class="field">System name <input aria-label="System name" value=${v.system} onInput=${put("system")} /></label>
      <label class="field">Link <input aria-label="Link" value=${v.link} placeholder="where to look: a web address" onInput=${put("link")} /></label>`}
    <label class="field">For <input aria-label="For" value=${v.for} placeholder="order processing, authorization" onInput=${put("for")} /></label>
    <h4>Environments</h4>
    ${ours.map((env) => html`<label class="field" key=${env}>${env} → <select aria-label=${`Pair for ${env}`} value=${chosen(env)} onChange=${pick(env)}>
      ${v.kind === "app" ? html`<option value="">${tp.environments.includes(env) ? `${env} (same name)` : "not followed (no same name)"}</option>
        ${tp.environments.filter((x) => x !== env).map((x) => html`<option key=${x} value=${x}>${x}</option>`)}`
        : html`<option value="">check manually</option>`}
      <option value="-">not followed</option></select></label>`)}
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${!ready}>Save</button>
    </div>
  </form>`;
}

// Where an app is in one environment: a url for a web app; a build (path or version) and maybe a server for a desktop app.
function AddressBody({ env, app, current, close }) {
  const [v, setV] = useState({ url: current.url || "", build: current.build || "", server: current.server || "" });
  const put = (k) => (e) => { const x = e.target.value; setV((now) => ({ ...now, [k]: x })); };
  const web = app.kind === "web";
  return html`<form onSubmit=${(e) => { e.preventDefault(); close(web ? { url: v.url.trim() } : { build: v.build.trim(), server: v.server.trim() }); }}>
    <h3>${app.name} on ${env}</h3>
    ${web ? html`<label class="field">URL <input aria-label="URL" value=${v.url} onInput=${put("url")} /></label>`
      : html`<label class="field">Build <input aria-label="Build" value=${v.build} onInput=${put("build")} />
          <span class="muted small">The installed app's path, or the version to install.</span></label>
        <label class="field">Server (optional) <input aria-label="Server" value=${v.server} onInput=${put("server")} /></label>`}
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${web ? !v.url.trim() : !v.build.trim()}>Save</button>
    </div>
  </form>`;
}

// A rule: something to do before using the environment (with an undo afterwards) or to keep doing while using it.
function RuleBody({ env, choices, close }) {
  const [v, setV] = useState({ id: "", when: "before", do: "", undo: "", kinds: [], level: "team" });
  const put = (k) => (e) => { const x = e.target.value; setV((now) => ({ ...now, [k]: x })); };
  const toggle = (k) => setV((now) => ({ ...now, kinds: now.kinds.includes(k) ? now.kinds.filter((x) => x !== k) : [...now.kinds, k] }));
  const submit = (e) => {
    e.preventDefault();
    if (!v.id.trim() || !v.do.trim()) return;
    close({ id: v.id.trim(), when: v.when, do: v.do.trim(), level: v.level, kinds: v.kinds,
            ...(v.when === "before" && v.undo.trim() ? { undo: v.undo.trim() } : {}) });
  };
  return html`<form onSubmit=${submit}>
    <h3>Rule for ${env}</h3>
    <label class="field">Rule id <input aria-label="Rule id" value=${v.id} placeholder="reserve" onInput=${put("id")} /></label>
    <label class="field">When <select aria-label="When" value=${v.when} onChange=${put("when")}>
      <option value="before">before using it (done once, in order)</option>
      <option value="while">while using it (kept the whole time)</option></select></label>
    <label class="field">What to do <textarea rows="2" aria-label="What to do" value=${v.do} onInput=${put("do")}></textarea></label>
    ${v.when === "before" ? html`<label class="field">Undo afterwards (optional) <input aria-label="Undo" value=${v.undo}
      onInput=${put("undo")} /></label>` : null}
    <fieldset class="field"><legend>Applies to (none ticked: everything)</legend>
      ${choices.kinds.map((k) => html`<label key=${k}><input type="checkbox" aria-label=${`Applies to ${k}`}
        checked=${v.kinds.includes(k)} onChange=${() => toggle(k)} /> ${k === "explore" ? "exploring" : k === "run" ? "runs" : "trial runs"}</label>`)}
    </fieldset>
    <label class="field">For <select aria-label="For" value=${v.level} onChange=${put("level")}>
      <option value="team">the project (everyone using it)</option>
      <option value="personal">only me (this machine)</option></select></label>
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${!v.id.trim() || !v.do.trim()}>Save</button>
    </div>
  </form>`;
}

const LOGIN_WORDS = { login: "user name and password", login_totp: "user name, password and 2FA code",
  api_token: "API token", api_key: "API key", oauth_client: "OAuth client", other: "another secret" };

// A login (or another credential) the tests use by name; its values are set afterwards, field by field.
function LoginBody({ types, close }) {
  const [v, setV] = useState({ alias: "", type: "login", description: "", purpose: "" });
  const put = (k) => (e) => { const x = e.target.value; setV((now) => ({ ...now, [k]: x })); };
  return html`<form onSubmit=${(e) => { e.preventDefault(); if (v.alias.trim()) close({ ...v, alias: v.alias.trim() }); }}>
    <h3>Add login</h3>
    <label class="field">Login name <input aria-label="Login name" value=${v.alias} placeholder="shop-admin" onInput=${put("alias")} />
      <span class="muted small">Tests and runs use this name, never the values.</span></label>
    <label class="field">Type <select aria-label="Type" value=${v.type} onChange=${put("type")}>
      ${Object.keys(types).map((t) => html`<option key=${t} value=${t}>${LOGIN_WORDS[t] || t}</option>`)}</select>
      <span class="muted small">Fields: ${types[v.type].join(", ")}</span></label>
    <label class="field">Description (optional) <input aria-label="Description" value=${v.description} onInput=${put("description")} /></label>
    <label class="field">What it is for (optional) <input aria-label="Purpose" value=${v.purpose} onInput=${put("purpose")} /></label>
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${!v.alias.trim()}>Save</button>
    </div>
  </form>`;
}
