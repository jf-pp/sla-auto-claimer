from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import re
from typing import List, Optional, Set


class ClaimStatus(str, Enum):
    """Estados posibles al procesar o canjear un código de cupón."""
    SUCCESS = "SUCCESS"                # Reclamado con éxito y enviado al buzón
    ALREADY_USED = "ALREADY_USED"      # Ya había sido canjeado antes por este PID
    EXPIRED = "EXPIRED"                # El código caducó o alcanzó su límite de usos
    INVALID = "INVALID"                # El código no existe o no es válido
    INVALID_PID = "INVALID_PID"        # El ID de jugador (PID) no es válido
    RATE_LIMITED = "RATE_LIMITED"      # Bloqueo temporal / WAF / HTTP 429 o 403 (Activa Circuit Breaker)
    SKIPPED_LOCAL = "SKIPPED_LOCAL"    # Omitido localmente porque ya estaba en SQLite
    ERROR = "ERROR"                    # Error de red o inesperado


SUPPORTED_LANGUAGES: Set[str] = {
    "ES_ES", "EN_US", "KO_KR", "JA_JP", "PT_BR", "FR_FR", "DE_DE", "ZH_TW", "TH_TH",
}


@dataclass
class PlayerAccount:
    """Entidad que representa una cuenta de jugador de Solo Leveling: ARISE.
    Diseñada para soportar 1 cuenta ahora o N cuentas en el futuro, con validación
    estricta Anti-Ban del formato del Member ID (PID).
    """
    pid: str
    alias: str = "Cuenta Principal"
    lang_cd: str = "ES_ES"
    game_code: str = "sololv"
    is_active: bool = True
    notes: str = ""
    id: Optional[int] = None
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())

    @staticmethod
    def validate_pid_format(pid: str) -> bool:
        """Valida que el PID sea un identificador válido de Netmarble (hexadecimal de 32 caracteres
        o identificador alfanumérico limpio de 16 a 36 caracteres sin espacios ni símbolos)
        para nunca enviar nombres de usuario o basura al endpoint de Netmarble.
        """
        if not pid:
            return False
        clean = pid.strip().upper()
        # Los Member Code (PID) estándar de Netmarble son exactamente 32 caracteres hexadecimales (UUID sin guiones)
        if re.fullmatch(r"[0-9A-F]{32}", clean):
            return True
        # Permitir alfanumérico limpio de 16 a 36 caracteres si contiene números y letras
        if re.fullmatch(r"[A-Z0-9]{16,36}", clean) and any(c.isdigit() for c in clean) and any(c.isalpha() for c in clean):
            return True
        return False

    @staticmethod
    def validate_language(lang_cd: str) -> str:
        clean = (lang_cd or "ES_ES").strip().upper()
        return clean if clean in SUPPORTED_LANGUAGES else "ES_ES"


@dataclass
class AccountSummary:
    """Entidad de dominio que combina una cuenta de jugador con sus estadísticas individuales de canje."""
    account: PlayerAccount
    success_count: int = 0
    already_used_count: int = 0
    error_count: int = 0
    total_attempts: int = 0
    last_claimed_at: Optional[str] = None
    has_invalid_pid_alert: bool = False
    pending_known_codes_count: int = 0


@dataclass
class VideoMetadata:
    """Metadatos del último video extraído del canal de YouTube."""
    video_id: str
    title: str
    published_at: str
    description: str
    video_url: str
    channel_name: str = "NomidorLeveling"
    extracted_codes: List[str] = field(default_factory=list)


@dataclass
class RedeemResult:
    """Resultado devuelto por el adaptador de Netmarble al intentar un canje."""
    coupon_code: str
    account_pid: str
    status: ClaimStatus
    reward_name: str = ""
    raw_code: str = ""
    message: str = ""
    should_trip_circuit_breaker: bool = False
    is_globally_dead_code: bool = False


@dataclass
class ClaimRecord:
    """Registro histórico persistido en la base de datos local."""
    account_pid: str
    coupon_code: str
    status: ClaimStatus
    reward_name: str = ""
    message: str = ""
    source_video_id: str = "MANUAL"
    claimed_at: str = field(default_factory=lambda: datetime.now().isoformat())
    id: Optional[int] = None


@dataclass
class CodeSuggestion:
    """Sugerencia de autocompletado basada en los códigos registrados en el historial local."""
    coupon_code: str
    primary_status: ClaimStatus
    statuses: List[str] = field(default_factory=list)
    account_pids: List[str] = field(default_factory=list)
    reward_name: str = ""
    last_claimed_at: Optional[str] = None
    active_accounts_total: int = 0
    active_accounts_pending: List[str] = field(default_factory=list)
