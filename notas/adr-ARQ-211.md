# ADR ARQ-211: contrato de integración de la factoría con BOLO

**Estado:** aceptado para preparar ARQ-212 y BOLO-226.

## Contexto

La factoría ya configura BOLO en `config/proyecto.json` y construye un `Proyecto` con clave Jira, ruta, URL, comandos de verificación, publicación y autonomía. Lee `scripts/prompt-agente.md` y exige `VERSION`, un check CI `tests` y un camino de publicación. BOLO mantiene código, dominio, pruebas y despliegue. El acoplamiento directo actual es la configuración por proyecto, el protocolo de resultado JSON del prompt y los nombres de CI/publicación.

## Decisión y contrato

La factoría es propietaria de la orquestación, motores, agentes neutrales, políticas, Jira, worktrees y checkpoints temporales. BOLO es propietario de su código, dominio, datos, pruebas, marca, `VERSION` y CI/CD. La factoría consume la configuración por proyecto; BOLO no importa paquetes del motor ni necesita dependencias runtime de la factoría.

`config/proyecto.json` usa `schema_version: 1`. Si falta, se lee como v1 durante la transición; versiones desconocidas fallan antes de ejecutar. Cada proyecto expone `clave`, `repo` y, de forma opcional, `web`, `tests`, `checks`, `publicacion`, `en_actions`, `bloques`, `cloudflare` y políticas ya existentes. `tests` son comandos locales ejecutados sin shell; `checks` son contextos de GitHub requeridos, deben incluir `tests` y pueden sumar otros. Se esperan todos los configurados y los adicionales de la ruleset.

La factoría carga `MISSION.md` del producto si existe; hoy BOLO no lo tiene y se usa `docs/misiones/BOLO.md` de la factoría junto con `FACTORY_RULES.md`. La plantilla `scripts/prompt-agente.md` se carga desde BOLO durante la compatibilidad; su entrada son los campos documentados en `docs/config-proyecto.md` y su salida es el JSON de resultado existente. ARQ-212 podrá mover prompts, agentes y checkpoints a la factoría mediante adaptadores explícitos, sin cambiar el protocolo del ticket ni copiar agentes al producto. BOLO-226 podrá retirar duplicidades de instrucciones agénticas después de disponer de ese contrato.

## Propiedad y transición

| Elemento | Propietario tras ARQ-211 | Cambio previsto |
|---|---|---|
| Orquestación, agentes neutrales, motores y políticas | Factoría | ARQ-212 los externaliza; no residen en BOLO. |
| Jira, worktrees y estado temporal | Factoría | Checkpoints portables se definen en ARQ-212; nunca se versionan en BOLO. |
| Código, dominio, datos y pruebas de Bolómetro | BOLO | Se conservan. |
| `VERSION`, CI y publicación de Bolómetro | BOLO | Se conservan; la factoría solo consulta el contrato declarado y el CI. |
| Prompt y reglas específicas de dominio | BOLO durante transición | Separar instrucciones de dominio de roles neutrales; migrar solo estas últimas en ARQ-212/BOLO-226. |
| Configuración de integración (`schema_version`, `tests`, `checks`) | Factoría | Versión 1 conserva configuraciones legadas; rollback consiste en volver al lector v1 anterior y quitar campos opcionales, sin cambios en runtime del producto. |

## Alternativas descartadas

- Copiar `scripts/`, agentes o dependencias de la factoría a BOLO: duplica versiones y acopla el ciclo de release del producto.
- Cargar código ejecutable desde JSON o desde el repositorio producto: amplía permisos y hace que la configuración ejecute código arbitrario.
- Cambiar hoy prompts, CI o datos de BOLO: rebasa el contrato y solapa BOLO-226.

## Validación y reversión

La prueba de contrato debe cargar la configuración de ejemplo y la de BOLO, comprobar `schema_version`, ruta y comandos/checks efectivos, validar que una configuración antigua sin versión sigue cargando y que una versión desconocida se rechaza. Ejecutar `python3 -m pytest -q tests/test_config_proyecto.py` y `python3 -m pytest -q tests/test_despachador.py`. La reversión del esquema es inmediata: retirar `schema_version`/`checks` de los JSON y volver al lector anterior; el valor legado de checks es `tests`.
