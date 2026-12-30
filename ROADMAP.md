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

## Next milestone · Verify adaptation across domains

1. **Test a second kind of goal.** Start with a small CSV and a data-quality problem. Save the first prediction, introduce a conflicting measurement and verify that the following analysis changes for a traceable reason. Record failures as well as successes.
2. **Test unattended operation over time.** Run a full schedule across restarts, an exhausted provider budget and a mid-run interruption. Check for repeated charges, duplicate outputs or a lost commitment. Verify restoring a backup on a clean installation.
3. **Improve evidence selection.** Retrieve relevant older evidence when the context window is full. Track review coverage explicitly for long histories and avoid relying on a recent excerpt alone.
4. **Make next actions easier to coordinate.** Support dependencies within a proposed plan, with explicit references to the output of an earlier step. Retain the prediction and permissions check before dispatch.

These are proposed follow-ups. No deadline is set.

## Later extensions

- Add PDF and image intake, then a read-only research adapter with source provenance.
- Add a user-selected project folder with scoped access, previews, and recovery before allowing file changes. Design separate approvals and reconciliation for messages or external submissions.
- Add reusable templates, explicit promotion of selected lessons and versioned amendments within a fixed outcome.
- Consider service integrations only after each operation has a concrete permission model, error handling and duplicate-prevention tests.

The existing outcome lock, manual controls, local history and human completion review remain the baseline for every extension.
