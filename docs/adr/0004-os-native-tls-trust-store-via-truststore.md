# ADR-0004: Verificación TLS con el Almacén Nativo del Sistema Operativo (`truststore`)

- **Estado:** Aceptado
- **Fecha:** 2026-12-11

## Contexto
En entornos Windows, macOS o Linux con antivirus, VPN o proxies corporativos que realizan inspección HTTPS, Python (`requests`, `urllib3` y `yt-dlp`) utiliza por defecto el bundle estático de `certifi` y falla con `SSLCertVerificationError: unable to get local issuer certificate` aunque el sistema operativo ya confíe en la Autoridad Certificadora (CA) correspondiente. Desactivar la verificación TLS (`verify=False`, `nocheckcertificate` o `CERT_NONE`) no es aceptable porque deja las conexiones expuestas a suplantación.

## Decisión
1. **Adaptador de confianza TLS en Infraestructura (`src/infrastructure/security/tls_trust.py`):**
   - Incorporar `configure_system_tls_trust()` y `has_custom_ca_env()` para activar `truststore.inject_into_ssl()` desde la raíz de composición (`main.py`, en `build_application_container()` tras cargar `.env` y antes de instanciar `YouTubeProvider` y `NetmarbleClient`).
   - Declarar `truststore>=0.10.0` en `requirements.txt` y `pyproject.toml`, manteniendo en todo momento la validación estricta (`ssl.CERT_REQUIRED` y `check_hostname=True`).
2. **Prioridad de configuración y degradación segura:**
   - Respetar con prioridad cualquier bundle CA configurado explícitamente mediante `SSL_CERT_FILE`, `SSL_CERT_DIR`, `REQUESTS_CA_BUNDLE` o `CURL_CA_BUNDLE`.
   - Exponer `SLA_USE_SYSTEM_CERTS` (por defecto `true`) en `.env.example` para permitir desactivar la inyección si el usuario prefiere el comportamiento estándar de `certifi`.
   - Si `truststore` no está instalado o falla al inicializarse, registrar una advertencia y conservar la verificación TLS estricta por defecto sin degradar nunca a `CERT_NONE`.
3. **Pruebas unitarias (`tests/test_tls_trust.py`):**
   - Validar la activación por defecto, la idempotencia, el respeto de variables CA personalizadas, el manejo seguro de excepciones y la verificación estricta (`CERT_REQUIRED` + `check_hostname=True`) en `truststore.SSLContext`.

## Consecuencias
- Tanto `YouTubeProvider` (`requests` y `yt-dlp`) como `NetmarbleClient` validan certificados contra el almacén nativo del sistema operativo (Windows CryptoAPI, macOS Keychain, OpenSSL del sistema) sin debilitar la seguridad TLS ni exigir exportación manual de archivos `.pem`.
- Quien utilice un bundle CA personalizado mediante variables de entorno estándar conserva su configuración intacta.
