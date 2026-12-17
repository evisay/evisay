// #/p/KEY/executions/E/manual: the user runs the execution's tests by hand. Each step is recorded as they click
// (Passed, Failed… with what happened, Blocked… with why, Skipped), so a reload resumes. When every step passed the
// test passes by itself (or in one click: Pass all steps); otherwise "Finish test" records the verdict chosen. When
// every test of the execution passed, the execution finishes. A test with a result can be run again in the same
// execution: its first attempt stays the first pass. Only manual runs, as the logged-in user; never an agent.
import { useEffect, useState } from "./vendor/htm-preact-standalone.mjs";
import { get, post } from "./api.mjs";
import { html, enc, useFetch, useGuard, Loading, notify, textDialog, confirmDialog, verdictClass } from "./components.mjs";

const STATUS_WORDS = { passed: "passed", assertion_failed: "failed", blocked: "blocked", skipped: "skipped" };

// any failed → fail; else any blocked → blocked; every step passed → pass; else (skipped or left out) → blocked.
export function proposedVerdict(steps, recorded) {
  const st = steps.map((_, i) => recorded[i + 1]);
  if (st.includes("assertion_failed")) return "fail";
  if (st.includes("blocked")) return "blocked";
  if (st.length && st.every((s) => s === "passed")) return "pass";
  return "blocked";
}

function TestRunner({ project, execKey, item, hadResult, onDone }) {
  const [version, setVersion] = useState(null);
  const [run, setRun] = useState(null);
  const [recorded, setRecorded] = useState({}); // step number → status
  const [current, setCurrent] = useState(1);
  const [verdict, setVerdict] = useState(null);
  const [note, setNote] = useState("");
  const [busy, guard] = useGuard();
  useEffect(() => {
    setRun(null); setRecorded({}); setCurrent(1); setVerdict(null); setNote(""); setVersion(null);
    get(`/api/tests/${enc(item.test_key)}/versions/${item.version}`).then((v) => setVersion(v.test), () => {});
  }, [item.test_key]);
  if (!version) return html`<p class="muted">Loading ${item.test_key}…</p>`;
  const steps = version.steps;
  const proposal = proposedVerdict(steps, recorded);
  const start = guard(async () => {
    const r = await post(`/api/executions/${enc(execKey)}/manual-runs`, { test: item.test_key });
    const had = {};
    for (const s of r.run.steps || []) if (STATUS_WORDS[s.status]) had[s.step] = s.status;
    setRun(r.run);
    setRecorded(had);
    const next = steps.findIndex((_, i) => !had[i + 1]);
    setCurrent(next === -1 ? steps.length + 1 : next + 1);
  });
  // After the test ended (finished with a verdict, or all steps passed): the execution may have finished with it.
  const ended = (r, verdict) => {
    if (r.execution_finished) {
      notify(`${execKey} finished: every test passed`);
      location.hash = `#/p/${enc(project)}/executions/${enc(execKey)}`;
      return;
    }
    notify(`${item.test_key}: ${verdict}`);
    onDone(item.test_key, verdict);
  };
  const record = (n, status) => guard(async () => {
    const body = { step: n, status };
    if (status === "assertion_failed") {
      const text = await textDialog({ title: "What happened?", label: `Step ${n} expected: ${steps[n - 1].expected}`,
                                      okLabel: "Save", multiline: true });
      if (!text) return;
      Object.assign(body, { actual: text, reason: text });
    } else if (status === "blocked") {
      const text = await textDialog({ title: "Why is it blocked?", label: `Step ${n}`, okLabel: "Save", multiline: true });
      if (!text) return;
      body.reason = text;
    }
    await post(`/api/runs/${enc(run.id)}/steps`, body);
    const next = { ...recorded, [n]: status };
    setRecorded(next);
    const after = steps.findIndex((_, i) => !next[i + 1]);
    setCurrent(after === -1 ? steps.length + 1 : after + 1);
    if (steps.every((_, i) => next[i + 1] === "passed")) {  // every step passed: the test passes by itself
      ended(await post(`/api/runs/${enc(run.id)}/finish`, { verdict: "pass", note }), "pass");
    }
  });
  const passAll = guard(async () => ended(await post(`/api/runs/${enc(run.id)}/pass`, {}), "pass"));
  const finish = guard(async () => {
    const chosen = verdict || proposal;
    if (chosen === "pass" && proposal !== "pass") {
      const ok = await confirmDialog({ title: "Finish as pass?", okLabel: "Finish",
                                       message: "Not every step passed; the server refuses a pass then." });
      if (!ok) return;
    }
    ended(await post(`/api/runs/${enc(run.id)}/finish`, { verdict: chosen, note }), chosen);
  });
  const onlyPassed = Object.values(recorded).every((st) => st === "passed");
  return html`<div>
    <h2>${item.test_key} v${item.version}: ${version.title}</h2>
    ${version.preconditions ? html`<p><b>Preconditions:</b> ${version.preconditions}</p>` : null}
    ${run && current <= steps.length ? html`<p class="muted">Step ${current} of ${steps.length}</p>` : null}
    <table class="tbl manual-steps">
      <thead><tr><th>#</th><th>Action</th><th>Expected</th><th>Result</th></tr></thead>
      <tbody>${steps.map((s, i) => {
        const n = i + 1;
        const here = run && n === current;
        return html`<tr key=${n} class=${here ? "on" : ""}>
          <td>${n}</td><td>${s.app ? `[${s.app}] ` : ""}${s.action}</td><td>${s.expected}</td>
          <td class="buttons">${here ? html`
            <button type="button" class="btn primary" disabled=${busy} onClick=${record(n, "passed")}>Passed</button>
            <button type="button" class="btn" disabled=${busy} onClick=${record(n, "assertion_failed")}>Failed…</button>
            <button type="button" class="btn" disabled=${busy} onClick=${record(n, "blocked")}>Blocked…</button>
            <button type="button" class="btn small" disabled=${busy} onClick=${record(n, "skipped")}>Skipped</button>`
            : recorded[n] ? html`<span class=${verdictClass(recorded[n] === "passed" ? "pass"
                : recorded[n] === "assertion_failed" ? "fail" : "blocked")}>${STATUS_WORDS[recorded[n]]}</span>
              ${run ? html` <button type="button" class="btn small" disabled=${busy}
                onClick=${() => setCurrent(n)}>Change</button>` : null}`
            : html`<span class="muted">—</span>`}</td></tr>`;
      })}</tbody>
    </table>
    ${run && onlyPassed && current <= steps.length ? html`<div class="actions"><button type="button" class="btn"
        disabled=${busy} onClick=${passAll}>Pass all steps</button></div>` : null}
    ${!run ? html`<div class="actions"><button type="button" class="btn primary" disabled=${busy}
        onClick=${start}>${hadResult ? "Run again" : "Start this test"}</button>
      ${hadResult ? html`<span class="muted small">Its first attempt stays the first pass; this one becomes the final
        result.</span>` : null}</div>`
      : html`<div class="card">
        <p>Proposed verdict: <b>${proposal}</b></p>
        <label class="field">Verdict <select aria-label="Verdict" value=${verdict || proposal}
          onChange=${(e) => setVerdict(e.target.value)}>
          ${["pass", "fail", "blocked"].map((v) => html`<option key=${v} value=${v}>${v}</option>`)}</select></label>
        <label class="field">Note (optional) <textarea rows="2" aria-label="Note" value=${note}
          onInput=${(e) => setNote(e.target.value)}></textarea></label>
        <div class="actions"><button type="button" class="btn primary" disabled=${busy} onClick=${finish}>Finish test</button></div>
      </div>`}
  </div>`;
}

export function ManualRunPage({ project, execKey, testKey }) {
  const state = useFetch(`/api/executions/${enc(execKey)}`);
  const [chosen, setChosen] = useState(testKey || null);
  const [finished, setFinished] = useState({}); // verdicts recorded on this page, until the list refreshes
  const [busy, guard] = useGuard();
  const d = state.data;
  if (!d) return html`<${Loading} state=${state} />`;
  const e = d.execution;
  const verdictOf = (i) => finished[i.test_key] || i.verdict;
  const firstOpen = e.items.find((i) => verdictOf(i) === "not_run");
  const item = e.items.find((i) => i.test_key === chosen) || firstOpen || e.items[0];
  const done = (key, verdict) => {
    const next = { ...finished, [key]: verdict };
    setFinished(next);
    const after = e.items.find((i) => i.test_key !== key && (next[i.test_key] || i.verdict) === "not_run");
    setChosen(after ? after.test_key : key);
  };
  const finishExecution = guard(async () => {
    const left = e.items.filter((i) => verdictOf(i) === "not_run").length;
    const ok = await confirmDialog({ title: `Finish ${e.key}`, okLabel: "Finish execution",
      message: left ? `${left} test${left === 1 ? " is" : "s are"} not run yet and stay not run.` : "Every test has a result." });
    if (!ok) return;
    await post(`/api/executions/${enc(e.key)}/finish`, {});
    notify(`${e.key} finished`);
    location.hash = `#/p/${enc(project)}/executions/${enc(e.key)}`;
  });
  return html`<div class="detail">
    <div class="headline"><h1>Manual run · ${e.key}</h1><span class="muted">${e.title} · ${e.environment}</span></div>
    <div class="actions">
      <a href=${`#/p/${enc(project)}/executions/${enc(e.key)}`}>Back to the execution</a>
      ${e.status === "open" ? html`<button type="button" class="btn" disabled=${busy}
        onClick=${finishExecution}>Finish execution</button>` : null}
    </div>
    ${e.status !== "open" ? html`<p class="warn">This execution is ${e.status}; nothing more can be recorded.</p>` : null}
    <div class="split">
      <aside class="groups">${e.items.map((i) => html`<button type="button" key=${i.test_key}
          class=${"group" + (item && i.test_key === item.test_key ? " on" : "")} onClick=${() => setChosen(i.test_key)}>
          <span>${i.test_key} <span class="muted small">${(d.titles || {})[i.test_key] || ""}</span></span>
          <span class=${verdictClass(verdictOf(i))}>${verdictOf(i) === "not_run" ? "not run" : verdictOf(i)}</span>
        </button>`)}</aside>
      <section class="grow">${item && e.status === "open"
        ? html`<${TestRunner} key=${item.test_key} project=${project} execKey=${e.key} item=${item}
            hadResult=${verdictOf(item) !== "not_run"} onDone=${done} />`
        : null}</section>
    </div>
  </div>`;
}
