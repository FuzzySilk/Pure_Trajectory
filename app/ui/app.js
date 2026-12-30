"use strict";

const state = {capabilities: [], token: "", trajectories: [], settings: {}, current: null, tab: "work", draft: null, busy: false};
const main = document.querySelector("#main");
const dialog = document.querySelector("#dialog");
const escape = (value) => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
const date = (value) => value ? new Date(value).toLocaleString([], {month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}) : "";
const label = (value) => String(value).replaceAll("_", " ");
const disabled = (value) => value ? " disabled" : "";
const field = (name, title, value="", type="text", required=true) => `<div class="field"><label for="${name}">${escape(title)}</label><input id="${name}" name="${name}" type="${type}" value="${escape(value)}"${type === "number" ? ' step="any"' : ""}${required ? " required" : ""}></div>`;
const area = (name, title, value="", rows=3, required=true) => `<div class="field"><label for="${name}">${escape(title)}</label><textarea id="${name}" name="${name}" rows="${rows}"${required ? " required" : ""}>${escape(value)}</textarea></div>`;
const button = (action, text, klass="", attributes="") => `<button type="button" class="btn ${klass}" data-action="${action}" ${attributes}>${text}</button>`;
const active = () => state.trajectories.find(t => t.status === "COMMITTED");

async function api(path, body, method) {
  const response = await fetch("/api" + path, {
    method: method || (body === undefined ? "GET" : "POST"),
    headers: {"Content-Type":"application/json", "X-Trajectory-Client": state.token},
    ...(body !== undefined ? {body: JSON.stringify(body)} : {})
  });
  const data = await response.json();
  if (!response.ok) {
    let detail = data.detail;
    if (Array.isArray(detail)) detail = detail.map(item => item.loc.slice(1).join(" · ") + ": " + item.msg).join("\n");
    throw new Error(detail || "The request could not be completed.");
  }
  return data;
}

function toast(message, error=false) {
  const node = document.querySelector("#toast");
  node.textContent = message;
  node.className = "visible" + (error ? " error" : "");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => node.className = "", error ? 9000 : 4500);
}

async function bootstrap() {
  const data = await api("/bootstrap");
  if(state.token && state.token!==data.token) {
    location.reload();
    throw new Error("The workspace changed. Reloading…");
  }
  state.token = data.token;
  state.trajectories = data.trajectories;
  state.settings = data.settings;
  state.capabilities = data.capabilities;
  renderSidebar();
}

function renderSidebar() {
  const owner = active();
  document.querySelector("#engine-status").innerHTML = `<span class="status-orb ${owner ? "locked" : ""}"></span>${owner ? "Committed to one outcome" : "Available for a new trajectory"}`;
  document.querySelector("#connection-dot").className = "dot" + (state.settings.connected ? " on" : "");
  const groups = [ ["COMMITTED", "Active commitment", "↗"], ["DRAFT", "Drafts", "○"], ["archive", "Archive", "✓"] ];
  document.querySelector("#trajectory-list").innerHTML = groups.map(([status, title, icon]) => {
    const rows = state.trajectories.filter(t => status === "archive" ? ["COMPLETED","CANCELLED"].includes(t.status) : t.status === status);
    if (!rows.length) return "";
    return `<div class="nav-group-label">${title}</div>` + rows.map(t => `<button class="nav-item ${state.current?.id === t.id ? "selected" : ""}" data-id="${t.id}"><span>${t.status === "CANCELLED" ? "⊘" : icon}</span><span class="nav-name">${escape(t.definition.title)}</span></button>`).join("");
  }).join("") || `<div class="nav-empty">Your active work and past<br>trajectories will live here.</div>`;
}

const orbit = `<div class="hero-art" aria-label="A path from current state through evidence to a desired outcome"><svg viewBox="0 0 470 235" role="img"><defs><marker id="tip" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto"><path d="M0 0L6 3L0 6" fill="none" stroke="#77956b" stroke-width="1.2"/></marker></defs><path d="M48 187C115 185 119 67 207 73S285 159 333 135S365 55 422 40" fill="none" stroke="#84a676" stroke-width="1.8" marker-end="url(#tip)"/><path d="M48 187L422 40" fill="none" stroke="#dde6d2" stroke-dasharray="4 6"/><circle cx="50" cy="187" r="15" fill="#e9efdf" stroke="#c9d6b9"/><circle cx="50" cy="187" r="4" fill="#9aaf87"/><circle cx="210" cy="74" r="7" fill="#eef3e7" stroke="#a4be8e"/><circle cx="329" cy="136" r="7" fill="#eef3e7" stroke="#a4be8e"/><circle cx="422" cy="40" r="26" fill="none" stroke="#c1d2b1"/><circle cx="422" cy="40" r="17" fill="#e8efdd" stroke="#a9c294"/><circle cx="422" cy="40" r="5" fill="#739361"/><text x="23" y="220" fill="#96a38b" font-size="9" font-family="Segoe UI" letter-spacing="1.1">CURRENT STATE</text><text x="162" y="51" fill="#91a17f" font-size="9" font-family="Segoe UI" letter-spacing="1.1">LEARN & ADAPT</text><text x="277" y="173" fill="#91a17f" font-size="9" font-family="Segoe UI" letter-spacing="1.1">FOLLOW EVIDENCE</text></svg><div class="art-caption">A CLEAR OUTCOME. AN ADAPTABLE PATH.</div></div>`;

function renderHome() {
  state.current = null;
  state.draft = null;
  renderSidebar();
  document.querySelector("#breadcrumb").innerHTML = "Workspace <span>/</span> Overview";
  main.innerHTML = `<section class="hero"><div><div class="eyebrow">A LITTLE INTENTION. REAL MOVEMENT.</div><h1>Make the next<br>thing <em>happen.</em></h1><p>Give your goal a direction, a working plan, and a way to learn from what actually happens.</p></div>${orbit}</section>
    ${active() ? `<div class="notice">The engine is committed to <strong>${escape(active().definition.title)}</strong>. A new goal will be saved as a draft. ${button("return-active","Return to active work →","text")}</div>` : ""}
    <form id="goal-form" class="composer"><div class="composer-top"><h2>What do you want to accomplish?</h2><span class="pill">START WITH AN OUTCOME</span></div><label class="sr-only" for="goal-request">Desired outcome</label><textarea id="goal-request" name="request" required maxlength="12000" placeholder="Finish my research paper. Build a useful product. Write the book I've been thinking about…"></textarea><div class="composer-bottom"><div><label class="upload-label" for="goal-files">Add supporting material <small>· text, CSV, JSON or PDF</small></label><input type="file" id="goal-files" class="file-input" multiple accept=".txt,.md,.markdown,.csv,.json,.pdf"><div id="goal-file-tags" class="file-tags"></div></div><button class="btn primary" type="submit">Shape this trajectory <span class="arrow">↗</span></button></div></form>
    <div class="mini-heading">BUILT TO STAY WITH THE WORK</div><section class="principles"><article class="principle"><div class="number">01 / COMMIT</div><h3>One outcome at a time.</h3><p>A clear commitment until you achieve it or decide to cancel.</p></article><article class="principle"><div class="number">02 / ADAPT</div><h3>Let reality guide the plan.</h3><p>Predict, act, record the result, and use what you learn.</p></article><article class="principle"><div class="number">03 / BEGIN AGAIN</div><h3>A fresh start for what’s next.</h3><p>Keep the history. Give your next goal its own working space.</p></article></section><div class="home-footer">◌ Your records stay in this local workspace. AI uses the material you choose to work with.</div>`;
}

async function loadTrajectory(id, tab=state.tab) {
  state.current = await api(`/trajectories/${id}`);
  state.tab = state.current.status === "DRAFT" ? "definition" : tab;
  state.draft = structuredClone(state.current.definition);
  location.hash = id;
  renderSidebar();
  renderWorkspace();
}

function assessments(t) {
  const map = {};
  for (const item of t.assessments) if (item.version === t.version) map[item.criterion_id] = item;
  const newest = t.observations.at(-1)?.created_at || "";
  for (const item of Object.values(map)) item.stale = newest > item.created_at;
  return map;
}

function renderWorkspace() {
  const t = state.current;
  const draft = t.status === "DRAFT";
  const committed = t.status === "COMMITTED";
  const archived = !draft && !committed;
  const running = t.runs.some(r => r.status === "running");
  const paused = t.activity === "paused";
  document.querySelector("#breadcrumb").innerHTML = `Workspace <span>/</span> ${escape(draft ? "Define your trajectory" : archived ? "Archive" : "Active trajectory")}`;
  const controls = draft ? `${button("prepare","✧ Prepare with AI","subtle",disabled(running || !state.settings.connected))}${button("activate","Start trajectory ↗","primary",disabled(running || Boolean(active())))}${button("cancel","Discard","text")}` : committed ? `${button(paused || t.activity === "blocked" ? "resume" : "pause", paused || t.activity === "blocked" ? "Resume work" : "Pause","",disabled(running && paused))}${button("cancel","Cancel trajectory","text")}` : `<a class="btn" href="/api/trajectories/${t.id}/export">Export record ↓</a>`;
  const phases = ["Define","Observe","Plan","Predict","Act","Evaluate","Learn"];
  const runKind = t.runs.find(r=>r.status==="running")?.kind;
  const phase = draft ? 0 : running ? (runKind==="evaluate"?5:runKind==="execute" || t.actions.some(a=>a.status==="running") ? 4:2) : t.lessons.length ? 6 : t.observations.length ? 5 : t.actions.length ? 4 : 1;
  main.innerHTML = `<div class="workspace-head"><div><div class="badge ${t.status.toLowerCase()}">${escape(t.status === "COMMITTED" ? label(t.activity) : t.status)}</div><h1>${escape(t.definition.title)}</h1><p>${escape(t.definition.outcome)}</p></div><div class="head-buttons">${controls}</div></div>
    ${running ? `<div class="notice running-banner"><span class="spinner"></span>Working on this trajectory. Results will appear here when the run finishes.</div>` : ""}
    ${t.activity === "blocked" ? `<div class="notice warning">${escape(t.runs.filter(r => ["failed","interrupted"].includes(r.status)).at(-1)?.detail || "Work needs attention.")} Your commitment is preserved.</div>` : ""}
    ${committed && conflictsOpen(t).length ? `<div class="notice warning">Automatic work and completion are on hold. ${button("tab","Review conflicting sources →","text small",'data-tab="evidence"')}</div>` : ""}
    ${t.activity==="waiting_for_budget" ? `<div class="notice">Daily request limit reached. Next scheduled check ${date(t.next_review)}. ${button("operations","View usage","text small")}</div>` : ""}
    ${paused ? `<div class="notice">This trajectory is paused and still owns the engine. You can continue recording evidence.</div>` : ""}
    ${archived ? `<div class="archived-note">${t.status === "COMPLETED" ? "✓ Outcome verified. The engine is available for your next trajectory." : "Trajectory cancelled. Its history and unfinished work are preserved."}<br><small>${escape(t.closing_note || "")} · ${date(t.closed_at)}</small></div>` : ""}
    <div class="flow" aria-label="Trajectory feedback loop">${phases.map((p,i) => `<div class="flow-step ${i===phase ? "current" : ""}"><span class="num">${i+1}</span>${p}</div>${i<6 ? '<span class="flow-arrow">→</span>' : ""}`).join("")}</div>
    <div class="tabs" role="tablist">${[["work","Workspace"],["definition","Definition"],["evidence","Evidence & lessons"],["history","Timeline"]].map(([key,title]) => `<button role="tab" aria-selected="${state.tab===key}" class="tab ${state.tab===key ? "active" : ""}" data-action="tab" data-tab="${key}">${title}</button>`).join("")}</div>
    <div id="tab-content">${state.tab === "definition" ? (draft ? renderEditor() : renderDefinition(t)) : state.tab === "evidence" ? renderEvidence(t) : state.tab === "history" ? renderHistory(t) : renderWork(t)}</div>`;
}

function renderWork(t) {
  const committed = t.status === "COMMITTED";
  const unavailable = !committed || t.activity === "paused" || t.runs.some(r => r.status === "running");
  const open = t.actions.filter(a => ["queued","running","awaiting_evidence","failed"].includes(a.status));
  const closed = t.actions.filter(a => !open.includes(a));
  const checks = assessments(t);
  const verified = t.definition.criteria.filter(c => checks[c.id]?.satisfied && !checks[c.id]?.stale).length;
  const workingState = t.state_assessments.at(-1)?.body;
  const gaps = workingState?.gaps || t.definition.gaps;
  return `<div class="workspace-grid"><div><div class="panel"><div class="panel-title"><h2>Next actions</h2>${button("add-action","＋ Add action","text",disabled(unavailable))}</div>${open.length ? open.map(a => renderAction(a,t)).join("") : `<div class="empty-state"><div class="empty-symbol">↗</div><h3>${committed ? "Choose the next useful step." : "No open actions."}</h3><p>${committed ? "Build a plan around your outcome, or add a step you already know you need to take." : "Actions and their predictions are preserved with this trajectory."}</p>${committed ? button("cycle","✧ Plan next cycle","primary",disabled(unavailable || !state.settings.connected)) : ""}</div>`}${open.length && committed ? `<div class="small-note">Finish or skip open work before planning the next cycle. Record outcomes when evidence arrives.</div>` : ""}</div>
    ${strategyPanel(t)}
    ${workingState ? `<div class="panel"><div class="panel-title"><h2>What the evidence says now</h2></div><p class="strategy">${escape(workingState.current_state)}</p><small>AI assessment based on ${workingState.evidence_ids.length} recorded observations. The original definition is preserved.</small></div>` : ""}
    ${t.artifacts.length ? `<div class="panel"><div class="panel-title"><h2>Working artifacts</h2><small>${t.artifacts.length} created</small></div>${t.artifacts.map(a => `<div class="file-row"><div class="file-name">▤ ${escape(a.title)}</div>${button("view-artifact","Read →","text",`data-id="${a.id}"`)}</div>`).join("")}</div>` : ""}
    ${closed.length ? `<div class="panel"><div class="panel-title"><h2>Previous actions</h2><small>${closed.length} recorded</small></div>${closed.slice().reverse().map(a => renderAction(a,t)).join("")}</div>` : ""}</div>
    <aside>${committed ? executionPanel(t,unavailable) : ""}<div class="panel"><div class="panel-title"><h2>Completion evidence</h2><span class="pill">${verified} / ${t.definition.criteria.length}</span></div><p class="progress-caption">What needs to be true for this outcome.</p>${t.definition.criteria.map(c => {const check=checks[c.id]; const done=check?.satisfied && !check?.stale; return `<div class="criterion"><h3><span class="check ${done ? "verified" : ""}">${done ? "✓" : "○"}</span>${escape(c.description)}</h3><p>${escape(c.evidence_required)}</p><small>${done ? "Verified with recorded evidence" : check?.stale ? "New evidence — review again" : check ? "Not yet satisfied" : "Awaiting evidence"}</small>${committed ? `<br>${button("assess","Review evidence →","text",`data-id="${c.id}"`)}` : ""}</div>`;}).join("")}<div class="completion-foot">${committed ? button("complete","Verify completion & release ↗","primary wide",disabled(conflictsOpen(t).length || verified !== t.definition.criteria.length || t.runs.some(r=>r.status==="running"))) : `<small>${t.status === "COMPLETED" ? "Completion preserved in the archive." : "Completion requires an active commitment."}</small>`}</div></div>
    ${gaps.length ? `<div class="panel"><div class="panel-title"><h2>Gaps to close</h2></div><ul class="simple-list">${gaps.map(g => `<li>↗ ${escape(g)}</li>`).join("")}</ul></div>` : ""}
    <div class="panel"><div class="panel-title"><h2>Review cadence</h2></div>${committed ? `<form id="schedule-form" class="schedule-row"><label for="schedule-minutes">Review</label><select id="schedule-minutes" name="minutes">${[[0,"Manually"],[15,"Every 15 minutes"],[60,"Hourly"],[1440,"Daily"],[10080,"Weekly"]].map(([v,l]) => `<option value="${v}"${t.schedule_minutes===v ? " selected" : ""}>${l}</option>`).join("")}</select><button type="submit" class="btn small">Save</button></form>
    <label class="check-option"><input type="checkbox" form="schedule-form" name="review_with_ai"${t.execution_policy.review_with_ai?" checked":""}><span>Use AI for reviews and planning</span></label>` : ""}<p class="small-note">${t.execution_policy.scheduled ? "Scheduled passes can run the tools you selected." : "Tools wait for you until scheduled execution is enabled."}  AI review applies to scheduled and on-demand passes and uses your Anthropic account. Keep the application running for scheduled work.</p>${scheduleSummary(t)}</div></aside></div>`;
}

function renderAction(a,t) {
  const s = a.spec;
  const web = s.capability === "brave_search";
  const waiting = s.output_of && !t.artifacts.some(item => item.action_id === s.output_of);
  const editable = t.status === "COMMITTED" && t.activity !== "paused";
  const running = t.runs.some(r => r.status === "running");
  return `<article class="action-card"><div class="action-meta"><span>${escape(toolInfo(s.capability)?.name || s.capability)} · ${s.estimated_hours}h</span><span>${escape(label(a.status))}</span></div><h3>${escape(s.title)}</h3><p>${escape(s.detail)}</p><div class="prediction"><b>${s.prediction_kind === "artifact_check" ? "EXPECTED ARTIFACT" : "PREDICTION"}</b>${escape(s.prediction)}<br><small>${a.due_at ? "Observation due " + date(a.due_at) : "Observe within " + s.observation_days + (s.observation_days===1?" day":" days") + " of execution"}</small></div>${renderToolResult(t,a)}<details><summary>Acceptance check</summary><p>${escape(s.acceptance_check)}</p></details>${s.lessons_applied.map(l => `<div class="lesson-use">↻ Lesson applied: ${escape(l.changed_decision)}</div>`).join("")}
    <div class="action-footer">${editable && ["queued","failed"].includes(a.status) ? button("execute",web ? "Review search" : s.capability === "human_task" ? "I did this" : toolInfo(s.capability)?.mode==="local" ? "Run tool" : "✧ Create artifact","primary small",`data-id="${a.id}"${disabled(running || waiting || (web && !state.settings.search_connected) || (toolInfo(s.capability)?.requires_model && !state.settings.connected))}`) : ""}${a.executed_at ? button("observe","Record result","small",`data-id="${a.id}"`) : ""}${editable && ["queued","failed","awaiting_evidence"].includes(a.status) ? button("skip","Skip","text",`data-id="${a.id}"`) : ""}</div></article>`;
}

function renderDefinition(t) {
  const d = t.definition;
  return `<div class="two-col"><div><div class="panel"><div class="definition-title">Current state</div><p class="definition-text">${escape(d.current_state)}</p><hr><div class="definition-title">Desired state</div><p class="definition-text">${escape(d.desired_state)}</p></div><div class="panel"><div class="panel-title"><h2>Milestones</h2></div><ul class="simple-list">${d.milestones.map(m=>`<li><strong>${escape(m.title)}</strong><br>${escape(m.acceptance_check)}</li>`).join("") || '<li>No milestones defined.</li>'}</ul></div></div><div><div class="panel"><div class="panel-title"><h2>Constraints & unknowns</h2></div><ul class="simple-list">${d.constraints.map(x=>`<li>${escape(x)}</li>`).join("")}${d.unknowns.map(x=>`<li>Unknown: ${escape(x)}</li>`).join("") || (!d.constraints.length ? "<li>No additional constraints recorded.</li>" : "")}</ul><p class="small-note">Capacity: ${d.human_capacity_hours == null ? "not specified" : d.human_capacity_hours + " hours of open work"}</p></div><div class="panel"><div class="panel-title"><h2>Capability needs</h2></div><ul class="simple-list">${d.capability_needs.map(x=>`<li>${escape(x)}<span class="small-status">${describeTool(x)}</span></li>`).join("") || "<li>Human work, local drafting, and source analysis are available.</li>"}</ul></div>${d.questions.length ? `<div class="panel"><h2>Decisions made</h2>${d.questions.map(q=>`<p class="definition-text"><strong>${escape(q.question)}</strong><br>${escape(q.answer)}</p>`).join("")}</div>` : ""}</div></div><div class="notice">Definition version ${t.version}. The outcome stays fixed throughout this commitment. A different outcome starts a new trajectory.</div>`;
}

function renderEditor() {
  const d = state.draft;
  return `<form id="definition-form"><div class="notice">Review what this trajectory means before starting. ${state.settings.connected ? "AI can help prepare the definition from your request and sources." : "Connect AI in Settings to generate a definition, or shape it here yourself."}</div><div class="panel"><div class="editor-section"><h2>The commitment</h2>${field("def-title","Trajectory title",d.title)}${area("def-outcome","The outcome you want",d.outcome)}<div class="field-grid">${area("def-current","Where things stand now",d.current_state,4)}${area("def-desired","What needs to become true",d.desired_state,4)}</div></div>
    <div class="editor-section"><div class="panel-title"><h2>How will you know it's done?</h2>${button("add-criterion","＋ Add condition","text")}</div>${d.criteria.map((c,i)=>`<div class="criterion-edit" data-criterion="${i}"><div class="panel-title"><h3>Completion condition ${i+1}</h3>${d.criteria.length>1 ? button("remove-criterion","Remove","text",`data-index="${i}"`) : ""}</div>${area(`criterion-${i}-description`,"What must be true",c.description,2)}${area(`criterion-${i}-evidence`,"Evidence required",c.evidence_required,2)}<div class="field"><label for="criterion-${i}-verifier">How it will be checked</label><select name="criterion-${i}-verifier" id="criterion-${i}-verifier"><option value="human_acceptance"${c.verifier==="human_acceptance"?" selected":""}>I review the evidence and accept it</option><option value="metric_threshold"${c.verifier==="metric_threshold"?" selected":""}>Compare a recorded metric to a target</option></select></div><details${c.verifier==="metric_threshold"?" open":""}><summary>Metric target (for metric checks)</summary><div class="field-grid">${field(`criterion-${i}-metric`,"Metric name",c.metric||"","text",false)}${field(`criterion-${i}-threshold`,"Target value",c.threshold??"","number",false)}</div><div class="field"><label for="criterion-${i}-comparison">Comparison</label><select id="criterion-${i}-comparison" name="criterion-${i}-comparison">${[["gte","At least"],["lte","At most"],["eq","Exactly"]].map(([v,l])=>`<option value="${v}"${c.comparison===v?" selected":""}>${l}</option>`).join("")}</select></div></details></div>`).join("")}</div>
    ${d.questions.length ? `<div class="editor-section"><h2>Decisions needed before starting</h2>${d.questions.map((q,i)=>area(`question-${i}`,q.question,q.answer,2)).join("")}</div>` : ""}
    <div class="editor-section"><h2>The working setup</h2><div class="field-grid">${area("def-gaps","Gaps to close · one per line",d.gaps.join("\n"),4,false)}${area("def-unknowns","What remains unknown · one per line",d.unknowns.join("\n"),4,false)}</div>${area("def-constraints","Constraints · one per line",d.constraints.join("\n"),3,false)}${area("def-capabilities","Information and capabilities needed · one per line",d.capability_needs.join("\n"),3,false)}${field("def-capacity","Available hours for open work · optional",d.human_capacity_hours??"","number",false)}</div>
    <div class="editor-section"><div class="panel-title"><h2>Milestones</h2>${button("add-milestone","＋ Add milestone","text")}</div>${d.milestones.map((m,i)=>`<div class="criterion-edit">${field(`milestone-${i}-title`,"Milestone",m.title)}${area(`milestone-${i}-check`,"Acceptance check",m.acceptance_check,2)}${button("remove-milestone","Remove milestone","text",`data-index="${i}"`)}</div>`).join("") || '<p class="small-note">Add milestones when they help make the path concrete.</p>'}</div>
    <div class="form-actions"><button class="btn primary" type="submit"${disabled(state.current.runs.some(r=>r.status==="running"))}>Save working definition</button></div></div></form>`;
}

function collectDefinition() {
  const form = document.querySelector("#definition-form");
  if (!form) return state.draft;
  const f = new FormData(form);
  const get = (key) => String(f.get(key) ?? "").trim();
  const lines = key => get(key).split("\n").map(x=>x.trim()).filter(Boolean);
  return {...state.draft, title:get("def-title"),outcome:get("def-outcome"),current_state:get("def-current"),desired_state:get("def-desired"),
    gaps:lines("def-gaps"),unknowns:lines("def-unknowns"),constraints:lines("def-constraints"),capability_needs:lines("def-capabilities"),human_capacity_hours:get("def-capacity")===""?null:Number(get("def-capacity")),
    criteria:state.draft.criteria.map((c,i)=>({...c,description:get(`criterion-${i}-description`),evidence_required:get(`criterion-${i}-evidence`),verifier:get(`criterion-${i}-verifier`),metric:get(`criterion-${i}-metric`)||null,threshold:get(`criterion-${i}-threshold`)===""?null:Number(get(`criterion-${i}-threshold`)),comparison:get(`criterion-${i}-comparison`)})),
    questions:state.draft.questions.map((q,i)=>({...q,answer:get(`question-${i}`)})),
    milestones:state.draft.milestones.map((m,i)=>({...m,title:get(`milestone-${i}-title`),acceptance_check:get(`milestone-${i}-check`)}))};
}

function renderEvidence(t) {
  return `<div class="workspace-grid"><div>${conflictPanel(t)}<div class="panel"><div class="panel-title"><h2>Observed reality</h2>${button("observe","＋ Record evidence","text",disabled(t.status==="DRAFT"))}</div>${reviewCoverage(t)}${t.observations.slice().reverse().map(o=>`<div class="evidence-item"><div class="item-date">${date(o.created_at)} · ${escape(label(o.origin))}</div><p>${escape(o.detail)}</p>${o.metric ? `<span class="pill">${escape(o.metric)}: ${o.value}</span>` : ""}<small>${escape(o.id)}</small></div>`).join("") || '<div class="empty-state"><h3>Let reality speak.</h3><p>Record results, measurements, feedback, and changes as they happen.</p></div>'}</div><div class="panel"><div class="panel-title"><h2>Supporting material</h2>${["DRAFT","COMMITTED"].includes(t.status) ? button("add-source","＋ Add material","text") : ""}</div>${t.sources.map(s=>`<div class="file-row"><span class="file-name">▤ ${escape(s.name)}<br><small>${s.content.length.toLocaleString()} characters · ${date(s.created_at)}</small></span>${button("view-source","Read →","text",`data-id="${s.id}"`)}</div>`).join("") || '<p class="small-note">Add text, Markdown, CSV, JSON, or PDF files as context.</p>'}<p class="small-note">Only extracted page text is saved for PDFs. AI uses bounded, explicitly marked excerpts when material is large.</p></div></div>
    <aside><div class="panel"><div class="panel-title"><h2>Lessons</h2>${button("evaluate","✧ Evaluate","text",disabled(!state.settings.connected || t.status!=="COMMITTED" || t.activity==="paused" || t.runs.some(r=>r.status==="running")))}</div>${t.lessons.slice().reverse().map(l=>`<div class="lesson-card"><div class="action-meta"><span>${escape(l.status)}</span><span>${escape(l.body.confidence)} confidence</span></div><p>${escape(l.body.text)}</p><small>${escape(l.body.applicability)}</small><details><summary>Supporting evidence</summary>${l.body.evidence_ids.map(id=>`<p>${escape(t.observations.find(o=>o.id===id)?.detail || id)}</p>`).join("")}</details>${l.status==="proposed" && t.status==="COMMITTED" ? `<div class="action-footer">${button("accept-lesson","Accept","small",`data-id="${l.id}"`)}${button("reject-lesson","Reject","text",`data-id="${l.id}"`)}</div>` : ""}</div>`).join("") || '<div class="empty-state"><div class="empty-symbol">↻</div><h3>Learn from the result.</h3><p>Evidence-backed lessons appear here for review. Accepted lessons inform the next plan.</p></div>'}</div><div class="panel"><h2>Prediction evaluations</h2>${t.evaluations.slice(-12).reverse().map(e=>`<div class="evidence-item"><span class="badge">${escape(e.verdict)}</span><p>${escape(e.body.explanation)}</p><small>${escape(e.origin)} · ${date(e.created_at)}</small></div>`).join("") || '<p class="small-note">An unobserved outcome stays unknown.</p>'}</div></aside></div>`;
}

function renderHistory(t) {
  const tokens = t.model_calls.reduce((sum,c)=>sum+c.input_tokens+c.output_tokens,0);
  return `<div class="workspace-grid"><div class="panel"><div class="panel-title"><h2>The trajectory so far</h2><a class="btn text" href="/api/trajectories/${t.id}/export">Export full record ↓</a></div>${t.events.slice().reverse().map(e=>`<article class="timeline-item"><h3>${escape(label(e.kind))}</h3><p>${escape(e.detail)}</p><div class="item-date">${date(e.created_at)}</div></article>`).join("")}</div><aside><div class="panel"><h2>Work preserved</h2><ul class="simple-list"><li>${t.sources.length} sources</li><li>${t.actions.length} actions with predictions</li><li>${t.observations.length} observations</li><li>${t.lessons.filter(l=>l.status==="accepted").length} accepted lessons</li><li>${t.search_calls.length} Brave search requests</li><li>${t.model_calls.length} model calls · ${tokens.toLocaleString()} tokens</li></ul><p class="small-note">Created ${date(t.created_at)}. Each source, result, and lesson belongs to this trajectory.</p></div><div class="panel"><h2>Recent runs</h2>${t.runs.slice(-8).reverse().map(r=>`<div class="evidence-item"><span class="badge">${escape(r.kind)} · ${escape(r.status)}</span><p>${escape(r.detail)}</p><div class="item-date">${date(r.created_at)}</div></div>`).join("") || '<p class="small-note">No runs yet.</p>'}</div></aside></div>`;
}

function modal(title, description, content) {
  document.querySelector("#dialog-content").innerHTML = `<div class="modal"><div class="modal-head"><div><h2>${escape(title)}</h2><p>${escape(description)}</p></div><button type="button" class="close-button" data-action="close" aria-label="Close dialog">×</button></div>${content}<div class="dialog-error" role="alert"></div></div>`;
  dialog.showModal();
}

function modalActions(text="Save") {
  return `<div class="form-actions">${button("close","Cancel")}<button type="submit" class="btn primary">${escape(text)}</button></div>`;
}

function showObservation(actionId="") {
  const t = state.current;
  const executed = t.actions.filter(a=>a.executed_at);
  modal("Record what happened", "Keep the observation separate from what you think it means.", `<form id="observation-form"><div class="field"><label for="observation-action">Related action</label><select id="observation-action" name="action_id"><option value="">General evidence for this trajectory</option>${executed.map(a=>`<option value="${a.id}"${a.id===actionId?" selected":""}>${escape(a.spec.title)}</option>`).join("")}</select></div>${area("observation-detail","What actually happened?","",4)}<div class="field-grid">${field("observation-metric","Metric name · optional","","text",false)}${field("observation-value","Measured value · optional","","number",false)}</div><div class="field"><label for="observation-source">Source supporting this observation · optional</label><select name="source_id" id="observation-source"><option value="">Direct observation / user report</option>${t.sources.map(s=>`<option value="${s.id}">${escape(s.name)}</option>`).join("")}</select></div><div class="field"><label for="observation-verdict">How does it compare with the action's prediction?</label><select id="observation-verdict" name="verdict"><option value="unresolved">Unresolved — not enough evidence yet</option><option value="hit">Hit — the prediction held</option><option value="miss">Miss — the prediction did not hold</option><option value="partial">Partial — some of it happened</option></select><small>Use unresolved for general evidence. A missing result does not establish failure.</small></div>${area("observation-lesson","Possible lesson · optional","",2,false)}${modalActions("Record evidence")}</form>`);
}

function showAssessment(criterionId) {
  const t = state.current;
  const c = t.definition.criteria.find(c=>c.id===criterionId);
  modal("Review completion evidence", c.description, `<form id="assessment-form" data-id="${c.id}"><div class="notice">${escape(c.evidence_required)}${c.verifier==="metric_threshold" ? `<br>Metric: ${escape(c.metric)} · ${escape(c.comparison)} ${c.threshold}. The application checks the supplied measurement.` : ""}</div><label>Select the observations that establish this condition</label>${t.observations.slice().reverse().map(o=>`<label class="check-option"><input type="checkbox" name="evidence" value="${o.id}"><span>${escape(o.detail)}${o.metric?`<br><strong>${escape(o.metric)}: ${o.value}</strong>`:""}<br><small>${date(o.created_at)}</small></span></label>`).join("") || '<p class="small-note">Record evidence first. An unsupported claim cannot complete a trajectory.</p>'}<div class="field"><label for="assess-result">Your assessment</label><select name="satisfied" id="assess-result"><option value="true">This condition is satisfied</option><option value="false">This condition is not yet satisfied</option></select></div>${area("assess-rationale","Why does this evidence support your assessment?","",3)}${modalActions("Save assessment")}</form>`);
}

function showAction() {
  modal("Add the next action", "Define what to do, how to check it, and what you expect before acting.", `<form id="action-form">${field("action-title","Action title")}${area("action-detail","What needs to happen?","",3)}<div class="field"><label for="action-capability">Who performs it?</label><select id="action-capability" name="capability">${state.capabilities.map(c=>`<option value="${c.id}">${escape(c.name)} (${c.mode})</option>`).join("")}</select></div><div id="tool-fields"></div><div class="field"><label for="action-criterion">Which completion condition does it advance?</label><select name="criterion_id" id="action-criterion">${state.current.definition.criteria.map(c=>`<option value="${c.id}">${escape(c.description)}</option>`).join("")}</select></div>${area("action-acceptance","How will you check that the action is complete?","",2)}${area("action-prediction","What observable result do you predict?","",2)}<div class="field"><label for="action-prediction-kind">Prediction type</label><select id="action-prediction-kind" name="prediction_kind"><option value="effect">An observable effect or result</option><option value="artifact_check">A verifiable prerequisite artifact</option></select></div><div class="field-grid">${field("action-days","Observe within this many days","7","number")}${field("action-hours","Estimated effort in hours","1","number")}</div>${modalActions("Add action & prediction")}</form>`);
  toolFields();
}

function showSettings() {
  const s = state.settings;
  modal("Settings & connection", "AI helps prepare, plan, critique, evaluate, and draft. Your application owns the records.", `<form id="settings-form"><div class="notice">${s.connected ? "An Anthropic key is configured. Leave the key field empty to keep it." : "Connect your Anthropic API key to enable AI work. Manual work is available now."}</div>${field("settings-key","Anthropic API key","","password",false)}${field("settings-model","Model",s.model)}${field("settings-limit","Maximum model calls per UTC day",s.daily_call_limit,"number")}<p class="small-note">When you run AI work, the selected trajectory's context is sent to Anthropic. The key is saved in this project's local .env file and is never returned to the browser. Your account's API charges apply.</p>${button("operations","Operations, usage & backups →","text small")}<div class="notice"><strong>Brave Search</strong> · ${s.search_connected ? "Key configured" : "No key configured"}<br>Up to ${s.search_limit} searches per UTC day. Set BRAVE_SEARCH_API_KEY in .env and restart to change the connection.</div><p class="small-note">Data directory: ${escape(s.data_directory)}</p>${modalActions("Save connection")}</form>`);
}

async function refresh() {
  const id = state.current?.id;
  await bootstrap();
  if (id) await loadTrajectory(id);
  else renderHome();
}

async function change(path, body={}) {
  await api(`/trajectories/${state.current.id}/${path}`, body);
  await refresh();
}

async function readFiles(files) {
  const sources = [];
  let total = 0;
  for (const file of files) {
    if (!/\.(txt|md|markdown|csv|json|pdf)$/i.test(file.name)) throw new Error("Please add text, Markdown, CSV, JSON or a PDF with selectable text.");
    const pdf = /\.pdf$/i.test(file.name);
    if (!pdf && file.size > 1000000) throw new Error(file.name + " is too large. Add a smaller text source.");
    const {name,content} = pdf ? await pdfSource(file) : {name:file.name,content:await file.text()};
    if (!content.trim() || content.length > 250000 || content.includes("\0")) throw new Error(file.name + " must contain between 1 and 250,000 text characters.");
    total += content.length;
    if (total > 2000000 || sources.length >= 20) throw new Error("Add at most 20 files and 2 million characters at a time.");
    sources.push({name,content});
  }
  return sources;
}

async function handleAction(target) {
  const action = target.dataset.action;
  const id = target.dataset.id;
  if (action === "close") {dialog.close();return;}
  if (action === "settings") {showSettings();return;}
  if (action === "operations") return showOperations();
  if (action === "usage") return showUsage(target.dataset.day);
  if (action === "backups") return showBackups();
  if (action === "make-backup") {
    await api("/backups",{});await showBackups();toast("Backup saved and verified.");return;
  }
  if (action === "preview-backup") return previewBackup(target.dataset.name);
  if (action === "flag-conflict") return flagConflict();
  if (action === "resolve-conflict") return resolveConflict(id);
  if (action === "tab") {
    if (state.tab === "definition" && state.current.status === "DRAFT") state.draft = collectDefinition();
    state.tab = target.dataset.tab;renderWorkspace();return;
  }
  if (action === "return-active") {await loadTrajectory(active().id,"work");return;}
  if (action === "add-criterion" || action === "remove-criterion" || action === "add-milestone" || action === "remove-milestone") {
    state.draft = collectDefinition();
    if (action === "add-criterion") state.draft.criteria.push({id:"c_"+crypto.randomUUID().slice(0,8),description:"",evidence_required:"",verifier:"human_acceptance",metric:null,threshold:null,comparison:"gte"});
    if (action === "remove-criterion") state.draft.criteria.splice(Number(target.dataset.index),1);
    if (action === "add-milestone") state.draft.milestones.push({id:"m_"+crypto.randomUUID().slice(0,8),title:"",acceptance_check:""});
    if (action === "remove-milestone") state.draft.milestones.splice(Number(target.dataset.index),1);
    renderWorkspace();return;
  }
  if (action === "prepare") {
    if (document.querySelector("#definition-form")) {
      const d=collectDefinition();
      // Preserve valid user refinements so preparation uses the latest supplied information.
      if (document.querySelector("#definition-form").reportValidity()) await api(`/trajectories/${state.current.id}/definition`,{definition:d,expected_version:state.current.version},"PUT");
      else return;
    }
    await change("prepare");toast("Preparing a working definition from your request and material.");return;
  }
  if (action === "activate") {
    if (document.querySelector("#definition-form")) {
      if (!document.querySelector("#definition-form").reportValidity()) return;
      await api(`/trajectories/${state.current.id}/definition`,{definition:collectDefinition(),expected_version:state.current.version},"PUT");
    }
    state.tab="work";await change("activate");toast("Trajectory started. The engine is committed to this outcome.");return;
  }
  if (["pause","resume","complete","cycle","evaluate"].includes(action)) {
    await change(action);toast({pause:"Work paused. Commitment preserved.",resume:"Ready to continue.",complete:"Outcome verified. The engine is available for the next trajectory.",cycle:"Planning the next cycle.",evaluate:"Evaluating recorded evidence."}[action]);return;
  }
  if (action === "cancel") {
    modal(state.current.status==="DRAFT"?"Discard this draft?":"Cancel this trajectory?","This releases the commitment and preserves the record. Work already performed remains in its history.",`<form id="cancel-form">${area("cancel-reason","Reason for cancellation","",3)}${modalActions("Cancel trajectory")}</form>`);return;
  }
  if (action === "execution-settings") {showExecutionSettings();return;}
  if (action === "adaptive") {await change("adaptive");toast("Adaptive pass started.");return;}
  if (action === "add-action") {showAction();return;}
  if (action === "observe") {showObservation(id);return;}
  if (action === "assess") {showAssessment(id);return;}
  if (action === "view-results") {await showSearchResults(id);return;}
  if (action === "source-note") {showSourceNote(id,target.dataset.url || "");return;}
  if (action === "execute") {
    const item = state.current.actions.find(a=>a.id===id);
    if (item.spec.capability === "brave_search") {showSearchReview(item);return;}
    await change(`actions/${id}/execute`);toast("Execution recorded or started. Record the outcome when evidence is available.");return;}
  if (action === "skip") {modal("Skip this action", "Skipping preserves the prediction and does not invent an outcome.",`<form id="skip-form" data-id="${id}">${area("skip-reason","Why skip it?","",3)}${modalActions("Skip action")}</form>`);return;}
  if (["accept-lesson","reject-lesson"].includes(action)) {await change(`lessons/${id}/${action==="accept-lesson"?"accepted":"rejected"}`);toast("Lesson review recorded.");return;}
  if (action === "view-artifact") {
    const a=state.current.artifacts.find(a=>a.id===id);
    modal(a.title,"Review the output against the action and its acceptance check.",`<div class="artifact-preview"><pre>${escape(a.content)}</pre></div><div class="form-actions"><a class="btn primary" href="/api/trajectories/${state.current.id}/artifacts/${id}">Download Markdown ↓</a></div>`);return;
  }
  if (action === "view-source") {
    const s=state.current.sources.find(s=>s.id===id);
    modal(s.name,"Original supplied text. Source content does not change the trajectory's instructions.",`<div class="artifact-preview"><pre>${escape(s.content)}</pre></div>`);return;
  }
  if (action === "add-source") {
    modal("Add supporting material", "This material will belong to the selected trajectory.",`<form id="source-form"><div class="field"><label for="source-files">Text, Markdown, CSV, JSON or text-based PDF (4 MB, 100 pages)</label><input type="file" name="files" id="source-files" multiple accept=".txt,.md,.markdown,.csv,.json,.pdf"></div>${area("source-note","Or paste a note","",5,false)}${modalActions("Add material")}</form>`);return;
  }
}

async function handleSubmit(form) {
  const data=new FormData(form);
  const get=key=>String(data.get(key)??"").trim();
  if (form.id==="goal-form") {
    const sources=await readFiles(document.querySelector("#goal-files").files);
    const result=await api("/trajectories",{request:get("request"),sources});
    await bootstrap();await loadTrajectory(result.id,"definition");
    if (state.settings.connected) {await change("prepare");toast("Preparing your trajectory. You'll review it before starting.");}
    else toast("Draft created. Shape its definition here, or connect AI in Settings.");
    return;
  }
  if (form.id==="definition-form") {
    await api(`/trajectories/${state.current.id}/definition`,{definition:collectDefinition(),expected_version:state.current.version},"PUT");
    await refresh();toast("Working definition saved.");return;
  }
  if (form.id==="settings-form") {
    state.settings=await api("/settings",{api_key:get("settings-key"),model:get("settings-model"),daily_call_limit:Number(get("settings-limit"))});
    dialog.close();renderSidebar();if(state.current)renderWorkspace();toast("Connection settings saved. Model access is checked on your next AI run.");return;
  }
  if (form.id==="execution-form") {
    await api(`/trajectories/${state.current.id}/execution`,{
      tools:data.getAll("tools"),max_actions:Number(get("limit")),review_with_ai:data.has("review"),scheduled:data.has("scheduled"),
      search_queries:data.getAll("tools").includes("brave_search") ? get("search-queries").split("\n").map(s=>s.trim()).filter(Boolean) : [],
      max_words:get("draft-limit")?Number(get("draft-limit")):null,
      required_phrases:get("draft-phrases").split("\n").map(s=>s.trim()).filter(Boolean)
    },"PUT");
    dialog.close();await refresh();toast("Execution permissions saved for this trajectory.");return;
  }
  if (form.id==="schedule-form") {await change("schedule",{minutes:Number(get("minutes")),review_with_ai:data.has("review_with_ai")});toast("Review cadence saved.");return;}
  if(form.id==="usage-form") {
    await api("/operations/usage",{day:form.dataset.day,model:Number(get("model")),search:Number(get("search"))});
    await showUsage(form.dataset.day);toast("Comparison saved.");return;
  }
  if(form.id==="restore-form") {
    if(get("confirmation")!=="RESTORE")throw new Error("Type RESTORE to confirm replacement.");
    await api("/restore",{preview:form.dataset.preview,confirmation:"RESTORE"});
    location.replace(location.pathname+"?restored=1");return;
  }
  let path, body;
  if(form.id==="conflict-form"){path="conflicts";body={source_a:get("source-a"),source_b:get("source-b"),issue:get("issue")};}
  if(form.id==="resolve-form"){path=`conflicts/${form.dataset.id}/resolve`;body={reason:get("reason")};}
  if (form.id==="search-form") {path=`actions/${form.dataset.id}/execute`;body={};}
  if (form.id==="note-form") {path=`actions/${form.dataset.id}/notes`;body={url:get("source-url"),note:get("source-finding")};}
  if (form.id==="cancel-form") {path="cancel";body={reason:get("cancel-reason")};}
  if (form.id==="skip-form") {path=`actions/${form.dataset.id}/skip`;body={reason:get("skip-reason")};}
  if (form.id==="observation-form") {
    path="observations";
    body={detail:get("observation-detail"),action_id:get("action_id")||null,source_id:get("source_id")||null,metric:get("observation-metric")||null,value:get("observation-value")===""?null:Number(get("observation-value")),verdict:get("verdict"),lesson:get("observation-lesson")};
  }
  if (form.id==="action-form") {
    path="actions";body={title:get("action-title"),detail:get("action-detail"),capability:get("capability"),acceptance_check:get("action-acceptance"),prediction:get("capability")==="check_text"?"All specified checks will pass.":get("action-prediction"),
      input_id:get("input_id").startsWith("step:")?null:get("input_id")||null,
      output_of:get("input_id").startsWith("step:")?get("input_id").slice(5):null,query:get("query")||null,max_words:get("max_words")?Number(get("max_words")):null,
      required_phrases:get("required_phrases").split("\n").map(s=>s.trim()).filter(Boolean),prediction_kind:get("prediction_kind"),observation_days:Number(get("action-days")),estimated_hours:Number(get("action-hours")),criterion_ids:[get("criterion_id")],depends_on:[],lessons_applied:[]};
  }
  if (form.id==="assessment-form") {
    path="assessments";body={criterion_id:form.dataset.id,evidence_ids:data.getAll("evidence"),satisfied:get("satisfied")==="true",rationale:get("assess-rationale")};
    if(!body.evidence_ids.length)throw new Error("Select at least one supporting observation.");
  }
  if (form.id==="source-form") {
    const tid=state.current.id;
    const sources=await readFiles(document.querySelector("#source-files").files);
    if(get("source-note"))sources.push({name:"context-note.md",content:get("source-note")});
    if(!sources.length)throw new Error("Choose a file or paste a note.");
    for(const source of sources)await api(`/trajectories/${tid}/sources`,source);
    dialog.close();await refresh();toast("Material added to this trajectory.");return;
  }
  if(path){await api(`/trajectories/${state.current.id}/${path}`,body);dialog.close();await refresh();toast("Recorded in this trajectory.");}
}

document.addEventListener("click",async event=>{
  const target=event.target.closest("[data-action]");
  if(!target || target.disabled || state.busy)return;
  state.busy=true;
  try{await handleAction(target);}catch(error){toast(error.message,true);if(dialog.open)document.querySelector(".dialog-error").textContent=error.message;}
  finally{state.busy=false;}
});

document.addEventListener("submit",async event=>{
  event.preventDefault();
  if(state.busy)return;
  state.busy=true;
  const submit=event.target.querySelector('button[type="submit"]');
  if(submit)submit.disabled=true;
  try{await handleSubmit(event.target);}catch(error){toast(error.message,true);if(dialog.open)document.querySelector(".dialog-error").textContent=error.message;}
  finally{state.busy=false;if(submit)submit.disabled=false;}
});

document.querySelector("#home").addEventListener("click",()=>{location.hash="";renderHome();});
document.querySelector("#new-trajectory").addEventListener("click",()=>{location.hash="";renderHome();document.querySelector("#goal-request").focus();});
document.querySelector("#settings").addEventListener("click",showSettings);
document.querySelector("#trajectory-list").addEventListener("click",event=>{
  const id=event.target.closest("[data-id]")?.dataset.id;
  if(id)loadTrajectory(id,"work").catch(error=>toast(error.message,true));
});
document.addEventListener("change",event=>{
  if(event.target.name==="tools" && event.target.value==="brave_search") document.querySelector("#web-permissions").open=event.target.checked;
  if(event.target.id==="action-capability") toolFields();
  if(event.target.id==="goal-files") document.querySelector("#goal-file-tags").textContent=Array.from(event.target.files).map(f=>f.name).join(" · ");
});
document.addEventListener("dragover",event=>{
  if(event.target.closest(".composer")){event.preventDefault();event.target.closest(".composer").classList.add("dragover");}
});
document.addEventListener("drop",event=>{
  const composer=event.target.closest(".composer");
  if(composer){event.preventDefault();composer.classList.remove("dragover");const files=document.querySelector("#goal-files");files.files=event.dataTransfer.files;files.dispatchEvent(new Event("change",{bubbles:true}));}
});
dialog.addEventListener("click",event=>{if(event.target===dialog)dialog.close();});

async function poll() {
  if(state.busy || dialog.open || document.activeElement?.closest('#schedule-form,[form="schedule-form"]'))return;
  try {
    await bootstrap();
    if(state.current){
      const fresh=await api(`/trajectories/${state.current.id}`);
      if(state.busy || dialog.open || state.current?.id!==fresh.id)return;
      const hadRun=state.current.runs.some(r=>r.status==="running");
      const changed=fresh.updated_at!==state.current.updated_at || fresh.events.length!==state.current.events.length || fresh.runs.some(r=>r.status==="running");
      const editing=state.current.status==="DRAFT" && !hadRun;
      if(changed && !editing){state.current=fresh;state.draft=structuredClone(fresh.definition);renderWorkspace();renderSidebar();}
    }
  }catch{/* Keep the current view while the local server restarts. */}
}

(async()=>{
  try{await bootstrap();const id=location.hash.slice(1);if(id && state.trajectories.some(t=>t.id===id))await loadTrajectory(id,"work");else if(active())await loadTrajectory(active().id,"work");else renderHome();if(location.search==="?restored=1"){history.replaceState(null,"",location.pathname+location.hash);toast("Workspace restored. A recovery copy is available in Backups.");}setInterval(poll,3500);}
  catch(error){main.innerHTML=`<div class="notice error">${escape(error.message)} Reload once the local server is running.</div>`;}
})();
