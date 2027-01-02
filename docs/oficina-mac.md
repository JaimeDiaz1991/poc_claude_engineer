# Oficina en macOS

El servicio de usuario arranca al iniciar sesión y solo escucha en
http://127.0.0.1:8765/. Usa una copia estable de `scripts`, `config` y `oficina`
en `~/Library/Application Support/Oficina de agentes`, con `logs` enlazado al
directorio de registros del despachador. Conserva el mismo intérprete Python
3.11 o posterior durante la instalación. Comprueba que `jira` y `gh` estén
configurados para tu cuenta y que el token de Jira esté en el llavero.

Desde la raíz de la rama revisada, solo en una primera instalación y con el
destino libre, prepara la copia estable. Ajusta las rutas a tus repositorios.

```sh
destino="$HOME/Library/Application Support/Oficina de agentes"
mkdir -m 700 "$destino" &&
  cp -R scripts config oficina "$destino/" &&
  ln -s "$HOME/agentes-lab/logs" "$destino/logs"
```

Después anota qué commit has copiado, sin dejar de seguir las versiones publicadas:

```sh
python3.12 "$destino/scripts/oficina-control.py" actualizar --desde "$PWD" --seguir-versiones
```

Si falla algún paso, revisa el destino antes de continuar. Usa la ruta completa
del Python 3.12 del despachador si no está en PATH. Evita Python 3.9 del sistema.

```sh
cd "$HOME/Library/Application Support/Oficina de agentes"
export DESPACHADOR_REPO_ARQ="$HOME/agentes-lab"
export DESPACHADOR_REPO_BOLO="$HOME/bolometro"
export DESPACHADOR_LOGS="$DESPACHADOR_REPO_ARQ/logs"
python3.12 scripts/oficina-control.py instalar
python3.12 scripts/oficina-control.py estado
```

El selector de motor incluye Codex solo cuando la CLI está disponible y el
diagnóstico local del app-server confirma una sesión y un sandbox válidos. El
diagnóstico no inicia turnos. Si falla, `/estado.json` muestra el motivo y la
Oficina bloquea la selección; el despachador también falla cerrado antes de
reclamar tickets. La Oficina lee la selección guardada en `logs/motor`.
`DESPACHADOR_MOTOR` tiene precedencia en el servicio del despachador.

La previsión en Auto comparte el orden y las comprobaciones de disponibilidad
del despachador, incluida la lectura de las dos ventanas de Codex sin iniciar
turnos. Si falta cuota verificable o un motor queda fuera, la cola indica el
motivo y prueba la siguiente opción. `cola.motor` en `/estado.json` identifica
el motor previsto para el siguiente ticket cuando se puede determinar. El
motor efectivo se registra después del enrutado por coste.

Si ningún motor puede coger un ticket, la portada enumera los motivos por motor.
En Auto incluye los motores configurados para ese modo. Muestra cuándo se
reinicia la cuota si se conoce la hora, incluso si solo hay datos de la ventana
de 5 horas de Codex. Si coincide con una pausa de seguridad, indica ambas horas.
Una sesión cerrada detectada durante la previsión aparece como acción pendiente
con el comando correspondiente, `claude auth login` o `codex login`, aunque
otro motor pueda coger el siguiente ticket o la factoría esté en pausa manual.
Si se confirma el cierre de sesión de Claude o Codex durante una pausa de
cuota, la portada muestra tanto el fin de la pausa como el comando de recuperación.
La pausa no se levanta y una sesión no verificable no se anuncia como cerrada.
La previsión evalúa todas las páginas cargadas de Jira y excluye los tickets
con la etiqueta `atasco`, igual que el despachador.
`cola.motores_en_espera` contiene las entradas `motor`, `motivo` y, cuando hay
que iniciar sesión, `accion`. Los paros generales, como el horario o una
consulta incompleta de Jira, conservan su propio diagnóstico.

El primer arranque puede tardar mientras se consulta Jira. El comando de
estado comprueba la respuesta y muestra el número de tickets. Si Jira no
responde, comprueba `jira issue list --paginate 1` y las credenciales de tu
cuenta. Si el puerto está ocupado, identifica al propietario con
`lsof -nP -iTCP:8765 -sTCP:LISTEN`. Cierra únicamente tu vista previa si la
reconoces. El instalador conserva procesos ajenos y rechaza otro plist.

## Actualización con cada versión

`scripts/actualizar-runtime.sh` (lo lanza el despachador antes de cada pasada)
actualiza la copia instalada cuando el runtime está en el último tag verificado y
el fichero `VERSION` de la copia es otro o no existe. Copia `scripts`, `config` y
`oficina` de ese tag, sin borrar lo que solo exista en el destino (tampoco el
enlace `logs`), reinicia el servicio con `launchctl kickstart -k` y anota en
`logs/despachador.log` «[runtime] oficina actualizada a vX.Y.Z». Los ficheros
del tag sobrescriben los cambios hechos a mano en la copia; los ajustes de la
Oficina viven en `logs` y se conservan.

Si el destino no existe no hace nada: la primera instalación sigue siendo manual.
Para usar otra carpeta, define `OFICINA_DESTINO` en el entorno del despachador.
Si falla la copia o el reinicio, lo anota en el log, no toca `VERSION` y lo
reintenta en la siguiente pasada; el despachador sigue funcionando. Con el
servicio desinstalado y la carpeta aún presente, ese aviso se repite.

Si la copia está fijada a mano (ver abajo), no la toca.

## Saber qué sirve y actualizar a mano (ARQ-373)

La cabecera de la página y `copia` en `/estado.json` dicen la versión, el commit y la fecha de instalación
de lo que sirve el proceso en marcha (lo que no conste, «sin dato»). Aparece un aviso cuando no coincide con
el último checkout revisado: el último tag verificado que ve `actualizar-runtime.sh`, o el que anotes con
`revisar`. Se guarda en `logs/oficina-revisado.json`.

Desde cualquier checkout revisado (usa tu Python 3.11 o posterior):

```sh
# Anota el checkout como revisado, sin copiar nada
python3.12 scripts/oficina-control.py revisar --desde "$HOME/agentes-lab"
# Pone la copia en el HEAD de ese checkout y reinicia solo la Oficina
python3.12 scripts/oficina-control.py actualizar --desde "$HOME/agentes-lab"
# Vuelve a la copia anterior
python3.12 scripts/oficina-control.py revertir
```

- Solo se copia lo **confirmado** en git (`HEAD`); los cambios sin commit se ignoran.
- No se toca `logs`. Un fichero de `config` que difiera de la versión instalada se conserva y se avisa; los
  nuevos se añaden. `revertir` devuelve `scripts` y `oficina`, no `config`. Si necesitas la `config` previa,
  cópiala de `.anterior/config` **antes** de revertir. La actualización automática borra `.anterior`.
- Solo se escribe en una carpeta propia que ya sea una copia de la Oficina y no un checkout. `--destino`
  u `OFICINA_DESTINO` eligen otra.
- Se prepara todo aparte y se intercambian las carpetas; si algo falla, queda como estaba. Si el proceso se
  mata en pleno intercambio queda `.respaldo`: devuelve a mano sus carpetas al destino y bórrala.
- El despachador y su proceso en curso no se tocan. No lo lances mientras la Oficina esté fusionando.
- `actualizar` y `revertir` fijan la copia (fichero `FIJADA`) para que la actualización automática no la pise.
  Para volver a seguir las versiones: `actualizar --desde <checkout> --seguir-versiones`.

Verificación: `python3.12 scripts/oficina-control.py estado` y
`curl -s http://127.0.0.1:8765/estado.json | python3 -c 'import json,sys; print(json.load(sys.stdin)["copia"])'`.

## Ritmo del despachador

Desde la Oficina se cambian el intervalo, el descanso entre tickets y las franjas, con vista previa. Detalle y vigencia en [despachador.md](despachador.md).

## Recuperación

Si la aplicación no abre, espera al menos diez segundos para que launchd
relance el proceso y consulta el estado de nuevo. Revisa `oficina-error.log`
en la carpeta de instalación. Para examinar el registro del servicio usa
`launchctl print "gui/$(id -u)/dev.agentes-lab.oficina"`. Si no está cargado,
repite la instalación. Tras el siguiente inicio de sesión, consulta el estado
y abre la ventana para verificar los datos. El servicio funciona mientras
tu sesión está abierta.

Para cambiar el intérprete, rutas o herramientas, desinstala el servicio y
repite la instalación con el entorno corregido. Este comando descarga solo
el agente de la Oficina y elimina su plist. Conserva la aplicación del Dock,
el despachador, la copia del código y los registros.

```sh
python3.12 scripts/oficina-control.py desinstalar
```

## Fase del ticket activo

Solo se mueve el monigote de la fase, deducida de `logs/despachador.log`: «Lanzando refinado» → Planificador, «Lanzando agente» o «Lanzando corrección» → Programador, «PR abierto CLAVE-N» → Revisor (PR y CI) y «PR fusionado», publicación o «Publicado» → Publicador. La planificación y la revisión internas del agente no dejan línea propia en el log, así que cuentan como desarrollo.

## Ficheros de la página

`oficina/index.html` lleva la estructura; el CSS (`tokens.css` y uno por zona) y el JS (datos, pintado por sección y acciones) van aparte, con menos de 300 líneas cada uno. Son scripts clásicos que comparten ámbito: el orden de las etiquetas `<script>` importa y `arranque.js` va el último. El servidor solo entrega los ficheros de la lista `ESTATICOS` de `scripts/oficina.py` (añade ahí cualquier fichero nuevo); el resto responde 404. `tests/test_oficina_navegador.py` abre la página en Chrome sin dependencias y se omite si no hay Chrome.

Tras actualizar la copia instalada hay que reiniciar el servidor de la Oficina: un proceso antiguo sirve el HTML nuevo pero responde 404 al CSS y al JS (el botón «Reiniciar» tampoco funcionaría).

## Portada (ARQ-276)

Arriba, una frase dice si el despachador trabaja, espera (con motivo y hora) o está parado, y cuántas cosas te esperan. Debajo, la línea recorre las nueve estaciones del ticket en curso o, si no hay, del último publicado. Pulsa una estación para ver qué ocurre en ella. Avisa al 80 % del tope de gasto o del tiempo máximo del agente. Lo que no se sabe se escribe «sin dato». El código está en `oficina/portada.js` (textos) y `oficina/linea.js` (dibujo).

## Consumo (ARQ-279)

En la portada, el gasto es solo la cuota de Claude: cuánto queda de la sesión y de la semana y cuándo se reinician (con el límite alcanzado aplicado, si lo hay). El detalle está en la vista `#consumo` de la misma página: cuota y ritmo del despachador, gasto por categoría (el saco), coste por ticket (los sacos de dinero), evolución diaria, calendario de hitos plegado y métricas de la factoría. Las cifras salen de `GET /estado.json` y `GET /calendario.json`; lo que no hay se muestra «sin dato». Los gráficos llevan cifra, unidad y tabla equivalente. `$eq` no es una factura: es lo que costaría ese trabajo pagado por uso. El informe `GET /factoria` se abre desde el final de la vista.

![Vista de consumo de la Oficina, con datos de ejemplo](img/oficina-consumo.png)

## Cola y tablero (ARQ-374)

«Cola» abre la vista `#cola`: cada ticket con estado, proyecto, talla, antigüedad y bloqueo o dependencia, filtrable por proyecto, estado y texto (con los filtros activos y el total a la vista). Se agrupa por lo que espera: elegibles (el siguiente primero), en marcha, dependencias, especificación, motor o cuota, acción humana, otros y finalizadas (solo las que envía `estado.json`). Los grupos se pliegan y muestran 20 tickets por tanda. Usa los datos ya recibidos, sin peticiones nuevas. «Tablero» (`#board`) muestra solo el tablero; en la portada sigue debajo de «Necesita tu atención».

## Eventos del despachador (ARQ-375)

«Eventos» abre la vista `#eventos`: cada línea de `logs/despachador.log` resumida, con nivel (error, atención, actividad o rutina), tipo, hora, antigüedad, tickets y enlaces; «Detalle técnico» muestra la línea original, con las líneas sin fecha que la siguen. Las trazas de Python salen como errores. Se filtra por nivel, tipo, proyecto, ticket y texto; la rutina (pasadas vacías, saltos) queda oculta salvo que se pida. Carga 50 y «Cargar más antiguos» añade 50 (hasta 5000; más allá, filtra). Los datos salen de `GET /eventos.json?nivel=&tipo=&proyecto=&ticket=&q=&limite=` y se piden cada 5 s solo con la vista abierta. El registro se considera al día si su última línea tiene menos de dos intervalos de pasada; eso no asegura que el despachador esté operativo. Las reglas de clasificación están en `scripts/eventos.py`: un mensaje sin regla sale como «Trabajo» con su texto recortado.

## Entregas (ARQ-325)

La portada resume las entregas de hoy, de esta semana y de este mes, cada una frente al mismo tramo del periodo anterior (un martes a las 11:00 se compara con el martes anterior hasta las 11:00, en hora de reloj de Madrid). La vista `#entregas` agrupa por día (14), semana (12) o mes (12): entregas separadas en producto y factoría, coste por entrega y mediana del tiempo desde que un agente empieza el ticket hasta que se finaliza (con cuántos casos). Al elegir un periodo salen sus tickets (con enlace a Jira), sus hitos y «Dónde se fue el tiempo»: trabajo (agentes y validaciones según el log, contando como mucho 60 minutos por ejecución), cuota, espera de PR (suma por ticket, puede solaparse) y paradas. Lo que no se sabe, incluido lo anterior a la primera entrega, es «sin dato». Los datos salen de `GET /ritmo-entregas.json?agrupacion=dia|semana|mes&ultimos=1` (definiciones en `docs/evaluar-factoria.md`) y se vuelven a pedir cada minuto. El código está en `oficina/entregas.js`.

![Vista de entregas de la Oficina, con datos reales del 18 al 25/12/2026](img/oficina-entregas.png)

La captura usa el volcado real de Jira de `tests/datos/`, con el consumo y el log locales. Los títulos se toman del log del despachador; los que no constan allí salen como «sin dato».

## Innovación (ARQ-404 y ARQ-406)

La vista `#innovacion` enseña los experimentos del laboratorio: la pregunta de cada uno, qué dejó y qué se decidió. «Ver qué pasó» abre su presentación: cinco escenas (por qué, qué probamos, qué pasó, qué costó y qué decidimos) que se reproducen como un vídeo, se pausan y se recorren con los botones o las flechas del teclado, también a pantalla completa. No arranca sola. Las perspectivas de negocio, técnica, demo y decisión solo aparecen si la ficha las trae.

![Presentación de un experimento en la Oficina](img/oficina-innovacion.png)

Las fichas salen de los catálogos de `oficina/innovacion/`, que el servidor junta y ordena por fecha: `catalogo-laboratorio.json` (los del registro de decisiones), `catalogo-canal.json` (los del canal de GitHub) y, si existe, `catalogo.json` (los que solo están en este Mac). Una ficha sin `historia` abre en la primera perspectiva que tenga. Para añadir la presentación de un experimento, copia una y cambia:

| Campo | Qué poner |
|---|---|
| `id`, `ticket`, `titulo`, `fecha`, `ficha` | Identificador en minúsculas, clave de Jira, nombre corto, fecha del registro y ruta de su ficha |
| `pregunta`, `leccion`, `siguiente` | Qué se quería saber, qué se aprendió y qué toca ahora, en una frase cada una y sin jerga |
| `decision_registro`, `puntos` | Los mismos que en `docs/innovacion/registro-decisiones.md`; `pendiente` y `null` si aún no se ha decidido o puntuado. `puntos_nota` (opcional) avisa de que la nota es provisional o simulada |
| `relacionados` | Otros tickets del registro que cuenta la misma presentación (opcional) |
| `historia` | Las cuatro primeras escenas: `momento`, `titulo`, `texto` y, si ayuda, un gráfico. La de la decisión se crea sola |

Cada escena admite un gráfico: `pasos` (lista), `casillas` (`logradas` de `total`), `barras` (`unidad` y `valores`; `referencia` marca un tope) o `cifras`. Las cifras salen de la ficha; un valor `null` se lee «No medido». `tests/test_presentacion_innovacion.py` falla si una fila del registro no tiene presentación o no coincide con ella. El código está en `oficina/innovacion.js` y `oficina/presentacion.js`.

## Actualización en pantalla (ARQ-275)

Cuando ya hay una instantánea de Jira, la Oficina puede servirla mientras refresca
los datos en segundo plano. Si la página abre pero fallan los datos, comprueba por
separado la portada y `/estado.json` en `http://127.0.0.1:8765`.

La página consulta cada 5 s con `If-None-Match`; si nada ha cambiado, `/estado.json` responde 304 sin cuerpo
(la ETag no tiene en cuenta `ahora` ni los segundos de Nitro). `oficina/dom.js` actualiza por clave solo lo que
cambia, conserva foco y desplegables y anima los tickets que se mueven (no con «reducir movimiento»). Los botones
muestran pendiente, hecho o error; pausar, activar Nitro y cambiar de motor ofrecen «Deshacer».
Los ajustes están en el panel «Control» (ver `docs/despachador.md`); la portada muestra como chips lo que se
aparta del estado normal (ARQ-277). Si fallan las
consultas, se avisa con la hora del último dato.

## Bandeja, tablero y detalle del ticket (ARQ-278)

- «Necesita tu atención» agrupa los motivos repetidos y ordena los grupos por cuántos tickets desbloquean (los propios más los que dependen de ellos). Cada grupo dice la acción siguiente. Sin avisos se reduce a una línea.
- El tablero muestra todos los tickets recibidos (las finalizadas, solo las últimas) y busca por clave o texto, proyecto y talla en el navegador, sin peticiones.
- Al pulsar una clave se abre un panel lateral. Sus datos salen de `GET /ticket/CLAVE.json` (solo lectura): etapas de la traza, coste verificado de `logs/consumo.jsonl`, enlace a Jira y PR. Lo desconocido se muestra «sin dato». No escribe nada en Jira.

## Aprobar y fusionar un PR en espera (ARQ-339)

El grupo «PR a la espera de una persona» enseña, por cada PR con la etiqueta `revision-humana`, el riesgo, el tamaño, un enlace a los cambios y su situación en GitHub: listo, en conflicto, check en rojo (cuál), comprobando o cambios pedidos. Se consulta aparte y vale 60 s. «Aprobar y fusionar» solo se activa si está listo; aprobar es fusionar, porque `main` no pide aprobaciones.

1. Mira los cambios con el enlace y pulsa el botón. La página envía solo clave, número y commit; el repo sale de `config/proyecto.json`.
2. El servidor vuelve a consultar el PR. Si algo cambió, incluido el commit, responde 409 con el motivo.
3. Se abre una ventana del Mac con proyecto, número, título y riesgo. Compara el commit con el de la fila y pulsa «Fusionar» (Intro cancela; para llegar con el tabulador, activa la navegación por teclado en los ajustes de macOS). Cancelar, cerrarla o no contestar en 60 s es que no.
4. Se comprueba otra vez y se fusiona (squash) ese commit exacto. El ticket lo cierra el despachador en su próxima pasada.

Solo hay una acción a la vez. Mientras dura, la Oficina no se reinicia desde la página. Cada intento anota su inicio y su resultado en `logs/acciones-humanas.jsonl` (fecha, acción, clave, PR, commit y resultado). El código está en `scripts/acciones_oficina.py`; por qué la confirmación va fuera de la página, en [seguridad](seguridad.md#fusionar-desde-la-oficina-arq-339).

### Pedir cambios y rechazar un PR (ARQ-340)

En un PR del despachador con `revision-humana` en GitHub, «Pedir cambios» y «Rechazar» están disponibles incluso con conflictos o checks en rojo. Basta con la etiqueta del PR para que aparezca en la bandeja. Escribe qué debe cambiar o el motivo del rechazo (entre 1 y 2.000 caracteres). El formulario conserva el borrador cuando se actualiza la bandeja. Para rechazar, confirma también en el diálogo nativo del Mac.

La Oficina publica `/cambios <texto>` o `/rechazar <motivo>` como primera línea de un comentario en GitHub. El comentario incluye el commit que viste y en ARQ es público. La cuenta activa de `gh` debe estar en `cuentas_revision`. Si cambió el commit, abre los cambios del PR y vuelve a decidir.

«Pedido» indica que la orden se publicó y «Recogido» que la factoría respondió en el PR. Mientras está «Pedido», la Oficina desactiva el envío de más órdenes y la fusión. Una vez «Recogido», vuelven a estar disponibles: puedes rechazar un PR cuyos cambios siguen pendientes o enviar otra orden. Si fusionas entonces, entra el commit que ves, sin los cambios que la factoría esté haciendo; la ventana del Mac te lo recuerda. Si envías una segunda orden mientras la primera espera cuota, quedará en «Pedido» hasta que se atienda la primera: para rechazar sin esperar, comenta `/rechazar <motivo>` en GitHub. La factoría procesa el comentario por el [flujo habitual](despachador.md#órdenes-en-los-pr-que-esperan-a-una-persona-arq-338) y se encarga de cerrar el PR y devolver el ticket si lo rechazas. La bandeja mantiene visible durante dos minutos el rechazo recogido del PR que acaba de cerrarse en la sesión de la Oficina.

Cada intento registra la acción, el ticket, el PR, el commit, la petición y el resultado en `logs/acciones-humanas.jsonl`. El texto queda en GitHub. Si falla el envío, comprueba los comentarios del PR o reintenta desde el mismo formulario, que reutiliza la petición.

## Reintentar un ticket y relanzar una publicación (ARQ-341)

Los avisos de bloqueo se resuelven desde la propia fila. Cada botón actúa sobre un solo ticket; no hay reintento en bloque.

**Reintentar** (ticket bloqueado en «Tareas por hacer») quita la etiqueta `bloqueado`. La fila enseña el último motivo, cuántas veces se ha intentado y, si hay un PR abierto, avisa de que se continuará ese PR. La indicación es opcional (máx. 1000 caracteres): se comenta en Jira antes, y si el comentario falla no se quita la etiqueta. No pide confirmación en el Mac.

No se ofrece, y la fila dice por qué, si depende de tickets sin terminar, lleva `manual`, `atasco`, `aplazado`, `revision-humana` o `arregla-motor`, o el despachador no lo cogería (talla sin confirmar, XL…). Los `manual` y `aplazado` salen en la cola con su motivo. Si queda una rama remota sin PR abierto, se rechaza al pulsar y hay que borrarla a mano: la Oficina no borra ramas.

**Relanzar publicación** (ticket «En curso» con `bloqueado` y el código ya en `main`) ejecuta `gh run rerun <id> --failed`. El servidor lee el run del comentario completo y comprueba que es del repo del ticket, del workflow que publica ese repo (`publicar.yml` o, si no lo hay, `ci.yml` con job `deploy`, y entonces solo de un push), de `main` y que ha fallado. Si hay un run posterior, relanza ese (solo si también ha fallado) en lugar de publicar una versión vieja. Pide la confirmación nativa del Mac. No cambia nada en Jira: cuando la publicación termine bien, cierra el ticket a mano. No cubre repos que publican con un script desde el Mac.

Ambas acciones vuelven a consultar Jira justo antes de actuar y anotan inicio y resultado en `logs/acciones-humanas.jsonl`.

## Especificaciones y decisiones (ARQ-342)

- **Especificaciones por aprobar**: tickets en «Por hacer» con `spec-propuesta`, sin `spec-ok` y sin criterios de aceptación en la descripción (los que el despachador no coge sin aprobarla), que no sean `manual` ni `aplazado`. Al desplegarla se lee de Jira el último comentario propio que empieza por `📝 Spec propuesta`; se muestra como texto plano. «Aprobar» añade `spec-ok`, y no lo hace si la spec cambió desde que la abriste. Para corregirla, el enlace a Jira.
- **Decisiones**: tickets sin terminar con `decision`, también los `manual` y `aplazado`. El formato está en [flujo de trabajo](flujo-de-trabajo.md#pedir-una-decisión-arq-342).

Los dos grupos cuentan en el total de avisos (cada ticket, una vez) y se ordenan por los tickets que desbloquean. Igual que al fusionar, cada acción se confirma en un diálogo nativo del Mac y anota inicio y resultado en `logs/acciones-humanas.jsonl`.

## Añadir un proyecto (ARQ-352)

En «Control» → «Añadir proyecto», escribe la clave de Jira y la carpeta del repo, ya clonado en este Mac.

1. El servidor comprueba que la clave es válida, no está repetida y existe en Jira, y que la carpeta es la raíz de un repo de git que no usa otro proyecto. Si algo falla, dice qué y no guarda nada.
2. Se abre una ventana del Mac con la clave, el nombre en Jira, la ruta y la publicación (`auto` si el repo ya despliega; si no, `ninguna`). Pulsa «Añadir». Cancelar o no contestar en 60 s es que no.
3. Se guarda en `logs/proyectos-locales.json` y la Oficina se reinicia sola. El despachador lo conoce en su siguiente pasada.

El proyecto sale en la lista **sin marcar**: no se atiende ninguno de sus tickets hasta que lo marques. «Atender todos» tampoco lo marca. Mientras tanto, fusionar, reintentar, relanzar, confirmar talla, aprobar spec y decidir en sus tickets responden «CLAVE no está marcado: márcalo antes en Control». Antes de marcarlo, abre «Qué falta en CLAVE»: repo, `VERSION`, CI, ruleset, transiciones de Jira y publicación, con el arreglo de cada uno (lo mismo que `python3 scripts/doctor.py --clave CLAVE`). El resultado vale un minuto; «Volver a comprobar» lo repite pasado ese tiempo. Para leer las transiciones hace falta al menos un ticket en el proyecto.

El CI vale si `.github/workflows/ci.yml` se llama exactamente `name: Tests`, corre en `pull_request` y tiene un job `tests` propio, sin `matrix` ni `uses`: el despachador no cuenta otro check. Con `matrix`, añade un job final `tests` con `needs`.

Solo vale en este Mac y con autonomía 1: el despachador abre los PR y **siempre los fusiona una persona**, también el que sube `VERSION` si el repo tiene `publicar.yml` (ese, en GitHub). El alta no hace commit ni push ni cambia nada en GitHub o Jira. Cada intento queda en `logs/acciones-humanas.jsonl`. Formato del fichero y cómo pasar el proyecto a la configuración común: [config-proyecto](config-proyecto.md#proyectos-añadidos-en-una-máquina-arq-352).

**Quitarlo** se hace a mano, en este orden: desmárcalo, borra su entrada de `logs/proyectos-locales.json` y pulsa «Reiniciar». Si borras la entrada sin desmarcarlo, o el fichero se rompe con el proyecto marcado, `logs/proyectos` deja de ser válido y el despachador atiende todos los de `config/proyecto.json` hasta que guardes otra selección.
