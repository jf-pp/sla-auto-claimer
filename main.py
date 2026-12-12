import argparse
import copy
import logging
import os
import secrets
import threading
import time
import webbrowser
import uvicorn
from src.application.account_service import AccountService
from src.application.auth_service import AuthService
from src.application.claim_service import AutoClaimService
from src.application.scheduler_service import SchedulerService
from src.infrastructure.database.sqlite_repo import SQLiteRepository
from src.infrastructure.netmarble.netmarble_client import NetmarbleClient
from src.infrastructure.security.jwt_provider import HmacJwtProvider
from src.infrastructure.security.password_hasher import PBKDF2PasswordHasher
from src.infrastructure.security.tls_trust import configure_system_tls_trust
from src.infrastructure.youtube.youtube_provider import YouTubeProvider
from src.presentation.api_routes import create_web_app
from src.presentation.cli import (
    run_cli_account_add,
    run_cli_account_catchup,
    run_cli_account_remove,
    run_cli_account_toggle,
    run_cli_list_videos,
    run_cli_manual,
    run_cli_search,
    run_cli_status,
    run_cli_sync,
    run_cli_user_add,
    run_cli_user_list,
    run_cli_user_role,
)

logger = logging.getLogger(__name__)


class DashboardPollingLogFilter(logging.Filter):
    """Suprime únicamente los logs HTTP 200 repetitivos de polling en GET /api/dashboard."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) < 5:
            return True
        method = str(args[1]).upper()
        path = str(args[2])
        try:
            status_code = int(args[4])
        except (TypeError, ValueError):
            status_code = 0
        if method == "GET" and (path == "/api/dashboard" or path.startswith("/api/dashboard?")) and status_code == 200:
            return False
        return True


def _build_uvicorn_log_config() -> dict:
    """Construye una copia aislada de LOGGING_CONFIG con filtro para el polling del dashboard."""
    log_config = copy.deepcopy(uvicorn.config.LOGGING_CONFIG)
    log_config.setdefault("filters", {})["suppress_dashboard_polling"] = {
        "()": DashboardPollingLogFilter,
    }
    log_config.setdefault("loggers", {}).setdefault("uvicorn.access", {})[
        "filters"
    ] = ["suppress_dashboard_polling"]
    return log_config


def _load_local_env(env_path: str = ".env") -> None:
    """Carga variables desde el archivo local .env (ignorado por Git) si existe."""
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                clean = line.strip()
                if not clean or clean.startswith("#") or "=" not in clean:
                    continue
                key, val = clean.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
    except OSError as exc:
        logger.warning("No se pudo leer el archivo '%s': %s", env_path, exc)


def _resolve_jwt_secret(db_path: str) -> str:
    """Obtiene SLA_JWT_SECRET desde .env o genera y persiste una clave local fuera de Git."""
    env_secret = os.getenv("SLA_JWT_SECRET", "").strip()
    if len(env_secret) >= 16:
        return env_secret

    secret_file = os.path.join(os.path.dirname(os.path.abspath(db_path)), ".jwt_secret")
    if os.path.isfile(secret_file):
        try:
            with open(secret_file, "r", encoding="utf-8") as f:
                saved = f.read().strip()
                if len(saved) >= 16:
                    return saved
        except OSError as exc:
            logger.warning("No se pudo leer la clave JWT local '%s': %s", secret_file, exc)

    generated = secrets.token_hex(32)
    try:
        os.makedirs(os.path.dirname(secret_file), exist_ok=True)
        with open(secret_file, "w", encoding="utf-8") as f:
            f.write(generated)
    except OSError as exc:
        logger.warning("No se pudo persistir la clave JWT local '%s': %s", secret_file, exc)
    return generated


def build_application_container(db_path: str = "data/sla_claimer.db"):
    """Raíz de Composición (Inyección de Dependencias de la Arquitectura por Capas).
    Conecta Infraestructura -> Dominio -> Aplicación -> Presentación.
    """
    _load_local_env()
    configure_system_tls_trust()
    default_pid = os.getenv("SLA_DEFAULT_PID", "").strip()
    channel_url = os.getenv("SLA_YOUTUBE_CHANNEL", "https://www.youtube.com/@NomidorLeveling/videos")
    admin_user = os.getenv("SLA_ADMIN_USER", "admin")
    admin_password = os.getenv("SLA_ADMIN_PASSWORD", "admin123")
    jwt_secret = _resolve_jwt_secret(db_path)

    # 1. Capa de Infraestructura
    repo = SQLiteRepository(db_path=db_path)
    video_provider = YouTubeProvider(channel_url=channel_url)
    coupon_redeemer = NetmarbleClient()
    password_hasher = PBKDF2PasswordHasher()
    token_provider = HmacJwtProvider(secret_key=jwt_secret)

    # 2. Capa de Aplicación
    auth_service = AuthService(
        repo=repo,
        password_hasher=password_hasher,
        token_provider=token_provider,
        default_admin_username=admin_user,
        default_admin_password=admin_password,
    )
    account_service = AccountService(repo=repo, default_pid=default_pid)
    claim_service = AutoClaimService(
        repo=repo,
        video_provider=video_provider,
        coupon_redeemer=coupon_redeemer,
    )
    scheduler_service = SchedulerService(claim_service=claim_service)

    return account_service, claim_service, scheduler_service, auth_service


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="SLA Auto-Claimer — Sistema por capas Anti-Ban con RBAC para Solo Leveling: ARISE"
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Ejecuta la búsqueda en @NomidorLeveling y canje en modo consola (sin abrir servidor web).",
    )
    parser.add_argument(
        "--list-videos",
        nargs="?",
        const=15,
        type=int,
        metavar="N",
        help="Lista los últimos N videos del canal (máx. 15) mostrando cuáles tienen códigos.",
    )
    parser.add_argument(
        "--video",
        metavar="VIDEO_ID_OR_URL",
        help="Selecciona un video específico por ID o URL de YouTube para analizar y reclamar sus códigos.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Fuerza re-verificar el video aunque ya esté en caché.",
    )
    parser.add_argument(
        "--redeem",
        nargs="+",
        metavar="CODE",
        help="Canjea uno o más códigos manualmente desde la consola.",
    )
    parser.add_argument(
        "--search",
        metavar="QUERY",
        help="Busca un código en tu historial local para comprobar si ya fue reclamado.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Muestra en consola las cuentas configuradas con sus estadísticas detalladas.",
    )
    parser.add_argument(
        "--account-add",
        nargs="+",
        metavar=("PID", "ALIAS"),
        help="Agrega o actualiza una cuenta de jugador. Uso: --account-add <PID> [ALIAS] [NOTAS]",
    )
    parser.add_argument(
        "--account-toggle",
        metavar="PID",
        help="Activa o pausa una cuenta de jugador por su PID.",
    )
    parser.add_argument(
        "--account-remove",
        metavar="PID",
        help="Elimina una cuenta de jugador por su PID.",
    )
    parser.add_argument(
        "--account-catchup",
        metavar="PID",
        help="Pone al día una cuenta con los códigos activos conocidos del historial local.",
    )
    parser.add_argument(
        "--user-list",
        action="store_true",
        help="Lista los usuarios registrados y sus roles RBAC (ADMIN / PLAYER).",
    )
    parser.add_argument(
        "--user-add",
        nargs="+",
        metavar=("USERNAME", "PASSWORD"),
        help="Crea un usuario RBAC. Uso: --user-add <USUARIO> <CONTRASEÑA> [ADMIN|PLAYER]",
    )
    parser.add_argument(
        "--user-role",
        nargs=2,
        metavar=("USERNAME", "ROLE"),
        help="Cambia el rol de un usuario. Uso: --user-role <USUARIO> <ADMIN|PLAYER>",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host para la interfaz gráfica web (por defecto: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Puerto para la interfaz gráfica web (por defecto: 8000).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="No abrir automáticamente el navegador al iniciar la interfaz web.",
    )

    args = parser.parse_args()
    account_service, claim_service, scheduler_service, auth_service = build_application_container()

    if args.user_list:
        run_cli_user_list(auth_service)
        return

    if args.user_add:
        if len(args.user_add) < 2:
            print("Uso: --user-add <USUARIO> <CONTRASEÑA> [ADMIN|PLAYER]")
            return
        role = args.user_add[2] if len(args.user_add) > 2 else "PLAYER"
        run_cli_user_add(auth_service, username=args.user_add[0], password=args.user_add[1], role=role)
        return

    if args.user_role:
        run_cli_user_role(auth_service, username=args.user_role[0], new_role=args.user_role[1])
        return

    if args.account_add:
        pid = args.account_add[0]
        alias = args.account_add[1] if len(args.account_add) > 1 else f"Cuenta {pid[:6]}"
        notes = " ".join(args.account_add[2:]) if len(args.account_add) > 2 else ""
        run_cli_account_add(account_service, pid=pid, alias=alias, notes=notes)
        return

    if args.account_toggle:
        run_cli_account_toggle(account_service, args.account_toggle)
        return

    if args.account_remove:
        run_cli_account_remove(account_service, args.account_remove)
        return

    if args.account_catchup:
        run_cli_account_catchup(claim_service, args.account_catchup)
        return

    if args.status:
        run_cli_status(account_service, claim_service)
        return

    if args.search:
        run_cli_search(claim_service, args.search)
        return

    if args.redeem:
        run_cli_manual(claim_service, args.redeem)
        return

    if args.list_videos is not None:
        run_cli_list_videos(claim_service, limit=args.list_videos)
        return

    if args.cli or args.video:
        run_cli_sync(claim_service, force=args.force, video=args.video)
        return

    auth_enabled = os.getenv("SLA_AUTH_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")

    # Por defecto: Iniciar la Interfaz Gráfica Web + API REST
    app = create_web_app(
        account_service=account_service,
        claim_service=claim_service,
        scheduler_service=scheduler_service,
        auth_service=auth_service,
        auth_enabled=auth_enabled,
    )

    url = f"http://{args.host}:{args.port}"
    print("=" * 72)
    print("  SOLO LEVELING: ARISE — AUTO-CLAIMER (INTERFAZ WEB + API)")
    print(f"  Panel disponible en : {url}")
    print(f"  Modo Roles / Login  : {'ACTIVO (SLA_AUTH_ENABLED=true)' if auth_enabled else 'LOCAL SIN LOGIN (SLA_AUTH_ENABLED=false)'}")
    print("=" * 72)

    if not args.no_browser:
        def _open_browser():
            time.sleep(1.2)
            webbrowser.open(url)
        threading.Thread(target=_open_browser, daemon=True).start()

    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level="info",
        log_config=_build_uvicorn_log_config(),
    )


if __name__ == "__main__":
    main()
