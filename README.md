# Pure Trajectory

A dynamic AI planning and execution engine that pursues one goal at a time, compares predictions with real outcomes, and adapts through evidence. It stays committed until completion or cancellation, then becomes available for the next goal.

**Version 0.1 — working local application.** Python, SQLite, and a browser interface. The earlier job-search prototype is a design reference, not a runtime dependency.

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

The key stays in this project's `.env`, which is ignored by Git. It is never included in the browser's settings response or a trajectory export. When you choose AI work, that trajectory's context is sent to Anthropic. API usage is billed to your account. The default limit is 50 model requests per UTC day; change it in Settings. Failed provider requests count toward the limit. Token usage is recorded in the timeline.

Without a key, you can use the complete manual workflow: define a goal, commit, add actions and predictions, record evidence, propose and accept lessons, assess completion, and cancel or finish. The application does not substitute simulated AI answers when a key is missing.

## Use a trajectory

1. Describe the outcome on the opening screen. Add supporting `.txt`, `.md`, `.markdown`, `.csv`, or `.json` files by selecting or dropping them into the input area.
2. With AI configured, the program proposes a definition from the request and sources. Review its outcome, current/desired state, criteria, questions, gaps, constraints, milestones, capability needs, and optional capacity. You can also edit the definition manually.
3. Answer any questions about your requirements, then select **Start trajectory**. Only one trajectory can own the engine. You can save other goals as drafts.
4. Select **Plan next cycle**, or **Add action** to enter a known step. AI planning includes a separate critic pass; material concerns trigger a revision and another review. Invalid plans are rejected.
5. For human steps, select **I did this** only after performing the action. For local program steps, select **Create artifact**. The program produces a downloadable Markdown artifact from supplied material. Neither action declares that the terminal goal is complete.
6. Select **Record result** when evidence arrives. Compare the result to the original prediction, or leave it unresolved. General observations can also be recorded without an action. Optional numeric measurements support metric criteria.
7. Use **Evaluate** for AI evaluation and lesson proposals. You accept or reject lessons. The next plan receives accepted lessons from this trajectory and records which decision each applied lesson changed. Evidence may also produce an explicitly labeled AI assessment of current state and remaining gaps; the original definition stays intact.
8. Work through or skip open actions before asking for the next plan. Runs may finish while results are pending. Unobserved outcomes remain unknown.
9. Review the evidence for each completion condition. Human acceptance requires your rationale and cited observations. Metric checks compare the latest recorded measurement against the agreed target. New evidence makes an earlier assessment require review again.
10. Select **Verify completion & release** when all conditions are supported. The server checks them transactionally, archives the trajectory, and releases the engine. **Cancel trajectory** also releases it and preserves the record, with a cancellation reason.

**Pause, failure, budget exhaustion, and waiting preserve the commitment.** A model cannot change the terminal outcome or declare unsupported success. In this first version the active definition is fixed; to pursue a different outcome, cancel and start a new trajectory.

## Scheduled review

The active workspace offers manual, 15-minute, hourly, daily, or weekly review. It is off by default. Scheduled reviews evaluate new evidence and propose another plan when open work is finished. They do not execute actions. Waiting for reality does not cause repeated model calls.

The application must remain running for scheduled reviews. The schedule persists across restarts. Runs have a 15-minute recovery lease, a maximum of eight provider calls, and a 90-second request timeout. If a process is lost, expired runs become interrupted and the same commitment can resume. Pausing or cancelling fences off late results immediately. Because the available program actions only create local database artifacts, retrying them cannot repeat an external submission.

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

## Deliberate first-version limits

PDF/image parsing, browsing, repository execution, email, external submissions, and other service integrations are not implemented. The capability list makes missing needs visible; they require a human step or an additional adapter. No capability is acquired merely because a model proposes it.

Domain-specific entity schemas, cross-trajectory lesson promotion, active-definition amendments, and autonomous action dispatch are future extensions. The present workflow uses general sources, milestones, actions, observations, metrics, and lessons. It does not need job-search fields or templates.

Model context is bounded: source excerpts are marked explicitly, recent work/evidence and up to 30 accepted lessons are supplied, and requests exceeding 180,000 context characters are refused. Original records remain intact. This is not yet a retrieval system for arbitrarily large knowledge bases.

The model provider was verified against mocked HTTP responses in tests. A live model call was not made during the build because this application had no configured API key. Tests demonstrate orchestration and data integrity, not that a model guarantees better real-world outcomes.

## Data and recovery

All durable records and artifact content live in `data/trajectory.db`. The background launcher logs to `data/server.log`. The application creates its data directory on first use; a fresh clone contains no trajectories or account credentials.

The repository includes source code, tests, documentation, and an empty `.env.example`. Git ignores `.env` and its variants, local data, exports, artifacts, backups, database files (including SQLite journal files), logs, virtual environments, and generated caches. Keep personal source material and exports under `data/` or the ignored `exports/` directory. If you set `TRAJECTORY_DATA_DIR` to a different directory inside the repository, add that directory to `.gitignore` before committing.

For a complete backup, stop the application and copy the entire `data` directory. Keep `.env` separately if you need to preserve the connection. Trajectory exports provide readable snapshots but are not yet importable backups. Do not delete `trajectory.db` to switch goals; use completion or cancellation.

## Checks

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
node --check app/ui/app.js
```

Node.js is only needed for the optional JavaScript syntax check; the application has no frontend build step. On macOS or Linux, use `.venv/bin/python` for the test command.

The tests cover lifecycle races, immutable history, scope checks, capacity, prediction ordering, terminal verification, current measurements, cancellation fencing, recovery, schedules, learning across cycles, model contracts, usage limits, and the HTTP boundary. Browser validation used a separate database and exercised a writing trajectory through completion, then an unrelated research trajectory through cancellation, plus a 390px layout check.

See [VALIDATION.md](VALIDATION.md) for the build's verification record and [the architecture](Pure_Trajectory_Architecture.md) for the larger design.

## Source layout

```text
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
