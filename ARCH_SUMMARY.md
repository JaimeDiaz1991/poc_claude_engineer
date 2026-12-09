# Resumen de Arquitectura y Funcionamiento del Despachador

## ⚙️ 1. ¿Dónde se ejecuta el despachador?
El sistema soporta dos entornos de ejecución distintos:
*   **Local (Mac):** Se lanza mediante `./scripts/despachador-control.sh` (cada 10 min). Es el único entorno que maneja proyectos `BOLO`.
*   **Nube (GitHub Actions):** Se lanza mediante `.github/workflows/despachador.yml` (cron cada 10 min). Solo atiende proyectos `CONV`.

**✅ ¿Se puede cambiar?** Sí. La asignación de proyectos (`CONV` o `BOLO`) se controla mediante la variable de entorno `DESPACHADOR_PROYECTOS` (configurado en `scripts/despachador.plist`). Se puede forzar la ejecución en el entorno local (desactivando el cron de la nube) o viceversa.

## 🛠️ 2. Funcionamiento actual
1.  **Recepción:** Los tickets son consumidos por `scripts/despachador.py` (al simular o en modo real).
2.  **Selección:** El despachador prioriza tickets en «Tareas por hacer» (sin `bloqueado`) basándose en la tabla `PROYECTOS` (en `scripts/despachador.py`) y la gestión de costes (tallas).
3.  **Flujo:** Si se selecciona un ticket, pasa por el flujo de orquestación (planificador $\rightarrow$ programador $\rightarrow$ revisor).
4.  **Control de Costes:** La selección depende estrictamente del presupuesto diario/5h/semanal definido en `config/despachador.json` y las etiquetas de talla.
5.  **Restricciones:** El despachador no opera en sesiones interactivas (`pausa_sesion_interactiva=false`).

## 🧭 3. Conclusión
La arquitectura está diseñada para que el **ciclo completo dependa de un ticket de Jira**. No se requiere una integración IA adicional, sino que la IA está encapsulada en el agente `claude` que opera con el token de Jira.

**Recomendación:** Para futuras tareas, siempre crear un ticket en Jira.

# Próximos Pasos
*   Finalizar `USER_GUIDE.md` (CONV-34).
*   Ajustar presupuestos en `config/despachador.json` si la restricción actual impide el progreso.
*   Mover CONV-34 a `En curso` para iniciar el flujo de orquestación.