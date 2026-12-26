"""
main.py
FastAPI application factory.
Registers all routers, middleware, event hooks, and static file mounts.

MOBILE CAMERA ARCHITECTURE NOTE:
  /mobile-cam?session=<id>  →  RedirectResponse  →  /api/mobile-camera/page?session=<id>
  Phone page opens rear camera via getUserMedia (on phone only)
  Phone posts JPEG frames to POST /api/detection/mobile-push  (no auth required)
  detection_service._mobile_buffer  ←  updated by each POST
  GET /api/detection/video-feed?camera_type=mobile_buffer  →  reads buffer → MJPEG
  Desktop React app displays <img src=stream_url> — identical to laptop/pi sources
"""
import asyncio
import torch
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse
from services.ai.embeddings_manager import embeddings_manager

from core.config import settings
from core.logger import logger
from db.database import init_db
from db.models import User
from db.database import AsyncSessionLocal
from core.security import hash_password

# ── Route imports ──────────────────────────────────────────────
from api.routes.auth          import router as auth_router
from api.routes.invoices      import router as invoices_router
from api.routes.detection     import router as detection_router
from api.routes.barcode       import router as barcode_router
from api.routes.inventory     import router as inventory_router
from api.routes.copilot       import router as copilot_router
from api.routes.festival      import router as festival_router
from api.routes.mobile_camera import router as mobile_camera_router
from api.routes.ai_fallback import router as ai_fallback_router
from festival_scheduler import init_festival_scheduler


async def _seed_admin():
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        existing = (
            await db.execute(select(User).where(User.role == "admin"))
        ).scalar_one_or_none()
        if not existing:
            admin = User(
                username="admin",
                email="admin@smartinventory.local",
                hashed_password=hash_password("admin123"),
                role="admin",
            )
            db.add(admin)
            await db.commit()
            logger.info(
                "Default admin created — username=admin password=admin123 "
                "(CHANGE IN PRODUCTION)"
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Smart Inventory API…")
    await init_db()
    await _seed_admin()

    try:
        from db_session import engine
        from models.festival import Festival
        Festival.metadata.create_all(bind=engine)
        logger.info("Festival database tables verified.")
    except Exception as e:
        logger.error(f"Failed to create festival tables: {e}")

    try:
        init_festival_scheduler()
    except Exception as e:
        logger.error(f"Failed to initialise festival scheduler: {e}")

    yield
    logger.info("Smart Inventory API shutting down")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Smart Inventory & Stock Management API",
        version="1.0.0",
        description="IoT Computer Vision system for real-time inventory verification",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    # ── CORS ─────────────────────────────────────────────────────
    # allow_origins=["*"] requires allow_credentials=False.
    # The mobile phone pushes frames without a JWT cookie, so this is correct.
    # Desktop requests attach the JWT in the Authorization header (not cookies),
    # which works fine with wildcard origins.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,   # Must be False when origin is "*"
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── API Routers ───────────────────────────────────────────────
    PREFIX = "/api"
    app.include_router(auth_router,          prefix=PREFIX)
    app.include_router(invoices_router,      prefix=PREFIX)
    app.include_router(detection_router,     prefix=PREFIX)
    app.include_router(barcode_router,       prefix=PREFIX)
    app.include_router(inventory_router,     prefix=PREFIX)
    app.include_router(copilot_router,       prefix=PREFIX)
    app.include_router(festival_router,      prefix=f"{PREFIX}/v1")
    app.include_router(mobile_camera_router, prefix=PREFIX)
    app.include_router(ai_fallback_router, prefix=PREFIX)

    # ── Debug: print registered routes ───────────────────────────
    print("\n" + "=" * 50 + "\n🔥 REGISTERED ROUTES:\n" + "=" * 50)
    for route in app.routes:
        if hasattr(route, "path"):
            print(f"  {route.path}  {getattr(route, 'methods', '')}")
    print("=" * 50 + "\n")

    # ── Static directories ────────────────────────────────────────
    import os
    os.makedirs("snapshots", exist_ok=True)
    os.makedirs("uploads",   exist_ok=True)
    app.mount("/snapshots", StaticFiles(directory="snapshots"), name="snapshots")
    app.mount("/uploads",   StaticFiles(directory="uploads"),   name="uploads")

    # ── Mobile camera convenience redirect ───────────────────────
    # QR codes generated in VerificationPage point to  /mobile-cam?session=<id>
    # Phones do not run the React SPA, so this route is served by the backend
    # and redirected to the actual capture HTML page.
    @app.get("/mobile-cam", include_in_schema=False)
    async def mobile_cam_redirect(session: str = ""):
        return RedirectResponse(
            url=f"/api/mobile-camera/page?session={session}",
            status_code=302,
        )

    @app.get("/debug/index")
    async def debug_index():
        return embeddings_manager.get_index_stats()

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "version": "1.0.0"}

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
