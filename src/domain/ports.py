from abc import ABC, abstractmethod
from typing import Callable, Dict, List, Optional
from src.domain.entities import (
    AccountSummary,
    AuditEntry,
    ClaimRecord,
    CodeSuggestion,
    PlayerAccount,
    RedeemResult,
    User,
    VideoMetadata,
)
from src.domain.rbac import Role


class IVideoProvider(ABC):
    """Puerto (Interfaz) para obtener videos del canal de YouTube sin riesgo de baneo."""

    @abstractmethod
    def get_latest_video(self) -> Optional[VideoMetadata]:
        """Obtiene los metadatos y la descripción completa del último video subido."""
        pass

    @abstractmethod
    def get_recent_videos(self, limit: int = 15) -> List[VideoMetadata]:
        """Obtiene la lista de los videos más recientes del canal (ej. últimos 15 vía RSS XML)."""
        pass

    @abstractmethod
    def get_video_by_id_or_url(self, video_ref: str) -> Optional[VideoMetadata]:
        """Obtiene los metadatos y descripción de un video específico a partir de su ID o URL de YouTube."""
        pass


class ICouponRedeemer(ABC):
    """Puerto (Interfaz) para validar y reclamar códigos en el portal de Netmarble."""

    @abstractmethod
    def reset_session(self) -> None:
        """Limpia las cookies de sesión (necesario al cambiar entre diferentes cuentas/PIDs)."""
        pass

    @abstractmethod
    def redeem_code(
        self,
        account: PlayerAccount,
        coupon_code: str,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> RedeemResult:
        """Ejecuta el flujo de validación (GET /reward) y canje (POST /coupon) con protección anti-ban."""
        pass


class IPasswordHasher(ABC):
    """Puerto (Interfaz) para hashing y verificación segura de contraseñas."""

    @abstractmethod
    def hash_password(self, password: str) -> str:
        pass

    @abstractmethod
    def verify_password(self, password: str, password_hash: str) -> bool:
        pass


class ITokenProvider(ABC):
    """Puerto (Interfaz) para emisión y validación de tokens de sesión (JWT)."""

    @abstractmethod
    def create_token(self, payload: Dict, ttl_seconds: int = 86400) -> str:
        pass

    @abstractmethod
    def verify_token(self, token: str) -> Optional[Dict]:
        pass


class IStorageRepository(ABC):
    """Puerto (Interfaz) de persistencia para usuarios, cuentas, videos procesados, historial y auditoría."""

    # --- Gestión de Usuarios y Roles (RBAC) ---
    @abstractmethod
    def get_users(self) -> List[User]:
        pass

    @abstractmethod
    def get_user_by_id(self, user_id: int) -> Optional[User]:
        pass

    @abstractmethod
    def get_user_by_username(self, username: str) -> Optional[User]:
        pass

    @abstractmethod
    def create_user(self, user: User) -> User:
        pass

    @abstractmethod
    def update_user_role(self, user_id: int, role: Role) -> bool:
        pass

    @abstractmethod
    def toggle_user(self, user_id: int, is_active: bool) -> bool:
        pass

    @abstractmethod
    def update_user_password(self, user_id: int, password_hash: str) -> bool:
        pass

    # --- Auditoría ---
    @abstractmethod
    def save_audit_entry(self, entry: AuditEntry) -> AuditEntry:
        pass

    @abstractmethod
    def get_audit_logs(self, limit: int = 100) -> List[AuditEntry]:
        pass

    # --- Gestión de Cuentas (1 o N cuentas con propiedad por usuario) ---
    @abstractmethod
    def get_accounts(self, only_active: bool = False, owner_user_id: Optional[int] = None) -> List[PlayerAccount]:
        pass

    @abstractmethod
    def get_account_by_id(self, account_id: int) -> Optional[PlayerAccount]:
        pass

    @abstractmethod
    def get_account_by_pid(self, pid: str) -> Optional[PlayerAccount]:
        pass

    @abstractmethod
    def get_account_summaries(self, owner_user_id: Optional[int] = None) -> List[AccountSummary]:
        """Devuelve las cuentas (filtradas opcionalmente por propietario) con sus estadísticas de canje."""
        pass

    @abstractmethod
    def save_account(self, account: PlayerAccount) -> PlayerAccount:
        pass

    @abstractmethod
    def update_account_by_id(self, account_id: int, account: PlayerAccount) -> Optional[PlayerAccount]:
        """Actualiza alias, PID, idioma, notas y estado de una cuenta existente por su ID."""
        pass

    @abstractmethod
    def toggle_account(self, pid: str, is_active: bool) -> bool:
        pass

    @abstractmethod
    def delete_account(self, pid: str, delete_history: bool = False) -> bool:
        pass

    @abstractmethod
    def clear_account_errors(self, pid: str) -> int:
        """Elimina registros con estado ERROR, RATE_LIMITED o INVALID_PID para permitir reintentar."""
        pass

    # --- Gestión de Videos Procesados (Caché Anti-Ban YouTube) ---
    @abstractmethod
    def is_video_processed(self, video_id: str) -> bool:
        pass

    @abstractmethod
    def save_processed_video(self, video: VideoMetadata) -> None:
        pass

    @abstractmethod
    def get_last_processed_video(self) -> Optional[VideoMetadata]:
        pass

    # --- Gestión de Historial y Deduplicación Anti-Ban Netmarble ---
    @abstractmethod
    def has_account_tried_code(self, account_pid: str, coupon_code: str) -> bool:
        """Verifica si una cuenta específica ya intentó ese código alguna vez."""
        pass

    @abstractmethod
    def is_code_globally_dead(self, coupon_code: str) -> bool:
        """Verifica si el código ya dio EXPIRED o INVALID en cualquier otra cuenta."""
        pass

    @abstractmethod
    def save_claim_record(self, record: ClaimRecord) -> ClaimRecord:
        pass

    @abstractmethod
    def get_claim_history(
        self,
        account_pid: Optional[str] = None,
        limit: int = 100,
        owner_user_id: Optional[int] = None,
    ) -> List[ClaimRecord]:
        pass

    @abstractmethod
    def search_claim_history(
        self,
        query: Optional[str] = None,
        account_pid: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 100,
        owner_user_id: Optional[int] = None,
    ) -> List[ClaimRecord]:
        """Busca registros en el historial por texto (código, recompensa o mensaje), cuenta, propietario y/o estado."""
        pass

    @abstractmethod
    def suggest_codes(
        self,
        query: str = "",
        account_pid: Optional[str] = None,
        limit: int = 10,
        owner_user_id: Optional[int] = None,
    ) -> List[CodeSuggestion]:
        """Devuelve sugerencias de autocompletado a partir de los códigos del historial local."""
        pass

    @abstractmethod
    def get_pending_known_codes_for_account(self, account_pid: str) -> List[str]:
        """Devuelve los códigos activos conocidos (SUCCESS o ALREADY_USED en otras cuentas,
        no expirados ni inválidos globalmente) que aún no han sido probados por esta cuenta.
        """
        pass
