import logging
import os
from typing import Callable, Optional

logger = logging.getLogger(__name__)

_CUSTOM_CA_ENV_VARS = (
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE",
)

_tls_trust_configured = False


def has_custom_ca_env() -> Optional[str]:
    """Devuelve el nombre de la primera variable de CA personalizada definida y no vacía, o None."""
    for var_name in _CUSTOM_CA_ENV_VARS:
        if os.getenv(var_name, "").strip():
            return var_name
    return None


def configure_system_tls_trust(
    *,
    force: bool = False,
    injector: Optional[Callable[[], None]] = None,
) -> bool:
    """Configura Python para verificar certificados TLS contra el almacén nativo del sistema operativo.

    Mantiene la verificación estricta de certificados en todo momento y respeta cualquier
    bundle CA personalizado configurado mediante variables de entorno estándar.
    """
    global _tls_trust_configured

    if _tls_trust_configured and not force:
        return True

    use_system_certs = os.getenv("SLA_USE_SYSTEM_CERTS", "true").strip().lower()
    if use_system_certs in ("0", "false", "no", "off"):
        logger.info(
            "Uso del almacén nativo de certificados TLS deshabilitado por SLA_USE_SYSTEM_CERTS=%s.",
            use_system_certs,
        )
        return False

    custom_env = has_custom_ca_env()
    if custom_env is not None:
        logger.info(
            "Se detectó configuración CA personalizada en '%s'; se omite la inyección de truststore.",
            custom_env,
        )
        return False

    try:
        if injector is not None:
            injector()
        else:
            import truststore

            truststore.inject_into_ssl()
        _tls_trust_configured = True
        logger.info("Verificación TLS configurada con el almacén nativo de certificados del sistema.")
        return True
    except ImportError:
        logger.warning(
            "Paquete 'truststore' no disponible; ejecuta 'pip install -r requirements.txt' para habilitar "
            "la verificación TLS contra el almacén del sistema."
        )
        return False
    except Exception as exc:
        logger.warning(
            "No se pudo activar el almacén nativo de certificados (%s); se mantiene la verificación TLS estricta por defecto.",
            exc,
        )
        return False
