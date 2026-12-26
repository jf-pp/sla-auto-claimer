# Guía de Git: Estrategia de Ramas y Estándar de Commits

Este proyecto sigue una arquitectura limpia tanto en el código (**Layered Architecture**) como en el control de versiones (**Git Flow Simplificado + Conventional Commits**).

---

## 1. Arquitectura de Ramas (Branching Model)

Utilizamos una estructura estándar de dos ramas principales permanentes y ramas temporales de trabajo por capa o funcionalidad:

```mermaid
flowchart LR
    main["main (Producción Estable)"]
    develop["develop (Integración)"]
    feat["feature/* (Nuevas funciones)"]
    fix["fix/* (Corrección de bugs)"]
    hotfix["hotfix/* (Parches urgentes en main)"]

    main --> develop
    develop --> feat
    feat -->|Merge / PR| develop
    develop --> fix
    fix -->|Merge / PR| develop
    develop -->|Release estable| main
    main --> hotfix
    hotfix -->|Merge| main
    hotfix -->|Merge| develop
```

### Ramas Permanentes
* **`main`**: Contiene únicamente versiones estables, probadas y listas para usarse (`v1.0.0`, `v1.1.0`, etc.). Nunca se programa directamente sobre `main`.
* **`develop`**: Rama principal de integración donde se unen las nuevas características antes de pasar a `main`.

### Ramas de Trabajo (Nomenclatura Estándar)
Siempre se crean a partir de `develop` (excepto `hotfix/*` que sale de `main`):
* **`feature/<capa>-<descripcion>`**: Para nuevas funcionalidades.
  * Ejemplo: `feature/application-multi-account-import`
  * Ejemplo: `feature/presentation-discord-webhook`
  * Ejemplo: `feature/domain-new-code-regex`
* **`fix/<capa>-<descripcion>`**: Para corregir errores detectados en `develop`.
  * Ejemplo: `fix/infrastructure-netmarble-korean-codes`
* **`hotfix/<descripcion>`**: Para arreglos urgentes directamente sobre `main` (ej. si Netmarble cambia la URL de la API).
* **`chore/<descripcion>`** o **`docs/<descripcion>`**: Para mantenimiento, dependencias o documentación.

---

## 2. Estándar de Commits (Conventional Commits)

Todos los mensajes de commit deben seguir el formato estándar **Conventional Commits** mapeando el `<alcance>` (*scope*) a la **capa de la arquitectura** modificada:

```text
<tipo>(<capa/alcance>): <descripción breve en imperativo>

[cuerpo opcional explicando el qué y el porqué]
```

### Tipos Permitidos (`<tipo>`)
| Tipo | Uso |
| :--- | :--- |
| **`feat`** | Nueva característica o funcionalidad |
| **`fix`** | Corrección de un bug o error |
| **`refactor`** | Cambio de código que no añade funcionalidad ni corrige un bug (limpieza de arquitectura) |
| **`test`** | Adición o corrección de pruebas unitarias / integración |
| **`docs`** | Cambios únicamente en documentación (`README.md`, `CONTRIBUTING.md`) |
| **`chore`** | Configuración, `.gitignore`, `requirements.txt`, scripts de soporte |

### Alcances por Capa (`<capa/alcance>`)
Para mantener coherencia con nuestra **Arquitectura por Capas**, usa siempre uno de estos alcances:
* `domain`: Cambios en `src/domain/` (`entities`, `exceptions`, `ports`, `rbac`, `code_extractor`, `translations`).
* `application`: Cambios en `src/application/` (`claim_service`, `account_service`, `auth_service`, `scheduler_service`, `audit_helper`).
* `infrastructure`: Cambios en `src/infrastructure/` (`netmarble_client`, `youtube_provider`, `sqlite_repo`, `security/`).
* `presentation`: Cambios en `src/presentation/` (`api_routes`, `cli`, `web/templates`).
* `tests`: Cambios en `tests/` (pruebas unitarias y auditoría AST de arquitectura).
* `docs`: Cambios en `docs/` (`docs/STATUS.md`, `docs/adr/`), `README.md`, `CONTRIBUTING.md` y `CHANGELOG.md`.
* `config` / `core`: Cambios en `main.py`, `.gitignore`, `.ls-lint.yml`, `project.meta.yaml`, `requirements.txt`, `pyproject.toml`, `scripts/` y `.github/workflows/`.
* `release`: Preparación de versiones y `CHANGELOG.md` (`chore(release): prepare vX.Y.Z`).

### Ejemplos de Commits Limpios
* `feat(domain): add coupon code extractor with anti-ban stopwords filter`
* `feat(infrastructure): implement SQLite repository and Netmarble 2-step client`
* `fix(infrastructure): handle Netmarble errorCode 200 and Korean responses`
* `feat(application): implement multi-account auto claim and scheduler services`
* `feat(presentation): add FastAPI dashboard UI and CLI mode`
* `test(core): add unit tests for layered architecture and circuit breaker`

---

## 3. Flujo de Trabajo Diario con Git

1. **Moverte a la rama de desarrollo e iniciar una nueva mejora**:
   ```bash
   git checkout develop
   git checkout -b feature/presentation-telegram-notifier
   ```
2. **Hacer commits atómicos por capa**:
   ```bash
   git add src/domain/ports.py
   git commit -m "feat(domain): add INotifier port interface"
   ```
3. **Validar pruebas unitarias y fronteras AST antes de integrar en `develop`**:
   ```powershell
   .venv\Scripts\python.exe -m unittest discover -s tests -v
   ```
4. **Integrar de vuelta en `develop` cuando esté probado**:
   ```bash
   git checkout develop
   git merge --no-ff feature/presentation-telegram-notifier
   git branch -d feature/presentation-telegram-notifier
   ```
5. **Publicar versión estable en `main`**:
   ```bash
   git checkout main
   git merge --no-ff develop -m "release: v1.1.0"
   git tag -a v1.1.0 -m "Release v1.1.0"
   ```
