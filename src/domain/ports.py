from abc import ABC, abstractmethod
from typing import Callable, List, Optional
from src.domain.entities import ClaimRecord, ClaimStatus, PlayerAccount, RedeemResult, VideoMetadata


class IVideoProvider(ABC):
    """Puerto (Interfaz) para obtener el último video del canal de YouTube sin riesgo de baneo."""

    @abstractmethod
    def get_latest_video(self) -> Optional[VideoMetadata]:
        """Obtiene los metadatos y la descripción completa del último video subido."""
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
    def get_account_by_pid(self, pid: str) -> Optional[PlayerAccount]:
        pass

    @abstractmethod
    def save_account(self, account: PlayerAccount) -> PlayerAccount:
        pass

    @abstractmethod
    def toggle_account(self, pid: str, is_active: bool) -> bool:
        pass

    @abstractmethod
    def delete_account(self, pid: str) -> bool:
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
