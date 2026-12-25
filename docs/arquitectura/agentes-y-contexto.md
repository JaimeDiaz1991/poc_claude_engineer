# Agentes y contexto

Quién hace qué, qué información recibe cada uno y dónde queda guardada. La lista completa de agentes y herramientas está en el [inventario](../generado/inventario.md#agentes).

## Quién colabora con quién

```mermaid
sequenceDiagram
    autonumber
    participant D as Despachador
    participant A as Agente principal
    participant R as revisor
    participant V as Validador
    participant C as Checkpoints
    D->>A: ticket, misión, reglas y límites
    A->>C: planificada (plan)
    A->>A: implementa con tests
    A->>C: implementada (evidencia)
    A->>R: plan y rama, sin su razonamiento
    R-->>A: hallazgos y veredicto
    A->>C: revisada y completada
    A-->>D: resultado en JSON y commits
    D->>D: ejecuta los tests por su cuenta
    D->>V: spec y copia limpia del commit
    alt algún escenario falla
        V-->>D: solo los escenarios fallidos
        D->>A: corrige esto (máx. 2 vueltas)
    else todos pasan
        V-->>D: ok
    end
    D->>D: PR, puerta de riesgo, fusión y publicación
```

Cuántos agentes participan **depende de la talla**, no es fijo: en XS trabaja uno solo; en S se añade el revisor; en M y L entran `planificador`, `programador` y `revisor`. Cada traspaso cuesta tokens y pierde matices, así que solo se paga cuando compensa ([por qué](../buenas-practicas.md#arquitectura-del-agente)).

En opencode los roles son tres ejecuciones seguidas; en Codex, un único turno que los recorre en orden.

Codex no recibe la plantilla de Claude: tiene la suya, [`scripts/prompt-codex.md`](../../scripts/prompt-codex.md), con un modo por fase (completo, corrección y validación). El texto fijo va delante y los datos del ticket detrás, para aprovechar la caché de entrada. De `FACTORY_RULES.md` solo recibe los ficheros prohibidos (con los umbrales) y las dudas, además de la misión; las órdenes de Git, suite completa, Jira y checkpoints no le llegan porque las ejecuta la factoría. El `scripts/prompt-agente.md` propio de un repo consumidor tampoco le llega (sí sus bloques declarados).

## Qué ve cada uno

| Rol | Recibe | No recibe, a propósito |
|---|---|---|
| Agente principal | Ticket, comentarios, misión, reglas, normas de la talla | Tokens de Jira, GitHub y Cloudflare en su entorno |
| `revisor` | Plan y código | El razonamiento de quien programó |
| Validador | Spec y copia del commit sin `.git` ni `notas/` | Plan, comentarios e historial |
| Corrección | Los hallazgos, como datos delimitados | El resto de escenarios reservados |
| Revisor externo del PR | Diff y extracto saneado del ticket | Acceso a Jira |

Las revisiones de PR y los hallazgos que vuelven al programador entran **delimitados como datos**. La descripción y los comentarios del ticket, en cambio, se insertan tal cual en el prompt: **quien pueda escribir en Jira puede influir en el agente**. Tampoco se le ocultan las claves SSH ni la configuración de jira-cli de la máquina.

Los escenarios del validador se guardan fuera del worktree; el aislamiento es por permisos, no un sandbox ([límites](../despachador.md#validación-de-aceptación-arq-94)).

## Ciclo de vida del contexto

```mermaid
flowchart TB
    subgraph carga [1 · Carga]
        t[/"Ticket"/] --> p
        m[/"MISSION.md y FACTORY_RULES.md"/] --> p
        s[/"Skills según la talla"/] --> p
        p["Prompt acotado"]
    end
    subgraph uso [2 · Uso]
        p --> a(["Agente"])
        a <-->|"caché de prompt"| k[("Proveedor")]
    end
    subgraph guarda [3 · Persistencia]
        a -->|"plan · hallazgos · evidencia"| e[("logs/ejecuciones")]
        a -->|commits| g[("Rama git")]
    end
    subgraph vuelve [4 · Reutilización]
        e -->|"reanudar en la fase siguiente"| a
        f["Ticket fallido"] --> r["Retrospectiva"] --> l[/"Lecciones: PR que revisa una persona"/]
        l --> m
    end
```

- **Se acota al entrar.** Cada talla carga solo sus skills y veta las demás; los hallazgos y extractos tienen un máximo de caracteres.
- **No se comprime la conversación.** La factoría no resume historiales: persiste artefactos pequeños y con esquema, y cada fase arranca con ellos.
- **Se confirma por fases.** `iniciada → planificada → implementada → revisada → completada`. Sin la última, el despachador rechaza el resultado aunque los tests pasen.
- **Aprende con permiso.** Las lecciones de los fallos se proponen en un PR semanal que nunca se fusiona solo.

La decisión de sacar los traspasos del checkout está en [ADR-201](../adr/ADR-201-traspasos-aislados.md). El esquema de etapas y la reanudación, en [traza](../traza.md).
