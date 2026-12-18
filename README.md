# Laboratorio de agentes

Motor de desarrollo de software agéntico con Claude Code: los tickets de Jira se convierten en pull requests
probados, revisados y publicados. Sirve también para aprender cómo se monta un flujo así.

## Flujo

```
ticket en Jira → plan → implementación con tests → revisión → PR → CI (`tests`) → fusión → publicación → ticket cerrado
```

Hay dos modos: **autónomo** (el despachador coge los tickets pendientes) e **interactivo** (la sesión de Claude Code
orquesta a `planificador`, `programador` y `revisor`, con tu visto bueno al plan).

## Inicio rápido

Necesitas Python >= 3.11, Git, `gh`, [jira-cli](https://github.com/ankitpokhrel/jira-cli) y Claude Code, ya autenticados.

1. Clona el repo y entra en él: `pip install -r requirements-dev.txt`.
2. Configura tu repo y tu proyecto de Jira:
   ```sh
   python3 scripts/init-proyecto.py --sitio https://tu-sitio.atlassian.net --clave ABC --repo ../mi-repo \
     --reemplazar --publicacion ninguna --test "python3 -m pytest -q"   # o cloudflare | script
   ```
3. Haz los pasos manuales que imprime (transiciones, plantillas en `main`, secretos, ruleset).
4. Crea un ticket con su talla (sin ella no se despacha): `jira issue create --no-input -tTask -p ABC -l talla-xs -s "<resumen>" -b "<descripción>"`
   y comprueba: `python3 scripts/doctor.py --clave ABC`.
5. Lánzalo: `python3 scripts/despachador.py` (cada 10 min en macOS con `scripts/despachador-control.sh`),
   o abre `claude` y pide que trabaje el ticket.

El despachador admite un tope diario de 12 tickets (con límites opcionales por proyecto), pesos de selección ARQ/BOLO 1:1 y reintentos crecientes solo para `git fetch` transitorio (30 s, 2 min, 8 min). Cambia el intervalo local con `./scripts/despachador-control.sh intervalo 15`; el valor inicial es 10 minutos.

`init-proyecto.py` añade el proyecto a `config/proyecto.json` (con `--reemplazar` descarta los ya configurados),
copia las plantillas sin sobrescribir nada e imprime los pasos. `doctor.py` es de solo lectura.
La prueba de humo recorre ese camino (init → doctor → ticket → PR → publicación) con un repo git real y
Jira, GitHub y el agente simulados: `python3 -m pytest -q tests/test_humo_producto.py`.
Para un proyecto que ya funciona, sigue [docs/adoptar-en-un-proyecto.md](docs/adoptar-en-un-proyecto.md).

## Referencia de `config/proyecto.json`

| Campo | Para qué |
|---|---|
| `jira.sitio`, `jira.board` | Sitio de Jira y tablero del proyecto principal (obligatorios) |
| `proyectos[].clave`, `.repo` | Clave en Jira y ruta del repo (obligatorios; el primero es el principal) |
| `proyectos[].tests` | Comandos que verifica el despachador |
| `proyectos[].publicacion` | `auto`, `ninguna`, `cloudflare`, `script`, `actions` o `deploy-ci` |
| `proyectos[].cloudflare` | Worker, directorio, carpeta y nombres de los secretos |
| `proyectos[].bloques` | Bloques opcionales del prompt del agente |
| `proyectos[].web`, `.en_actions` | URL publicada; si lo atiende el despachador en GitHub Actions |

Detalle completo y plantilla del prompt: [docs/config-proyecto.md](docs/config-proyecto.md).

## Documentación

| Documento | Contenido |
|---|---|
| [Guía de usuario y contribución](USER_GUIDE.md) | Primeros pasos, agentes, flujos y cómo contribuir |
| [Flujo de trabajo](docs/flujo-de-trabajo.md) | Diagramas del recorrido completo |
| [Buenas prácticas agénticas](docs/buenas-practicas.md) | Reglas, fuentes y estado en ARQ |
| [Despachador](docs/despachador.md) | Modo autónomo, oficina, runtime, nube y sprint |
| [Ritmo y presupuesto](docs/ritmo-y-presupuesto.md) | Tallas, horarios, costes, consumo y modelos |
| [Publicación](docs/publicacion.md) | Despliegue y releases |
| [Seguridad](docs/seguridad.md) y [privacidad en git](docs/privacidad-git.md) | Puerta de CI, revisión y datos personales |
| [Skills](docs/skills.md) | Política de skills de terceros |
| [Laboratorio de innovación](docs/laboratorio-innovacion.md) | PoC, [ficha](docs/innovacion/ficha-poc.md) y [registro de decisiones](docs/innovacion/registro-decisiones.md) |

## Ejemplo

[`examples/conversor-temperaturas/`](examples/conversor-temperaturas/README.md): biblioteca Python y PWA con sus tests.
