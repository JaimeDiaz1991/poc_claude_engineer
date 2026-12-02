# Plan CONV-4: añadir la escala Rankine

## Objetivo
Añadir Rankine ("R", alias "rankine") como cuarta escala del conversor en Python (`src/temperatura.py`) y JS (`web/temperatura.js`) con paridad bit a bit, y ofrecerla como °R en los desplegables de la web.

## Contexto relevante del repo
- Python y JS mantienen la misma tabla de alias, cero absoluto y fórmulas directas (sin escala intermedia), con el mismo orden de operaciones. `tests-js/temperatura.test.js` tiene una tabla `PARIDAD_PYTHON` con resultados exactos (`repr()` de Python) que JS debe reproducir con `Object.is`.
- Hoy los tests de AMBOS lenguajes usan "R" y "Rankine" como ejemplos de unidad DESCONOCIDA (`tests/test_temperatura.py` l. 47 y l. 251-254; `tests-js/temperatura.test.js` l. 72). Hay que cambiarlos.
- Regla de la web (README): cualquier cambio en `web/` exige subir `VERSION` en `web/sw.js` (hoy `"v2"` -> `"v3"`) y ejecutar `npm run sellar-sw` (actualiza `tests-js/sello-sw.json`); si no, falla `tests-js/pwa.test.js`. No se añaden archivos a `web/`, así que `PRECACHE` no cambia.
- NO se toca el archivo `VERSION` de la raíz (lo sube el despachador).

## Fórmulas (literalmente iguales en Python y JS; no simplificar a `* 1.8` ni `/ 1.8`)
| Ruta | Fórmula |
|---|---|
| K -> R | `k * 9 / 5` |
| R -> K | `r * 5 / 9` |
| F -> R | `f + 459.67` |
| R -> F | `r - 459.67` |
| C -> R | `(c + 273.15) * 9 / 5` |
| R -> C | `r * 5 / 9 - 273.15` |

Cero absoluto: `CERO_ABSOLUTO["R"] = 0.0` (JS: `R: 0`), comparación estricta `<` como el resto (0 R válido, -0.0001 R error).
Comprobación de límites exactos: `-459.67 F -> 0 R`, `-273.15 C -> 0 R`, `0 K -> 0 R`, `0 R -> -459.67 F`, `0 R -> -273.15 C`, `0 R -> 0 K` (todos exactos en float).

## Pasos
1. **Tests Python primero** (`tests/test_temperatura.py`), que deben fallar:
   - `test_constante_cero_absoluto`: esperar `{"C": -273.15, "F": -459.67, "K": 0.0, "R": 0.0}`.
   - `test_unidades_validas`: añadir `"R"`, `"r"`, `"rankine"`, `"RANKINE"`, `" Rankine "` -> `"R"`.
   - `test_unidades_desconocidas`: quitar `"Rankine"` y `"R"`; añadir p. ej. `"Réaumur"`, `"Re"`, `"°R"` (ver duda 1).
   - `test_unidad_desconocida_guarda_la_entrada_original`: sustituir `" Rankine "` por otra unidad inexistente (p. ej. `" Réaumur "`).
   - `TestValoresReferencia.CASOS`: añadir referencias R: `0 K -> 0 R`, `273.15 K -> 491.67 R`, `0 C -> 491.67 R`, `100 C -> 671.67 R`, `32 F -> 491.67 R`, `212 F -> 671.67 R`, `491.67 R -> 0 C`, `491.67 R -> 32 F`, `491.67 R -> 273.15 K`, `671.67 R -> 100 C`, `0 R -> -459.67 F`, `0 R -> -273.15 C`, `0 R -> 0 K`. Misma unidad: `convertir(0, "R", "R") == 0.0`.
   - `TestCeroAbsoluto`: `0 R` aceptado hacia todos los destinos; `-0.0001 R` rechazado con `.unidad == "R"` y `.limite == 0.0`; `"rankine"` como origen da `.unidad == "R"`; límites exactos de la tabla anterior con `assertEqual`.
   - `TestDesbordamiento`: `1e308 K -> R` y `1e308 C -> R` lanzan `ErrorTemperatura` (base).
   - `test_resultado_es_float` e ida y vuelta: ampliar los bucles de `"CFK"` a `"CFKR"` (16 combinaciones / 12 rutas).
   Verificar: `python3 -m pytest -q` falla solo en los tests nuevos/cambiados.
2. **Implementación Python** (`src/temperatura.py`): `CERO_ABSOLUTO["R"] = 0.0`; alias `"r": "R", "rankine": "R"` en `_ALIAS`; las 6 fórmulas nuevas en `_FORMULAS`; actualizar docstring del módulo, de `UnidadDesconocidaError` y de `normalizar_unidad` ("C", "F", "K" o "R"). Verificar: `python3 -m pytest -q` en verde.
3. **Generar valores de paridad** con un script ad hoc (no se commitea) que imprima `repr(convertir(v, desde, hacia))` para las 6 rutas nuevas con los valores `{0, 32, 100, 273.15, 491.67, 36.6, 1e6, -273.15, 1e300, 0.1, -40.5, 10000000000000004}` (omitiendo los que quedan bajo el cero absoluto de origen, p. ej. negativos en R y K). No calcular a mano.
4. **Tests JS primero** (`tests-js/temperatura.test.js`): espejo del paso 1 (constante congelada con `R: 0`, alias válidos, quitar "R"/"Rankine" de desconocidas, `REFERENCIAS`, misma unidad, cero absoluto, desbordamiento, bucles `"CFKR"`), y añadir las filas del paso 3 a `PARIDAD_PYTHON` (actualizar el comentario "6 rutas" -> "12 rutas"). Verificar: `npm test` falla en esos tests.
5. **Implementación JS** (`web/temperatura.js`): `R: 0` en `CERO_ABSOLUTO`, `["r", "R"], ["rankine", "R"]` en `ALIAS`, las 6 fórmulas en `FORMULAS` con claves `"K>R"`, `"R>K"`, etc., y comentarios ("C/F/K" -> "C/F/K/R"). Verificar: `npm test` de `temperatura.test.js` en verde.
6. **Formato** (`web/formato.js`): `SIMBOLOS.R = "°R"`. Test en `tests-js/formato.test.js`: `[491.67, "R", "491,67 °R"]` y `[0, "R", "0 °R"]`.
7. **Interfaz** (`web/index.html`): añadir `<option value="R">Rankine (°R)</option>` tras Kelvin en `#desde` y `#hacia`. Actualizar la meta description (y `description` de `web/manifest.webmanifest`) para mencionar Rankine. Test en `tests-js/app.test.js`: con `desde = "C"`, `hacia = "R"`, escribir `100` -> `"671,67 °R"`; con `desde = "R"`, escribir `-1` -> mensaje `cero absoluto (0 °R)`; restaurar `desde/hacia` al terminar para no afectar a los demás tests. Añadir (en `pwa.test.js` o `app.test.js`) una comprobación de que ambos `<select>` de `index.html` contienen `value="R"`.
8. **Service worker**: subir `VERSION` en `web/sw.js` a `"v3"` y ejecutar `npm run sellar-sw`. Verificar: `tests-js/pwa.test.js` en verde.
9. **Docs**: en `README.md` mencionar Rankine donde se describe el conversor (si aplica). Ejecutar la suite completa: `python3 -m pytest -q` y `npm test`.

## Tests que demuestran que funciona
- `python3 -m pytest -q`: alias R/rankine, constante, referencias R, límites exactos, rechazo bajo 0 R, desbordamiento, ida y vuelta 12 rutas.
- `npm test`:
  - `temperatura.test.js`: lo mismo en JS + `PARIDAD_PYTHON` con las 6 rutas nuevas (paridad bit a bit).
  - `formato.test.js`: símbolo °R.
  - `app.test.js`: conversión C -> R y error de cero absoluto en R en la UI; desplegables con R.
  - `pwa.test.js`: VERSION subida y sello actualizado.

## Riesgos y dudas abiertas
1. **Alias con grado**: el ticket solo pide "R" y "rankine". ¿Aceptar también `"°R"`/`"ºR"` por coherencia con `"°C"`/`"°F"`? Propuesta: NO (ceñirse al ticket; la web usa `value="R"`), y dejar `"°R"` en la lista de desconocidas. Si se acepta, cambiarlo en ambos lenguajes a la vez.
2. **Ida y vuelta con límites**: rutas encadenadas (p. ej. `-459.67 F -> C -> R`) podrían dar un R ligeramente negativo (`-1e-13`) y, al usarlo como origen, lanzar `TemperaturaBajoCeroAbsolutoError`. Para la tabla `porUnidad` de ida y vuelta, calcular R directamente desde C con `convertir(c, "C", "R")` (que da 0 exacto en -273.15). Si aun así algún caso falla, es comportamiento esperado de la comparación estricta, no un bug; documentarlo en el test.
3. **Paridad**: cualquier reordenación de operaciones en JS rompe la paridad; los valores esperados deben salir de Python (paso 3).
4. **Fuera de alcance**: `web-pyodide/` (demo antigua) no se toca. El archivo `VERSION` de la raíz no se toca.
5. Cambiar tests existentes que usaban "R"/"Rankine" como unidad desconocida es intencionado (el revisor no debe tomarlo como regresión).
