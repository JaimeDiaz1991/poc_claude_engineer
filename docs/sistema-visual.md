# Sistema visual de la Oficina

La referencia para rediseñar el panel local. Se ve funcionando en la [maqueta](diseno/oficina-maqueta.html): un fichero sin dependencias ni red, con datos ficticios. Descárgalo y ábrelo en el navegador. La Oficina actual ya usa sus colores (`oficina/tokens.css`); la portada (frase de estado y línea del ticket) sigue la maqueta desde ARQ-276. El resto de vistas aún no.

La idea que lo ordena: **toda la expresividad va en la línea del ticket en curso; lo demás es texto, espacio y filetes.** La línea sube cuando trabaja un agente, que es cuando se gasta, y baja cuando comprueba una máquina.

## Color

Los nombres dicen para qué sirve cada color, no cuál es. En CSS son variables con `light-dark(claro, oscuro)`; el tema sigue al sistema y se puede fijar a mano.

| Token | Claro | Oscuro | Uso |
|---|---|---|---|
| `--fondo` | `#f5f7fa` | `#1d1c22` | Página |
| `--tarjeta` | `#ffffff` | `#2a2931` | Banda de la línea, tarjetas, paneles y campos |
| `--marco` | `#e9edf3` | `#24232a` | Superficie hundida: medidores, preguntas, estado al pasar |
| `--linea` | `#d6dce5` | `#3f3d49` | Filetes. Solo separan, nunca delimitan un control |
| `--borde` | `#7a8596` | `#817d90` | Borde de controles y formas pendientes |
| `--tinta` | `#1b2330` | `#ecebf0` | Texto, botón principal y opción elegida |
| `--suave` | `#56606f` | `#b0adbb` | Texto secundario y sistemas externos |
| `--sobre` | `#ffffff` | `#1d1c22` | Texto y dibujos sobre un relleno de color |
| `--control` | `#46536b` | `#c3c9d6` | Despachador |
| `--agente` | `#1c68c4` | `#5aa5f5` | Agente, coste de IA y foco del teclado |
| `--motor` | `#a8440b` | `#f08a4f` | Motor de IA; en Consumo, los bucles |
| `--persona` | `#6a4ce2` | `#ab9df5` | «Te necesita» y todo lo que decide una persona |
| `--puerta` | `#006e5a` | `#2cc4a8` | Validación, CI y fusión automática |
| `--bien` | `#00731a` | `#3fc455` | Resultado correcto, cuando haya que nombrarlo |
| `--mal` | `#c22f30` | `#f27a7b` | Fallo o bloqueo |

Los tonos con significado son los de los [diagramas](documentacion-viva.md#gramática-visual). Cambia `--control`: aquí es neutro, porque el violáceo de los diagramas se confunde con `--persona`.

## Medidas

| Escala | Valores |
|---|---|
| Letra | 12, 14, 16, 20, 28 y 40 px. Tipografía del sistema y cifras tabulares |
| Espacio | 4, 8, 12, 16, 24, 32 y 48 px |
| Radio | 6 (controles), 12 (avisos) y 999 (píldoras) |
| Duración | 120 ms (respuesta al pasar), 240 ms (entrar y salir) y 600 ms (avance de la línea) |

- **Letra**: 40 para la frase de estado y los medidores, 28 para títulos de vista y tiempos, 20 para secciones, 16 para leer, 14 para apoyo y 12 para rótulos de datos.
- **Elevación**: plano (filete), flotante (avisos) y panel lateral. En oscuro no hay sombra: elevan el borde y una superficie más clara.

## Componentes

| Componente | Cómo es |
|---|---|
| Botón | 44 px de alto. Principal en tinta, uno por grupo; el resto, con borde. Desactivado: borde discontinuo |
| Opción | Botón que se queda elegido: relleno en tinta. Desactivada: discontinua, y la elegida sobre `--marco` |
| Chip | Solo para lo que se sale de lo normal: pausa, Nitro, motor alternativo, enfoque, horario, despachador parado. Si todo es normal, no hay ninguno |
| Tarjeta | Solo en el tablero, donde cada ticket es un objeto. Las listas usan filas con filete |
| Medidor | Barra con su cifra, su reinicio y la antigüedad del dato. Rojo a partir del 90 % |
| Aviso | Flotante, 8 segundos, con «Deshacer» si se puede. No se va mientras tenga el foco o el puntero encima |
| Panel lateral | `<dialog>` modal a la derecha. Cierra con Esc, fuera o botón, y devuelve el foco |
| Estación | Botón con forma propia, nombre y duración. Hecha: rellena. Actual: grande, con halo y tiempo. Pendiente: hueca |

Las formas de las estaciones siguen la gramática común: externo con borde discontinuo, despachador con doble borde, agente y persona en píldora, puerta con esquinas cortadas.

## Reglas

1. El color nunca va solo: siempre hay forma o texto. Texto a 4,5:1 y bordes de control a 3:1.
2. No hay ámbar de aviso, porque se confunde con `--motor`. Violeta si te necesita, rojo si ha fallado, neutro en lo demás.
3. Un dato que falta se escribe «sin dato». Nunca un cero.
4. Se agrupa con espacio y filetes antes que con cajas.
5. Solo se mueven el testigo, el halo y lo que cambia por la persona o por el dato. Con `prefers-reduced-motion`, o eligiendo «Quieta» en Control, nada se mueve.
6. Una acción se llama igual en el botón y en el aviso. Lo delicado pide confirmación en el sitio, nunca con una ventana del navegador.
7. Frases cortas, en segunda persona y sin jerga. Primero qué pasa y después qué hacer.
8. «Todo va bien» solo se dice si el despachador da señales. Si está parado o falla, la frase lo dice y debajo va qué hacer.
9. Una sola región `role="status"`. Los contadores no se anuncian.

## De dónde sale cada dato

«Pendiente» significa que `/estado.json` no lo da todavía; la vista cae a «sin dato», como enseña el escenario «Faltan datos». Los campos están comprobados con `scripts/oficina.py`. En `viaje`, un dato ausente o dañado es `null`, nunca 0.

| Dato de la maqueta | Campo de `/estado.json` |
|---|---|
| Trabajando, en reposo, parado | `despachador.modo`, `despachador.motivo` |
| Ticket en curso y su ficha | `despachador.ticket` y su entrada en `tickets` |
| Etapa a grandes rasgos | `etapa` (refinado, planificado, construyendo, validando, en_pr, desplegado) |
| Qué agente trabaja: planifica, implementa o revisa | `viaje.fase`: la última fase confirmada (iniciada, planificada, implementada, revisada, completada), no la que está ocurriendo |
| Qué ocurre ahora y desde cuándo | `viaje.paso` (refinado, agente, correccion, validacion, pr, publicacion) y `viaje.paso_desde`, deducidos del log. Dentro de «agente» manda `viaje.fase`; con Codex, «iniciada» no dice en qué fase va, porque las confirma todas al acabar |
| Motor, modelo y tiempo máximo | `viaje.motor`, `viaje.modelo` (solo si ya hay una ejecución de este viaje anotada) y `viaje.limite_min` |
| Hora de inicio y duración de cada etapa | `viaje.inicio` y `viaje.etapas[]` (`etapa`, `ts`), de la [traza](traza.md); la duración es la diferencia entre horas |
| Coste y tope del ticket | `viaje.coste` (solo ejecuciones terminadas) y `viaje.tope`; `viaje.sin_contar` avisa de que hay un agente en marcha cuyo gasto aún no se conoce |
| Número de correcciones del ticket | `viaje.correcciones` |
| PR y CI | `semaforo` |
| Último ticket publicado, con sus tiempos y versión | `viaje`, cuando `viaje.en_curso` es falso: `viaje.clave`, `viaje.inicio`, `viaje.fin`, `viaje.etapas[]` y `viaje.version` |
| Despachador parado o con error | `latido` (`viejo`, `error`, `fin`, `motivo`) |
| Lo que te necesita y en espera | `atencion` (`bloqueados`, `humanos`, `tallas`, `xl`, `en_espera`). `humanos` solo trae tickets con la PR abierta |
| Antigüedad | `atencion.bloqueados[].desde`; en los demás grupos, pendiente |
| Siguiente ticket | `cola.siguiente`; los dos que van detrás, pendiente |
| Tickets que esperan su momento | `cola.esperando` (clave y motivo), sin los que ya salen en `atencion` |
| Próxima pasada | `despachador.siguiente` |
| Freno actual | `freno`, un texto; «ninguno» no se enseña. Cuándo se libera va dentro de `cola.motivo` |
| Pausa, Nitro, motor, proyectos, enfoque y horario | `despachador.pausa_hasta`, `nitro_restante`, `motor`, `proyectos`, `enfoque`, `franjas` |
| Tope de hoy | `despachador.hoy_desde`, `sin_tope_diario` y `consumo` |
| Sesión y semana | `cuota` (`sesion`, `semana`, `reinicio_*`, `anotado`) y `limite` |
| En qué se va el gasto | `saco.categorias` |
| Coste por ticket reciente | `sacos.tickets[]` (`coste`, `tope`, `ok`) |
| Métricas y racha | `metricas_factoria` (`exito_primera`, `coste_por_pr`, `tiempo_ciclo_min`, `pct_sin_humano`) y `racha` |
| Calendario de hitos | `/calendario.json`, por día (`versiones`, `bloqueos`, `gasto`, `reinicio_cuota`, `hitos`) |
| Últimos eventos | `eventos` |
| Hora del último dato, sin conexión | `ahora` de la última respuesta recibida |

El tablero sigue al despachador: el ticket está «En curso» en todas las etapas y pasa a «En revisión» solo cuando espera a una persona.

De las acciones de «Te necesita», hoy solo existe aceptar una talla (`/talla`). Devolver a la cola, dar el visto bueno, partir un XL y deshacer están pendientes.
