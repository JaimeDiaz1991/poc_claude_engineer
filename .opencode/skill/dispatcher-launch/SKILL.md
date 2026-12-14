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

## 3. Aviso sobre el presupuesto de Claude

Aunque el motor sea opencode, el despachador sigue aplicando el presupuesto de Claude al elegir ticket. Si la simulación dice «espero» (por ejemplo, «Hay N tickets, pero espero: …»), añade este aviso al informar:

> El presupuesto de Claude no deja coger tickets ahora. La pasada real (`ejecutar`) solo cogería un ticket con la etiqueta `motor-opencode`, talla XS o S y descripción con OBJETIVO, FICHEROS y HECHO CUANDO. La simulación no muestra esa alternativa.

## Prohibido

- Hacer a mano cualquier paso del despachador: tocar tickets, crear worktrees, cambiar VERSION, subir ramas, abrir o fusionar PRs, publicar.
- Lanzar otros agentes o CLIs de modelos.
- Reintentar si algo falla. Solo informa.
