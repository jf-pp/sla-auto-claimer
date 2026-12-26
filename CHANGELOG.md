# Changelog

Todos los cambios notables de este proyecto se documentan en este archivo siguiendo el formato [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y [Semantic Versioning](https://semver.org/lang/es/).

## [1.3.0] - 2026-12-25

### Added
- **Confianza TLS nativa del sistema operativo (`truststore`, `SLA_USE_SYSTEM_CERTS`, ADR-0004):** activación en el arranque manteniendo verificación estricta y respetando variables CA personalizadas.
- **Extracción por puntuación de confianza y revisión manual (ADR-0006):** soporte de guiones bajos internos en `CodeExtractor`, clasificación `HIGH`/`REVIEW` y visualización/aprobación manual de candidatos en UI y API.
- **Metadatos y validación estructural del repositorio:** `project.meta.yaml`, `docs/STATUS.md`, `docs/runbook.md`, `.ls-lint.yml`, regla `data/*.db-shm` en `.gitignore` y auditoría AST de bloques `except` silenciosos con cobertura ampliada a `docs/`, `scripts/` y `.github/workflows/`.

### Changed
- **Polling adaptativo del dashboard y logs limpios (ADR-0005):** reemplazo de `setInterval` fijo por polling consciente de visibilidad y filtrado selectivo de `GET /api/dashboard 200` en `uvicorn.access`.
- **Convenciones y empaquetado:** incorporación del scope `docs` en `CONTRIBUTING.md`, sección `[tool.setuptools.packages.find]` en `pyproject.toml` y alineación de comentarios en `.github/workflows/ci.yml`.

## [1.2.0] - 2026-12-06

### Added
- **Control de acceso RBAC (`ADMIN` / `PLAYER`) opcional (`SLA_AUTH_ENABLED`):**
  - Autenticación con hashing PBKDF2-HMAC-SHA256 y tokens JWT HS256 implementados con librería estándar de Python.
  - Aislamiento estricto por propietario (`owner_user_id`) para cuentas, historial, búsqueda, sugerencias y puesta al día.
  - Registro de auditoría (`audit_logs`) y panel administrativo en Web UI, API REST y CLI (`--user-list`, `--user-add`, `--user-role`).
- **Gestor avanzado multi-cuenta:** Validación estricta de formato PID (32 hex), edición por ID con migración en cascada del historial, exportación/importación JSON, estadísticas por cuenta y puesta al día (*Catch-Up*) con códigos activos conocidos.
- **Selector interactivo de videos:** Listado de los últimos 15 videos de `@NomidorLeveling` vía Feed Atom/RSS XML y selección por ID o URL (`--list-videos`, `--video`).
- **Búsqueda y autocompletado en historial:** Consulta por código, recompensa, mensaje o estado (`--search`, `/api/history/search`, `/api/history/suggestions`) con indicación de cuentas activas pendientes.
- **Traducciones y diagnóstico (`ResponseTranslator`):** Traducción al español de mensajes en coreano/inglés y nombres de recompensas de Netmarble con respaldo del mensaje original.
- **Jerarquía de excepciones de dominio (`src/domain/exceptions.py`):** `DomainError`, `ValidationError`, `NotFoundError`, `ConflictError`, `AuthenticationError` y `AuthorizationError` con mapeo HTTP (`400`/`401`/`403`/`404`/`409`) en FastAPI.
- **Calidad, reproducibilidad y documentación:** Auditoría estática AST (`tests/test_architecture_audit.py`), workflow CI en GitHub (`.github/workflows/ci.yml`), `pyproject.toml`, scripts de setup `.venv` (`scripts/setup.ps1`, `scripts/setup.sh`) y ADRs en `docs/adr/`.

### Changed
- Centralización del registro de auditoría en `src/application/audit_helper.py` y configuración de logging estructurado en `main.py`.
- Versionado de migraciones puntuales de SQLite mediante `PRAGMA user_version` y cierre determinístico de conexiones vía `@contextmanager`.
- Protección del bucle de `SchedulerService` ante excepciones inesperadas para evitar la caída silenciosa del hilo en segundo plano.
- Priorización de la detección de códigos inválidos (`잘못된 쿠폰 번호입니다`) antes de `ALREADY_USED` cuando Netmarble devuelve `errorCode 24004`, y mejora de `CodeExtractor` para códigos con dígitos iniciales (ej. `25THANNIV`).

### Security
- Eliminación del PID por defecto hardcodeado en `main.py`, `AccountService`, `.env.example`, UI y pruebas unitarias (uso exclusivo de `SLA_DEFAULT_PID` desde `.env` local o placeholders sintéticos).
- Carga automática de `.env` local y generación local de `data/.jwt_secret` fuera de Git.
- Eliminación de bloques `except Exception: pass` silenciosos en capas internas y raíz de composición.

## [1.0.0] - 2026-11-29

### Added
- Versión inicial de **SLA Auto-Claimer** con arquitectura limpia en 4 capas (`domain`, `application`, `infrastructure`, `presentation`).
- Extractor de códigos con filtro anti-basura (`CodeExtractor`), proveedor RSS/yt-dlp (`YouTubeProvider`), cliente Netmarble en 2 pasos (`NetmarbleClient`) con Triple Jitter y Circuit Breaker, persistencia SQLite, Dashboard FastAPI y modo CLI.
