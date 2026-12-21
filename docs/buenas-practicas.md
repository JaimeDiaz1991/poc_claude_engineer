# Buenas prácticas agénticas

Qué reglas seguimos (o queremos seguir) al trabajar con agentes, y de dónde salen. Lectura: menos de 15 minutos. Resúmenes propios hechos a partir de ARQ-177, sin contrastar todavía con los artículos; ante la duda, manda la fuente. «Pendiente» significa que aún no está aplicado en `main`.

## Arquitectura del agente

### Un bucle con skills antes que roles fijos

**Regla:** empieza con un solo agente y añade subagentes solo para verificar, paralelizar o separar permisos.

- **Por qué:** cada rol fijo añade traspasos que pierden contexto y gastan tokens.
- **Fuente:** [Building agents: When to fold subagents into your main agent loop](https://claude.com/resources/articles/building-agents-when-to-fold-subagents-into-your-main-agent-loop)
- **En ARQ:** hoy hay planificador, programador y revisor, aunque las tallas pequeñas ya prescinden del planificador. Simplificar el resto: ARQ-176, pendiente.

### Varios agentes solo si compensan

**Regla:** justifica cada agente extra con una ganancia que supere el coste del traspaso.

- **Por qué:** coordinar consume tokens y lo que no se escribe en el encargo se pierde.
- **Fuente:** [When to use multi-agent systems (and when not to)](https://claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them)
- **En ARQ:** el flujo y el tope de gasto dependen de la talla. Revisión de roles: ARQ-176, pendiente.

### Encargos completos y paralelismo solo en lo independiente

**Regla:** da a cada subagente objetivo, límites, formato de salida y herramientas; paraleliza solo tareas que no dependan entre sí.

- **Por qué:** un encargo vago produce trabajo duplicado o fuera de sitio.
- **Fuente:** [How we built our multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)
- **En ARQ:** el orquestador pasa el ticket y la guía de la factoría completos. Paralelismo dentro de un ticket: pendiente.

### Revisar el arnés con cada modelo y cuidar la caché

**Regla:** cada pieza del arnés supone una carencia del modelo: comprueba si sigue siendo cierta; pon lo estable al principio del contexto.

- **Por qué:** las suposiciones caducan y un prefijo estable abarata las llamadas.
- **Fuente:** [Agent Harness Design: 3 patterns for harnessing Claude's intelligence](https://claude.com/resources/articles/harnessing-claudes-intelligence)
- **En ARQ:** se probará como PoC del [laboratorio de innovación](laboratorio-innovacion.md) (ARQ-36, pendiente).

## Arnés y trabajo largo

### Trabajo largo por funcionalidades y con traspaso escrito

**Regla:** una sesión inicial divide el trabajo; cada sesión avanza una parte y deja artefactos para la siguiente.

- **Por qué:** una sesión nueva no recuerda nada de la anterior.
- **Fuente:** [Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)
- **En ARQ:** el plan se conserva en el registro aislado de ejecución y en Jira. División en sesiones: ARQ-100, pendiente.

### Quien genera no evalúa

**Regla:** separa generador y evaluador, y ajusta al evaluador para que sea escéptico.

- **Por qué:** un agente tiende a dar por bueno su propio trabajo.
- **Fuente:** [Harness design for long-running application development](https://www.anthropic.com/engineering/harness-design-long-running-apps)
- **En ARQ:** el `revisor` no ve el razonamiento del programador. Endurecer la evaluación: ARQ-94, pendiente.

### El contexto es un presupuesto

**Regla:** mete solo lo necesario; compacta y apunta notas en vez de acumular.

- **Por qué:** cuanto más crece el contexto, menos atención recibe cada dato.
- **Fuente:** [Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- **En ARQ:** modelo, esfuerzo y control de contexto por talla y rol (ARQ-27) y skills por talla (ARQ-28).

### Skills de carga progresiva

**Regla:** describe la skill en una línea y carga el detalle solo cuando haga falta.

- **Por qué:** se amplían las capacidades sin pagar su contexto en cada ticket.
- **Fuente:** [Equipping agents for the real world with Agent Skills](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)
- **En ARQ:** `.claude/skills/` con [política y presupuesto](skills.md) (ARQ-12); refinado (ARQ-93) y retrospectiva (ARQ-98).

### Herramientas pocas, finas y con salida filtrada

**Regla:** ofrece pocas herramientas bien descritas y filtra los resultados antes de que lleguen al contexto.

- **Por qué:** herramientas solapadas confunden y las salidas enormes agotan el presupuesto.
- **Fuente:** [Writing effective tools for agents — with agents](https://www.anthropic.com/engineering/writing-tools-for-agents); [Code execution with MCP](https://www.anthropic.com/engineering/code-execution-with-mcp)
- **En ARQ:** el despachador lanza al agente sin servidores MCP. Filtrado sistemático de salidas: pendiente.

### Explorar, planificar, programar, commit

**Regla:** lee antes de planificar, planifica antes de programar, fija las convenciones en `CLAUDE.md` y aísla cada tarea en un worktree.

- **Por qué:** reduce el trabajo en la dirección equivocada y las colisiones entre sesiones.
- **Fuente:** [Claude Code: Best practices for agentic coding](https://www.anthropic.com/engineering/claude-code-best-practices)
- **En ARQ:** es el [flujo de trabajo](flujo-de-trabajo.md) actual, con un worktree por ticket; en uso; sin ticket propio (pendiente).

## Evals, seguridad y proceso

### Evals repetidas que miran el resultado

**Regla:** define tareas y evaluadores, repite cada tarea varias veces, puntúa el resultado sin imponer el camino y conserva como regresión lo ya conseguido.

- **Por qué:** los agentes no son deterministas y puede haber más de una solución válida.
- **Fuente:** [Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)
- **En ARQ:** ARQ-99, pendiente.

### Separar la señal del ruido

**Regla:** controla el entorno (recursos, red, tiempos) y no saques conclusiones de diferencias pequeñas.

- **Por qué:** la infraestructura puede mover la puntuación tanto como el cambio que se mide.
- **Fuente:** [Quantifying infrastructure noise in agentic coding evals](https://www.anthropic.com/engineering/infrastructure-noise)
- **En ARQ:** ARQ-99, pendiente.

### Autonomía con límites

**Regla:** aísla al agente, dale los mínimos permisos y define qué no puede hacer solo.

- **Por qué:** permite trabajar sin aprobaciones constantes y acota el daño de un error o una inyección.
- **Fuente:** [Beyond permission prompts](https://www.anthropic.com/engineering/claude-code-sandboxing); [The enterprise guide to securing coding agents](https://claude.com/resources/articles/enterprise-guide-to-securing-coding-agents)
- **En ARQ:** hay [puerta de CI, revisión](seguridad.md) y lista blanca de [permisos](skills.md). Sandbox y límites por riesgo: ARQ-46 y ARQ-96, pendientes.

### De la idea al agente, con entrada y salida claras

**Regla:** recoge el caso de uso, diseña, evalúa y exige una aprobación final.

- **Por qué:** evita construir lo que nadie pidió o no se puede comprobar.
- **Fuente:** [How Anthropic's engineers turn ideas into AI agents](https://claude.com/resources/articles/how-anthropics-engineers-turn-ideas-into-ai-agents)
- **En ARQ:** definición de «listo» y refinado (ARQ-93). Las evals previas a la aprobación dependen de ARQ-99, pendiente.

## Factoría y contrapeso (fuera de Anthropic)

### Crecer de bucle a arnés y a factoría

**Regla:** automatiza por escalones y decide qué partes quedan a la vista (factoría clara) y cuáles sin supervisión (oscura).

- **Por qué:** cada escalón exige más verificación que el anterior.
- **Fuente:** [Addy Osmani, Software Factories, Light and Dark](https://addyosmani.com/blog/software-factories/)
- **En ARQ:** ARQ-91, pendiente.

### El arnés no garantiza mantenibilidad

**Regla:** acuerda el diseño al principio y sigue leyendo el código donde importe.

- **Por qué:** unos tests en verde no impiden que el código se degrade.
- **Fuente:** [Dex Horthy, Why Software Factories Fail](https://github.com/humanlayer/advanced-context-engineering-for-coding-agents/blob/main/wsff.md)
- **En ARQ:** `MISSION.md`, `FACTORY_RULES.md` y niveles de autonomía (ARQ-92). Límites por riesgo: ARQ-96, pendiente.

### Repasar los bloques de la factoría

**Regla:** usa los ocho bloques del artículo como lista de comprobación y anota los huecos.

- **Por qué:** una pieza que falta suele notarse solo cuando ya ha fallado algo.
- **Fuente:** [AI Software Factory Building Blocks for 2027](https://hackernoon.com/ai-software-factory-building-blocks-for-2027)
- **En ARQ:** repaso pendiente.

### Aplicación legible para el agente

**Regla:** permite que el agente arranque y observe la app en marcha.

- **Por qué:** sin ver el comportamiento real solo puede suponer que funciona.
- **Fuente:** [OpenAI, Harness engineering](https://openai.com/index/harness-engineering/)
- **En ARQ:** ARQ-95, pendiente.

## Antipatrones

| Antipatrón | En su lugar |
|---|---|
| Roles fijos por inercia | Un bucle con skills; subagentes solo con motivo |
| Autoevaluación | Un evaluador distinto y escéptico |
| Fusionar sin verificación independiente | Check `tests` y revisión antes de fusionar |
| Medir con una sola ejecución | Repetir y contar con el ruido |
| Arnés que no se revisa | Cuestionar cada pieza con cada modelo nuevo |

## Cómo se actualiza

El [radar del laboratorio](laboratorio-innovacion.md#3-el-agente-de-radar) revisa Anthropic Engineering y el blog de claude.com. Si aparece una guía nueva, propone añadirla aquí; una persona decide, y lo que cambie la forma de trabajar pasa antes por una PoC.

**Si una guía contradice lo documentado:**

Si una guía nueva contradice una práctica de este documento o un rol del despachador, el radar propone abrir un ticket de propuesta **sin talla confirmada** (como ARQ-39). Nunca cambia el arnés directamente: una persona decide y, si cambia la forma de trabajar, pasa antes por una PoC. Cada guía se resume con palabras propias e indica si confirma, matiza o contradice, y el ticket ARQ afectado. Detalle en [laboratorio-innovacion.md](laboratorio-innovacion.md#3-el-agente-de-radar).
