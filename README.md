# Solo Leveling: ARISE — Auto-Claimer (Arquitectura por Capas + Escudo Anti-Ban)

Sistema automatizado en Python para extraer los códigos del último video del canal de YouTube [@NomidorLeveling](https://www.youtube.com/@NomidorLeveling/videos) y canjearlos de forma segura en el portal oficial de Netmarble ([coupon.netmarble.com/sololv](https://coupon.netmarble.com/sololv)).

---

## 🏗️ Arquitectura por Capas (Clean / Layered Architecture)

El proyecto está dividido en **4 capas desacopladas** para que la lógica de negocio, la extracción de códigos y las reglas anti-baneo sean independientes de cómo se muestran o consumen los datos (**Interfaz Web**, **API REST** o **CLI en Consola**):

```text
sla-auto-claimer/
├── data/
│   └── sla_claimer.db                  # Base de datos SQLite (Cuentas, Caché Videos, Historial)
├── src/
│   ├── domain/                         # 1. CAPA DE DOMINIO (Sin dependencias externas)
│   │   ├── entities.py                 # PlayerAccount, VideoMetadata, ClaimRecord, ClaimStatus
│   │   ├── ports.py                    # Interfaces: IVideoProvider, ICouponRedeemer, IStorageRepository
│   │   └── code_extractor.py           # Parser inteligente con filtro de Stopwords anti-basura
│   │
│   ├── application/                    # 2. CAPA DE APLICACIÓN (Casos de Uso)
│   │   ├── account_service.py          # Gestión multi-cuenta (1 activa ahora, N en el futuro)
│   │   ├── claim_service.py            # Orquestador con deduplicación, Triple Jitter y Circuit Breaker
│   │   └── scheduler_service.py        # Programador automático con variación aleatoria (±25 min)
│   │
│   ├── infrastructure/                 # 3. CAPA DE INFRAESTRUCTURA (Adaptadores Externos)
│   │   ├── database/sqlite_repo.py     # Persistencia SQLite multi-cuenta
│   │   ├── youtube/youtube_provider.py # Lector RSS XML oficial (0% ban) + fallback yt-dlp metadata
│   │   └── netmarble/netmarble_client.py # Flujo 2 pasos (GET /reward + POST /coupon) + cookies reales
│   │
│   └── presentation/                   # 4. CAPA DE PRESENTACIÓN (UI Web, API REST y CLI)
│       ├── api_routes.py               # Endpoints REST con FastAPI
│       ├── cli.py                      # Interfaz de línea de comandos
│       └── web/templates/index.html    # Dashboard Web interactivo
│
├── tests/
│   └── test_architecture_and_antiban.py # Pruebas unitarias de arquitectura y protecciones anti-ban
├── main.py                             # Raíz de composición e inicio de la aplicación
└── requirements.txt
```

---

## 🛡️ Precauciones Anti-Baneo Implementadas

1. **YouTube Zero-Ban (`YouTubeProvider`)**:
   * **Sin Scraping HTML bruto**: Utiliza prioritariamente el **Feed Atom/RSS XML público** de YouTube (`https://www.youtube.com/feeds/videos.xml?channel_id=...`), que incluye el `<media:description>` completo sin pasar por bloqueos antibot, y usa `yt-dlp` en modo `skip_download=True` únicamente como respaldo de metadatos.
   * **Caché de `video_id`**: Si el último video de `@NomidorLeveling` ya fue procesado para tus cuentas activas, el sistema omite cualquier tráfico adicional.
2. **Netmarble Anti-Ban (`NetmarbleClient` + `AutoClaimService`)**:
   * **Flujo Oficial en 2 Pasos**:
     1. `GET https://coupon.netmarble.com/sololv` (Warm-up de sesión y cookies).
     2. `GET /api/coupon/reward?gameCode=sololv&couponCode=...&langCd=ES_ES&pid=...` (Pre-validación del código y obtención del nombre del premio).
     3. Micro-pausa humana (`1.5 a 3.2 s`) + `POST /api/coupon` para confirmar el envío al buzón del juego.
   * **Deduplicación Local por Cuenta `(account_pid, coupon_code)`**: Nunca se envía dos veces el mismo código para la misma cuenta.
   * **Bloqueo Global de Códigos Expirados/Inválidos**: Si un código responde `EXPIRED` o `INVALID` en tu primera cuenta, queda marcado globalmente y **no se intenta en las demás cuentas**.
   * **Triple Jitter (Retardo Aleatorio Humano)**:
     * `1.5 – 3.2 s` entre pre-validación y confirmación.
     * `9.0 – 17.5 s` entre un código y el siguiente.
     * `25.0 – 45.0 s` + **limpieza total de cookies de sesión** al cambiar entre distintas cuentas (`pid`).
   * **Circuit Breaker**: Si Netmarble devuelve `HTTP 403`, `HTTP 429` o error de `PID Inválido`, aborta inmediatamente toda la cola.

---

## 🚀 Instalación y Uso

1. **Instalar dependencias**:
   ```bash
   pip install -r requirements.txt
   ```

2. **Iniciar la Interfaz Gráfica (Dashboard Web + API)**:
   ```bash
   python main.py
   ```
   Se abrirá automáticamente en tu navegador en `http://127.0.0.1:8000`.

3. **Usar en Modo Consola (CLI / Automatización silenciosa)**:
   * Buscar en `@NomidorLeveling` y reclamar códigos nuevos:
     ```bash
     python main.py --cli
     ```
   * Canjear uno o más códigos manualmente desde consola:
     ```bash
     python main.py --redeem HUNT3RGU1DE SLARISE2026
     ```
   * Ver estado de cuentas y estadísticas:
     ```bash
     python main.py --status
     ```
