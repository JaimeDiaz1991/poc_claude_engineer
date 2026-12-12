# Plan: conversor de temperaturas como PWA estática

## Objetivo
Publicar el conversor C/F/K como una PWA estática (JS vanilla con módulos ES, sin build) que reproduzca exactamente el comportamiento de `src/temperatura.py`, con tests propios en `node --test`, instalable en Android/iOS, que funcione sin conexión y se pueda alojar gratis.

## Referencia
- Lógica de referencia: `src/temperatura.py`; tests: `tests/test_temperatura.py`; plan original: `notas/plan.md` (NO se modifica).
- La biblioteca Python no se toca en este plan. La versión JS es una adaptación independiente con los mismos casos de prueba. Si el usuario aprueba cambios de comportamiento (desbordamiento, alias nuevos; ver "Decisiones abiertas"), se aplicarían **en ambas** versiones para mantener la paridad, como tarea aparte.
- Incluye las notas del revisor de la biblioteca Python (desbordamiento, fórmulas literales, no comparar texto de mensajes, normalización de espacios/alias, tipos JS, jerarquía de errores).

## Estructura de archivos
```
web/                      <- raíz publicable (lo que se despliega)
  index.html
  estilos.css
  app.js                  <- interfaz: DOM, eventos, registro del SW
  temperatura.js          <- lógica pura (sin DOM), módulo ES
  entrada.js              <- parseo de texto del formulario a número (puro, testeable)
  formato.js              <- formateo del resultado para mostrar (puro, testeable)
  sw.js                   <- service worker (en la raíz de web/ para que su alcance sea todo el sitio)
  manifest.webmanifest
  iconos/
    icono.svg             (fuente)
    icono-192.png
    icono-512.png
    icono-maskable-512.png
    apple-touch-icon.png  (180x180, sin transparencia)
    favicon.svg
tests-js/
  temperatura.test.js     <- equivalente a tests/test_temperatura.py
  entrada.test.js
  formato.test.js
  pwa.test.js             <- consistencia manifest / precache (opcional)
package.json              <- mínimo: {"private": true, "type": "module", "scripts": {"test": "node --test tests-js/"}}, sin dependencias
```
- Los tests van fuera de `web/` para no publicarlos. `package.json` solo declara `"type": "module"` (para que Node trate los `.js` de `web/` como módulos ES) y el script de test; sin `node_modules`.
- Rutas relativas en todo el sitio (`./app.js`, `./sw.js`, `start_url: "./"`, `scope: "./"`) para que funcione en la raíz de un dominio o en un subdirectorio (GitHub Pages de proyecto: `usuario.github.io/agentes-lab/`).

## Módulo de lógica: `web/temperatura.js`

### API (exports)
```js
export const CERO_ABSOLUTO = Object.freeze({ C: -273.15, F: -459.67, K: 0 });
export class ErrorTemperatura extends RangeError {}            // equivale a ValueError
export class UnidadDesconocidaError extends ErrorTemperatura {}
export class TemperaturaBajoCeroAbsolutoError extends ErrorTemperatura {}
export function normalizarUnidad(unidad)       // -> "C" | "F" | "K"
export function convertir(valor, desde, hacia) // -> number, sin redondeo
```
- Cada clase de error fija `this.name` con su nombre.
- Los errores llevan datos estructurados además del mensaje, para que la UI y los tests no dependan del texto: `UnidadDesconocidaError` con `.unidad`; `TemperaturaBajoCeroAbsolutoError` con `.valor`, `.unidad` (canónica), `.limite`; `ErrorTemperatura` por no finito / desbordamiento con `.valor`.
- Nombres en camelCase; equivalencia documentada en comentario: `normalizar_unidad` -> `normalizarUnidad`.

### Mapeo de excepciones Python -> JS
`ValueError` no existe en JS; se fija la jerarquía así:

| Python | JS | Motivo |
|---|---|---|
| `ValueError` (base) | `RangeError` (nativo) | Error nativo JS más próximo a "valor fuera de dominio". |
| `ErrorTemperatura(ValueError)` | `ErrorTemperatura extends RangeError` | Se mantiene la jerarquía. |
| `UnidadDesconocidaError` | `extends ErrorTemperatura` | Igual. |
| `TemperaturaBajoCeroAbsolutoError` | `extends ErrorTemperatura` | Igual. |
| `TypeError` | `TypeError` nativo | Para todos los errores de tipo. |

Alternativa: `ErrorTemperatura extends Error`. Propuesto `RangeError` (decisión abierta menor). En ambos casos `instanceof Error` es cierto.

### Reglas (mismo orden que Python)
1. **Tipo del valor**: solo `typeof valor === "number"` (primitivo). En JS no hay int/float: cualquier `number` vale. Decisiones fijadas:
   - `true`/`false` -> `TypeError` (en JS bool no es subtipo de number, basta `typeof`; se testea igualmente).
   - `"25"`, `null`, `undefined`, `[1]`, `{}` -> `TypeError`.
   - **BigInt** (`10n`) -> `TypeError` (análogo a `Decimal`: tipo numérico no admitido; además mezclar BigInt con number lanza en las fórmulas).
   - **`new Number(5)`** (objeto envoltorio) -> `TypeError` (no es un número primitivo; análogo a "no es int/float"). Se acepta que es más estricto que coerción.
   - **`-0`** se acepta y, en misma unidad, se devuelve `-0` (como Python `float(-0.0)`). La UI lo normaliza al mostrar.
2. **Finitud de la entrada**: `!Number.isFinite(valor)` (NaN, ±Infinity) -> `ErrorTemperatura` (la base, no una subclase).
3. **Unidades**: `normalizarUnidad(desde)` y luego `normalizarUnidad(hacia)`.
   - `typeof unidad !== "string"` -> `TypeError` (`null`, `undefined`, `5`, `["C"]`, `new String("C")`).
   - **Lista blanca exacta** en un `Map` (no objeto literal, para que `"constructor"`, `"__proto__"`, `"toString"` no resuelvan por el prototipo): `c, celsius, °c, f, fahrenheit, °f, k, kelvin`.
   - **Espacios que se quitan, definidos explícitamente** (no `trim()`): Python `str.strip()` y JS `trim()` difieren: Python quita además `\x1c`-`\x1f` y `\x85`; JS quita además `﻿` (BOM). Para paridad exacta con el Python actual, JS usa una regex propia con el conjunto de `str.isspace()` de Python: `[\t\n\v\f\r\x1c-\x1f \x85\xa0  -     　]` al principio y al final. Así `"﻿C"` se rechaza en ambos y `"\x1cC"` se acepta en ambos.
     - Alternativa (decisión abierta): simplificar ambos lados a solo espacios ASCII (`" \t\n\r\f\v"`), lo que exige cambiar también Python.
   - **Minúsculas**: `toLowerCase()` y `lower()` coinciden en todo lo que puede producir un alias de la lista blanca. Caso notable: el signo Kelvin `K` (U+212A) pasa a `k` en ambos, así que `"K"` y `"Kelvin"` se aceptan como `K` en ambos (se añade test). `"İ"` (U+0130) no afecta a ningún alias.
   - **Alias no aceptados hoy** (Python los rechaza, JS también por paridad): `"ºC"` con ordinal masculino U+00BA (confusión típica del teclado español), `"℃"` (U+2103), `"℉"` (U+2109). Decisión abierta: añadirlos en ambas versiones. En la PWA no afectan al usuario porque las unidades se eligen con `<select>`.
4. **Cero absoluto**: `valor < CERO_ABSOLUTO[origen]` (estricto) -> `TemperaturaBajoCeroAbsolutoError` con `.valor`, `.unidad`, `.limite`. Mensaje en español con el mismo esquema que Python (`${valor} ${origen} está por debajo del cero absoluto (${limite} ${origen})`), pero **el texto no es contractual**: Python escribe `-1e-05` y `0.0`, JS `-0.00001` y `0`.
5. **Fórmulas**: las 6 directas, **copiadas literalmente** de Python con el mismo orden de operaciones (`c * 9 / 5 + 32`, `(f - 32) * 5 / 9`, `c + 273.15`, `k - 273.15`, `(f + 459.67) * 5 / 9`, `k * 9 / 5 - 459.67`). Prohibido "simplificar" a `* 1.8`, `/ 1.8` o `* (5 / 9)`: cambiaría bits. Con IEEE-754 doble en ambos lenguajes, los resultados son idénticos bit a bit (lo verifica el test de paridad).
6. **Misma unidad**: devuelve `valor` tal cual.
7. **Desbordamiento del resultado** (nota del revisor; **pendiente de confirmación del usuario**): `convertir(1e308, "C", "F")` da `inf` en Python y `Infinity` en JS, en silencio (ojo: por el orden `c * 9 / 5`, desborda ya con `c > ~1.997e307` aunque el resultado final cabría; se mantiene ese orden por paridad).
   - Propuesto: tras calcular, si `!Number.isFinite(resultado)` -> `ErrorTemperatura` (base, con `.valor`). Aplicar el mismo cambio en Python (tarea aparte, con su test) para mantener paridad.
   - Si el usuario no lo aprueba: JS replica Python y devuelve `Infinity`; la UI lo detecta y muestra "El número es demasiado grande".
   - En ambos casos la UI muestra el mismo mensaje; la diferencia está en la biblioteca.
8. **Sin redondeo** en la lógica.

## Entrada del formulario: `web/entrada.js`
La lógica rechaza strings, así que la UI convierte el texto a número de forma controlada **antes** de llamar a `convertir`.

```js
export function parsearTemperatura(texto) // -> { ok: true, valor } | { ok: false, motivo: "vacio" | "formato" }
```
Justificación: `Number()`/`parseFloat()` aceptan cosas no deseadas (`Number("")===0`, `Number("0x10")===16`, `parseFloat("12abc")===12`, `Number("Infinity")`).
- Recortar espacios. Vacío -> `vacio`.
- Aceptar **coma o punto** decimal (en España se escribe `36,6`); una única coma se sustituye por punto. Coma y punto a la vez, o más de un separador -> `formato`. Sin separadores de miles.
- Aceptar `-` ASCII y `−` (U+2212) normalizado a `-`; `+` opcional.
- Regex estricta antes de convertir: `^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$` (notación exponencial aceptada; decisión abierta).
- `Infinity`, `NaN`, hexadecimal, `12abc` -> `formato`. Si la regex pasa pero desborda (`1e999` -> `Infinity`), se pasa a `convertir`, que lanza `ErrorTemperatura` por no finito: una sola fuente para la regla de finitud.
- Campo HTML: `<input type="text" inputmode="decimal">`, **no** `type="number"` (devuelve `""` con entradas parciales y con coma según idioma; en iOS el teclado decimal no tiene signo menos -> botón "±").

## Formato de salida: `web/formato.js`
```js
export function formatearTemperatura(valor, unidad) // -> "98,6 °F"
```
- La lógica no redondea; el redondeo es solo presentación (evita mostrar `-459.66999999999996`).
- Propuesto: **máximo 2 decimales, sin ceros finales**, `Intl.NumberFormat("es-ES", { maximumFractionDigits: 2 })` -> `98,6`, `-40`, `273,15`. Justificación: las constantes de cero absoluto tienen 2 decimales (273,15 / 459,67) y es la precisión habitual de un termómetro.
- Si el valor redondeado es 0 (incluye `-0` y `-0,001`), mostrar `0` sin signo.
- Separador de miles: propuesto `useGrouping: true` (`1.000.000`; `es-ES` no agrupa 4 cifras, comportamiento CLDR esperado). Decisión abierta.
- Símbolos: `°C`, `°F`, `K` (Kelvin sin grado).

## Interfaz (`index.html`, `estilos.css`, `app.js`)

### Campos
- "Temperatura": `input type="text"`, `inputmode="decimal"`, `autocomplete="off"`, `enterkeyhint="done"`.
- Botón "±" para cambiar el signo (imprescindible en iOS).
- "De" y "A": dos `<select>` con Celsius (°C), Fahrenheit (°F), Kelvin (K); valores `C`, `F`, `K`. Por defecto C -> F.
- Botón "Intercambiar unidades" (⇄ con texto accesible).
- Resultado en `<output>` dentro de una región `aria-live="polite"`.
- Conversión en vivo con `input`/`change`; el `<form>` hace `preventDefault` en `submit`. Decisión abierta: en vivo vs. botón.
- Tercera escala simultánea: propuesto no en v1.

### Mensajes de error (español)
Generados en `app.js` a partir del **tipo de error y sus propiedades** (nunca se muestra `error.message` crudo):
- `vacio`: sin error, se vacía el resultado.
- `formato`: "Introduce un número válido, por ejemplo 36,6 o -40."
- `ErrorTemperatura` base (no finito o desbordamiento, o resultado `Infinity` si no se aprueba el cambio): "El número es demasiado grande."
- `TemperaturaBajoCeroAbsolutoError`: "No puede haber una temperatura por debajo del cero absoluto (-273,15 °C)." con `.limite` y `.unidad` formateados con `formato.js`.
- `UnidadDesconocidaError`/`TypeError`: no deberían ocurrir con `<select>`; "Ha ocurrido un error inesperado." y `console.error`.

### Accesibilidad
- `<html lang="es">`, `<label for>` en todos los campos, `<h1>`.
- Error asociado con `aria-describedby` y `aria-invalid="true"` mientras dura.
- Región `aria-live="polite"` para el resultado, con *debounce* (~300 ms) del anuncio para no anunciar cada pulsación.
- Contraste AA (>= 4.5:1), `:focus-visible`, objetivos táctiles >= 44x44 px.
- `prefers-color-scheme` (claro/oscuro) y `prefers-reduced-motion`.
- `<noscript>` explicando que hace falta JavaScript.

### Responsive / móvil
- `<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">` (sin bloquear zoom).
- Una columna, mobile-first, ancho máximo ~28rem centrado.
- `font-size` >= 16px en inputs (evita el zoom automático de iOS).
- `env(safe-area-inset-*)` para el notch en modo standalone.
- CSS sin frameworks, variables CSS para colores.

## PWA

### `manifest.webmanifest`
```json
{
  "name": "Conversor de temperaturas",
  "short_name": "Temperaturas",
  "lang": "es",
  "id": "./",
  "start_url": "./",
  "scope": "./",
  "display": "standalone",
  "background_color": "#ffffff",
  "theme_color": "#...",
  "icons": [
    {"src": "iconos/icono-192.png", "sizes": "192x192", "type": "image/png"},
    {"src": "iconos/icono-512.png", "sizes": "512x512", "type": "image/png"},
    {"src": "iconos/icono-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}
  ]
}
```
Opcional: `description`, `screenshots` (mejoran el diálogo de instalación en Android).

### Service worker (`sw.js`)
- Registro en `app.js`: `if ("serviceWorker" in navigator) navigator.serviceWorker.register("./sw.js")`.
- `install`: precache de la lista fija (`./`, `index.html`, `estilos.css`, `app.js`, `temperatura.js`, `entrada.js`, `formato.js`, `manifest.webmanifest`, iconos) en una caché versionada (`const VERSION = "v1"` -> `temperatura-v1`) + `skipWaiting()`.
- `fetch`: cache-first para GET del mismo origen; si no está, red. Navegaciones sin red -> `index.html` de caché.
- `activate`: borrar cachés de otras versiones + `clients.claim()`.
- **Cada cambio en cualquier archivo exige subir `VERSION`**; documentado en README y vigilado por `pwa.test.js`.
- Sin Workbox ni otras bibliotecas.

### Iconos
- 192 y 512 PNG, 512 maskable (margen de seguridad ~10 %), `apple-touch-icon.png` 180x180 opaco, `favicon.svg`.
- Diseño simple (termómetro o "°" sobre color) en `iconos/icono.svg`; PNG exportados una vez y versionados. Herramientas: `sips`/`rsvg-convert`/`qlmanage` en macOS, o script Python stdlib (zlib + struct) para PNG simples. El usuario puede aportar su icono.

### iOS (Safari, "Añadir a pantalla de inicio")
- Sin aviso de instalación automático: Compartir -> "Añadir a pantalla de inicio". Propuesto: ayuda discreta y cerrable solo en iOS Safari no instalado (`navigator.standalone === false`).
- `<link rel="apple-touch-icon" href="iconos/apple-touch-icon.png">`.
- `<meta name="apple-mobile-web-app-title" content="Temperaturas">`.
- `<meta name="mobile-web-app-capable" content="yes">` y `apple-mobile-web-app-capable` por compatibilidad.
- `<meta name="apple-mobile-web-app-status-bar-style" content="default">`.
- `<meta name="theme-color" ...>` (con `media` claro/oscuro si se quiere).
- SW/offline desde iOS 11.3; Safari puede purgar el almacenamiento de PWAs no instaladas sin uso (se recachea al abrir con red).

### Android (Chrome)
- HTTPS (o `localhost`), manifest con `name`/`short_name`, iconos 192 y 512, `start_url`, `display: standalone`.
- Propuesto: capturar `beforeinstallprompt` y mostrar un botón "Instalar app" oculto por defecto.

### Capacitor (futuro, no ahora)
- `web/` sin build sirve directamente como `webDir`. Solo se mantiene el uso de rutas relativas.

## Tests JS (`node --test`)

### Herramienta
- `node:test` + `node:assert/strict`, sin dependencias.
- **Versión de Node**: no se ha podido comprobar desde el planificador (sin shell). Primer paso del programador: `node --version`.
  - Node >= 20: `node --test tests-js/` estable. Node 18: si el directorio no funciona, `node --test tests-js/*.test.js`.
  - Sin Node o < 18: decisión del usuario (p. ej. `brew install node`).
- Comando: `npm test` o `node --test tests-js/` desde la raíz del repo.
- Helper `cerca(a, b, {abs = 1e-9, rel = 0})` equivalente a `math.isclose`.
- **Regla (nota del revisor): ningún test compara el texto de los mensajes de error.** Se comprueba la clase (`assert.throws(fn, Clase)`) y, cuando aplica, las propiedades `.valor`, `.unidad`, `.limite`. (El test Python sí mira `str(exc)`; el equivalente JS mira las propiedades.)
- La suite Python debe seguir verde sin cambios (`python3 -m unittest discover -s tests -t . -v`).

### Casos (`tests-js/temperatura.test.js`)
**Jerarquía**
- `UnidadDesconocidaError` y `TemperaturaBajoCeroAbsolutoError` son `instanceof ErrorTemperatura`, `RangeError` y `Error`; `ErrorTemperatura` es `instanceof RangeError`. `.name` correcto.
- `CERO_ABSOLUTO` deep-equal `{C: -273.15, F: -459.67, K: 0}` y `Object.isFrozen`.

**Unidades**
- Válidas: `"C","F","K","c","f","k"," Celsius ","celsius","FAHRENHEIT","KELVIN","kelvin","°C","°F","°c"," °f "` -> canónica.
- Espacios (paridad con `str.strip()`): `"\tC\n"`, `" C"`, `"　F"`, `"\x1cK\x1f"`, `"\x85C"` -> aceptadas.
- Signo Kelvin: `"K"` y `"Kelvin"` -> `"K"`.
- Desconocidas -> `UnidadDesconocidaError` (con `.unidad` = entrada original): `"", "   ", "X", "°K", "Rankine", "R", "cel"`, `"constructor"`, `"__proto__"`, `"toString"`, `"﻿C"` (BOM: lo quita `trim()` pero no `strip()`), `"​C"`, y por ahora `"ºC"` (U+00BA), `"℃"`, `"℉"` (cambiarían a aceptadas si el usuario lo decide).
- No string -> `TypeError`: `null, undefined, 5, 1.0, ["C"], new String("C")`.
- Error en `desde` y `hacia`: `convertir(10,"X","C")`, `convertir(10,"C","X")` -> `UnidadDesconocidaError`; `convertir(10,"C",null)`, `convertir(10,5,"C")` -> `TypeError`.
- Alias en convertir: `convertir(100, " celsius ", "°F")` ≈ 212.

**Tipos**
- `TypeError`: `true, false, "25", null, undefined, [1], {}, 10n, new Number(1)`.
- Aceptados: `convertir(10,"C","F")` ≈ 50; `convertir(10.5,"C","C")` ≈ 10.5.
- Resultado `typeof === "number"` en las 9 combinaciones con 300.
- `-0`: `Object.is(convertir(-0,"C","C"), -0)`; `convertir(-0,"C","K")` ≈ 273.15.

**Orden de validación**
- `convertir("25","X","C")` -> `TypeError` (tipo antes que unidad).
- `convertir(NaN,"X","C")` -> `ErrorTemperatura` y no `UnidadDesconocidaError` (finitud antes que unidad).
- `convertir(-300,"C","X")` -> `UnidadDesconocidaError` (unidades antes que cero absoluto).

**Finitud**
- `NaN, Infinity, -Infinity` -> `ErrorTemperatura`, `instanceof RangeError`.

**Desbordamiento** (según decisión del usuario)
- Si se aprueba: `convertir(1e308,"C","F")`, `convertir(1e308,"K","F")`, `convertir(Number.MAX_VALUE,"F","C")` -> `ErrorTemperatura` (base). `convertir(1e300,"C","F")` sigue funcionando.
- Si no: el test fija que devuelven `Infinity` (igual que Python).
- Nota: `Number.MAX_VALUE` en F->C: `(f - 32) * 5` desborda -> también cubierto.

**Valores de referencia** (abs 1e-9): las 18 tuplas de `TestValoresReferencia.CASOS` copiadas tal cual. Misma unidad con `strictEqual`: `(25,C,C)=25`, `(-459.67,F,F)=-459.67`, `(0,K,K)=0`.

**Paridad bit a bit con Python** (recomendado): para las 18 referencias y algunos valores extra (36.6, 1e6, -273.15 en las 6 rutas), `strictEqual` contra los valores exactos que da Python (p. ej. `-459.66999999999996`). El programador los genera ejecutando Python una vez (`repr()` del float) y los pega como constantes. Detecta cualquier reordenación de las fórmulas.

**Cero absoluto**
- Límites aceptados: `0 K -> C ≈ -273.15`, `-273.15 C -> F ≈ -459.67`, `-459.67 F -> C ≈ -273.15`.
- Rechazados con `TemperaturaBajoCeroAbsolutoError`: `(-0.0001,K)`, `(-273.16,C)`, `(-459.68,F)`, `(-1000,C)` convirtiendo a `"K"`; se comprueban `.valor === valor`, `.unidad === unidad`, `.limite === CERO_ABSOLUTO[unidad]` (no el texto).
- Con alias: `convertir(-300, "celsius", "K")` -> `.unidad === "C"`.

**Ida y vuelta**: valores en C `(-273.15, -40, 0, 36.6, 1000, 1e6)`, equivalentes en F y K recortados con `Math.max(..., CERO_ABSOLUTO[u])`, 6 rutas, `rel 1e-12, abs 1e-9`.

### Casos (`tests-js/entrada.test.js`)
- OK: `"25"->25`, `"36,6"->36.6`, `"36.6"->36.6`, `" -40 "->-40`, `"−40"` (U+2212) `->-40`, `"+5"->5`, `".5"->0.5`, `"5."->5`, `"1e3"->1000`, `"-273,15"->-273.15`, `"0"->0`.
- `vacio`: `""`, `"   "`.
- `formato`: `"abc"`, `"12abc"`, `"1,2,3"`, `"1.000,5"`, `"1,000.5"`, `"0x10"`, `"Infinity"`, `"NaN"`, `"-"`, `","`, `"."`, `"--5"`, `"1e"`, `"5 5"`.
- `"1e999"` -> `{ok: true, valor: Infinity}` (documentado: `convertir` lo rechaza).

### Casos (`tests-js/formato.test.js`)
- `formatearTemperatura(-459.66999999999996,"F") === "-459,67 °F"`, `(98.60000000000001,"F") === "98,6 °F"`, `(-0.001,"C") === "0 °C"`, `(-0,"C") === "0 °C"`, `(0,"K") === "0 K"`, `(273.15,"K") === "273,15 K"`. Verificar el carácter de signo real que produce `Intl` en `es-ES` y fijarlo en el test.

### `tests-js/pwa.test.js` (opcional)
- Cada archivo de `web/` (salvo `sw.js`) aparece en la lista de precache de `sw.js`; `manifest.webmanifest` es JSON válido y sus iconos existen en disco.

### Pruebas manuales
- Lighthouse (instalable, accesibilidad >= 90).
- DevTools > Application: manifest sin errores, SW activo; "Offline" + recargar -> funciona.
- Tras desplegar: instalar en Android (Chrome) e iOS (Safari), abrir en modo avión.

## Probar en local
- Módulos ES y SW **no funcionan con `file://`**. Servidor sin dependencias: `python3 -m http.server 8000 --directory web` -> `http://localhost:8000/` (localhost es contexto seguro: SW funciona).
- Desde el móvil por `http://IP-del-mac:8000` carga, pero **sin SW** (no es HTTPS). Para probar instalación: desplegar, o `chrome://inspect` con reenvío de puertos en Android, o un túnel HTTPS (decisión del usuario).
- Durante el desarrollo, usar "Update on reload" en DevTools o subir `VERSION`.

## Alojamiento gratuito (el despliegue lo confirma el usuario)
| Opción | Pros | Contras |
|---|---|---|
| **GitHub Pages** | El repo ya tiene remoto `origin` en GitHub; gratis; HTTPS automático; publica `web/` con la Action oficial (`actions/upload-pages-artifact` + `actions/deploy-pages`) sin build. | En cuentas gratuitas requiere repo público; sirve en subruta `/agentes-lab/` (resuelto con rutas relativas). |
| Netlify | Arrastrar carpeta o conectar repo; `_headers`; previews por rama. | Otra cuenta; límites del plan gratuito. |
| Cloudflare Pages | CDN rápida, cabeceras configurables, repo privado gratis. | Otra cuenta; configuración algo más larga. |

**Recomendación: GitHub Pages con Action que publique `web/`** (sin cuentas nuevas, suficiente para la PoC). Si el repo debe seguir privado: Cloudflare Pages o Netlify.
- GitHub Pages sirve con `Cache-Control: max-age=600`; el navegador revisa `sw.js` saltándose la caché HTTP (máx. 24 h), así que las actualizaciones llegan al subir `VERSION`.
- Solo si el usuario confirma: `.github/workflows/pages.yml` que ejecute `node --test tests-js/` antes de publicar.

## Pasos de implementación
Cada paso termina con verificación. No se modifica `src/`, `tests/` ni `notas/plan.md` (salvo que el usuario apruebe aplicar a Python el cambio de desbordamiento/alias, como tarea aparte).

1. **Entorno**: `node --version` (anotar en `notas/`). Crear `package.json` mínimo y `tests-js/temperatura.test.js` con un test de import. Verificar: falla por falta de `web/temperatura.js`.
2. **Errores y unidades**: `CERO_ABSOLUTO`, clases de error con propiedades, `normalizarUnidad` con lista blanca y regex de espacios explícita. Tests de jerarquía y unidades (incluidos espacios, BOM, signo Kelvin, prototipo). Verificar: verdes.
3. **Validación del valor**: tipo y finitud en el orden de Python; tests de tipos, `-0`, finitud y orden de validación. Verificar: verdes.
4. **Fórmulas literales y misma unidad**: tests de referencia, tipo de retorno y paridad bit a bit (generar constantes con Python). Verificar: verdes.
5. **Cero absoluto** (tests por propiedades) e **ida y vuelta**. Verificar: verdes y suite Python verde.
6. **Desbordamiento**: implementar según la decisión del usuario y su test. Verificar: verde.
7. **Entrada y formato**: `entrada.js`, `formato.js` y sus tests. Verificar: verdes.
8. **Interfaz**: `index.html`, `estilos.css`, `app.js` (sin PWA). Verificar con `python3 -m http.server 8000 --directory web`: 100 °C -> 212 °F; `36,6` funciona; `abc` da error de formato; `-300` C da error de cero absoluto; `1e308` C->F da "demasiado grande"; ± e intercambiar; 375 px sin scroll horizontal; uso solo con teclado.
9. **Iconos**. Verificar dimensiones (`sips -g pixelWidth -g pixelHeight`).
10. **Manifest y meta tags iOS/Android**. Verificar: DevTools > Manifest sin avisos; Lighthouse instalable.
11. **Service worker** + botón instalar opcional + `pwa.test.js`. Verificar: offline funciona tras primera carga; test verde.
12. **README**: tests JS, servidor local, regla de `VERSION`, instalación en iOS/Android.
13. **(Tras confirmación) Despliegue** con el hosting elegido; probar instalación y offline en Android e iPhone reales.

## Riesgos
- **Paridad flotante**: se garantiza solo copiando las fórmulas literalmente; mitigado con el test bit a bit.
- **Diferencias inevitables JS/Python**: sin int/float; formato numérico de los mensajes (`-1e-05`/`0.0` vs `-0.00001`/`0`), por eso no se comparan textos; `new Number`/BigInt; espacios Unicode resueltos con regex explícita.
- **Desbordamiento**: hoy Python devuelve `inf` en silencio; si se aprueba el cambio, Python y JS deben cambiar a la vez o la paridad se rompe.
- **Caché del SW**: olvidar subir `VERSION` deja versiones viejas; mitigado con test y README.
- **iOS**: sin aviso de instalación, teclado decimal sin "-" (botón ±), purga de caché en PWAs no instaladas, diferencias de SW por versión.
- **Node ausente o antiguo** bloquea los tests JS.
- **GitHub Pages** con repo privado no disponible en cuenta gratuita.
- **Prueba en móvil desde local** sin HTTPS no registra el SW.
- **Lógica duplicada** Python/JS: los cambios futuros deben hacerse en ambos; los tests equivalentes y de paridad ayudan a detectar divergencias.

## Decisiones abiertas para el usuario
1. **Desbordamiento** (propuesta del revisor): ¿lanzar `ErrorTemperatura` si el resultado no es finito (p. ej. `1e308` C->F), en JS y también en Python? Propuesto: sí, en ambos.
2. **Alias extra**: ¿aceptar `"ºC"`/`"ºF"` (ordinal U+00BA), `"℃"`, `"℉"` en ambas versiones? Propuesto: sí para `º` (error habitual con teclado español) y los símbolos `℃`/`℉`, aplicándolo también en Python; si no, se rechazan en ambas como hoy.
3. **Espacios en unidades**: paridad exacta con `str.strip()` de Python mediante regex (propuesto) vs. simplificar ambos a espacios ASCII.
4. **Tipos JS**: confirmar `TypeError` para BigInt, `new Number(5)` y booleanos, y aceptar `-0` devolviendo `-0` (propuesto).
5. **Base de errores JS**: `RangeError` (propuesto) o `Error`; `TypeError` para tipos.
6. **Hosting**: GitHub Pages (recomendado; requiere repo público) vs. Netlify / Cloudflare Pages.
7. **Node**: si falta o es < 18, ¿instalar Node LTS?
8. **Redondeo al mostrar**: máx. 2 decimales, coma decimal `es-ES` (propuesto); ¿separador de miles?
9. **Entrada**: coma y punto decimal (propuesto) y notación `1e3` (propuesto: sí).
10. **Conversión en vivo** (propuesto) vs. botón "Convertir"; ¿mostrar la tercera escala? (propuesto: no en v1).
11. **Iconos y color de tema**: generamos uno simple (propuesto) o aporta el usuario.
12. **Botón "Instalar app"** en Android y ayuda de instalación en iOS (propuesto: sí).
13. **Nombre**: "Conversor de temperaturas" / "Temperaturas" (propuesto).

## Notas de implementación (programador)
- Node v24.23.0. `node --test tests-js/` no acepta directorios en Node 24: se usa `node --test 'tests-js/*.test.js'` (`npm test`).
- Decisiones del usuario aplicadas: todas las propuestas; desbordamiento y alias extra también en Python; sin separador de miles; hosting GitHub Pages (`.github/workflows/pages.yml`).
- Vigilancia de `VERSION`: `tests-js/sello-sw.json` guarda VERSION + huella SHA-256 de `web/`; `npm run sellar-sw` la actualiza (se niega si `web/` cambió sin subir VERSION).
- Caché con prefijo `conversor-temperaturas-` (no `temperatura-`), porque en GitHub Pages los proyectos de un usuario comparten origen; `activate` solo borra cachés con ese prefijo.
- Formato: a partir de 1e15 se usa notación científica (`1,8E300`) para no mostrar cientos de cifras.
- Extra: `tests-js/app.test.js`, prueba de humo de la UI con DOM falso.
