# ADR-0006: Extracción por Puntuación de Confianza, Soporte de `_` y Revisión Manual

- **Estado:** Aceptado
- **Fecha:** 2026-12-11

## Contexto
El extractor de códigos (`src/domain/code_extractor.py`) validaba únicamente tokens estrictos `[A-Z0-9]{6,18}` en líneas aisladas de la sección de códigos. Como resultado, cupones reales con guion bajo interno (como `2026_YEAR3ND`) quedaban excluidos tanto de la detección automática en YouTube como del canje manual. Además, cualquier formato atípico (guion medio, longitud superior a 18 caracteres o aparición fuera de la sección principal) quedaba silenciosamente descartado sin dar visibilidad al usuario, aunque tampoco debía enviarse automáticamente a Netmarble para no comprometer el escudo Anti-Ban.

## Decisión
1. **Reglas de formato ampliadas y seguras (`CodeExtractor.is_valid_coupon_format`):**
   - Ampliar la longitud válida a `6–24` caracteres y permitir guiones bajos internos (`^[A-Z0-9]+(?:_[A-Z0-9]+)*$`), exigiendo al menos una letra para descartar fechas puramente numéricas (`2026_12_11`) y bloqueando códigos de idioma (`ES_ES`, `PT_BR`, etc.).
   - Permitir múltiples encabezados consecutivos de vigencia (`(Válido hasta el ...)`) sin consumir el tope de líneas (`MAX_SECTION_LINES = 50`) y soportar prefijos etiquetados (`Código: ...`) o listas separadas por comas dentro de la sección.
2. **Clasificación heurística por niveles (`CodeCandidate` en `src/domain/entities.py`):**
   - `CodeExtractor.analyze_description()` devuelve `(high_codes, review_candidates)`.
   - **`HIGH` (>= 70 puntos):** Códigos dentro de la sección de códigos (o en líneas dedicadas estrictas si no hay encabezado), únicos elegibles para el canje automático en `AutoClaimService`.
   - **`REVIEW` (45–69 puntos):** Candidatos atípicos (por ejemplo con guion medio `-` o detectados en texto fuera de la sección antes de bloques de cierre/capítulos). **Nunca** se envían automáticamente a `NetmarbleClient`.
3. **Aprobación manual explícita en UI y API (`AutoClaimService` + `index.html`):**
   - Exponer `review_candidates` en `VideoMetadata`, `SQLiteRepository.get_last_processed_video()` y `/api/youtube/videos`.
   - Mostrar los candidatos `REVIEW` en el panel web con su porcentaje de confianza, motivos y botones para aprobar y canjear en 1 clic (`POST /api/claims/manual`) o copiarlos al campo manual.
   - Habilitar `allow_hyphen=True` en `redeem_manual_codes()` y actualizar la validación en vivo del campo manual en `index.html`.

## Consecuencias
- Los códigos reales con guiones bajos como `2026_YEAR3ND` se detectan y reclaman automáticamente con normalidad.
- Los formatos atípicos o mencionados fuera de la lista estándar aparecen para revisión humana sin elevar el riesgo de enviar palabras falsas a Netmarble.
