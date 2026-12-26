from dataclasses import asdict, dataclass, field
from datetime import datetime
import random
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple
from src.application.audit_helper import record_audit_entry
from src.domain.code_extractor import CodeExtractor
from src.domain.entities import (
    ActorContext,
    ClaimRecord,
    ClaimStatus,
    CodeSuggestion,
    PlayerAccount,
    VideoMetadata,
)
from src.domain.exceptions import AuthorizationError
from src.domain.ports import ICouponRedeemer, IStorageRepository, IVideoProvider
from src.domain.rbac import Permission


@dataclass
class RunReport:
    """Resumen devuelto tras ejecutar una sincronización o canje manual."""
    started_at: str
    finished_at: str = ""
    video: Optional[VideoMetadata] = None
    video_was_cached: bool = False
    extracted_codes: List[str] = field(default_factory=list)
    claims_executed: List[ClaimRecord] = field(default_factory=list)
    skipped_count: int = 0
    circuit_breaker_tripped: bool = False
    logs: List[str] = field(default_factory=list)


class AutoClaimService:
    """Caso de Uso Principal (Capa de Aplicación).
    Orquesta la consulta al canal @NomidorLeveling, el extracción de códigos con filtro anti-basura,
    la deduplicación local en SQLite y el canje en Netmarble con Triple Jitter y Circuit Breaker.

    Totalmente desacoplado de la interfaz (puede ser consumido por CLI, API REST o Web UI).
    """

    def __init__(
        self,
        repo: IStorageRepository,
        video_provider: IVideoProvider,
        coupon_redeemer: ICouponRedeemer,
        code_delay_range: Tuple[float, float] = (9.0, 17.5),
        account_delay_range: Tuple[float, float] = (25.0, 45.0),
    ) -> None:
        self.repo = repo
        self.video_provider = video_provider
        self.coupon_redeemer = coupon_redeemer
        self.code_delay_range = code_delay_range
        self.account_delay_range = account_delay_range

        self._lock = threading.Lock()
        self.is_running: bool = False
        self.current_status_message: str = "Listo (En espera)"
        self.live_logs: List[Tuple[Optional[int], str]] = []
        self.circuit_breaker_active: bool = False
        self.last_run_report: Optional[RunReport] = None
        self._recent_videos_cache: List[VideoMetadata] = []
        self._recent_videos_fetched_at: float = 0.0

    @staticmethod
    def _resolve_actor(actor: Optional[ActorContext]) -> ActorContext:
        return actor if actor is not None else ActorContext.system_admin()

    def _audit(self, actor: ActorContext, action: str, target: str = "", detail: str = "") -> None:
        record_audit_entry(self.repo, actor, action=action, target=target, detail=detail)

    def _emit_log(
        self,
        msg: str,
        report: Optional[RunReport] = None,
        callback: Optional[Callable[[str], None]] = None,
        owner_user_id: Optional[int] = None,
    ) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        formatted = f"[{timestamp}] {msg}"
        self.current_status_message = msg
        self.live_logs.append((owner_user_id, formatted))
        if len(self.live_logs) > 200:
            self.live_logs = self.live_logs[-200:]
        if report is not None:
            report.logs.append(formatted)
        if callback:
            callback(formatted)

    def preview_latest_video(self) -> Optional[VideoMetadata]:
        """Obtiene el último video de @NomidorLeveling y extrae sus códigos sin enviar nada a Netmarble."""
        video = self.video_provider.get_latest_video()
        if not video:
            return self.repo.get_last_processed_video()
        video.extracted_codes, video.review_candidates = CodeExtractor.analyze_description(video.description)
        return video

    def preview_video(self, video_ref: Optional[str] = None) -> Optional[VideoMetadata]:
        """Obtiene y analiza un video específico (por ID o URL) o el último video sin enviar nada a Netmarble."""
        if not video_ref or not video_ref.strip():
            return self.preview_latest_video()
        video = self.video_provider.get_video_by_id_or_url(video_ref.strip())
        if not video:
            return None
        video.extracted_codes, video.review_candidates = CodeExtractor.analyze_description(video.description)
        return video

    def list_recent_videos(
        self,
        limit: int = 15,
        force_refresh: bool = False,
        actor: Optional[ActorContext] = None,
    ) -> List[Dict]:
        """Lista los videos recientes del canal con sus códigos extraídos y estado de procesamiento,
        acotando los códigos pendientes a las cuentas del usuario autenticado (o todas si es ADMIN).
        """
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.DASHBOARD_READ)

        now = time.time()
        cache_valid = (
            not force_refresh
            and len(self._recent_videos_cache) > 0
            and (now - self._recent_videos_fetched_at) < 300.0
        )

        if not cache_valid:
            fetched = self.video_provider.get_recent_videos(limit=limit)
            for v in fetched:
                v.extracted_codes, v.review_candidates = CodeExtractor.analyze_description(v.description)
            if fetched:
                self._recent_videos_cache = fetched
                self._recent_videos_fetched_at = now

        videos = self._recent_videos_cache[:limit]
        owner_id = None if resolved.is_admin else resolved.user_id
        active_accounts = self.repo.get_accounts(only_active=True, owner_user_id=owner_id)

        enriched: List[Dict] = []
        for v in videos:
            is_processed = self.repo.is_video_processed(v.video_id)
            pending_count = 0
            if v.extracted_codes and active_accounts:
                for code in v.extracted_codes:
                    if self.repo.is_code_globally_dead(code):
                        continue
                    if any(not self.repo.has_account_tried_code(acc.pid, code) for acc in active_accounts):
                        pending_count += 1

            enriched.append(
                {
                    "video_id": v.video_id,
                    "title": v.title,
                    "published_at": v.published_at,
                    "video_url": v.video_url,
                    "channel_name": v.channel_name,
                    "extracted_codes": v.extracted_codes,
                    "codes_count": len(v.extracted_codes),
                    "pending_codes_count": pending_count,
                    "review_candidates": [asdict(c) for c in v.review_candidates],
                    "review_candidates_count": len(v.review_candidates),
                    "is_processed": is_processed,
                }
            )
        return enriched

    def sync_and_claim_from_youtube(
        self,
        force_recheck_video: bool = False,
        video_id_or_url: Optional[str] = None,
        on_log: Optional[Callable[[str], None]] = None,
        actor: Optional[ActorContext] = None,
    ) -> RunReport:
        """Flujo completo:
        1. Verifica permiso CLAIMS_EXECUTE y acota cuentas por propietario (ADMIN=todas, PLAYER=propias).
        2. Consulta el video seleccionado (por ID/URL) o el último video de @NomidorLeveling.
        3. Verifica caché de video_id, extrae códigos y ejecuta el canje protegido.
        """
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.CLAIMS_EXECUTE)
        owner_id = None if resolved.is_admin else resolved.user_id

        if not self._lock.acquire(blocking=False):
            report = RunReport(started_at=datetime.now().isoformat())
            self._emit_log("Ya hay un proceso de canje en ejecución.", report, on_log, owner_user_id=resolved.user_id)
            report.finished_at = datetime.now().isoformat()
            return report

        self.is_running = True
        report = RunReport(started_at=datetime.now().isoformat())
        try:
            self._audit(resolved, "CLAIMS_SYNC", target=video_id_or_url or "LATEST", detail=f"force={force_recheck_video}")
            target_ref = (video_id_or_url or "").strip()
            if target_ref:
                self._emit_log(
                    f"Consultando video seleccionado '{target_ref}' (Modo Anti-Ban RSS/Metadata)...",
                    report,
                    on_log,
                    owner_user_id=resolved.user_id,
                )
                video = self.video_provider.get_video_by_id_or_url(target_ref)
                if not video:
                    self._emit_log(
                        f"No se pudo obtener el video '{target_ref}' de YouTube. Verifica el ID o la URL.",
                        report,
                        on_log,
                        owner_user_id=resolved.user_id,
                    )
                    report.finished_at = datetime.now().isoformat()
                    self.last_run_report = report
                    return report
            else:
                self._emit_log(
                    "Consultando último video de @NomidorLeveling (Modo Anti-Ban RSS/Metadata)...",
                    report,
                    on_log,
                    owner_user_id=resolved.user_id,
                )
                video = self.video_provider.get_latest_video()
                if not video:
                    self._emit_log(
                        "No se pudo obtener el último video de YouTube. Revisa tu conexión.",
                        report,
                        on_log,
                        owner_user_id=resolved.user_id,
                    )
                    report.finished_at = datetime.now().isoformat()
                    self.last_run_report = report
                    return report

            video.extracted_codes, video.review_candidates = CodeExtractor.analyze_description(video.description)
            report.video = video
            report.extracted_codes = video.extracted_codes

            label_prefix = "Video seleccionado" if target_ref else "Último video detectado"
            self._emit_log(
                f"{label_prefix}: '{video.title}' (ID: {video.video_id}) -> "
                f"{len(video.extracted_codes)} código(s) encontrado(s): {', '.join(video.extracted_codes) or 'Ninguno'}",
                report,
                on_log,
                owner_user_id=resolved.user_id,
            )
            if video.review_candidates:
                self._emit_log(
                    f"Detectado(s) {len(video.review_candidates)} posible(s) código(s) para revisión manual "
                    f"en el panel (no enviados automáticamente a Netmarble): "
                    f"{', '.join(c.code for c in video.review_candidates)}",
                    report,
                    on_log,
                    owner_user_id=resolved.user_id,
                )

            accounts = self.repo.get_accounts(only_active=True, owner_user_id=owner_id)
            if not accounts:
                self._emit_log(
                    "No hay cuentas activas configuradas para reclamar.",
                    report,
                    on_log,
                    owner_user_id=resolved.user_id,
                )
                report.finished_at = datetime.now().isoformat()
                self.last_run_report = report
                return report

            # Verificar si el video ya fue procesado y si todas las cuentas activas del actor ya probaron los códigos
            if not force_recheck_video and self.repo.is_video_processed(video.video_id):
                all_accounts_up_to_date = all(
                    self.repo.has_account_tried_code(acc.pid, code) or self.repo.is_code_globally_dead(code)
                    for acc in accounts
                    for code in video.extracted_codes
                )
                if all_accounts_up_to_date:
                    report.video_was_cached = True
                    report.skipped_count = len(video.extracted_codes) * len(accounts)
                    self._emit_log(
                        f"El video '{video.video_id}' ya fue procesado anteriormente y no tiene códigos pendientes. "
                        "0 peticiones enviadas a Netmarble (Protección Anti-Ban).",
                        report,
                        on_log,
                        owner_user_id=resolved.user_id,
                    )
                    report.finished_at = datetime.now().isoformat()
                    self.last_run_report = report
                    return report

            # Guardar el video como visto en SQLite
            self.repo.save_processed_video(video)

            if not video.extracted_codes:
                self._emit_log(
                    "El video seleccionado no contiene códigos de canje en la descripción.",
                    report,
                    on_log,
                    owner_user_id=resolved.user_id,
                )
                report.finished_at = datetime.now().isoformat()
                self.last_run_report = report
                return report

            self._process_codes_for_accounts(
                codes=video.extracted_codes,
                accounts=accounts,
                source_video_id=video.video_id,
                report=report,
                on_log=on_log,
                log_owner_id=resolved.user_id,
            )

            report.finished_at = datetime.now().isoformat()
            self.last_run_report = report
            self._emit_log("Proceso finalizado.", report, on_log, owner_user_id=resolved.user_id)
            return report
        finally:
            self.is_running = False
            self._lock.release()

    def redeem_manual_codes(
        self,
        raw_codes: List[str],
        on_log: Optional[Callable[[str], None]] = None,
        actor: Optional[ActorContext] = None,
    ) -> RunReport:
        """Permite reclamar uno o varios códigos manualmente en las cuentas activas del actor."""
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.CLAIMS_EXECUTE)
        owner_id = None if resolved.is_admin else resolved.user_id

        if not self._lock.acquire(blocking=False):
            report = RunReport(started_at=datetime.now().isoformat())
            self._emit_log("Ya hay un proceso de canje en ejecución.", report, on_log, owner_user_id=resolved.user_id)
            report.finished_at = datetime.now().isoformat()
            return report

        self.is_running = True
        report = RunReport(started_at=datetime.now().isoformat())
        try:
            valid_codes: List[str] = []
            for raw in raw_codes:
                clean = raw.strip().upper()
                if CodeExtractor.is_valid_coupon_format(clean, strict=False, allow_hyphen=True):
                    if clean not in valid_codes:
                        valid_codes.append(clean)
                else:
                    self._emit_log(
                        f"Código '{clean}' descartado por filtro de seguridad (formato inválido o palabra reservada).",
                        report,
                        on_log,
                        owner_user_id=resolved.user_id,
                    )

            report.extracted_codes = valid_codes
            if not valid_codes:
                self._emit_log(
                    "No hay códigos manuales con formato válido para procesar.",
                    report,
                    on_log,
                    owner_user_id=resolved.user_id,
                )
                report.finished_at = datetime.now().isoformat()
                self.last_run_report = report
                return report

            accounts = self.repo.get_accounts(only_active=True, owner_user_id=owner_id)
            if not accounts:
                self._emit_log(
                    "No hay cuentas activas configuradas.",
                    report,
                    on_log,
                    owner_user_id=resolved.user_id,
                )
                report.finished_at = datetime.now().isoformat()
                self.last_run_report = report
                return report

            self._audit(resolved, "CLAIMS_MANUAL", target=",".join(valid_codes), detail=f"accounts={len(accounts)}")
            self._process_codes_for_accounts(
                codes=valid_codes,
                accounts=accounts,
                source_video_id="MANUAL",
                report=report,
                on_log=on_log,
                log_owner_id=resolved.user_id,
            )
            report.finished_at = datetime.now().isoformat()
            self.last_run_report = report
            self._emit_log("Canje manual finalizado.", report, on_log, owner_user_id=resolved.user_id)
            return report
        finally:
            self.is_running = False
            self._lock.release()

    def _process_codes_for_accounts(
        self,
        codes: List[str],
        accounts: List[PlayerAccount],
        source_video_id: str,
        report: RunReport,
        on_log: Optional[Callable[[str], None]] = None,
        log_owner_id: Optional[int] = None,
    ) -> None:
        """Núcleo Anti-Baneo:
        - Filtra códigos ya probados por ese PID o códigos globalmente muertos (EXPIRED / INVALID).
        - Reinicia cookies al cambiar de cuenta.
        - Aplica Jitter humano entre códigos (9.0 - 17.5s) y entre cuentas (25.0 - 45.0s).
        - Aborta inmediatamente si salta el Circuit Breaker.
        """
        self.circuit_breaker_active = False

        for acc_idx, account in enumerate(accounts):
            # Filtrar qué códigos realmente necesitan enviarse para esta cuenta
            pending_codes: List[str] = []
            for code in codes:
                if self.repo.has_account_tried_code(account.pid, code):
                    report.skipped_count += 1
                    self._emit_log(
                        f"[{account.alias}] Código {code} omitido (ya registrado en base de datos local).",
                        report,
                        on_log,
                        owner_user_id=log_owner_id,
                    )
                    continue
                if self.repo.is_code_globally_dead(code):
                    report.skipped_count += 1
                    self._emit_log(
                        f"[{account.alias}] Código {code} omitido (marcado globalmente como Expirado/Inválido).",
                        report,
                        on_log,
                        owner_user_id=log_owner_id,
                    )
                    continue
                pending_codes.append(code)

            if not pending_codes:
                self._emit_log(
                    f"[{account.alias}] Todos los códigos están al día. 0 peticiones enviadas.",
                    report,
                    on_log,
                    owner_user_id=log_owner_id,
                )
                continue

            # Si cambiamos a una segunda/tercera cuenta y efectivamente va a hacer peticiones:
            if acc_idx > 0 and len(report.claims_executed) > 0:
                if self.account_delay_range[1] > 0:
                    acc_wait = random.uniform(self.account_delay_range[0], self.account_delay_range[1])
                    self._emit_log(
                        f"Pausa Anti-Ban de cambio de cuenta ({acc_wait:.1f}s) y limpieza de cookies de sesión...",
                        report,
                        on_log,
                        owner_user_id=log_owner_id,
                    )
                    time.sleep(acc_wait)
                self.coupon_redeemer.reset_session()

            for code_idx, code in enumerate(pending_codes):
                # Jitter entre códigos dentro de la misma cuenta
                if code_idx > 0 and self.code_delay_range[1] > 0:
                    code_wait = random.uniform(self.code_delay_range[0], self.code_delay_range[1])
                    self._emit_log(
                        f"Esperando {code_wait:.1f}s (Jitter Anti-Ban) antes del siguiente código...",
                        report,
                        on_log,
                        owner_user_id=log_owner_id,
                    )
                    time.sleep(code_wait)

                result = self.coupon_redeemer.redeem_code(
                    account=account,
                    coupon_code=code,
                    on_progress=lambda m: self._emit_log(m, report, on_log, owner_user_id=log_owner_id),
                )

                record = ClaimRecord(
                    account_pid=account.pid,
                    coupon_code=code,
                    status=result.status,
                    reward_name=result.reward_name,
                    message=result.message,
                    source_video_id=source_video_id,
                )
                self.repo.save_claim_record(record)
                report.claims_executed.append(record)

                self._emit_log(
                    f"[{account.alias}] Resultado {code}: {result.status.value} "
                    f"{'(' + result.reward_name + ')' if result.reward_name else ''} - {result.message}",
                    report,
                    on_log,
                    owner_user_id=log_owner_id,
                )

                # Si la cuenta tiene un PID inválido en Netmarble, la pausamos automáticamente (Anti-Ban)
                if result.status == ClaimStatus.INVALID_PID:
                    self.repo.toggle_account(account.pid, False)
                    self._emit_log(
                        f"⚠️ [{account.alias}] Cuenta pausada automáticamente por seguridad Anti-Ban "
                        "debido a PID inválido. Corrígelo en el Gestor de Cuentas antes de reactivarla.",
                        report,
                        on_log,
                        owner_user_id=log_owner_id,
                    )
                    break

                if result.should_trip_circuit_breaker:
                    self.circuit_breaker_active = True
                    report.circuit_breaker_tripped = True
                    self._emit_log(
                        f"¡CIRCUIT BREAKER ACTIVADO! Motivo: {result.message}. "
                        "Se aborta el resto de la cola inmediatamente para proteger tu cuenta e IP.",
                        report,
                        on_log,
                        owner_user_id=log_owner_id,
                    )
                    return

    def search_history(
        self,
        query: Optional[str] = None,
        account_pid: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 100,
        actor: Optional[ActorContext] = None,
    ) -> List[ClaimRecord]:
        """Busca códigos en el historial local respetando el aislamiento por propietario."""
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.HISTORY_READ)
        owner_id = None if resolved.is_admin else resolved.user_id
        return self.repo.search_claim_history(
            query=query,
            account_pid=account_pid,
            status=status,
            limit=limit,
            owner_user_id=owner_id,
        )

    def catch_up_account_with_known_codes(
        self,
        account_pid: str,
        on_log: Optional[Callable[[str], None]] = None,
        actor: Optional[ActorContext] = None,
    ) -> RunReport:
        """Pone al día una cuenta (ej. recién agregada) verificando permiso y propiedad (Ownership)."""
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.CLAIMS_EXECUTE)

        account = self.repo.get_account_by_pid(account_pid)
        if account and not resolved.can_access_account(account):
            raise AuthorizationError("No tienes permiso para poner al día una cuenta que pertenece a otro jugador.")

        if not self._lock.acquire(blocking=False):
            report = RunReport(started_at=datetime.now().isoformat())
            self._emit_log("Ya hay un proceso de canje en ejecución.", report, on_log, owner_user_id=resolved.user_id)
            report.finished_at = datetime.now().isoformat()
            return report

        self.is_running = True
        report = RunReport(started_at=datetime.now().isoformat())
        try:
            if not account:
                self._emit_log(
                    f"No se encontró ninguna cuenta con PID {account_pid.strip().upper()}.",
                    report,
                    on_log,
                    owner_user_id=resolved.user_id,
                )
                report.finished_at = datetime.now().isoformat()
                self.last_run_report = report
                return report

            if not account.is_active:
                self._emit_log(
                    f"[{account.alias}] La cuenta está pausada. Actívala antes de ponerla al día.",
                    report,
                    on_log,
                    owner_user_id=resolved.user_id,
                )
                report.finished_at = datetime.now().isoformat()
                self.last_run_report = report
                return report

            pending_codes = self.repo.get_pending_known_codes_for_account(account.pid)
            report.extracted_codes = pending_codes

            if not pending_codes:
                self._emit_log(
                    f"[{account.alias}] Ya está al día con todos los códigos activos conocidos del historial. "
                    "0 peticiones enviadas.",
                    report,
                    on_log,
                    owner_user_id=resolved.user_id,
                )
                report.finished_at = datetime.now().isoformat()
                self.last_run_report = report
                return report

            self._audit(resolved, "CLAIMS_CATCHUP", target=account.pid, detail=f"codes={len(pending_codes)}")
            self._emit_log(
                f"[{account.alias}] Poniendo al día con {len(pending_codes)} código(s) activo(s) del historial: "
                f"{', '.join(pending_codes)}",
                report,
                on_log,
                owner_user_id=resolved.user_id,
            )
            self.coupon_redeemer.reset_session()
            self._process_codes_for_accounts(
                codes=pending_codes,
                accounts=[account],
                source_video_id="CATCH_UP",
                report=report,
                on_log=on_log,
                log_owner_id=resolved.user_id,
            )
            report.finished_at = datetime.now().isoformat()
            self.last_run_report = report
            self._emit_log(f"[{account.alias}] Puesta al día finalizada.", report, on_log, owner_user_id=resolved.user_id)
            return report
        finally:
            self.is_running = False
            self._lock.release()

    def suggest_codes(
        self,
        query: str = "",
        account_pid: Optional[str] = None,
        limit: int = 10,
        actor: Optional[ActorContext] = None,
    ) -> List[CodeSuggestion]:
        """Devuelve sugerencias de autocompletado acotadas a las cuentas del actor."""
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.HISTORY_READ)
        owner_id = None if resolved.is_admin else resolved.user_id

        suggestions = self.repo.suggest_codes(
            query=query,
            account_pid=account_pid,
            limit=limit,
            owner_user_id=owner_id,
        )
        active_accounts = self.repo.get_accounts(only_active=True, owner_user_id=owner_id)
        total_active = len(active_accounts)

        for item in suggestions:
            item.active_accounts_total = total_active
            if self.repo.is_code_globally_dead(item.coupon_code):
                item.active_accounts_pending = []
            else:
                item.active_accounts_pending = [
                    acc.alias
                    for acc in active_accounts
                    if not self.repo.has_account_tried_code(acc.pid, item.coupon_code)
                ]
        return suggestions

    def get_dashboard_summary(
        self,
        account_pid: Optional[str] = None,
        search_query: Optional[str] = None,
        status_filter: Optional[str] = None,
        actor: Optional[ActorContext] = None,
    ) -> Dict:
        """Devuelve un resumen estructurado y aislado por propietario para la capa de presentación."""
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.DASHBOARD_READ)
        owner_id = None if resolved.is_admin else resolved.user_id

        accounts = self.repo.get_accounts(only_active=False, owner_user_id=owner_id)
        account_summaries = self.repo.get_account_summaries(owner_user_id=owner_id)
        all_history = self.repo.get_claim_history(account_pid=account_pid, limit=500, owner_user_id=owner_id)
        history = (
            self.repo.search_claim_history(
                query=search_query,
                account_pid=account_pid,
                status=status_filter,
                limit=100,
                owner_user_id=owner_id,
            )
            if (search_query or status_filter)
            else all_history[:100]
        )
        last_video = self.repo.get_last_processed_video()

        stats = {
            "total_claims": len(all_history),
            "success_count": sum(1 for h in all_history if h.status == ClaimStatus.SUCCESS),
            "already_used_count": sum(1 for h in all_history if h.status == ClaimStatus.ALREADY_USED),
            "expired_or_invalid_count": sum(
                1 for h in all_history if h.status in (ClaimStatus.EXPIRED, ClaimStatus.INVALID)
            ),
            "active_accounts": sum(1 for a in accounts if a.is_active),
            "total_accounts": len(accounts),
        }

        visible_logs = [
            msg
            for (log_owner, msg) in self.live_logs
            if resolved.is_admin or log_owner is None or log_owner == resolved.user_id
        ][-40:]

        return {
            "is_running": self.is_running,
            "status_message": self.current_status_message,
            "circuit_breaker_active": self.circuit_breaker_active,
            "stats": stats,
            "last_video": last_video,
            "accounts": accounts,
            "account_summaries": account_summaries,
            "history": history,
            "live_logs": visible_logs,
        }
