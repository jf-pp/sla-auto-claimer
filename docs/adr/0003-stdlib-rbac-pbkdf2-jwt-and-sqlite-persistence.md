# ADR-0003: RBAC Multi-Usuario y Criptografía con Librería Estándar + SQLite

- **Estado:** Aceptado
- **Fecha:** 2026-12-06

## Contexto
La aplicación nació como herramienta local monousuario, pero evolucionó para soportar múltiples jugadores aislados (`PLAYER`) y administración centralizada (`ADMIN`) activable opcionalmente vía `SLA_AUTH_ENABLED`. En Windows, añadir dependencias criptográficas nativas compiladas (como `bcrypt` o `cryptography`) puede complicar la portabilidad.

## Decisión
1. **Criptografía 100% `stdlib`:**
   - Hashing de contraseñas con `PBKDF2-HMAC-SHA256` (`hashlib.pbkdf2_hmac`, 600,000 iteraciones por defecto, sal aleatoria por usuario y comparación en tiempo constante `hmac.compare_digest`).
   - Sesiones JWT `HS256` firmadas con `hmac` + `hashlib.sha256` y expiración (`exp`), usando `SLA_JWT_SECRET` o una clave generada localmente en `data/.jwt_secret` (excluida de Git).
2. **RBAC y Aislamiento por Propietario:**
   - Roles `ADMIN` y `PLAYER` definidos en `src/domain/rbac.py` con permisos atómicos `recurso:acción`.
   - `ActorContext` verifica permisos y propiedad (`owner_user_id`) en la capa de `Application`.
   - Modo local compatible hacia atrás mediante `SLA_AUTH_ENABLED=false` (resuelve actor `ADMIN` local sin pantalla de login).
3. **Persistencia SQLite (`SQLiteRepository`):**
   - Conexiones cerradas determinísticamente vía `@contextmanager` y `finally` para evitar bloqueos de archivos en Windows.
   - Migraciones no destructivas (`PRAGMA table_info` + `PRAGMA user_version`).

## Consecuencias
- Cero dependencias externas de criptografía o motores de base de datos para desplegar en Windows, Linux o macOS.
- Si en el futuro se migra a PostgreSQL o a un proveedor OAuth externo, basta reemplazar los adaptadores en `src/infrastructure/` manteniendo intactos los puertos en `src/domain/ports.py`.
