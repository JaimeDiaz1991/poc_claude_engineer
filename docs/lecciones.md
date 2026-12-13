# Lecciones de la factoría

Registro de las retrospectivas de tickets fallidos (ARQ-98). Cuando un ticket se bloquea, el despachador lanza una
ejecución corta y sin herramientas con `scripts/retrospectiva.md` y comenta la causa en Jira. Las lecciones se agrupan
en `logs/lecciones.jsonl` y, como mucho una vez por semana, abren un PR de riesgo alto que añade aquí cada lección
y aplica las líneas propuestas al arnés. **Ese PR nunca se fusiona solo.** Solo van a este registro (repo público)
las lecciones del proyecto principal; las de otros proyectos se quedan en su ticket.
