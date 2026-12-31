# Costes y consumo

En qué se va el gasto de la factoría, cómo se mide y qué palancas hay para reducirlo.

> [!IMPORTANT]
> **`$eq` no es dinero facturado.** Es el `total_cost_usd` que informa la CLI de Claude: lo que habría costado por API. Con una suscripción no se paga aparte, pero mide bien cuánta cuota consume cada ejecución.

## Dónde se consume

Cada recuadro redondeado es una llamada a un motor y, por tanto, gasto. Lo demás es código que no consume tokens.

```mermaid
flowchart TB
    j[/"Ticket"/] --> q{"¿Tiene criterios?"}
    q -->|no| r(["Refinado<br/>tope de una XS"])
    q -->|sí| b
    r --> h["Una persona aprueba la spec"] --> b
    b(["Construcción<br/>tope de la talla"]) --> t["Tests"]
    t -->|fallan| c(["Corrección<br/>lo que quede del tope"])
    t -->|pasan| v(["Validación<br/>tope 0,40 $eq"])
    v -->|falla| c
    c --> t
    v -->|pasa| p["PR, CI y publicación"]
    p -.-> x(["Revisión externa del PR<br/>no se registra aquí"])
    t -.->|"si se bloquea"| f(["Retrospectiva"])
```

## Lo que muestran los datos

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/coste-fases-oscuro.svg">
  <img alt="Coste registrado por fase en Claude: la construcción concentra el 89 %. Valores en la tabla siguiente." src="assets/coste-fases-claro.svg" width="100%">
</picture>

- **Construir se lleva el 89 % del gasto.** Validar, corregir, refinar y aprender de los fallos suman el 11 %: las puertas de calidad son baratas frente a lo que protegen.
- **El 90 % del contexto de entrada se lee de caché.** 126,4 de los 140,3 millones de tokens de entrada. Mantener estable el principio del prompt es la mayor palanca de ahorro que ya está funcionando.
- **El 36 % del gasto en construir acabó en ejecuciones fallidas** (tallas XS a M). En M terminan bien 28 de 49. Reducir fallos con mejores specs y tickets más pequeños es el margen de mejora más grande.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/coste-tallas-oscuro.svg">
  <img alt="Distribución del coste por ejecución según la talla. Valores en la tabla siguiente." src="assets/coste-tallas-claro.svg" width="100%">
</picture>

| Talla | Ejecuciones | Terminan bien | p25 | Mediana | p75 | Tope | Duración mediana |
|---|---|---|---|---|---|---|---|
| XS | 34 | 24 | 0,16 | 0,25 | 0,34 | 1,00 | 1,6 min |
| S | 41 | 29 | 0,23 | 0,40 | 0,49 | 1,80 | 2,4 min |
| M | 49 | 28 | 0,62 | 0,97 | 1,18 | 2,70 | 5,5 min |

Importes en `$eq` por ejecución del agente, sin validación ni correcciones. La talla L solo tiene 2 ejecuciones: no se publica.

| Fase (Claude) | Llamadas | `$eq` |
|---|---|---|
| Construcción | 167 | 97,97 |
| Validación | 36 | 5,20 |
| Corrección | 15 | 3,21 |
| Refinado de la spec | 22 | 2,57 |
| Retrospectiva | 35 | 1,07 |

El desglose de un ticket concreto, llamada a llamada, está en el [caso ARQ-249](ejemplos/ARQ-249.md#lo-que-costó).

### De dónde salen los datos

De [`docs/datos/consumo.json`](datos/consumo.json): una instantánea agregada de `logs/consumo.jsonl` entre el 5 y el 21 de diciembre de 2026 (300 registros de los dos proyectos). Los gráficos se dibujan a partir de ella y un test comprueba que estas tablas coinciden.

- Los registros más antiguos no anotaban el motor; como tienen coste, se cuentan como Claude.
- «Terminan bien» es el resultado de la ejecución, no de la calidad del código. No es un experimento controlado: cada ticket es distinto.
- opencode aparece con 21 llamadas y coste 0 (corre en local; la electricidad no se mide). Codex, con 4 llamadas y 0,035 $: muy pocas para comparar motores.

## Qué se mide y qué no

| Métrica | Claude | Codex | opencode |
|---|---|---|---|
| Coste por llamada | Observado (`$eq`) | Calculado: tokens × tarifa | 0 por definición |
| Tokens de entrada, salida y caché | Observados | Solo el total en `consumo.jsonl` | No disponible |
| Tokens de razonamiento | No se registran aparte | No se registran aparte | No disponible |
| Duración, vueltas y resultado | Observados | Observados | Observados |
| Coste por rol | Estimado por reparto de tokens | Sin dato | No aplica |
| Cuota real del plan | Observada (línea de estado) | Observada si la CLI la expone | No aplica |

**Fuera del registro:** la revisión de PR en GitHub Actions y las sesiones interactivas. El [cuadre semanal](ritmo-y-presupuesto.md#cuadre-semanal-contra-la-cuota-real-arq-249-fase-3) calcula cuánta cuota se escapa por ahí.

El contrato de métricas ya existe: es el evento del [libro de gasto](ritmo-y-presupuesto.md#libro-de-gasto-por-motor-arq-247-fase-1). Un valor que no se conoce no se apunta como 0: queda `null` o, si es el coste de una llamada con tope, se cuenta el tope con la fuente `tope_supuesto`.

## Auditoría al cerrar (ARQ-104)

En cada cierre suyo, el despachador comenta en el ticket el coste previsto al reclamarlo frente al total real (`scripts/auditor.py`), en EUR (con los factores del presupuesto) y con la diferencia. Es relevante si el real supera 1,5 veces lo previsto o no llega a la mitad. Solo propone otra talla si hubo una única ejecución correcta; nunca cambia tallas ni presupuestos. Si falta la previsión o algún coste, lo dice y no concluye. Los cierres interactivos no se auditan.

## Modelo económico

| Tipo de coste | En esta factoría |
|---|---|
| Suscripción | Claude Pro y Codex Plus: importe fijo al mes. El límite es la cuota, no la factura |
| API de pago por uso | Admitida con `plan: "api"`: solo topes de gasto, sin ventana de 5 h |
| Modelo local | opencode con Ollama: sin coste por token; consume tu máquina |
| Infraestructura | GitHub Actions, Cloudflare Workers y Jira. La factoría no mide su coste |

Las tarifas viven solo en [`config/tarifas.json`](../config/tarifas.json), con versión y unidad por motor; cada evento guarda la versión que usó. Codex anota la fuente y la fecha de consulta de sus precios (`fuente_precios`, `fecha_precios`); Claude y opencode, todavía no.

**Codex (ARQ-303).** El modelo es el que responde `thread/start`, no el de la configuración, y queda en el libro y en `logs/consumo.jsonl`. Cada modelo de `motores.codex.modelos` lleva sus cuatro precios y su `tope_usd` por turno. El despachador presupuesta en la escala de referencia (0,30 $, GPT-6 Luna) y el adaptador la multiplica por `tope_usd / 0,30` (`factor_tope`): el coste guardado son dólares del modelo real y contra el tope de la talla se descuenta `coste / factor_tope`. El valor inicial de cada `tope_usd` permite al menos los mismos tokens que el tope anterior. Un modelo sin precio completo no pasa el preflight (el ticket no se reclama). Las filas antiguas no se reescriben.

Un `tope_usd` que no cubra la reserva en curso (dos ventanas de 128.000 tokens a precio de salida) tampoco pasa el preflight. Un turno que falla sin contadores, ya conocido el modelo, se apunta por su tope en dólares (criterio conservador).

Aviso: los presupuestos diario y semanal suman `consumo.jsonl` sin convertir, así que un modelo caro de Codex pesa en ellos más que antes; la admisión, en cambio, estima cada ticket en la escala de referencia y puede quedarse corta.

Jira muestra además unos «EUR imputados». Son un reparto de la cuota fija entre tickets, útil para comparar, no un gasto adicional: [fórmula y supuestos](ritmo-y-presupuesto.md#coste-por-ticket-presupuesto-y-real).

## Palancas disponibles

| Palanca | Dónde | Estado |
|---|---|---|
| Tope por ticket | Talla; se pasa a la CLI y corta la ejecución | Disponible |
| Tope por validación | 0,40 `$eq`, aparte del tope del ticket | Disponible, fijo en código |
| Límites por día, 5 h y semana, y reserva para ti | `config/despachador.json` | Disponible |
| Menos agentes en tickets pequeños | Flujo de la talla | Disponible |
| Skills por talla | `tallas.*.skills` | Disponible |
| Modelo, esfuerzo y turnos por talla y rol | `tallas.*.roles` y `turnos` | Disponible, sin configurar: hoy todo usa `sonnet` |
| Vueltas de corrección | Máximo 2, dentro del tope del ticket | Disponible, fijo en código |
| Freno por cuota real y corte tras 3 fallos | Automático | Disponible |
| Motor local cuando no hay cuota | Etiqueta `motor-opencode` | Disponible para XS y S |
| Tope por agente | — | No existe: el tope es de toda la ejecución |
| Escalado a un modelo superior | — | No existe |
| Paralelismo | — | No existe: un ticket cada vez |

Detalle de cada freno y su orden: [ritmo y presupuesto](ritmo-y-presupuesto.md).
