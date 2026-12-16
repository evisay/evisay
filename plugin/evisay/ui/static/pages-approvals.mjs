// Approvals: one inbox of draft test versions, proposed knowledge, open questions, proposed areas and open area
// suggestions. Each approval records the user and the note "via: ui". Execution approvals stay in the chat, where the
// run starts.
import { useState } from "./vendor/htm-preact-standalone.mjs";
import { get, post } from "./api.mjs";
import {
  html, enc, when, useFetch, useGuard, Loading, notify, confirmDialog, textDialog, nameDialog,
  EvidenceStrip, SearchBox, matches, BatchResult, plural,
} from "./components.mjs";
import { observedSteps, listWords } from "./pages-tests.mjs";
import { mergeArea } from "./pages-areas.mjs";

const KINDS = [["all", "All"], ["tests", "Tests"], ["knowledge", "Knowledge"], ["questions", "Questions"],
               ["areas", "Areas"], ["bugs", "Bugs"]];

export function ApprovalsPage({ project }) {
  const state = useFetch(`/api/p/${enc(project)}/approvals`);
  const [kind, setKind] = useState("all");
  const [busy, guard] = useGuard();
  const [typed, setTyped] = useState("");
  const [picked, setPicked] = useState([]);
  const [result, setResult] = useState(null);
  const d = state.data;
  if (!d) return html`<${Loading} state=${state} />`;
  // The search narrows every kind; the counts on the kind buttons are what the search leaves.
  const tests = d.tests.filter((t) => matches(typed, t.key, t.title, t.author, t.story_ref));
  const knowledge = d.knowledge.filter((k) => matches(typed, k.title, k.body, k.type, k.area, k.author));
  const questions = d.questions.filter((q) => matches(typed, q.text, q.author));
  const areas = (d.areas || []).filter((a) => matches(typed, a.key, a.name, a.description, a.author));
  const suggestions = (d.area_suggestions || []).filter((x) => matches(
    typed, x.test_key, x.test_title, x.area_name, x.new_name, x.reason, x.created_by));
  const bugs = (d.bugs || []).filter((b) => matches(typed, b.key, b.summary, b.author));
  const counts = { tests: tests.length, knowledge: knowledge.length, questions: questions.length,
                   areas: areas.length + suggestions.length, bugs: bugs.length };
  counts.all = counts.tests + counts.knowledge + counts.questions + counts.areas + counts.bugs;
  const show = (k) => kind === "all" || kind === k;

  // Bulk: every row decidable without the user's own words can be ticked (questions need an answer, a pending
  // knowledge change needs its review). Each item is decided as its single button would, via: ui.
  const choices = [
    ...(show("tests") ? tests.map((t) => ({ id: "t" + t.key, label: t.key, t,
      item: { kind: "test", ref: t.key, version: t.version, verb: "approve" } })) : []),
    ...(show("knowledge") ? knowledge.filter((k) => !k.pending).map((k) => ({ id: "k" + k.id, label: k.title,
      item: { kind: "knowledge", ref: k.item_id, version: k.version, verb: "confirm" } })) : []),
    ...(show("areas") ? areas.map((a) => ({ id: "a" + a.key, label: a.name,
      item: { kind: "area", ref: a.key, version: a.version, verb: "confirm" } })) : []),
    ...(show("areas") ? suggestions.map((x) => ({ id: "s" + x.id, label: `${x.test_key} + ${x.area_name || x.new_name}`,
      item: { kind: "suggestion", ref: x.id, verb: "accept" } })) : []),
  ];
  const chosen = choices.filter((c) => picked.includes(c.id));
  const allPicked = choices.length > 0 && chosen.length === choices.length;
  const pick = (id) => setPicked((now) => (now.includes(id) ? now.filter((x) => x !== id) : [...now, id]));
  const pickAll = () => setPicked((now) => (allPicked ? now.filter((id) => !choices.some((c) => c.id === id))
                                                      : [...new Set([...now, ...choices.map((c) => c.id)])]));
  const selectAll = () => setPicked((now) => [...new Set([...now, ...choices.map((c) => c.id)])]);
  const box = (id, label) => html`<input type="checkbox" aria-label=${`Select ${label}`} checked=${picked.includes(id)}
                                         onChange=${() => pick(id)} />`;
  const onlySuggestions = chosen.length > 0 && chosen.every((c) => c.item.kind === "suggestion");
  const decideMany = (dismiss) => guard(async () => {
    let acceptObserved = false;
    if (!dismiss) {
      const observed = [];
      for (const c of chosen.filter((x) => x.t)) {
        const v = await get(`/api/tests/${enc(c.t.key)}/versions/${c.t.version}`);
        if (observedSteps(v.test).length) observed.push(`${c.t.key} v${c.t.version}`);
      }
      if (observed.length) {
        const ok = await confirmDialog({
          title: "Approve selected", okLabel: "Approve anyway",
          message: `${listWords(observed)} only ${observed.length === 1 ? "describes" : "describe"} what the app does today. Approve anyway?`,
        });
        if (!ok) return;
        acceptObserved = true;
      }
    }
    const items = chosen.map((c) => (dismiss ? { ...c.item, verb: "dismiss" } : c.item));
    const out = await post(`/api/p/${enc(project)}/approvals/decide`, { items, accept_observed: acceptObserved });
    const names = Object.fromEntries(chosen.map((c) => [`${c.item.kind}:${c.item.ref}`, c.label]));
    setResult({ ...out, names });
    setPicked([]);
    notify(`${dismiss ? "Dismissed" : "Decided"} ${plural(out.done.length, "item")}`);
  });

  const approve = (t) => guard(async () => {
    const v = await get(`/api/tests/${enc(t.key)}/versions/${t.version}`);
    const observed = observedSteps(v.test);
    if (observed.length) {
      const ok = await confirmDialog({
        title: `Approve ${t.key} v${t.version}`, okLabel: "Approve anyway",
        message: `${listWords(observed)} only ${observed.length === 1 ? "describes" : "describe"} what the app does today. Approve anyway?`,
      });
      if (!ok) return;
    }
    await post(`/api/tests/${enc(t.key)}/approve`, { version: t.version, accept_observed: observed.length > 0 });
    notify(`${t.key} v${t.version} approved`);
  });
  const revise = (k, verb) => guard(async () => {
    if (verb === "dispute") {
      const ok = await confirmDialog({ title: `Dispute “${k.title}”`, okLabel: "Dispute", danger: true,
        message: "It stays in the knowledge base marked disputed, not confirmed." });
      if (!ok) return;
    }
    const body = { base_version: k.version };
    if (verb === "confirm") await post(`/api/knowledge/${enc(k.item_id)}/confirm`, body);
    else await post(`/api/knowledge/${enc(k.item_id)}/dispute`, body);
    notify(`“${k.title}” ${verb === "confirm" ? "confirmed" : "disputed"}`);
  });
  const answer = (q) => guard(async () => {
    const text = await textDialog({ title: "Answer the question", label: q.text, okLabel: "Save answer",
                                    multiline: true });
    if (!text) return;
    await post(`/api/questions/${enc(q.id)}/answer`, { resolution: text });
    notify("Answer saved");
  });
  // A proposed area: rename it, merge it into another, or confirm it as it is.
  const renameArea = (a) => guard(async () => {
    const v = await nameDialog({ title: `Rename ${a.key}`, okLabel: "Save", name: a.name, description: a.description });
    if (!v) return;
    await post(`/api/areas/${enc(a.key)}/rename`, { name: v.name, description: v.description,
                                                    base_version: a.version });
    notify(`${a.key} renamed to ${v.name}`);
  });
  const confirmArea = (a) => guard(async () => {
    await post(`/api/areas/${enc(a.key)}/confirm`, { base_version: a.version });
    notify(`${a.name} confirmed`);
  });
  const decide = (s, verb) => guard(async () => {
    if (verb === "accept") await post(`/api/area-suggestions/${enc(s.id)}/accept`, {});
    else await post(`/api/area-suggestions/${enc(s.id)}/dismiss`, {});
    const target = s.area_name || s.new_name;
    notify(verb === "accept" ? `${s.test_key} added to ${target}${s.new_name ? " (a proposed area)" : ""}`
                             : `Suggestion for ${s.test_key} dismissed`);
  });

  return html`<div>
    <div class="headline"><h1>Approvals</h1><span class="muted">everything waiting for you in ${project}</span></div>
    <div class="filters">
      <${SearchBox} label="Search approvals" placeholder="Search keys, titles, text and authors…" value=${typed}
        onInput=${setTyped} />
    </div>
    <div class="seg" role="group" aria-label="Show">
      ${KINDS.map(([id, label]) => html`<button type="button" key=${id} aria-pressed=${kind === id}
          class=${"btn small" + (kind === id ? " on" : "")} onClick=${() => setKind(id)}>${label} ${counts[id]}</button>`)}
    </div>
    ${choices.length ? html`<div class="bulkbar"><b>${chosen.length} selected</b>
      <button type="button" class="btn small" disabled=${allPicked} onClick=${selectAll}>Select all ${choices.length}</button>
      <button type="button" class="btn small" disabled=${!chosen.length} onClick=${() => setPicked([])}>Clear</button>
      <button type="button" class="btn primary" disabled=${busy || !chosen.length}
        onClick=${decideMany(false)}>Approve selected (${chosen.length})</button>
      ${onlySuggestions ? html`<button type="button" class="btn" disabled=${busy}
        onClick=${decideMany(true)}>Dismiss selected (${chosen.length})</button>` : null}
      <span class="muted small">tests are approved; knowledge and areas confirmed; suggestions accepted · questions are
        answered one by one</span></div>` : null}
    <${BatchResult} result=${result} label=${(x) => (result.names[`${x.item.kind}:${x.item.ref}`] || x.item.ref)} />
    <table class="tbl approvals">
      ${choices.length ? html`<thead><tr><th class="pick"><input type="checkbox" aria-label="Select all shown"
        checked=${allPicked} onChange=${pickAll} /></th><th colspan="3" class="muted small">select all shown</th></tr></thead>`
        : null}
      <tbody>
      ${show("tests") ? tests.map((t) => html`<tr key=${"t" + t.key}>
        <td class="pick">${box("t" + t.key, t.key)}</td>
        <td><span class="pill">test</span></td>
        <td><a href=${`#/p/${enc(project)}/tests/${enc(t.key)}`}><b>${t.key}</b></a> v${t.version} ${t.title}
          <div class="muted small">by ${t.author} · ${when(t.created_at)}${t.story_ref ? ` · story ${t.story_ref}` : ""}</div></td>
        <td class="buttons">
          <a href=${`#/p/${enc(project)}/tests/${enc(t.key)}`}>Review</a>
          <button type="button" class="btn primary" disabled=${busy} onClick=${approve(t)}>Approve</button></td>
      </tr>`) : null}
      ${show("knowledge") ? knowledge.map((k) => html`<tr key=${"k" + k.id}>
        <td class="pick">${k.pending ? null : box("k" + k.id, k.title)}</td>
        <td><span class="pill">knowledge</span></td>
        <td><b>${k.title}</b> <span class="muted small">${k.type.replace("_", " ")} v${k.version}${k.area ? ` · ${k.area}` : ""}</span>
          <div class="body">${k.body}</div>
          <div class="muted small">${k.pending
            ? (k.planned_for ? `planned for ${k.planned_for} · ` : "proposed change beside the current rule · ") : ""}by ${k.author} · ${when(k.created_at)}</div></td>
        ${k.pending
          ? html`<td class="buttons"><a href=${`#/p/${enc(project)}/knowledge/${enc(k.item_id)}`}>Review</a></td>`
          : html`<td class="buttons">
          <button type="button" class="btn" disabled=${busy} onClick=${revise(k, "dispute")}>Dispute</button>
          <button type="button" class="btn primary" disabled=${busy} onClick=${revise(k, "confirm")}>Confirm</button></td>`}
      </tr>`) : null}
      ${show("questions") ? questions.map((q) => html`<tr key=${"q" + q.id}>
        <td class="pick"></td>
        <td><span class="pill">question</span></td>
        <td>${q.text}<div class="muted small">by ${q.author} · ${when(q.created_at)}</div>
          ${q.evidence && q.evidence.length ? html`<${EvidenceStrip} items=${q.evidence} />` : null}</td>
        <td class="buttons"><button type="button" class="btn primary" disabled=${busy} onClick=${answer(q)}>Answer…</button></td>
      </tr>`) : null}
      ${show("areas") ? areas.map((a) => html`<tr key=${"a" + a.key}>
        <td class="pick">${box("a" + a.key, a.name)}</td>
        <td><span class="pill">area</span></td>
        <td><a href=${`#/p/${enc(project)}/areas/${enc(a.key)}`}><b>${a.name}</b></a>
          <span class="muted small">${a.key} v${a.version}${a.parent ? ` · under ${a.parent}` : ""}</span>
          ${a.description ? html`<div class="body">${a.description}</div>` : null}
          <div class="muted small">proposed by ${a.author} · ${when(a.created_at)}</div></td>
        <td class="buttons">
          <button type="button" class="btn" disabled=${busy} onClick=${renameArea(a)}>Rename…</button>
          <button type="button" class="btn" disabled=${busy}
            onClick=${guard(() => mergeArea(project, a))}>Merge into…</button>
          <button type="button" class="btn primary" disabled=${busy} onClick=${confirmArea(a)}>Confirm</button></td>
      </tr>`) : null}
      ${show("areas") ? suggestions.map((s) => html`<tr key=${"s" + s.id}>
        <td class="pick">${box("s" + s.id, `${s.test_key} + ${s.area_name || s.new_name}`)}</td>
        <td><span class="pill">area suggestion</span></td>
        <td><a href=${`#/p/${enc(project)}/tests/${enc(s.test_key)}`}><b>${s.test_key}</b></a> + ${s.area_name || s.new_name}
          ${s.new_name ? html` <span class="muted small">(new area)</span>` : null}
          <span class="muted small"> ${s.test_title}</span>
          <div class="muted small">${s.created_by}: “${s.reason}” · ${when(s.created_at)}</div></td>
        <td class="buttons">
          <button type="button" class="btn" disabled=${busy} onClick=${decide(s, "dismiss")}>Dismiss</button>
          <button type="button" class="btn primary" disabled=${busy} onClick=${decide(s, "accept")}>Accept</button></td>
      </tr>`) : null}
      ${show("bugs") ? bugs.map((b) => html`<tr key=${"b" + b.key}>
        <td class="pick"></td>
        <td><span class="pill">bug draft</span></td>
        <td><a href=${`#/p/${enc(project)}/bugs/${enc(b.key)}`}><b>${b.key}</b></a> ${b.summary}
          <div class="muted small">by ${b.author} · ${when(b.created_at)}${b.runs ? ` · from ${b.runs} run${b.runs === 1 ? "" : "s"}` : ""}</div></td>
        <td class="buttons"><a href=${`#/p/${enc(project)}/bugs/${enc(b.key)}`}>Review</a></td>
      </tr>`) : null}
    </tbody></table>
    ${!counts[kind] ? html`<p class="muted">${typed ? "Nothing waiting matches the search"
      : `Nothing waiting for you${kind === "all" ? "" : ` in ${kind}`}`}.</p>` : null}
    <p class="muted small">Execution approvals stay in the chat: the run starts there.</p>
  </div>`;
}
