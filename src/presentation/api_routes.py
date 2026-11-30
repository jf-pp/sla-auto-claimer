from dataclasses import asdict
import os
import threading
from typing import List, Optional
from fastapi import APIRouter, BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from src.application.account_service import AccountService
from src.application.claim_service import AutoClaimService
from src.application.scheduler_service import SchedulerService


class AccountInput(BaseModel):
    pid: str
    alias: str = "Cuenta Principal"
    lang_cd: str = "ES_ES"
    is_active: bool = True


class ToggleAccountInput(BaseModel):
    is_active: bool


class ManualRedeemInput(BaseModel):
    codes: List[str]


class SyncInput(BaseModel):
    force_recheck_video: bool = False


class SchedulerInput(BaseModel):
    enabled: bool
    interval_hours: Optional[float] = 6.0


def create_web_app(
    account_service: AccountService,
    claim_service: AutoClaimService,
    scheduler_service: SchedulerService,
) -> FastAPI:
    """Crea la aplicación FastAPI (Capa de Presentación) inyectando los servicios de la Capa de Aplicación."""
    app = FastAPI(
        title="SLA Auto-Claimer API & Dashboard",
        description="Sistema automatizado Anti-Ban por capas para canjear códigos de Solo Leveling: ARISE",
        version="1.0.0",
    )

    base_web_dir = os.path.join(os.path.dirname(__file__), "web")
    static_dir = os.path.join(base_web_dir, "static")
    template_path = os.path.join(base_web_dir, "templates", "index.html")

    if os.path.isdir(static_dir):
        app.mount("/static", StaticFiles(directory=static_dir), name="static")

    router = APIRouter(prefix="/api")

    @app.get("/", response_class=HTMLResponse)
    def serve_dashboard():
        if os.path.isfile(template_path):
            return FileResponse(template_path)
        return HTMLResponse("<h1>Dashboard template not found</h1>", status_code=404)

    @router.get("/dashboard")
    def get_dashboard_data():
        summary = claim_service.get_dashboard_summary()
        return {
            "is_running": summary["is_running"],
            "status_message": summary["status_message"],
            "circuit_breaker_active": summary["circuit_breaker_active"],
            "stats": summary["stats"],
            "scheduler": {
                "enabled": scheduler_service.enabled,
                "interval_hours": scheduler_service.interval_hours,
                "next_run_at": scheduler_service.next_run_at,
            },
            "last_video": asdict(summary["last_video"]) if summary["last_video"] else None,
            "accounts": [asdict(a) for a in summary["accounts"]],
            "history": [asdict(h) for h in summary["history"]],
            "live_logs": summary["live_logs"],
        }

    @router.get("/youtube/preview")
    def preview_latest_youtube_video():
        video = claim_service.preview_latest_video()
        if not video:
            raise HTTPException(status_code=502, detail="No se pudo consultar el último video de @NomidorLeveling.")
        return asdict(video)

    @router.post("/claims/sync")
    def trigger_youtube_sync(payload: SyncInput, background_tasks: BackgroundTasks):
        if claim_service.is_running:
            raise HTTPException(status_code=409, detail="Ya hay un proceso de búsqueda y canje en ejecución.")
        background_tasks.add_task(
            claim_service.sync_and_claim_from_youtube,
            force_recheck_video=payload.force_recheck_video,
        )
        return {"status": "STARTED", "message": "Sincronización iniciada en segundo plano con protección Anti-Ban."}

    @router.post("/claims/manual")
    def trigger_manual_redeem(payload: ManualRedeemInput, background_tasks: BackgroundTasks):
        if claim_service.is_running:
            raise HTTPException(status_code=409, detail="Ya hay un proceso de canje en ejecución.")
        if not payload.codes:
            raise HTTPException(status_code=400, detail="Debes enviar al menos un código.")
        background_tasks.add_task(claim_service.redeem_manual_codes, raw_codes=payload.codes)
        return {"status": "STARTED", "message": "Canje manual iniciado con protección Anti-Ban."}

    @router.get("/accounts")
    def list_accounts():
        return [asdict(a) for a in account_service.list_accounts(only_active=False)]

    @router.post("/accounts")
    def upsert_account(payload: AccountInput):
        try:
            acc = account_service.upsert_account(
                pid=payload.pid,
                alias=payload.alias,
                lang_cd=payload.lang_cd,
                is_active=payload.is_active,
            )
            return asdict(acc)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.patch("/accounts/{pid}")
    def toggle_account(pid: str, payload: ToggleAccountInput):
        updated = account_service.set_account_active(pid, payload.is_active)
        if not updated:
            raise HTTPException(status_code=404, detail="Cuenta no encontrada.")
        return {"pid": pid.upper(), "is_active": payload.is_active}

    @router.delete("/accounts/{pid}")
    def delete_account(pid: str):
        deleted = account_service.remove_account(pid)
        if not deleted:
            raise HTTPException(status_code=404, detail="Cuenta no encontrada.")
        return {"deleted": True, "pid": pid.upper()}

    @router.post("/scheduler")
    def configure_scheduler(payload: SchedulerInput):
        if payload.enabled:
            scheduler_service.start(interval_hours=payload.interval_hours)
        else:
            scheduler_service.stop()
        return {
            "enabled": scheduler_service.enabled,
            "interval_hours": scheduler_service.interval_hours,
            "next_run_at": scheduler_service.next_run_at,
        }

    app.include_router(router)
    return app
