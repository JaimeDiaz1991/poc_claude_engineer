# Importador privado Jira → GitHub

`scripts/importar_jira_github.py` reconcilia el archivo exportado de Jira con trackers privados de GitHub.
Solo biblioteca estándar y sin IA. Decisiones: [ADR-392](adr/ADR-392-importador-jira-github.md).

```sh
python3 scripts/importar_jira_github.py --config <config.json> --origen <carpeta> --salida <carpeta> \
  [--fase abiertos|historico] [--referencias <refs.json>] [--sin-red] [--apply --confirmar-repo org/tracker]
```

Por defecto es **dry-run**: no escribe en GitHub ni toca el mapping. `--salida` debe estar fuera de cualquier
repositorio git: los datos reales nunca se descargan en un repo público. `--sin-red` no consulta GitHub
(destino «no verificado», sin detección de duplicados más allá del mapping).

Salida: 0 correcto; 1 recuentos o estados sin validar (no se aplica nada); 2 abortado.
Un fallo parcial se recupera repitiendo la misma orden.

## Configuración (externa al repo)

```json
{
  "sitio": "ejemplo.invalid",
  "proveedor_activo": "jira",
  "token_env": "IMPORTADOR_GITHUB_TOKEN",
  "pausa_escritura": 1.0,
  "proyectos": [{"clave": "ARQ", "repo_issues": "org/tracker", "repo_codigo": "org/codigo"}],
  "estados": {"En curso": "in_progress", "En revisión": "in_review"},
  "recuentos": {"total": 665, "materializar": 174, "archivados": 491, "proyectos": {
    "ARQ": {"total": 395, "done": 296, "todo": 92, "in_progress": 2, "in_review": 5},
    "BOLO": {"total": 270, "done": 197, "todo": 70, "in_progress": 0, "in_review": 3}}}
}
```

El inventario del ejemplo requiere declarar también el proyecto `BOLO` en `proyectos`.

## Origen (muestra sintética)

`manifest.json` lista todos los shards (`shards`, `files`, `archivos` o `parts`, con `file`, `path` o `name` y `sha256`;
o un objeto `nombre -> hash`). Hash ausente o distinto, shard sin listar, ruta externa o id/clave repetida abortan.

```json
{"shards": [{"file": "a.json.gz", "sha256": "<sha256 del .gz>"}]}
```

Cada shard es un array gzip:

```json
[{"id": "1", "key": "ARQ-1", "changelog": {"total": 0, "histories": []}, "fields": {
  "summary": "Ejemplo", "description": "<p>texto</p>",
  "status": {"name": "Por hacer", "statusCategory": {"key": "new"}},
  "priority": {"name": "High"}, "issuetype": {"name": "Tarea"}, "project": {"key": "ARQ"},
  "labels": [], "issuelinks": [{"type": {"name": "Blocks"}, "inwardIssue": {"key": "ARQ-2"}}],
  "comment": {"total": 0, "comments": []}, "customFields": {"Talla": {"id": "c1", "value": "M"}},
  "fixVersions": [], "created": "2026-01-01", "updated": "2026-01-02"}}]
```

`inwardIssue` en un enlace `Blocks` es quien bloquea al ticket.

## Qué se materializa

- Fase `abiertos`: tickets no terminados y, transitivamente, sus padres y bloqueantes. Los terminados se cierran.
- Fase `historico`: además, comentarios (autor y fecha originales como texto) y una sección «Relaciones» con `#n`.
- El resto de finalizados y el changelog quedan en el archivo de origen. No se crean comentarios de auditoría.

## Identidad y mapping

Cada issue empieza por `<!-- factory-work-item:v1 jira_id=... jira_key=... -->` y un bloque JSON de metadatos
(`schema_version`, `source`, `site`, `origin_id`, estado, jerarquía, enlaces, fechas, autoría, métricas, versiones).
Las issues existentes (no creadas por esta herramienta) no se reescriben, cierran ni comentan nunca. El sitio se compara por host exacto. Una issue propia reabierta por una persona no se vuelve a cerrar. Ante un POST sin respuesta se relista sin reenviar; si no aparece, se aborta y se repite la orden. El marcador en GitHub manda sobre el mapping, que se guarda por
repositorio en `mapping-org__tracker.json`:

```json
{"schema_version": 1, "repository": "org/tracker",
 "items": {"ARQ-1": {"number": 1, "url": "https://ejemplo.invalid/1", "state": "open"}}}
```

## Referencias históricas

`--referencias` recibe `{"prs": [{"branch": "...", "title": "...", "state": "open"}], "branches": [],
"worktrees": [{"path": "...", "branch": "..."}], "commits": [{"message": "..."}]}`. Las claves se reconocen
sin distinguir mayúsculas. No se ejecuta git ni se renombra nada.

La resolución queda en `plan.json`, en `referencias`: cada entrada conserva `tipo` y la `referencia` original
y añade sus `claves` (lista vacía si no contiene ninguna), cada una con su `destino`: `issue` (con `repo`,
`numero` y `url`), `pendiente` (se materializará), `archivado` (finalizado, sin issue) o `desconocida`.

## Informes

`plan.json` (recuentos y acción por clave) y `excepciones.jsonl` (`clave`, `codigo`, `fase`; sin contenido):
`estado_desconocido`, `recuento_distinto`, `recuentos_no_configurados`, `referencia_ausente`,
`marcador_duplicado`, `marcador_en_conflicto`, `titulo_sin_marcador`, `mapping_sin_marcador`, `sitio_distinto`,
`sitio_indeterminado`, `diferencia_titulo`, `diferencia_etiquetas`, `cuerpo_truncado`, `comentario_truncado`,
`comentarios_incompletos`, `comentarios_omitidos_existente`, `relacion_omitida`, `reabierta`, `referencia_multiple`, `referencia_clave_desconocida`,
`hecha_con_pr_abierto`.

## Permisos y límites

Token de acceso limitado a los trackers, con Metadata (lectura) e Issues (lectura y escritura), leído solo de
la variable de entorno. El preflight aborta si el repositorio no es privado, no tiene issues o no permite
escribir. Ante límites de peticiones se respeta `Retry-After` / `X-RateLimit-Reset` y hay un máximo de intentos.

## Antes de una aplicación real

`--apply` exige `--confirmar-repo` y que `proveedor_activo` sea `github` explícitamente. Quedan pendientes, fuera de esta
herramienta: un dry-run con los datos reales, comprobar el formato de los metadatos de las issues existentes
(sin sitio aparecerán como `sitio_indeterminado` y no se tocarán), importar el delta de Jira posterior al
rescate y garantizar que nada más escribe en Jira ni en el tracker durante el corte.

Para el archivo privado con `parts`, nombra la carpeta local como la del snapshot. El prefijo `migration/archive/<snapshot>/` se interpreta únicamente dentro de esa carpeta. Se validan hash, tamaño y recuentos declarados. En issues antiguas sin `site` se exige marcador y metadatos de identidad coincidentes, `source:jira` y un enlace de origen al ticket en el host configurado.
