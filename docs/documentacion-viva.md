# Documentación viva

La documentación cambia con el código, en el mismo PR. Aquí está qué se genera, qué se comprueba y qué debe hacer quien cambia algo, sea persona o agente, con cualquier motor.

```mermaid
flowchart TB
    c["Cambio en la rama"] --> i["impacto<br/>diff contra las áreas"]
    i -->|"área afectada"| e(["Revisar la explicación"])
    i -->|"sin impacto"| k
    c --> g["generar<br/>SVG e inventario"]
    e --> k{"comprobar<br/>en el check tests"}
    g --> k
    k -->|"al día"| pr["Mismo PR"]
    k -->|"desfasado o enlace roto"| c
```

Solo «revisar la explicación» puede necesitar IA. El resto son reglas deterministas y no gasta tokens.

## Órdenes

| Orden | Qué hace |
|---|---|
| `python3 scripts/documentacion.py generar` | Reescribe solo los diagramas y el inventario que hayan cambiado |
| `python3 scripts/documentacion.py comprobar` | Lo mismo que exige el CI |
| `python3 scripts/documentacion.py impacto` | Qué documentos hay que revisar según el diff con `origin/main` |
| `python3 scripts/documentacion.py vista` | El README en HTML, renderizado por la API de GitHub (`gh`) |
| `python3 scripts/documentacion.py consumo` | Refresca la instantánea de costes desde `logs/`, solo en local |

No hay Makefile ni dependencias: el repo ya funciona con scripts de Python y el CI ya los prueba.

## Obligaciones al cambiar algo

Antes de dar un trabajo por terminado:

1. Ejecuta `impacto`. Por cada área en `REVISAR`, abre el documento y pregúntate si sigue siendo cierto.
2. Si no lo es, corrígelo en el mismo PR. Un contrato, una opción de configuración o un comportamiento nuevos se explican donde se consultan.
3. Una decisión cara de revertir lleva un [ADR](adr).
4. Ejecuta `generar`.
5. Si no hace falta cambiar nada, dilo en un commit: `Docs: no aplica — <motivo>`.

Las áreas y sus documentos están en `IMPACTO`, dentro de [`scripts/documentacion.py`](../scripts/documentacion.py). Es el único mapa: si añades un documento de referencia, añádelo ahí.

El área «supervisor operativo» enlaza las fuentes de diagnóstico, ritmo, métricas y recuperación con el [contrato y canario del supervisor](supervisor-operativo.md) y sus guías de operación, arquitectura e I+D. La telemetría en sombra no actúa y no se representa como componente desplegado en el SVG generado.

## Qué se genera y qué se escribe

| | Generado, no se edita | Escrito a mano |
|---|---|---|
| **Qué** | `docs/assets/*.svg`, `docs/generado/inventario.md`, `docs/datos/consumo.json` | Todo lo demás |
| **Sale de** | Contratos, tallas, agentes, workflows, configuración y registros de consumo | Alguien que entiende el porqué |
| **Se queda viejo cuando** | Nunca sin que falle el CI | Cambia el significado de algo: lo señala `impacto`, lo decide quien revisa |

Los diagramas de componentes son un dibujo hecho a mano en código: el generador toma de las fuentes los motores, tallas e importes, y el orden `motores_auto` de la configuración para indicar si Codex se prefiere en Auto, pero **una pieza nueva del núcleo hay que añadirla en [`diagramas.py`](../scripts/diagramas.py)**.

La instantánea de consumo se actualiza cuando interesa publicar cifras nuevas. Al hacerlo, el test señala qué números del texto han cambiado.

## Qué comprueba el CI

`tests/test_documentacion.py`, dentro del check `tests` que ya era obligatorio. Tarda alrededor de un segundo.

- Lo generado coincide, byte a byte, con sus fuentes.
- Enlaces y anclas internos válidos; todo documento figura en el [índice](README.md).
- Imágenes con texto alternativo; Mermaid de un tipo admitido; bloques de código cerrados.
- SVG sin código activo ni referencias externas, con soporte de «reducir movimiento» y dentro de su presupuesto (40 kB cada uno, 400 kB en total).
- Sin tokens ni rutas personales.
- Las cifras de [costes](costes.md) y del [caso real](ejemplos/ARQ-249.md) coinciden con la instantánea.

`impacto` es un aviso para orientar la revisión del significado. Los enlaces externos y la sintaxis interna de Mermaid quedan fuera de la comprobación automática. Para Mermaid, revisa cómo se muestra la rama en GitHub.

El [inventario operativo](generado/inventario.md#preferencia-en-auto) deriva tres hechos de sus fuentes: el orden por defecto en Auto desde la configuración versionada, y el máximo de tickets y el tiempo para encadenarlos desde las constantes del despachador. `comprobar` detecta el inventario desfasado en CI. Las pruebas mutan cada fuente en memoria y verifican que el inventario anterior queda marcado para regenerar. El alcance es el contrato generado en el repositorio. La prosa, los ADR históricos y la configuración efectiva del runtime se contrastan en revisión.

## Gramática visual

Cada pieza se reconoce por su forma y su rótulo, además del color.

| Significado | En los SVG | En Mermaid |
|---|---|---|
| Orquestador o panel | Doble borde | `[[ ]]` |
| Agente o llamada a un modelo | Bordes muy redondeados, azul | `([ ])` |
| Persona | Bordes muy redondeados, violeta | `([ ])` con su nombre |
| Motor de IA | Rectángulo de esquinas vivas, naranja | `{{ }}` |
| Registro o almacenamiento | Cilindro | `[( )]` |
| Puerta, validación o decisión | Esquinas cortadas, verde | `{ }` |
| Sistema externo | Borde discontinuo | `[/ /]` |
| Control | Línea continua | `-->` |
| Información | Línea discontinua | `-.->` |
| Ejecución en curso | Halo en la pieza y testigo que viaja | — |
| Coste | Barra acumulada, siempre con su cifra | Texto en la pieza |

### Cómo se mueven

GitHub elimina JavaScript y estilos del Markdown, pero un SVG incluido como imagen conserva su CSS y se anima en el navegador. Por eso los diagramas son SVG con `@keyframes`: pesan unos 20 kB, se leen a cualquier tamaño y tienen versión clara y oscura mediante `<picture>`.

- **El dibujo sin animar ya está completo.** La animación solo lo recorre, así que quien pide «reducir movimiento» ve el diagrama entero.
- `<picture>` sigue el tema del sistema. Cada SVG lleva su propio fondo, así que se lee igual si el tema elegido en GitHub es el contrario.
- Cada animación tiene su gemelo `*-estatico-*.svg`.
- Al abrir el fichero SVG directamente en GitHub puede verse quieto: su visor no garantiza las animaciones.

## A quién pertenece cada documento

La documentación de la factoría se queda en la factoría. Los proyectos consumidores solo reciben lo que forma parte del [contrato](config-proyecto.md): ni prompts, ni catálogos de agentes, ni esta herramienta. Si un producto necesita explicar algo de la factoría, lo enlaza.

## ¿Un portal?

Todavía no. El Markdown se lee en GitHub, la [Oficina](despachador.md) ya muestra datos en vivo, y mantener un sitio aparte no resuelve ningún problema que tengamos. Tendría sentido si hiciera falta filtrar trazas o comparar ejecuciones sin estar en la máquina de la factoría. Como todo es Markdown estándar con enlaces relativos, migrar a MkDocs no exigiría reescribirlo. La decisión está en [ADR-268](adr/ADR-268-documentacion-viva.md).
