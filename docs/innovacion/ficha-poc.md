# Ficha de PoC

Copia este fichero a `docs/innovacion/poc/ARQ-N-nombre-corto.md` (una ficha por PoC, `N` es el ticket de Jira) y rellénalo **antes** de gastar nada. Cuando termine la PoC, añade una fila al [registro de decisiones](registro-decisiones.md) y su presentación al catálogo de la Oficina ([cómo se hace](../oficina-mac.md#innovación-arq-404-y-arq-406)); un test comprueba que coinciden.

| Campo | Qué poner |
|---|---|
| **Ticket** | `ARQ-N` |
| **Hipótesis** | Una frase comprobable: «si hacemos X, mejorará Y». Sin hipótesis medible no hay PoC |
| **Fuente** | De dónde sale la idea (enlace y fecha: nota de versión, anuncio, repo, informe del radar) |
| **Métrica** | Qué número se mira para saber si funcionó (coste por ticket, minutos, tests verdes a la primera…) |
| **Línea base** | Valor actual de esa métrica, medido **antes** de probar, y cómo se midió |
| **Tope de gasto** | Máximo en $eq para la PoC entera. Si se supera, se para y se decide con lo que haya |
| **Resultado** | Valor medido de la métrica y gasto real. Datos, no impresiones |
| **Valoración** | Puntuación 1–5 en los cinco criterios (ver abajo) y total |
| **Decisión** | `adoptar`, `ajustar` o `descartar`, con el motivo en una frase |

## Cómo puntuar la valoración

Cada criterio va de 1 a 5. Mejora y aprendizaje: más es mejor. Coste, esfuerzo y riesgo: **5 es barato, fácil y seguro**, así que más también es mejor.

| Criterio | 1 | 3 | 5 |
|---|---|---|---|
| **Mejora** | Apenas se nota o no se pudo medir | Mejora clara en una métrica | Mejora grande en varias, o en la que más duele |
| **Coste** (de mantenerlo, no de la PoC) | Cuesta más cuota o dinero que lo que ahorra | Coste similar al actual | Más barato que lo actual |
| **Esfuerzo** (de incorporarlo) | Semanas o rehacer piezas | Un ticket M | Un ticket XS o S |
| **Riesgo** | Puede romper `main`, filtrar datos o depender de un tercero poco fiable | Reversible con un revert | Aislado, solo lectura o desactivable |
| **Aprendizaje** | Nada nuevo | Algo útil para otras tareas | Cambia cómo trabajamos |

Total = suma (5–25). Orientación, no regla mecánica: **18 o más** suele ser `adoptar`; **12–17** `ajustar` (otra PoC acotada); **menos de 12** `descartar`. Un 1 en riesgo bloquea `adoptar` aunque el total sea alto.

## Regla

**Sin PoC y valoración no se incorpora nada.** Una idea no entra en el despachador, los agentes, las skills ni la configuración hasta que su ficha tenga resultado, valoración y decisión `adoptar`, y esté anotada en el registro. Lo adoptado se incorpora con un ticket normal, que enlaza la ficha.
