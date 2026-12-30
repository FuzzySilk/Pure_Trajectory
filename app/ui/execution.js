"use strict";

function toolInfo(id) {
  return state.capabilities.find(c => c.id === id);
}

function describeTool(id) {
  const tool = toolInfo(id);
  if (!tool) return "Requires a human step or a new integration";
  if (tool.mode === "human") return "Performed by you";
  if (tool.mode === "web") return state.settings.search_connected ? "Brave key configured" : "Requires a Brave Search key";
  if (tool.mode === "local") return "Available locally";
  return state.settings.connected ? "AI key configured" : "Requires an AI connection";
}

function inputNames(t) {
  return [...t.sources, ...t.artifacts.map(a => ({id:a.id, name:a.title, artifact:true}))];
}

function executionPanel(t, unavailable) {
  const policy = t.execution_policy;
  const selected = policy.tools.map(key => toolInfo(key)?.name || key);
  const pending = t.lessons.filter(l => l.status === "proposed").length;
  const last = t.runs.filter(r => ["adaptive","scheduled"].includes(r.kind) && r.status === "succeeded").at(-1);
  const active = t.runs.some(r => r.status === "running");
  const mode = !selected.length ? "Manual" : policy.scheduled ? "Scheduled" : "On demand";
  const next = !t.schedule_minutes ? "Reviews off" :
    !policy.scheduled && !(policy.review_with_ai && state.settings.connected) ? "Schedule idle. Enable AI reviews or scheduled tools." :
    "Next review " + date(t.next_review);
  return `<section class="panel automation"><div class="panel-title"><h2>Adaptive execution</h2><span class="pill">${mode}</span></div>
    <p>${selected.length ? escape(selected.join(" · ")) : "Choose which tools may run together on this trajectory."}</p>
    ${selected.length ? `<small>Up to ${policy.max_actions} per pass · ${policy.review_with_ai && state.settings.connected ? "AI review and planning" : "Queued work only"}</small>` : ""}
    ${pending ? `<div class="review-needed">${button("tab",`Review ${pending} proposed lesson${pending===1?"":"s"} →`,"text",'data-tab="evidence"')}</div>` : ""}
    <div class="action-footer">${selected.length ? button("adaptive","Run a pass","primary small",disabled(unavailable || pending || conflictsOpen(t).length || t.activity === "blocked")) : ""}
    ${button("execution-settings",selected.length ? "Manage tools" : "Choose tools",selected.length ? "small" : "primary small",disabled(active))}</div>
    ${last ? `<p class="run-summary">${escape(last.detail)}<br><small>${date(last.finished_at)}</small></p>` : ""}
    <small>${escape(next)}</small></section>`;
}

function showExecutionSettings() {
  const t = state.current;
  const p = t.execution_policy;
  const options = state.capabilities.filter(tool => tool.mode !== "human").map(tool =>
    `<label class="check-option tool-option"><input type="checkbox" name="tools" value="${tool.id}"${p.tools.includes(tool.id) ? " checked" : ""}>
        <span><b>${escape(tool.name)}</b> · ${tool.mode === "web" ? "Web" : tool.requires_model ? "AI" : "Local"}<br><small>${escape(tool.description)}</small></span></label>`).join("");
  modal("Adaptive execution", "Choose what the program can run on its own for this trajectory. You can still start individual actions yourself.",
    `<form id="execution-form">${options}
    <details${p.tools.includes("brave_search") ? " open" : ""} id="web-permissions"><summary>Approved Brave searches</summary>
    <p class="small-note">To enable automatic search, select Search the web and list up to 10 exact public queries. All other queries wait for manual review. Never include private information.</p>
    ${area("search-queries","Exact queries · one per line",p.search_queries.join("\n"),3,false)}</details>
    <div class="field"><label for="pass-limit">Maximum actions per pass</label>
    <select id="pass-limit" name="limit">${[1,2,3,4,5].map(n => `<option${p.max_actions===n?" selected":""}>${n}</option>`).join("")}</select></div>
    <details${p.max_words || p.required_phrases.length ? " open":""}><summary>Draft checks for this trajectory</summary>
    <p class="small-note">Apply to all AI drafts, including individual runs. Count words separated by spaces or line breaks. Retry once if a rule fails. Each attempt uses an AI call.</p>
    ${field("draft-limit","Maximum words",p.max_words || "","number",false)}
    ${area("draft-phrases","Required phrases (one per line)",p.required_phrases.join("\n"),3,false)}</details>
    <label class="check-option"><input type="checkbox" name="review"${p.review_with_ai ? " checked":""}><span>Use AI for reviews and planning on scheduled and on-demand passes</span></label>
    <label class="check-option"><input type="checkbox" name="scheduled"${p.scheduled ? " checked":""}${disabled(!t.schedule_minutes)}><span>Run these tools on each scheduled review</span></label>
    <p class="small-note">${t.schedule_minutes ? "The app must be running for scheduled work." : "Save a review cadence first to enable scheduled execution."} AI tools and AI reviews send trajectory context to Anthropic and use your account. Local tools work without a key. Clear all tools and scheduled execution to return to manual control.</p>
    ${modalActions("Save permissions")}</form>`);
}

function toolFields() {
  const id = document.querySelector("#action-capability").value;
  const tool = toolInfo(id);
  const inputs = inputNames(state.current).filter(a => id !== "summarize_csv" || (!a.artifact && /\.csv$/i.test(a.name)));
  const needsInput = tool.fields.includes("input_id");
  if (needsInput && id !== "summarize_csv") {
    for (const a of state.current.actions) {
      if (["queued","failed"].includes(a.status) && !["human_task","brave_search"].includes(a.spec.capability)) {
        inputs.push({id:"step:"+a.id, name:a.spec.title, planned:true});
      }
    }
  }
  const autoPredict = id === "check_text";
  const prediction = document.querySelector("#action-prediction");
  prediction.required = !autoPredict;
  prediction.closest(".field").hidden = autoPredict;
  const kind = document.querySelector('[name="prediction_kind"]');
  kind.closest(".field").hidden = autoPredict;
  document.querySelector("#tool-fields").innerHTML = `<p class="small-note">${escape(tool.description)}</p>
    ${needsInput ? `<div class="field"><label for="tool-input">Input from this trajectory</label>
    <select id="tool-input" name="input_id" required><option value="">${inputs.length ? "Select input" : "Add compatible material under Evidence & lessons"}</option>
    ${inputs.map(a => `<option value="${a.id}">${a.planned ? "Planned output" : a.artifact ? "Artifact" : "Source"} · ${escape(a.name)} · ${a.id.slice(-5)}</option>`).join("")}</select></div>` : ""}
    ${autoPredict ? field("max_words","Maximum words · optional","","number",false) + area("required_phrases","Required phrases · one per line","",2,false) + '<p class="small-note">Specify at least one rule. The prediction is that all selected rules will pass.</p>' : ""}
    ${id === "brave_search" ? field("query","Public query sent to Brave") + '<p class="small-note">Use up to 240 characters and 75 words. You can review this query before sending.</p>' : ""}
    ${id === "find_passages" ? field("query","Find this text") : ""}`;
}

function renderToolResult(t, action) {
  const receipt = t.tool_receipts.find(r => r.action_id === action.id)?.body;
  if (action.spec.capability === "brave_search") {
    return `<div class="search-query"><b>Public query</b> · ${escape(action.spec.query)}</div>` +
      (receipt ? searchResult(t,action,receipt) : '<p class="small-note">' +
       (!state.settings.search_connected ? "Set BRAVE_SEARCH_API_KEY in .env and restart to search." :
        action.status === "failed" ? "Search interrupted or failed. Retrying may count as another request." :
        t.execution_policy.tools.includes("brave_search") && t.execution_policy.search_queries.includes(action.spec.query) ?
        "Approved for automatic execution." : "Requires your review before sending to Brave.") + '</p>');
  }
  const parent = action.spec.output_of;
  const upstream = t.artifacts.find(a => a.action_id === parent);
  if (parent && !upstream) return `<p class="small-note">Waiting for output from ${escape(t.actions.find(a=>a.id===parent)?.spec.title)}.</p>`;
  const item = inputNames(t).find(i => i.id === (parent ? upstream.id : action.spec.input_id));
  return `${item ? `<p class="small-note">Input · ${escape(item.name)} · ${item.id.slice(-5)}</p>` : ""}
    ${receipt ? `<div class="tool-output"><strong>${receipt.verdict === "unresolved" ? "Output ready" : receipt.verdict === "hit" ? "Checks passed" : "Checks missed"}</strong>
    <p>${escape(receipt.detail)}</p>
    ${receipt.draft_checks?.length ? `<small>${receipt.draft_checks.map((r,i) => `Attempt ${i+1} / ${r.words} words / ${r.passed ? "passed" : "missed"}`).join(" &middot; ")}</small><br>` : ""}
    ${receipt.review_notes ? `<details><summary>Review notes</summary><p>${escape(receipt.review_notes)}</p></details>` : ""}
    ${button("view-artifact","Open output →","text",`data-id="${receipt.artifact_id}"`)}</div>` : ""}`;
}

function strategyPanel(t) {
  if (!t.strategy) return "";
  const plan = t.plan_history.at(-1)?.body;
  const previous = plan?.previous_strategy;
  const changed = previous && previous !== t.strategy;
  const lessons = plan ? t.actions.filter(a => plan.action_ids.includes(a.id)).flatMap(a => a.spec.lessons_applied) : [];
  return `<section class="panel"><div class="panel-title"><h2>Current approach</h2></div>
    <p class="strategy">${escape(t.strategy)}</p>
    ${changed ? `<details><summary>Previous approach</summary><p>${escape(previous)}</p></details>` : ""}
    ${lessons.map(use => {
      const lesson = t.lessons.find(l => l.id === use.lesson_id);
      const evidence = lesson?.body.evidence_ids.map(id => t.observations.find(o => o.id === id)?.detail).filter(Boolean) || [];
      return `<div class="lesson-use"><b>What changed</b><p>${escape(use.changed_decision)}</p>
        <details><summary>Lesson and evidence</summary><p>${escape(lesson?.body.text)}</p>
        ${evidence.map(detail => `<p>${escape(detail)}</p>`).join("")}</details></div>`;
    }).join("")}</section>`;
}
