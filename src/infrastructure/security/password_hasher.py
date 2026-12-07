import hashlib
import hmac
import logging
import secrets
from src.domain.ports import IPasswordHasher

logger = logging.getLogger(__name__)


class PBKDF2PasswordHasher(IPasswordHasher):
    """Hasher de contraseñas basado en PBKDF2-HMAC-SHA256 (NIST / OWASP).
    100% librería estándar de Python (cero dependencias externas y máxima portabilidad en Windows).
    Formato persistido: pbkdf2_sha256$<iteraciones>$<salt_hex>$<hash_hex>
    """

    ALGORITHM = "pbkdf2_sha256"

    def __init__(self, iterations: int = 600_000, salt_bytes: int = 16) -> None:
        self.iterations = max(10_000, int(iterations))
        self.salt_bytes = max(16, int(salt_bytes))

    def hash_password(self, password: str) -> str:
        if not password:
            raise ValueError("La contraseña no puede estar vacía.")
        salt = secrets.token_bytes(self.salt_bytes)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, self.iterations)
        return f"{self.ALGORITHM}${self.iterations}${salt.hex()}${dk.hex()}"

    def verify_password(self, password: str, password_hash: str) -> bool:
        if not password or not password_hash:
            return False
        try:
            parts = password_hash.split("$")
            if len(parts) != 4 or parts[0] != self.ALGORITHM:
                return False
            iterations = int(parts[1])
            salt = bytes.fromhex(parts[2])
            expected_dk = bytes.fromhex(parts[3])
            computed_dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
            return hmac.compare_digest(computed_dk, expected_dk)
        except (ValueError, TypeError) as exc:
            logger.debug("Formato de hash inválido: %s", exc)
            return False
