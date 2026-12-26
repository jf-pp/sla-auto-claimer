# Runbook: SLA Auto-Claimer

Guía paso a paso para instalar, iniciar y verificar **SLA Auto-Claimer** en pocos minutos.

## Requisitos previos

- **Python `3.11+`** (instalado desde python.org; evita el alias vacío de Microsoft Store en Windows).
- **Git**.
- **Acceso a internet** hacia YouTube (`@NomidorLeveling`) y Netmarble (`coupon.netmarble.com/sololv`) para sincronizar y canjear códigos reales.

---

## Paso 1: Obtener el proyecto

Clona el repositorio y entra a la carpeta raíz (si ya lo tienes en local, solo entra a la carpeta).

```powershell
git clone https://github.com/jf-pp/sla-auto-claimer.git; cd sla-auto-claimer
```

---

## Paso 2: Preparar el entorno virtual (`.venv`)

Crea el entorno virtual aislado e instala las dependencias del proyecto.

```powershell
.\scripts\setup.ps1
```

- **Si PowerShell bloquea el script:** ejecuta `powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1`.
- **En Linux / macOS:** ejecuta `./scripts/setup.sh`.

---

## Paso 3: Configurar variables locales (opcional)

No es obligatorio para el uso local básico. Si necesitas personalizar RBAC, un PID inicial o certificados TLS, copia la plantilla `.env.example` (en Linux/macOS usa `cp .env.example .env`).

```powershell
Copy-Item .env.example .env
```

Variables principales de `.env` (nunca subas `.env`, PIDs reales ni claves a Git):

- **`SLA_DEFAULT_PID`** (por defecto vacío): PID hexadecimal de 32 caracteres para registrar una cuenta automáticamente al arrancar; si se omite no se crea ninguna.
- **`SLA_AUTH_ENABLED`** (por defecto `false`): cambia a `true` para activar login, roles `ADMIN`/`PLAYER` y aislamiento por propietario.
- **`SLA_ADMIN_USER`** (por defecto `admin`): usuario administrador inicial cuando `SLA_AUTH_ENABLED=true`.
- **`SLA_ADMIN_PASSWORD`** (por defecto `cambia_esta_clave_segura`): **obligatorio cambiarla** antes de activar `SLA_AUTH_ENABLED=true` fuera de pruebas.
- **`SLA_JWT_SECRET`** (por defecto auto-generada): clave propia opcional (mínimo 16 caracteres) para firmar JWT; si se omite se guarda en `data/.jwt_secret`.
- **`SLA_USE_SYSTEM_CERTS`** (por defecto `true`): usa el almacén TLS nativo del sistema operativo (`truststore`) para proxies o antivirus HTTPS; pon `false` solo si prefieres usar únicamente el bundle estándar de `certifi`.

---

## Paso 4: Iniciar el Dashboard Web + API

Arranca el servidor local en `http://127.0.0.1:8000` (en Linux/macOS usa `.venv/bin/python main.py`). El navegador se abrirá automáticamente **sin pantalla de login**.

```powershell
.venv\Scripts\python.exe main.py
```

- **Sin abrir el navegador:** añade `--no-browser`.
- **Si el puerto `8000` está ocupado:** añade `--port 8080`.
- **Otra interfaz local:** añade `--host <IP>`.

---

## Paso 5: Registrar tu primera cuenta

Puedes agregar tu cuenta (PID hexadecimal de 32 caracteres) directamente desde el **Panel Web** en `http://127.0.0.1:8000` (recomendado), o desde consola con este comando:

```powershell
.venv\Scripts\python.exe main.py --account-add <PID_32_HEX> "Mi Cuenta"
```

- **En Linux / macOS:** sustituye `.venv\Scripts\python.exe` por `.venv/bin/python`.
- **Alternativa automática:** define `SLA_DEFAULT_PID` en `.env` (ver Paso 3).

---

## Paso 6: Ejecutar sincronización o canje desde consola (opcional)

Si prefieres usar la aplicación sin abrir el panel web, busca códigos nuevos en `@NomidorLeveling` y canjéalos desde consola:

```powershell
.venv\Scripts\python.exe main.py --cli
```

Otros comandos CLI útiles (en Linux/macOS usa `.venv/bin/python`):

- **Ver cuentas y estadísticas:** `.venv\Scripts\python.exe main.py --status`
- **Ver últimos videos del canal:** `.venv\Scripts\python.exe main.py --list-videos`
- **Canjear código manual:** `.venv\Scripts\python.exe main.py --redeem <CODIGO>`
- **Buscar en historial local:** `.venv\Scripts\python.exe main.py --search <CONSULTA>`

---

## Verificación y pruebas (desarrollo)

### Ejecutar suite de pruebas y auditoría AST

Ejecuta las pruebas unitarias y las reglas de fronteras entre capas (en Linux/macOS usa `.venv/bin/python -m unittest discover -s tests -v`).

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### Validar nombrado (`.ls-lint.yml`) y contexto

Ejecuta el validador estructural local (o `harness check --path .` si `harness` está instalado en `PATH`).

```powershell
.venv\Scripts\python.exe -B .git\hooks\git_guard.py --check-all
```

---

## Datos locales (excluidos de Git)

Todos estos archivos se generan en local y están protegidos por `.gitignore`:

- **`.env`**: variables de entorno locales y configuración de acceso.
- **`data/sla_claimer.db`**: base de datos SQLite con cuentas, historial de canjes y usuarios.
- **`data/.jwt_secret`**: clave local generada automáticamente para firmar JWT (si no se fija `SLA_JWT_SECRET`).

---

## Solución rápida de problemas

- **PowerShell bloquea `.\scripts\setup.ps1`:** política de ejecución restringida en Windows. Ejecuta `powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1`.
- **`python` abre Microsoft Store o no encuentra paquetes:** alias vacío de Windows o uso del Python global. Ejecuta `.\scripts\setup.ps1` y usa siempre `.venv\Scripts\python.exe`.
- **Error SSL/TLS (`unable to get local issuer certificate`):** proxy corporativo o antivirus con inspección HTTPS. Confirma `SLA_USE_SYSTEM_CERTS=true`; si usas un bundle CA propio, define `SSL_CERT_FILE` o `REQUESTS_CA_BUNDLE` (tienen prioridad automática).
- **No abre `http://127.0.0.1:8000` o puerto en uso:** otro proceso ocupa el puerto `8000`. Inicia con `.venv\Scripts\python.exe main.py --port 8080`.
- **Se detiene el canje (Circuit Breaker: `HTTP 403`/`429` o `INVALID_PID`):** protección automática anti-ban o PID mal formado. Revisa que el PID tenga 32 caracteres hexadecimales (la cuenta inválida se auto-pausa) y espera antes de reintentar para no saturar el portal.
