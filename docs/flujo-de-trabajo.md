# Flujo de trabajo agéntico

De un ticket de Jira a una entrega con las puertas de su proyecto. La pasada puede encadenar tickets en serie según los [límites del inventario](generado/inventario.md#límites-de-encadenado).

El porqué de estas decisiones, con sus fuentes: [buenas prácticas agénticas](buenas-practicas.md).

## 1. Visión general

```mermaid
flowchart LR
    J[Jira<br/>proyectos configurados] -->|ticket elegible| D[Despachador<br/>launchd, cada 10 min]
    D -->|crea| W[Worktree local<br/>~/.agentes-lab-worktrees/repo-huella/local/ARQ-N]
    D -->|lanza| M[Motor de IA<br/>claude, opencode o codex]
    M -->|cambios en la rama| W
    D -->|push + PR| G[GitHub]
    G -->|check tests| A[Actions<br/>ci.yml / publicar.yml]
    A -->|despliega| C[Cloudflare]
    A -->|tag + release vX.Y.Z| G
    D -->|fixVersion + Finalizada| J
```

| Pieza | Qué es |
|---|---|
| Jira | Fuente de las demandas (tablero configurado en `jira.board` de `config/proyecto.json`) |
| Despachador | `scripts/despachador.py`, lanzado por launchd cada 10 min |
| Worktree | Copia aislada del repo para cada ticket |
| Motor de IA | Selección fija o Auto según [preferencia, disponibilidad y contrato](arquitectura/motores-y-recuperacion.md#cómo-se-elige) |
| GitHub / Actions | PR, check `tests`, publicación |
| Cloudflare | Hosting de la web publicada |

## 2. Agentes y responsabilidades

| Agente | Entra | Sale | NO hace |
|---|---|---|---|
| Orquestador (sesión principal) | Ticket | Coordina, comenta en Jira, commit | No programa a ciegas; no salta la revisión |
| `planificador` | Resumen y descripción del ticket | Plan estructurado devuelto al orquestador | No escribe código |
| `programador` | El mismo plan aprobado, pasado explícitamente | Código y tests | No toca Jira ni hace push |
| `revisor` | Rama con cambios (sin ver el razonamiento del programador) | Veredicto: APROBADO / CAMBIOS NECESARIOS | No edita |
| Despachador | Cola de Jira | PR, versión publicada, estado del ticket | No programa; nunca fusiona a ciegas |

Solo el orquestador y el despachador usan `jira`; los subagentes no.

**Esquema fusionado (ARQ-176, opt-in, NO activado).** El agente `constructor` hace de `planificador` + `programador` en un solo contexto (lo específico de planificar va en su prompt: una skill nueva rompería los guardarraíles de `docs/skills.md`), según la guía de Anthropic «When to fold subagents into your main agent loop»: roles muy acoplados y en serie pierden información en el traspaso. `revisor` (y el validador) siguen separados porque verificar sin el contexto del constructor es el caso donde los subagentes sí compensan. Está disponible como opt-in (`"esquema_agentes": "constructor"` en `config/despachador.json`, solo motor claude; en opencode/codex el despachador usa `tres_agentes` con aviso) pero NO está activado: el valor por defecto sigue siendo `"tres_agentes"` (planificador → programador → revisor) hasta la medición A/B de ARQ-258. Decisión «ajustar», reversible: ver el informe `docs/innovacion/poc/ARQ-176-informe-comparativo.md`.

## 3. Flujo entre agentes

```mermaid
sequenceDiagram
    participant O as Orquestador
    participant P as planificador
    participant G as programador
    participant R as revisor
    O->>P: ticket (resumen + descripción)
    P-->>O: plan de esta ejecución
    O->>G: plan
    G-->>O: código + tests
    O->>R: rama a revisar
    alt APROBADO
        R-->>O: veredicto OK
    else CAMBIOS NECESARIOS (máx. 2 vueltas)
        R-->>O: hallazgos
        O->>G: hallazgos
        G-->>O: correcciones
        O->>R: nueva revisión
    end
    O->>O: commit «ARQ-N: …»
```

En modo interactivo el humano da el visto bueno al plan. El orquestador conserva ese contenido y lo entrega al programador y al revisor; no usa el checkout como canal compartido. En autónomo no se espera aprobación, y según la talla del ticket las vueltas pueden limitarse a una.

## 4. Ciclo del ticket en Jira

```mermaid
stateDiagram-v2
    [*] --> PorHacer: ticket creado
    PorHacer: Tareas por hacer
    EnCurso: En curso
    EnRevision: En revisión
    Finalizada
    PorHacer --> EnCurso: despachador reclama
    EnCurso --> EnRevision: agentes terminan, revisión
    EnRevision --> Finalizada: conciliación según autonomía y publicación
    EnCurso --> PorHacer: fallo (+ etiqueta bloqueado)
    EnRevision --> PorHacer: fallo (+ etiqueta bloqueado)
    Finalizada --> [*]
```

| Transición (`jira issue move`) | Estado en el tablero |
|---|---|
| `Por hacer` | Tareas por hacer |
| `En curso` | En curso |
| `In Review` | En revisión |
| `Listo` | Finalizada |

Las etiquetas `bloqueado`, `manual` (necesita una persona) y `aplazado` (faltan datos o evidencia) excluyen el ticket de la selección. Antes de retirar `bloqueado`, comprueba el motivo y el estado del PR con la [guía de diagnóstico](diagnostico-oficina.md).

## 5. De código a producción

```mermaid
flowchart TD
    A[Tests locales y PR de código] --> R{Riesgo y autonomía}
    R -->|fusión automática permitida| D{Checks y revisión del SHA actual}
    R -->|revisión humana| P[Persona verifica puertas y fusiona] --> E
    D -->|falla| X[PR abierto para reconciliación o intervención]
    D -->|pasa| E[Fusión en main]
    E --> F[PR de versión con publicar.yml]
    F --> G[Checks y fusión] --> H[Publicación] --> I[Tag y release]
    I --> J[fixVersion en Jira y cierre]
```

El diagrama muestra la publicación con `publicar.yml`. Para los demás caminos y la conciliación del cierre, consulta [Publicación](publicacion.md).

- `main` no admite push directo: exige el check `tests` (job de `ci.yml`, no renombrar).
- Si no hay ruleset, el despachador espera él mismo a los checks.
- Si algo falla **después** de fusionar, el código ya está en `main`: el ticket queda «En curso» con `bloqueado` y se cierra a mano tras relanzar la publicación.

## 6. Modos de uso

| | Autónomo | Interactivo |
|---|---|---|
| Quién arranca | launchd, cada 10 min | Una persona en una sesión de Claude Code |
| Aprobación del plan | No | Sí |
| Entrega | El despachador sube la rama. La política de autonomía y riesgo determina quién fusiona el PR | Tras tu visto bueno final, el orquestador hace commit, sube la rama y mueve el ticket a «Listo» con el enlace al commit o al PR |
| Guía | Prompt neutral desde el runtime de factoría | `CLAUDE.md`/`AGENTS.md` del producto |

En interactivo, antes de trabajar a mano un ticket pendiente, ponle la etiqueta `bloqueado` para que el despachador no lo coja.

## Guía de la factoría y nivel de autonomía

`CLAUDE.md`/`AGENTS.md` dan el contexto habitual; estas reglas existen solo porque los agentes trabajan solos:

| Fichero | Contenido |
|---|---|
| `MISSION.md` (raíz de cada repo) o `docs/misiones/CLAVE.md` (motor, si el repo no tiene) | Qué se construye, para quién y qué queda fuera de alcance |
| [`FACTORY_RULES.md`](../FACTORY_RULES.md) (motor, común) | Ficheros intocables, qué nunca se fusiona solo, máximo de vueltas y qué hacer ante dudas |

El despachador añade ambas al prompt, también en las vueltas de corrección. El planificador y el revisor las leen; un ticket que contradiga la misión se rechaza y queda comentado y con `bloqueado`.

La [política de autonomía y riesgo](../FACTORY_RULES.md#puerta-de-revisión-por-riesgo) decide quién fusiona. Con el permiso ARQ-321 también pueden fusionarse automáticamente ciertos cambios de riesgo medio o alto si pasan todas las puertas. Las rutas reservadas exigen una persona. El PR de revisión humana queda en «En revisión». Si se agotan las correcciones, el ticket se bloquea y el PR sigue abierto.

## 7. Prerrequisitos y puesta en marcha

| Necesitas | Detalle |
|---|---|
| `jira` (jira-cli) | Con `ARQ` como proyecto por defecto |
| Token de Jira | En el llavero (servicio `jira-cli`); nunca en archivos |
| `gh` >= 2.40 | Autenticado |
| CLI del motor | Según el [contrato](../scripts/motores.py) |
| Secretos de Cloudflare | `CLOUDFLARE_API_TOKEN` y `CLOUDFLARE_ACCOUNT_ID` en el environment `produccion` |
| Ruleset de `main` | Exige el check `tests` |

Guías: [publicación](publicacion.md#puesta-en-marcha-de-la-publicación-antes-de-fusionar), [puerta de `main`](seguridad.md#puesta-en-marcha-de-la-puerta-orden) y [desarrollo autónomo](despachador.md#desarrollo-autónomo-desde-jira).

## 8. Otros motores de IA

En Auto, cada selección usa el [orden configurado](generado/inventario.md#preferencia-en-auto) y respeta disponibilidad y afinidad. En modo fijo se aplica el contrato de ese motor. La [referencia de motores](arquitectura/motores-y-recuperacion.md) explica la vía local de OpenCode, los checkpoints y los límites de recuperación.

Si la rama activa difiere de la rama del checkpoint, el intento queda apartado por identidad pendiente antes de invocar el motor. El despachador conserva el worktree y el puntero, y vuelve a evaluar el conflicto cuando cambia la evidencia. [Diagnóstico de ramas discordantes](despachador.md#ramas-discordantes-arq-422)

Los agentes de opencode se generan desde `.claude/agents` con `scripts/sincronizar-agentes.py`. En los agentes sin `Write`, `Edit` ni `Bash` se deniega además todo lo no declarado (`"*": false`). El agente `controlador` (estimador, auditor y revisor de cálculos, solo lectura) se llama a mano: no forma parte del flujo del despachador.

## 9. Cómo usarlo: ejemplo paso a paso

Este ejemplo sigue un proyecto con fusión automática permitida y publicación mediante `publicar.yml`.

```bash
jira issue create --no-input -tTask -s "Añadir conversión Kelvin" -b "Soportar K en el conversor"
./scripts/despachador-control.sh encender      # una vez
./scripts/despachador-control.sh log           # seguir lo que pasa
python3 scripts/despachador.py --simular       # qué cogería ahora
```

1. Creas el ticket (queda en «Tareas por hacer»).
2. Cuando el ticket es elegible y hay capacidad, el despachador lo reclama («En curso») y lanza el motor.
3. Tests verificados → PR → checks y decisión de fusión.
4. `publicar.yml` despliega y crea la release `vX.Y.Z`.
5. El ticket pasa a «Finalizada» con esa fixVersion.

## 10. Qué esperar al crear un ticket

| Cuándo | Qué verás |
|---|---|
| Antes del reclamo | Espera selección y capacidad |
| Al empezar | Reclamo registrado en el historial de Jira y estado «En curso» |
| Antes | Comentario con la talla propuesta (XS…XL; los XL no se despachan: pártelos) |
| Al acabar | Comentario con resumen, coste, veredicto del revisor y tests |
| Final | «Finalizada» con la versión publicada |

**Si ves `bloqueado`**, comprueba el motivo en Jira y el PR existente con la [guía de diagnóstico](diagnostico-oficina.md).

## Definición de «listo» y spec (ARQ-93)

Un ticket con talla solo se construye si su descripción tiene criterios de aceptación (un apartado «Criterios de aceptación» con contenido, «HECHO CUANDO» o líneas Dado / Cuando / Entonces) o si lleva la etiqueta `spec-ok`.

1. Sin criterios, el despachador hace un refinado (presupuesto XS, instrucciones de `scripts/refinar-spec.md`), comenta la spec con la marca `📝 Spec propuesta` y pone `spec-propuesta`. El ticket no se mueve.
2. Para aprobarla, añade `spec-ok`. Puedes corregirla antes editando ese comentario (manda el más reciente que empiece por la marca).
3. Para pedir otro refinado, quita `spec-propuesta`.

Con opencode no se refina. Un refinado fallido deja el ticket `bloqueado`. Con `spec_xs_sin_aprobacion` los XS se aprueban solos (ver [config-proyecto.md](config-proyecto.md)). Plantilla: [plantilla-spec.md](plantilla-spec.md).

La [Oficina](oficina-mac.md#especificaciones-y-decisiones-arq-342) también la aprueba.

## Pedir una decisión (ARQ-342)

Etiqueta `decision` y esta sección en la descripción:

```text
DECISIÓN
¿Qué base de datos usamos?
- SQLite (recomendada)
- Postgres
```

Una sola sección, con 2 a 4 opciones distintas y exactamente una `(recomendada)`; si está mal, solo hay enlace a Jira.

Elegir comenta `Decisión: <opción>` (con la nota) y cambia `decision` por `decidido`, sin quitar `manual` ni cerrar.
