---
name: dispatcher-launch
description: Ejecuta el despachador real con DESPACHADOR_MOTOR=opencode. Sin argumento (o con `simular`) solo simula; con `ejecutar` hace una pasada real. No repite a mano ningún paso del ciclo.
---

Tu único trabajo es lanzar el despachador real e informar de lo que diga. Ejecuta los comandos desde la raíz del repo.

## 1. Comprobar Ollama (siempre)

    curl -s -m 3 http://127.0.0.1:11434/api/version

Si falla o no responde, informa de que Ollama no responde y para aquí.

## 2. Según el argumento

- **Sin argumento o `simular`**:

      DESPACHADOR_MOTOR=opencode python3 scripts/despachador.py --simular

  Informa de qué ticket cogería o de que no hay ninguno.
- **`ejecutar`** (solo con esta palabra exacta), una pasada real:

      DESPACHADOR_MOTOR=opencode python3 scripts/despachador.py

  Informa del código de salida y de la salida, y muestra el final del log con `tail -n 40 logs/despachador.log`.
- **Cualquier otro argumento**: trátalo como `simular` y avisa de que solo se admiten `simular` y `ejecutar`.

## 3. Aviso si la simulación espera

Con el motor opencode el despachador no aplica el presupuesto ni la cuota de Claude (ARQ-181). Si la simulación dice «espero» (por ejemplo, «Hay N tickets, pero espero: …»), añade este aviso al informar:

> El despachador espera por fallos seguidos recientes (descanso tras fallo o corte de 60 min tras 3 fallos). Revisa los tickets bloqueados en Jira. La etiqueta `motor-opencode` no hace falta con este comando: solo la usa la alternativa automática cuando el motor es claude.

## Prohibido

- Hacer a mano cualquier paso del despachador: tocar tickets, crear worktrees, cambiar VERSION, subir ramas, abrir o fusionar PRs, publicar.
- Lanzar otros agentes o CLIs de modelos.
- Reintentar si algo falla. Solo informa.
