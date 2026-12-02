# poc_claude_engineer

A quick guide to trying out autonomous, agent-based software development with Claude.

Prueba de concepto de desarrollo de software agéntico con Claude Code.

Un orquestador (la sesión principal de Claude Code, guiada por `CLAUDE.md`) coordina tres subagentes:

| Agente | Rol | Puede editar |
|---|---|---|
| `planificador` | Convierte la petición en un plan (`notas/plan.md`) | Solo notas |
| `programador` | Implementa en Python con tests primero | Sí |
| `revisor` | Revisa con contexto limpio y da veredicto | No |

Flujo: plan → aprobación humana → implementación → revisión → (corrección, máx. 2 vueltas).

## Uso

```bash
cd poc_claude_engineer
claude
```

Y pide una tarea, p. ej.: *"Crea un conversor de temperaturas Celsius/Fahrenheit/Kelvin con validación de entradas"*.

## Conversor de temperaturas

- Escalas: Celsius (`C`), Fahrenheit (`F`), Kelvin (`K`) y Rankine (`R`, alias `rankine`).
- Biblioteca Python: `src/temperatura.py` (tests en `tests/`).
- PWA estática (JS sin build) en `web/`, con la misma lógica en `web/temperatura.js` (tests en `tests-js/`, incluida la paridad bit a bit con Python).

### Tests

```bash
python3 -m pytest -q                              # o: python3 -m unittest discover -s tests -t . -v
npm test                                          # = node --test 'tests-js/*.test.js' (Node >= 22)
```

### Probar la PWA en local

```bash
python3 -m http.server 8000 --directory web       # abre http://localhost:8000/
```

Los módulos ES y el service worker no funcionan con `file://`. `localhost` es contexto seguro, así que el service worker se registra; desde el móvil por `http://IP-del-mac:8000` carga, pero sin service worker (no es HTTPS). En DevTools > Application: "Update on reload" durante el desarrollo.

### Regla de VERSION del service worker

Cualquier cambio en `web/` exige subir `VERSION` en `web/sw.js` y ejecutar `npm run sellar-sw`; si no, `tests-js/pwa.test.js` falla (y los usuarios seguirían con la versión cacheada). Si añades o quitas archivos de `web/`, actualiza también la lista `PRECACHE` de `web/sw.js`.

Iconos: `npm run iconos` (regenera `web/iconos/` con `scripts/generar_iconos.py`, solo stdlib).

### Instalar en el móvil

- Android (Chrome): botón "Instalar app" en la página, o menú > "Instalar aplicación".
- iPhone (Safari): Compartir > "Añadir a pantalla de inicio".

### Publicación

La web oficial está en Cloudflare Workers: https://poc-conversor.agentes-lab.workers.dev. La publica `scripts/publicar.sh` (tests + `wrangler deploy`), que ejecuta el despachador automáticamente al cerrar cada ticket.

Existe además una copia pública en GitHub Pages (https://jaimediaz1991.github.io/conversor-temperaturas/, repo https://github.com/JaimeDiaz1991/conversor-temperaturas). **El despachador no la actualiza**: puede quedarse atrás.

En este repo, `.github/workflows/ci.yml` solo ejecuta los tests en cada PR y push a `main`.

## Desarrollo autónomo desde Jira

Los tickets del proyecto Jira `CONV` en «Tareas por hacer» se desarrollan solos: `scripts/despachador.py` coge uno, lanza el equipo de agentes, verifica los tests, sube `VERSION`, fusiona el PR, etiqueta la release, despliega y cierra el ticket con su versión en Jira. Si falla, lo devuelve con la etiqueta `bloqueado`.

```bash
./scripts/despachador-control.sh encender   # cada 10 min mientras el Mac esté encendido
./scripts/despachador-control.sh apagar
./scripts/despachador-control.sh log
python3 scripts/despachador.py --simular    # qué ticket cogería, sin hacer nada
```
