import base64
import hashlib
import hmac
import json
import logging
import time
from typing import Dict, Optional
from src.domain.ports import ITokenProvider

logger = logging.getLogger(__name__)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


class HmacJwtProvider(ITokenProvider):
    """Proveedor JWT (RFC 7519, HS256) implementado 100% con librería estándar de Python.
    Valida firma HMAC-SHA256 en tiempo constante (hmac.compare_digest) y expiración 'exp'.
    """

    def __init__(self, secret_key: str) -> None:
        if not secret_key or len(secret_key.strip()) < 16:
            raise ValueError("La clave secreta JWT (SLA_JWT_SECRET) debe tener al menos 16 caracteres.")
        self._secret = secret_key.strip().encode("utf-8")

    def create_token(self, payload: Dict, ttl_seconds: int = 86400) -> str:
        now = int(time.time())
        header = {"alg": "HS256", "typ": "JWT"}
        body = dict(payload)
        body["iat"] = now
        body["exp"] = now + max(60, int(ttl_seconds))

        header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
        body_b64 = _b64url_encode(json.dumps(body, separators=(",", ":")).encode("utf-8"))
        signing_input = f"{header_b64}.{body_b64}".encode("ascii")

        sig = hmac.new(self._secret, signing_input, hashlib.sha256).digest()
        sig_b64 = _b64url_encode(sig)
        return f"{header_b64}.{body_b64}.{sig_b64}"

    def verify_token(self, token: str) -> Optional[Dict]:
        if not token or not isinstance(token, str):
            return None
        try:
            parts = token.strip().split(".")
            if len(parts) != 3:
                return None
            header_b64, body_b64, sig_b64 = parts

            header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
            if header.get("alg") != "HS256":
                return None

            signing_input = f"{header_b64}.{body_b64}".encode("ascii")
            expected_sig = hmac.new(self._secret, signing_input, hashlib.sha256).digest()
            provided_sig = _b64url_decode(sig_b64)
            if not hmac.compare_digest(expected_sig, provided_sig):
                return None

            payload = json.loads(_b64url_decode(body_b64).decode("utf-8"))
            if not isinstance(payload, dict):
                return None

            exp = payload.get("exp")
            if exp is None or int(exp) < int(time.time()):
                return None

            return payload
        except (ValueError, TypeError, KeyError, UnicodeDecodeError) as exc:
            logger.debug("Token JWT inválido o corrupto: %s", exc)
            return None
