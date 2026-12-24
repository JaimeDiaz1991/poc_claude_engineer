# Política de seguridad: severidad, divulgación e incidentes

La usan las demás tareas de seguridad. El **responsable** es la persona propietaria del repositorio afectado: decide la severidad en caso de duda, recibe los avisos y es quien actúa en las consolas.

## Severidad, prioridad y plazo

Los plazos son en días naturales y cuentan desde que se detecta el problema.

| Severidad | Prioridad Jira | Ejemplos | Plazo para resolver |
|---|---|---|---|
| Crítica | Highest | Clave expuesta, fallo explotable ya, datos personales publicados | Contener en 24 horas; resolver en 2 días |
| Alta | High | Fallo explotable con condiciones, dependencia vulnerable que se usa | 7 días |
| Media | Medium | Impacto limitado o difícil de explotar | 30 días |
| Baja | Low | Endurecimiento sin explotación conocida | 90 días |

Ante la duda entre dos niveles, se elige el más alto. Contener es cortar el daño (revocar, desactivar o retirar), aunque falte la corrección definitiva. El ticket registra severidad, fecha de detección, qué está afectado (según [qué puede publicarse](#qué-puede-publicarse)), qué se hizo y qué queda pendiente.

## Qué se corrige solo y qué es manual

**Puede ir por el despachador**, con las puertas de siempre (tests, revisión y [puerta de `main`](seguridad.md)): subidas de parche de dependencias y correcciones de código acotadas con su test. Que entre en la cola no implica que se fusione solo: lo decide la puerta de revisión por riesgo.

**Siempre manual** (ticket con la etiqueta `manual`):

- Crear, revocar o rotar tokens y claves. Lo hace una persona en el panel de GitHub, Atlassian o Cloudflare; **ningún agente ve los valores**.
- Secretos, permisos, rulesets, environments y cualquier ajuste de consola.
- Reescribir el historial de git o borrar datos.
- Subidas mayores de dependencias, dependencias nuevas y cambios en la puerta de CI.
- Dar por resuelto un incidente crítico, comunicar a terceros y cerrarlo.

## Qué puede publicarse

El repositorio es público: ficheros, commits, ramas, PRs, comentarios de revisión y logs de Actions lo ven todos.

| En el repo | Solo en Jira |
|---|---|
| Esta política y los procedimientos genéricos | Inventario de claves |
| La corrección y sus tests, con un mensaje neutro | Detalle de explotación, pruebas de concepto y alcance del incidente |
| Aviso de seguridad, **después** de corregir | Cualquier fallo sin corregir, registros y datos afectados |

Los valores de claves y los datos personales no se escriben en ningún sitio, tampoco en Jira. El título del ticket de un fallo sin corregir es neutro, porque el despachador lo copia a la rama y al PR. Si el detalle no puede salir de Jira, el ticket es `manual`.

## Aviso de lo crítico

No se espera a la cola del despachador (aunque Highest se salte sus frenos, sigue siendo una cola):

1. Quien lo detecte avisa **al momento y directamente** al responsable: en la sesión abierta, si la hay, o por teléfono o mensaje.
2. Se abre un ticket Highest con la etiqueta `manual` como registro. La notificación de Jira no sustituye al aviso directo: puede no enviarse, por ejemplo si el ticket se crea con la cuenta del propio responsable.
3. Un agente autónomo no puede avisar por su cuenta: termina con resultado `bloqueado` y un motivo que empiece por `CRÍTICO:`, sin detalles explotables. El responsable revisa el ticket y hace los pasos 1 y 2.

## Clave expuesta

Se trata como crítica, aunque se haya borrado enseguida. No se copia el valor a ningún sitio.

1. Avisar como crítico.
2. **Revocar** la clave en su panel (persona). Borrar el fichero o el commit no la invalida.
3. Crear la nueva con los permisos mínimos y caducidad, y guardarla donde la anterior (llavero o secreto del environment).
4. Revisar en el panel del proveedor y en los logs si se usó y qué tocó.
5. Retirar la exposición (fichero, comentario, log). Reescribir el historial es una decisión aparte y manual.
6. Comprobar que lo que dependía de la clave funciona.
7. Anotar en el ticket causa, alcance y medidas, y actualizar el inventario.

## Inventario de claves

Vive **solo en Jira**, en un ticket `manual` que mantiene el responsable; aquí no se listan claves. Por cada una: nombre, dónde vive, permisos mínimos, caducidad y cómo rotarla. Nunca el valor. Se revisa al rotar o añadir una clave.
