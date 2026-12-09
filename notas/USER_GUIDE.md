# Guía de Usuario y Contribución - poc_claude_engineer

## 🎯 Propósito
Este repositorio ha trascendido la fase de Prueba de Concepto (PoC) para convertirse en una **metodología de trabajo agéntico** disciplinada, enfocada en la gestión precisa de costes (cuota de IA) y la resiliencia operativa. Su objetivo es proporcionar un proceso de desarrollo auditable, predecible y sostenible, ligado a Jira CONV y BOLO.

## 🤖 Roles de los Agentes
El orquestador (la sesión principal) coordina:
1. **`planificador`**: Convierte la petición en un plan (`notas/plan.md`).
2. **`programador`**: Implementa la solución en Python, asegurando la paridad de tests (tests/ y tests-js/).
3. **`revisor`**: Audita el código con un contexto limpio, emitiendo un veredicto (CAMBIOS NECESARIOS / APROBADO).

## 🔄 Flujo de Trabajo (Orquestación)
1. Lee el ticket. Mueve a `En curso`.
2. Delega en `planificador` $\to$ genera `notas/plan.md`.
3. Comenta el plan en el ticket y espera la aprobación manual.
4. Crea la rama (`CONV-N-descripcion-corta`).
5. Delega en `programador` $\to$ implementa con tests.
6. Mueve el ticket a `In Review`. Delega en `revisor`.
7. *Corrección (máx. 2 vueltas)*: Vuelve al paso 5 con hallazgos del revisor.
8. Comenta el veredicto y el resultado de los tests.
9. **Resumen y Cierre**: Resume a la persona, hace commit (`CONV-N: ...`), sube la rama y mueve a `Listo`, comentando el enlace al commit/PR.

## 💰 Contabilidad y Tallas
Los campos de Jira (`Presupuesto`, `Coste real`, `Cuota real`, `Tokens`) son cruciales para la gestión de la cuota.
* **Presupuesto (EUR):** Fijado al reclamar (basado en la talla). No se altera después.
* **Coste real (EUR):** Suma de todas las ejecuciones del ticket.
* **Cuota real (%):** Coste real / Cuota semanal.
* **Talla:** Define el esfuerzo (`talla-xs` a `talla-l`). `talla-xl` requiere descomposició.
* **Mecánica:** El despachador usa `scripts/costes.py` para registrar el gasto en cada ejecución.

## ⚙️ Vendorización y Determinismo
La "versión fijada" del despachador no se refiere a dependencias de Python externas, sino a la **fijación del proceso**.
*   **Input Fijo:** La lógica del despachador se basa en `config/despachador.json` (y sus perfiles: `pro`, `max5`, etc.) más que en variables de entorno, garantizando un estado reproducible localmente.
*   **Output Fijo:** Los resultados se anotan en el ticket y en los logs, sin dependencia de la persistencia inmediata de GitHub Actions.
*   **Anti-Hooks:** Se prohíben los *hooks* como la revisión de PRs en GitHub Actions para la toma de decisiones del despachador; su función es solo *publicar*. La lógica de trabajo es 100% local/Jira-driven.
*   **Riesgo mitigado:** Se evita la dependencia del estado de la nube. Si falla, el ticket queda en `En curso` y se gestiona manualmente, pero la lógica de decisión del agente es independiente del estado de la publicación.

**NOTA:** Este documento es un vivo. Los cambios en la metodología se gestionan a través de tickets de Jira.