# Verification record — Pure Trajectory 0.2.0

## Live adaptation exercise

An isolated exercise used the configured Anthropic account and a fictional seed swap notice. Each invocation used a fresh temporary database. No trial goal was created in the installed workspace.

| Stage | Observed result |
| --- | --- |
| First preparation | One provider call. The proposed definition had open questions and the exercise stopped before activation. |
| First complete attempt | Five calls. The 30-word sample omitted “Bring seeds”. The first revision contained all required phrases but ran to 298 words against a limit of 24. |
| Correction | The exercise answers its own format questions, fixes its acceptance contract, and supplies a reviewer lesson. Draft output now has a separate notes field, deterministic rules, and one bounded retry. |
| Final attempt | Six calls. The first revised draft passed at 16 words. A separate local text check confirmed the word count and all four phrases. The action cited the approved lesson. The definition remained unchanged after activation and the trajectory stayed committed. |

The final notice read “Bring seeds to our neighborhood seed swap Saturday at 10 am at Maple Library. Everyone welcome.”

The exercise used 12 provider calls across the three runs. The first complete attempt exposed the output problem. The passing run needed no draft retry. Offline tests exercise both a successful retry and a second miss. The fixed reviewer lesson and acceptance rules are part of the fixture. This demonstrates that one live plan used supplied feedback and improved a measured result. It leaves independent lesson discovery and performance across other domains open for further study.

Repeat with `python validate_adaptation.py --live` using your own configured account. Each invocation has an isolated call counter and uses up to eight billable requests. It never submits or publishes the notice.

## 0.2 automated checks

All 45 tests passed, including 32 original checks and 13 adaptive checks, on Windows with Python 3.10. JavaScript syntax checks passed for both browser scripts, as did Python compilation. The environment emitted a Starlette pending deprecation warning for the multipart import.

The new tests cover scoped inputs, permissions, action limits, human handoffs, CSV validation, artifact reuse, standalone observations, schedule opt-in, idle reviews, lesson decisions, retry limits, late output after pause, lease recovery, API exports and a version 1 database upgrade.

## 0.2 browser check

The isolated browser workspace had no model key. A single local text tool was granted permission with a one-action limit. A pass measured a 10-word sample, checked a required phrase, produced a report and retained the commitment. The action editor offered both the source and resulting artifact for passage search. No browser errors appeared during the check.

The scheduler tests move the due time forward in test databases. A multi-day unattended run, non-Windows launchers and restoring an actual user backup were outside this check.

---

# Historical record — Pure Trajectory 0.1

## Automated checks

**Result: 32 tests passed.** Python compilation and JavaScript syntax checks also passed. The installed environment emitted one dependency deprecation warning from Starlette's multipart import; it did not affect the checks.

- The offline test suite covers exclusive activation (including concurrent requests and a database-level violation), pause/restart, cancellation and delayed results, definition immutability and edit conflicts, open user questions, append-only evidence, strict action contracts, total capacity, cross-trajectory references, execution-before-outcome ordering, unsupported completion, latest metric measurements, new contradictory evidence, and two different domains in sequence.
- Runtime checks cover accepted lessons changing the next plan, in-flight cancellation, real stored local artifacts, worker recovery, quiet scheduled waiting, rejected lessons, fabricated evidence, current-state assessments, and newly arrived source material invalidating an outdated AI proposal.
- Provider tests intercept HTTP locally: structured tool output, schema validation, usage accounting, failed-request counting, and daily call limits. No test API key is sent over the network.
- HTTP checks exercise creation through completion, export, static assets, hidden credentials, required mutation tokens, and rejection of cross-origin mutations.
- JavaScript syntax checked with `node --check app/ui/app.js`.

## Browser walkthrough

Performed against port 8742 with an isolated test database, not the installed application's data:

1. Created and edited a writing trajectory: a neighborhood garden field guide.
2. Activated it and observed the exclusive commitment indicator.
3. Entered an action, a prediction, an acceptance check, and fractional effort (0.5 hours).
4. Recorded execution, then a partial outcome and a proposed lesson.
5. Accepted the lesson and recorded terminal acceptance evidence.
6. Assessed the completion criterion and verified completion; the engine became available and the record moved to the archive.
7. Created and activated an unrelated research trajectory. Its observations, evaluations, and lessons started empty.
8. Paused it, verified that commitment remained, then cancelled it with a recorded reason. The engine became available again.
9. Inspected the interface at desktop width and 390px width. Fixed small-screen access to settings and the archive. Restored the default viewport.
10. Read browser error logs: no JavaScript errors were reported during that walkthrough.

## Limits of the evidence

The AI-related tests use deterministic responses. They prove data flow, validation, and state behavior, not live-model quality or real-world goal attainment. The 0.1 build did not include a live trial. No private prototype configuration, API key, or outcome database was copied.

The interface and documentation identify the available capabilities and first-version limits. The program does not claim external browsing, code execution, or external submissions.
