"""
main.py
FastAPI application factory.
Registers all routers, middleware, event hooks, and static file mounts.
"""
import asyncio
import torch
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from services.ai.embeddings_manager import embeddings_manager

from core.config import settings
from core.logger import logger
from db.database import init_db
from db.models import User
from db.database import AsyncSessionLocal
from core.security import hash_password

# ── Route imports ──────────────────────────────────────────────
from api.routes.auth import router as auth_router
from api.routes.invoices import router as invoices_router
from api.routes.detection import router as detection_router
from api.routes.barcode import router as barcode_router
from api.routes.inventory import router as inventory_router
from api.routes.copilot import router as copilot_router
from api.routes.festival import router as festival_router
from api.routes.mobile_camera import router as mobile_camera_router
from festival_scheduler import init_festival_scheduler

# Mobile relay store — needed to kick off the background reaper task
from services.cv.mobile_relay_store import mobile_relay_store


async def _seed_admin():
    """Create a default admin user if none exists."""
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        existing = (await db.execute(select(User).where(User.role == "admin"))).scalar_one_or_none()
        if not existing:
            admin = User(
                username="admin",
                email="admin@smartinventory.local",
                hashed_password=hash_password("admin123"),
                role="admin",
            )
            db.add(admin)
            await db.commit()
            logger.info("Default admin created — username=admin password=admin123 (CHANGE IN PRODUCTION)")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Smart Inventory API…")
    await init_db()
    await _seed_admin()
    
    # FIXED: Explicitly register/create festival tables on the synchronous database engine
    try:
        from db_session import engine
        from models.festival import Festival
        logger.info("Initializing and verifying festival database tables...")
        Festival.metadata.create_all(bind=engine)
        logger.info("Festival database tables verified/created successfully.")
    except Exception as e:
        logger.error(f"Failed to auto-create festival database tables: {str(e)}")
    
    # Start background festival tracking tasks
    try:
        init_festival_scheduler()
    except Exception as e:
        logger.error(f"Failed to initialize festival scheduler: {str(e)}")

    # Start mobile relay reaper — cleans up idle mobile camera sessions
    reaper_task = asyncio.create_task(mobile_relay_store.reap_idle_sessions())
    logger.info("Mobile relay reaper task started.")

    yield

    # Shutdown: cancel the reaper and close all open mobile sessions
    reaper_task.cancel()
    try:
        await reaper_task
    except asyncio.CancelledError:
        pass
    for sid in list(mobile_relay_store.list_sessions()):
        await mobile_relay_store.close_session(sid)
    logger.info("Smart Inventory API shutting down")


# ── App Factory ─────────────────────────────────────────────────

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

    # ── CORS ────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── API Routers ─────────────────────────────────────────────
    PREFIX = "/api"
    app.include_router(auth_router,          prefix=PREFIX)
    app.include_router(invoices_router,      prefix=PREFIX)
    app.include_router(detection_router,     prefix=PREFIX)
    app.include_router(barcode_router,       prefix=PREFIX)
    app.include_router(inventory_router,     prefix=PREFIX)
    app.include_router(copilot_router,       prefix=PREFIX)
    
    # Registered under the /api/v1 namespace context to fulfill dashboard requests
    app.include_router(festival_router,      prefix=f"{PREFIX}/v1")
    app.include_router(mobile_camera_router, prefix=PREFIX)
    
    # ── DEBUG: REGISTERED ROUTES PRINTING ──
    print("\n" + "="*50 + "\n🔥 REGISTERED ROUTES IN FASTAPI:\n" + "="*50)
    for route in app.routes:
        if hasattr(route, "path"):
            print(f"👉 Path: {route.path} | Methods: {getattr(route, 'methods', 'ANY')}")
    print("="*50 + "\n")

    # ── Static files (snapshots, uploads) ──────────────────────
    import os
    os.makedirs("snapshots", exist_ok=True)
    os.makedirs("uploads", exist_ok=True)
    app.mount("/snapshots", StaticFiles(directory="snapshots"), name="snapshots")
    app.mount("/uploads",   StaticFiles(directory="uploads"),   name="uploads")

    from fastapi.responses import RedirectResponse

    @app.get("/mobile-cam", include_in_schema=False)
    async def mobile_cam_redirect(session: str = ""):
        """
        Convenience URL that the QR code points to.
        The React router owns /mobile-cam on the frontend, but the phone
        does NOT run the React app — it needs the raw HTML page from the backend.
        We serve it by delegating to the existing /api/mobile-camera/page endpoint.
        """
        return RedirectResponse(url=f"/api/mobile-camera/page?session={session}")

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
