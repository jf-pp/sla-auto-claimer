---
name: git-layered-workflow
description: >-
  Enforces a clean Git workflow aligned with Layered Architecture (Domain,
  Application, Infrastructure, Presentation). Activate this skill EVERY TIME
  files are created, modified, refactored, or committed in a Git repository to
  ensure proper branch creation (Git Flow: main, develop, feature/*, fix/*,
  hotfix/*), atomic layer-scoped Conventional Commits, and pre-commit secret/DB
  safety checks.
---

# Git Layered Architecture Workflow Skill

Use this procedure **every time you make code or documentation changes** in the repository to guarantee a clean, standard, and maintainable Git history aligned with the project's **Layered Architecture**.

---

## 1. Branching Strategy (Simplified Git Flow)

Never commit new features or bug fixes directly on `main`. Before modifying files or committing changes, check the active branch:

```bash
git status -sb
```

### Branch Rules
1. **`main`**: Production-ready stable releases only (tagged as `vX.Y.Z`). Never commit directly to `main`.
2. **`develop`**: Primary integration branch. Small maintenance changes (`chore`, `docs`) may be committed on `develop`, or merged via topic branches.
3. **Working / Topic Branches**: When implementing a new feature or bug fix, branch off `develop` using the layer prefix:
   * **Features**: `feature/<layer>-<short-slug>`
     * Examples: `feature/domain-new-coupon-rules`, `feature/infrastructure-proxy-rotation`, `feature/presentation-discord-alerts`
   * **Bug Fixes**: `fix/<layer>-<short-slug>`
     * Examples: `fix/infrastructure-netmarble-timeout`, `fix/application-duplicate-filter`
   * **Urgent Production Fixes (from `main`)**: `hotfix/<short-slug>`
   * **Refactoring / Maintenance**: `refactor/<layer>-<short-slug>` or `chore/<short-slug>`

---

## 2. Atomic Layer-Scoped Commits (Conventional Commits)

Do **not** mix unrelated changes across all layers into a single massive commit when they represent distinct logical steps. Stage and commit changes **atomically per layer** following the **Conventional Commits** specification:

```text
<type>(<scope>): <imperative summary in lowercase>
```

### Allowed `<type>` Values
* **`feat`**: A new capability or feature.
* **`fix`**: A bug fix.
* **`refactor`**: Code restructuring without changing external behavior.
* **`test`**: Adding or updating unit/integration tests.
* **`docs`**: Documentation changes (`README.md`, `CONTRIBUTING.md`, docstrings).
* **`chore`**: Dependencies, `.gitignore`, build scripts, or configuration.

### Required `<scope>` Values (Mapped to Architecture Layers)
Always match `<scope>` to the directory/layer being modified:

| Layer / Directory | `<scope>` | What belongs here |
| :--- | :--- | :--- |
| `src/domain/` | **`domain`** | Entities, value objects, enums, ports (interfaces), pure business logic (`code_extractor.py`). |
| `src/application/` | **`application`** | Use cases, orchestrators (`claim_service.py`, `account_service.py`, `scheduler_service.py`). |
| `src/infrastructure/` | **`infrastructure`** | External adapters: SQLite repository, YouTube RSS/yt-dlp provider, Netmarble HTTP client. |
| `src/presentation/` | **`presentation`** | FastAPI routes, Web Dashboard (`index.html`), CLI (`cli.py`). |
| `tests/` | **`tests`** | Unit and integration test suites. |
| Root (`main.py`, configs) | **`core`** or **`config`** | Dependency injection entrypoint, `.gitignore`, `requirements.txt`, skills/rules. |

---

## 3. Step-by-Step Execution Procedure on Every Change

Whenever you finish making a change requested by the user:

### Step 1 — Verify Architectural Boundaries & Safety
1. Check modified and untracked files:
   ```bash
   git status -s
   ```
2. **Security & Anti-Ban Audit**: Verify that **NO** sensitive files are staged:
   * Never stage `data/*.db`, `data/*.sqlite`, `data/*.json`, or `.env` files containing real player `PID`s or session cookies.

### Step 2 — Run Automated Verification
Run the project's unit tests (if Python is available in the environment) or verify syntax before committing:
```bash
python -m unittest discover -s tests -v
```

### Step 3 — Stage & Commit Atomically by Layer
If a task touched multiple layers (e.g., `domain`, `infrastructure`, and `presentation`), group the staging by layer in dependency order:
1. Stage and commit `src/domain/` (`<type>(domain): ...`)
2. Stage and commit `src/infrastructure/` (`<type>(infrastructure): ...`)
3. Stage and commit `src/application/` (`<type>(application): ...`)
4. Stage and commit `src/presentation/` and `main.py` (`<type>(presentation): ...`)
5. Stage and commit `tests/` or docs (`test(tests): ...` / `docs(core): ...`)

*(Note: If the change is a single tightly-coupled small fix across 2 files, a single commit with the primary layer scope is acceptable).*

### Step 4 — Verify Clean History
Confirm the working tree is clean and inspect the latest commits:
```bash
git log -n 5 --oneline --decorate
```
