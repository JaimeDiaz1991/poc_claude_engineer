---
name: dispatcher-launch
description: Inicia el flujo de trabajo del despachador, seleccionando automáticamente el próximo ticket 'Por hacer' de CONV que no esté bloqueado. Este proceso corre en MODO AUTÓNOMO (sin intervención) y ejecuta el ciclo completo (reclamo, tests, PR, publicación), siguiendo las reglas del despachador original.
---

Pasos:
1. Verificar que el ticket (e.g., CONV-N) exista en Jira.
2. Obtener el worktree correspondiente.
3. Ejecutar el proceso completo de despachador (reclamo -> claude -p -> tests -> sube VERSION -> PR -> publicación).
4. Informar el estado final (e.g., Listo, Bloqueado).