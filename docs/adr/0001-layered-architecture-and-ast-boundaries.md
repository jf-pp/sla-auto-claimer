# ADR-0001: Arquitectura por 4 Capas Estricta y Auditoría AST

- **Estado:** Aceptado
- **Fecha:** 2026-12-06

## Contexto
El sistema expone la misma lógica de negocio (extracción de códigos, deduplicación, RBAC y protección anti-ban) a través de una API REST/Web con FastAPI y una interfaz CLI. Se requiere garantizar que las reglas de negocio y la seguridad no se acoplen a frameworks web ni a detalles de SQLite o HTTP.

## Decisión
Adoptar una arquitectura estricta de 4 capas ensamblada en una única raíz de composición (`main.py`):
1. `src/domain/`: Entidades, excepciones (`DomainError`), puertos `ABC` y reglas puras. Cero dependencias externas (solo librería estándar de Python).
2. `src/application/`: Casos de uso y orquestadores que dependen únicamente de `src/domain/`.
3. `src/infrastructure/`: Adaptadores concretos (SQLite, Netmarble HTTP, YouTube RSS/yt-dlp, criptografía PBKDF2/JWT) que implementan los puertos del dominio sin depender de `Application` ni `Presentation`.
4. `src/presentation/`: API REST (`FastAPI`), UI Web y CLI consumiendo exclusivamente servicios de `Application` y traduciendo `DomainError` a códigos HTTP o mensajes de consola.

Se incorpora `tests/test_architecture_audit.py` (análisis estático AST con librería estándar) y su ejecución automática en `.github/workflows/ci.yml`.

## Consecuencias
- Cualquier violación de fronteras entre capas, import sin usar o `print()` fuera de `presentation/` falla en pruebas locales y en CI antes de integrarse.
- Las pruebas unitarias de `Application` pueden sustituir adaptadores reales por fakes en memoria (`FakeVideoProvider`, `FakeCouponRedeemer`) sin red ni navegador.
