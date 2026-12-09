# Plan de Trabajo CONV-51: Soporte OpenCodeMotor (Ollama local)
 
**Objetivo:** Implementar y integrar `OpenCodeMotor` como un motor de ejecución alternativo en el flujo de `scripts/despachador.py`, utilizando Ollama local con el modelo `nemotron-bolt-64k:latest`.
**Estado:** Tareas por hacer.
 
---
 
### 📋 Alcance y Requisitos
 
1. **Motor Layer:** Implementar la selección entre `ClaudeMotor` y `OpenCodeMotor` en `scripts/despachador.py`.
2. **OpenCodeMotor:** Implementar la capa de ejecución usando `opencode run` con `nemotron-bolt-64k:latest`.
3. **Sincronización:** Usar `scripts/sincronizar-agentes.py` para generar `AGENTS.md`.
4. **Restricciones:** Solo `talla-s` y `talla-m`; **Costo 0**; registrar en `logs/consumo.jsonl`.
5. **Permisos:** Configurar la gestión de permisos (allow/deny) para OpenCode.
6. **Conectividad:** Comprobar la conectividad de Ollama (`127.0.0.1:11434`).
7. **Tests:** Implementar y validar tests unitarios.
 
### 🚀 Plan de Acción Detallado
 
**FASE 0: Verificación y Prerrequisitos**
1. **Conectividad:** Ejecutar `curl http://127.0.0.1:11434/api/version` y comandos de verificación de modelo (`opencode run --model nemotron-bolt-64k:latest --check`) para asegurar la disponibilidad de Ollama y el modelo.
 
**FASE 1: Implementación del Motor**
2. **Interfaz:** Definir la interfaz `OpenCodeMotor` en `scripts/despachador.py` (similares a las funciones de agente actuales).
3. **Lógica:** Reemplazar la llamada `claude -p` con una función `opencode_run(prompt, t)` que ejecute `opencode run <args>` y capture la salida JSON.
4. **Selección:** Modificar `siguiente_ticket` en `scripts/despachador.py` para evaluar la configuración y delegar a `OpenCodeMotor` si es aplicable (basado en la etiqueta/configuración).
 
**FASE 2: Cumplimiento de Restricciones**
5. **Permisos:** Implementar la lógica de permisos (`allow`/`deny`) en `OpenCodeMotor` (Paso 5 del alcance).
6. **Coste y Logs:** Asegurar que el registro de consumo sea 0 y se escriba en `logs/consumo.jsonl` (actualizar `costes.py` si es necesario).
7. **Talla:** Reforzar la restricción de `talla-s` y `talla-m` en `despachador.py`.
 
**FASE 3: Integración y Calidad**
8. **Agentes:** Ejecutar `scripts/sincronizar-agentes.py` (asegurando que el nuevo motor sea reconocido) y confirmar la generación de `AGENTS.md`.
9. **Tests:** Implementar tests unitarios en `tests/` para `OpenCodeMotor` y sus dependencias. Ejecutar `tests/` para verificación.
 
**FASE 4: Cierre**
10. **Revisión:** Mover el ticket a `In Review`.
11. **Documentación:** Comentar este plan en Jira, mostrando el plan estructurado.
 
---
 
**🛑 Nota Importante:** Este plan está listo para la revisión manual. **No** se debe intentar la implementación sin la aprobación de este plan.
**Próxima Tarea:** Comenzar con la verificación de infraestructura (FASE 0).