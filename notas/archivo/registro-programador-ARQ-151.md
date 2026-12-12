# Registro del programador: ARQ-151 (Fase A)

## Hecho
- `scripts/prompt-agente.md`: sección «modo hallazgos» tras el marcador `<!-- MODO:hallazgos -->` (lo anterior no cambia).
- `scripts/despachador.py`:
  - `plantilla_de(texto, modo)`, `PROMPT_HALLAZGOS_POR_DEFECTO` (fallback si el repo no trae el marcador), `prompt_hallazgos` (hallazgos delimitados con `=====HALLAZGOS=====`, acotados a 6000 caracteres, delimitador neutralizado).
  - `_ejecutar_motor` extraído de `lanzar_agente` sin cambio de comportamiento (los tests existentes no se tocaron).
  - `lanzar_opencode(..., fases=...)`: con `fases` no borra `notas/hallazgos.md`.
  - `gastado_en_ticket`, `tope_restante`, `ErrorTope` (umbral 0.05 $eq); `muestras()`/`aviso_talla` ignoran registros `fase == "correccion"`; `gastado()` los suma.
  - `corregir_con_programador`, `ErrorSinCambios`, `resumen_fallo`, `verificar_con_correccion` (cableada en `main()`), `ErrorGuardarrailes` (subclase de RuntimeError; no se corrige en bucle).
  - `anotar_resultado`: `verde_primera` False si `t["vueltas"]`; `anotar_coste_real` suma `t["logs_extra"]`.
- Tests: `tests/test_correccion_despachador.py` (36 nuevos).

## Decisiones
- `t["inicio"]` solo lo fija la ejecución completa; `t["inicio_ticket"]` marca el inicio para el tope acumulado.
- Las vueltas escriben su resultado en `LOGS/<clave>-resultado-vN.json` y su log en `LOGS/<clave>-vN-<fecha>.log` (no cambia la firma de `corregir_con_programador`).
- En el bucle de ARQ-151 `corregir_con_programador` se llama con `verificar_fn` nulo, porque el propio bucle verifica en la iteración siguiente (evita ejecutar pytest dos veces). Por defecto (Fase B) sí verifica.
- Fallo final: el mensaje es el del último intento más «(tras 2 vueltas de corrección)».
- Registros de corrección: campos `fase`, `vuelta`, `origen`; el registro de la ejecución completa queda idéntico a antes.
- Con opencode, los hallazgos también se escriben en `notas/hallazgos.md` (se commitea con el resto de `notas/`).
- Mínimo de remanente 0.05 $eq (no el 25 % sugerido en el riesgo 4 del plan).

## Resultado
`python3 -m pytest -q`: 517 passed.

## Pendiente
- Fase B (ARQ-149), README/CLAUDE.md, VERSION: no tocados.

## Vuelta 1

- Hallazgo 1 (seguridad): `lanzar_agente` captura la plantilla «hallazgos» de `scripts/prompt-agente.md` ANTES de lanzar al agente y la guarda en `t["plantilla_hallazgos"]`; `corregir_con_programador` usa esa copia (o `PROMPT_HALLAZGOS_POR_DEFECTO`) y ya no lee el worktree. `prompt_hallazgos` convierte KeyError/IndexError/ValueError de formato en `RuntimeError` claro. La copia se excluye del `format` del prompt completo.
- Hallazgo 2 (truncado): nuevo `acotar(texto, limite)`, una sola truncación que conserva el final y no pasa del límite; la usan `prompt_hallazgos`, `resumen_fallo` (cabecera + cola, total <= MAX_HALLAZGOS) y el fichero `notas/hallazgos.md` de opencode.
- Tests nuevos: plantilla modificada no se usa, fallback sin copia, llave suelta -> RuntimeError, captura previa en lanzar_agente; `test_hallazgo_acotado` ahora exige total <= MAX_HALLAZGOS y el final presente.
- `python3 -m pytest -q`: 521 passed.
