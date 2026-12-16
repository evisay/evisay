// #/p/KEY/settings: the project's settings and this machine's. Every change goes through the same checks as setup
// and the CLI; secrets are shown only as set or missing, and can be replaced or forgotten, never read.
import { useState } from "./vendor/htm-preact-standalone.mjs";
import { post } from "./api.mjs";
import { html, enc, useFetch, useGuard, Loading, notify, confirmDialog, openDialog } from "./components.mjs";

const FLAG_WORDS = { forbidden: "no exploration", allowed: "exploration allowed", disposable: "disposable (anything goes)" };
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

function TrackerBody({ tracker, close }) {
  const [v, setV] = useState({ type: tracker.type || "", access: tracker.access || "",
    base_url: tracker.base_url || "", project: tracker.project || "", default_repo: tracker.default_repo || "",
    email: tracker.email || "" });
  const field = (k, label, ph) => html`<label class="field">${label} <input aria-label=${label} value=${v[k]}
    placeholder=${ph || ""} onInput=${(e) => setV({ ...v, [k]: e.target.value })} /></label>`;
  return html`<form onSubmit=${(e) => { e.preventDefault(); close(v); }}>
    <h3>Tracker</h3>
    <label class="field">Type <select aria-label="Type" value=${v.type} onChange=${(e) => setV({ ...v, type: e.target.value })}>
      ${tracker.types.map((t) => html`<option key=${t} value=${t}>${t}</option>`)}</select></label>
    <label class="field">Access <select aria-label="Access" value=${v.access} onChange=${(e) => setV({ ...v, access: e.target.value })}>
      ${tracker.accesses.map((t) => html`<option key=${t} value=${t}>${t === "mcp" ? "MCP server" : "API token"}</option>`)}</select></label>
    ${field("base_url", "URL", "the full address, starting with https")}
    ${field("project", "Project")}
    ${field("default_repo", "Default repository", "group/project")}
    ${field("email", "Account email")}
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
  const d = state.data;
  if (!d) return html`<${Loading} state=${state} />`;
  const base = { base_version: d.settings_version };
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
  const replace = (s, f) => guard(async () => {
    const value = await openDialog(SecretBody, { title: `${s.alias}${f.field ? ` · ${f.field}` : ""}` });
    if (!value) return;
    await post(`/api/p/${enc(project)}/settings/secret`, { alias: s.alias, ...(f.field ? { field: f.field } : {}), value });
    notify("Saved");
  });
  const forget = (s, f) => guard(async () => {
    const ok = await confirmDialog({ title: `Forget ${s.alias}${f.field ? ` · ${f.field}` : ""}`, okLabel: "Forget",
      danger: true, message: "It is deleted from this machine; anything that needs it asks for it again." });
    if (!ok) return;
    await post(`/api/p/${enc(project)}/settings/secret/forget`, { alias: s.alias, ...(f.field ? { field: f.field } : {}) });
    notify("Forgotten");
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
  const agentKeys = Object.keys(d.machine.values).filter((k) => k.startsWith("agents."));
  return html`<div class="detail settings">
    <div class="headline"><h1>Settings</h1><span class="muted">${project} · version ${d.settings_version}</span></div>

    <section><h2>Environments</h2>
      ${d.environments.length ? html`<table class="tbl">
        <thead><tr><th>Name</th><th>URL</th><th>Exploration</th><th>Apps</th><th></th></tr></thead>
        <tbody>${d.environments.map((e) => html`<tr key=${e.name}>
          <td><b>${e.name}</b></td><td>${e.url}</td>
          <td>${FLAG_WORDS[e.exploration] || e.exploration}${e.exploration_set ? "" : html` <span class="muted small">(default)</span>`}</td>
          <td class="muted">${e.apps.length ? e.apps.join(", ") : "—"}</td>
          <td class="buttons"><button type="button" class="btn small" disabled=${busy} onClick=${editEnv(e)}>Edit…</button>
            <button type="button" class="btn small" disabled=${busy} onClick=${removeEnv(e)}>Remove…</button></td>
        </tr>`)}</tbody></table>` : html`<p class="muted">No environments yet.</p>`}
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editEnv(null)}>Add environment</button></div>
    </section>

    <section><h2>Tracker</h2>
      ${tr.type ? html`<table class="tbl kv"><tbody>
        <tr><th>Type</th><td>${tr.type}</td></tr>
        <tr><th>Access</th><td>${tr.access === "mcp" ? "MCP server" : tr.access === "api" ? "API token" : tr.access || "—"}</td></tr>
        <tr><th>URL</th><td>${tr.base_url || "—"}</td></tr>
        <tr><th>Project</th><td>${tr.project || "—"}</td></tr>
        <tr><th>Default repository</th><td>${tr.default_repo || "—"}</td></tr>
        <tr><th>Account email</th><td>${tr.email || "—"}</td></tr>
        <tr><th>Token</th><td>${tr.token === "set" ? "•••••••• set" : html`<span class="warn">missing</span>`}</td></tr>
      </tbody></table>` : html`<p class="muted">No tracker set.</p>`}
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editTracker}>Edit tracker…</button></div>
    </section>

    <section><h2>Secrets</h2>
      <p class="muted">Stored on this machine only. Values are never shown; replace or forget them here.</p>
      ${d.secrets.length ? html`<table class="tbl">
        <thead><tr><th>Secret</th><th>Field</th><th>State</th><th></th></tr></thead>
        <tbody>${d.secrets.flatMap((s) => s.fields.map((f, i) => html`<tr key=${s.alias + (f.field || "")}>
          <td>${i === 0 ? html`<b>${s.alias}</b> <span class="muted small">${s.label}</span>` : null}</td>
          <td>${f.field || "token"}</td>
          <td>${f.set ? "•••••••• set" : html`<span class="warn">missing</span>`}</td>
          <td class="buttons"><button type="button" class="btn small" disabled=${busy}
              onClick=${replace(s, f)}>${f.set ? "Replace" : "Set"} ${f.field || "token"}…</button>
            ${f.set ? html`<button type="button" class="btn small" disabled=${busy} onClick=${forget(s, f)}>Forget…</button>` : null}</td>
        </tr>`))}</tbody></table>` : html`<p class="muted">No secrets for this project.</p>`}
    </section>

    ${Object.keys(d.test_management).length ? html`<section><h2>Test management</h2>
      <table class="tbl kv"><tbody>${Object.entries(d.test_management).map(([k, v]) => html`<tr key=${k}>
        <th>${k.replace(/_/g, " ")}</th><td>${typeof v === "object" ? JSON.stringify(v) : String(v)}</td></tr>`)}</tbody></table>
      <p class="muted small">Change it in Claude Code ("set up test sync"): it checks links already made.</p></section>` : null}

    <section><h2>This machine</h2>
      <p class="muted">Your own settings on this computer, for every project.</p>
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
            <option value="">default</option>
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
