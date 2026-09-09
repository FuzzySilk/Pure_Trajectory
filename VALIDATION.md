# Verification record — Pure Trajectory 0.1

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

The AI-related tests use deterministic responses. They prove data flow, validation, and state behavior, not live-model quality or real-world goal attainment. A live Anthropic test awaits the user's API key. No private prototype configuration, API key, or outcome database was copied.

The interface and documentation identify the available capabilities and first-version limits. The program does not claim external browsing, code execution, or external submissions.
