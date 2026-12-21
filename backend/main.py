import logging
import sys
from contextlib import asynccontextmanager
from uuid import uuid4

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.api.auth import router as auth_router
from backend.api.accounts import router as accounts_router
from backend.api.chat import router as chat_router
from backend.api.classes import router as classes_router
from backend.api.context import router as context_router
from backend.api.documents import router as documents_router
from backend.api.insights import router as insights_router
from backend.api.progress import router as progress_router
from backend.api.quizzes import router as quizzes_router
from backend.api.recommendations import router as recommendations_router
from backend.api.reflections import router as reflections_router
from backend.api.resources import router as resources_router
from backend.api.subjects import router as subjects_router
from backend.core.config import get_cors_origins, get_settings, validate_production_settings
from backend.core.csrf import CSRFMiddleware
from backend.core.database import engine
from backend.core.security_headers import SecurityHeadersMiddleware
from backend.core.trailing_slash import TrailingSlashMiddleware
from backend.llm.model_pool import ModelCapacityError
from backend.pipeline.embedder import get_embedding_model
from backend.services import ingestion_runner

logger = logging.getLogger(__name__)

settings = get_settings()
validate_production_settings(settings)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.embedding_model = None
    print("[STARTUP] Loading embedding model into app.state...")
    app.state.embedding_model = get_embedding_model()
    if settings.run_ingestion_in_process:
        ingestion_runner.start_runner(app.state.embedding_model, settings.ingestion_poll_interval_seconds)
    print("[STARTUP] EduNexus AI ready.")
    yield
    ingestion_runner.stop_runner()
    print("[SHUTDOWN] EduNexus AI shutting down.")


app = FastAPI(
    title="EduNexus AI",
    description="Adaptive AI tutoring and assessment platform.",
    version="0.2.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    redirect_slashes=False,
)


@app.exception_handler(ModelCapacityError)
async def model_capacity_error(_request, exc: ModelCapacityError):
    return JSONResponse(
        {"detail": str(exc), "code": "ai_capacity"}, status_code=503,
        headers={"Retry-After": str(exc.retry_after_seconds)},
    )


@app.middleware("http")
async def correlate_request(request: Request, call_next):
    request_id = uuid4().hex
    request.state.request_id = request_id
    try:
        response = await call_next(request)
    except Exception as exc:
        logger.error("Request %s failed (%s)", request_id, type(exc).__name__)
        response = JSONResponse(
            {"detail": "The request could not be completed. Please try again.", "request_id": request_id},
            status_code=500,
        )
    response.headers["X-Request-ID"] = request_id
    return response

app.add_middleware(CSRFMiddleware)
app.add_middleware(SecurityHeadersMiddleware, hsts=settings.is_production)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "X-SHA256-Checksum", "Retry-After"],
)
# TrailingSlashMiddleware is added last so it becomes the *outermost* layer.
# Starlette builds the stack in reverse-add order, meaning the last
# add_middleware() call wraps all earlier ones.  The CSRF middleware therefore
# receives an already-normalised path.
app.add_middleware(TrailingSlashMiddleware)

app.include_router(auth_router,      prefix="/api/v1")
app.include_router(accounts_router,  prefix="/api/v1")
app.include_router(chat_router,      prefix="/api/v1")
app.include_router(classes_router,   prefix="/api/v1")
app.include_router(context_router,   prefix="/api/v1")
app.include_router(documents_router, prefix="/api/v1")
app.include_router(insights_router,  prefix="/api/v1")
app.include_router(progress_router,  prefix="/api/v1")
app.include_router(quizzes_router,   prefix="/api/v1")
app.include_router(recommendations_router, prefix="/api/v1")
app.include_router(reflections_router,     prefix="/api/v1")
app.include_router(resources_router,       prefix="/api/v1")
app.include_router(subjects_router,  prefix="/api/v1")


@app.get("/api/ping", tags=["health"])
def ping():
    return {"status": "ok"}


@app.get("/api/health", tags=["health"])
@app.get("/api/ready", tags=["health"])
def health_check():
    db_status = "unavailable"
    vector_status = "unchecked"
    schema_status = "unchecked"
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            db_status = "connected"
            vector_status = "unavailable"
            conn.execute(text("SELECT '[1,2,3]'::vector <=> '[1,2,4]'::vector"))
            vector_status = "ok"
            schema_status = "unavailable"
            conn.execute(text("SELECT timezone FROM users LIMIT 0"))
            conn.execute(text("SELECT available_at FROM ingestion_jobs LIMIT 0"))
            conn.execute(text("SELECT draft_revision FROM quiz_attempts LIMIT 0"))
            schema_status = "ok"
    except Exception:  # noqa: BLE001
        logger.warning("Readiness dependency check failed (database=%s, vector=%s, schema=%s)", db_status, vector_status, schema_status)

    if settings.llm_provider.lower() == "groq":
        llm_status = "configured" if settings.groq_api_key or settings.llm_ollama_fallback_model else "missing_api_key"
    else:
        llm_status = "configured"

    model_loaded = getattr(app.state, "embedding_model", None) is not None
    worker = "external_or_disabled"
    if settings.run_ingestion_in_process:
        worker = "running" if ingestion_runner.worker_running() else "unavailable"
    all_ok = (
        db_status == "connected" and vector_status == "ok" and schema_status == "ok" and llm_status == "configured"
        and model_loaded and worker != "unavailable"
    )

    return JSONResponse({
        "status": "ok" if all_ok else "degraded",
        "environment": settings.environment,
        "db": db_status,
        "pgvector": vector_status,
        "schema": schema_status,
        "llm": llm_status,
        "model": "loaded" if model_loaded else "loading",
        "ingestion_worker": worker,
    }, status_code=200 if all_ok else 503)
