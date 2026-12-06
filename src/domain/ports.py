from abc import ABC, abstractmethod
from typing import Callable, List, Optional
from src.domain.entities import (
    AccountSummary,
    ClaimRecord,
    CodeSuggestion,
    PlayerAccount,
    RedeemResult,
    VideoMetadata,
)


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


class IStorageRepository(ABC):
    """Puerto (Interfaz) de persistencia para cuentas, videos procesados e historial de códigos."""

    # --- Gestión de Cuentas (1 o N cuentas) ---
    @abstractmethod
    def get_accounts(self, only_active: bool = False) -> List[PlayerAccount]:
        pass

    @abstractmethod
    def get_account_by_id(self, account_id: int) -> Optional[PlayerAccount]:
        pass

    @abstractmethod
    def get_account_by_pid(self, pid: str) -> Optional[PlayerAccount]:
        pass

    @abstractmethod
    def get_account_summaries(self) -> List[AccountSummary]:
        """Devuelve todas las cuentas enriquecidas con sus estadísticas de canje."""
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
    def get_claim_history(self, account_pid: Optional[str] = None, limit: int = 100) -> List[ClaimRecord]:
        pass

    @abstractmethod
    def search_claim_history(
        self,
        query: Optional[str] = None,
        account_pid: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 100,
    ) -> List[ClaimRecord]:
        """Busca registros en el historial por texto (código, recompensa o mensaje), cuenta y/o estado."""
        pass

    @abstractmethod
    def suggest_codes(
        self,
        query: str = "",
        account_pid: Optional[str] = None,
        limit: int = 10,
    ) -> List[CodeSuggestion]:
        """Devuelve sugerencias de autocompletado a partir de los códigos del historial local."""
        pass

    @abstractmethod
    def get_pending_known_codes_for_account(self, account_pid: str) -> List[str]:
        """Devuelve los códigos activos conocidos (SUCCESS o ALREADY_USED en otras cuentas,
        no expirados ni inválidos globalmente) que aún no han sido probados por esta cuenta.
        """
        pass
