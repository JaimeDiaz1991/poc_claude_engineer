# Plan ARQ-92
1. `MISSION.md` (ARQ), `docs/misiones/BOLO.md` (en el motor: el repo de BOLO queda fuera de este PR) y `FACTORY_RULES.md`.
2. `autonomia` 0-3 (por defecto 1) validada en `config_proyecto.py`; ARQ=2, BOLO=1.
3. El despachador añade misión y reglas al prompt; planificador y revisor las leen.
4. Documentación y tests.

Decisión: el nivel es declarativo; no cambia el comportamiento de fusión (no está en los criterios de aceptación).
