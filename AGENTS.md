# Reglas del Proyecto: SLA Auto-Claimer

## 1. Arquitectura por Capas Obligatoria
Todo cambio en el código debe respetar estrictamente la separación en 4 capas:
- `src/domain/`: Entidades, puertos (interfaces `ABC`) y reglas de negocio puras (`CodeExtractor`). Prohibido importar librerías externas (`requests`, `fastapi`, `sqlite3`).
- `src/application/`: Casos de uso y servicios (`AutoClaimService`, `AccountService`, `SchedulerService`). Solo depende de `src/domain/`.
- `src/infrastructure/`: Adaptadores concretos (`SQLiteRepository`, `YouTubeProvider`, `NetmarbleClient`). Implementan los puertos de `src/domain/ports.py`.
- `src/presentation/`: Puntos de entrada y vistas (`api_routes.py`, `cli.py`, `web/templates/index.html`). Solo consumen servicios de `src/application/`.

## 2. Flujo de Trabajo con Git (Activar Skill `git-layered-workflow`)
**CADA VEZ que realices un cambio, agregues una función o corrijas un bug en este proyecto:**
1. Lee y aplica la skill `git-layered-workflow` ubicada en `.agents/skills/git-layered-workflow/SKILL.md`.
2. **Ramas (Git Flow Simplificado)**:
   - Nunca hagas commits de desarrollo directamente sobre `main`.
   - Trabaja sobre `develop` o crea ramas temáticas `feature/<capa>-<descripcion>` o `fix/<capa>-<descripcion>`.
3. **Commits Atómicos por Capa (`Conventional Commits`)**:
   - Usa siempre el formato `<tipo>(<capa>): <descripción>` donde `<capa>` sea `domain`, `application`, `infrastructure`, `presentation`, `tests` o `config`.
   - Si un cambio abarca múltiples capas, realiza commits separados en orden de dependencia (`domain` -> `infrastructure` -> `application` -> `presentation` -> `tests`/`docs`).
4. **Seguridad y Anti-Baneo**:
   - Verifica siempre con `git status` que ningún archivo `.env`, base de datos `data/*.db` o credencial personal (`PID`) sea incluido en un commit.
