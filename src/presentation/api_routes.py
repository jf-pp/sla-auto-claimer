from dataclasses import asdict
import os
from typing import Dict, List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from src.application.account_service import AccountService
from src.application.auth_service import AuthService
from src.application.claim_service import AutoClaimService
from src.application.scheduler_service import SchedulerService
from src.domain.entities import ActorContext
from src.domain.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from src.domain.rbac import Permission
from src.domain.translations import ResponseTranslator


SESSION_COOKIE_NAME = "sla_session"


class LoginInput(BaseModel):
    username: str
    password: str


class ChangePasswordInput(BaseModel):
    current_password: str
    new_password: str


class CreateUserInput(BaseModel):
    username: str
    password: str
    role: str = "PLAYER"


class UpdateUserRoleInput(BaseModel):
    role: str


class ToggleUserInput(BaseModel):
    is_active: bool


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
    auth_service: Optional[AuthService] = None,
    auth_enabled: bool = False,
) -> FastAPI:
    """Crea la aplicación FastAPI (Capa de Presentación) con RBAC configurable (SLA_AUTH_ENABLED)."""
    app = FastAPI(
        title="SLA Auto-Claimer API & Dashboard",
        description="Sistema automatizado Anti-Ban por capas con RBAC (ADMIN/PLAYER) para Solo Leveling: ARISE",
        version="1.2.0",
    )

    base_web_dir = os.path.join(os.path.dirname(__file__), "web")
    static_dir = os.path.join(base_web_dir, "static")
    template_path = os.path.join(base_web_dir, "templates", "index.html")

    if os.path.isdir(static_dir):
        app.mount("/static", StaticFiles(directory=static_dir), name="static")

    def _extract_token(request: Request) -> Optional[str]:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            return auth_header[7:].strip()
        cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
        return cookie_token.strip() if cookie_token else None

    def get_current_actor(request: Request) -> ActorContext:
        if not auth_enabled or auth_service is None:
            if auth_service is not None:
                return auth_service.get_default_local_admin_actor()
            return ActorContext.system_admin()

        token = _extract_token(request)
        if not token:
            raise HTTPException(status_code=401, detail="Inicio de sesión requerido.")
        actor = auth_service.resolve_actor_from_token(token)
        if not actor:
            raise HTTPException(status_code=401, detail="Sesión expirada o token inválido.")
        return actor

    def require_permission(perm: Permission):
        def _dep(actor: ActorContext = Depends(get_current_actor)) -> ActorContext:
            if not actor.has_permission(perm):
                raise HTTPException(
                    status_code=403,
                    detail=f"Acceso denegado: tu rol ({actor.role.value}) no tiene el permiso '{perm.value}'.",
                )
            return actor

        return _dep

    router = APIRouter(prefix="/api")

    @app.get("/", response_class=HTMLResponse)
    def serve_dashboard():
        if os.path.isfile(template_path):
            return FileResponse(template_path)
        return HTMLResponse("<h1>Dashboard template not found</h1>", status_code=404)

    # --- Endpoints de Autenticación y Perfil ---
    @router.get("/auth/me")
    def get_auth_status(request: Request):
        if not auth_enabled or auth_service is None:
            actor = (
                auth_service.get_default_local_admin_actor()
                if auth_service is not None
                else ActorContext.system_admin()
            )
            return {
                "auth_enabled": False,
                "authenticated": True,
                "user": {"id": actor.user_id, "username": actor.username, "role": actor.role.value},
                "permissions": sorted(p.value for p in actor.permissions),
            }

        token = _extract_token(request)
        actor = auth_service.resolve_actor_from_token(token) if token else None
        if not actor:
            return {
                "auth_enabled": True,
                "authenticated": False,
                "user": None,
                "permissions": [],
            }
        return {
            "auth_enabled": True,
            "authenticated": True,
            "user": {"id": actor.user_id, "username": actor.username, "role": actor.role.value},
            "permissions": sorted(p.value for p in actor.permissions),
        }

    @router.post("/auth/login")
    def login(payload: LoginInput, response: Response):
        if auth_service is None:
            raise HTTPException(status_code=501, detail="Servicio de autenticación no configurado.")
        try:
            result = auth_service.login(payload.username, payload.password)
        except AuthenticationError as exc:
            raise HTTPException(status_code=401, detail=str(exc))

        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=result["token"],
            httponly=True,
            samesite="lax",
            max_age=auth_service.token_ttl_seconds,
        )
        return result

    @router.post("/auth/logout")
    def logout(response: Response):
        response.delete_cookie(key=SESSION_COOKIE_NAME, samesite="lax")
        return {"status": "LOGGED_OUT"}

    @router.post("/auth/password")
    def change_own_password(
        payload: ChangePasswordInput,
        actor: ActorContext = Depends(get_current_actor),
    ):
        if auth_service is None:
            raise HTTPException(status_code=501, detail="Servicio de autenticación no configurado.")
        try:
            auth_service.change_own_password(actor, payload.current_password, payload.new_password)
            return {"status": "UPDATED", "message": "Contraseña actualizada correctamente."}
        except AuthenticationError as exc:
            raise HTTPException(status_code=401, detail=str(exc))
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    # --- Endpoints de Administración de Usuarios y Auditoría (Solo ADMIN) ---
    @router.get("/users")
    def list_users(actor: ActorContext = Depends(require_permission(Permission.USERS_MANAGE))):
        if auth_service is None:
            return []
        return auth_service.list_users(actor)

    @router.post("/users")
    def create_user(
        payload: CreateUserInput,
        actor: ActorContext = Depends(require_permission(Permission.USERS_MANAGE)),
    ):
        if auth_service is None:
            raise HTTPException(status_code=501, detail="Servicio de autenticación no configurado.")
        try:
            return auth_service.create_user(actor, payload.username, payload.password, payload.role)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except ConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.patch("/users/{user_id}/role")
    def update_user_role(
        user_id: int,
        payload: UpdateUserRoleInput,
        actor: ActorContext = Depends(require_permission(Permission.USERS_MANAGE)),
    ):
        if auth_service is None:
            raise HTTPException(status_code=501, detail="Servicio de autenticación no configurado.")
        try:
            return auth_service.update_user_role(actor, user_id, payload.role)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.patch("/users/{user_id}/toggle")
    def toggle_user(
        user_id: int,
        payload: ToggleUserInput,
        actor: ActorContext = Depends(require_permission(Permission.USERS_MANAGE)),
    ):
        if auth_service is None:
            raise HTTPException(status_code=501, detail="Servicio de autenticación no configurado.")
        try:
            return auth_service.toggle_user(actor, user_id, payload.is_active)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.get("/audit")
    def get_audit_logs(
        limit: int = Query(default=50, ge=1, le=200),
        actor: ActorContext = Depends(require_permission(Permission.AUDIT_READ)),
    ):
        if auth_service is None:
            return []
        return [asdict(entry) for entry in auth_service.list_audit_logs(actor, limit=limit)]

    # --- Dashboard, Historial y Sugerencias (Aislados por propietario para PLAYER) ---
    @router.get("/dashboard")
    def get_dashboard_data(
        account_pid: Optional[str] = Query(default=None),
        q: Optional[str] = Query(default=None),
        status: Optional[str] = Query(default=None),
        actor: ActorContext = Depends(require_permission(Permission.DASHBOARD_READ)),
    ):
        summary = claim_service.get_dashboard_summary(
            account_pid=account_pid,
            search_query=q,
            status_filter=status,
            actor=actor,
        )
        return {
            "auth_enabled": auth_enabled,
            "current_user": {"id": actor.user_id, "username": actor.username, "role": actor.role.value},
            "permissions": sorted(p.value for p in actor.permissions),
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
        actor: ActorContext = Depends(require_permission(Permission.HISTORY_READ)),
    ):
        rows = claim_service.search_history(
            query=q,
            account_pid=account_pid,
            status=status,
            limit=limit,
            actor=actor,
        )
        return {"count": len(rows), "history": [asdict(r) for r in rows]}

    @router.get("/history/suggestions")
    def suggest_history_codes(
        q: str = Query(default=""),
        account_pid: Optional[str] = Query(default=None),
        limit: int = Query(default=10, ge=1, le=30),
        actor: ActorContext = Depends(require_permission(Permission.HISTORY_READ)),
    ):
        suggestions = claim_service.suggest_codes(
            query=q,
            account_pid=account_pid,
            limit=limit,
            actor=actor,
        )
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
        actor: ActorContext = Depends(require_permission(Permission.DASHBOARD_READ)),
    ):
        videos = claim_service.list_recent_videos(limit=limit, force_refresh=refresh, actor=actor)
        return {"count": len(videos), "videos": videos}

    @router.get("/youtube/preview")
    def preview_youtube_video(
        video_id: Optional[str] = Query(default=None),
        actor: ActorContext = Depends(require_permission(Permission.DASHBOARD_READ)),
    ):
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
    def trigger_youtube_sync(
        payload: SyncInput,
        background_tasks: BackgroundTasks,
        actor: ActorContext = Depends(require_permission(Permission.CLAIMS_EXECUTE)),
    ):
        if claim_service.is_running:
            raise HTTPException(status_code=409, detail="Ya hay un proceso de búsqueda y canje en ejecución.")
        background_tasks.add_task(
            claim_service.sync_and_claim_from_youtube,
            force_recheck_video=payload.force_recheck_video,
            video_id_or_url=payload.video_id,
            actor=actor,
        )
        msg = (
            f"Análisis y canje iniciado para el video seleccionado ({payload.video_id})."
            if payload.video_id
            else "Sincronización iniciada en segundo plano con protección Anti-Ban."
        )
        return {"status": "STARTED", "message": msg}

    @router.post("/claims/manual")
    def trigger_manual_redeem(
        payload: ManualRedeemInput,
        background_tasks: BackgroundTasks,
        actor: ActorContext = Depends(require_permission(Permission.CLAIMS_EXECUTE)),
    ):
        if claim_service.is_running:
            raise HTTPException(status_code=409, detail="Ya hay un proceso de canje en ejecución.")
        if not payload.codes:
            raise HTTPException(status_code=400, detail="Debes enviar al menos un código.")
        background_tasks.add_task(claim_service.redeem_manual_codes, raw_codes=payload.codes, actor=actor)
        return {"status": "STARTED", "message": "Canje manual iniciado con protección Anti-Ban."}

    # --- Endpoints Avanzados de Gestión de Cuentas de Jugadores ---
    @router.get("/accounts")
    def list_accounts(actor: ActorContext = Depends(require_permission(Permission.ACCOUNTS_READ))):
        return [asdict(s) for s in account_service.list_account_summaries(actor=actor)]

    @router.get("/accounts/export")
    def export_accounts(actor: ActorContext = Depends(require_permission(Permission.ACCOUNTS_EXPORT))):
        return account_service.export_accounts_payload(actor=actor)

    @router.post("/accounts/import")
    def import_accounts(
        payload: AccountsImportInput,
        actor: ActorContext = Depends(require_permission(Permission.ACCOUNTS_WRITE)),
    ):
        return account_service.import_accounts_payload(payload.accounts, actor=actor)

    @router.post("/accounts")
    def upsert_account(
        payload: AccountInput,
        actor: ActorContext = Depends(require_permission(Permission.ACCOUNTS_WRITE)),
    ):
        try:
            acc = account_service.upsert_account(
                pid=payload.pid,
                alias=payload.alias,
                lang_cd=payload.lang_cd,
                is_active=payload.is_active,
                notes=payload.notes,
                actor=actor,
            )
            return asdict(acc)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.put("/accounts/{account_id}")
    def update_account_by_id(
        account_id: int,
        payload: AccountInput,
        actor: ActorContext = Depends(require_permission(Permission.ACCOUNTS_WRITE)),
    ):
        try:
            acc = account_service.update_account(
                account_id=account_id,
                pid=payload.pid,
                alias=payload.alias,
                lang_cd=payload.lang_cd,
                is_active=payload.is_active,
                notes=payload.notes,
                actor=actor,
            )
            return asdict(acc)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.patch("/accounts/{pid}")
    def toggle_account(
        pid: str,
        payload: ToggleAccountInput,
        actor: ActorContext = Depends(require_permission(Permission.ACCOUNTS_WRITE)),
    ):
        try:
            updated = account_service.set_account_active(pid, payload.is_active, actor=actor)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        if not updated:
            raise HTTPException(status_code=404, detail="Cuenta no encontrada.")
        return {"pid": pid.upper(), "is_active": payload.is_active}

    @router.post("/accounts/{pid}/reset-errors")
    def reset_account_errors(
        pid: str,
        actor: ActorContext = Depends(require_permission(Permission.ACCOUNTS_WRITE)),
    ):
        try:
            cleared = account_service.reset_account_errors(pid, actor=actor)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        return {"pid": pid.upper(), "cleared_records": cleared}

    @router.post("/accounts/{pid}/catch-up")
    def catch_up_account(
        pid: str,
        background_tasks: BackgroundTasks,
        actor: ActorContext = Depends(require_permission(Permission.CLAIMS_EXECUTE)),
    ):
        if claim_service.is_running:
            raise HTTPException(status_code=409, detail="Ya hay un proceso de canje en ejecución.")
        accounts = account_service.list_accounts(only_active=False, actor=actor)
        target = next((a for a in accounts if a.pid == pid.strip().upper()), None)
        if not target:
            raise HTTPException(status_code=404, detail="Cuenta no encontrada o sin permiso de acceso.")
        if not target.is_active:
            raise HTTPException(status_code=400, detail="La cuenta está pausada. Actívala antes de ponerla al día.")
        background_tasks.add_task(
            claim_service.catch_up_account_with_known_codes,
            account_pid=target.pid,
            actor=actor,
        )
        return {
            "status": "STARTED",
            "pid": target.pid,
            "message": f"Puesta al día iniciada para {target.alias} con protección Anti-Ban.",
        }

    @router.delete("/accounts/{pid}")
    def delete_account(
        pid: str,
        delete_history: bool = Query(default=False),
        actor: ActorContext = Depends(require_permission(Permission.ACCOUNTS_DELETE)),
    ):
        try:
            deleted = account_service.remove_account(pid, delete_history=delete_history, actor=actor)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        if not deleted:
            raise HTTPException(status_code=404, detail="Cuenta no encontrada.")
        return {"deleted": True, "pid": pid.upper(), "deleted_history": delete_history}

    @router.post("/scheduler")
    def configure_scheduler(
        payload: SchedulerInput,
        actor: ActorContext = Depends(require_permission(Permission.SCHEDULER_MANAGE)),
    ):
        if payload.enabled:
            scheduler_service.start(interval_hours=payload.interval_hours)
        else:
            scheduler_service.stop()
        if auth_service is not None:
            auth_service.record_audit(
                actor,
                action="SCHEDULER_CONFIG",
                target="auto_scheduler",
                detail=f"enabled={payload.enabled}, interval_hours={scheduler_service.interval_hours}",
            )
        return {
            "enabled": scheduler_service.enabled,
            "interval_hours": scheduler_service.interval_hours,
            "next_run_at": scheduler_service.next_run_at,
        }

    app.include_router(router)
    return app
