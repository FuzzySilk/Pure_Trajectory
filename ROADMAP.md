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
| Test another domain | Live sensor trial passed with a missed prediction, accepted lesson, revised analysis, linked text check and persisted review | Inspect the changed decision, actual report and independent text check in [validation](VALIDATION.md). |
| Recover scheduled work | Separate search budget, durable reservations and explicit retry after an interrupted request | Simulate due reviews across a restart, exhaust the limit, restore the test database and resume. |
| Review longer histories | Bounded selection of recent, older, relevant and pending evidence with visible coverage | Follow a 122-observation backlog until every ID appears in review and older relevant evidence remains available. |
| Connect actions | Store a planned output reference and resolve its artifact at dispatch | Run an analysis and a check on that analysis in one pass. Reject invalid or out-of-scope references. |
| Research public information | Optional Brave Search, exact automatic query approvals, ephemeral previews and user findings with URLs | Inspect a proposed query, open a source and save a finding. Check that raw results remain out of exports. |
| Read documents | Extract page-labelled text locally from a PDF | Confirm that mixed pages retain their numbers and an image-only file asks for OCR. |

## 0.4.0 · Sustained Unattended Operation

The earlier plan combined product changes with a multi-day field trial. The implementation now records enough history to investigate a missed interval, a stopped request or a difference in provider counts. The offline test suite covers the release checks. A multi-day run is optional.

| Goal | Delivered | How to verify |
| --- | --- | --- |
| Recover after downtime | Claim one due slot and its run atomically, count missed intervals and preserve the cadence after sleep. | Race two pollers after 48 hours of simulated downtime. Confirm one receipt, 192 missed intervals and the original next quarter hour. |
| Keep spending bounded | Track both providers by UTC date, defer fresh steps at a local cap, require manual handling for interrupted paid work and check planning capacity. | Simulate three dates across database reopens and compare each day's calls with its stored reservations. |
| Explain inactivity | Operations shows the heartbeat, next check, recent decisions and seven days of usage comparisons. | Let the queue empty and check the reason. Enter a provider count and verify the difference without changing the cap. |
| Handle conflicting sources | Select relevant page excerpts, compare cited claims and wait for a recorded human decision. | Compare a late PDF passage against a bulletin. Resolve the disagreement and verify the next permitted check uses the decision. |
| Recover a workspace | Verify a local backup, preview ownership, save a recovery copy, restore paused and retain known reservations. | Reject stale previews, changed bytes and a different commitment. Inject a failed restore and verify the previous records and triggers. |

### Field trial

**Status — stopped after the first successful check.** The accelerated scheduler test passed all 64 actions. A second installation passed the recovery rehearsal on the same host. The real-time trial is optional and requires explicit approval before starting or resuming. No test worker or follow-up is scheduled.

1. Only with prior approval, run `python validate_sustained.py --watch` from an interactive terminal and confirm with `START`. Budget about 63 hours or longer for a fresh run. Its isolated fixture queues 64 local text checks with an hourly cadence and one permitted action per pass. Check that the run crosses UTC midnight. Test downtime by stopping and restarting the worker across at least two missed intervals. For a controlled gap, start with `--once` and launch `--watch` just over three hours later. Record any actual machine sleep and wake times separately. The trial has no AI or search connection.
2. Run `python validate_sustained.py --report`. The report opens the trial database read-only. Expect multiple starts and UTC dates, a gap consistent with downtime, no burst on restart, one unique successful receipt per check and zero provider calls. The runner checks the slot timing and the receipt linked to each run. Investigate any difference before relying on unattended work. Save just the aggregate results in [validation](VALIDATION.md).
3. Separately, during authorized provider use, choose a small request budget, record the starting dashboard counts, and use **Operations & backups → Compare provider totals** on both sides of midnight UTC. Compare equivalent reporting periods for each provider. Separate other key users, validation workspaces and delayed reporting. Document discrepancies before changing limits.
4. To repeat the successful recovery rehearsal, use a second installation with a trusted synthetic backup. Confirm the restored owner is paused, the history is readable and there is no dispatch until resume. Recheck permissions and actual requests made since the backup.

## Next milestone · Field results and reliability

Use the field record to decide whether to add optional start-at-login, failure notifications, automatic backup retention or longer usage history. Measure the cost of reading long timelines before changing how history is stored. Preserve the single commitment and explicit tool approvals through each change.

## Later extensions

- Add image input and optional OCR with visible extraction confidence.
- Add a user-selected project folder with scoped access, previews, and recovery before allowing file changes. Design separate approvals and reconciliation for messages or external submissions.
- Add reusable templates, explicit promotion of selected lessons and versioned amendments within a fixed outcome.
- Consider service integrations only after each operation has a concrete permission model, error handling and duplicate-prevention tests.

The existing outcome lock, manual controls, local history and human completion review remain the baseline for every extension.
