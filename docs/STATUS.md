# Estado del Proyecto: SLA Auto-Claimer

- **Última actualización:** 2026-12-25

## Estado actual

- Versión estable `v1.3.0` en `main` sincronizada con `develop` (`57` archivos validados con `CheckAll OK`).
- Arquitectura `clean-layered` (Nivel C) con entorno reproducible Python (`.venv`).
- Suite de pruebas y auditoría AST en verde (`35/35` pruebas en `tests/`, incluyendo verificación de fronteras entre capas, imports sin usar, `print()` fuera de `presentation/`, bloques `except` silenciosos, referencias externas indebidas y patrones de secretos).
- Cambios incluidos en `v1.3.0` (desde `v1.2.0`):
  - Verificación TLS contra el almacén nativo del sistema operativo mediante `truststore` (`SLA_USE_SYSTEM_CERTS`).
  - Polling adaptativo consciente de visibilidad en el dashboard web y filtrado selectivo de logs `GET /api/dashboard 200` en `uvicorn.access`.
  - Extracción de códigos con puntuación de confianza (`HIGH` / `REVIEW`), soporte de guiones bajos internos y candidatos de revisión manual en API y UI.
  - Adopción de metadatos estructurados (`project.meta.yaml`), reglas de nombrado (`.ls-lint.yml`) y validación de contexto en `docs/STATUS.md`.

## Módulos existentes

- `src/domain/`: `entities.py`, `exceptions.py`, `ports.py`, `rbac.py`, `code_extractor.py`, `translations.py`.
- `src/application/`: `account_service.py`, `audit_helper.py`, `auth_service.py`, `claim_service.py`, `scheduler_service.py`.
- `src/infrastructure/`:
  - `database/sqlite_repo.py`
  - `netmarble/netmarble_client.py`
  - `security/jwt_provider.py`, `security/password_hasher.py`, `security/tls_trust.py`
  - `youtube/youtube_provider.py`
- `src/presentation/`: `api_routes.py`, `cli.py`, `web/templates/index.html`.
- `main.py`: raíz de composición, carga de `.env`, trust store TLS, CLI y servidor web `uvicorn`.
- `tests/`:
  - `test_architecture_audit.py`
  - `test_architecture_and_antiban.py`
  - `test_code_extractor_scoring.py`
  - `test_dashboard_polling.py`
  - `test_tls_trust.py`
- `scripts/`: `setup.ps1`, `setup.sh`.
- `.github/workflows/ci.yml`: pipeline CI de pruebas y auditoría AST.
- `docs/runbook.md`: guía operativa de requisitos, inicialización, ejecución, pruebas y resolución de problemas frecuentes.
- `docs/adr/`: registros de decisiones arquitectónicas `0001` a `0006`.

## Decisiones tomadas

- Perfil arquitectónico: `clean-layered`, Nivel `C`, perfil de desarrollo `python` (`.venv`).
- ADRs vigentes:
  - [ADR-0001](./adr/0001-layered-architecture-and-ast-boundaries.md): Arquitectura por 4 capas estricta y auditoría AST.
  - [ADR-0002](./adr/0002-netmarble-two-step-antiban-and-circuit-breaker.md): Flujo Anti-Ban en 2 pasos para Netmarble, RSS XML y Circuit Breaker.
  - [ADR-0003](./adr/0003-stdlib-rbac-pbkdf2-jwt-and-sqlite-persistence.md): RBAC multi-usuario y criptografía con librería estándar + SQLite.
  - [ADR-0004](./adr/0004-os-native-tls-trust-store-via-truststore.md): Verificación TLS con el almacén nativo del sistema operativo (`truststore`).
  - [ADR-0005](./adr/0005-adaptive-dashboard-polling-and-access-log-filtering.md): Polling adaptativo del dashboard y filtrado de logs de acceso.
  - [ADR-0006](./adr/0006-confidence-scored-code-extraction-and-manual-review.md): Extracción por puntuación de confianza, soporte de `_` y revisión manual.

## Siguiente paso

- Publicar `main`, `develop` y el tag `v1.3.0` en `origin` (`git push origin main develop --tags`) cuando se solicite explícitamente.
- Continuar con nuevas funcionalidades o mejoras en ramas temáticas desde `develop`.
- Evaluar consolidar una única fuente de dependencias (`requirements.txt` vs `pyproject.toml`) y habilitar `ruff`/`mypy` cuando se estabilicen las dependencias.
