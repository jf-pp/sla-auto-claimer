from typing import List, Optional
from src.application.account_service import AccountService
from src.application.auth_service import AuthService
from src.application.claim_service import AutoClaimService
from src.domain.exceptions import DomainError


def run_cli_list_videos(claim_service: AutoClaimService, limit: int = 15) -> None:
    """Lista los videos recientes de @NomidorLeveling mostrando cuáles tienen códigos de SLA."""
    print("=" * 84)
    print("  VIDEOS RECIENTES DE @NomidorLeveling (MODO ANTI-BAN RSS XML)")
    print("=" * 84)
    videos = claim_service.list_recent_videos(limit=limit, force_refresh=True)
    if not videos:
        print("  No se pudieron obtener videos del canal. Revisa tu conexión.")
        print("=" * 84)
        return

    for idx, v in enumerate(videos, start=1):
        pub = (v.get("published_at") or "")[:10]
        count = v.get("codes_count", 0)
        pending = v.get("pending_codes_count", 0)
        if count > 0:
            tag = f"[{count} códigos | {pending} nuevos]"
        else:
            tag = "[Sin códigos / Otro juego]"
        print(f"  {idx:2d}. {v['video_id']} | {pub:10s} | {tag:28s} | {v['title']}")
    print("-" * 84)
    print("  Para analizar y reclamar un video específico usa:")
    print(r"    .venv\Scripts\python.exe main.py --cli --video <VIDEO_ID_O_URL>")
    print("=" * 84)


def run_cli_sync(
    claim_service: AutoClaimService,
    force: bool = False,
    video: Optional[str] = None,
) -> None:
    """Modo Consola (CLI) para sincronizar con @NomidorLeveling (o un video elegido) y canjear códigos nuevos."""
    print("=" * 72)
    print("  SOLO LEVELING: ARISE — AUTO-CLAIMER (MODO CLI ANTI-BAN)")
    print("=" * 72)
    report = claim_service.sync_and_claim_from_youtube(
        force_recheck_video=force,
        video_id_or_url=video,
        on_log=lambda msg: print(f"  {msg}"),
    )
    print("-" * 72)
    print(f"  Códigos detectados : {', '.join(report.extracted_codes) or 'Ninguno'}")
    print(f"  Canjes ejecutados  : {len(report.claims_executed)}")
    print(f"  Omitidos (Caché)   : {report.skipped_count}")
    print("=" * 72)


def run_cli_manual(claim_service: AutoClaimService, codes: List[str]) -> None:
    """Modo Consola (CLI) para canjear códigos pasados por argumento."""
    print("=" * 72)
    print("  SOLO LEVELING: ARISE — CANJE MANUAL (MODO CLI ANTI-BAN)")
    print("=" * 72)
    claim_service.redeem_manual_codes(
        raw_codes=codes,
        on_log=lambda msg: print(f"  {msg}"),
    )
    print("=" * 72)


def run_cli_search(claim_service: AutoClaimService, query: str) -> None:
    """Busca códigos en el historial local (SQLite) para saber si ya fueron reclamados."""
    print("=" * 84)
    print(f"  BÚSQUEDA EN HISTORIAL LOCAL: '{query.strip().upper()}'")
    print("=" * 84)
    rows = claim_service.search_history(query=query, limit=50)
    if not rows:
        print(f"  ✓ No se encontraron registros para '{query.strip().upper()}' en tu historial local.")
        print("    (Parece ser un código nuevo que aún no has intentado reclamar).")
        print("=" * 84)
        return

    for item in rows:
        dt = (item.claimed_at or "").replace("T", " ")[:19]
        pid_short = f"{item.account_pid[:8]}...{item.account_pid[-4:]}"
        reward = f" [{item.reward_name}]" if item.reward_name else ""
        print(f"  • {item.coupon_code:18s} | {item.status.value:12s} | {pid_short} | {dt}{reward}")
        if item.message:
            print(f"      ↳ {item.message}")
    print("=" * 84)


def run_cli_status(account_service: AccountService, claim_service: AutoClaimService) -> None:
    """Muestra el estado detallado de cuentas (con estadísticas individuales) e historial en consola."""
    summary = claim_service.get_dashboard_summary()
    print("=" * 72)
    print("  ESTADO DEL SISTEMA SLA AUTO-CLAIMER & GESTOR DE CUENTAS")
    print("=" * 72)
    print("  Cuentas de Jugador registradas:")
    for item in account_service.list_account_summaries():
        acc = item.account
        state = "ACTIVA " if acc.is_active else "PAUSADA"
        alert = " [⚠ PID INVÁLIDO]" if item.has_invalid_pid_alert else ""
        notes_str = f" — {acc.notes}" if acc.notes else ""
        print(
            f"    #{acc.id} [{state}] {acc.alias}: {acc.pid} ({acc.lang_cd}){alert}{notes_str}\n"
            f"        ↳ Éxitos: {item.success_count} | Ya usados: {item.already_used_count} | "
            f"Errores: {item.error_count} | Pendientes historial: {item.pending_known_codes_count} | "
            f"Último canje: {item.last_claimed_at or 'N/A'}"
        )
    print("-" * 72)
    stats = summary["stats"]
    print(f"  Total registros globales : {stats['total_claims']}")
    print(f"  Total canjes exitosos    : {stats['success_count']}")
    print(f"  Total usados/expirados   : {stats['already_used_count'] + stats['expired_or_invalid_count']}")
    print("=" * 72)


def run_cli_account_add(
    account_service: AccountService,
    pid: str,
    alias: str,
    lang_cd: str = "ES_ES",
    notes: str = "",
) -> None:
    """Agrega o actualiza una cuenta desde la CLI con validación Anti-Ban."""
    try:
        acc = account_service.upsert_account(pid=pid, alias=alias, lang_cd=lang_cd, is_active=True, notes=notes)
        print(f"✓ Cuenta guardada con éxito: #{acc.id} [{acc.alias}] PID={acc.pid} ({acc.lang_cd})")
    except (DomainError, ValueError) as exc:
        print(f"✗ Error de validación Anti-Ban: {exc}")


def run_cli_account_toggle(account_service: AccountService, pid: str) -> None:
    """Alterna el estado activo/pausado de una cuenta por su PID."""
    accounts = account_service.list_accounts(only_active=False)
    target = next((a for a in accounts if a.pid == pid.strip().upper()), None)
    if not target:
        print(f"✗ No se encontró ninguna cuenta con PID {pid.strip().upper()}")
        return
    new_state = not target.is_active
    account_service.set_account_active(target.pid, new_state)
    state_label = "ACTIVA" if new_state else "PAUSADA"
    print(f"✓ Cuenta [{target.alias}] ({target.pid}) ahora está {state_label}.")


def run_cli_account_remove(account_service: AccountService, pid: str) -> None:
    """Elimina una cuenta desde la CLI."""
    deleted = account_service.remove_account(pid)
    if deleted:
        print(f"✓ Cuenta {pid.strip().upper()} eliminada correctamente.")
    else:
        print(f"✗ No se encontró ninguna cuenta con PID {pid.strip().upper()}.")


def run_cli_account_catchup(claim_service: AutoClaimService, pid: str) -> None:
    """Pone al día una cuenta con todos los códigos activos conocidos del historial local."""
    print("=" * 72)
    print(f"  PUESTA AL DÍA DE CUENTA: {pid.strip().upper()} (MODO ANTI-BAN)")
    print("=" * 72)
    report = claim_service.catch_up_account_with_known_codes(
        account_pid=pid,
        on_log=lambda msg: print(f"  {msg}"),
    )
    print("-" * 72)
    print(f"  Códigos pendientes : {', '.join(report.extracted_codes) or 'Ninguno'}")
    print(f"  Canjes ejecutados  : {len(report.claims_executed)}")
    print("=" * 72)


def run_cli_user_list(auth_service: AuthService) -> None:
    """Lista todos los usuarios y sus roles RBAC desde la consola."""
    actor = auth_service.get_default_local_admin_actor()
    users = auth_service.list_users(actor)
    print("=" * 72)
    print("  USUARIOS Y ROLES (RBAC: ADMIN / PLAYER)")
    print("=" * 72)
    for u in users:
        state = "ACTIVO  " if u["is_active"] else "INACTIVO"
        print(f"  #{u['id']:2d} [{state}] {u['username']:20s} | Rol: {u['role']:6s} | Creado: {u['created_at'][:19]}")
    print("=" * 72)


def run_cli_user_add(auth_service: AuthService, username: str, password: str, role: str = "PLAYER") -> None:
    actor = auth_service.get_default_local_admin_actor()
    try:
        created = auth_service.create_user(actor, username=username, password=password, role=role)
        print(f"✓ Usuario creado: #{created['id']} '{created['username']}' con rol {created['role']}")
    except (DomainError, ValueError) as exc:
        print(f"✗ Error al crear usuario: {exc}")


def run_cli_user_role(auth_service: AuthService, username: str, new_role: str) -> None:
    actor = auth_service.get_default_local_admin_actor()
    users = auth_service.list_users(actor)
    target = next((u for u in users if u["username"].lower() == username.strip().lower()), None)
    if not target:
        print(f"✗ Usuario '{username}' no encontrado.")
        return
    try:
        updated = auth_service.update_user_role(actor, target["id"], new_role)
        print(f"✓ Rol actualizado: '{updated['username']}' ahora es {updated['role']}.")
    except (DomainError, ValueError) as exc:
        print(f"✗ Error al cambiar rol: {exc}")
