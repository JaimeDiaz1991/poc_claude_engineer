<!-- GENERADO por scripts/sincronizar-agentes.py desde CLAUDE.md: no lo edites a mano. -->

# Laboratorio de agentes

Proyecto para aprender desarrollo de software agéntico. Responde siempre en español.

## Jira: la fuente de las demandas

Todo el trabajo sale de un ticket de Jira. El sitio, el tablero y las claves de proyecto se configuran en
`config/proyecto.json` (ver `docs/config-proyecto.md`). En este archivo, `CLAVE` es la clave del proyecto
principal (`proyectos[0].clave`): úsala en los comandos y en los nombres de ramas y commits.
Se usa `jira` (jira-cli), ya configurado con `CLAVE` como proyecto por defecto.

- Si el usuario pide algo sin dar un ticket, crea antes uno y díselo:
  `jira issue create --no-input -tTask -s "<resumen>" -b "<descripción>"`
- Leer un ticket: `jira issue view CLAVE-N --plain --comments 5`
- Ver pendientes: `jira issue list --plain -s "To Do"` (el filtro `-s` usa los nombres en inglés: `To Do`, `In Progress`, `In Review`, `Done`)
- Comentar: `jira issue comment add CLAVE-N "<texto>" --no-input` (el plan se pasa como contenido del orquestador)
- Mover: `jira issue move CLAVE-N "<transición>"`. Las transiciones se llaman distinto que los estados:

  | Transición (para `move`) | Estado que se ve en el tablero |
  |---|---|
  | `Por hacer` | Tareas por hacer |
  | `En curso` | En curso |
  | `In Review` | En revisión |
  | `Listo` | Finalizada |

- Si `jira` falla por autenticación, carga el token del llavero en el mismo comando:
  `export JIRA_API_TOKEN="$(security find-generic-password -s jira-cli -w)" && jira ...`
  Nunca muestres el token ni lo escribas en archivos, comentarios o commits.
- Solo el orquestador usa `jira`; los subagentes no tocan Jira.

## Modo autónomo (despachador)

En el Mac, launchd ejecuta la última versión verificada del runtime de la factoría, que aporta los prompts neutrales
de `scripts/`. Cada proyecto conserva sus reglas y su código. `ruta_worktrees` de `scripts/despachador.py` usa por
defecto `~/.agentes-lab-worktrees/<repo>-<huella>/local/CLAVE-N`, persistente entre reinicios. En Actions la raíz
queda bajo `RUNNER_TEMP`. El despachador encadena tickets en serie dentro de los límites del inventario generado.

La entrada parte de los proyectos atendidos en `config/proyecto.json`. Exige estado «Tareas por hacer» y talla, y
filtra épicas, etiquetas `bloqueado`, `manual`, `aplazado` y `atasco`, dependencias pendientes y enfoque (Highest lo
atraviesa). Un ticket sin criterios puede entrar a refinado si el motor lo admite. La implementación requiere una
spec aprobada o criterios presentes según la política del proyecto y las excepciones documentadas. En modo Auto la preferencia del repo es Codex → Claude → OpenCode, sujeta al contrato
de motor, afinidad, veto, preflight, pausas, cuota y presupuesto. El modo fijo tiene reglas propias. Consulta
`docs/despachador.md` y `scripts/motores.py`.

El despachador reclama, ejecuta el motor, verifica los tests y abre el PR. La validación de aceptación y la puerta
de riesgo tienen excepciones en la vía automática de OpenCode. Autonomía, checks y política del proyecto determinan
quién fusiona. Las rutas reservadas requieren una persona, también con `fusion_automatica` (ver `FACTORY_RULES.md`).
En el flujo autónomo con publicación, la versión se asigna en otro PR tras fusionar el código cuando el modo
es `actions` o el repositorio tiene `publicar.yml` y el modo es distinto de `deploy-ci`. En `deploy-ci` se sube
`VERSION` en la rama del ticket antes de abrir el PR, incluso si existe `publicar.yml`. En los demás casos sin
versión diferida también se sube en la rama del ticket (Bug: parche, resto: menor). Consulta
`docs/publicacion.md` para despliegue, release y cierre. Si falla la publicación tras fusionar, queda «En curso»
con `bloqueado` hasta resolver la publicación.

- **Atascos**: `python3 scripts/despachador.py --atascos` muestra el diagnóstico del vigía sin escribir nada. Antes de enlazar tickets, `vigia.validar_enlace` detecta si se cerraría un ciclo; las dependencias escritas solo en el texto se proponen con `vigia.proponer_enlaces`, sin crear enlaces (ver `docs/despachador.md`).
- **Alternancia**: dentro de la misma prioridad el despachador alterna de proyecto (si el último despachado fue de un proyecto, prefiere el primer candidato de otro); la prioridad manda, y con un solo proyecto o sin registros el orden es el de siempre. Se aplica también en `solo_opencode`. Se registra en el log.
- **Publicación**: `publicar.yml` despliega con los secretos `CLOUDFLARE_API_TOKEN` y `CLOUDFLARE_ACCOUNT_ID` del environment `produccion` (limitado a `main`); ver `docs/publicacion.md`. No interpolar `${{ }}` dentro de `run:` (usar `env`).

- **Puerta de CI**: `main` tiene (o debe tener; ver `docs/seguridad.md`) una ruleset que exige el check `tests` (job de `.github/workflows/ci.yml`; no renombrarlo) y no admite push directo. El despachador solo usa auto-merge si la ruleset exige `tests`; si no, espera él mismo a los checks. Nunca fusiona a ciegas; si el CI falla, deja el PR sin auto-merge y bloquea el ticket con el enlace al check; una pasada posterior lo retoma. Excepción (ARQ-321): si el PR se fusiona por el permiso `fusion_automatica` (riesgo medio o alto, ver `FACTORY_RULES.md`), no usa auto-merge y ante cualquier fallo, también con `tests` en rojo, deja el PR abierto para una persona.
- **Revisión del PR**: los cambios pedidos sobre el SHA actual se corrigen en la misma rama y con el tope de gasto del ticket. El reconciliador comparte hasta dos intentos por PR entre causas. Al agotarlos, deja PR y rama abiertos y bloquea el ticket. Tras una intervención y retirada de `bloqueado`, puede retomar un PR propio sobre la rama esperada y dejarlo «En revisión» para fusión humana (ARQ-337). La rama huérfana, el PR ajeno o la imposibilidad de verificarlo pueden causar `ErrorRamaPrevia`. Un límite de uso conserva el PR para reconciliación según su estado, motor y puertas aplicables. La selección en Auto conserva la afinidad de trabajos empezados, con las excepciones documentadas en `docs/arquitectura/motores-y-recuperacion.md`.
- **Revisión fusionada a mano** (ARQ-261): en cada pasada, un ticket «En revisión» cuyo PR esté fusionado pasa a «Finalizada» con su fixVersion; si el PR se cerró sin fusionar, vuelve a «Por hacer» con `bloqueado`. Con autonomía 1 y sin `publicar.yml`, además crea la etiqueta y release `vX.Y.Z` (no despliega). Ver `docs/publicacion.md`.
- **Login de Jira por entorno**: `JIRA_LOGIN` o la línea `login:` de `~/.config/.jira/.config.yml`. No escribas correos ni datos personales en el repo (es público; un test lo vigila en el código y la documentación).

- Si te lanza el despachador, sigue el encargo y el contrato del motor servidos por el runtime: no esperes aprobaciones y no hagas push, merge, despliegue ni cambies `VERSION`.
- En una sesión interactiva, no toques tickets «En curso» que esté procesando el despachador. Para trabajar a mano un ticket pendiente, ponle antes la etiqueta `bloqueado` para que el despachador no lo coja.

## Flujo de trabajo interactivo (orquestación)

Cuando el usuario te pide trabajar un ticket a mano, tú (la sesión principal) eres el ORQUESTADOR. Para cada ticket `CLAVE-N`:

1. Lee el ticket. Muévelo a `En curso`.
2. Delega en el subagente `planificador` (pásale el resumen y la descripción del ticket) → captura el plan devuelto como contenido estructurado del orquestador; no lo guardes en `notas/`. Con el esquema fusionado opcional (`esquema_agentes: constructor`, ARQ-176; no activado por defecto) el subagente `constructor` hace los pasos 2 y 5 en un solo contexto (planifica con la skill `planificar` e implementa); el revisor sigue separado.
3. Comenta el plan en el ticket, muéstraselo al usuario y espera su visto bueno. Conserva exactamente ese contenido para las fases siguientes.
4. Actualiza las referencias con `git fetch origin` y crea `CLAVE-N-descripcion-corta` explícitamente desde la principal actualizada, por ejemplo `git switch -c CLAVE-N-descripcion-corta origin/main` (o `git worktree add -b CLAVE-N-descripcion-corta <ruta> origin/main`). Nunca partas de una rama local potencialmente desfasada.
5. Delega en el subagente `programador` pasando explícitamente el plan aprobado y los hallazgos de esta ejecución → implementa con tests.
6. Mueve el ticket a `In Review`. Delega en el subagente `revisor` pasando el mismo plan y los hallazgos → revisa sin haber visto la implementación.
7. Si el revisor dice CAMBIOS NECESARIOS, vuelve al paso 5 con sus hallazgos (máximo 2 vueltas).
8. Comenta en el ticket el plan, el veredicto del revisor y el resultado de los tests.
9. Resume al usuario qué hizo cada agente. Si aprueba, haz commit (mensajes que empiecen por `CLAVE-N: `), sube la rama y mueve el ticket a `Listo`, comentando el enlace al commit o PR y, si se publicó, la URL.
   Después de mover a `Listo`, ejecuta `python3 scripts/costes_sesion.py --ticket CLAVE-N --aplicar` para rellenar coste, cuota y tokens (estimados; repetirlo no duplica). El presupuesto solo se rellena si el ticket tiene etiqueta de talla: ponla antes.

## Guía de la factoría

`MISSION.md` (alcance) y `FACTORY_RULES.md` (límites con autonomía) los leen planificador y revisor. Si el planificador responde `RECHAZADO`, comenta el motivo en el ticket, ponle `bloqueado` y para (en autónomo: resultado `bloqueado`).

## Revisión de código

Todo revisor (el subagente `revisor` y el check `revision-claude`) lee `docs/checklist-revision.md` y aplica al diff los puntos que le toquen; un incumplimiento bloquea.

## Documentación viva

La documentación forma parte del trabajo: si un cambio la deja obsoleta, el ticket no está terminado. Detalle y excepciones: `docs/documentacion-viva.md` (léelo solo si vas a tocar documentación).

- Antes de entregar: `python3 scripts/documentacion.py impacto` y revisa los documentos que marque `REVISAR`. Si ninguno cambia, añade al commit `Docs: no aplica — <motivo>`.
- Si tocas agentes, skills, motores, tallas, fases, riesgo, workflows o `config/proyecto.json`: `python3 scripts/documentacion.py generar`. El check `tests` falla si lo generado queda atrás.
- No edites a mano `docs/assets/`, `docs/generado/` ni `docs/datos/`. No inventes cifras: salen de `docs/datos/consumo.json`.
- El `revisor` trata como hallazgo un comportamiento, contrato o configuración nuevos sin documentar.
- Esto es solo de este repo: nada de ello se copia a los proyectos consumidores.

## Skills en el flujo

Los agentes leen las skills de `.claude/skills/` sin pedir aprobación (planificador/constructor: `search-first` y ADRs en `docs/adr/`; programador: `python-testing` y bucle de verificación; revisor: `security-review`, `accessibility` y su checklist, sin haber visto la implementación). El agente declara las usadas en `skills` del resultado y el despachador las publica en el comentario final de Jira. `tdd-workflow`, `verification-loop`, `planner`, `code-reviewer`, `architecture-decision-records` y `context-budget` no se vendorizan: sus pautas útiles están resumidas en los agentes.

## Laboratorio de innovación

Las ideas nuevas (herramientas, skills, modelos, cambios en el despachador) se prueban con una PoC antes de incorporarlas. Guía completa: `docs/laboratorio-innovacion.md`.

- Ticket del proyecto `CLAVE` con la etiqueta `innovacion`; ficha de PoC desde la plantilla `docs/innovacion/ficha-poc.md` (hipótesis, fuente, métrica, línea base, tope de gasto, resultado, valoración, decisión).
- La valoración puntúa de 1 a 5 mejora, coste, esfuerzo, riesgo y aprendizaje.
- La decisión (`adoptar`, `ajustar` o `descartar`) se anota en `docs/innovacion/registro-decisiones.md`.
- **Sin PoC y valoración no se incorpora nada.**

## Reglas para agentes que no pueden dudar (opencode y modelos locales)
- Antes de decir que un fichero no existe, comprueba con `git ls-files <ruta>` o `ls -a`: `.github/` es una carpeta oculta y `glob` puede no listarla.
- La configuración de GitHub (rulesets, secretos, environments) no es un fichero: no la «arregles» creando archivos. Anótala como pendiente de comprobar por el orquestador o el usuario (`gh api`, solo lectura).
- Si no puedes verificar algo, dilo tal cual. No concluyas ni propongas crear ficheros a partir de lo que no has podido ver.
- Los ficheros `.github/workflows/ci.yml` y `publicar.yml` ya existen y son correctos: no los recrees ni los sobrescribas.

## Estructura
- `scripts/` motor (despachador)
- `tests/` tests del motor
- `examples/` productos de ejemplo, cada uno con sus tests
- `docs/` documentación (índice en `docs/README.md`)
- `notas/` notas de trabajo no compartidas entre fases
