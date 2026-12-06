from dataclasses import asdict
import os
from typing import Dict, List, Optional
from fastapi import APIRouter, BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from src.application.account_service import AccountService
from src.application.claim_service import AutoClaimService
from src.application.scheduler_service import SchedulerService
from src.domain.translations import ResponseTranslator


class AccountInput(BaseModel):
    pid: str
    alias: str = "Cuenta Principal"
    lang_cd: str = "ES_ES"
    is_active: bool = True
    notes: str = ""


class ToggleAccountInput(BaseModel):
    is_active: bool


class AccountsImportInput(BaseModel):
    accounts: List[Dict]


class ManualRedeemInput(BaseModel):
    codes: List[str]


class SyncInput(BaseModel):
    force_recheck_video: bool = False
    video_id: Optional[str] = None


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
        version="1.1.0",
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
    def get_dashboard_data(
        account_pid: Optional[str] = Query(default=None),
        q: Optional[str] = Query(default=None),
        status: Optional[str] = Query(default=None),
    ):
        summary = claim_service.get_dashboard_summary(
            account_pid=account_pid,
            search_query=q,
            status_filter=status,
        )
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
            "account_summaries": [asdict(s) for s in summary["account_summaries"]],
            "history": [asdict(h) for h in summary["history"]],
            "live_logs": summary["live_logs"],
            "translations": ResponseTranslator.get_frontend_dictionary(),
        }

    @router.get("/history/search")
    def search_claim_history(
        q: Optional[str] = Query(default=None),
        account_pid: Optional[str] = Query(default=None),
        status: Optional[str] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ):
        rows = claim_service.search_history(
            query=q,
            account_pid=account_pid,
            status=status,
            limit=limit,
        )
        return {"count": len(rows), "history": [asdict(r) for r in rows]}

    @router.get("/history/suggestions")
    def suggest_history_codes(
        q: str = Query(default=""),
        account_pid: Optional[str] = Query(default=None),
        limit: int = Query(default=10, ge=1, le=30),
    ):
        suggestions = claim_service.suggest_codes(query=q, account_pid=account_pid, limit=limit)
        return {
            "query": q.strip().upper(),
            "suggestions": [asdict(s) for s in suggestions],
        }

    @router.get("/translations")
    def get_translations():
        return ResponseTranslator.get_frontend_dictionary()

    @router.get("/youtube/videos")
    def list_recent_youtube_videos(
        limit: int = Query(default=15, ge=1, le=15),
        refresh: bool = Query(default=False),
    ):
        videos = claim_service.list_recent_videos(limit=limit, force_refresh=refresh)
        return {"count": len(videos), "videos": videos}

    @router.get("/youtube/preview")
    def preview_youtube_video(video_id: Optional[str] = Query(default=None)):
        video = claim_service.preview_video(video_ref=video_id)
        if not video:
            detail = (
                f"No se pudo consultar el video '{video_id}'. Verifica el ID o URL de YouTube."
                if video_id
                else "No se pudo consultar el último video de @NomidorLeveling."
            )
            raise HTTPException(status_code=502, detail=detail)
        return asdict(video)

    @router.post("/claims/sync")
    def trigger_youtube_sync(payload: SyncInput, background_tasks: BackgroundTasks):
        if claim_service.is_running:
            raise HTTPException(status_code=409, detail="Ya hay un proceso de búsqueda y canje en ejecución.")
        background_tasks.add_task(
            claim_service.sync_and_claim_from_youtube,
            force_recheck_video=payload.force_recheck_video,
            video_id_or_url=payload.video_id,
        )
        msg = (
            f"Análisis y canje iniciado para el video seleccionado ({payload.video_id})."
            if payload.video_id
            else "Sincronización iniciada en segundo plano con protección Anti-Ban."
        )
        return {"status": "STARTED", "message": msg}

    @router.post("/claims/manual")
    def trigger_manual_redeem(payload: ManualRedeemInput, background_tasks: BackgroundTasks):
        if claim_service.is_running:
            raise HTTPException(status_code=409, detail="Ya hay un proceso de canje en ejecución.")
        if not payload.codes:
            raise HTTPException(status_code=400, detail="Debes enviar al menos un código.")
        background_tasks.add_task(claim_service.redeem_manual_codes, raw_codes=payload.codes)
        return {"status": "STARTED", "message": "Canje manual iniciado con protección Anti-Ban."}

    # --- Endpoints Avanzados de Gestión de Cuentas de Jugadores ---
    @router.get("/accounts")
    def list_accounts():
        return [asdict(s) for s in account_service.list_account_summaries()]

    @router.get("/accounts/export")
    def export_accounts():
        return account_service.export_accounts_payload()

    @router.post("/accounts/import")
    def import_accounts(payload: AccountsImportInput):
        result = account_service.import_accounts_payload(payload.accounts)
        return result

    @router.post("/accounts")
    def upsert_account(payload: AccountInput):
        try:
            acc = account_service.upsert_account(
                pid=payload.pid,
                alias=payload.alias,
                lang_cd=payload.lang_cd,
                is_active=payload.is_active,
                notes=payload.notes,
            )
            return asdict(acc)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.put("/accounts/{account_id}")
    def update_account_by_id(account_id: int, payload: AccountInput):
        try:
            acc = account_service.update_account(
                account_id=account_id,
                pid=payload.pid,
                alias=payload.alias,
                lang_cd=payload.lang_cd,
                is_active=payload.is_active,
                notes=payload.notes,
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

    @router.post("/accounts/{pid}/reset-errors")
    def reset_account_errors(pid: str):
        cleared = account_service.reset_account_errors(pid)
        return {"pid": pid.upper(), "cleared_records": cleared}

    @router.post("/accounts/{pid}/catch-up")
    def catch_up_account(pid: str, background_tasks: BackgroundTasks):
        if claim_service.is_running:
            raise HTTPException(status_code=409, detail="Ya hay un proceso de canje en ejecución.")
        accounts = account_service.list_accounts(only_active=False)
        target = next((a for a in accounts if a.pid == pid.strip().upper()), None)
        if not target:
            raise HTTPException(status_code=404, detail="Cuenta no encontrada.")
        if not target.is_active:
            raise HTTPException(status_code=400, detail="La cuenta está pausada. Actívala antes de ponerla al día.")
        background_tasks.add_task(claim_service.catch_up_account_with_known_codes, account_pid=target.pid)
        return {
            "status": "STARTED",
            "pid": target.pid,
            "message": f"Puesta al día iniciada para {target.alias} con protección Anti-Ban.",
        }

    @router.delete("/accounts/{pid}")
    def delete_account(pid: str, delete_history: bool = Query(default=False)):
        deleted = account_service.remove_account(pid, delete_history=delete_history)
        if not deleted:
            raise HTTPException(status_code=404, detail="Cuenta no encontrada.")
        return {"deleted": True, "pid": pid.upper(), "deleted_history": delete_history}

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
