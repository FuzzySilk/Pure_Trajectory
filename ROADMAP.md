# Pure Trajectory development plan

## Why the plan changed

The original three builds covered commitment, adaptation and long-running work. Version 0.1 already included scheduling and recovery, while the most important question remained open. Can a measured failure change the next decision and improve a deliverable? Version 0.2 puts that experiment first.

## 0.2.0 · Adaptive Execution

| Goal | Delivered | How to verify |
| --- | --- | --- |
| Protect the commitment | Existing ownership and completion checks, additive database upgrade, scoped tool permissions | Upgrade a paused commitment, cancel it, then activate an unrelated goal. Permissions start empty. |
| Let the engine do useful work | Five program tools and a human handoff. Local tools check text, find passages and summarize CSV. Model tools draft and analyze. | Queue an allowed check and a human action. Run a pass and inspect the output and untouched human step. |
| Adapt from evidence | General observations, measured checks, recent artifact context, accepted lessons and a strategy history | Follow a result through its lesson and the next action. Inspect the previous approach in the workspace. |
| Protect deliverable quality | Draft content and review notes are separate. Optional word and phrase checks allow one corrective attempt. | Give a draft a tight word limit. Inspect the recorded attempt counts and any missed phrases. |
| Control background work | Explicit permission per tool and trajectory, separate scheduling switch, action and model budgets, logged scheduler errors | Enable one scheduled local tool with AI review off. The scheduler waits after the queue empties. |
| Keep a useful record | JSON now includes definition versions, lesson decisions, reviews, plan history and tool receipts | Export a trajectory with a revised definition and a reviewed lesson. |

See [validation](VALIDATION.md) for the live trial, offline tests and limits of the evidence.

## 0.3.0 · Research & Evidence

| Goal | Implementation | How to verify |
| --- | --- | --- |
| Test another domain | A sensor CSV with one missing reading, a missed prediction and a revised report | Inspect the changed decision, actual report and independent text check in [validation](VALIDATION.md). |
| Recover scheduled work | Separate search budget, durable reservations and explicit retry after an interrupted request | Simulate due reviews across a restart, exhaust the limit, restore the test database and resume. |
| Review longer histories | Bounded selection of recent, older, relevant and pending evidence with visible coverage | Follow a 122-observation backlog until every ID appears in review and older relevant evidence remains available. |
| Connect actions | Store a planned output reference and resolve its artifact at dispatch | Run an analysis and a check on that analysis in one pass. Reject invalid or out-of-scope references. |
| Research public information | Optional Brave Search, exact automatic query approvals, ephemeral previews and user findings with URLs | Inspect a proposed query, open a source and save a finding. Check that raw results remain out of exports. |
| Read documents | Extract page-labelled text locally from a PDF | Confirm that mixed pages retain their numbers and an image-only file asks for OCR. |

## Next milestone · Validate sustained use

1. Repeat the live sensor trial with the restricted evaluation schema. Confirm the proposed report, linked check, lesson attribution and successful final review before tagging this build.
2. Run an actual multi-day trial across sleep, restart and a UTC budget rollover. Compare local request records with provider usage and document any gaps.
3. Test research with conflicting original sources. Check attribution and how uncertainty affects the next action. Evaluate retrieval when the relevant information is on a late PDF page.
4. Add a guided backup and restore workflow with an integrity check, a preview of the restored commitment and rollback on failure.

## Later extensions

- Add image input and optional OCR with visible extraction confidence.
- Add a user-selected project folder with scoped access, previews, and recovery before allowing file changes. Design separate approvals and reconciliation for messages or external submissions.
- Add reusable templates, explicit promotion of selected lessons and versioned amendments within a fixed outcome.
- Consider service integrations only after each operation has a concrete permission model, error handling and duplicate-prevention tests.

The existing outcome lock, manual controls, local history and human completion review remain the baseline for every extension.
