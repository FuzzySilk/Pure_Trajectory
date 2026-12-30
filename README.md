# Pure Trajectory

A dynamic AI planning and execution engine that pursues one goal at a time, compares predictions with real outcomes, and adapts through evidence. It stays committed until completion or cancellation, then becomes available for the next goal.

**Version 0.4.0 · Sustained Unattended Operation** runs locally with Python, SQLite and a browser. [Architecture and flow](Pure_Trajectory_Architecture.md) · [Development plan](ROADMAP.md) · [Validation](VALIDATION.md)

You can run a single tool, start a bounded pass or opt into scheduled execution for one trajectory. Select the tools it may use and how many steps it can take. Human tasks, lesson decisions and final acceptance stay with you.

**Upgrading from 0.1–0.3** — Stop the old server and copy the data directory to a safe location. Install the requirements in the existing environment. The first launch adds schema 4 tables and keeps your commitments, records and existing grants. Review permissions and the cadence before resuming. With AI review enabled, an existing set of two or more documents can trigger a one-time comparison because earlier reviews did not record source IDs. Use the pre-upgrade copy to return to an older version.

## Start

Install Python 3.10 or newer and Git. The current build has been tested with Python 3.10 on Windows. Clone the repository and install its dependencies in an isolated environment:

```powershell
git clone https://github.com/FuzzySilk/Pure_Trajectory.git
cd Pure_Trajectory
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

On Windows, double-click **Start Pure Trajectory.cmd**. It uses `.venv` when present, starts the server in the background, and opens [Pure Trajectory](http://127.0.0.1:8741). Running it again opens the existing instance. To run in a terminal instead:

```powershell
.\.venv\Scripts\python.exe run.py
```

On macOS or Linux, create the same virtual environment, then use `.venv/bin/python -m pip install -r requirements.txt` and `.venv/bin/python run.py`. Open the local URL in your browser. These platforms have not been included in the build's validation.

Add `--port 8742` to the terminal command if another application uses port 8741. The Windows double-click start/stop launchers use the default port, 8741.

Double-click **Stop Pure Trajectory.cmd** to stop the default server. It verifies the server identity, pauses any committed trajectory, and requests a graceful shutdown. Restarting preserves that commitment; select **Resume work** when ready. Closing a browser tab alone does not stop the server.

The server listens on `127.0.0.1`, not on the network. No cloud hosting is needed.

## Connect AI

Open **Settings & connection** and enter an Anthropic API key. The default model is `claude-sonnet-4-6`; the model name is editable. Save the connection, then run **Prepare with AI** on a draft. A configured key is not reported as a verified account connection: the first real request checks model/account access.

Alternatively, copy `.env.example` to `.env` and fill in the key. Environment variables take precedence on startup. The application does not read or copy credentials from `trajectory_poc`.

The key stays in this project's `.env`, which is ignored by Git. It is never included in the browser's settings response or a trajectory export. When you choose AI work, that trajectory's context is sent to Anthropic. API usage is billed to your account. The default limit is 50 model requests per UTC day; change it in Settings. Failed provider requests count toward the limit. An invalid structured response can trigger one additional model request for correction within the same budget. Token usage is recorded in the timeline.

Without a key, you can use the complete manual workflow: define a goal, commit, add actions and predictions, record evidence, propose and accept lessons, assess completion, and cancel or finish. The application does not substitute simulated AI answers when a key is missing.

## Research and evidence

**Search the web** is optional. Set `BRAVE_SEARCH_API_KEY` in the project's local `.env` and restart. Settings shows whether a key is configured. Use `TRAJECTORY_DAILY_SEARCH_LIMIT` to adjust the default of 20 requests per UTC day across this database. A request consumes the allowance when reserved, including a failed or interrupted attempt. See the [Brave Web Search documentation](https://api-dashboard.search.brave.com/documentation/services/web-search) and [service terms](https://api-dashboard.search.brave.com/documentation/resources/terms-of-service).

1. Choose **Add action → Search the web**, or review a proposed search in the plan. Enter a public query of up to 240 characters and 75 words. Leave out private details.
2. Select **Review search** and verify the exact text before sending. Brave receives the query and search options. The application keeps the key on the server.
3. Select **View results**, open a source in your browser and verify it. Use **Record a finding** to save your own observation with its URL. **Record result** lets you judge the prediction. A result count alone does not establish a claim.
4. For automatic passes, choose **Search the web** under **Choose tools** and enter up to ten exact queries, one per line. Each approval applies to matching actions for this trajectory. New or changed queries wait for review. Scheduling still requires a cadence and the scheduled execution switch.

Up to five links appear per query. The server keeps previews in memory for up to 15 minutes and clears them on restart or closure. Exports contain your queries, request history, result counts and saved findings. Raw previews stay out of the database and AI context. Your saved notes and queries can be included in future AI requests.

**Import a PDF** by dropping it into a new goal or using **Evidence & lessons → Add material**. Local extraction accepts unlocked PDFs with selectable text, up to 4 MB, 100 pages and 250,000 extracted characters. Page labels and markers for blank pages are retained in a text source. The binary stays out of the database. Apply OCR separately to scanned documents. Review the extracted text before relying on complex layouts or tables. With AI configured, creating a goal automatically sends bounded excerpts for preparation.

**Review longer histories.** Evidence & lessons shows how many observations have been included in AI reviews. The model can receive excerpts. Pending observations are processed in batches before replanning. Full records stay in the local database.

**Resolve conflicting sources** under **Evidence & lessons → Source conflicts**. You can flag two sources yourself. With AI review enabled, a new set of two or more documents can trigger a comparison before automatic work. The model sees the opening and selected relevant passages, including page labels where available. Excerpts may miss important text. Check the originals, then choose **Record decision** and explain which claim to use and why. The decision becomes evidence. Open conflicts hold automatic work, new AI plans, assessments and completion. You can still investigate with individual tools.

## Use a trajectory

1. Describe the outcome on the opening screen. Add supporting `.txt`, `.md`, `.markdown`, `.csv`, `.json`, or `.pdf` files by selecting or dropping them into the input area.
2. With AI configured, the program proposes a definition from the request and sources. Review its outcome, current/desired state, criteria, questions, gaps, constraints, milestones, capability needs, and optional capacity. You can also edit the definition manually.
3. Answer any questions about your requirements, then select **Start trajectory**. Only one trajectory can own the engine. You can save other goals as drafts.
4. Select **Plan next cycle**, or **Add action** to enter a known step. AI planning includes a separate critic pass; material concerns trigger a revision and another review. Invalid plans are rejected.
5. For human steps, select **I did this** only after performing the action. Select **Run tool** or **Create artifact** for Markdown outputs, or **Review search** for a web query. You verify the terminal goal separately.
6. Select **Record result** when evidence arrives. Compare the result to the original prediction, or leave it unresolved. General observations can also be recorded without an action. Optional numeric measurements support metric criteria.
7. Use **Evaluate** for AI evaluation and lesson proposals. You accept or reject lessons. The next plan receives accepted lessons from this trajectory and records which decision each applied lesson changed. Evidence may also produce an explicitly labeled AI assessment of current state and remaining gaps; the original definition stays intact.
8. Work through or skip open actions before asking for the next plan. Runs may finish while results are pending. Unobserved outcomes remain unknown.
9. Review the evidence for each completion condition. Human acceptance requires your rationale and cited observations. Metric checks compare the latest recorded measurement against the agreed target. New evidence makes an earlier assessment require review again.
10. Select **Verify completion & release** when all conditions are supported. The server checks them transactionally, archives the trajectory, and releases the engine. **Cancel trajectory** also releases it and preserves the record, with a cancellation reason.

**Pause, failure, budget exhaustion, and waiting preserve the commitment.** A model cannot change the terminal outcome or declare unsupported success. The active definition is fixed. To pursue a different outcome, cancel and start a new trajectory.

## Adaptive execution

**Try it offline.** Add a text file when you create your goal. Start the trajectory, then choose **Add action → Check text**. Select the file, set a word limit or required phrases, and save the action. Under **Adaptive execution → Choose tools**, select **Check text**, leave AI review off and save. Select **Run a pass**. The previous action now shows the count, any missing phrases and the result. Open the report to inspect it.

| Tool | Inputs and output |
| --- | --- |
| Check text | One source or artifact. Counts whitespace-separated words and checks required phrases as case-insensitive substrings. Evaluates whether every selected rule passed. |
| Find passages | One source or artifact and a literal query. Counts matching lines and shows up to 25 excerpts with line numbers. |
| Summarize CSV | A comma-separated CSV with a header and up to 100 columns. Counts rows and blank cells. The report and execution receipt include the minimum, mean and maximum for numeric columns using the available values. |
| Draft or revise | AI uses source and artifact excerpts. Optional draft checks apply to every draft for this trajectory. A failed check triggers one corrective attempt within the model budget. Review notes stay separate from the download. |
| Analyze sources | AI compares the supplied material and creates a Markdown analysis with source references. |
| Search the web | One approved public query to Brave. Review temporary links and save findings with source URLs. |
| Human action | You perform the work and record the outcome. The engine cannot dispatch it automatically. |

**Choose tools** applies only to that trajectory. Clear the selections to disable automatic dispatch. You can always start a single action yourself. Local tools operate on stored inputs, without a model or access to arbitrary file paths. Selecting an AI tool permits that tool to use Anthropic even if AI review is off.

**Run a pass** executes up to the selected number of queued program actions (one to five). Enable AI review to evaluate new observations and propose a plan when there is no open work. If a lesson needs a decision, open **Evidence & lessons** and accept or reject it. An unmet text rule stops the remaining steps in the pass. Check the next suggested action, model calls and history under **Timeline**.

**Connect steps.** Check text and Find passages can use a planned output. For example, queue a draft, then select it as the planned input to a text check. Approve both tools for a two-action pass. The check reads the actual draft as soon as it exists. The draft still needs outcome review.

**Review the result.** Creating a document only establishes that an output exists. You can record feedback, use an output as input for another local check or add general evidence. Subsequent planning receives approved lessons and recent draft excerpts. The current approach can show its previous strategy and which evidence changed a decision.

## Scheduled review

Choose a cadence under **Review cadence**. The default is manual. Select **Use AI for reviews and planning** to allow new evidence to trigger AI reviews and a new plan when the queue is empty. This setting is shared with on-demand passes. New trajectories start with AI reviews off. Existing 0.1 schedules retain AI reviews until you change the setting. To run permitted actions on a schedule, also enable **Run these tools on each scheduled review** in **Manage tools**. For offline scheduled execution select only local tools and leave AI review off. Switching the cadence back to manual turns scheduled dispatch off. Pausing keeps the commitment and stops new work.

The application must remain running for scheduled reviews. The schedule persists across restarts. Runs have a 15-minute recovery lease, a maximum of eight model calls, a 90-second model timeout and a separate 20-second search timeout. If a process is lost, expired runs become interrupted and the same commitment can resume. Pausing or cancelling fences off late results immediately. A reserved search or draft may already have reached its provider. Review any failed action before retrying it.

### Leave a trajectory running

1. Start with a short queue and one action per pass. Check the exact tool grants and any approved search strings. Set a cadence, enable scheduled execution and make a backup while the worker is idle.
2. Open **Operations & backups** to check the scheduler heartbeat, next due time, recent decisions, skipped intervals and daily allowances. The server polls every 15 seconds. Sleep or downtime produces at most one catch-up pass at the next eligible check. The schedule then continues on its original interval. The computer must be awake and the server running. This version installs no startup service.
3. If a fresh scheduled step lacks daily allowance, the engine waits until the next UTC day or a later scheduled review. Planning needs room for both a proposal and a critique. An unusable planning limit, a partially paid revision or a provider error needs your attention. A deferred check does not guarantee successful delivery.
4. Use **Compare provider totals** to enter request counts from each provider for the same UTC day. The last seven days show local reservations, reported requests and the difference. These are workspace counts. Other apps, validation runs, failed requests and delayed provider reporting can cause differences. This comparison makes no account API calls and never changes the limits.

## What this version can do

- Generate a trajectory definition for an unfamiliar domain using the same setup process.
- Preserve one exclusive commitment in SQLite, including competing activation requests.
- Preserve original sources, observations, evaluations, lessons, and timeline events.
- Prepare and critique plans with checkable predictions and capacity validation.
- Perform local drafting and source analysis through AI, and track human steps.
- Record asynchronous outcomes and grounded, reviewable lessons.
- Show current state assessments based on recorded evidence.
- Verify evidence-backed completion, including numeric targets, and preserve cancellation history.
- Keep the next trajectory's context separate from earlier work.
- Export the complete trajectory as JSON and generated artifacts as Markdown.

## Current limits

Image interpretation, OCR, automatic reading of linked pages, repository execution, email and external submissions require a human step or an additional adapter. No capability is acquired merely because a model proposes it.

Domain-specific entity schemas, shared lesson promotion, active definition amendments and external actions are future extensions. The present workflow uses general sources, milestones, actions, observations, metrics, and lessons. It does not need job-search fields or templates.

Model context includes marked source excerpts, recent work, selected older evidence and up to 30 accepted lessons. Requests exceeding 180,000 context characters are refused. Original records remain intact. This is not yet a retrieval system for arbitrarily large knowledge bases.

A successful text check establishes only the specified length and phrase requirements. Review the factual claims before accepting a report. The [validation record](VALIDATION.md) covers live writing and sensor analysis exercises, including a report that passed a wording check while overstating what the missing data prevented.

## Data and recovery

All durable records and artifact content live in `data/trajectory.db`. The background launcher logs to `data/server.log`. The application creates its data directory on first use; a fresh clone contains no trajectories or account credentials.

The repository includes source code, tests, documentation, and an empty `.env.example`. Git ignores `.env` and its variants, local data, exports, artifacts, backups, database files (including SQLite journal files), logs, virtual environments, and generated caches. Keep personal source material and exports under `data/` or the ignored `exports/` directory. If you set `TRAJECTORY_DATA_DIR` to a different directory inside the repository, add that directory to `.gitignore` before committing.

### Back up and restore

- Open **Operations & backups → Backups & restore → Create verified backup** when no run is in progress. It saves all trajectories, text, evidence, permissions, outputs and request records in a single SQLite file under `data/backups/` by default. Files are unencrypted. Copy them to secure separate storage and preserve `.env` separately. A JSON export is for reading.
- To recover, place a trusted schema 4 backup in that folder with its original filename. Select **Preview** and check the trajectory count and current commitment on both sides. A checksum detects accidental changes. It cannot establish who created a file.
- Pause the matching commitment first. If a different commitment owns the engine, finish or cancel it before restoring. Type `RESTORE` to replace the **whole workspace**. The app saves a **Before restore** copy, verifies the result and starts restored work paused. Check permissions, evidence and queued steps before resuming. A restored queued action with a known later model or search reservation is marked failed for manual review. Check for work performed elsewhere since the backup and skip any duplicate steps before resuming.
- To undo, preview the **Before restore** copy and follow the same steps. Local request counts survive a restore on the same installation. A new installation only knows what was captured in the backup. Check provider totals separately before relying on its remaining allowance.

## Checks

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
node --check app/ui/app.js
node --check app/ui/execution.js
node --check app/ui/research.js
node --check app/ui/operations.js
```

Node.js is only needed for the optional JavaScript syntax check; the application has no frontend build step. On macOS or Linux, use `.venv/bin/python` for the test command.

The tests cover lifecycle races, immutable history, scope checks, capacity, prediction ordering, terminal verification, current measurements, cancellation fencing, recovery, schedules, learning across cycles, model contracts, usage limits, and the HTTP boundary. Browser validation used a separate database and exercised a writing trajectory through completion, then an unrelated research trajectory through cancellation, plus a 390px layout check.

See [VALIDATION.md](VALIDATION.md) for the build's verification record and [the architecture](Pure_Trajectory_Architecture.md) for the larger design.

Run `python validate_adaptation.py --live` only if you want the optional live provider exercise. It sends a fictional seed swap example to the configured Anthropic account and uses a temporary database. It makes up to eight billable requests per invocation, subject to the configured lower limit. That test database has its own counter, separate from the installed application's daily usage. It leaves your active trajectory untouched.

The optional `python validate_research.py --live` exercise uses synthetic sensor data and up to seven billable model requests in a separate temporary database. It disables web search for the exercise.

For a short offline check, run `python validate_sustained.py --once`. It creates a separate workspace under `data/sustained-trial/` and checks one due action. Use `--report` to read totals. Neither command starts a background trial or uses a provider.

**Optional multi-day trial.** A fresh 64-check run takes about 63 hours or longer. Starting or resuming it requires explicit approval. The `--watch` command asks you to type `START` in an interactive terminal. Ctrl+C stops it. The normal test suite uses an accelerated clock for this scenario. See [the trial protocol](ROADMAP.md#field-trial).

## Source layout

```text
app/capabilities.py Tool registry and local text, search and CSV handlers
app/research.py     Brave search, transient previews and request limits
app/evidence.py     Source excerpts, conflict decisions and review backlog
app/operations.py   Scheduler timing, request totals and recent checks
app/backup.py       Verified workspace copies, preview and transactional restore
app/pdf_text.py     Page-labelled PDF extraction worker
app/models.py       Validated definitions, plans, observations, evaluations
app/storage.py      Canonical records, constraints, immutable history
app/engine.py       Lifecycle, ownership, action/evidence/completion rules
app/reasoning.py    Bounded Anthropic adapter and generic reasoning instructions
app/runtime.py      Worker leases, cancellation fences, cycles, scheduler
app/main.py         Local API and browser boundary
app/ui/            Browser interface, no frontend build step
run.py             Foreground server
launch.py          Hidden-server launcher and browser opener
stop.py            Verified graceful shutdown
tests/             Offline tests with isolated databases
```

API integration references: [Anthropic Messages API](https://platform.claude.com/docs/en/api/messages/create) and [FastAPI lifecycle testing](https://fastapi.tiangolo.com/advanced/testing-events/). Runtime dependencies are pinned to the environment used for this build.
