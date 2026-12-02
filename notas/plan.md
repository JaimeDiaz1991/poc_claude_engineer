# Plan: conversor de temperaturas C/F/K con validación

## Objetivo
Crear un módulo Python sin dependencias externas que convierta temperaturas entre Celsius, Fahrenheit y Kelvin y rechace con excepciones claras cualquier entrada inválida.

## Estado actual del repo
- No existen `src/` ni `tests/` ni configuración de tests (`pyproject.toml`, `pytest.ini`, `conftest.py`). `.gitignore` ya ignora `__pycache__`, `.pytest_cache`, `.venv`.
- El programador ejecuta `python3 -m pytest -q` o, si no hay pytest, `python3 -m unittest`. Por eso los tests se escriben con **`unittest`** (stdlib), que pytest también ejecuta.
- Import desde los tests: `from src.temperatura import ...` (funciona con ambos runners al lanzarse desde la raíz, porque la raíz entra en `sys.path`). Se crean `src/__init__.py` y `tests/__init__.py` vacíos.

## API pública (`src/temperatura.py`)

```python
CERO_ABSOLUTO = {"C": -273.15, "F": -459.67, "K": 0.0}

class ErrorTemperatura(ValueError): ...            # base de errores de valor
class UnidadDesconocidaError(ErrorTemperatura): ...
class TemperaturaBajoCeroAbsolutoError(ErrorTemperatura): ...

def normalizar_unidad(unidad: str) -> str          # devuelve "C", "F" o "K"
def convertir(valor: int | float, desde: str, hacia: str) -> float
```

### Identificación de unidades
- Se aceptan (sin distinguir mayúsculas y quitando espacios al principio/final): `"C"`, `"F"`, `"K"`, `"celsius"`, `"fahrenheit"`, `"kelvin"`, y también `"°C"`, `"°F"`.
- Cualquier otra cadena (incluida `""`, `"°K"`, `"R"`) -> `UnidadDesconocidaError`.
- Unidad que no sea `str` (p. ej. `None`, `1`) -> `TypeError`.

## Reglas de validación (en este orden)
1. **Tipo del valor**: se acepta `int` y `float` (y subclases), **excepto `bool`** -> `TypeError`. Se rechazan con `TypeError`: `str` (incluso `"25"`), `None`, `list`, `Decimal`, `complex`, etc.
2. **Finitud**: `NaN`, `inf`, `-inf` -> `ErrorTemperatura` (un `ValueError`).
3. **Unidades**: se normalizan `desde` y `hacia` (reglas arriba).
4. **Cero absoluto** (comprobado en la escala de origen, comparación estricta `<`):
   - K: `valor < 0` -> error
   - C: `valor < -273.15` -> error
   - F: `valor < -459.67` -> error
   - El valor exactamente igual al cero absoluto es **válido**.
   - Excepción: `TemperaturaBajoCeroAbsolutoError`, con mensaje que indique valor, unidad y límite.

Resumen de excepciones: `TypeError` (tipos), `ErrorTemperatura`/subclases (todas son `ValueError`) para valores y unidades inválidos.

## Fórmulas
Conversiones directas (evitan acumular error al pasar por una escala intermedia):
- C -> F: `c * 9/5 + 32`;  F -> C: `(f - 32) * 5/9`
- C -> K: `c + 273.15`;    K -> C: `k - 273.15`
- F -> K: `(f + 459.67) * 5/9`; K -> F: `k * 9/5 - 459.67`
- Misma unidad: devuelve `float(valor)` (tras validar).

## Redondeo / precisión
- La función **no redondea**: devuelve el `float` resultante. El redondeo es responsabilidad del llamador.
- Los tests comparan con tolerancia (`assertAlmostEqual(..., places=9)` o `math.isclose(abs_tol=1e-9)`).
- El resultado siempre es `float`, incluso si la entrada es `int`.

## Pasos
1. Crear `src/__init__.py`, `tests/__init__.py` vacíos y `tests/test_temperatura.py` con un test trivial de import. Verificar: el runner lo descubre y falla por falta de módulo.
2. Implementar excepciones y `normalizar_unidad`; tests de unidades válidas/alias/desconocidas/no-str. Verificar: tests verdes.
3. Implementar validación de tipo y finitud del valor; tests de `bool`, `str`, `None`, `Decimal`, NaN, ±inf. Verificar: tests verdes.
4. Implementar las 6 fórmulas + misma unidad en `convertir`; tests de valores de referencia. Verificar: tests verdes.
5. Implementar la comprobación de cero absoluto; tests de límites. Verificar: tests verdes.
6. Tests de ida y vuelta y de tipo de retorno. Ejecutar la suite completa.
7. Añadir una sección breve de uso en `README.md` (opcional) con el comando de tests.

## Casos de test (`tests/test_temperatura.py`)
**Valores de referencia**
- 0 C = 32 F = 273.15 K (y las conversiones inversas desde F y K)
- 100 C = 212 F = 373.15 K
- -40 C = -40 F
- 0 K = -273.15 C = -459.67 F (y desde -459.67 F -> 0 K, desde -273.15 C -> 0 K)
- 37 C = 98.6 F; 300 K = 26.85 C
- Misma unidad: `convertir(25, "C", "C") == 25.0`

**Ida y vuelta** (tolerancia 1e-9) para valores como -273.15, -40, 0, 36.6, 1000, 1e6 en C, y equivalentes en F y K, por las 6 rutas.

**Unidades**: `"c"`, `" Celsius "`, `"KELVIN"`, `"°F"` aceptadas; `""`, `"X"`, `"°K"`, `"Rankine"` -> `UnidadDesconocidaError`; `None`/`5` como unidad -> `TypeError`; error en `hacia` también detectado.

**Tipos**: `True`, `False`, `"25"`, `None`, `[1]`, `Decimal("1")`, `1+0j` -> `TypeError`; `int` y `float` aceptados; resultado es `float` con entrada `int`.

**Finitud**: `float("nan")`, `float("inf")`, `float("-inf")` -> `ErrorTemperatura` (y `isinstance(..., ValueError)`).

**Cero absoluto**: aceptados `0 K`, `-273.15 C`, `-459.67 F`; rechazados `-0.0001 K`, `-273.16 C`, `-459.68 F`, `-1000 C` -> `TemperaturaBajoCeroAbsolutoError`.

**Jerarquía**: `UnidadDesconocidaError` y `TemperaturaBajoCeroAbsolutoError` son subclases de `ErrorTemperatura` y de `ValueError`.

## Archivos
- Crear: `src/__init__.py`, `src/temperatura.py`, `tests/__init__.py`, `tests/test_temperatura.py`.
- Modificar (opcional): `README.md`.

## Ejecutar tests (desde la raíz del repo)
```bash
python3 -m pytest -q
# o, sin pytest:
python3 -m unittest discover -s tests -t . -v
```

## Riesgos
- Precisión flotante: p. ej. `-273.15 * 9/5 + 32` puede dar `-459.66999999999996`; por eso conversiones directas y tests con tolerancia.
- La comprobación de cero absoluto es estricta en la escala de origen; un valor como `-273.15000000000003` (fruto de un cálculo previo del llamador) se rechazará.
- Que `src` sea paquete importable depende de ejecutar los tests desde la raíz del repo.

## Decisiones abiertas (confirmar con el usuario)
1. ¿Rechazar strings numéricos (`"25"`) con `TypeError` (propuesto) o parsearlos?
2. ¿Aceptar `Decimal`/`Fraction`? Propuesto: no, solo `int`/`float`.
3. ¿Alias de unidades (`celsius`, `°C`...) o solo `C/F/K`? Propuesto: aceptar alias.
4. ¿Parámetro opcional `decimales` para redondear? Propuesto: no, sin redondeo.
5. ¿Hace falta interfaz CLI? Propuesto: no, solo biblioteca.

## Cambios aprobados posteriormente (vuelta de revisión + plan PWA)
- **Desbordamiento**: si el valor o el resultado no caben en un `float` finito (p. ej. `1e308` C->F da `inf`; `10**308`/`10**400` como `int` lanzan `OverflowError`), se lanza `ErrorTemperatura` (la base, con `.valor`). Nunca se propaga `OverflowError` ni se devuelve `inf`. La finitud se sigue comprobando antes que las unidades (`10**400` con unidad `"X"` -> `ErrorTemperatura`).
- **Alias extra**: `"ºC"`/`"ºF"` (ordinal U+00BA), `"℃"` (U+2103) y `"℉"` (U+2109). `"ºK"` se sigue rechazando, igual que `"°K"`.
- **Datos en los errores** (para no depender del texto): `UnidadDesconocidaError.unidad` (entrada original), `TemperaturaBajoCeroAbsolutoError.valor/.unidad` (canónica)`/.limite`, `ErrorTemperatura.valor`.
- **Tests añadidos**: `Fraction` rechazada, subclases de `int`/`float` (incl. `IntEnum`) aceptadas, `-0.0` aceptado (y en K), `-273.15000000000003` C rechazado, orden de validación, desbordamiento, ida y vuelta sin recortes y desde el cero absoluto exacto.
- La versión JS (`web/temperatura.js`, ver `notas/plan-pwa.md`) aplica las mismas reglas.
