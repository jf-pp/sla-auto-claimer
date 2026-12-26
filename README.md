# Solo Leveling: ARISE — Auto-Claimer (Arquitectura por Capas + Escudo Anti-Ban)

Sistema automatizado en Python para extraer los códigos del canal de YouTube [@NomidorLeveling](https://www.youtube.com/@NomidorLeveling/videos) y canjearlos de forma segura en el portal oficial de Netmarble ([coupon.netmarble.com/sololv](https://coupon.netmarble.com/sololv)).

---

## 🏗️ Arquitectura por Capas (Clean / Layered Architecture)

El proyecto está dividido en **4 capas desacopladas** para que la lógica de negocio, la extracción de códigos, el control de acceso (RBAC) y las reglas anti-baneo sean independientes de cómo se muestran o consumen los datos (**Interfaz Web**, **API REST** o **CLI en Consola**):

```text
sla-auto-claimer/
├── .github/workflows/
│   └── ci.yml                              # Pipeline CI de pruebas y auditoría AST
├── docs/adr/                               # Architecture Decision Records
├── scripts/
│   ├── setup.ps1                           # Bootstrap reproducible .venv (Windows)
│   └── setup.sh                            # Bootstrap reproducible .venv (Linux/macOS)
├── src/
│   ├── domain/                             # 1. CAPA DE DOMINIO (Solo librería estándar)
│   │   ├── entities.py                     # PlayerAccount, AccountSummary, VideoMetadata, ClaimRecord, User, ActorContext
│   │   ├── exceptions.py                   # DomainError, ValidationError, NotFoundError, ConflictError, Auth*Error
│   │   ├── ports.py                        # Interfaces ABC: IVideoProvider, ICouponRedeemer, IStorageRepository, IPasswordHasher, ITokenProvider
│   │   ├── rbac.py                         # Roles (ADMIN / PLAYER) y permisos granulares (recurso:acción)
│   │   ├── code_extractor.py               # Parser por confianza (HIGH/REVIEW) con soporte '_' y filtro anti-basura
│   │   └── translations.py                 # Traducción al español de respuestas y recompensas de Netmarble
│   │
│   ├── application/                        # 2. CAPA DE APLICACIÓN (Casos de Uso)
│   │   ├── account_service.py              # Gestión multi-cuenta (validación PID, CRUD, import/export, aislamiento por dueño)
│   │   ├── audit_helper.py                 # Registro centralizado de eventos de auditoría
│   │   ├── auth_service.py                 # Autenticación, RBAC ADMIN/PLAYER y trazabilidad
│   │   ├── claim_service.py                # Orquestador con deduplicación, catch-up, búsqueda, autocompletado, Triple Jitter y Circuit Breaker
│   │   └── scheduler_service.py            # Programador automático con variación aleatoria (±25 min)
│   │
│   ├── infrastructure/                     # 3. CAPA DE INFRAESTRUCTURA (Adaptadores Externos)
│   │   ├── database/sqlite_repo.py         # Persistencia SQLite multi-cuenta, usuarios, auditoría y migraciones versionadas
│   │   ├── netmarble/netmarble_client.py   # Flujo 2 pasos (GET /reward + POST /coupon) + cookies reales
│   │   ├── security/jwt_provider.py        # JWT HS256 con librería estándar (hmac + hashlib)
│   │   ├── security/password_hasher.py     # Hashing PBKDF2-HMAC-SHA256 (stdlib)
│   │   ├── security/tls_trust.py           # Verificación TLS contra el almacén nativo del SO (truststore)
│   │   └── youtube/youtube_provider.py     # Lector RSS XML oficial (0% ban) + selector por ID/URL + fallback yt-dlp
│   │
│   └── presentation/                       # 4. CAPA DE PRESENTACIÓN (UI Web, API REST y CLI)
│       ├── api_routes.py                   # Endpoints REST con FastAPI y traducción HTTP de DomainError
│       ├── cli.py                          # Interfaz de línea de comandos
│       └── web/templates/index.html        # Dashboard Web interactivo
│
├── tests/
│   ├── test_architecture_audit.py          # Auditoría AST de fronteras entre capas, imports, print() y secretos
│   ├── test_architecture_and_antiban.py    # Pruebas unitarias de dominio, anti-ban, búsqueda, catch-up y RBAC
│   ├── test_code_extractor_scoring.py      # Pruebas de extracción por confianza, '_' y revisión manual
│   ├── test_dashboard_polling.py           # Pruebas del filtro de logs y polling adaptativo del dashboard
│   └── test_tls_trust.py                   # Pruebas de configuración TLS con almacén nativo del sistema
├── main.py                                 # Raíz de composición e inicio de la aplicación
├── pyproject.toml                          # Metadatos del paquete y dependencias
└── requirements.txt
```

---

## ✨ Funcionalidades Principales

- **Gestión Multi-Cuenta (`AccountService`):** Registro, edición por ID (con migración en cascada de historial), pausado/activación, exportación/importación JSON, estadísticas por cuenta y puesta al día (*Catch-Up*) con códigos activos conocidos.
- **Selector Interactivo de Videos (`YouTubeProvider`):** Lista los últimos 15 videos del canal vía Feed Atom/RSS XML o permite analizar/canjear un video específico por ID o URL.
- **Búsqueda y Autocompletado en Historial:** Consulta por código, recompensa, mensaje o estado, con sugerencias instantáneas que muestran qué cuentas activas tienen aún pendiente cada código.
- **Traducciones y Diagnóstico en Español (`ResponseTranslator`):** Traduce mensajes en coreano/inglés de Netmarble y nombres de recompensas, conservando el mensaje original como respaldo ante textos nuevos.
- **Control de Acceso por Roles y Aislamiento (`RBAC` opcional):**
  - Activado mediante `SLA_AUTH_ENABLED=true` en `.env` (por defecto `false` para uso local directo).
  - Roles `ADMIN` (gestión global, usuarios y auditoría) y `PLAYER` (aislamiento estricto de sus propios PIDs e historial).

---

## 🛡️ Precauciones Anti-Baneo Implementadas

1. **YouTube Zero-Ban (`YouTubeProvider`):**
   - **Sin Scraping HTML bruto:** Utiliza prioritariamente el **Feed Atom/RSS XML público** de YouTube, que incluye el `<media:description>` completo sin pasar por bloqueos antibot, y usa `yt-dlp` en modo `skip_download=True` únicamente como respaldo de metadatos.
   - **Caché de `video_id`:** Si el video ya fue procesado para todas las cuentas activas del actor, el sistema omite peticiones adicionales.
2. **Netmarble Anti-Ban (`NetmarbleClient` + `AutoClaimService`):**
   - **Flujo Oficial en 2 Pasos:**
     1. `GET https://coupon.netmarble.com/sololv` (Warm-up de sesión y cookies).
     2. `GET /api/coupon/reward?...` (Pre-validación del código y obtención del premio).
     3. Micro-pausa humana (`1.5 – 3.2 s`) + `POST /api/coupon` para confirmar el envío al buzón del juego.
   - **Deduplicación Local por Cuenta `(account_pid, coupon_code)`:** Nunca se envía dos veces el mismo código para la misma cuenta.
   - **Bloqueo Global de Códigos Expirados/Inválidos:** Si un código responde `EXPIRED` o `INVALID` en una cuenta, queda marcado globalmente y **no se intenta en las demás cuentas**.
   - **Triple Jitter:** `1.5–3.2 s` entre validación y confirmación, `9.0–17.5 s` entre códigos y `25.0–45.0 s` + limpieza de cookies al cambiar de cuenta.
   - **Circuit Breaker:** Ante `HTTP 403`, `HTTP 429` o `PID Inválido`, aborta inmediatamente toda la cola.

---

## 🚀 Instalación Reproducible y Uso

### 1. Preparar entorno virtual (`.venv`)

- **Windows (PowerShell):**
  ```powershell
  .\scripts\setup.ps1
  ```
- **Linux / macOS:**
  ```bash
  ./scripts/setup.sh
  ```

### 2. Configurar variables locales (opcional)

Copia `.env.example` a `.env` y ajusta tu configuración (`SLA_DEFAULT_PID`, `SLA_AUTH_ENABLED`, `SLA_ADMIN_PASSWORD`, `SLA_JWT_SECRET`, `SLA_USE_SYSTEM_CERTS`). Nunca subas `.env`, `data/*.db` ni `data/.jwt_secret` a Git.

### 3. Iniciar la Interfaz Gráfica (Dashboard Web + API)

- **Windows:**
  ```powershell
  .venv\Scripts\python.exe main.py
  ```
- **Linux / macOS:**
  ```bash
  .venv/bin/python main.py
  ```
Se abrirá automáticamente en tu navegador en `http://127.0.0.1:8000`.

### 4. Usar en Modo Consola (CLI)

- Buscar en `@NomidorLeveling` y reclamar códigos nuevos:
  ```powershell
  .venv\Scripts\python.exe main.py --cli
  ```
- Listar últimos videos o analizar un video específico:
  ```powershell
  .venv\Scripts\python.exe main.py --list-videos
  .venv\Scripts\python.exe main.py --cli --video <VIDEO_ID_O_URL>
  ```
- Canjear códigos manualmente o buscar en historial local:
  ```powershell
  .venv\Scripts\python.exe main.py --redeem HUNT3RGU1DE SLARISE2026
  .venv\Scripts\python.exe main.py --search HUNT3R
  ```
- Gestionar cuentas, poner al día o ver estadísticas:
  ```powershell
  .venv\Scripts\python.exe main.py --status
  .venv\Scripts\python.exe main.py --account-add <PID_32_HEX> "Mi Cuenta"
  .venv\Scripts\python.exe main.py --account-catchup <PID_32_HEX>
  ```

### 5. Ejecutar Pruebas y Auditoría de Fronteras AST

- **Windows:**
  ```powershell
  .venv\Scripts\python.exe -m unittest discover -s tests -v
  ```
- **Linux / macOS:**
  ```bash
  .venv/bin/python -m unittest discover -s tests -v
  ```
