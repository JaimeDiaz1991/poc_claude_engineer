# Traza por ticket (ARQ-100)

Cada ticket tiene `LOGS/trazas/<CLAVE>.json`, escrito de forma atómica por `scripts/traza.py`.

## Etapas

`refinado → planificado → construyendo → validando → en_pr → desplegado`. Avanzan de una en una; repetir la
actual no hace nada; retroceder o saltar se rechaza. Un reintento completo reinicia la traza en `refinado`.
Un PR que espera a una persona queda en `en_pr` con `pr_url` y sin `despliegue`.

## Esquema

`schema_version`, `ticket`, `etapa`, `historial` (`[{etapa, ts}]`) y, si se conocen: `spec`, `plan`, `commits`,
`pr_url`, `checks`, `validacion`, `riesgo`, `despliegue`, `coste`, `retrospectiva`, `execution_id`.
Los textos se truncan; no se guardan secretos ni salidas crudas.

## Consulta

- `python3 scripts/traza.py ver CLAVE-N [--json]` (código 1 si no existe) y `python3 scripts/traza.py listar`.
- Oficina: `GET /traza/CLAVE-N.json` y el campo `etapa` del ticket en curso en `/estado.json`.
- Oficina: el campo `flujo` de `/estado.json` (ARQ-150) da, por cada ticket en curso o en
  revisión (sin traza legible, con `fase` nula), `clave`, `fase`, `segundos` en la fase, `nivel` (verde; ámbar desde 30 min;
  rojo desde 60), `espera` (`checks`, `revision`, `fusion`, `publicacion`, `limite` si hay límite de uso y
  falta trabajo del agente, `persona` si está bloqueado), `pr_url`, `revision`, `vuelta` (nº de reviews con cambios pedidos) y `vueltas_max`. Se ve en el panel «Flujo de cada ticket».
- El comentario final de Jira incluye la línea `Traza: python3 scripts/traza.py ver CLAVE-N`.

## Reanudación

Si el despachador se cae, la traza queda en la última etapa alcanzada. El ticket sigue «En curso» hasta que el
recolector lo devuelve a «Por hacer» con `bloqueado` (3 h); al quitar la etiqueta, el reintento mira la traza.
Si no puede reutilizar el trabajo, la traza vuelve a `refinado`.

Alcance real del salto:
- `en_pr` (con `pr_url` y la versión en `despliegue`): se omiten agente, verificación y publicación y se va directo
  a `cerrar_en_jira`, sin duplicar PR ni coste.
- `construyendo` o `validando`: si el worktree sigue ahí (la caída impidió limpiarlo) y el resultado del agente es
  `ok` con plan, se reutiliza: no se relanza el agente, pero la verificación se repite siempre. Si la rama ya
  está en origin se bloquea con aviso, como siempre. Sin worktree o resultado válido, se repite el trabajo.
- Con un registro de checkpoints incompleto (`ejecuciones/<CLAVE>/incompleta.json`) nunca se reutiliza el resultado:
  el revisor no llegó a aprobar. Lo retoma el agente desde la última fase confirmada.
- Tras reiniciar el Mac, los worktrees (en `/tmp`) ya no existen: se repite el trabajo.
- Si se devuelve a «Por hacer» un ticket que quedó en `en_pr` con `despliegue`, solo se cierra en Jira. Para pedir
  más trabajo sobre él, abre otro ticket o borra antes su traza.

## Qué rellena el despachador

`spec` (descripción del ticket) al iniciar; `plan` y `commits` tras el agente; `checks` al validar; `validacion`,
`riesgo`, `coste` y `commits` al abrir el PR; `pr_url` y `despliegue`; `retrospectiva` si el ticket falla.

## Paralelismo (base preparada)

`scripts/bucles.py` aporta el cerrojo por proyecto (`tomar_cerrojo`), el reparto del presupuesto compartido
(`repartir_presupuesto`) y el log separado por bucle (`ruta_log`). El despachador aún usa su cerrojo global:
el cambio a un bucle por proyecto queda como siguiente paso.
