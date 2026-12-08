# Plan CONV-30: control de presupuesto por ticket (tokens y euros)

## Objetivo
Que cada ticket de CONV y BOLO muestre en Jira su presupuesto y su coste real (EUR imputados, % de cuota semanal de Claude Pro y tokens), rellenado por el despachador y con el histórico de `logs/` recuperado.

## Lo que hay hoy (comprobado)
- `scripts/despachador.py` solo anota en `logs/consumo.jsonl` el coste en USD-eq, sin tokens.
- En `logs/` hay 158 logs de ejecución: 156 con JSON y 2 sin él. Ejemplo sin JSON: `BOLO-88-20261204-133446.log` (tareas en segundo plano detenidas).
- Unas 41 ejecuciones cortadas por límite tienen JSON y coste.
- Los tokens hay que sacarlos de `modelUsage`, sumando todos los modelos. `usage` se queda muy corto (en `BOLO-77-20261205-081643.log`, 1.713 tokens de salida frente a 7.666).
- Si el agente agota `TIEMPO_MAX_AGENTE`, `subprocess.run` lanza y no se llega a `anotar_consumo`.

## Decisiones de diseño
- **Módulo nuevo `scripts/costes.py`** con lógica pura (lectura de logs, conversión, fusión) y las llamadas a Jira con `api` inyectable. En `despachador.py` solo van los enganches, para no chocar con CONV-22, CONV-23 y CONV-29.
- **Parámetros** por variable de entorno, como `presupuesto_desde_env`, sin fichero de configuración (CONV-22):
  - `DESPACHADOR_PRO_EUR_MES` = 18
  - `DESPACHADOR_IVA` = 21
  - `DESPACHADOR_CAPACIDAD_SEMANAL` = 120
  - El presupuesto semanal sigue en `DESPACHADOR_PRESUPUESTO_SEMANA` = 35.
- **Fórmulas** (los factores se derivan, no se escriben a mano):
  - EUR/semana = mes × (1 + IVA) / (365,25 / 84). Da 5,009.
  - EUR por USD-eq = EUR/semana / capacidad. Da 0,04174.
  - % de cuota = USD-eq / capacidad × 100. Da 0,833 por USD-eq.
- **Registro por ticket en una propiedad de incidencia de Jira** (`consumo-agentes`): presupuesto congelado y una entrada por ejecución.
  - La clave de cada entrada es el nombre del log (`CLAVE-N-FECHA-HORA`).
  - Cada entrada guarda USD-eq, los cuatro tipos de tokens y el estado (`ok`, `error`, `limite`, `sin-dato`).
  - Los totales son la suma de las entradas. Así reintentar o repetir la recuperación no duplica, y se fusionan ejecuciones del Mac y de la nube.
  - No necesita campo personalizado: si los campos no existen, el dato no se pierde.
- **Presupuesto**: previsto = `coste_medio` y tope = `tope` de `TALLAS`. Se guarda una sola vez, junto con la talla y los factores de conversión usados. El real de ese ticket usa los mismos factores, para comparar en la misma unidad.
- **Campos numéricos de Jira**, localizados por nombre con `editmeta` (sin IDs en el repo):
  - `Presupuesto (EUR)`
  - `Coste real (EUR)`
  - `Cuota real (%)`
  - `Tokens` (suma de entrada, salida, lectura y creación de caché)

| Talla | Previsto | Tope |
|---|---|---|
| XS | 0,0104 EUR (0,21 %) | 0,0250 EUR (0,50 %) |
| S | 0,0230 EUR (0,46 %) | 0,0459 EUR (0,92 %) |
| M | 0,0376 EUR (0,75 %) | 0,0751 EUR (1,50 %) |
| L | 0,0668 EUR (1,33 %) | 0,1252 EUR (2,50 %) |

El presupuesto semanal del despachador (35 USD-eq) equivale a 1,46 EUR y al 29,2 % de la cuota.

## Pasos que requieren al usuario (manuales o con permiso)
- **M1.** Con permisos de administrador de Jira, crear (o confirmar) los 4 campos numéricos y añadirlos a las pantallas de edición y vista de CONV y BOLO.
  - Verificación: aparecen en `editmeta` de un ticket de cada proyecto.
- **M2.** Probar en un ticket que un valor como 0,0104 se ve con precisión suficiente. Si Jira lo redondea en pantalla, decidir antes de programar el paso 4 si se usan céntimos.
- **M3.** Evitar que el despachador de launchd ejecute código a medias: corre desde `~/agentes-lab`. Desarrollar en un worktree aparte o pararlo mientras tanto.
- **M4.** Tras fusionar, revisar la simulación de la recuperación (paso 7) y autorizar `--aplicar`, que escribe en unos 111 tickets.

M1 y M2 no bloquean el desarrollo ni los tests.

## Pasos
1. **Conversión** en `costes.py`: parámetros desde entorno (admite coma decimal; capacidad 0 o negativa da un error claro), USD-eq a EUR y a % de cuota.
   - Verificable: test con los valores base y con valores cambiados.
2. **Lectura de una ejecución**: de un log a `{id, usd, tokens, estado}`.
   - Coste de `total_cost_usd`; si falta, suma de `costUSD`.
   - Un log vacío, sin JSON o truncado queda como `sin-dato`, nunca como coste 0 válido.
   - No se copian `session_id`, `uuid` ni `result`.
3. **Registro**: fusionar entradas por id (una con datos gana a `sin-dato`), fijar el presupuesto solo si no existe y calcular totales.
4. **Jira**: leer y escribir la propiedad y rellenar los campos que existan.
   - Un 404 al leer la propiedad significa registro vacío. Cualquier otro error de lectura impide escribir, para no pisar el historial.
   - Si falta un campo o falla su escritura, se registra en el log y se sigue.
   - La función pública no lanza excepciones.
   - `Presupuesto (EUR)` se escribe desde el valor congelado y no se cambia si ya tiene valor.
5. **Enganche del presupuesto** en `main()`, después de `reclamar` y antes de `lanzar_agente`.
6. **Enganche del real** en el `finally` de `main()`, si existe `log_agente`.
   - Cubre éxito, fallo, publicación fallida, límite de uso y tiempo agotado.
   - No añade comentarios en el caso de límite de uso.
   - Va en `main()` y no en `lanzar_agente`: los tests actuales de `lanzar_agente` no simulan `api` y podrían acabar usando la red.
   - Añadir además EUR y % al comentario de resultado que ya existe.
7. **Recuperación del histórico**: `scripts/recuperar_costes.py`.
   - Por defecto solo simula y no usa la red: tabla por ticket con ejecuciones, `sin-dato`, USD-eq, EUR, % y tokens.
   - Con `--aplicar` escribe usando el mismo código del paso 4. Con `--logs DIR` admite artefactos de la nube descargados.
   - Solo lee `CLAVE-N-FECHA-HORA.log`. No suma `consumo.jsonl`, que repite ejecuciones que ya están en los logs.
   - No inventa presupuesto para tickets antiguos.
   - Verificable: la simulación sobre `logs/` cuadra en número de ejecuciones y ejecutar dos veces da lo mismo.
8. **README**: parámetros, fórmulas, campos, recuperación y limitaciones. Pasar toda la suite con `python3 -m pytest -q`.

## Tests (`tests/test_costes.py`, sin red, con logs sintéticos)
- Conversión: 0,04174 EUR y 0,833 % por USD-eq; variables de entorno; tabla de tallas.
- Lectura: varios modelos, límite de uso, error, log solo con texto, JSON truncado, aviso antes del JSON.
- Registro: sin duplicados; suma de ejecuciones fallidas y cortadas; unión de nube y local; el presupuesto no cambia aunque cambien la talla o los factores.
- Jira simulado: campos presentes, ausentes o parciales; PUT con 400; GET con 404 frente a 500; ninguna excepción sale.
- `main()` con todo simulado: el presupuesto se fija antes del agente; el real se registra en éxito, error, límite y tiempo agotado; un fallo de costes no cambia el resultado del ticket.
- Recuperación: simulación sin llamadas a `api`, `--aplicar` repetible e ignora `resultado.json`, `.patch` y `despachador.log`.
- Los tests existentes siguen pasando, incluido el de que no haya correos en el repo.

## Limitaciones (documentarlas)
- No cuentan la revisión de PRs en GitHub Actions ni las sesiones interactivas.
- Las ejecuciones en la nube anteriores a este cambio solo se recuperan si se conserva el artefacto (7 días).
- Las ejecuciones `sin-dato` hacen que el coste real sea un mínimo.
- Los EUR son imputados (reparto de la cuota fija), no un gasto adicional.
- La capacidad de 120 USD-eq (rango 110-130) no está contrastada: los EUR y % pueden desviarse en torno a un 10 %.

## Riesgos y dudas abiertas
1. ¿Basta con `Presupuesto (EUR)` = previsto, o se quiere un quinto campo `Tope (EUR)`? Propuesta: el tope queda en la propiedad y en el comentario.
2. El tope es por ejecución y el real suma todas, así que un ticket reintentado puede superarlo sin que sea un error.
3. ¿`Tokens` como total único? La lectura de caché domina la cifra. El desglose queda en la propiedad.
4. ¿Dejar vacío el presupuesto de los tickets históricos? Propuesta: sí. Muchos son anteriores a las tallas y no se fijó antes de empezar.
5. Si se cambian los factores, los tickets ya presupuestados conservan los suyos. Confirmar que se prefiere así.
6. Escribir campos en tickets finalizados puede estar impedido por el flujo o generar notificaciones. Probar con un ticket antes de aplicar todo.
7. La propiedad tiene un límite de tamaño (32 KB), suficiente para más de 100 ejecuciones por ticket con entradas compactas.

## Fuera de alcance
Calibración de tallas (CONV-23), informe y alertas (CONV-29), configuración en fichero (CONV-22) y desglose por rol de agente. No se cambian `TALLAS`, `cabe` ni el formato de `consumo.jsonl`.
