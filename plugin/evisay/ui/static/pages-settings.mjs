// #/p/KEY/settings: the project's settings and this machine's. Every change goes through the same checks as setup
// and the CLI; secrets are shown only as set or missing, and can be replaced or forgotten, never read.
import { useRef, useState } from "./vendor/htm-preact-standalone.mjs";
import { post } from "./api.mjs";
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
const Scope = ({ team }) => html`<span class="muted small scope">${team ? "team" : "only you"}</span>`;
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
  // Set / Change and Forget for one value; the hidden words name it for screen readers (and for the page tests).
  const cellButtons = (s, f, env) => {
    const named = html`<span class="sr-only"> ${f.field || "token"} ${env ? `on ${env}` : "for all environments"}</span>`;
    return html`<button type="button" class="btn small" disabled=${busy} onClick=${replace(s, f, env)}>${
        f.set ? "Change…" : "Set…"}${named}</button>
      ${f.set ? html`<button type="button" class="btn small" disabled=${busy} onClick=${forget(s, f, env)}>Forget…${named}</button>` : null}`;
  };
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
  const tm = d.test_management;
  const editTm = guard(async () => {
    const v = await openDialog(TmBody, { tm, choices: d.tm_choices });
    if (!v) return;
    await post(`/api/p/${enc(project)}/settings/test-management`, { ...base, ...v });
    notify("Test management saved");
  });
  const agentKeys = Object.keys(d.machine.values).filter((k) => k.startsWith("agents."));
  // what applies on this machine without your own choice: the team's, else the agent's own
  const teamDefault = (key) => {
    const [, agent, field] = key.split(".");
    const team = (d.agents.values[agent] || {})[field];
    if (team) return `team's (${team})`;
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

    <section ref=${at("tracker")}><h2>Tracker <${Scope} team /></h2>
      ${tr.type ? html`<table class="tbl kv"><tbody>
        <tr><th>Type</th><td>${tr.type}</td></tr>
        <tr><th>Access</th><td>${tr.access === "mcp" ? "MCP server" : tr.access === "api" ? "API token" : tr.access || "—"}</td></tr>
        ${(tr.fields[tr.type] || []).map((f) => html`<tr key=${f.name}><th>${f.label}</th>
          <td>${tr[f.name] || "—"}</td></tr>`)}
        <tr><th>Token</th><td>${tr.token === "set" ? "•••••••• set" : html`<span class="warn">missing</span>`}</td></tr>
      </tbody></table>` : html`<p class="muted">No tracker set.</p>`}
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editTracker}>Edit tracker…</button></div>
    </section>

    <section ref=${at("test-management")}><h2>Test management <${Scope} team /></h2>
      ${tm.tool ? html`<table class="tbl kv"><tbody>
        <tr><th>Tool</th><td>${tm.tool}</td></tr>
        <tr><th>MCP server</th><td>${tm.server || "—"}</td></tr>
        <tr><th>Project in the tool</th><td>${tm.project || "—"}</td></tr>
        <tr><th>Folder for Evisay's tests</th><td>${tm.folder_root || html`<span class="muted">the tool's root</span>`}</td></tr>
        <tr><th>Evidence sent</th><td>${tm.evidence ? `passed: ${tm.evidence.passed} · failed: ${tm.evidence.failed} · video: ${tm.evidence.video}` : "defaults"}</td></tr>
        ${tm.sync ? html`<tr><th>Sync</th><td>${tm.sync.enabled ? `on, ${tm.sync.direction || ""}` : "off"}
          <span class="muted small"> (set up in Claude Code: "set up test sync")</span></td></tr>` : null}
      </tbody></table>` : html`<p class="muted">Not set up. Evisay publishes approved tests and results to Xray, TestRail or
        Allure TestOps through the tool's MCP server.</p>`}
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editTm}>${tm.tool ? "Edit…" : "Set up…"}</button></div>
    </section>

    <section ref=${at("apps")}><h2>Apps <${Scope} team /></h2>
      <p class="muted">What is tested and what drives it: a web app in a browser, or a desktop client.</p>
      <table class="tbl">
        <thead><tr><th>App</th><th>Kind</th><th>Driver</th><th>Description</th><th></th></tr></thead>
        <tbody>${d.apps.map((a) => html`<tr key=${a.name}>
          <td><b>${a.name}</b>${a.default ? html` <span class="muted small">(default)</span>` : null}</td>
          <td>${a.kind}</td>
          <td>${driverName(a.driver) || html`<span class="muted">${a.effective_driver
            ? `${driverName(a.effective_driver)} (this machine's)` : "not set"}</span>`}</td>
          <td>${a.description || html`<span class="muted">—</span>`}</td>
          <td class="buttons"><button type="button" class="btn small" disabled=${busy} onClick=${editApp(a)}>Edit…</button>
            ${a.default ? null : html`<button type="button" class="btn small" disabled=${busy} onClick=${removeApp(a)}>Remove…</button>`}</td>
        </tr>`)}</tbody></table>
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editApp(null)}>Add app…</button></div>
      <label class="field">Browser driver for the team <select value=${d.browser_driver || ""} disabled=${busy}
          onChange=${(e) => setDriver(e.target.value)()}>
        <option value="">each person's own (This machine)</option>
        ${d.machine.choices.browser_driver.map((c) => html`<option key=${c} value=${c}>${driverName(c)}</option>`)}
      </select></label>
      ${Object.entries(d.setup.commands).map(([id, text]) => html`<div key=${id}>
        <p class="muted small">${id === "playwright_mcp" ? "So the Playwright MCP driver can log in by itself, in Claude Code's settings:"
          : "To drive the desktop app, on this machine:"}</p><${CopyCommand} text=${text} /></div>`)}
    </section>

    <section ref=${at("environments")}><h2>Environments <${Scope} team /></h2>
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
            <td>${scopeText(r.for)}</td><td>${r.level === "team" ? "team" : "only you"}</td>
            <td class="buttons"><button type="button" class="btn small" disabled=${busy} onClick=${removeRule(e, r)}>Remove…</button></td>
          </tr>`)}</tbody></table>` : html`<p class="muted small">No rules: nothing to do before or while using ${e.name}.</p>`}
        <div class="actions"><button type="button" class="btn small" disabled=${busy} onClick=${addRule(e)}>Add rule…</button></div>
      </div>`)}
      ${!d.environments.length ? html`<p class="muted">No environments yet.</p>` : null}
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editEnv(null)}>Add environment</button></div>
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
    </section>

    <section ref=${at("roles")}><h2>Roles <${Scope} team /></h2>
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

    <section ref=${at("exploration")}><h2>Exploration <${Scope} team /></h2>
      <p class="muted">Safety limits for explorers, on every environment that allows exploration.</p>
      <table class="tbl kv"><tbody>${EXPLORATION.map(([k, label]) => html`<tr key=${k}><th>${label}</th>
        <td>${ex.values[k] !== undefined ? shown(ex.values[k])
          : html`<span class="muted">${shown(ex.defaults[k] === undefined ? [] : ex.defaults[k])} (default)</span>`}</td></tr>`)}
      </tbody></table>
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editExploration}>Edit limits…</button></div>
    </section>

    <section ref=${at("evidence")}><h2>Evidence <${Scope} team /></h2>
      ${Object.entries(ev.choices).map(([k, choices]) => html`<label class="field" key=${k}>${EVIDENCE_WORDS[k] || k}
        <select value=${ev.values[k] || ""} disabled=${busy} onChange=${(e) => setEvidence(k, e.target.value)()}>
          <option value="">${ev.defaults[k]} (default)</option>
          ${choices.map((c) => html`<option key=${c} value=${c}>${c}</option>`)}</select></label>`)}
      ${videoNote ? html`<p class="warn small">${videoNote}</p>` : null}
      <p class="muted small">Video: failures keeps a run's video only when it fails. Steps: full keeps the page's HTML after
        every step, for audits. Network: full keeps each step's network list.</p>
    </section>

    <section ref=${at("code")}><h2>Code <${Scope} team /></h2>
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

    <section ref=${at("agents")}><h2>Agent models <${Scope} team /></h2>
      <p class="muted">The team's model and effort for each agent; your own choice under This machine wins.</p>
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
    </section>
  </div>`;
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

// Test management: the tool, one of its MCP servers known on this machine, the project in the tool, an optional folder
// and what evidence is sent. A tool change while tests are linked under the old one is refused by the server.
function TmBody({ tm, choices, close }) {
  const [v, setV] = useState({ tool: tm.tool || "", server: tm.server || "", project: tm.project || "",
    folder_root: tm.folder_root || "", evidence: { passed: "final", failed: "full", video: "failed", ...(tm.evidence || {}) } });
  const servers = choices.servers[v.tool] || [];
  const set = (k) => (e) => { const x = e.target.value; setV((now) => ({ ...now, [k]: x })); };
  return html`<form onSubmit=${(e) => { e.preventDefault(); if (v.tool && v.server && v.project) close(v); }}>
    <h3>Test management</h3>
    <label class="field">Tool <select aria-label="Tool" value=${v.tool}
        onChange=${(e) => { const x = e.target.value; setV((now) => ({ ...now, tool: x, server: "" })); }}>
      <option value="">choose…</option>
      ${choices.tools.map((t) => html`<option key=${t} value=${t}>${t}</option>`)}</select></label>
    <label class="field">Server <select aria-label="Server" value=${v.server} onChange=${set("server")}>
      <option value="">choose…</option>
      ${servers.map((x) => html`<option key=${x} value=${x}>${x}</option>`)}</select>
      <span class="muted small">The tool's MCP server in Claude Code. Missing? Connect it first ("/evisay:setup test-management").</span></label>
    <label class="field">Project in the tool <input aria-label="Project in the tool" value=${v.project} onInput=${set("project")} />
      <span class="muted small">The tool's project id or key, e.g. 1 in TestRail or SHOP in Xray.</span></label>
    <label class="field">Folder for Evisay's tests (optional) <input aria-label="Folder" value=${v.folder_root}
      onInput=${set("folder_root")} /></label>
    ${Object.entries(choices.evidence).map(([k, opts]) => html`<label class="field" key=${k}>Evidence for ${k}
      <select aria-label=${`Evidence ${k}`} value=${v.evidence[k]}
          onChange=${(e) => { const x = e.target.value; setV((now) => ({ ...now, evidence: { ...now.evidence, [k]: x } })); }}>
        ${opts.map((o) => html`<option key=${o} value=${o}>${o}</option>`)}</select></label>`)}
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary" disabled=${!v.tool || !v.server || !v.project}>Save</button>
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
      <option value="team">the team (saved in the project)</option>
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
