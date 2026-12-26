# Runbook: SLA Auto-Claimer

Guía paso a paso para instalar, iniciar y verificar **SLA Auto-Claimer** en pocos minutos.

## Requisitos previos

- **Python `3.11+`** (instalado desde python.org; evita el alias vacío de Microsoft Store en Windows).
- **Git**.
- **Acceso a internet** hacia YouTube (`@NomidorLeveling`) y Netmarble (`coupon.netmarble.com/sololv`) para sincronizar y canjear códigos reales.

---

## 1. Puesta en marcha rápida (3 pasos)

### Paso 1: Obtener el proyecto

```bash
git clone https://github.com/jf-pp/sla-auto-claimer.git
cd sla-auto-claimer
```

*(Si ya tienes el repositorio en local, basta con ubicarte en su carpeta raíz.)*

### Paso 2: Preparar el entorno virtual (`.venv`)

- **Windows (PowerShell):**
  ```powershell
  .\scripts\setup.ps1
  ```
  *Si PowerShell bloquea la ejecución del script, usa:*
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
  ```
- **Linux / macOS:**
  ```bash
  ./scripts/setup.sh
  ```

### Paso 3: Iniciar la aplicación

- **Windows (PowerShell):**
  ```powershell
  .venv\Scripts\python.exe main.py
  ```
- **Linux / macOS:**
  ```bash
  .venv/bin/python main.py
  ```

Al iniciar verás el servidor escuchando en `http://127.0.0.1:8000` y se abrirá tu navegador automáticamente **sin pantalla de login** (modo local por defecto).

- Para **no abrir el navegador** automáticamente: añade `--no-browser`.
- Si el **puerto `8000` está ocupado**: añade `--port 8080`.
- Para exponer en otra interfaz local: añade `--host <IP>`.

---

## 2. Primer uso (registrar cuenta y canjear códigos)

Elige la forma que prefieras para dar de alta tu primera cuenta de jugador (PID hexadecimal de 32 caracteres):

- **Opción A — Panel Web (recomendada):** abre `http://127.0.0.1:8000`, agrega tu cuenta con su PID y un alias, y pulsa sincronizar para buscar y canjear los códigos nuevos.
- **Opción B — Consola (CLI):**
  ```powershell
  # Registrar una cuenta y revisar su estado
  .venv\Scripts\python.exe main.py --account-add <PID_32_HEX> "Mi Cuenta"
  .venv\Scripts\python.exe main.py --status

  # Buscar códigos nuevos en @NomidorLeveling y canjearlos
  .venv\Scripts\python.exe main.py --cli

  # Otras consultas útiles
  .venv\Scripts\python.exe main.py --list-videos          # Ver últimos videos del canal
  .venv\Scripts\python.exe main.py --redeem <CODIGO>      # Canje manual
  .venv\Scripts\python.exe main.py --search <CONSULTA>    # Buscar en el historial local
  ```
  *(En Linux/macOS sustituye `.venv\Scripts\python.exe` por `.venv/bin/python`.)*
- **Opción C — Carga automática desde `.env`:** define `SLA_DEFAULT_PID` en tu archivo `.env` local (ver sección 3) para que la cuenta se registre al arrancar.

---

## 3. Configuración opcional (`.env`)

No es obligatorio crear `.env` para el uso local básico. Si necesitas personalizar puertos de cuentas, roles RBAC o TLS, copia la plantilla:

- **Windows (PowerShell):**
  ```powershell
  Copy-Item .env.example .env
  ```
- **Linux / macOS:**
  ```bash
  cp .env.example .env
  ```

| Variable | Valor por defecto | Cuándo cambiarla |
| :--- | :--- | :--- |
| `SLA_DEFAULT_PID` | *(vacío)* | Si quieres registrar automáticamente una cuenta al arrancar (PID de 32 hex; si se deja vacío no se crea ninguna). |
| `SLA_AUTH_ENABLED` | `false` | Cambia a `true` para activar login, roles `ADMIN`/`PLAYER` y aislamiento por propietario. |
| `SLA_ADMIN_USER` | `admin` | Solo si activas `SLA_AUTH_ENABLED=true` y deseas otro usuario administrador inicial. |
| `SLA_ADMIN_PASSWORD` | `cambia_esta_clave_segura` | **Obligatorio cambiarla** antes de usar `SLA_AUTH_ENABLED=true` fuera de pruebas. |
| `SLA_JWT_SECRET` | *(auto-generada)* | Opcional (mínimo 16 caracteres) para fijar tu propia clave de firma de sesiones JWT; si se omite se guarda en `data/.jwt_secret`. |
| `SLA_USE_SYSTEM_CERTS` | `true` | Mantener en `true` en equipos con proxy o antivirus HTTPS (`truststore`). Pon `false` solo si prefieres usar únicamente el bundle estándar de `certifi`. |

> Nunca subas `.env`, PIDs reales ni claves a Git.

---

## 4. Verificación y pruebas (desarrollo)

- **Suite de pruebas unitarias + auditoría de fronteras AST:**
  - Windows:
    ```powershell
    .venv\Scripts\python.exe -m unittest discover -s tests -v
    ```
  - Linux / macOS:
    ```bash
    .venv/bin/python -m unittest discover -s tests -v
    ```
- **Validación estructural (nombrado `.ls-lint.yml` y contexto):**
  ```powershell
  # Fallback local con git_guard.py (o `harness check --path .` si está en PATH)
  .venv\Scripts\python.exe -B .git\hooks\git_guard.py --check-all
  ```

---

## 5. Datos locales (fuera de Git)

Todos estos archivos se generan en local y están excluidos por `.gitignore`:

| Ruta | Contenido |
| :--- | :--- |
| `.env` | Variables de entorno locales y configuración de acceso. |
| `data/sla_claimer.db` | Base de datos SQLite con cuentas, historial de canjes y usuarios. |
| `data/.jwt_secret` | Clave local generada automáticamente para firmar JWT (si no se fija `SLA_JWT_SECRET`). |

---

## 6. Solución rápida de problemas

| Síntoma | Causa probable | Solución |
| :--- | :--- | :--- |
| PowerShell bloquea `.\scripts\setup.ps1` | Política de ejecución restringida en Windows | Ejecutar `powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1`. |
| `python` abre Microsoft Store o no encuentra paquetes | Alias de Windows o uso del Python global | Ejecutar `.\scripts\setup.ps1` y usar siempre `.venv\Scripts\python.exe`. |
| Error SSL/TLS (`unable to get local issuer certificate`) | Proxy corporativo o antivirus con inspección HTTPS | Confirmar `SLA_USE_SYSTEM_CERTS=true`; si tienes un bundle CA propio, define `SSL_CERT_FILE` o `REQUESTS_CA_BUNDLE` (tienen prioridad automática). |
| No abre `http://127.0.0.1:8000` o error de dirección en uso | Puerto `8000` ocupado por otro proceso | Iniciar con `--port 8080` (ej. `.venv\Scripts\python.exe main.py --port 8080`). |
| Se detiene el canje (Circuit Breaker: `HTTP 403`/`429` o `INVALID_PID`) | Protección automática anti-ban o PID mal formado | Revisa el formato del PID (32 hex; la cuenta inválida se auto-pausa) y espera antes de reintentar para no saturar el portal. |
