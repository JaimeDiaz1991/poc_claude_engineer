# Guía de usuario y contribución

Para quien llega nuevo al proyecto. Resume cómo se trabaja; el detalle está en el [mapa de documentación](docs/README.md) y en [CLAUDE.md](CLAUDE.md) (reglas que siguen los agentes).

## Qué es este proyecto

Un laboratorio para aprender desarrollo de software agéntico con Claude Code. Como producto de prueba incluye un conversor de temperaturas en `examples/conversor-temperaturas/`: biblioteca Python (`src/`) y PWA estática (`web/`).

Todo trabajo sale de un ticket del proyecto Jira `ARQ`. Si no tienes acceso a ese Jira, puedes usar la biblioteca, la web y los tests, y proponer cambios con un PR. Las partes que usan Jira o el despachador necesitan sus propias credenciales y configuración (ver [docs/config-proyecto.md](docs/config-proyecto.md)).

## Primeros pasos

Necesitas Python 3.11 o superior (lo exige el despachador), Node 22 o superior y, para trabajar con agentes, Claude Code.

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
8. Si el revisor aprueba, el orquestador te resume el trabajo, hace commit (`ARQ-N: ...`), sube la rama, abre el PR y cierra el ticket.

## Flujo autónomo (despachador)

`scripts/despachador.py` convierte los tickets pendientes en PRs sin intervención. En local se lanza cada 10 minutos con launchd (macOS); también puede ejecutarse en GitHub Actions.

**Qué coge:** el siguiente ticket en «Tareas por hacer» con etiqueta de talla, sin la etiqueta `bloqueado`, sin enlaces «is blocked by» a tickets sin terminar y que quepa en el presupuesto. Manda la prioridad.

**Qué hace:**

1. Reclama el ticket y crea un worktree con su rama.
2. Lanza los agentes con `scripts/prompt-agente.md`, sin esperar aprobaciones.
3. Verifica los tests y sube `VERSION` (error: parche; el resto: menor).
4. Un validador independiente comprueba los criterios de aceptación.
5. Abre el PR y clasifica su riesgo. Si es bajo puede fusionarse solo cuando pasan los checks requeridos (entre ellos `tests`); si es alto, espera a una persona. Nunca fusiona a ciegas.
6. Publica (en este repo, con `.github/workflows/publicar.yml`: tests, despliegue y release `vX.Y.Z`).
7. Anota la versión en Jira y cierra el ticket.

**Si algo falla:**

| Situación | Qué pasa | Qué haces tú |
|---|---|---|
| Fallo antes de fusionar | El ticket vuelve a «Tareas por hacer» con `bloqueado` y el motivo comentado | Resuelve la causa y quita `bloqueado` |
| El revisor del PR sigue pidiendo cambios | Ticket bloqueado; el PR y la rama siguen abiertos | Resuélvelo o cierra el PR y borra la rama antes de reintentar |
| Fallo al publicar, ya fusionado | El ticket queda «En curso» con `bloqueado` | Relanza la publicación y cierra el ticket a mano |
| Límite de uso de Claude | El ticket vuelve a la cola sin bloquear | Nada: se pausa hasta el reinicio |

**Manejo básico:**

```bash
./scripts/despachador-control.sh encender     # activar
./scripts/despachador-control.sh apagar       # desactivar
./scripts/despachador-control.sh pausar 3     # pausa de 3 horas (reanudar para quitarla)
./scripts/despachador-control.sh log
python3 scripts/despachador.py --simular      # qué ticket cogería, sin hacer nada
python3 scripts/despachador.py --estado       # consumo y freno actual
```

## Gestión de costes: tallas

El coste se mide en `$eq`: el `total_cost_usd` que devuelve `claude -p`. Con suscripción no se paga aparte, pero indica cuánta cuota se consume.

Cada ticket necesita una etiqueta de talla. La talla fija el coste estimado, el tope de gasto y cuántos agentes intervienen:

| Etiqueta | Coste estimado | Tope | Flujo |
|---|---|---|---|
| `talla-xs` | 0,25 $eq | 0,60 $eq | Un solo agente, sin subagentes |
| `talla-s` | 0,55 $eq | 1,10 $eq | Sin planificador, una revisión |
| `talla-m` | 0,90 $eq | 1,80 $eq | Flujo completo, una vuelta de cambios |
| `talla-l` | 1,60 $eq | 3,00 $eq | Flujo completo, máximo 2 vueltas |
| `talla-xl` | — | — | No se despacha: hay que dividirlo |

- **Asignar talla:** si un ticket no tiene, se puede proponer una (`talla-propuesta-x`). Para confirmarla, cámbiala por `talla-x`.
- **Tope:** si una ejecución lo alcanza, se corta.
- **Calibración:** con al menos 3 muestras, la estimación pasa a ser la media de los últimos 10 tickets de esa talla, sin superar el tope.
- **Presupuesto:** además del tope por ticket hay límites por día, por 5 horas y por semana, y una reserva de cuota para tu uso. Se ajustan en `config/despachador.json`.
- **Skills:** cada talla carga solo las skills que necesita (XS ninguna).
- **Seguimiento:** `./scripts/despachador-control.sh consumo` muestra el gasto por talla y `python3 scripts/informe_consumo.py` el informe semanal. (`./scripts/resumen-semanal.sh` además genera el informe de sprint y lo comenta en Jira.)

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
