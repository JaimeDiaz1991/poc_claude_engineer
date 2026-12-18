# Traza por ticket (ARQ-100)

Cada ticket tiene `LOGS/trazas/<CLAVE>.json`, escrito de forma atómica por `scripts/traza.py`.

## Etapas

`refinado → planificado → construyendo → validando → en_pr → desplegado`. Avanzan de una en una; repetir la
actual no hace nada; retroceder o saltar se rechaza. Un reintento completo reinicia la traza en `refinado`.

## Esquema

`schema_version`, `ticket`, `etapa`, `historial` (`[{etapa, ts}]`) y, si se conocen: `spec`, `plan`, `commits`,
`pr_url`, `checks`, `validacion`, `riesgo`, `despliegue`, `coste`, `retrospectiva`, `execution_id`.
Los textos se truncan; no se guardan secretos ni salidas crudas.

## Consulta

- `python3 scripts/traza.py ver CLAVE-N [--json]` (código 1 si no existe) y `python3 scripts/traza.py listar`.
- Oficina: `GET /traza/CLAVE-N.json` y el campo `etapa` del ticket en curso en `/estado.json`.
- El comentario final de Jira incluye la línea `Traza: python3 scripts/traza.py ver CLAVE-N`.

## Reanudación

Si el despachador se cae, la traza queda en la última etapa alcanzada. Al reintentar, una traza válida del mismo
ticket y no `desplegado` se conserva (no se reinicia) y el log dice «reanudando en la etapa X»; una traza nueva
o ya desplegada empieza en `refinado`. `_traza` no retrocede: si la etapa ya está superada, no hace nada.

Alcance real del salto: solo si la traza está en `en_pr` (con `pr_url` y la versión en `despliegue`) se omiten
agente, verificación y publicación y se va directo a `cerrar_en_jira`, sin duplicar PR ni coste. `en_pr` se
anota tras publicar (PR fusionado y desplegado). Si cae antes (`construyendo`, `validando`), el reintento repite
el trabajo desde el worktree, igual que antes; no se reutiliza lo construido.

## Paralelismo (pendiente)

Para varios bucles (uno por proyecto) falta: cerrojo por proyecto en lugar del global, presupuesto compartido
con reparto entre bucles y trazas/logs separados por bucle.
