# Arquitectura

Qué piezas tiene la factoría, dónde están sus fronteras y qué está construido de verdad. El recorrido de un ticket, paso a paso, está en [flujo de trabajo](../flujo-de-trabajo.md).

## Contexto del sistema

Quién habla con la factoría y qué circula por cada frontera.

```mermaid
flowchart TB
    persona([Persona])
    jira[/"Jira: tickets y estados"/]
    factoria[["Factoría<br/>orquesta, limita y publica"]]
    motores{{"Motores de IA<br/>Claude · opencode · Codex"}}
    producto[/"Repos de producto<br/>código, tests, CI y misión"/]
    github[/"GitHub: PR, checks y releases"/]
    nube[/"Cloudflare: web publicada"/]

    persona -->|"pide y aprueba specs"| jira
    persona -->|"fusiona lo delicado"| github
    jira <-->|"tickets · resultado y coste"| factoria
    factoria -->|"prompt con límites"| motores
    motores -->|"commits en un worktree"| producto
    factoria -->|"rama y PR"| github
    producto --- github
    github -->|"Actions despliega"| nube
```

## Contenedores

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/arquitectura-oscuro.svg">
  <img alt="Contenedores de la factoría y sus flujos. La tabla siguiente describe cada pieza." src="../assets/arquitectura-claro.svg" width="100%">
</picture>

<sub>[Versión estática](../assets/arquitectura-estatico-claro.svg). Línea continua: control. Línea discontinua: información. [Gramática visual completa](../documentacion-viva.md#gramática-visual).</sub>

| Pieza | Responsabilidad | Lo que no hace | Código |
|---|---|---|---|
| Despachador | Ciclo completo: elegir, reclamar, lanzar, verificar, publicar y cerrar | Escribir código | [`despachador.py`](../../scripts/despachador.py) |
| Contrato de motores | Capacidades, preflight y resultado normalizado | Elegir ticket | [`motores.py`](../../scripts/motores.py) |
| Checkpoints | Plan, hallazgos y fase confirmada de cada ejecución | Guardar credenciales o salidas crudas | [`traspasos.py`](../../scripts/traspasos.py) |
| Traza | Etapa del ticket y su historial | Sustituir a Jira | [`traza.py`](../../scripts/traza.py) |
| Validador | Probar los criterios sobre una copia limpia | Ver el plan o corregir | [`validador.py`](../../scripts/validador.py) |
| Puerta de riesgo | Clasificar el diff y decidir quién fusiona | Acceder a la red: es una función pura | [`riesgo.py`](../../scripts/riesgo.py) |
| Libro de gasto | Un evento por llamada a un motor, solo de añadir | Frenar el trabajo | [`gasto.py`](../../scripts/gasto.py) |
| Oficina | Panel web local: ver la cola, pausar, elegir motor | Exponerse fuera de la máquina para controlar | [`oficina.py`](../../scripts/oficina.py) |
| Runtime | Copia aislada en la última versión verificada | Seguir la rama en la que estés editando | [`actualizar-runtime.sh`](../../scripts/actualizar-runtime.sh) |

## Fronteras: qué pertenece a quién

| Ámbito | Contiene | Documentación |
|---|---|---|
| **Núcleo de la factoría** | Despachador, roles, prompts neutrales, puertas, costes | Este repo |
| **Integraciones** | Adaptadores de motor, Jira, GitHub, Cloudflare, señales | Este repo, junto a su contrato |
| **Proyectos consumidores** | Código, tests, CI, `VERSION` y `MISSION.md` | El repo de cada producto |

El único acoplamiento es el [contrato de proyecto](../config-proyecto.md). `init-proyecto.py` no copia prompts ni roles al producto, y un producto no importa nada de la factoría. Su documentación interna tampoco debe llegar allí.

## Qué está hecho y qué no

| Capacidad | Estado | Detalle |
|---|---|---|
| Ciclo ticket → versión publicada | Implementado | [Flujo](../flujo-de-trabajo.md) |
| Tres motores tras un contrato común | Implementado; Codex, experimental | [Motores](motores-y-recuperacion.md) |
| Reanudar desde el último checkpoint | Implementado en Claude y opencode, mientras el agente no haya terminado | [Recuperación](motores-y-recuperacion.md#cuando-se-agota-la-cuota) |
| Topes por ticket, día, 5 h y semana | Implementado | [Costes](../costes.md#palancas-disponibles) |
| Validación de aceptación independiente | Implementado en el ciclo normal; **no** en la vía automática de opencode | [Despachador](../despachador.md#validación-de-aceptación-arq-94) |
| Puerta de riesgo | Implementado en el ciclo normal; **no** se aplica en la vía automática de opencode | [Límite conocido](motores-y-recuperacion.md#límites-conocidos) |
| Planificar y programar en un solo agente | Experimental, desactivado (`esquema_agentes`) | [PoC ARQ-176](../innovacion/poc/ARQ-176-informe-comparativo.md) |
| Coste por rol dentro de una ejecución | Experimental: estimado en Claude, sin dato en Codex | [Detalle](../ritmo-y-presupuesto.md#coste-por-rol-dentro-de-la-ejecución-arq-252-fase-5a) |
| Relevo general y automático entre los tres motores | Planificado (ARQ-206); hoy solo hacia opencode y con etiqueta | [Límites](motores-y-recuperacion.md#límites-conocidos) |
| Varios tickets en paralelo | Planificado: solo está la base | [Traza](../traza.md#paralelismo-base-preparada) |
| Selección automática de modelo por coste o calidad | No existe | Se configura a mano por talla y rol |

## Fuentes de verdad

La documentación explica; estos ficheros mandan. El [inventario](../generado/inventario.md) se genera a partir de ellos.

| Sobre | Fuente |
|---|---|
| Agentes | `.claude/agents/`; las copias de opencode se generan con `sincronizar-agentes.py` |
| Instrucciones para agentes | `CLAUDE.md`; `AGENTS.md` se genera a partir de él |
| Motores y capacidades | `CONTRATOS` en `scripts/motores.py` |
| Tallas, topes y flujo | `TALLAS` en `scripts/despachador.py` |
| Fases y etapas | `scripts/traspasos.py` y `scripts/traza.py` |
| Riesgo | `scripts/riesgo.py` (código) y `FACTORY_RULES.md` (norma) |
| Proyectos | `config/proyecto.json` |
| Ritmo y modelos | `config/despachador.json` |
| Tarifas | `config/tarifas.json` |

## Decisiones y lo que cuestan

| Decisión | A cambio de |
|---|---|
| Un proceso local con ficheros, sin base de datos ni servicio | Simplicidad y coste cero, pero el estado vive en una máquina: en Actions `logs/` no persiste |
| Orquestación en Python, no en un prompt | Reglas verificables con tests, pero cada paso nuevo es código |
| Un ticket cada vez, con cerrojo global | Sin carreras ni sorpresas de cuota, pero menos caudal |
| Worktrees en `/tmp` | Aislamiento barato; un reinicio del sistema pierde lo que no tenga commit ([ADR-217](../adr/ADR-217-worktrees-temporales.md)) |
| Riesgo alto siempre para una persona | Seguridad; los cambios de la propia factoría esperan a que alguien los fusione |
