# Canal de innovación GitHub

La factoría recibe encargos autorizados en el repositorio privado `JaimeDiaz1991/factory-work-items`. El despachador de macOS reserva un turno mediante el mismo cerrojo que la cola de Jira. La integración usa un contrato propio de innovación y queda fuera de las issues históricas importadas por ARQ-392.

## Solicitar una ejecución

1. Desde ChatGPT con acceso al repositorio, crear o reutilizar una issue de seguimiento de la PoC a nombre de la cuenta autorizada. Mantener el ticket Jira correspondiente excluido de su cola de ejecución.
2. Añadir la etiqueta `innovacion-ejecutar` y añadir estas dos líneas consecutivas al cuerpo de la issue. El resto de la descripción y los enlaces automáticos de GitHub se conservan.

   ```text
   <!-- arq-innovation:v1 -->
   {"motor":"qwen","trabajo":"ARQ-404","intento":1}
   ```

3. Publicar una confirmación desde la cuenta GitHub autorizada en esa misma issue. Usar las mismas tres claves y valores del encargo.

   ```text
   <!-- arq-innovation-approval:v1 -->
   {"motor":"qwen","trabajo":"ARQ-404","intento":1}
   ```

4. Consultar el comentario de la factoría en la misma issue. El comentario se actualiza con el estado, el motor, la evidencia y las mediciones disponibles. La Oficina puede leer los resultados locales del mismo intento. El comentario admite las huellas SHA-256 de la demo, las pruebas y la procedencia cuando las proporciona la receta.

El repositorio se verifica por su identificador y visibilidad privada. Para aceptar un encargo se comprueba la identidad de su autor, la etiqueta, el contrato y una confirmación coincidente del propietario autenticado en esa issue. Una confirmación editada pierde su validez. Antes del arranque, una consulta GraphQL de solo lectura verifica que GitHub devuelve un `IssueComment` con `editor` y `lastEditedAt` nulos. Si la comprobación no se puede completar, el trabajo queda sin ejecutar. Para cambiar el contrato, publicar una nueva confirmación. Las issues con marcador de importación `factory-work-item:` quedan excluidas aunque tengan la etiqueta. `scripts/innovacion_github.py` contiene las recetas locales habilitadas. La receta inicial vincula ARQ-404 a Qwen Code y Ollama local. Para incorporar otro trabajo hace falta una receta revisada que declare su motor. El texto de la issue se usa para seleccionar esa receta.

## Operación en macOS

En el Mac de la factoría, con `gh` autenticado, se puede comprobar una issue desde el checkout revisado antes de publicar la versión del runtime.

```sh
export DESPACHADOR_LOGS="$HOME/agentes-lab/logs"
python3 scripts/despachador.py --innovacion-github 175
```

Este comando solo atiende la issue indicada y concilia sus publicaciones pendientes. Sin número, toma como máximo un trabajo elegible. El código de salida indica si la operación del canal se pudo hacer. El estado funcional de la PoC se consulta en la issue.

Para activar el sondeo automático, publicar primero una versión revisada y comprobar que el `launchd` existente carga ese runtime. Desde el directorio de logs utilizado por ese servicio, crear `innovacion-github.activo` con permisos de usuario.

```sh
cd "$HOME/agentes-lab/logs"
umask 077
touch innovacion-github.activo
```

La siguiente pasada dentro del horario configurado consulta GitHub. Si hay un trabajo elegible, usa ese turno de despachador. Al terminar el turno, el comentario ya refleja su resultado o queda pendiente de reconciliación si GitHub no respondió. El flujo normal de Jira continúa en las pasadas sin trabajo de innovación. Para pausar la recepción automática, retirar `innovacion-github.activo`. Conservar los checkpoints y evidencias.

## Recuperar una ejecución

Los checkpoints privados viven en `logs/innovacion-github/<trabajo>/<intento>/estado.json` y los artefactos en `evidencias/`. Conservar ese directorio en el mismo Mac que despacha. Una issue reserva el identificador de trabajo en el registro local. El cerrojo cubre tanto la pasada del despachador como la receta que pone en marcha.

- `recibido` identifica un encargo aceptado. Una caída en este punto permite continuar el mismo intento.
- `ejecutando` señala el arranque de la receta. Después de una caída, la siguiente pasada busca su resultado y actualiza GitHub. Si falta un resultado verificable se publica `revision_manual`.
- `completado` indica que la receta terminó con resultado verificable. `bloqueado` indica un impedimento constatado por la receta. Una publicación fallida desde un estado terminal se reintenta con el mismo comentario.
- Para un nuevo intento tras `completado`, `bloqueado` o `revision_manual`, inspeccionar primero la evidencia local y comprobar que el intento anterior se publicó en GitHub. Después editar la misma issue y aumentar `intento` en uno. Mantener la etiqueta de entrada y el mismo motor. Publicar una nueva confirmación con el intento actualizado. La confirmación anterior solo autoriza su propio intento.

Si hay un comentario remoto de la factoría para el intento y falta su checkpoint, el canal se abstiene de ejecutarlo. Recuperar el registro privado del Mac y reconciliar la issue antes de rearmar.

## Canario en el LaunchAgent existente

Mientras la versión instalada todavía carezca del canal, el mismo LaunchAgent puede usar
`innovacion-launchd.sh RUNTIME CHECKOUT_REVISADO PYTHON COMMIT` como `ProgramArguments` a través de `/bin/bash`.
El lanzador ejecuta primero el actualizador del runtime. Comprueba el commit del canario y que sus archivos
confirmados siguen intactos. Ejecuta solo el sondeo de innovación en ese checkout, con el mismo cerrojo, las pausas
y los registros existentes. Un turno sin encargo vuelve al despachador instalado, que conserva su configuración local
de proyectos. Cuando se instala una versión que ya incluye el canal, el lanzador vuelve a usar solo ese runtime.

Mantener la etiqueta `dev.agentes-lab.despachador`, el intervalo, el entorno y el directorio de trabajo del plist.
Conservar una copia del plist previo para revertir. Retirar `innovacion-github.activo` desactiva el canario y deja
el ciclo normal en la siguiente pasada. El instalador convencional del despachador puede regenerar el plist.
