"""Local API entry point; product endpoints are added in later slices."""

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from menumotion_api.access import (
    ALLOWED_ORIGINS,
    LEGACY_PATHS,
    LOCAL_REQUEST_HEADER,
    LocalAccessMiddleware,
)
from menumotion_api.ai_voice import router as ai_voice_router
from menumotion_api.change_requests import router as change_requests_router
from menumotion_api.compose import router as compose_router
from menumotion_api.config import Settings
from menumotion_api.dashboard import router as dashboard_router
from menumotion_api.evidence.api import router as evidence_router
from menumotion_api.evidence.media import router as evidence_media_router
from menumotion_api.final_review import router as final_review_router
from menumotion_api.intake import router as intake_router
from menumotion_api.intake_dispatch import intake_lifespan
from menumotion_api.jobs import install_job_api
from menumotion_api.lab_previews import router as lab_previews_router
from menumotion_api.llm.api import router as llm_router
from menumotion_api.operations import router as operations_router
from menumotion_api.parsing import router as parsing_router
from menumotion_api.planner.api import router as planner_router
from menumotion_api.previews import router as previews_router
from menumotion_api.production import router as production_router
from menumotion_api.profile import LOCAL_USER_ID
from menumotion_api.profile import router as profile_router
from menumotion_api.projects import install_project_api
from menumotion_api.publish import router as publish_router
from menumotion_api.render_jobs import router as render_router
from menumotion_api.results.api import router as results_router
from menumotion_api.results.attach import router as attach_results_router
from menumotion_api.revisions import router as revisions_router
from menumotion_api.safe_ingest import router as ingest_router
from menumotion_api.scene_versions import router as scene_versions_router
from menumotion_api.storage import object_store
from menumotion_api.uploads import router as upload_router
from menumotion_api.video_duration import router as video_duration_router

logger = logging.getLogger(__name__)


class Health(BaseModel):
    status: Literal["ok"] = "ok"


def check_dependencies() -> None:
    settings = Settings.from_env()
    with psycopg.connect(settings.database_url, connect_timeout=3) as connection:
        profile = connection.execute(
            "SELECT id FROM local_profile WHERE id = 1 AND user_id = %s", (LOCAL_USER_ID,)
        ).fetchone()
        if profile is None:
            raise RuntimeError("Local profile has not been seeded")
        heartbeat = connection.execute(
            "SELECT 1 FROM worker_heartbeats WHERE worker_id = 'pipeline-local' "
            "AND updated_at > now() - interval '30 seconds'"
        ).fetchone()
        if heartbeat is None:
            raise RuntimeError("Pipeline heartbeat is stale")
    if not object_store(settings).bucket_exists(settings.s3_bucket):
        raise RuntimeError("Private bucket is missing")


def create_app(readiness_check: Callable[[], None] = check_dependencies) -> FastAPI:
    # Host rendering (no sandbox) is local-only; refuse to start anywhere else.
    from menumotion_agent.host_runner import render_mode

    render_mode()
    app = FastAPI(title="MenuMotion local API", version="0.1.0", lifespan=intake_lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(ALLOWED_ORIGINS),
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Idempotency-Key", LOCAL_REQUEST_HEADER],
    )
    app.add_middleware(LocalAccessMiddleware)
    app.include_router(profile_router)
    install_project_api(app)
    install_job_api(app)
    app.include_router(upload_router)
    app.include_router(ingest_router)
    app.include_router(parsing_router)
    app.include_router(render_router)
    app.include_router(intake_router)
    app.include_router(operations_router)
    app.include_router(dashboard_router)
    app.include_router(llm_router)
    app.include_router(evidence_router)
    app.include_router(evidence_media_router)
    app.include_router(revisions_router)
    app.include_router(change_requests_router)
    app.include_router(scene_versions_router)
    app.include_router(planner_router)
    app.include_router(results_router)
    app.include_router(attach_results_router)
    app.include_router(compose_router)
    app.include_router(production_router)
    app.include_router(video_duration_router)
    app.include_router(previews_router)
    app.include_router(lab_previews_router)
    app.include_router(ai_voice_router)
    app.include_router(final_review_router)
    app.include_router(publish_router)

    @app.get("/health/live")
    def live() -> Health:
        return Health()

    @app.get("/health/ready")
    def ready() -> Health:
        try:
            readiness_check()
        except Exception as exc:
            logger.exception("Local infrastructure readiness failed")
            raise HTTPException(status_code=503, detail="Local services are not ready") from exc
        return Health()

    studio = Path(__file__).resolve().parents[4] / "apps/studio"
    app_dist = studio / "dist/app"
    if (app_dist / "index.html").is_file():
        # One React app (front-end step 2). Old .html addresses are not redirected
        # (owner decision 2026-11-12); only the intake page stays until step 3.
        for name in sorted(LEGACY_PATHS):
            app.add_api_route(
                name, _legacy_file(studio / "public" / name.lstrip("/")), include_in_schema=False
            )
        app.frontend("/", directory=app_dist, fallback="index.html")
    else:
        app.frontend("/", directory=studio / "public", fallback=None)
    return app


def _legacy_file(path: Path) -> Callable[[], FileResponse]:
    def serve() -> FileResponse:
        return FileResponse(path)

    return serve


app = create_app()
