"use strict";

function showPanel(title, subtitle, body) {
  if (dialog.open) dialog.close();
  modal(title, subtitle, body);
  dialog.scrollTop = 0;
}

const backToOperations = () => button("operations","← Operations","text small");

function conflictsOpen(t) {
  return t.evidence_conflicts.filter(c => !t.resolutions.some(r => r.conflict_id === c.id));
}

function conflictPanel(t) {
  if (t.sources.length < 2) return "";
  const active = t.status === "COMMITTED";
  const cards = t.evidence_conflicts.map(c => {
    const resolution = t.resolutions.find(r=>r.conflict_id===c.id);
    const note = resolution && t.observations.find(o=>o.id===resolution.observation_id);
    const sources = [c.source_a,c.source_b].map(id => {
      const name = t.sources.find(s=>s.id===id)?.name;
      return button("view-source",escape(name),"text small",`data-id="${id}"`);
    }).join(" · ");
    return `<article class="evidence-item"><small>${resolution?"Resolved":"Open"} · ${escape(label(c.origin))}</small>
      <p>${escape(c.issue)}</p><div class="source-links">${sources}</div>
      ${note ? `<p>${escape(note.detail)}</p>` : active ? button("resolve-conflict","Record decision","primary small",`data-id="${c.id}"`) : ""}</article>`;
  });
  return `<section class="panel"><div class="panel-title"><h2>Source conflicts</h2>
      ${active ? button("flag-conflict","Flag disagreement","text small") : ""}</div>
      ${cards.join("") || '<p class="small-note">Flag conflicting claims to hold automatic work until you record a decision.</p>'}</section>`;
}

function flagConflict() {
  const choices = state.current.sources.map(s=>`<option value="${s.id}">${escape(s.name)} · ${s.id.slice(-5)}</option>`).join("");
  showPanel("Flag a disagreement","Automatic work and completion will wait for your decision.",
    `<form id="conflict-form">${["a","b"].map((key,i)=>`<div class="field"><label for="source-${key}">Source ${i+1}</label>
      <select name="source-${key}" id="source-${key}" required><option value="">Select a source</option>${choices}</select></div>`).join("")}
      ${area("issue","Which claims disagree? Include page numbers if available.")}
      ${modalActions("Flag disagreement")}</form>`);
}

function resolveConflict(id) {
  const entry = state.current.evidence_conflicts.find(c=>c.id===id);
  showPanel("Resolve a disagreement",entry.issue,
    `<form id="resolve-form" data-id="${id}">${area("reason","What should the next step rely on, and why?")}
     <p class="small-note">Your decision becomes evidence. The original claims remain available.</p>
     ${modalActions("Save decision")}</form>`);
}

function scheduleSummary(t) {
  const recent = t.schedule_checks.at(-1);
  if (t.status!=="COMMITTED") return "";
  return `<div class="ops-summary">${recent?`<small>Last review · ${date(recent.created_at)}</small>
    <p>${escape(recent.decision)}${recent.missed ? " · " + recent.missed + " earlier intervals skipped" : ""}</p>`:""}
    ${button("operations","Review activity & usage →","text small")}</div>`;
}

function usageBar(title,used,limit) {
  return `<div class="ops-usage"><div><strong>${title}</strong><span>${used} / ${limit}</span></div>
    <progress value="${used}" max="${Math.max(limit,1)}" aria-label="${title} requests"></progress></div>`;
}

async function showOperations() {
  const data = await api("/operations");
  const owner = data.owner, today = data.usage[0];
  const enabled = owner?.schedule_minutes && !["paused","blocked"].includes(owner.activity);
  const summary = !owner ? "No active commitment" : !enabled ? (owner.schedule_minutes ? label(owner.activity) : "Manual reviews") :
      "Next review " + date(owner.next_review);
  const checks = data.checks.map(c=>`<div class="ops-log"><small>${date(c.created_at)} · due ${date(c.due_at)}</small>
      <p>${escape(c.detail || c.decision)}</p>${c.missed?`<small>${c.missed} earlier intervals skipped after downtime</small>`:""}</div>`).join("");
  showPanel("Operations","Review the scheduler, request limits and local recovery options.",
    `<div class="ops-status"><strong>${escape(summary)}</strong><small>Scheduler ${data.scheduler ? "running" : "offline"} ·
       ${data.last_tick ? "last check " + date(data.last_tick) : "waiting for the first check"}</small>
       ${data.last_error ? `<p>Last check failed · ${escape(data.last_error)}</p>` : ""}</div>
     <div class="ops-heading"><h3>Requests today</h3><small>Reset ${date(data.reset_at)} local time</small></div>
     ${usageBar("Anthropic",today.model,state.settings.daily_call_limit)}
     ${usageBar("Brave Search",today.search,state.settings.search_limit)}
     <p class="small-note">Counts cover this workspace. Failed or interrupted requests can count toward a limit.</p>
     <div class="ops-actions">${button("usage","Compare provider totals","small")}${button("backups","Backups & restore","small")}</div>
     <div class="ops-heading"><h3>Recent scheduled checks</h3>${button("operations","Refresh","text small")}</div>
     ${checks || '<p class="small-note">No scheduled checks for the active trajectory yet.</p>'}`);
}

async function showUsage(day) {
  const data=await api("/operations");
  const item=data.usage.find(row=>row.day===day) || data.usage[0];
  const rows=data.usage.map(d=>{
    const delta=(name)=>d.reported ? d.reported[name]-d[name] : null;
    const value=(name)=>d.reported ? `${d[name]} / ${d.reported[name]}${delta(name)===0 ? " ✓" : " ("+(delta(name)>0?"+":"")+delta(name)+")"}` : d[name]+" / —";
    return `<tr><td>${button("usage",d.day,"text small",`data-day="${d.day}"`)}</td><td>${value("model")}</td><td>${value("search")}</td></tr>`;
  }).join("");
  showPanel("Compare request totals","Each cell shows local reservations / provider requests. Differences are provider totals minus local counts.",
    `${backToOperations()}<table class="ops-table"><thead><tr><th>Day · UTC</th><th>Anthropic</th><th>Brave</th></tr></thead><tbody>${rows}</tbody></table>
     <form id="usage-form" data-day="${item.day}"><h3>Provider totals for ${item.day}</h3>
     <p class="small-note">Select a date above. Enter request counts from your provider dashboards for the same UTC day. Shared keys may include use by other apps.</p>
     <div class="field-grid">${field("model","Anthropic requests",item.reported?.model??"","number")}
     ${field("search","Brave searches",item.reported?.search??"","number")}</div>
     ${modalActions("Save comparison")}</form>`);
}

async function showBackups() {
  const data=await api("/backups");
  const rows=data.backups.map(b=>`<div class="file-row"><div><strong>${b.kind==="manual"?"Workspace backup":"Before restore"}</strong>
     <br><small>${date(b.date)} · ${Math.ceil(b.bytes/1024).toLocaleString()} KB</small></div>
     ${button("preview-backup","Preview","small",`data-name="${escape(b.name)}"`)}</div>`).join("");
  showPanel("Backups & restore","Backups include all trajectories, imported text, and execution records. Keep these private. API keys stay in .env.",
    `${backToOperations()}<div class="ops-status"><small>Local backup folder</small><strong>${escape(data.folder)}</strong></div>
     <p class="small-note">Copy backup files to separate storage for protection against disk loss. To use a trusted 0.4 backup, place the unchanged file in this folder.</p>
     ${button("make-backup","Create verified backup","primary small")}
     <div class="ops-heading"><h3>Available copies</h3>${button("backups","Refresh","text small")}</div>
     ${rows||'<p class="small-note">No backups here yet.</p>'}`);
}

async function previewBackup(name) {
  const data=await api("/backups/"+encodeURIComponent(name)+"/preview",{});
  const summary=(title,w)=>`<div class="ops-status"><small>${title} · ${w.count} ${w.count===1?"trajectory":"trajectories"}</small>
    <strong>${escape(w.title||"No current commitment")}</strong>${w.owner?`<small>${escape(w.owner)} · ${escape(label(w.activity))}</small>`:""}</div>`;
  const blocked=data.current.owner && (data.current.activity!=="paused" || data.current.owner!==data.incoming.owner);
  showPanel("Preview restore","Checksum and database checks passed. Restoring replaces the whole workspace and saves a recovery copy first.",
    `${button("backups","← Backups","text small")}${summary("Current workspace",data.current)}${summary("Selected backup",data.incoming)}
      ${blocked ? '<div class="notice">Pause the matching commitment before restoring. Finish or cancel a different active commitment first.</div>' :
      `<form id="restore-form" data-preview="${data.preview}"><p>Restored work starts paused. Check queued steps and tool permissions before resuming. Daily request counts are preserved.</p>
       ${field("confirmation","Type RESTORE to replace this workspace")}${modalActions("Restore workspace")}</form>`}`);
}
