# ADR-0005: Polling Adaptativo del Dashboard y Filtrado de Logs de Acceso

- **Estado:** Aceptado
- **Fecha:** 2026-12-11

## Contexto
La interfaz web (`src/presentation/web/templates/index.html`) ejecutaba un `setInterval` fijo cada `2.5 s` contra `GET /api/dashboard`, generando tráfico HTTP local constante incluso cuando el motor estaba en reposo o la pestaña del navegador permanecía oculta. Además, `uvicorn` registraba cada una de esas peticiones en consola (`GET /api/dashboard HTTP/1.1 200 OK`), ocultando eventos relevantes como llamadas a YouTube, canjes o errores.

## Decisión
1. **Polling adaptativo y consciente de visibilidad (`src/presentation/web/templates/index.html`):**
   - Sustituir `setInterval` por `setTimeout` encadenado (`scheduleNextDashboardPoll()` y `stopDashboardPolling()`) con guarda de concurrencia (`isDashboardFetchInFlight`) para evitar peticiones solapadas.
   - Consultar cada `2.5 s` (`DASHBOARD_POLL_ACTIVE_MS`) únicamente mientras `is_running` sea `true` o durante una ventana de arranque de `8 s` (`DASHBOARD_ACTIVE_BOOST_MS`) tras disparar sincronización, canje manual o catch-up; pasar a `15 s` (`DASHBOARD_POLL_IDLE_MS`) en reposo.
   - Pausar por completo el polling cuando `document.visibilityState === 'hidden'` o cuando la sesión requiera autenticación, y reanudarlo al volver a mostrar la pestaña.
2. **Filtrado selectivo en `uvicorn.access` (`main.py`):**
   - Definir `DashboardPollingLogFilter` y `_build_uvicorn_log_config()` sobre una copia profunda de `uvicorn.config.LOGGING_CONFIG` para suprimir únicamente registros `GET /api/dashboard` (con o sin query string) con estado `200`, preservando errores (`4xx`/`5xx`) y el resto de endpoints.
3. **Pruebas unitarias (`tests/test_dashboard_polling.py`):**
   - Comprobar el comportamiento del filtro de logs, la validez de `logging.config.dictConfig` sin mutar el diccionario global de `uvicorn` y la presencia del polling adaptativo en el template web.

## Consecuencias
- Se reduce drásticamente el tráfico HTTP local en reposo y se elimina por completo en pestañas ocultas, conservando seguimiento en tiempo real durante ejecuciones activas.
- La consola del servidor permanece limpia y enfocada en operaciones de negocio y errores reales.
