# Diagnóstico operativo de la Oficina

Desde la copia operativa del Mac, consulta el servicio, el tracker, el motor y los PR por separado. El script de control muestra el tag del runtime instalado y ejecuta el informe de consumo desde la copia operativa. Contrasta el tag publicado con la revisión que usa el servicio antes de interpretar una diferencia con tu checkout de desarrollo. [Script de control](../scripts/despachador-control.sh) · [Runtime verificado](despachador.md#runtime-del-despachador).

| Señal | Fuente de consulta | Interpretación y comprobación |
|---|---|---|
| Servicio apagado o runtime desactualizado | `./scripts/despachador-control.sh estado` | Comprueba launchd, guardián y revisión del runtime. El informe `--estado` muestra consumo y freno reportado. Para saber cuántos tickets hay, consulta Jira. |
| Hay tickets en «Tareas por hacer» o la cola bruta está vacía | Jira, por ejemplo `jira issue list --plain -s "To Do"` para cada proyecto atendido | Confirma el estado en el tracker activo. Una simulación sin candidato puede coexistir con tickets pendientes. |
| Hay tickets, pero ninguno elegible | `python3 scripts/despachador.py --simular` y `python3 scripts/despachador.py --atascos` | Revisa proyecto, etiquetas, talla y spec, dependencias, enfoque, afinidad y presupuesto. Highest atraviesa el filtro de enfoque. `--atascos` diagnostica ciclos de dependencias. La simulación omite pasos de una pasada real, como reconciliar PR o comprobar Ollama en modo fijo. |
| Motor elegido no viable | `estado`, `log` y Oficina | Revisa contrato del motor, preflight y autenticación, afinidad, veto y pausa de ese motor. En Auto, Codex necesita datos de cuota real de ambas ventanas (5 h y semanal) y margen según sus reservas. Un dato desconocido no equivale a saldo disponible. |
| PR pendiente | GitHub y `logs/pr-abiertos.json` si existe y es reciente | Distingue espera de CI o del despachador de revisión humana o intentos agotados. Los PR clasificados como espera de una persona quedan fuera del límite de entrada. Contrasta los checks requeridos y el SHA de la cabeza del PR. |
| Freno global o pausa | `estado`, `./scripts/despachador-control.sh log`, `logs/latido.json` y Oficina | Distingue pausa manual, franja, sesión interactiva, topes, fallos y límite de PR abiertos. El comando `log` muestra las últimas 40 líneas del registro del despachador. Confirma hora y frescura de la señal. El límite de un motor no diagnostica los demás. |

Estas consultas sirven para diagnosticar sin modificar Jira ni GitHub. La simulación puede actualizar registros locales, incluido el recuento de PR abiertos. Si el ticket tiene `bloqueado`, lee el motivo en Jira y comprueba su PR antes de intervenir. Conserva la rama y el PR existentes. Un PR propio recuperable se retoma sobre la misma rama. Una rama huérfana o un PR ajeno requiere diagnóstico aparte. Verifica la causa antes de actuar sobre `bloqueado`, Nitro o las cuotas. Respeta las reservas, el veto, los permisos y los checks requeridos.

Fuentes de la lógica implementada: `informe_estado`, `aplicar_enfoque`, `preparar_motor_auto` y `atender_prs_abiertos` en [despachador.py](../scripts/despachador.py), `estado_abiertos` en [atender_pr.py](../scripts/atender_pr.py) y [contratos de motor](../scripts/motores.py). Para las puertas y límites de recuperación, consulta [Despachador](despachador.md#poner-al-día-los-pr-abiertos-arq-336).

## Supervisor operativo (ARQ-424)

Para ensayar la clasificación de ociosidad, esperas, cobertura y causas recurrentes, consulta [Supervisor operativo](supervisor-operativo.md). La PoC procesa snapshots acreditados o fixtures sintéticos sin tocar el servicio; no sustituye el diagnóstico de esta página ni permite afirmar que el Mac está activo. El productor del runtime y el canario quedan pendientes.
