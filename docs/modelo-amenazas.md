# Modelo de amenazas del despachador (ARQ-46)

Contexto: el texto de un ticket (resumen, descripción, comentarios, avisos externos) llega a un agente con permisos `auto` y el resultado puede fusionarse y publicarse sin revisión humana (autonomía 2 o 3). Este documento lista los riesgos, decide **corregir** o **asumir** y enumera los tickets de corrección a crear. Es un análisis del diseño actual; no cambia código.

## Lo que ya existe
- `entorno_agente` quita tokens de GitHub, Jira y Cloudflare (y cualquier `*_TOKEN`/`*_SECRET`) y vacía `GH_CONFIG_DIR` y el credential helper de git (ARQ-166).
- `--disallowedTools` bloquea `git push`, `gh`, `jira` y `wrangler` (capa extra, esquivable).
- La puerta de riesgo (`scripts/riesgo.py`) obliga a revisión humana en `.github/`, `scripts/`, secretos y dependencias; `tests` es obligatorio para fusionar.

## Riesgos y decisiones

| # | Riesgo | Decisión | Motivo |
|---|---|---|---|
| R1 | **Credenciales del Mac al alcance del agente**: el entorno está limpio, pero el agente corre como el usuario y puede leer `~/.config/jira`, claves SSH, `~/.aws`, ficheros de configuración de otras herramientas y llamar a `security find-generic-password` (llavero). `--disallowedTools` se esquiva (`git -C x push`, `env gh`, `curl` con un token leído de disco). | **Corregir** | Es el riesgo más alto: una inyección de prompt basta para leer y exfiltrar. Mitigar con sandbox del subproceso (p. ej. `sandbox-exec`/usuario de macOS sin acceso al HOME real, o permisos de lectura limitados al worktree) y denegar `Bash(security:*)`, `Bash(curl:*)`/`wget` y lecturas de `~/.ssh`, `~/.config`, `~/Library/Keychains`. |
| R2 | **Publicación involuntaria**: el resumen del ticket, los mensajes de commit, el cuerpo del PR y `notas/` acaban en un repo público. Un ticket de seguridad con detalles explotables se despacharía igual. | **Corregir** | Añadir una etiqueta `seguridad-privado` (o `confidencial`) que el despachador respete: no se despacha en autónomo, o se trabaja a mano, y título/cuerpo del PR y commits se generan sin copiar el texto del ticket. Además, filtrar secretos evidentes (patrones de token) del texto que sube al PR. |
| R3 | **Inyección de prompt** desde descripción, comentarios, nombres de rama o avisos externos (radar, RSS, dependabot). | **Corregir (parcial)** y asumir el resto | Ya se entrega como datos y se acota (hallazgos de revisión). Falta: envolver explícitamente el texto del ticket y los comentarios en un bloque «datos no fiables» en `prompt-agente.md`, y solo aceptar comentarios del autor/propietario autorizado. El riesgo residual (el modelo puede ser engañado) se asume, apoyado en R1, R5 y la puerta de riesgo. |
| R4 | **Logs subidos como artefacto** en el despachador en la nube (`logs-despachador`, retención 7 días): pueden contener salidas del agente, texto del ticket y rutas. Los artefactos de repos públicos son descargables por quien tenga acceso de lectura, y en repo público, por cualquiera con sesión de GitHub. | **Corregir** | Subir solo un resumen redactado (sin salida del agente ni texto del ticket), o no subir el artefacto salvo en fallo y con retención de 1 día; pasar por un filtro de secretos. Comprobar si el repo es público antes de subir. |
| R5 | **Auto-merge**: `revision-claude` y CodeQL son informativos y no frenan la fusión; solo `tests` es obligatorio (más lo que lea la ruleset). | **Corregir (parcial)** | `revision-claude` ya puede exigirse en la ruleset (ver `docs/seguridad.md`, «Puesta en marcha»): hacerlo y que el despachador falle si no figura en las reglas con autonomía ≥ 2. CodeQL: **asumir** como informativo (lento y con falsos positivos), pero el despachador debe avisar en el ticket si hay alertas nuevas de severidad alta en el PR. |
| R6 | **Cambios de riesgo medio fusionados solos** con autonomía 3 si el revisor es el único control y fue inducido por el propio diff. | **Asumir** | Cubierto por `riesgo.py` y la validación de aceptación; revisar con datos de uso antes de endurecer más. |
| R7 | **Dependencias y acciones de terceros** (Dependabot con auto-merge de parche/menor). | **Asumir** | Acciones fijadas por SHA y `cooldown` de 7 días ya mitigan; el riesgo restante es el de cualquier cadena de suministro. |

## Tickets de corrección a crear
El agente autónomo no puede crear tickets (no usa `jira`), así que los crea el orquestador a partir de esta lista, con talla propuesta:

1. **Seguridad 5: aislar el subproceso del agente de las credenciales del Mac** (R1) — sandbox, denegar `security`, `curl`/`wget` y rutas de credenciales.
2. **Seguridad 6: tickets confidenciales no se despachan ni publican detalles** (R2) — etiqueta, filtro de secretos en PR/commits.
3. **Seguridad 7: texto de tickets y comentarios como datos no fiables** (R3) — bloque delimitado en `prompt-agente.md`, comentarios solo de autores permitidos.
4. **Seguridad 8: logs del despachador en la nube sin datos sensibles** (R4) — redacción, retención mínima, solo en fallo.
5. **Seguridad 9: exigir `revision-claude` en la ruleset y avisar de alertas CodeQL** (R5).

Asumidos sin ticket: R6 y R7 (se revisan si cambian los datos de uso o el proveedor).
