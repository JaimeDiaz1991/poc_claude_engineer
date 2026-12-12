# Adoptar el producto en un proyecto existente

Para un repo que ya tiene su código, sus tests y quizá su despliegue. Caso real: `bolometro` (clave `BOLO`).
Para un proyecto nuevo, ver el inicio rápido del [README](../README.md).

## Pasos

Todo se ejecuta desde la raíz del repo del motor (no desde un worktree: las rutas relativas de
`config/proyecto.json` se resuelven desde ella).

1. **Apaga el despachador** o pon `bloqueado` a los tickets del proyecto mientras lo configuras.
2. **Ensaya en un clon**: copia `scripts/` y `plantillas/` a un directorio temporal, clona ahí tu repo y ejecuta
   `init` desde esa copia. Así ves qué escribiría sin tocar nada.
3. **Ejecuta `init`** sin `--reemplazar` (descartaría los demás proyectos):
   ```sh
   python3 scripts/init-proyecto.py --sitio https://tu-sitio.atlassian.net --clave ABC --repo ../mi-repo
   ```
   Si el repo ya tiene CI, prompt o script de publicación, no escribe `tests`: el despachador usa
   `python3 -m pytest -q` más `npm test`. Si ya despliega (`publicar.yml`, job `deploy` en `ci.yml`,
   `publish.sh` o `publicar.sh`) no escribe `publicacion` (`auto`, lo detecta); si no, escribe `ninguna`.
   Usa `--test` y `--publicacion` solo si quieres otra cosa. Nunca sobrescribe ficheros. Si la clave ya está configurada, no cambia la entrada.
4. **Revisa el contrato de tu repo** (lo que `init` no toca porque ya existe):
   - `VERSION` en la raíz.
   - `scripts/prompt-agente.md`: se rellena con `str.format`, así que las llaves literales van dobladas y debe
     pedir el JSON en `{resultado}`. Ver [config-proyecto](config-proyecto.md). Puedes conservar el tuyo.
   - `.github/workflows/ci.yml` con un job llamado `tests`.
5. **Haz los pasos manuales** que imprime `init` y que te falten.
6. **Comprueba**: `python3 scripts/doctor.py --clave ABC`. Si el repo no está en la ruta configurada,
   usa `DESPACHADOR_REPO_ABC=/ruta/al/repo`.
7. Enciende el despachador y prueba con un ticket pequeño.

## Resultado en BOLO

`BOLO` ya estaba en `config/proyecto.json` (solo `clave`, `repo` y `web`) y su repo ya cumplía el contrato, así
que **no se cambió nada en `bolometro` ni en `config/proyecto.json`**. Se conservan su prompt (investigador y
reglas de datos) y su CI (jobs `a11y`, `lighthouse` y `deploy`): sustituirlos por las plantillas cambiaría su
comportamiento. `init` se ensayó sobre un clon y `doctor` sobre el repo real. `ARQ` (la antigua `CONV`) no cambia.

`doctor` detectó la publicación `deploy-ci`, `VERSION`, el prompt y las transiciones de Jira. **Quedó sin
verificar la ruleset de `main`**: `gh` no estaba autenticado en el entorno de la prueba. Repite `doctor` en una
terminal con `gh` autenticado.

## Problemas encontrados

| Problema | Solución |
|---|---|
| `init` escribía `publicacion: ninguna`: BOLO habría dejado de desplegar | Si el repo ya despliega no se escribe (`auto`); `--publicacion` admite todos los modos |
| `init` escribía solo `pytest`: se habría perdido `npm test` | En repos existentes no se escriben `tests` sin `--test`; en nuevos con `package.json` se añade `npm test` |
| `doctor` ignoraba `DESPACHADOR_REPO_<CLAVE>`, que el despachador sí respeta | Usa la misma precedencia |
| Sin acceso con `gh`, `doctor` decía que faltaba la ruleset | Ahora avisa de que no pudo consultarla |
