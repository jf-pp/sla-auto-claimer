from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import List, Optional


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


@dataclass
class PlayerAccount:
    """Entidad que representa una cuenta de jugador de Solo Leveling: ARISE.
    Diseñada para soportar 1 cuenta ahora o N cuentas en el futuro.
    """
    pid: str
    alias: str = "Cuenta Principal"
    lang_cd: str = "ES_ES"
    game_code: str = "sololv"
    is_active: bool = True
    id: Optional[int] = None
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())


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
