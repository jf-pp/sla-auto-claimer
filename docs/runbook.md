# Runbook: SLA Auto-Claimer

Guía operativa mínima para inicializar, ejecutar y probar este proyecto en una máquina limpia o al retomarlo.

## Requisitos

- Python `3.11+` (intérprete real instalado, evitando alias de tienda en Windows).
- Git.
- Acceso de red a YouTube (`@NomidorLeveling`) y Netmarble (`coupon.netmarble.com/sololv`) para sincronización y canjes reales.

## Inicializar

```bash
# Clonar el repositorio (si aún no está en local)
git clone https://github.com/jf-pp/sla-auto-claimer.git
cd sla-auto-claimer

# Copiar variables de entorno (opcional; nunca versionar .env)
cp .env.example .env
```

Preparar el entorno virtual reproducible (`.venv`):

- **Windows (PowerShell):**
  ```powershell
  .\scripts\setup.ps1
  ```
- **Linux / macOS:**
  ```bash
  ./scripts/setup.sh
  ```

## Ejecutar y Probar

- **Validación estructural (nombrado `.ls-lint.yml` y contexto):**
  ```powershell
  # Fallback local con git_guard.py (o `harness check --path .` si está en PATH)
  .venv\Scripts\python.exe -B .git\hooks\git_guard.py --check-all
  ```
- **Pruebas unitarias y auditoría de fronteras AST:**
  - Windows:
    ```powershell
    .venv\Scripts\python.exe -m unittest discover -s tests -v
    ```
  - Linux / macOS:
    ```bash
    .venv/bin/python -m unittest discover -s tests -v
    ```
- **Dashboard Web + API (`http://127.0.0.1:8000`):**
  ```powershell
  .venv\Scripts\python.exe main.py
  # Flags útiles: --no-browser | --host 127.0.0.1 | --port 8000
  ```
- **Modo CLI:**
  ```powershell
  .venv\Scripts\python.exe main.py --cli
  .venv\Scripts\python.exe main.py --status
  .venv\Scripts\python.exe main.py --list-videos
  .venv\Scripts\python.exe main.py --redeem <CODIGO>
  .venv\Scripts\python.exe main.py --search <CONSULTA>
  ```

## Notas rápidas

- **Configuración local (`.env`):**
  - `SLA_AUTH_ENABLED`: `false` por defecto (modo local sin login); `true` activa RBAC (`ADMIN`/`PLAYER`) y aislamiento por propietario.
  - `SLA_DEFAULT_PID`: opcional; PID de 32 caracteres hexadecimales para registro automático inicial (si se omite, no se crea cuenta por defecto).
  - `SLA_JWT_SECRET`: opcional (mínimo 16 caracteres); si se omite, se genera localmente en `data/.jwt_secret`.
  - `SLA_USE_SYSTEM_CERTS`: `true` por defecto; usa el almacén TLS nativo del sistema operativo mediante `truststore`.
- **Datos / artefactos locales:** `data/sla_claimer.db` y `data/.jwt_secret` (excluidos de Git por `.gitignore`).
- **Verificación estructural:** `.venv\Scripts\python.exe -B .git\hooks\git_guard.py --check-all` (o `harness check --path .` si está en `PATH`) y `.venv\Scripts\python.exe -m unittest discover -s tests -v`.
- **Problemas frecuentes:**
  - *Errores TLS bajo proxy o antivirus HTTPS:* mantener `SLA_USE_SYSTEM_CERTS=true`; si usas una CA propia, define `SSL_CERT_FILE` o `REQUESTS_CA_BUNDLE` (tienen prioridad automática).
  - *Alias de Microsoft Store de `python` en Windows:* ejecutar siempre `.\scripts\setup.ps1` para localizar el intérprete real e invocar comandos con `.venv\Scripts\python.exe`.
  - *Circuit Breaker activado (`HTTP 403`/`429` o `INVALID_PID`):* la cola se aborta automáticamente para proteger la IP y las cuentas; verifica el formato del PID (la cuenta con PID inválido se auto-pausa) y espera antes de reintentar en lugar de forzar peticiones repetidas.
