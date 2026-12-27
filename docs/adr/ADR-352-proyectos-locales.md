# ADR-352: proyectos dados de alta en local, en `logs/`

## Contexto
La Oficina debe poder añadir un proyecto sin publicar versión. El runtime del despachador y la copia de la Oficina se
sobrescriben con cada tag, así que `config/proyecto.json` no sirve. Los dos procesos comparten la carpeta de `logs`,
donde ya viven otros ajustes locales (ADR-197). Sin `logs/proyectos`, o si no es válido, hoy se atienden todos.

## Decisión
- `logs/proyectos-locales.json` (no versionado, escritura atómica): `schema_version` y una lista de `clave`, `repo` (ruta
  absoluta) y `publicacion` (`auto` o `ninguna`). Cualquier otro campo invalida el fichero.
- `config_proyecto.cargar()` sigue leyendo solo la configuración versionada. Una función aparte añade los locales al
  final, marcados como `local`. Si la clave se repite, gana la versionada.
- La autonomía 1 y `fusion_automatica: false` las fija la lectura, no el fichero: editarlo no da más permisos.
- Un fichero roto se ignora entero, con aviso. No para la factoría ni se sobrescribe.
- **Un proyecto local solo se atiende si `logs/proyectos` lo nombra.** «Todos», por defecto o por fichero no válido,
  significa «todos los versionados».
- **El despachador nunca fusiona un PR de un proyecto local**, sea cual sea el motor o la vía, incluido el PR que solo sube
  `VERSION`. Lo impide `fusionar_con_puerta`, la única función del despachador que fusiona o activa el auto-merge.
- La Oficina no actúa sobre los tickets de un local sin marcar (409); la marca se lee en cada petición.
- Tras el alta, la Oficina se reinicia con el mecanismo que ya tiene, en vez de cambiar su configuración en memoria.

## Alternativas descartadas
- Escribir en `config/proyecto.json`: se pierde con el siguiente tag o ensucia un fichero versionado.
- Fijar la selección en `logs/proyectos` antes del alta: son dos escrituras con orden, y borrar o romper ese fichero
  activaría el proyecto nuevo.
- Un campo `activo` en el fichero local: habría dos sitios donde mirar qué se atiende.

## Consecuencias
- El alta es una sola escritura y no hay un instante en que se despache el proyecto sin marcarlo.
- Si el fichero local se rompe con un local marcado, su clave pasa a ser desconocida: `logs/proyectos` deja de ser válido
  y se atienden **todos** los versionados, también los que estaban desmarcados, hasta arreglar el fichero o guardar otra
  selección. Es la política de siempre con una selección no válida (ARQ-221); aquí no se cambia.
- Con `publicar.yml`, una persona fusiona dos PR por ticket: el del cambio y el de versión.
- El alta es de cada máquina: GitHub Actions, la documentación generada y los tests no la ven.
- Al pasar un proyecto local a `config/proyecto.json` deja de ser local y entra en «todos».
- Un runtime anterior a este cambio no conoce los locales: si `logs/proyectos` los nombra, lo da por no válido y atiende
  todos los versionados.
