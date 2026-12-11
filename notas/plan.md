# Plan ARQ-81: sprint semanal con cierre y resumen (talla M)

## Objetivo
Generar cada viernes 16:00 un resumen semanal «para humanos» (hecho, gastado, incidencias, comparación) en `notas/sprints/`, reutilizando `scripts/informe_consumo.py`, y comentarlo en la épica ARQ-66.

## Hallazgos
- `scripts/informe_consumo.py` ya expone `informe(registros, config, ahora, factores, estados_log, semana_pasada)` con total, presupuesto, por_talla/proyecto/ticket, fallidas, topes_superados y `semanas` (comparación). Salida `--semana-pasada --json --html`.
- `scripts/resumen-semanal.sh` es solo un wrapper de `informe_consumo.py`; el plist `dev.agentes-lab.resumen` no está en el repo (vive en launchd, fuera del repo).

## Pasos
1. Crear `scripts/sprint.py` (puro, sin red) con `construir_sprint(inf, inf_anterior, tickets)`: calcula días restantes, gastado vs presupuesto, abordados, bloqueados y arrastrados. Verificable con datos de ejemplo.
2. Añadir `a_markdown(sprint)`: release notes por proyecto (ticket, resumen, versión), gasto total y por proyecto/talla vs presupuesto, incidencias (fallidas, topes superados), éxito a la primera (ejecuciones sin fallo / tickets) y delta vs sprint anterior. Incluir un marcador `<!-- diagnostico ARQ-128 -->` donde ARQ-128 añadirá su sección.
3. `main()` de `sprint.py`: `--semana-pasada`, `--json`, `--comentar`. Escribe `notas/sprints/AAAA-Wss.md` (un solo fichero por semana, sobrescribe si existe, idempotente). Los tickets Finalizada con versión se obtienen con una función inyectable que llama a `jira` (solo el job la usa; en tests es un doble).
4. Con `--comentar`, publicar el markdown como comentario en ARQ-66 (inyectable, falla sin romper el fichero generado).
5. Integrar en `scripts/resumen-semanal.sh`: tras el informe existente, ejecutar `sprint.py --semana-pasada --comentar` (el job ya corre a esa hora). Sin duplicar lógica de consumo.
6. (Opcional, solo si es barata) Vista de sprint en la oficina: añadir en `scripts/oficina.py` un campo `sprint` en su JSON (días restantes, gastado/presupuesto, contadores) y una tarjeta simple en `web/`. Si exige tocar más de ~30 líneas en la web, dejarlo como ticket aparte.
7. Documentar en README (sección breve) y dejar `notas/sprints/.gitkeep`.

## Tests (`tests/test_sprint.py`)
- Días restantes y cierre de semana alineados con `config.reinicio` (vie 16, Madrid), incluido el cambio de hora.
- Clasificación abordados/bloqueados/arrastrados con tickets de ejemplo.
- Markdown: contiene secciones, versiones por proyecto, delta vs anterior, marcador de ARQ-128; semana vacía sin errores.
- Idempotencia: dos ejecuciones producen el mismo único fichero.
- Fallo de Jira o del comentario: el fichero se escribe y el código de salida no rompe el job.
- Un test existente vigila que no haya correos en `scripts/`: no incluir datos personales.
- Suite completa `pytest tests/` en verde.

## Riesgos y dudas
- El plist `dev.agentes-lab.resumen` no está en el repo: confirmar si invoca `resumen-semanal.sh`; si no, el orquestador debe ajustarlo a mano (no es un fichero a crear aquí).
- Solapes con ARQ-106 y ARQ-76: no tocar el cálculo de consumo ni las alertas; solo consumir `informe()`.
- Definir «abordado» exige la fecha de resolución y la fixVersion desde Jira (JQL), con campos a validar.
- «Éxito a la primera» necesita un criterio sobre los registros (ticket con una sola ejecución sin fallo); confirmar que los registros lo permiten.
- Los subagentes no tocan Jira: la consulta y el comentario solo corren en el job.
