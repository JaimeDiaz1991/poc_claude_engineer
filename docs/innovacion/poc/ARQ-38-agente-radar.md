# PoC ARQ-38: agente friki (radar de novedades de IA)

| Campo | Contenido |
|---|---|
| **Ticket** | ARQ-38 |
| **Hipótesis** | Si un agente de solo lectura revisa fuentes oficiales, obtendremos ≤5 propuestas útiles por informe a menos de 0,10 $eq |
| **Fuente** | Ticket ARQ-38; definición del agente en `.claude/agents/radar.md` |
| **Métrica** | $eq por informe y nº de propuestas accionables |
| **Línea base** | Hoy no hay vigilancia de novedades (0 informes, 0 $eq) |
| **Tope de gasto** | 0,60 $eq (tope del ticket) |
| **Resultado** | 2 informes en `docs/innovacion/radar/`: 0,07 $eq (4 propuestas) y 0,03 $eq (3 propuestas). Fechas poco fiables en buena parte de las propuestas; precios sin verificar en la fuente. Gasto total de la PoC ≈ 0,14 $eq |
| **Valoración** | Mejora 3, Coste 4, Esfuerzo 4, Riesgo 5 (solo lectura), Aprendizaje 4. **Total 20** |
| **Decisión** | `ajustar`: la idea funciona y es barata, pero hay que exigir fechas verificadas (fetch de la página oficial) antes de automatizarla |

Medición hecha con el contador de gasto de la sesión, no con `consumo-agentes`; es una estimación.
