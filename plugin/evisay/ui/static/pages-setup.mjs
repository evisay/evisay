// #/setup: setting up a machine and its projects, the way /evisay:setup does: the steps that are done or missing, who is
// testing, a new project, and which project Claude Code sessions work in. SetupOverview is also the top of Settings.
import { useState } from "./vendor/htm-preact-standalone.mjs";
import { post } from "./api.mjs";
import { html, enc, useFetch, useGuard, Loading, notify, openDialog } from "./components.mjs";

const MARK = { ok: "✓", missing: "missing", optional: "optional" };
// an optional step with nothing set: defaults apply where there are defaults; the rest is simply not set up
const OPTIONAL_WORDS = { test_management: "not set up", roles: "none yet", code: "not set up" };

// One row per setup step; Fix calls onFix with the section that fixes it. Notices are what no section can fix.
export function SetupOverview({ setup, onFix }) {
  return html`<div class="setup-overview">
    ${setup.notices.map((n) => html`<p class="warn" key=${n}>${n}</p>`)}
    <table class="tbl"><tbody>${setup.steps.map((s) => html`<tr key=${s.id}>
      <td class=${s.status === "missing" ? "warn" : s.status === "ok" ? "ok" : "muted"}>${MARK[s.status]}</td>
      <th>${s.title}</th>
      <td>${s.hint || html`<span class="muted">${s.status === "optional" ? OPTIONAL_WORDS[s.id] || "defaults apply" : ""}</span>`}</td>
      <td class="buttons">${s.status === "ok" ? null : html`<button type="button" class="btn small"
        onClick=${() => onFix(s.section)}>Fix<span class="sr-only"> ${s.title}</span></button>`}</td>
    </tr>`)}</tbody></table>
  </div>`;
}

// A command only Claude Code or the terminal can run: shown word for word, with Copy.
export function CopyCommand({ text }) {
  const copy = async () => {
    await navigator.clipboard.writeText(text);
    notify("Copied");
  };
  return html`<div class="copy-command"><pre>${text}</pre>
    <button type="button" class="btn small" onClick=${copy}>Copy</button></div>`;
}

export function TextBody({ title, fields, submit, note, close }) {
  const [values, setValues] = useState(Object.fromEntries(fields.map((f) => [f.name, f.value || ""])));
  const set = (name, v) => setValues((now) => ({ ...now, [name]: v }));
  return html`<form onSubmit=${(e) => { e.preventDefault(); close(Object.fromEntries(
      Object.entries(values).map(([k, v]) => [k, typeof v === "string" ? v.trim() : v]))); }}>
    <h3>${title}</h3>
    ${note ? html`<p class="muted small">${note}</p>` : null}
    ${fields.map((f) => f.choices
      ? html`<label class="field" key=${f.name}>${f.label} <select value=${values[f.name]}
          onChange=${(e) => set(f.name, e.target.value)}>
          ${f.choices.map((c) => html`<option key=${c} value=${c}>${c || "—"}</option>`)}</select></label>`
      : html`<label class="field" key=${f.name}>${f.label} <input aria-label=${f.label} value=${values[f.name]}
          disabled=${f.locked} onInput=${(e) => set(f.name, e.target.value)} /></label>`)}
    <div class="dialog-buttons">
      <button type="button" class="btn" onClick=${() => close(null)}>Cancel</button>
      <button type="submit" class="btn primary">${submit || "Save"}</button>
    </div>
  </form>`;
}

export function SetupPage() {
  const state = useFetch(`/api/setup`);
  const [busy, guard] = useGuard();
  const d = state.data;
  if (!d) return html`<${Loading} state=${state} />`;
  const editWho = guard(async () => {
    const v = await openDialog(TextBody, { title: "Who is testing", fields: [
      { name: "user.name", label: "Your name", value: d.machine.values["user.name"] },
      { name: "user.email", label: "Your email", value: d.machine.values["user.email"] }] });
    if (!v) return;
    for (const name of ["user.name", "user.email"]) await post(`/api/settings/machine`, { name, value: v[name] });
    notify("Saved");
  });
  const create = guard(async () => {
    const v = await openDialog(TextBody, { title: "New project", submit: "Create",
      fields: [{ name: "key", label: "Project key" }, { name: "name", label: "Project name" }] });
    if (!v) return;
    await post(`/api/projects/create`, { key: v.key, name: v.name });
    notify(`${v.key} created`);
    location.hash = `#/p/${enc(v.key)}/settings`;
  });
  const remove = (p) => guard(async () => {
    const v = await openDialog(TextBody, { title: `Delete ${p.key}? This cannot be undone`, submit: "Delete project",
      note: `Everything in ${p.key} goes: tests, runs, evidence, knowledge. A backup is written to ~/.evisay/backups first
        (evisay restore brings it back). On a shared database it is gone for everyone.`,
      fields: [{ name: "confirm", label: `Type ${p.key} to confirm` }] });
    if (!v) return;
    const r = await post(`/api/projects/delete`, { key: p.key, confirm: v.confirm });
    notify(r.backup ? `${p.key} deleted; backup: ${r.backup}` : `${p.key} deleted`);
  });
  const activate = (p) => guard(async () => {
    await post(`/api/projects/active`, { key: p.key });
    notify(`${p.key} is the active project`);
  });
  const fix = (section) => {
    if (section === "who") editWho();
    else if (section === "project") create();
    else if (d.active_project) location.hash = `#/p/${enc(d.active_project)}/settings`;
  };
  return html`<div class="detail settings">
    <div class="headline"><h1>Setup</h1></div>
    <section>
      <p class="muted">${d.active_project ? `Steps of the active project, ${d.active_project}, and of this machine.`
        : "No active project yet: create one below, or make one active."}</p>
      <${SetupOverview} setup=${d} onFix=${fix} /></section>
    <section><h2>Who is testing</h2>
      <table class="tbl kv"><tbody>
        <tr><th>Your name</th><td>${d.machine.values["user.name"] || html`<span class="warn">missing</span>`}</td></tr>
        <tr><th>Your email</th><td>${d.machine.values["user.email"] || html`<span class="warn">missing</span>`}</td></tr>
      </tbody></table>
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${editWho}>Edit…</button></div>
    </section>
    <section><h2>Projects</h2>
      <p class="muted">The active project is the one Claude Code sessions on this machine work in.</p>
      ${d.projects.length ? html`<table class="tbl"><tbody>${d.projects.map((p) => html`<tr key=${p.key}>
        <td><b>${p.key}</b> ${p.name}</td>
        <td>${p.active ? html`<span class="ok">active</span>` : html`<button type="button" class="btn small"
          disabled=${busy} onClick=${activate(p)}>Make active<span class="sr-only"> ${p.key}</span></button>`}</td>
        <td class="buttons"><button type="button" class="btn small" onClick=${() => {
          location.hash = `#/p/${enc(p.key)}/settings`; }}>Settings<span class="sr-only"> of ${p.key}</span></button>
          <button type="button" class="btn small" disabled=${busy} onClick=${remove(p)}>Delete…<span class="sr-only"> ${p.key}</span></button></td>
      </tr>`)}</tbody></table>` : html`<p class="muted">No project yet.</p>`}
      <div class="actions"><button type="button" class="btn" disabled=${busy} onClick=${create}>Create project…</button></div>
    </section>
  </div>`;
}
