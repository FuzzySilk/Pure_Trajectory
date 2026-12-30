"""Local HTTP interface. The browser never receives the provider key."""
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import Settings
from .backup import Backups
from .operations import current_status, usage
from .engine import CAPABILITIES, Engine, EngineError
from .models import (RestoreInput, ConflictInput, UsageReport, CreateTrajectory, DefinitionEdit, SourceInput, ActionSpec, ObservationInput,
                     AssessmentInput, ReasonInput, ScheduleInput, SettingsInput, ExecutionPolicy, PDFInput, ResearchNote)
from .reasoning import Reasoner
from .runtime import Runtime
from .pdf_text import convert
from .storage import Store, encode


def create_app(settings=None, reasoner=None, start_scheduler=True):
    settings = settings or Settings()
    store = Store(settings.data_dir)
    engine = Engine(store)
    backups = Backups(store)
    runtime = Runtime(engine, reasoner or Reasoner(settings, store), settings)
    csrf = secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app):
        if start_scheduler:
            runtime.start()
        yield
        runtime.shutdown()

    app = FastAPI(title="Pure Trajectory", version="0.4.0", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.engine, app.state.runtime, app.state.settings = engine, runtime, settings
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @app.middleware("http")
    async def local_boundary(request: Request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("X-Trajectory-Client") != csrf:
                return JSONResponse({"detail": "Reload the application before submitting changes."}, status_code=403)
            origin = request.headers.get("origin")
            if origin and urlparse(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "Cross-origin changes are not accepted."}, status_code=403)
            try:
                content_length = int(request.headers.get("content-length", "0"))
            except ValueError:
                return JSONResponse({"detail": "Invalid request length."}, status_code=400)
            if content_length > 6000000:
                return JSONResponse({"detail": "The upload is too large. Add smaller text sources."}, status_code=413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(EngineError)
    async def engine_error(request, exc):
        return JSONResponse({"detail": exc.message}, status_code=exc.status)

    @app.get("/api/bootstrap")
    def bootstrap():
        return {"token": csrf, "settings": settings.public(), "trajectories": store.list(), "capabilities": CAPABILITIES}

    @app.get("/api/health")
    def health():
        return {"status": "ok", "application": "pure-trajectory", "version": app.version}

    @app.post("/api/shutdown")
    def shutdown():
        callback = getattr(app.state, "shutdown_callback", None)
        if callback is None:
            raise EngineError("This server is managed by its host. Stop it from the terminal.")
        for trajectory in store.list():
            if trajectory["status"] == "COMMITTED":
                engine.pause(trajectory["id"])
        callback()
        return {"status": "stopping", "message": "Commitment and history preserved. Active work was paused."}

    @app.post("/api/settings")
    def save_settings(body: SettingsInput):
        try:
            settings.save(body)
        except ValueError as exc:
            raise EngineError(str(exc), 422)
        return settings.public()

    @app.get("/api/operations")
    def operations():
        return current_status(store, runtime)

    @app.post("/api/operations/usage")
    def compare_usage(body: UsageReport):
        with store.connection(write=True) as conn:
            if body.day not in {d["day"] for d in usage(conn)}:
                raise EngineError("Choose a date within the past seven UTC days.", 422)
            conn.execute("INSERT OR REPLACE INTO usage_reports VALUES(?,?,?)", (body.day, body.model, body.search))
        return current_status(store, runtime)

    @app.get("/api/backups")
    def list_backups():
        return {"backups":backups.list(), "folder":str(backups.folder)}

    @app.post("/api/backups", status_code=201)
    def create_backup():
        return {"name":backups.create()}

    @app.post("/api/backups/{name}/preview")
    def preview_backup(name: str):
        return backups.preview(name)

    @app.post("/api/restore")
    def restore(body: RestoreInput):
        nonlocal csrf
        result = backups.restore(body.preview)
        runtime.research.clear()
        csrf = secrets.token_urlsafe(32)
        return result

    @app.post("/api/trajectories/{tid}/conflicts")
    def flag_conflict(tid: str, body: ConflictInput):
        with store.connection(write=True) as conn:
            engine.flag_conflict(conn, tid, body, "human")
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/conflicts/{cid}/resolve")
    def resolve_conflict(tid: str, cid: str, body: ReasonInput):
        engine.resolve_conflict(tid, cid, body.reason)
        return engine.snapshot(tid)

    @app.post("/api/pdf-text")
    def pdf_text(body: PDFInput):
        try:
            return convert(body)
        except ValueError as exc:
            raise EngineError(str(exc), 422) from None

    @app.post("/api/trajectories", status_code=201)
    def create(body: CreateTrajectory):
        return engine.create(body)

    @app.get("/api/trajectories/{tid}")
    def detail(tid: str):
        return engine.snapshot(tid)

    @app.put("/api/trajectories/{tid}/definition")
    def edit_definition(tid: str, body: DefinitionEdit):
        engine.edit_definition(tid, body.definition, body.expected_version)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/prepare", status_code=202)
    def prepare(tid: str):
        return runtime.submit(tid, "prepare")

    @app.post("/api/trajectories/{tid}/activate")
    def activate(tid: str):
        engine.activate(tid)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/pause")
    def pause(tid: str):
        engine.pause(tid)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/resume")
    def resume(tid: str):
        engine.resume(tid)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/cancel")
    def cancel(tid: str, body: ReasonInput):
        engine.cancel(tid, body.reason)
        runtime.research.prune(tid)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/complete")
    def complete(tid: str):
        engine.complete(tid)
        runtime.research.prune(tid)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/sources", status_code=201)
    def add_source(tid: str, body: SourceInput):
        engine.add_source(tid, body)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/actions", status_code=201)
    def add_action(tid: str, body: ActionSpec):
        engine.add_action(tid, body)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/actions/{aid}/execute")
    def execute(tid: str, aid: str):
        with store.connection() as conn:
            row = engine.action(conn, tid, aid)
            spec = ActionSpec.parse_raw(row["spec"])
        if spec.capability == "human_task":
            engine.start_human_action(tid, aid)
            return engine.snapshot(tid)
        return runtime.submit(tid, "execute", aid)

    @app.get("/api/trajectories/{tid}/actions/{aid}/results")
    def search_results(tid: str, aid: str):
        with store.connection() as conn:
            engine.require(conn, tid, ("COMMITTED",))
            engine.action(conn, tid, aid)
        return {"results": runtime.research.get(tid, aid)}

    @app.post("/api/trajectories/{tid}/actions/{aid}/notes", status_code=201)
    def research_note(tid: str, aid: str, body: ResearchNote):
        engine.research_note(tid, aid, body)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/actions/{aid}/skip")
    def skip(tid: str, aid: str, body: ReasonInput):
        engine.skip_action(tid, aid, body.reason)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/observations", status_code=201)
    def observe(tid: str, body: ObservationInput):
        engine.add_observation(tid, body)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/lessons/{lid}/{decision}")
    def lesson_decision(tid: str, lid: str, decision: str):
        engine.lesson_decision(tid, lid, decision)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/assessments", status_code=201)
    def assess(tid: str, body: AssessmentInput):
        engine.assess(tid, body)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/cycle", status_code=202)
    def cycle(tid: str):
        return runtime.submit(tid, "cycle")

    @app.post("/api/trajectories/{tid}/evaluate", status_code=202)
    def evaluate(tid: str):
        return runtime.submit(tid, "evaluate")

    @app.put("/api/trajectories/{tid}/execution")
    def configure_execution(tid: str, body: ExecutionPolicy):
        engine.configure_execution(tid, body)
        return engine.snapshot(tid)

    @app.post("/api/trajectories/{tid}/adaptive", status_code=202)
    def adaptive(tid: str):
        return runtime.submit(tid, "adaptive")

    @app.post("/api/trajectories/{tid}/schedule")
    def schedule(tid: str, body: ScheduleInput):
        engine.schedule(tid, body.minutes, body.review_with_ai)
        return engine.snapshot(tid)

    @app.get("/api/trajectories/{tid}/export")
    def export(tid: str):
        return Response(encode(engine.snapshot(tid)), media_type="application/json", headers={"Content-Disposition": 'attachment; filename="%s.json"' % tid})

    @app.get("/api/trajectories/{tid}/artifacts/{aid}")
    def artifact(tid: str, aid: str):
        with store.connection() as conn:
            row = conn.execute("SELECT * FROM artifacts WHERE id=? AND trajectory_id=?", (aid, tid)).fetchone()
        if row is None:
            raise EngineError("Artifact not found.", 404)
        return Response(row["content"], media_type="text/markdown", headers={"Content-Disposition": 'attachment; filename="%s.md"' % aid})

    ui = Path(__file__).parent / "ui"
    app.mount("/assets", StaticFiles(directory=str(ui)), name="assets")

    @app.get("/")
    def index():
        return FileResponse(ui / "index.html")

    return app
