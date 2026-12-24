# ADR-217: Worktrees temporales aislados por arranque

La decisión de usar una ruta por arranque en local fue sustituida en ARQ-244. Consulta la [política vigente](../despachador.md#worktrees-persistentes-arq-244).

## Contexto

El despachador guardaba worktrees junto al repositorio, donde podían sobrevivir indefinidamente a una interrupción. En macOS `/tmp` no garantiza por sí solo el borrado en cada reinicio y un override amplio podía hacer que la limpieza alcanzase datos ajenos.

## Decisión

En macOS/Linux, crear worktrees bajo `/tmp/agentes-lab-worktrees/<repo>-<huella>/<boot-id>`. La huella son 12 caracteres de SHA-256 sobre la ruta resuelta del checkout, para aislar clones y repos temporales con el mismo nombre. macOS obtiene el UUID de sesión de `kern.bootsessionuuid`; Linux lee `/proc/sys/kernel/random/boot_id`. En GitHub Actions se usa `RUNNER_TEMP`, cuyo ciclo de vida es el job. `DESPACHADOR_WORKTREES` solo admite una subruta absoluta y dedicada de `/tmp` o `RUNNER_TEMP`; cada raíz añade el nombre y la huella del repo, y el identificador de arranque/job.

Cada raíz activa lleva un marcador con propietario, ruta resuelta del repo e identificador. Las carpetas dedicadas deben pertenecer al usuario y tener permisos `0700`. Al detectar un arranque nuevo se eliminan solo raíces hermanas no simbólicas cuyo marcador coincide con el repo y el nombre de la raíz, y después se ejecuta `git worktree prune`. No se borran ramas ni commits. Si la raíz actual contiene datos sin marcador válido, el despachador falla cerrado. El runtime persistente de launchd queda fuera de esta limpieza.

## Alternativas

- Mantener `../<repo>-worktrees`: conserva cambios sin commit tras reiniciar, pero deja directorios persistentes y no recupera referencias si `/tmp` los purga.
- Confiar en que macOS vacíe `/tmp`: su limpieza es por antigüedad y no ocurre necesariamente al reiniciar.
- Usar `mtime` o restar el reloj monotónico al reloj civil: un ajuste del reloj puede cambiar el identificador durante el mismo arranque.

## Consecuencias

Reiniciar el servicio dentro del mismo arranque conserva el worktree. Tras reiniciar el sistema se descartan sus archivos, incluidos cambios sin commit; los commits y las ramas locales/remotas permanecen y `git worktree prune` repara referencias huérfanas. Una ejecución incompleta cuyo worktree haya desaparecido necesita restauración o inspección manual y no se reanuda a ciegas.
