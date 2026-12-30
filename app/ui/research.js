"use strict";

async function pdfSource(file) {
  if (file.size > 4000000) throw new Error("PDFs must be under 4 MB. Split larger documents before importing.");
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 16384) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 16384));
  }
  const data = await api("/pdf-text", {name:file.name, encoded:btoa(binary)});
  if (data.skipped.length) toast("No selectable text on PDF pages " + data.skipped.join(", ") + ".");
  return {name:data.name, content:data.content};
}

function showSearchReview(action) {
  modal("Review web search", "Only this query and search options are sent to Brave. Each request counts against the daily search limit.",
    `<form id="search-form" data-id="${action.id}">
       <div class="notice search-query">${escape(action.spec.query)}</div>
       <p>Brave results are temporary. Open a page to verify it and record your own findings.</p>
       ${modalActions("Search with Brave")}</form>`);
}

async function showSearchResults(aid) {
  const tid = state.current.id;
  const {results} = await api(`/trajectories/${tid}/actions/${aid}/results`);
  if (state.current?.id !== tid) return;
  const rows = results.map(row => `<article class="web-result">
    <a href="${escape(row.url)}" rel="noopener noreferrer" target="_blank">${escape(row.title)} ↗</a>
    <small>${escape(row.url)}</small><p>${escape(row.description)}</p>
    ${button("source-note","Record a finding","small",`data-id="${aid}" data-url="${escape(row.url)}"`)}</article>`).join("");
  modal("Search results", "Open an original page to check it. These previews expire after 15 minutes or on restart.",
    rows || '<div class="notice">No results. Try a more specific query.</div>');
}

function showSourceNote(aid, url) {
  if (dialog.open) dialog.close();
  modal("Record a finding", "Save your observation with the address of the page you reviewed. Future AI work may use this evidence.",
    `<form id="note-form" data-id="${aid}">${field("source-url","Page reviewed",url,"url")}
      ${area("source-finding","What did you verify on this page?","",5)}
      ${modalActions("Save finding")}</form>`);
}

function searchResult(t, action, receipt) {
  const canReview = t.status === "COMMITTED";
  return `<div class="tool-output"><strong>Brave Search</strong><p>${escape(receipt.detail)}</p>
    ${canReview ? button("view-results", "View results", "small", `data-id="${action.id}"`) +
      button("source-note","Record a finding","text",`data-id="${action.id}"`) : ""}
    <small>${canReview ? "Previews expire after 15 minutes. Record the outcome to close this action." : "Preview closed. Saved findings are in Evidence & lessons."}</small></div>`;
}

function reviewCoverage(t) {
  const reviewed = new Set(t.evidence_reviews.flatMap(r=>r.body.observation_ids));
  const inputs = t.observations.filter(o=>["human","measurement"].includes(o.origin));
  if (!inputs.length) return "";
  const pending = inputs.filter(o=>!reviewed.has(o.id)).length;
  return `<p class="small-note">${inputs.length-pending} of ${inputs.length} observations included in AI reviews · ${pending} pending</p>`;
}
