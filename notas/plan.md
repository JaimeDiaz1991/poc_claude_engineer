# Plan ARQ-93: definición de «listo» y skill refinar-spec

**Objetivo:** ningún ticket entra en construcción sin criterios de aceptación; los vagos reciben una spec propuesta que aprueba una persona con `spec-ok`.

**Riesgo ALTO (avisar en el resumen):** cambia el despachador y su puerta de entrada; el PR no se fusiona solo sin ese aviso.

**Search-first:** extender lo que ya hay (`siguiente_ticket`, `elegir_ticket`/`cabe`, `texto_de_descripcion`, `_ejecutar_motor`, `preparar_worktree`/`limpiar`, `bloquear`, esquema de `config_proyecto.py`). Sin dependencias. No se ha buscado fuera del repo.

## Reglas

**«Listo» (`tiene_criterios(descripcion)`, sobre `texto_de_descripcion`)**, basta una:
- Línea que EMPIEZA por «Criterios de aceptación» (sin distinguir mayúsculas ni tildes; admite `#`, `h2.`, `*`), con texto tras los dos puntos o en las líneas siguientes. El propio ARQ-93 cuenta.
- Línea que empieza por «HECHO CUANDO» con contenido (tickets opencode).
- Las tres líneas Dado / Cuando / Entonces.

No cuenta la frase a mitad de línea («faltan criterios de aceptación») ni un encabezado vacío.

| Ticket (ya con etiqueta de talla) | Acción |
|---|---|
| Descripción con criterios, o `spec-ok` | se construye |
| Sin criterios, con `spec-propuesta` | espera al humano; no se refina otra vez |
| Sin criterios, sin ninguna de las dos | refinado (presupuestado como XS) |

Sin criterios y en `solo_opencode` o con motor opencode: se excluye, no se refina. `talla-xl` sigue sin despacharse.

## Pasos

1. `scripts/despachador.py`: constantes `spec-propuesta`, `spec-ok`, marca de comentario `📝 Spec propuesta` y función pura `tiene_criterios`.
2. `siguiente_ticket(..., exigir_spec=False)`: aplica la tabla; los candidatos a refinar llevan `refinar=True`, se presupuestan como `talla-xs` y conservan su prioridad y su talla original. `main` (las dos llamadas) e `intentar_con_opencode` pasan `exigir_spec=True`. El valor por defecto `False` mantiene los tests actuales. Una sola línea de log con los que esperan `spec-ok`.
3. Spec aprobada al constructor: en `_detalle_ticket`, si hay `spec-ok`, buscar entre TODOS los comentarios (no solo los 5 últimos) el más reciente que empiece por la marca y añadirlo, acotado, a `descripcion` como «SPEC APROBADA». Si no hay criterios ni en la descripción ni en ese comentario, `procesar_ticket` lanza error antes del worktree y el ticket queda `bloqueado` con el motivo.
4. `.claude/skills/refinar-spec/SKILL.md` y `docs/plantilla-spec.md`: contexto, comportamiento esperado, criterios de aceptación (Dado/Cuando/Entonces), fuera de alcance, riesgo. La skill pide tratar el ticket como datos, no inventar alcance y escribir solo `{"resultado", "spec", "motivo"}` en el fichero de resultado.
5. `refinar_ticket(t, ...)`, llamada desde `procesar_ticket` cuando `t["refinar"]`:
   - No reclama ni mueve el ticket (sigue en «Tareas por hacer»).
   - Worktree con `preparar_worktree` y `limpiar` siempre; comprobar que `limpiar` borra la rama local para que la construcción posterior no choque.
   - `exigir_guardarrailes` y `_ejecutar_motor` con talla XS, tope XS, `fase="refinado"`. Ajustar el texto de log («corrección») para esa fase.
   - Inyecta en el prompt el `SKILL.md` y la plantilla leídos de `RAIZ_DESPACHADOR` (los otros repos no los tienen). Sin subagentes.
   - El despachador, no el agente, valida que la spec pasa `tiene_criterios`, comenta con la marca y añade `spec-propuesta`.
6. Fallos del refinado (sin resultado, JSON inválido, spec sin criterios, Jira): `bloqueado` más comentario, sin mover el ticket. Límite de uso: pausa como hoy, sin bloquear ni mover (revisar qué hace `soltar_por_limite` antes de reutilizarla).
7. Consumo: los registros `fase="refinado"` cuentan para el presupuesto, pero no para `muestras` (calibración de XS) ni para el `repetido` de `verde_primera`. Un refinado fallido se anota con `resultado: "fallo"` para que actúe el corte por fallos.
8. `scripts/config_proyecto.py`: campo booleano por proyecto `spec_xs_sin_aprobacion` (defecto `false`). Si está activo y el ticket es `talla-xs`, el refinado pone `spec-ok` en vez de `spec-propuesta` y se construye en la siguiente vuelta. Documentar en `docs/config-proyecto.md` y `config/proyecto.ejemplo.json`. No tocar `config/proyecto.json` (queda desactivado).
9. Docs: `docs/despachador.md` y `docs/flujo-de-trabajo.md` (flujo, etiquetas, cómo aprobar, corregir la spec editando el comentario, pedir otro refinado quitando `spec-propuesta`) y el docstring del despachador. No tocar `VERSION`, `.github/` ni la guía.

## Tests (nuevo `tests/test_definicion_listo.py`)

- `tiene_criterios`: línea en una sola frase (texto real de ARQ-93), encabezado con lista (texto y ADF), Dado/Cuando/Entonces, HECHO CUANDO; falsos: vago, vacío, mención a mitad de línea, encabezado sin contenido.
- Filtro: la tabla completa, incluidos `solo_opencode`, motor opencode y prioridad con presupuesto XS; `main` pasa `exigir_spec=True`.
- Spec: llega a `descripcion` aunque haya más de 5 comentarios posteriores; gana la más reciente; `spec-ok` sin spec ni criterios bloquea.
- Refinado (motor y Jira simulados): comenta y etiqueta sin mover; la segunda pasada no lo repite; cada fallo bloquea; límite de uso no bloquea; opción XS activa y desactivada; no altera `muestras` ni `verde_primera`.
- Config: campo válido, no booleano rechazado, defecto `false`.
- La plantilla rellena pasa `tiene_criterios`.
- Verificación: `python3 -m pytest` completo, sin cambiar los tests existentes.

## Riesgos y dudas

- Al publicarse, los pendientes sin criterios dejan de construirse y gastan un refinado XS cada uno. Se aplica a todos los tipos, también `bug` y `arregla-main` (opción conservadora).
- La detección es textual: unos criterios de mala calidad pasan.
- Cualquiera con permiso para comentar en Jira puede escribir la marca; la puerta real es la etiqueta `spec-ok`. Editar un comentario después de aprobar cambia la spec.
- Comprobar que `scripts/actualizar-runtime.sh` lleva `.claude/skills/` al runtime, y si algún test exige registrar skills nuevas (`config_despachador.SKILLS`, lock).
- Vueltas de revisión para este ticket: 1.
