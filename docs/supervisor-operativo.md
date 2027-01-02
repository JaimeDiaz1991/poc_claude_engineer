# Supervisor operativo de la factoría (ARQ-424, ARQ-425)

**Estado: clasificador offline (ARQ-424) y productor de datos en sombra (ARQ-425). El canario en el Mac está pendiente.** El despacho sigue siendo serie; no hay un segundo planificador. La hipótesis es que una vista común de admisión, ocupación y esperas permite descubrir incidentes que hoy parecen una pausa o una cola vacía. No es evidencia de una mejora real de ritmo todavía.

## Fronteras y responsabilidades

```mermaid
flowchart TD
    D[Despachador: único escritor y ejecutor] -.-> T[(Telemetría y snapshots acreditados)]
    G[Guardián, vigía y resolutor] -.-> T
    T -.-> S[[Supervisor: observación y diagnóstico]]
    S -.-> O[Oficina e informe operativo]
    S -.-> I[Propuestas de I+D]
    I --> P[PoC y decisión]
    P --> R[Ticket normal, revisión, CI y canario]
    R --> D
```

La telemetría del despachador es el [productor en sombra](#productor-en-sombra-arq-425). Las líneas de guardián, vigía y resolutor y las conexiones a Oficina/I+D son el diseño objetivo, no integraciones ya desplegadas. `supervisor.py` solo procesa una entrada JSON y devuelve un informe. Reutiliza en fases posteriores los registros y decisiones de [despacho](despachador.md), [diagnóstico](diagnostico-oficina.md), [métricas](evaluar-factoria.md) y [laboratorio](laboratorio-innovacion.md). El guardián sigue vigilando el servicio, el vigía las dependencias, el resolutor las recetas conocidas y el despachador ejecuta efectos bajo su cerrojo. El supervisor no reclama tickets, modifica prioridades, desactiva pausas, relanza procesos, cambia motor ni fusiona PR.

## Contrato de la PoC

Ejecutar `python3 scripts/supervisor.py < snapshot.json`; la salida JSON se limita a enumeraciones, contadores y propuestas, no copia textos del ticket ni logs. Entrada de hasta 1 MB, ventana cerrada de hasta 7 días, máximo 10.000 intervalos. Fechas ISO 8601 con zona, normalizadas a UTC. Intervalos ordenados, sin solapes, dentro de la ventana; cada estado debe estar **acreditado durante todo el intervalo**, no extrapolado a partir de un latido. `observado` debe ser anterior o igual a `inicio`; la evidencia caduca a los 600 s desde `observado` (límite provisional de ensayo, no configuración de producción). Los huecos, señales no confirmadas, evaluación incompleta y datos caducados se contabilizan como desconocidos.

Ejemplo **sintético**: un motor apto y otro limitado, con capacidad libre y selector que no admitió trabajo. No contiene datos reales del Mac.

```json
{
  "version": 1,
  "origen": "fixture",
  "desde": "2027-01-01T10:00:00+01:00",
  "hasta": "2027-01-01T10:05:00+01:00",
  "intervalos": [
    {
      "inicio": "2027-01-01T10:00:00+01:00",
      "fin": "2027-01-01T10:05:00+01:00",
      "observado": "2027-01-01T10:00:00+01:00",
      "confirmado": true,
      "capacidad": "libre",
      "freno": "ninguno",
      "evaluacion_completa": true,
      "motores_habilitados": ["codex", "claude", "opencode"],
      "motores": {"codex": "apto", "claude": "cuota", "opencode": "incompatible"},
      "causa": "selector",
      "causa_confirmada": true
    }
  ]
}
```

| Campo | Semántica |
|---|---|
| `origen` | `fixture` o `runtime_declarado`. La etiqueta es una declaración del productor, no una certificación. El productor en sombra usa `runtime_declarado`. |
| `confirmado` | Solo `true` acredita cobertura continua del estado; falso o ausente no autoriza inferencia. |
| `capacidad` | `libre`, `ocupada`, `desconocida` del único slot de despacho. `motor_efectivo` opcional para atribuir actividad a un motor. |
| `freno` | `ninguno`, `manual`, `horario`, `tope`, `seguridad`, `ci`, `revision_humana`, `publicacion`, `desconocido`. Solo un **freno de admisión efectivo y acreditado**; un PR en CI o revisión no implica que la cola deba esperar. Un freno legítimo evita clasificar como oportunidad. |
| `evaluacion_completa` | `true` si el productor evaluó todos los motores habilitados por la política vigente y el conjunto de candidatos. Una paginación parcial debe marcarse incompleta. |
| `motores_habilitados`, `motores` | Lista sin duplicados de motores considerados según el modo vigente, y estados por motor. `apto` significa preflight, autenticación, cuota, reservas, presupuesto, política y al menos un candidato elegible confirmados. Otros estados: `cuota`, `reserva`, `sesion`, `error`, `incompatible`, `sin_candidato`, `pausa`, `desconocido`. Una CLI instalada no es evidencia de aptitud. Si todos los motores habilitados se evaluaron, ninguno es apto y hay una sesión ausente o error confirmado, se informa `bloqueada` por disponibilidad del motor, no espera legítima ni ociosidad evitable comprobada; no demuestra que hubiera demanda compatible. |
| `causa`, `causa_confirmada` | `selector`, `relevo_cuota`, `checkpoint`, `espera_ci`, `sin_despacho` o `desconocida`. Se atribuye una causa únicamente si el productor acredita `causa_confirmada: true`; no se deduce del nombre de un ticket. |

Una entrada estructuralmente inválida se rechaza (código 2, sin eco de datos). La ausencia de una evidencia de admisión o de frescura válida produce desconocido. El resultado contiene segundos por clase, motivos, cobertura, oportunidad de cada motor y actividad atribuida. La suma de clases es la ventana total. La oportunidad de motores **no es aditiva**: dos motores aptos para el mismo slot no son dos minutos de ociosidad. Un motor sin tiempo evaluado tiene `oportunidad_s: null`; una ventana enteramente desconocida tiene porcentaje de ociosidad `null`, no 0. `actividad_atribuida_s` es solo el tiempo observado y atribuido; `actividad_sin_motor_s` expone el resto. Los segundos de clase evitable son observados, no una estimación del total desconocido.

## Productor en sombra (ARQ-425)

[`scripts/telemetria_capacidad.py`](../scripts/telemetria_capacidad.py) apunta las decisiones que el despachador ya ha tomado y las convierte en el contrato anterior. No decide nada: no consulta motores ni Jira (la ficha de más abajo sí escribe en Jira), no llama a modelos y, si falla, la pasada sigue igual.

```mermaid
flowchart LR
    D[Despachador, bajo su cerrojo] -->|decisión tomada| E[("logs/capacidad/<br/>AAAA-MM-DD.jsonl")]
    E --> C[construir: intervalos acreditados y huecos]
    C --> S[[supervisor.analizar]]
    S --> I[Informe de capacidad]
```

**Ver el informe** (solo lectura): `python3 scripts/telemetria_capacidad.py --horas 48`. Con `--snapshot` imprime la entrada de `supervisor.py`. Si los logs no están en `logs/` del repo, añade `--logs RUTA` o define `DESPACHADOR_LOGS`.

### Qué se apunta

Cada línea lleva versión del contrato, identificador aleatorio de la pasada, número de orden, hora UTC, reloj monotónico y versión del runtime. No lleva clave de ticket, textos, rutas ni importes: un evento con un campo o valor fuera de las listas no se escribe.

| Evento | Cuándo | Datos propios |
|---|---|---|
| `inicio`, `fin` | La pasada toma el cerrojo y termina, también con una excepción | — |
| `evaluacion` | Admisión decidida | `modo`, `freno`, estado por motor y `politica` (huella de la configuración, el modo y Nitro) |
| `ocupada`, `libre` | Empieza y acaba un ticket | `motor`; cómo acabó (`cierre`) |
| `pulso` | Cada 5 min con un ticket en marcha | — |
| `fase` | Cambia la fase del ticket (agente, verificación, CI…) | `fase` |
| `sin_evaluar` | El turno se usó fuera de la admisión normal (canal de innovación, alternativa local) | — |

En Auto, la evaluación se detiene en el primer motor con ticket: los siguientes quedan `desconocido`. Si falta una página de la cola, también. Correspondencia de frenos: pausa manual y sesión interactiva son `manual`; fuera de franja, `horario`; demasiados PR abiertos, `ci`; descanso entre tickets, `tope`; descanso o corte tras fallos, `seguridad`. El freno por fallos del motor (ARQ-227) se apunta como `error` en todos los motores, porque los para a todos.

### Qué se acredita

- **Ocupada**: entre dos eventos seguidos de la misma pasada separados como mucho 600 s.
- **Libre**: desde una evaluación hasta que arranca la pasada siguiente, y solo si esta llega a la misma conclusión con la misma versión y política. Nunca más de 600 s por evaluación.
- **Todo lo demás es desconocido**, con su motivo en `sin_acreditar_s`:

| Motivo | Significado |
|---|---|
| `mantenimiento` | Trabajo de la pasada antes de decidir (conciliar, atender PR, diagnosticar) |
| `tras_hecho`, `tras_bloqueado`, `tras_pausa`… | Entre el final de un ticket y la siguiente evaluación |
| `cambio_de_estado`, `cambio_de_configuracion` | Las dos evaluaciones difieren: no se sabe cuándo cambió |
| `evidencia_caducada`, `sin_pulso` | Pasaron más de 600 s sin evidencia |
| `reposo_o_reloj`, `reinicio` | El reloj de pared y el monotónico no avanzan igual, o este retrocede |
| `ejecucion_interrumpida`, `eventos_perdidos` | Falta el `fin` de una pasada o algún número de orden |
| `otro_canal`, `sin_evaluar`, `sin_cierre`, `sin_datos` | Turno usado fuera de la cola, pasada sin decisión, tramo aún abierto o sin registros |

`libre_por_estado_s` reparte el tiempo libre acreditado por combinación exacta (por ejemplo, `codex=sin_candidato claude=cuota`), así que separa cuota, reserva, falta de trabajo y falta de sesión sin sumar motores. `sin_candidato` significa que el motor estaba disponible y ningún ticket superó los filtros; no que la cola esté vacía. Incluye los tickets cuya talla o prioridad no admite ese motor. `incompatible` es un rechazo del preflight.

**La ociosidad evitable será casi siempre 0, y no es una buena noticia por sí sola.** Cuando hay motor y ticket, el despachador lo coge al momento. La capacidad perdida se ve en `tras_*` (espera hasta la siguiente pasada) y en `sin_candidato` (motor sin ticket admisible). El productor nunca atribuye una causa.

### Operación, límites y permisos

- **Apagar**: `touch logs/capacidad/desactivado`. **Encender**: borrar ese fichero. Vale al momento y no afecta al despacho.
- **Volver atrás**: revertir el PR, o volver a la versión anterior del runtime. Los ficheros de `logs/capacidad/` se pueden borrar sin consecuencias.
- **Tamaño**: un fichero por día UTC, máximo 2 MB por día y 14 días. Al llegar al máximo deja de escribir y el resto del día queda desconocido.
- **Permisos**: escribe con `0600` en `logs/capacidad/`, fuera de Git. Un solo escritor: la pasada que tiene el cerrojo. `--simular` no escribe.
- **Reloj**: la detección de reposo supone que el reloj monotónico se para con el equipo dormido, como en macOS y Linux. Hay que comprobarlo en el canario.

### Ficha agregada en Jira (ARQ-439)

Al cerrar cada pasada, el despachador (bajo su cerrojo) resume con [`scripts/ficha_canario.py`](../scripts/ficha_canario.py) la última ventana UTC cerrada de 6 h y la comenta en el ticket privado ARQ-426, sin acceso manual al Mac. No llama a modelos ni sube logs.

- **Contenido** (lista cerrada): versión instalada y versión medida, UTC desde/hasta, segundos observados y desconocidos, cobertura, ocupada, ocio evitable, espera legítima, bloqueada por sesión o preflight, evaluaciones y cuántas tenían un motor con fallo, trabajos por motor, cierres y número de eventos. `recuperaciones` e `intervenciones` salen `desconocido`: la telemetría no las registra. Se mide una sola versión, la del último evento de la ventana (`version_medida`); lo de otras queda desconocido. Con cobertura parcial, un recuento sin casos es `desconocido`.
- **Sin datos**: sin versión instalada o sin eventos en la ventana no se publica, así que no declara el inicio del canario. Un valor que no se puede medir es `desconocido`, no 0.
- **Una vez por ventana**: el intento se anota en `logs/capacidad/ficha.json` antes de enviar. Si Jira falla, no se reintenta ni se da por publicada; la copia queda en `logs/capacidad/ficha-ultima.json`. Una ventana sin ninguna pasada posterior antes de cerrarse la siguiente se pierde.
- **Destino**: solo si el ticket responde con credenciales y deniega la lectura anónima (401, 403 o 404). Ante la duda, queda en local y se anota en el log.
- **Apagar solo la publicación**: `touch logs/capacidad/sin-publicar`. `desactivado` apaga también la telemetría.
- **Ensayar en seco** (no escribe ni publica): `python3 scripts/ficha_canario.py --logs RUTA`.

ARQ-426 no se cierra hasta tener 48 h comparables reales y evidencia de mejora.

### Canario

Pendiente. Empieza cuando el runtime del Mac instale la versión con este cambio. Necesita 48 h sin cambiar reparto ni límites:

1. Guardar el informe de 48 h y comprobar que la cobertura explica la mayor parte de la ventana.
2. Contrastar los segundos ocupados y los `HECHO`/`BLOQUEADO` con `logs/despachador.log` del mismo periodo.
3. Comprobar que un reposo conocido del Mac aparece como `reposo_o_reloj`.

Hasta entonces no hay resultados. Después: conectar las métricas por motor (ARQ-371) y validar las propuestas de I+D sin duplicados.

## Memoria e I+D

Cuando dos episodios separados tienen la misma causa confirmada en una ventana, se genera una propuesta por causa con segundos, episodios e hipótesis; varias muestras contiguas cuentan como un episodio. No se crea un ticket ni se ejecuta una receta. La persistencia entre ventanas, el fingerprint por incidente, deduplicación frente al tracker activo y la validación del productor son parte de la siguiente fase. Una propuesta puede acabar en un ticket existente, una receta determinista revisada o una investigación del laboratorio con hipótesis, línea base, tope, fixture, benchmark y decisión. Las causas ARQ-410 (selección), ARQ-416 (checkpoint), ARQ-423 (relevo) se representan mediante escenarios sintéticos; no se atribuyen a una parada concreta ni se reconstruyen logs privados.

## Validación, presupuesto y adopción

Hipótesis: distinguir un slot libre con candidato y motor aptos de una espera legítima permite cuantificar desperdicio sin sumar tres motores. Línea base de comparación: minutos globales de los fixtures, no producción. Coste de ejecución de esta PoC: cero llamadas a motores, sin red, sin dependencias nuevas. Ejecutar `python3 -m unittest discover -s tests -p test_supervisor.py -v`. Los fixtures comprueban oportunidades, causa no confirmada, esperas, modo fijo, cobertura, frescura, solapamiento, atribución y recurrencia. En el ensayo sintético con dos motores aptos durante 5 min y uno apto otros 5 min, la oportunidad global es 600 s, no 900 s; el ejemplo de JSON anterior produce 300 s. Decisión provisional: continuar hacia observación real; no activar en producción ni afirmar ahorros. Pendientes: CI completo, revisión independiente y contraste del productor con el runtime.

## Plan incremental y criterio de salida

| Etapa | Alcance y puerta |
|---|---|
| P0: observación | Productor del despachador hecho en sombra (ARQ-425); falta el canario. Alcance completo: adaptar el productor a latido, selección/preflight, trazas, cierres de PR y libro de gasto. No reproducir las reglas del scheduler; snapshot consistente, identificador de ejecución, caducidad y fuente/versiones. Integrar con ARQ-371. Comparar ventanas de la misma demanda y cobertura. |
| P0: recuperación | Reutilizar ARQ-408/411/412/415/416/422/423 y ARQ-420; el supervisor propone una acción tipada, el despachador la valida bajo el cerrojo y registra antes/después, límites, deduplicación, precondiciones y resultado. No hay un segundo escritor. |
| P1: I+D | Vincular hallazgos con tickets existentes y con la ficha del laboratorio. El canal privado de innovación conserva su aprobación; no iniciar experimentos por texto no confiable ni cambiar sus permisos. |
| P1: Oficina | Vista de estado, ociosidad y cobertura por motor, actividad vs espera, incidentes, decisiones de I+D y evolución de las entregas. Sin cambiar las métricas históricas en silencio. |

Canario inicial: >=48 h comparables con telemetría y cobertura explícitas, sin cambios de reparto ni de límites. Objetivos **propuestos**, no resultados: -50% de ociosidad evitable e intervenciones manuales no planificadas, >=90% de fallos recuperables resueltos sin intervención, >=6 tickets integrados/día combinados cuando haya demanda elegible, calidad y coste sin regresión. Diferenciar PR integrado, publicado y cierre reconciliado; contar por ticket y no por commit de versionado. Medir lead time, MTTR, retrabajo y gasto por motor con denominadores; excluir revisión reservada de las intervenciones no planificadas. Si falta muestra/cobertura, mantener el resultado como no concluyente. El paso a acción requiere revisión humana, política de riesgo intacta, interruptor, rollback y pruebas de no duplicación; mientras Jira sea la fuente activa, no escribir también en GitHub Issues.

Referentes de diseño: [controladores Kubernetes](https://kubernetes.io/docs/concepts/architecture/controller/), [instrumentación Prometheus](https://prometheus.io/docs/practices/instrumentation/), [SLO Google SRE](https://sre.google/workbook/alerting-on-slos/), [ejecución durable Temporal](https://docs.temporal.io/durable-execution). Se reutilizan patrones, no nuevas plataformas ni suscripciones.
