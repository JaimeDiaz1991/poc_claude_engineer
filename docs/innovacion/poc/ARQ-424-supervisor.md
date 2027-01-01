# ARQ-424 — Supervisor operativo, ensayo offline

**Fecha:** 2027-01-01. **Estado:** ajustar: PoC offline probada con fixtures; canal real, revisión y CI pendientes.

- Hipótesis: un estado de admisión por intervalo acreditado identifica ociosidad y causas recurrentes sin confundir esperas legítimas ni sumar slots.
- Fuentes: [contrato, referencias y límites](../../supervisor-operativo.md).
- Línea base: escenario sintético de 10 min, no un registro del host. Durante 5 min dos motores aptos y durante otros 5 min uno apto: la oportunidad global esperada son 600 s; sumar indiscriminadamente por motor daría 900 s.
- Gasto/tope de ejecución del ensayo: 0/0 llamadas a modelos, 0 API. Coste del desarrollo no medido; no se atribuye ahorro de cuota.
- Método: `python3 -m unittest discover -s tests -p test_supervisor.py -v`; 12 métodos de prueba (incluyen subcasos) aprobados en Python 3.12.16, además de compilación. No se ejecutó la suite completa del repositorio ni se usaron datos del Mac.
- Resultado fixture: oportunidad global 600 s y atribuciones no aditivas 300 s Codex / 600 s Claude; espera legítima sin falsos positivos; sesión/preflight fallidos separados de espera normal; datos caducados y huecos desconocidos; dos episodios de checkpoint generan una sola propuesta local. No hay claims, llamadas IA ni escrituras externas.
- Valoración provisional (1–5): mejora 3 (hipótesis no validada en producción), coste 5 (ejecución offline), esfuerzo 4 (módulo aislado), riesgo 4 (sin efectos; integración futura exige revisión), aprendizaje 4. Total 20/25.
- Decisión: **ajustar**. Implementar productor consistente, comparar >=48 h con cobertura y demanda comparables y verificar objetivos. Solo después evaluar adopción y recetas, Oficina e I+D. No activar ni cambiar reglas, reservas, tracker o presupuestos.
- Seguimiento: [productor en sombra](../../supervisor-operativo.md#productor-en-sombra-arq-425) implementado en ARQ-425 y probado con relojes y motores simulados; la observación de 48 h sigue pendiente y la decisión no cambia.
