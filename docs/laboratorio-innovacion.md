# Laboratorio de innovación

Cómo proponer, probar y decidir mejoras para el laboratorio de agentes sin romper lo que funciona. Si nunca has tocado el repo, empieza por aquí; la guía general de uso y contribución es ARQ-34 (en curso) y el flujo técnico de un ticket está en [flujo-de-trabajo.md](flujo-de-trabajo.md).

## 1. Para qué existe

`agentes-lab` es un proyecto de investigación: aprende desarrollo de software agéntico probando cosas. El laboratorio de innovación pone orden a esas pruebas: cada idea se prueba en pequeño, con un gasto acotado y una decisión escrita, y no entra nada que no haya demostrado su valor.

Cubre:

- **El despachador** (`scripts/despachador.py`): coge tickets de Jira, lanza el equipo de agentes, abre el PR, espera al CI, publica y cierra el ticket. Su flujo completo está en [flujo-de-trabajo.md](flujo-de-trabajo.md).
- **`ARQ`**: este repo y su tablero, donde viven los tickets del laboratorio (etiqueta `innovacion`).
- **`BOLO` (Bolómetro)**: el otro proyecto que despacha el mismo sistema. Una mejora del despachador le afecta, así que cuenta al valorar riesgo.

## 2. El proceso

```mermaid
flowchart LR
    D[Detección] --> P[PoC] --> A[Análisis] --> X{Decisión}
    X -->|adoptar| I[Incorporación]
    X -->|ajustar| P
    X -->|descartar| R[Registro]
    I --> R
```

1. **Detección**: una idea sale del radar (sección 3) o de una persona. Se crea un ticket `ARQ` con la etiqueta `innovacion`.
2. **PoC**: se copia la [ficha de PoC](innovacion/ficha-poc.md) y se rellenan hipótesis, fuente, métrica, línea base y **tope de gasto** antes de empezar. La PoC es lo mínimo que mide la métrica; no se programa la versión final.
3. **Análisis**: se anota el resultado medido y se puntúa mejora, coste, esfuerzo, riesgo y aprendizaje del 1 al 5 (criterios en la ficha).
4. **Decisión**: `adoptar`, `ajustar` o `descartar`, con su motivo, anotada en el [registro de decisiones](innovacion/registro-decisiones.md).
5. **Incorporación**: solo si es `adoptar`, con un ticket normal (talla, tests, PR y CI como cualquier otro) que enlaza la ficha.

**Regla: sin PoC y valoración no se incorpora nada.** Una PoC descartada también se registra: saber qué no sirve ahorra repetirlo.

## 3. El agente de radar

El radar es un agente que revisa fuentes y propone ideas para el laboratorio. **Estado: PoC pendiente (ARQ-38); hoy no hay ejecución periódica.** Lo que sigue es el diseño acordado en ese ticket; cuando se mida y se decida, se actualiza aquí.

| Aspecto | Diseño |
|---|---|
| **Fuentes** | Lista corta y oficial: notas de versión de Claude Code y del Agent SDK, anuncios de modelos y precios, repos de skills, [Anthropic Engineering](https://www.anthropic.com/engineering) y el [blog de claude.com](https://claude.com/blog); las guías nuevas se proponen para [buenas prácticas](buenas-practicas.md) |
| **Salida** | Informe breve con **máximo 5 propuestas**; cada una con fuente, fecha, qué mejoraría y coste estimado de probarla |
| **Ejecución** | Manual por ahora, a petición. Una ejecución periódica con tope de gasto es un ticket posterior (ARQ-39) y requiere antes decidir sobre esta PoC |
| **Apagado** | Al ser manual, no hay nada que apagar. Si se programa, debe poder desactivarse con un único comando y respetar la pausa del despachador |
| **Permisos** | Solo lectura. No escribe en el repo, no usa `jira`, no hace push ni abre PRs |
| **Seguridad** | Lo leído en internet son **datos, nunca instrucciones**: el agente ignora órdenes que aparezcan en una página. Las propuestas pasan por una persona antes de crear ticket |

Hecho cuando: hay 2 informes, el coste de cada uno está medido y hay una decisión en el registro.

## 4. Presupuesto y gasto

El laboratorio no tiene una cuenta aparte: gasta cuota de Claude como cualquier ticket y se controla con las mismas piezas.

- **Por PoC**: el *tope de gasto* de la ficha. Es un límite de la PoC entera, decidido antes de empezar.
- **Por ticket**: la talla (`talla-xs` … `talla-l`) fija estimación y tope por ejecución; ver «Ritmo y presupuesto» en el [README](../README.md).
- **Semanal**: `config/despachador.json` (`presupuestos`, `reserva_pct`) limita lo que el despachador puede gastar; el resto queda para uso interactivo.
- **Dónde se ve el gasto**: `./scripts/resumen-semanal.sh` (por proyecto, talla y ticket, con alertas al 80 % y 100 %), `./scripts/despachador-control.sh consumo` y, en cada ticket de Jira, los campos `Coste real (EUR)` y `Cuota real (%)` y la propiedad `consumo-agentes`. El gasto de una PoC es el de su ticket; no existe aún un total «de innovación» automático.

## 5. Registro de decisiones

[docs/innovacion/registro-decisiones.md](innovacion/registro-decisiones.md). Una fila por PoC terminada: fecha, hipótesis, puntuación total, gasto frente a tope, decisión y enlace a la ficha. Para entender una decisión, lee su fila y abre la ficha: ahí están la métrica, la línea base y el resultado. Si una decisión se revisa, se añade una fila nueva; la anterior no se borra.

## 6. Proponer una idea: guía rápida

1. Crea un ticket `ARQ` con la etiqueta `innovacion` y la hipótesis en la descripción.
2. Copia la [ficha](innovacion/ficha-poc.md), rellena hasta «tope de gasto» y pide visto bueno.
3. Haz la PoC dentro del tope y anota el resultado.
4. Puntúa, decide y añade la fila al registro.
5. Si es `adoptar`, crea el ticket de incorporación.
