# Pure Trajectory — Sustained Unattended Operation architecture

**Implemented version 0.4.0** · [Operating guide](README.md) · [Development plan](ROADMAP.md) · [Validation record](VALIDATION.md)

## How the engine runs today

The user commits to one definition. Planning can change the approach. Each tool has a narrow job, and all actions, permissions, evidence and outputs belong to the active trajectory. No scheduler or model can mark the overall goal complete.

```mermaid
flowchart TD
    A[Available] --> B[Describe a goal and add sources]
    B --> C[Review definition and completion criteria]
    C --> D[Commit to one trajectory]
    D --> E{How should work start?}
    E -->|Individual action| F[Record prediction and choose one step]
    E -->|Run a pass or scheduled review| G[Read current permissions and evidence]
    G --> H{New evidence and AI review enabled?}
    H -->|Yes| I[Compare sources and evaluate observations]
    H -->|No| J{Open conflict or lesson?}
    I --> J
    J -->|Yes| K[Wait for a human decision]
    K --> E
    J -->|No| L{Open work?}
    L -->|No and planning enabled| M[Propose plan and critique it]
    M --> N[Validate and store actions with predictions]
    L -->|Yes| O{Tool approved and budget available?}
    N --> O
    O -->|No| P[Wait for user or next review]
    O -->|Yes| Q[Run one scoped tool]
    F -->|Program action| Q
    F -->|Human step| R[User records the result]
    Q -->|Local or AI| S[Save output, measurements and receipt]
    Q -->|Web| Y{Approved exact query?}
    Y -->|No| P
    Y -->|Yes| Z[Reserve search and request temporary links]
    Z --> Z1[Save query, count and receipt]
    Z1 --> T
    Z1 --> Z2[User checks original page and records a finding]
    Z2 --> R
    S --> T{Check missed or limit reached?}
    T -->|No and more eligible steps| O
    T -->|Yes or no steps left| U[Review new measurements if enabled]
    U --> P
    R --> P
    P --> E
    P --> V{User verifies every condition with current evidence}
    V -->|Insufficient| E
    V -->|Satisfied| W[Complete and archive]
    D -->|User cancels at any time| X[Cancel and archive]
    W --> A
    X --> A
```

Pause keeps the commitment. It increments the generation, invalidates running workers and returns interrupted local work to the queue. A reserved search or model action requires a manual retry. A worker checks the run, lease, generation and definition before it stores a result. A cancelled request may still incur provider charges. Closure clears tool permissions and the schedule. A new goal starts with its own records.

### How sustained operation works

```mermaid
flowchart TD
    T[Server polls every 15 seconds] --> L[Recover expired leases and check ownership]
    L --> D{Eligible review due?}
    D -->|No| T
    D -->|Yes| Q[Combine overdue intervals into one check]
    Q --> C{Work ready and permitted?}
    C -->|No| I[Record reason and next due time]
    I --> T
    C -->|Yes| R[Save check, next due time and one leased run together]
    R --> V[Review evidence when enabled]
    V --> H{Conflict or proposed lesson?}
    H -->|Yes| U[Wait for a human decision]
    U --> T
    H -->|No| A[Plan if needed and recheck tool authority]
    A --> B{Can the next step start?}
    B -->|Daily allowance unavailable| W[Defer until reset or later cadence]
    B -->|Local tool| E[Execute one step]
    B -->|Provider call| P[Reserve request before sending]
    P --> E
    E -->|Success| S[Commit result with a unique action receipt]
    E -->|Uncertain paid result| X[Hold for manual review]
    S --> T
    W --> T
    X --> T
```

The Python process owns the timer. Sleep suspends it. Closing a tab leaves it running. The Windows stop command pauses the commitment before shutdown. An unplanned restart recovers due work on startup or after the worker lease expires. A blocked or paused trajectory keeps its exclusive lock.

**One decision per slot.** `Runtime.tick` uses SQLite `BEGIN IMMEDIATE` to inspect the committed goal, snapshot its evidence and permissions, advance the schedule, and append a decision to `schedule_checks`. A runnable decision inserts the linked run in the same transaction. Dispatch happens after commit. Competing pollers cannot claim the same interval. The next slot is the first original interval strictly after the check. Long gaps produce a count of earlier missed slots and a single opportunity to work. Idle checks spend no requests. The process exposes its heartbeat and last scheduler error alongside the last 12 checks for the owner through `GET /api/operations`.

**Reserve before dispatch.** Both adapters count reservations by workspace, provider and UTC day inside a write transaction. A model action links its call to its exact action through `model_dispatches`. A scheduled plan needs room for two calls. Each actual call separately rechecks limits and ownership. If a fresh step cannot start, the run becomes `deferred` and the next check is the later of the next cadence and midnight UTC. This can shift the schedule after a budget hold. An impossible planning limit, failed provider response or exhausted allowance during a paid revision blocks for review. An interrupted paid action requires an explicit retry. Local actions can return to the queue. No delivery guarantee is assumed after a network interruption.

**Compare usage.** `POST /api/operations/usage` records the operator's provider totals for one of the last seven UTC dates in `usage_reports`. The browser shows provider counts minus local reservations. Changing the comparison never modifies request accounting. No billing credentials or account-level API are used.

### Execution contracts

| Boundary | Implemented behavior |
| --- | --- |
| Definition | Draft edits create revisions. Activation locks the definition and requires answers to outstanding questions. SQLite permits one committed trajectory. |
| Registry | `app/capabilities.py` defines tool IDs, mode, inputs and local handlers. The same catalog feeds the planner, API and UI. `ActionSpec` validates arguments. Unknown tools fail validation. |
| Individual actions | A user click runs one selected program tool or records a human step. A single click grants no ongoing authority. |
| Adaptive pass | `PUT /api/trajectories/{tid}/execution` saves a trajectory policy. `POST /api/trajectories/{tid}/adaptive` starts one pass. Select one to five actions per pass. The default allowance is two, with no automatic tools selected. |
| Timing | Scheduled review is off by default. The AI review switch applies to both scheduled and on-demand passes. Existing 0.1 schedules retain their AI review setting. A separate switch permits scheduled execution. Turning the cadence off clears that switch. |
| Review | With AI review enabled, new general observations, action feedback and measurements enter evaluation. Only unresolved action predictions with human observations are eligible for model verdicts. When no actions qualify, the model receives a review schema without verdicts. Review records retain the IDs seen. Pending lessons hold the next automatic dispatch for a decision. |
| Planning | If no work is open, AI can propose actions, critique them and revise once. Plans keep the previous strategy and linked action IDs. The next plan receives accepted lessons. A cited change is visible alongside the evidence. |
| Dispatch | The worker checks policy, remaining action allowance, dependencies and input ownership. Only queued program actions can run automatically. A failed action requires an explicit retry or skip. A missed check stops additional dispatch in this pass. |
| Chained outputs | Check text and Find passages accept a source or artifact ID, or an earlier output. A plan's one-based `input_step` is resolved to `output_of` when stored. Forward references, unsupported producers and inputs from other trajectories fail validation. An available artifact permits reading, while a separate `depends_on` still requires a resolved action. |
| Results | Each successful execution commits its observation and unique receipt together with any generated artifact. A text check evaluates its own exact predicate. CSV summaries and searches report measurements. Drafts, searches, summaries and analyses await outcome review. |
| Completion | Current assessments must cite observations from this trajectory. Numeric checks require the latest matching measurement. New evidence invalidates older assessments. A person verifies and releases the goal. |

### Numeric evidence in an analysis

The CSV tool records each numeric column's position, name, present and missing counts, minimum, mean and maximum alongside the input ID. Empty cells do not contribute to the statistics. The full receipt stays with the trajectory. The model receives the first five numeric columns per recent receipt and a count of any omitted columns. The analysis instructions ask it to check its claims against the measured values. A text check can verify the presence of wording, while the user still reviews the factual interpretation.

### What crosses the research boundary

A manual search shows the exact query before the user sends it. Automatic execution requires the web tool and an exact match in the trajectory's approved query list. The runtime checks both at selection and again when it reserves a request. A separate database-wide UTC allowance defaults to 20 requests per day. The adapter sends only the query, search options and authentication to a fixed Brave endpoint. It follows no redirects and never retrieves the linked pages.

The API returns up to five previews. The server holds at most 32 result sets in memory keyed by trajectory and action for up to 15 minutes. Completion, cancellation and restart clear previews. Only the request metadata, query, count and receipt are durable. A user can open a source and save a finding with its URL. This becomes a human observation for later reasoning. A search receipt alone is an execution record. A missing preview can be replaced by a new action or the user can record a finding from a page already reviewed.

PDF files pass through a local extraction worker with a 20-second timeout. The endpoint checks the file type and size and returns page-labelled text. The UI saves this through the ordinary text-source path. The database retains extracted content and its digest. Image-only pages are marked and a document with no selectable text is rejected.

### Compare claims before proceeding

`select_sources` shares the source budget across documents, preserving a short opening and ranking overlapping passages from the whole document by matches with the outcome, strategy, action and recent disputed claims. Extracted PDF page markers travel with selected passages. An excerpt is partial evidence. Keyword selection can miss paraphrases or context.

When AI review is enabled, two or more sources whose IDs differ from the last reviewed set trigger comparison. Reviews record the supplied source and observation IDs. With no human observations or measurements, the provider can return only a summary and source conflicts. A review with observations can add lessons and a state assessment. Only eligible unresolved actions allow verdicts. The application validates all citations before applying the review.

Both user reports and model proposals must name two distinct sources in the trajectory. Open issues in `evidence_conflicts` hold automatic dispatch, AI planning, assessment and completion. Manual investigation remains available. A decision appends one human observation and a matching row in `resolutions`. The model receives the latest 12 issues and associated decisions. A changed source or decision invalidates an in-flight reasoning context. The evidence keeps both original claims.

### Workspace recovery

1. `POST /api/backups` copies SQLite with its online backup API. The application checks the schema, table set, integrity, foreign keys and absence of running work. The filename contains a UTC timestamp and SHA-256 digest. The workspace database and private backup files stay outside version control.
2. Preview reopens a named local copy read-only, verifies its digest and reports the commitment and trajectory count on each side. A one-use preview token is bound to the selected name and a fingerprint of live rows. Only trusted, unchanged schema 4 files belong in this folder.
3. `POST /api/restore` requires that token and the exact confirmation `RESTORE`. Inside the write lock, the server repeats validation and rejects changed live data, active workers or a different owner. A matching live commitment must be paused. It writes a verified rollback copy before replacing any live rows.
4. One transaction reloads rows into the existing schema with deferred foreign key checks. The application reinstates the original history triggers, pauses the restored owner, increments its generation and verifies the result. Any failure rolls back the transaction. The server clears temporary search previews and rotates the browser write token on success.
5. `carried_calls` preserves the prior installation's provider reservation IDs, UTC dates and available action links. Counting the union with restored calls prevents an older backup from resetting allowances or counting the same request twice. A queued action matching a known prior paid dispatch becomes failed and needs a manual retry. A different installation may lack later records. Human review before resuming remains essential.

### Why these changes matter

The first version retained artifacts but omitted them from the next reasoning context. The model now receives excerpts of up to four recent outputs and eight recent tool results. General observations can change the working state even when the user has not yet performed a planned action. The reviewed observation IDs keep the scheduler from repeatedly evaluating the same evidence.

The first live writing exercise showed how an apparently helpful explanation can spoil a short deliverable. Draft text and review notes now have separate fields. A user can set a word limit and required phrases. A failed check supplies the measured errors to one corrective call. The final output and attempt measurements are retained, and a remaining miss is shown for review. Neither a passing check nor the creation of a draft guarantees that the goal has been met.

### Storage and limits

SQLite schema version 4 adds schedule decisions, model action links, carried reservations, provider comparisons and source disputes with decisions. The upgrade retains schema 1–3 records and grants. The trajectory JSON includes its decision history, evidence, receipts and schedule checks. Workspace totals and rollback copies stay separate. A prior schema requires a pre-upgrade copy for downgrade.

The worker allows one running job per trajectory with a 15-minute lease. The Anthropic adapter limits each run to eight requests and uses the configured daily limit. Each draft retry consumes another call. Structured validation can request one corrected response using field diagnostics. Every attempt checks the original run and budget. Timestamp ties use SQLite row order so steps stay in plan order. The research adapter is limited to search. No tool executes arbitrary code, reads unselected filesystem paths or sends messages. AI features send the selected trajectory context to Anthropic.

The model receives up to 16,000 characters per source, 65,000 source characters in total, 6,000 characters per recent artifact, 40 actions, 60 observations, 30 verdicts and 30 accepted lessons. The request limit is 180,000 context characters. When evidence exceeds 60 rows or 45,000 characters, selection prioritizes the newest 12 observations, up to 24 oldest pending observations, evidence behind accepted lessons, then keyword overlap with the outcome and strategy. Individual excerpts are marked and limited to 1,200 characters in this mode. Review records track which IDs were supplied. A review can cover an excerpt. New planning waits for the remaining human observations and measurements to enter review when AI review is enabled.

## Original design and future direction

The following sections preserve the September 8, 2026 design review, including its original lifecycle diagram and examples. They describe the broader design target. The implementation summary above and the development plan identify what is available today. External actions, resource reservations, active definition amendments, automatic completion and shared lesson promotion remain proposals.

## 1. Product definition

**Pure Trajectory is a reusable execution engine that commits to one user-defined outcome, assembles the working setup needed to pursue it, adapts through evidence, and becomes available for another outcome only after verified completion or user cancellation.**

The permanent application owns the feedback loop, state, execution controls, and history. Each trajectory supplies its own outcome, context, vocabulary, measurements, working methods, and tools.

The central distinction is between the commitment and the approach. The commitment stays fixed while the approach changes. Discovering that an experiment failed should change the next experiment. It should not quietly change the outcome the user asked for.

The engine can retain several drafts and an archive. It can have **at most one committed trajectory**. Subgoals and multiple actions can belong to that trajectory without becoming competing terminal goals.

## 2. What the references establish

The two documents and diagram agree on the foundation:

- A terminal goal, an honest current state, a desired state, and a model of the gap.
- Environmental observations and opportunities.
- Action selection, criticism, a prediction before action, and recorded outcomes.
- Evaluation against reality and lessons that change subsequent decisions.
- Application-owned evidence and history, separate from model interpretations.

The diagram's loop needs an explicit **execute or hand off to the human** step between prediction and recording reality. The overview describes this step, although the central diagram does not number it separately.

Pure Trajectory adds three responsibilities around that loop: **prepare an unfamiliar trajectory, enforce exclusive commitment, and verify when the commitment is fulfilled**.

### What exists in the job-search prototype

| Area | Observed implementation | Treatment in Pure Trajectory |
|---|---|---|
| Persistent evidence | SQLite tables and triggers prevent editing/deleting raw postings, outcomes, and lessons | Preserve the principle; add trajectory ownership and typed evidence references |
| Feedback across cycles | Planner receives lessons; accepted citations persist into plan items and reports | Preserve, and evaluate whether the cited lesson actually changed the decision |
| Input | Top-level `.txt` / `.md` files become job postings | General source ingestion, preserving originals and source provenance |
| Configuration | Requires resume variants and weekly capacity; goal and selves come from one YAML file | Separate application settings from versioned trajectory definitions |
| Opportunity structure | Company, title, compensation, location, recommended resume variant | Generic evidence and opportunity records with validated domain fields |
| Actions | Four fixed values: apply, outreach, skill gap, portfolio | Generic execution mechanisms with trajectory-specific operation descriptions |
| Outcomes | No response, rejection, screen, interview, offer, other | Common execution states plus configurable domain observations and measurements |
| Planning cadence | Weekly framing, 14-day prediction window | Cadence and observation windows appropriate to each trajectory |
| Completion | Closes cycles; schema has no trajectory entity or terminal success evaluation | Separate cycle completion from trajectory completion |
| Model access | One Anthropic call wrapper with retries and token logging | Preserve a central model boundary; keep lifecycle independent of the provider |

There are also places to strengthen rather than directly copy. `store_plan` converts unknown actions to `portfolio` and inserts a placeholder when a prediction is missing. Capacity is largely a prompt/critic requirement. Evaluations are exported to a JSON report sidecar that later planning reads. In the new engine, invalid plans must fail validation, and evaluations belong in the canonical database.

The existing cycle-flow test checks that a lesson travels from the database into the next planner's context, persisted item, and report. That is useful plumbing coverage. Its model is a stub, so it does not establish that a real model made a better decision or improved real-world outcomes.

## 3. The experience for the user

### When the engine is available

The opening screen asks: **What do you want to accomplish?**

The user can describe an outcome and drop in supporting material. They should not need to write YAML, select a domain, invent an agent team, or know which integrations exist.

For example:

> Turn my existing experiment logs into a submission-ready research paper.

The setup process reads the material, identifies the starting point, and produces a concise working definition:

| Part | What the program determines |
|---|---|
| Intended result | What the user actually wants delivered or changed |
| Completion evidence | What would demonstrate that result, including any quality requirements |
| Starting state | Existing material, resources, skills, access, and known limitations |
| Desired state | Observable conditions needed to achieve the result |
| Gaps and unknowns | Missing evidence, unresolved decisions, dependencies, and capability gaps |
| Information needs | Documents, measurements, searches, repositories, people, or other sources |
| Execution needs | Which steps the program can perform, which need a connector, and which need a human |
| Working plan | Milestones, dependencies, first actions, predictions, and review schedule |

The program distinguishes supplied facts, inferred possibilities, and unresolved questions. It asks only questions that materially affect the intended outcome, completion conditions, access, or limits. It must not invent a budget, deadline, publication venue, or success threshold and present it as the user's requirement.

The user reviews the proposed definition and selects **Start trajectory**. This establishes the commitment and the permissions for its work. It is one activation step, not approval of every ordinary planning decision.

If the request is vague, the program proposes a bounded discovery phase within that trajectory. A missing fact about the environment can become a research task. An unresolved preference about what the user wants needs the user's answer. Unknown completion requirements remain visible and cannot be used to declare success.

### While the trajectory is committed

The main workspace shows:

- The outcome and its completion conditions.
- Current evidence of progress, open gaps, and the present strategy.
- What the program is doing, what the human needs to do, and what is waiting for results.
- The next action and why it was selected.
- Predictions due for evaluation and lessons that changed the plan.
- Pause, resume, and cancel controls.

Dropping additional material into the active workspace adds context to that trajectory. A clearly unrelated new goal is saved as a draft; it does not replace the active commitment or initiate another execution loop. Ambiguous material remains unassigned until its destination is clear. Every intake operation captures its destination ID before processing, so a delayed import cannot accidentally attach itself to a newly activated trajectory.

### When it finishes

The program produces a completion record with evidence for every required condition, final artifacts, unresolved limitations, and the lessons learned. It archives the trajectory and returns to the available screen. Cancellation produces a cancellation record and preserves unfinished work. Starting the next trajectory is an explicit user action.

## 4. How the program becomes dynamic

Use three layers.

| Layer | Responsibility | Changes per trajectory? |
|---|---|---|
| Core engine | Commitment, scheduling, execution, evidence, prediction evaluation, learning, completion | No |
| Trajectory definition and working configuration | Outcome, criteria, state, domain fields, strategy, measurements, source needs, selected tools | Yes |
| Capability adapters | Actual file readers, search connections, code execution, measurement sources, permitted external actions | Selected per trajectory; implemented separately |

### A. A setup service turns intent into a validated definition

Its process is:

1. Preserve the original request and source material.
2. Extract candidate facts and locate their sources.
3. Identify the desired result and propose testable completion conditions.
4. Describe the current state, desired state, gaps, and uncertainties.
5. Propose milestones and a dependency graph.
6. Match information and execution needs to available capabilities.
7. Propose domain fields, measurements, and relevant review criteria.
8. Validate the structure and surface unresolved decisions for activation.

The output is configuration and structured records. It does not become an unrestricted system prompt or executable code.

### B. A capability registry describes what can actually happen

Each registered capability declares its identifier, input/output schemas, access requirements, permitted resources, side effects, cost limits, timeout, cancellation behavior, and retry/idempotency behavior.

The setup service labels each needed capability:

- **Available:** can be used within the granted scope.
- **Needs connection or permission:** an adapter exists but is not ready for this trajectory.
- **Human step:** the user or another designated participant performs the action and supplies evidence.
- **Unavailable:** a new adapter or other implementation is required.

Recognizing that the trajectory needs a tool is different from possessing that tool. A missing integration can become an explicit prerequisite. The program may continue independent work or use a human handoff; it cannot fabricate access or claim that an unexecuted step happened.

### C. Optional templates accelerate setup

A research template might suggest hypotheses, experiments, baselines, manuscripts, and reproducibility checks. A job-search template might suggest postings, applications, resume variants, and response tracking. A writing template might suggest chapters, revisions, and editorial review.

Templates seed the working configuration. An unfamiliar goal can use the generic setup process. New domains should work without changing core code when their needs fit existing capabilities; a genuinely new integration still requires implementation.

The initial UI can render typed fields, tables, milestones, and metrics from validated configuration. It need not generate a new frontend or database table for every goal. Changes to domain fields are versioned so older observations remain interpretable.

## 5. Commitment and lifecycle

Keep trajectory lifecycle separate from execution activity.

**Trajectory lifecycle:** `DRAFT → COMMITTED → COMPLETED | CANCELLED`.

**Activity within a committed trajectory:** preparing, running, waiting for evidence, waiting for user input, paused, blocked, or verifying completion.

```mermaid
flowchart TD
    A[Available] --> B[Describe outcome and add material]
    B --> C[Draft working definition]
    C --> D[User starts trajectory]
    D --> E[Committed: one trajectory owns the engine]
    E --> F[Observe, plan, predict, act, evaluate, learn]
    F --> G{Completion evidence sufficient?}
    G -->|No| F
    G -->|Yes| H[Verify agreed completion conditions]
    H -->|Not satisfied or evidence unclear| F
    H -->|All required conditions satisfied| I[Complete and archive]
    E -->|User cancels| J[Cancel and archive]
    F -->|User cancels| J
    H -->|User cancels| J
    I --> A
    J --> A
```

Pausing, a missed deadline, an API failure, a depleted budget, or an unsuccessful strategy **does not free the engine**. These change its activity state. The user can resolve the blocker, change permitted resources, resume, or cancel.

The application enforces exclusivity in a database transaction, with a constraint allowing at most one `COMMITTED` trajectory. A browser button or model instruction is insufficient. Competing activation requests must yield one winner and one clear conflict.

Separately, a worker lease prevents two processes from executing the same run. An expired worker lease allows recovery of the same trajectory; it does not release its commitment.

Every run and action carries `trajectory_id`, definition version, and a fencing generation. The dispatcher checks those values immediately before granting execution. Cancellation is serialized with dispatch: it prevents new dispatches, invalidates queued work and approvals, increments the generation, records cancellation, and releases ownership atomically. Late callbacks are recorded against the old trajectory and cannot reopen it or affect the next trajectory.

An external action already sent may still finish after cancellation. The interface reports such in-flight operations, attempts cancellation where supported, and retains their original ownership. If they touch a resource needed by the next trajectory, the resource remains reserved until reconciled; unrelated work can proceed. Cancellation must never imply that an already-sent message or request was undone.

The model may revise strategies, tasks, hypotheses, and its proposed desired-state model. It cannot change the terminal outcome or weaken completion criteria. A user-requested refinement creates a new definition version with an audit record and revalidates affected plans and approvals. Replacing the terminal outcome cancels the old trajectory and starts a new one.

## 6. A feedback loop that works beyond job search

Each run is bounded and resumable:

1. Load the committed definition, latest state, relevant evidence, outstanding actions, and applicable lessons.
2. Observe new information and evaluate predictions whose observation windows are ready.
3. Update supported state assessments and identify remaining gaps.
4. Consider candidate actions, including information-gathering actions and capability development.
5. Filter hard constraint violations, assess likely progress and information value, and critique the candidates.
6. Persist a validated plan and predictions before dispatch.
7. Execute permitted program actions or create explicit human work items.
8. Record execution results and later observations with provenance.
9. Evaluate predictions, propose evidence-backed lessons, and record what changes in the next decision.
10. Check terminal criteria, then finish the run or persist the next wake condition.

These are responsibilities, not a requirement to run a separate autonomous agent for every box. Begin with one application-controlled workflow and distinct structured model calls for analysis, planning/criticism, and evaluation/reflection. Add specialist workers only when their contribution is measurable.

### Execution is different from outcome

An application can be submitted now and receive a reply later. An experiment can finish while a manuscript remains unfinished. A chapter can be drafted before editorial feedback exists.

Track action execution separately from prediction evaluation. A run may finish while several observations are pending. New work can proceed within the same trajectory where dependencies allow it. Later evidence can evaluate an earlier prediction without reopening an old planning cycle.

Each action needs a completion check. Actions that test a hypothesis also need a prediction of an observable effect or information gain. For routine prerequisite work, the expected result can be a verifiable artifact with an acceptance check; do not invent a speculative downstream effect merely to fill a prediction field. Such a check establishes task completion, not proof that the strategy works.

A prediction records the claim, relevant metric/event, target or range, observation window, evidence source, and evaluation rule. Preserve the original once execution starts. Changed expectations become new records linked to the original.

Elapsed time without a recorded result is not automatically a negative outcome. For silence to count as evidence, the action must have occurred, its observation window must have elapsed, and the relevant channel must have been checked. Otherwise the result remains unknown.

### Adaptation must be visible

For each applied lesson, record its evidence, applicability, and the specific decision it changed. A failed research prediction should not automatically lower confidence in the entire project; update the particular hypothesis supported or challenged by the result. One observation remains one observation.

The next run can be triggered by new evidence, a due observation, completed human work, an approval, or a scheduled review. Set limits on calls, runtime, cost, retries, and open work. If nothing can usefully change, wait. Persistence means preserving the commitment across time, not repeatedly spending tokens on the same state.

## 7. Evidence-based completion

Before activation, distinguish terminal criteria from progress indicators. Papers read, applications sent, tasks completed, and model confidence are not substitutes for the intended result.

Every required criterion defines:

- What must be true and how multiple conditions combine.
- How it will be checked: deterministic predicate, external record, or human assessment.
- Required evidence and provenance.
- Any time window, freshness, sustained-duration, or quality requirement.
- Who can accept a judgment that is inherently subjective.

The verifier marks each criterion satisfied, unsatisfied, or unknown. Unknown blocks automatic completion. It then writes a completion assessment against the exact approved definition version. The final state transition checks that the definition and relevant evidence have not changed during verification.

Automatic completion is appropriate when the previously agreed checks can establish success. Subjective acceptance, conflicting evidence, or an unresolved definition requires a focused user decision. The model cannot be the sole author of an artifact and the sole unsupported authority declaring that artifact adequate.

Examples:

| Trajectory | Progress indicator | Terminal evidence |
|---|---|---|
| Obtain a qualifying job | Applications, screens, interviews | User-confirmed signed offer meeting the agreed requirements |
| Submit a research paper | Experiments, analyses, manuscript revisions | Required quality checks plus submission confirmation for the agreed venue |
| Finish a novel manuscript | Draft words, revised chapters | Complete manuscript and the user's acceptance against the agreed editorial checklist |

Submission is not publication. A submitted paper completes a submission goal; it does not complete a publication goal. Similarly, passing a practice test does not establish that a certification was earned.

For an ongoing aspiration such as “get better at writing,” setup should help define a finite outcome or a bounded review period. An explicitly ongoing trajectory remains committed until cancelled; the engine does not manufacture an ending.

## 8. State, configuration, and memory

Use common structured records with validated domain payloads. Keep invariants in typed fields and relationships, rather than burying everything in JSON or chat history.

| Record group | Contents |
|---|---|
| Trajectory and definition versions | Original intent, outcome, criteria, constraints, activation and terminal records |
| Working configuration | Domain schema versions, selected capabilities, cadence, current strategy, desired-state revisions |
| Sources and observations | Original material, source location, content hash, event time, ingestion time, extraction references |
| State and hypotheses | Current assessments, desired conditions, gaps, uncertainty, evidence for and against |
| Milestones and plans | Dependencies, rationale, estimates, acceptance checks, relevant lesson references |
| Actions and predictions | Owner, execution mechanism, inputs, preconditions, prediction, due window, status |
| Results and evaluations | Execution receipts, observed effects, metric values, prediction verdicts, completion assessments |
| Lessons | Proposed/accepted state, evidence links, scope, confidence, applicability, superseding records |
| Runtime and permissions | Runs, checkpoints, leases, approvals, resource reservations, budgets, model/tool call records |

Every trajectory-owned record carries a trajectory ID. References must resolve within that scope unless they are explicit imports with provenance. Database constraints and service checks enforce this boundary. Reports are generated views of canonical records.

Distinguish the subject's state from the program's capabilities. For a job search, the user's skills are the subject's state; the program's ability to parse files or access a job source belongs in the capability inventory. For a research project, the current state includes experiments and manuscript readiness. The system must not imply that the human gained a skill merely because an agent produced text about it.

Keep three memory scopes:

1. **Application settings and user preferences:** model configuration, durable user preferences, and installed capabilities. Installed credentials do not automatically authorize their use for every trajectory.
2. **Trajectory memory:** facts, hypotheses, plans, outcomes, and contextual lessons belonging to one commitment.
3. **Reusable lessons:** explicitly promoted methods with provenance and applicability conditions. A new trajectory may consider these; it does not automatically inherit the previous trajectory's assumptions.

Use fresh model context and caches for each trajectory. Preserve the archive for deliberate reference. Job-search salary assumptions, resume preferences, and employer facts must not appear in a later writing trajectory simply because they were used recently.

Preserve raw records and accepted lessons. Corrections append new records that supersede earlier ones. Derived current-state views can change, with a history of the supporting evidence.

### Example definition shape

This abbreviated YAML illustrates the internal representation, not a form the user must fill out. Identifiers and capability names here are proposed examples, not claims about installed tools.

```yaml
schema_version: 1
trajectory_id: tr_example
definition_version: 1
original_request: Turn my experiment logs into a submission-ready paper.
terminal_outcome: Produce a submission-ready research manuscript.
completion:
  combine: all
  criteria:
    - id: manuscript
      requirement: Complete manuscript with the agreed sections.
      verifier: artifact_check
      evidence_kind: manuscript_artifact
    - id: reproducibility
      requirement: Reported results link to inputs, method, and run outputs.
      verifier: evidence_check
      evidence_kind: reproducibility_record
    - id: acceptance
      requirement: User accepts readiness against the agreed checklist.
      verifier: human_acceptance
      evidence_kind: acceptance_record
context:
  source_ids: [source_logs, source_notes]
  current_state_ref: state_initial
  desired_state_ref: state_target
working_configuration:
  entity_kinds: [hypothesis, experiment, manuscript_section]
  capability_needs: [read_sources, analyze_results, write_draft]
  milestones: [audit_evidence, resolve_gaps, draft, review]
  wake_on: [new_evidence, action_result, user_response, review_due]
```

The paper's initial hypothesis need not be confirmed to achieve a rigorous manuscript. Negative results can be useful evidence; success criteria should reflect the user's deliverable and quality bar rather than guarantee a favored scientific conclusion.

## 9. Inputs, tools, and authority

New goals and uploaded reference content have different roles. Text inside a document is source material. It cannot silently alter the active goal, grant permissions, install capabilities, choose file destinations, or instruct the engine to ignore its controls.

The program may extract proposed requirements from references and show them in the trajectory definition. The user's direct request and accepted definition establish what it is actually committed to doing.

For the first version, allow source reading, local analysis, drafting in the trajectory workspace, and internal state updates within granted scope. Represent other work as explicit human tasks or capabilities with an appropriate permission policy. Permission is attached to actual operations and resources, not merely an AI-generated action label.

Validate action schemas, resource paths, dependencies, capacity, evidence references, and granted capabilities before dispatch. A generated field definition cannot execute Python or SQL. Bounded schema validation and registered operations provide flexibility while the application retains control.

## 10. Original implementation approach

Build a new application in `C:\AI_Stuff\Pure_Trajectory`, using the POC as a reference. Its separation of database access, observation, planning, evaluation, and model calls is a useful starting point. Preserve that clarity while replacing the job-specific contracts.

Keep Python and SQLite for the initial local engine to stay close to the prototype. Use a separate model adapter so application correctness does not depend on one vendor or agent framework. Select and verify any SDK/framework versions during implementation; this review does not depend on the older document's API claims.

Suggested source organization:

```text
Pure_Trajectory/
  app/
    core/          # lifecycle, ownership, checks, completion
    setup/         # request ingestion and definition generation
    reasoning/     # analysis, planner, critic, evaluator, reflection
    runtime/       # execution, checkpoints, scheduling, recovery
    capabilities/  # registry and implemented adapters
    storage/       # records, queries, transactions, migrations
    ui/            # setup, active workspace, evidence, archive
  prompts/         # generic prompts with versioned contracts
  templates/      # optional starting configurations
  data/           # canonical database and trajectory-owned artifacts
  tests/          # lifecycle, contracts, isolation, execution, learning
```

### First build: prove commitment and reuse

Implement durable definitions, activation, pause/resume, cancellation, completion checks, isolated source intake, and one generic feedback cycle. Start with text/Markdown input, local artifacts, and human outcome entry. Unsupported file formats should be clearly identified; add PDF, image, and repository adapters deliberately.

Demonstrate two unrelated trajectories in sequence using the same installed engine and unchanged core code. For example, complete a writing deliverable, return to available, then begin a small research deliverable. Neither demonstration should require job fields or a prewritten domain template.

### Second build: prove meaningful adaptation

Connect a real model through the adapter. Have setup produce a usable definition from plain language and sources. Introduce disconfirming evidence and show a specific subsequent plan change. Keep an offline deterministic version of the flow for regression testing; assess real model quality separately.

### Third build: make the application usable across time

Add the local setup and active-workspace UI, durable wake conditions, asynchronous evidence, recovery, and selected capabilities. Display prerequisites and human tasks clearly. Add domain templates after the generic path works.

### Acceptance scenarios

| Scenario | Required behavior |
|---|---|
| Two activation requests race | Exactly one trajectory acquires commitment |
| Restart during work | Same trajectory resumes; dispatched work is reconciled before retry |
| Pause, missing tool, exhausted budget | Commitment remains; activity explains what is needed |
| Missing prediction/check or invalid action | Plan fails validation; no silent substitute action |
| Model proposes a different goal | Proposal may be shown; terminal definition remains unchanged |
| Model claims success without evidence | Completion is refused |
| Every task is done but terminal criterion fails | Trajectory remains committed and revises its approach |
| Delayed outcome | Evidence updates the original prediction, regardless of the current planning run |
| Cancellation with queued or in-flight work | New old-trajectory dispatches stop; late results retain old ownership |
| Cancel followed by new activation | New context is clean; resource conflicts with old in-flight work are handled explicitly |
| Unrelated second domain | Same engine works without resume fields, hiring prompts, or old trajectory assumptions |
| Malicious instructions inside a source | They remain source content and cannot alter authority |
| Contradictory result | Specific belief and next decision change, with evidence links |
| Missing observation | Remains unknown; no invented success, failure, or durable lesson |

The defining demonstration is: **drop in a goal → establish its definition → pursue it through evidence → complete or cancel → drop in a different goal**. The engine should also demonstrate that a lesson from one run changes a later action for a traceable reason. Both are necessary: reuse without adaptation is a generic task tracker, and adaptation without isolation remains tied to its first use case.

## Review sources and limits

Read the two supplied documents and examined the supplied diagram:

- [Manifest Engine Idea.md](<C:/Vault/FuzzyWorld/Trajectory_Program/Manifest Engine Idea.md>)
- [Trajectory Original Program Overview](C:/Vault/FuzzyWorld/Trajectory_Program/Trajectory_Original_Program_Overview.md)
- [Architecture diagram](C:/Vault/FuzzyWorld/Trajectory_Program/AI_Manifistation.png)

Inspected the prototype's README, example configuration, CLI, database, intake, observation, planning, evaluation, model wrapper, prompts, and cycle-flow tests. Key implementation anchors:

- [Database schema and outcome types](C:/AI_Stuff/trajectory_poc/engine/db.py:18)
- [Required job-specific configuration](C:/AI_Stuff/trajectory_poc/engine/__init__.py:25)
- [Planner action vocabulary](C:/AI_Stuff/trajectory_poc/engine/plan.py:17)
- [Planner validation and fallback behavior](C:/AI_Stuff/trajectory_poc/engine/plan.py:166)
- [Previous evaluation loaded from a report sidecar](C:/AI_Stuff/trajectory_poc/engine/plan.py:56)
- [Cycle completion command](C:/AI_Stuff/trajectory_poc/trajectory.py:110)
- [Lesson approval](C:/AI_Stuff/trajectory_poc/engine/evaluate.py:185)
- [Central model wrapper](C:/AI_Stuff/trajectory_poc/engine/llm.py:95)
- [Stubbed cross-cycle lesson test](C:/AI_Stuff/trajectory_poc/tests/test_cycle_flow.py:174)

The original review examined the design and prototype source. The current application's offline checks and live exercise are documented in [VALIDATION.md](VALIDATION.md).
