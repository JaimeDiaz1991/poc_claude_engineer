# `config/proyecto.json`

Datos propios del proyecto que usan el despachador, la oficina, el informe de sprint y los workflows.
Plantilla: `config/proyecto.ejemplo.json`. Se valida al arrancar; las claves desconocidas son un error.

| Campo | Obligatorio | Descripción |
|---|---|---|
| `jira.sitio` | sí | URL `https://…` del sitio de Jira |
| `jira.board` | sí | Nombre del tablero del proyecto principal |
| `proyectos` | sí | Lista no vacía. El primero es el principal (jira-cli y `publicar.yml`) |
| `proyectos[].clave` | sí | Clave del proyecto en Jira |
| `proyectos[].repo` | sí | Ruta del repo: relativa a la raíz de este, absoluta o con `~`. `DESPACHADOR_REPO_<CLAVE>` la sustituye |
| `proyectos[].web` | no | URL `https://…` publicada |
| `proyectos[].tests` | no | Comandos que verifica el despachador, en orden y sin shell. Por defecto `python3 -m pytest -q` y `npm test`. Los `npm` se omiten sin `package.json` (con lock, antes va `npm ci`) |
| `proyectos[].publicacion` | no | `auto` (por defecto: detecta), `actions` (`publicar.yml`), `deploy-ci` (job `deploy` de `ci.yml`) o `script` (desde el Mac) |
| `proyectos[].en_actions` | no | `true` si lo atiende el despachador en GitHub Actions (`DESPACHADOR_EN_ACTIONS=1`) |
