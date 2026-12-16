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
  const tm = d.test_management;
  const editTm = guard(async () => {
    const v = await openDialog(TmBody, { tm, choices: d.tm_choices });
    if (!v) return;
    await post(`/api/p/${enc(project)}/settings/test-management`, { ...base, ...v });
    notify("Test management saved");
  });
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
        ${(tr.fields[tr.type] || []).map((f) => html`<tr key=${f.name}><th>${f.label}</th>
          <td>${tr[f.name] || "—"}</td></tr>`)}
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

    <section><h2>Test management</h2>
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
