# Guía de usuario y contribución

Para quien llega nuevo al proyecto. Resume cómo se trabaja; el detalle está en el [mapa de documentación](docs/README.md) y en [CLAUDE.md](CLAUDE.md) (reglas que siguen los agentes).

## Qué es este proyecto

Un laboratorio para aprender desarrollo de software agéntico con Claude Code, Codex y OpenCode. Como producto de prueba incluye un conversor de temperaturas en `examples/conversor-temperaturas/`: biblioteca Python (`src/`) y PWA estática (`web/`).

Todo trabajo sale de un ticket del proyecto Jira `ARQ`. Si no tienes acceso a ese Jira, puedes usar la biblioteca, la web y los tests, y proponer cambios con un PR. Las partes que usan Jira o el despachador necesitan sus propias credenciales y configuración (ver [docs/config-proyecto.md](docs/config-proyecto.md)).

## Primeros pasos

Necesitas Python 3.11 o superior (lo exige el despachador), Node 22 o superior y el CLI del [motor](docs/arquitectura/motores-y-recuperacion.md) que vayas a usar.

```bash
python3 -m pip install -r requirements-dev.txt    # pytest
python3 -m pytest -q                              # tests del motor

cd examples/conversor-temperaturas                # el ejemplo es un proyecto aparte
python3 -m pytest -q && npm test                  # sus tests de Python y JavaScript
python3 -m http.server 8000 --directory web       # la web en http://localhost:8000/
```

| Ruta | Contenido |
|---|---|
| `scripts/`, `tests/` | Motor (despachador), utilidades y sus tests |
| `examples/conversor-temperaturas/` | Ejemplo: conversor (Python, PWA y sus tests) |
| `config/` | Configuración del despachador y del proyecto |
| `.claude/` | Subagentes y skills |
| `docs/`, `notas/` | [Documentación](docs/README.md) y notas de trabajo |

## Los agentes

La sesión principal de Claude Code (el orquestador) coordina:

| Agente | Qué hace |
|---|---|
| `planificador` | Convierte el ticket en un plan, que el orquestador pasa a los demás |
| `programador` | Implementa, con tests primero |
| `revisor` | Revisa sin haber visto la implementación y da un veredicto |

Solo el orquestador usa Jira; los subagentes no lo tocan.

## Flujo interactivo

Para trabajar un ticket a mano. Si vas a hacerlo sobre un ticket pendiente, **ponle antes la etiqueta `bloqueado`** para que el despachador no lo coja, y no toques los que ya esté procesando.

1. Abre `claude` en el repo y pide el ticket (`ARQ-N`). Si pides algo sin ticket, se crea uno antes.
2. El orquestador lee el ticket y lo pasa a «En curso».
3. El `planificador` escribe el plan. Se comenta en el ticket y **espera tu aprobación**.
4. Se crea la rama `ARQ-N-descripcion-corta`.
5. El `programador` implementa.
6. El ticket pasa a «En revisión» y el `revisor` lo revisa. Si pide cambios, vuelve al programador (máximo 2 vueltas).
7. El veredicto y los tests se comentan en el ticket.
8. Tras el resumen y tu aprobación, el orquestador hace commit (`ARQ-N: ...`), sube la rama y mueve el ticket a «Finalizada» con el enlace al commit o PR y, si ya se publicó, la URL. El cierre interactivo sigue [CLAUDE.md](CLAUDE.md#flujo-de-trabajo-interactivo-orquestación).

## Flujo autónomo (despachador)

En macOS, launchd ejecuta el runtime verificado de la factoría. Una pasada puede encadenar varios tickets en serie según los [límites del inventario](docs/generado/inventario.md#límites-de-encadenado). GitHub Actions tiene su propio entorno y alcance.

**Entrada y motor.** La cola de Jira se filtra por proyecto, estado, etiquetas de exclusión, talla y spec, dependencias y enfoque. Se aplican prioridad, afinidad, contrato de motor, preflight y frenos. Auto usa la [preferencia configurada](docs/generado/inventario.md#preferencia-en-auto) para trabajos nuevos. El modo fijo sigue las [reglas de su motor](docs/arquitectura/motores-y-recuperacion.md#cómo-se-elige). Tras un límite, Auto pausa el motor afectado y conserva la afinidad del ticket salvo las excepciones documentadas.

**Entrega.** El motor trabaja en un worktree con los prompts del runtime. El despachador comprueba tests y aplica las puertas de validación y riesgo. Las rutas reservadas quedan para una persona. El permiso explícito `fusion_automatica` permite otros cambios de riesgo medio o alto bajo todas sus condiciones. Consulta las [puertas y excepciones](docs/despachador.md#fusión-automática-con-rutas-reservadas-arq-321).

**Publicación y cierre.** En el flujo autónomo con publicación, el modo `actions` y los repos con `publicar.yml` difieren la versión a otro PR tras fusionar el código (ARQ-322), salvo en modo `deploy-ci`. En `deploy-ci`, y en los demás casos sin versión diferida, el despachador sube `VERSION` en la rama del ticket antes de abrir el PR. La ruta autónoma con publicación registra la versión en Jira tras la entrega. Con revisión o publicación humana aplica el [cierre por autonomía](docs/publicacion.md).

**Recuperación.** Comprueba Jira, el PR y el SHA de los checks. El reconciliador reutiliza el PR propio que cumpla las condiciones de ARQ-337. Si se agotan sus intentos, interviene sobre el PR existente tras revisar el motivo del bloqueo. Si la publicación falla después de fusionar, consulta el run antes de relanzarla. Sigue la [guía de diagnóstico](docs/diagnostico-oficina.md).

## Gestión de costes y cuota

El coste API equivalente (`$eq`) estima el valor del uso a tarifas de API. La cuota real de suscripción tiene sus propias ventanas, porcentajes y reservas. Consulta los [topes y flujos por talla](docs/generado/inventario.md#tallas) y las [reglas de presupuesto y cuota](docs/ritmo-y-presupuesto.md). `./scripts/despachador-control.sh consumo` muestra el gasto por talla.

## Cómo contribuir

- Parte de un ticket y trabaja en una rama propia. Los commits empiezan por `ARQ-N: `. Sin acceso a Jira, explica el cambio en el PR.
- Todo entra en `main` por PR con el check `tests` en verde; no hay push directo.
- Acompaña los cambios de código con tests y ejecuta `pytest` (y `npm test` en los ejemplos) antes de abrir el PR.
- Si cambias algo en `web/`, sube la versión de `web/sw.js` y ejecuta `npm run sellar-sw` (desde `examples/conversor-temperaturas/`).
- El archivo `VERSION` lo actualiza el despachador en sus tickets.
- El repo es público: nada de correos, credenciales, datos personales ni rutas de tu equipo.
- Las ideas nuevas (herramientas, skills, modelos) se prueban primero con una PoC: [docs/laboratorio-innovacion.md](docs/laboratorio-innovacion.md).
- Las skills de terceros tienen reglas propias: ver [docs/skills.md](docs/skills.md).
- Actualiza la documentación en el mismo PR: `python3 scripts/documentacion.py impacto` te dice cuál ([cómo](docs/documentacion-viva.md)).

Más diagramas del flujo en [docs/flujo-de-trabajo.md](docs/flujo-de-trabajo.md).
