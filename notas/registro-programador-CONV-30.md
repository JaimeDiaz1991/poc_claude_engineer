# Registro del programador: CONV-30

## Hecho (pasos 1 a 8 del plan)
- `tests/test_costes.py` escrito antes que el código.
- `scripts/costes.py`: conversión, lectura de logs, registro por ticket y escritura en Jira con `api` inyectable.
- `scripts/recuperar_costes.py`: simulación por defecto, `--aplicar`, `--logs` y `--ticket`.
- `scripts/despachador.py`: solo los enganches (presupuesto tras `reclamar`, real en el `finally`, EUR, % y tope en el comentario de resultado).
- `README.md`: sección «Coste por ticket».

## Decisiones aprobadas
Sin campo de tope; `Tokens` como total único; históricos sin presupuesto; los presupuestados conservan sus factores.

## Detalles no fijados por el plan
- `--ticket CLAVE-N` en la recuperación, para probar con un ticket antes de aplicar todo (riesgo 6).
- Si ninguna ejecución tiene datos, no se escriben los campos de real (evita un 0 falso).
- Si la escritura conjunta de campos falla, se reintenta campo a campo.
- Si no se puede guardar la propiedad, no se tocan los campos.
- `--logs` busca en subcarpetas (artefactos descargados).

## Incidencias
Un test fallaba por un error del propio test (doble de Jira sin `valores`). Corregido al primer intento.

## Verificación
- `python3 -m pytest -q`: 244 pasan.
- Simulación sobre los logs reales (solo lectura): 111 tickets, 158 ejecuciones (114 ok, 42 límite, 2 sin dato), 102,33 USD-eq, 4,2714 EUR, 85,28 % de cuota, 186.453.325 tokens. Dos ejecuciones dan la misma salida.

## Pendiente
- M1 y M2 (campos en Jira y precisión de los decimales). Nada se ha probado contra Jira real.
- M4: revisar la simulación y autorizar `--aplicar`.
- El workflow de la nube no pasa las tres variables nuevas: usa los valores por defecto.
