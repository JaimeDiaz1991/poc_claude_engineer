# Módulo RRSS opcional de la factoría (ARQ-213)

`scripts/rrss.py` genera calendarios técnicos y paquetes locales de borradores. No se importa desde el despachador, así que los tickets normales no cargan prompts, agentes ni recursos RRSS. Se activa solo desde una integración explícita con un perfil `enabled: true`.

## Frontera

- El producto entrega perfil de marca, pilares, fuentes HTTPS verificadas, estrategia y piezas editoriales aprobadas.
- La factoría valida el contrato, crea calendario CSV, prompts, subtítulos y un JSON local de borrador con el nombre histórico `buffer.json`. Ese archivo no es una solicitud compatible con la API de Buffer; un adaptador futuro debe traducirlo al contrato vigente de esa API.
- `metadata.json` conserva fuentes, fecha programada, aprobación obligatoria y clave de idempotencia sin cambiar el esquema anterior de `buffer.json`.
- La función `entregar()` es dry-run por defecto. Publicar requiere aprobación explícita, presupuesto finito y un adaptador `PublicadorRRSS` que deduplique por la clave determinista recibida; la factoría valida esa clave contra el borrador y la fecha. Solo devuelve el identificador remoto, no la respuesta sin filtrar del adaptador; las pruebas usan un publicador falso.
- Las credenciales no pertenecen al perfil, a la pieza ni a los artefactos. El adaptador de publicación las obtiene de su proveedor seguro fuera de esta configuración.
- No se trasladan descubrimiento de conciertos ni datos de negocio del producto.

## Contrato de entrada

Perfil: `project`, `enabled`, `style`, `weekdays`, `pillars`, `sources` y `approval_required`. Pieza: `project`, `id`, `title`, `caption`, `sources` y `shots`; cada plano contiene `seconds`, `prompt`, `overlay` y `sound`, con `still` opcional.

Los nombres de archivo existentes (`buffer.json`, `prompts.md`, `subtitulos.srt`, `calendario.csv` y, si hay imágenes, `motores.md`) se mantienen. `escribir_paquete()` permite reintentos idénticos y rechaza sustituir un borrador distinto.

## Verificación

```sh
python3 -m pytest -q -p no:cacheprovider tests/test_rrss.py
```

Las pruebas usan dos marcas ficticias, verifican aislamiento de fuentes, desactivación, aprobación, presupuesto, idempotencia y preservación de borradores. No realizan llamadas de red ni publicaciones.

## Worker «redaccion»: el estado de cada pieza (ARQ-326)

`plantillas/redaccion/` es la base del motor de redes: un Worker de Cloudflare con una base D1 que guarda cada pieza, por qué estado va y quién la movió. Es una plantilla: la factoría no la despliega ni la carga en ningún ticket, e `init-proyecto.py` no la copia. **Todavía no publica nada**; tiene ya la pausa y los topes (ARQ-328) y la revisión de piezas; el publicador y Telegram se incorporan por separado.

`rrss.py` prepara el borrador de una pieza; el Worker lleva su vida posterior. No se llaman entre sí, y la clave de idempotencia de cada uno es distinta.

### Estados

```mermaid
stateDiagram-v2
    [*] --> detectada
    detectada --> verificada
    verificada --> redactada
    redactada --> renderizada
    renderizada --> revisada
    revisada --> pendiente_aprobacion
    pendiente_aprobacion --> aprobada
    pendiente_aprobacion --> programada: solo en modo veto
    aprobada --> programada
    aprobada --> publicada
    programada --> publicada
    publicada --> medida
```

| Salida o vuelta | Desde |
|---|---|
| `descartada` | De `detectada` a `revisada` |
| `rechazada` | De `renderizada` a `programada` |
| `caducada`, `fallida` | Cualquiera anterior a `publicada` |
| `retirada` | `publicada` y `medida` |
| Volver a `redactada` | De `renderizada` a `programada` |

Lo que no aparece aquí da error 409. La tabla que manda está en `src/estados.js`.

- Las salidas son finales. Las salidas y las vueltas atrás exigen `motivo`.
- Volver a `redactada` sube `version` y borra `media_r2`: hay que renderizar, revisar y aprobar otra vez.
- Después de `renderizada` el contenido no se puede cambiar: lo que se aprueba es lo que se publica.
- Una pieza con `caduca_en` pasado no avanza; solo puede salir por un estado lateral.
- El modo es la variable `MODO`: `aprobacion` (por defecto, y ante cualquier valor desconocido) o `veto`. Quién puede cambiarlo está en [FACTORY_RULES.md](../FACTORY_RULES.md).

### Contrato de la pieza

| Campo | Qué es | Se fija en |
|---|---|---|
| `id` | Identificador estable: minúsculas, números, `.`, `_` y `-`, hasta 64 | Alta |
| `tipo` | `noticia` o `evergreen`. Una noticia necesita `hecho_id` y una fuente para verificarse | Alta |
| `pilar` | Pilar editorial del producto | Alta, `verificada`, `redactada` |
| `hecho_id` | Referencia al hecho del producto | Alta, `verificada` |
| `fuentes` | Hasta 20 URL HTTPS | Alta, `verificada`, `redactada` |
| `caduca_en` | Fecha ISO 8601 con zona; se guarda en UTC | Alta, `verificada`, `redactada` |
| `caption` | Texto de la publicación | `redactada` |
| `media_r2` | Clave del vídeo o la imagen en R2 | `renderizada` |
| `post_id` | Identificador que devuelve el canal | `publicada` |
| `coste` | USD, suma de los pasos con coste conocido; `null` si no se sabe ninguno | Alta y cualquier transición |
| `estado`, `version` | Los lleva el motor | |

Cada alta y cada transición escriben una fila en `eventos`, en la misma transacción: `pieza_id`, `estado_anterior`, `estado_nuevo`, `actor`, `motivo`, `hash_contenido`, `coste` del paso y `ts`. La base impide modificar o borrar eventos.

### API

Todas las rutas, también `/salud`, exigen `Authorization: Bearer <TOKEN_SERVICIO>`. El token es un secreto de al menos 32 caracteres; si falta, el Worker lo rechaza todo.

| Ruta | Qué hace |
|---|---|
| `POST /piezas` | Alta en `detectada`: `id`, `tipo`, `pilar`, `actor` y, opcionales, `hecho_id`, `fuentes`, `caduca_en`, `coste`. Repetir un `id` da 409 `ya_existe` |
| `POST /piezas/:id/transiciones` | `estado`, `version` (la que has visto) y `actor`; opcionales `motivo`, `coste` y `cambios` con los campos de la tabla anterior. Para `publicada`, además `canal` y `post_id` |
| `GET /piezas?estado=…` | Piezas de un estado por orden de `id`; `limite` (1 a 100, por defecto 50) y `despues_de` para la página siguiente |
| `GET /piezas/:id` | La pieza, sus eventos y sus revisiones |
| `POST /piezas/:id/revision` | Revisa la versión renderizada y devuelve `pieza`, `revision` y `nivel` |
| `GET /salud` | Comprueba la base y devuelve el modo, si hay pausa y cuántas piezas hay por estado |
| `GET /control/pausa` | `{"pausa": true\|false, "evento": …}`, con el último cambio o `null` |
| `POST /control/pausa` | `pausa` (`true` o `false`), `actor` y, opcional, `motivo`. Devuelve lo mismo que el `GET` |

Los errores son `{"error": "<código>", "mensaje": "…"}`. `actor` lo declara quien llama: el token identifica al servicio, no a la persona, así que hoy el Worker no puede probar que una aprobación sea humana. No des el token a nada que no deba poder aprobar.

### Revisar una pieza

El servicio autenticado aporta estos datos a `POST /piezas/:id/revision`. El Worker usa el caption, las fuentes y la referencia al medio que ya están guardados en la pieza.

| Campo | Formato |
|---|---|
| `version` | Versión renderizada que se solicita revisar |
| `perfil` | `marca` y `hojaPersonaje` como texto, `hosts` como lista de nombres exactos en minúsculas y `zonaHoraria` IANA |
| `hecho` | `id` igual a `hecho_id`, `texto` canonizado por el producto, `fuentes` como lista de URL y `fecha` con segundos y offset de la zona del perfil, por ejemplo `2030-01-02T12:00:00+01:00` |
| `assets` | Lista de objetos con `id` y `propio`. Debe incluir el `media_r2` y todos los recursos usados deben declararse propios |
| `fotogramas` | Tres objetos `{ imagen, texto }` con referencias distintas a imágenes ya extraídas y su texto. El adaptador resuelve las referencias de imagen del producto |

El verificador compara cifras, precios, fechas y horas como expresiones textuales completas. Comprueba las palabras que empiezan en mayúscula dentro de cada frase contra el hecho, la marca y la hoja de personaje. Es una comprobación léxica, por lo que el hecho debe expresar los datos en el mismo formato que el caption. También comprueba la fecha futura, la procedencia declarada de los assets y el host exacto de cada enlace.

El producto inyecta la función `EVALUAR_REVISION` al llamar a `atender` o usa `revisar(db, id, entrada, { ahora, evaluar, modelo })` directamente. El modelo por defecto es Sonnet y se puede configurar con `MODELO_REVISION`. Opus se rechaza. Con adaptador configurado, la transición genérica a `revisada` exige pasar por esta revisión. La función recibe `fase`, `modelo`, `instrucciones`, `datos` como cadena JSON separada y `herramientas: []`. Devuelve JSON textual. El adaptador debe conservar esa separación y mantener desactivadas las herramientas.

La fase `rubrica` pide cinco enteros de 1 a 5: exactitud, marca, riesgo legal, claridad del gancho sin audio y aporte propio. Riesgo legal de 1 o 2 lleva a `rechazada`. Las demás notas bajas son avisos. La fase `visual` devuelve tres booleanos, `personaje`, `legible` y `sinTextoInesperado`, que deben cumplirse en los tres fotogramas. Un fallo de datos o visual devuelve la pieza a `redactada` con motivo. A partir del segundo fallo visual de la misma pieza, la respuesta devuelve `nivel: 0`. La revisión favorable pasa a `revisada` y un error de modelo deja la pieza en `renderizada` para reintentar.

La migración `0002_revisiones.sql` crea `revisiones` por `pieza_id` y `version`. Guarda la nota y los avisos en JSON, el modelo, el coste en USD (NULL si se desconoce), la fecha UTC y el indicador de fallo visual. Cada reintento de la misma versión actualiza su registro. Una decisión con cambio de estado se guarda en la misma transacción que la transición y su evento. Los códigos de aviso se pueden presentar con los catálogos de la plantilla en español e inglés.

### Publicar sin duplicar

La clave es `pieza_id+canal+version`. El publicador, que vivirá dentro del Worker, sigue siempre este orden:

1. Llama a `reservarPublicacion()`, que aplica la [pausa y los topes](#pausa-y-topes) y guarda la clave. Solo con `nueva: true` puede llamar al canal.
2. Publica.
3. Pasa la pieza a `publicada` con `canal` y `post_id`. Sin reserva previa da 409 `sin_reserva`.

Si el resultado es incierto (un timeout), la reserva se queda en `reservada` y la pieza no se puede editar, rechazar ni caducar: hay que mirar en el canal si salió y confirmarla o pasarla a `fallida`. Cada pieza va por un solo canal; para otro canal se da de alta otra pieza.

### Pausa y topes

**Interruptor de emergencia.** La pausa se guarda en D1 (tabla `control`), arranca inactiva y se cambia con `POST /control/pausa`. Cada cambio aceptado, aunque repita el valor, deja una fila de solo alta en `control_eventos` (quién, qué, cuándo y motivo). En pausa no se reserva ninguna publicación y la pieza se queda como estaba; al quitarla, el publicador puede reintentar. No cancela reservas anteriores, que se pueden confirmar o pasar a `fallida`. Sin la fila de `control` cuenta como pausado.

**Topes por canal.** Por defecto 1 publicación al día y 4 por semana (de lunes a domingo), contadas en la zona horaria del perfil. Cuentan las reservas `reservada` y `confirmada`, no las `fallida`, y por la hora de la reserva (`creada_en`), no la de publicación. Cada instalación es un perfil y se configura en las `vars` de su `wrangler.jsonc`:

| Variable | Qué es |
|---|---|
| `ZONA_HORARIA` | Obligatoria, por ejemplo `Europe/Madrid`. No hay valor por defecto |
| `TOPES` | Opcional: `{"instagram": {"dia": 1, "semana": 4}}`. Lo que falte usa el valor por defecto; `0` cierra el canal |

La pausa y los topes se comprueban en la misma sentencia que inserta la reserva, así que dos intentos a la vez no superan un tope. Los rechazos son 409 y no crean reserva:

| Error | Cuándo |
|---|---|
| `en_pausa` | Hay pausa o no se puede leer |
| `tope_semanal`, `tope_diario` | El canal ya no tiene hueco (si fallan los dos, se dice el semanal) |
| `configuracion_invalida` | Falta `ZONA_HORARIA` o no existe, o `TOPES` está mal escrito |

Repetir una reserva que ya existe devuelve `nueva: false` en cualquiera de esos casos.

### Instalarlo en un producto

El producto fija una versión publicada de la factoría y trae la carpeta con git. El motor queda en `redaccion/motor/`, que no se edita a mano; la configuración del producto, en `redaccion/wrangler.jsonc`.

```sh
VERSION_MOTOR=vX.Y.Z   # una release de la factoría que incluya plantillas/redaccion
tmp="$(mktemp -d)"
git clone --quiet --depth 1 --branch "$VERSION_MOTOR" https://github.com/JaimeDiaz1991/poc_claude_engineer "$tmp"
rm -rf redaccion/motor && mkdir -p redaccion/motor
git -C "$tmp" archive HEAD:plantillas/redaccion | tar -x -C redaccion/motor
echo "$VERSION_MOTOR $(git -C "$tmp" rev-parse HEAD)" > redaccion/motor/VERSION_MOTOR
```

- **Primera vez**: copia `redaccion/motor/wrangler.ejemplo.jsonc` como `redaccion/wrangler.jsonc`, pon tu `database_id` y revisa `ZONA_HORARIA`.
- **Actualizar**: repite las órdenes con otra versión y revisa el diff en un PR. Las migraciones nuevas se añaden; las aplicadas no se editan.
- **Comprobar que nadie lo ha tocado**: repite las órdenes con la versión que dice `VERSION_MOTOR`; `git status --short redaccion/motor` no debe mostrar nada.
- **Desplegar** es decisión del producto y de una persona: crear la base D1, `wrangler d1 migrations apply redaccion --remote`, `wrangler secret put TOKEN_SERVICIO` y `wrangler deploy`, desde `redaccion/`.

### Verificación del Worker

```sh
python3 -m pytest -q tests/test_redaccion.py      # lo que ejecuta el CI
cd plantillas/redaccion && npm test               # solo los tests de JS
```

No hay dependencias que instalar: los tests aplican las migraciones a una base SQLite en memoria (Node 22.13 o posterior) y no usan la red.
