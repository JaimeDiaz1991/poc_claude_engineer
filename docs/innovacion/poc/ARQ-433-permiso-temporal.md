# ARQ-433 — Autorización temporal de fusiones no reservadas (modo sombra)

**Fecha:** 2027-01-02. **Estado:** ajustar. Nada activado: nadie importa el evaluador, no escribe en GitHub ni Jira y no cambia `riesgo.py`, las puertas ni la configuración.

| Campo | Valor |
|---|---|
| **Ticket** | `ARQ-433` |
| **Hipótesis** | Con un permiso anticipado del propietario, de 72 h como máximo, se evita parte de la espera de aprobación de PR no reservados |
| **Fuente** | Petición del propietario (2027-01-02) y el permiso de ARQ-321 |
| **Métrica** | PR históricos elegibles y minutos de aprobación humana evitables |
| **Línea base** | Avisos de revisión humana del log del despachador (30-12 a 02-01) y fecha del commit fusionado |
| **Tope de gasto** | 1,80 $eq |
| **Resultado** | 15 PR; 0 candidatos por diff; 0 elegibles; minutos evitables: **desconocidos** (no demostrado) |
| **Valoración** | mejora 2, coste 5, esfuerzo 3, riesgo 4, aprendizaje 4. Total 18 |
| **Decisión** | ajustar: falta registrar la evidencia que permite medir y decidir; no activar |

## Cómo se usa

```bash
python3 scripts/poc/permiso_temporal.py tests/fixtures/permiso_temporal_historico.json
```

`evaluar(candidato, permiso, ahora, rutas_altas)` devuelve `elegible` o `no_elegible` con sus causas, versión, UTC, vigencia, ámbito, SHA, checks, aceptación y revisor. Es una simulación: «elegible» no autoriza nada.

## Reglas

- **Denegar por defecto.** El permiso es `version` 1, `origen` «propietario», `activado_utc`, `fin_utc`, `proyectos` (ARQ, BOLO) y `tallas` (XS, S), con `revocado_utc` y `meta_alcanzada_utc` opcionales. Cualquier otro campo lo invalida (no hay autorrenovación ni rutas extra).
- Dura como máximo 72 h. En el instante de fin ya está vencido; alcanzar la meta de ARQ-426 lo termina antes. Una revocación lo anula en la siguiente evaluación.
- El candidato necesita ticket y PR propios, HEAD, checks (`tests`, y `revision-claude` en ARQ), revisión independiente aprobada y aceptación «ok», **todo sobre el mismo SHA**. Un dato ausente deniega.
- **Solo es elegible la prosa de `docs/` (`.md`).** El nombre de un fichero no dice si toca seguridad, gasto, datos o dependencias, así que código, tests, datos, configuración y ficheros de la raíz deniegan, aunque solo añadan líneas. Dentro de `docs/` se excluyen las instrucciones de los agentes, seguridad, privacidad, publicación, cuota, concurrencia y todo lo que nombre autorización, permiso o caducidad. Además pasa por `riesgo.reservados` (ARQ-321), sin binarios y con 600 líneas como máximo. Las `rutas_riesgo_alto` del proyecto solo añaden.
- El texto del ticket o del PR no se lee.

## Histórico

El permiso de la muestra es **hipotético** (31-12 a 03-01). Los diffs son reales; el SHA de HEAD, los checks, la revisión y la aceptación no se guardaron, así que ningún PR puede salir elegible.

| Espera | Observados | Minutos |
|---|---|---|
| Aprobación humana | 0 de 15 | desconocido |
| CI | 0 de 15 | desconocido |
| Aceptación | 0 de 15 | desconocido |
| Cuota | 0 de 15 | desconocido |
| Total desde el aviso hasta la fusión, sin separar | 11 de 15 | 6522,4 |

El total mezcla CI, correcciones, conflictos, noche y aprobación: es una cota, no un ahorro. Ningún PR de la muestra es candidato por diff: todos los legibles tocan algo fuera de `docs/` o reservado; 4 PR sin commit fusionado localizado quedan sin diff.

En los fixtures sintéticos de los tests (no son histórico) se comprueban cada tipo de espera, el permiso vencido o revocado, el HEAD cambiado, la autoampliación y las rutas reservadas.

## Límites y siguiente paso

- `origen` es un texto: la PoC **no autentica** al propietario. Una activación real necesita un canal que el agente no pueda escribir, y su propio cambio reservado con revisión humana.
- **No hay productor**: hoy ningún componente escribe `checks`, `revision`, `aceptacion`, `ticket_propio`, `pr_propio` ni los instantes `*_utc` de cada espera.
- Para medir: guardar por PR el instante «todo en verde», el HEAD y los veredictos con su SHA.
- El alcance útil queda en documentación. Admitir código de producto exige una lista de rutas por proyecto, clasificada y aprobada por una persona, en otro ticket.
- Después, en otro ticket, separar de `despachador.py` las funciones de operación no sensibles, sin tocar la puerta ni sus guardarraíles.
- El criterio de ARQ-426 queda **no demostrado**; el permiso no se prorroga por ello.
