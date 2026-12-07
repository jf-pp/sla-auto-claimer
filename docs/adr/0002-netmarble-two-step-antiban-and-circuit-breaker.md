# ADR-0002: Flujo Anti-Ban en 2 Pasos para Netmarble, RSS XML y Circuit Breaker

- **Estado:** Aceptado
- **Fecha:** 2026-12-06

## Contexto
Los portales de cupones de Netmarble aplican controles WAF/Rate-Limit (`HTTP 403`/`429`) y el scraping HTML directo de YouTube puede disparar bloqueos antibot o CAPTCHAs. Además, enviar peticiones repetidas con códigos expirados o PIDs inválidos desde múltiples cuentas incrementa el riesgo de bloqueo de IP o cuenta.

## Decisión
1. **YouTube Zero-Ban (`YouTubeProvider`):** Consultar prioritariamente el feed Atom/RSS XML oficial del canal (1 petición limpia por los últimos 15 videos con descripción completa) y mantener `yt-dlp` con `skip_download=True` únicamente como respaldo de metadatos.
2. **Netmarble en 2 pasos (`NetmarbleClient`):** Replicar el flujo oficial del navegador: warm-up de sesión (`GET /sololv`), pre-validación (`GET /api/coupon/reward`), micro-pausa humana (`1.5–3.2 s`) y confirmación (`POST /api/coupon`) solo si la pre-validación fue exitosa.
3. **Orquestación defensiva (`AutoClaimService`):**
   - Deduplicación local por `(account_pid, coupon_code)` en SQLite.
   - Marcado global de códigos muertos (`EXPIRED`/`INVALID`) para omitirlos en el resto de cuentas.
   - Triple Jitter entre pasos, códigos y cuentas, con limpieza de cookies (`reset_session`) al cambiar de PID.
   - Circuit Breaker inmediato ante `HTTP 403`, `HTTP 429` o `INVALID_PID` (auto-pausando la cuenta con PID inválido).

## Consecuencias
- El canje es deliberadamente pausado cuando hay múltiples códigos o cuentas, priorizando la seguridad de la IP y de los PIDs.
- El historial local en SQLite actúa como caché persistente para evitar tráfico redundante.
