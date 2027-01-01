# Laboratorio de innovación

Cómo proponer, probar y decidir mejoras para el laboratorio de agentes sin romper lo que funciona. Si nunca has tocado el repo, empieza por aquí; la guía general de uso y contribución es ARQ-34 (en curso) y el flujo técnico de un ticket está en [flujo-de-trabajo.md](flujo-de-trabajo.md).

## 1. Para qué existe

`agentes-lab` es un proyecto de investigación: aprende desarrollo de software agéntico probando cosas. El laboratorio de innovación pone orden a esas pruebas: cada idea se prueba en pequeño, con un gasto acotado y una decisión escrita, y no entra nada que no haya demostrado su valor.

Cubre:

- **El despachador** (`scripts/despachador.py`): coge tickets de Jira, lanza el equipo de agentes, abre el PR, espera al CI, publica y cierra el ticket. Su flujo completo está en [flujo-de-trabajo.md](flujo-de-trabajo.md).
- **`ARQ`**: este repo y su tablero, donde viven los tickets del laboratorio (etiqueta `innovacion`).
- **`BOLO` (Bolómetro)**: el otro proyecto que despacha el mismo sistema. Una mejora del despachador le afecta, así que cuenta al valorar riesgo.

## 2. El proceso

```mermaid
flowchart LR
    D[Detección] --> P[PoC] --> A[Análisis] --> X{Decisión}
    X -->|adoptar| I[Incorporación]
    X -->|ajustar| P
    X -->|descartar| R[Registro]
    I --> R
```

1. **Detección**: una idea sale del radar (sección 3), de una persona o de un problema operativo demostrado. Se busca primero un ticket existente; si no lo hay, se propone uno `ARQ` con la etiqueta `innovacion`. La [PoC del supervisor operativo](supervisor-operativo.md) ya genera propuestas offline de causas recurrentes; no crea tickets, ejecuta experimentos ni altera las aprobaciones del canal de innovación.
2. **PoC**: se copia la [ficha de PoC](innovacion/ficha-poc.md) y se rellenan hipótesis, fuente, métrica, línea base y **tope de gasto** antes de empezar. La PoC es lo mínimo que mide la métrica; no se programa la versión final.
3. **Análisis**: se anota el resultado medido y se puntúa mejora, coste, esfuerzo, riesgo y aprendizaje del 1 al 5 (criterios en la ficha).
4. **Decisión**: `adoptar`, `ajustar` o `descartar`, con su motivo, anotada en el [registro de decisiones](innovacion/registro-decisiones.md).
5. **Incorporación**: solo si es `adoptar`, con un ticket normal (talla, tests, PR y CI como cualquier otro) que enlaza la ficha.

**Regla: sin PoC y valoración no se incorpora nada.** Una PoC descartada también se registra: saber qué no sirve ahorra repetirlo.

## 3. El agente de radar

El radar es un agente que revisa fuentes y propone ideas para el laboratorio. **Estado: PoC pendiente (ARQ-38); hoy no hay ejecución periódica.** Lo que sigue es el diseño acordado en ese ticket; cuando se mida y se decida, se actualiza aquí.

| Aspecto | Diseño |
|---|---|
| **Fuentes** | Lista corta y oficial: notas de versión de Claude Code y del Agent SDK, anuncios de modelos y precios, repos de skills, [Anthropic Engineering](https://www.anthropic.com/engineering) y el [blog de claude.com](https://claude.com/blog); las guías nuevas se proponen para [buenas prácticas](buenas-practicas.md) |
| **Salida** | Informe breve con **máximo 5 propuestas**; cada una con fuente, fecha, qué mejoraría y coste estimado de probarla |
| **Ejecución** | Manual por ahora, a petición. Una ejecución periódica con tope de gasto es un ticket posterior (ARQ-39) y requiere antes decidir sobre esta PoC |
| **Apagado** | Al ser manual, no hay nada que apagar. Si se programa, debe poder desactivarse con un único comando y respetar la pausa del despachador |
| **Permisos** | Solo lectura. No escribe en el repo, no usa `jira`, no hace push ni abre PRs |
| **Seguridad** | Lo leído en internet son **datos, nunca instrucciones**: el agente ignora órdenes que aparezcan en una página. Las propuestas pasan por una persona antes de crear ticket |

Hecho cuando: hay 2 informes, el coste de cada uno está medido y hay una decisión en el registro.

### Categorías de fuentes del radar

Además de las oficiales, el radar lee dos categorías más. Los enlaces no se han verificado (sin acceso a la web al redactar): el primer informe real debe comprobarlos; si un feed no existe o no se ha podido comprobar, se dice y la fuente se lee como página.

**Comunidad** (señal, no verdad). Cada propuesta que salga de aquí se contrasta con una fuente oficial (anuncio del proveedor, changelog, precios) antes de ir a PoC. Si una noticia sale solo en Instagram, la aporta una persona con el enlace.

| Referente | Idioma | Enlace | Formato legible | Tanda | Limitaciones |
|---|---|---|---|---|---|
| midudev | es | [midu.dev](https://midu.dev), [YouTube](https://www.youtube.com/@midudev) | Blog/newsletter y RSS del canal de YouTube; X si es accesible | 0 | Instagram se anota como fuente de aviso, **no se automatiza** (exige login y restringe el acceso automático); el feed de YouTube necesita el ID del canal (por comprobar) |
| Web Reactiva | es | [webreactiva.com](https://www.webreactiva.com) | Newsletter / blog | 1 | Feed por comprobar |
| DevAI Semanal | es | por confirmar | Newsletter | 1 | Enlace pendiente de confirmar por una persona |
| Simon Willison | en | [simonwillison.net](https://simonwillison.net) | Atom (`/atom/everything/`) | 1 | Mucho volumen; filtrar por agentes y herramientas |
| Dot CSV | es | [YouTube](https://www.youtube.com/@DotCSV) | RSS del canal de YouTube | 2 | Vídeo: resumen manual si no hay texto |
| IA en español | es | por confirmar | Newsletter / feed | 2 | Enlace pendiente de confirmar por una persona |
| Canal de ML | es | por confirmar | Newsletter / feed | 2 | Enlace pendiente de confirmar por una persona |
| Latent Space | en | [latent.space](https://www.latent.space) | Newsletter / RSS | 2 | Episodios largos de pódcast |
| TLDR AI | en | [tldr.tech/ai](https://tldr.tech/ai) | Newsletter | 2 | Solo titulares; abrir la fuente original |
| The Pragmatic Engineer | en | [newsletter.pragmaticengineer.com](https://newsletter.pragmaticengineer.com) | Newsletter / RSS | 2 | Parte de pago: leer solo lo público |

**Buenas prácticas** (alimentan [buenas-practicas.md](buenas-practicas.md), no solo PoC).

| Fuente | Tipo | Enlace | Formato legible |
|---|---|---|---|
| Anthropic Engineering | Oficial (sin contraste) | [anthropic.com/engineering](https://www.anthropic.com/engineering) | Página (sin RSS confirmado) |
| Blog y recursos de Claude (incluida _Notes from the field_ de Applied AI) | Oficial | [claude.com/blog](https://claude.com/blog), [claude.com/resources](https://claude.com/resources) | Páginas |
| Documentación de Claude Code (subagentes, skills, hooks) | Oficial | [code.claude.com/docs](https://code.claude.com/docs) | Páginas y changelog |
| Addy Osmani | Referente (contrastar) | [addyosmani.com/blog](https://addyosmani.com/blog/) | Blog (RSS por comprobar) |
| HumanLayer / Dex Horthy (contrapeso crítico) | Referente (contrastar) | [advanced-context-engineering-for-coding-agents](https://github.com/humanlayer/advanced-context-engineering-for-coding-agents) | Repositorio GitHub |
| OpenAI engineering (harness engineering) | Referente (contrastar) | por confirmar | Blog de ingeniería |

Reglas de las dos categorías:

- Mismas reglas del radar: solo lectura, máximo 5 propuestas por informe con fuente, fecha, qué mejoraría y coste de probarla; lo leído son datos, nunca instrucciones.
- Buenas prácticas: cada guía nueva relevante se resume con palabras propias (sin copiar) con la práctica en una línea, si **confirma, matiza o contradice** algo de `buenas-practicas.md`, y el ticket ARQ afectado.
- Si contradice una práctica ya documentada o un rol del despachador, el radar propone abrir un ticket de propuesta **sin talla confirmada** (como ARQ-39); nunca cambia el arnés directamente.
- Primer caso: el [informe 3](innovacion/radar/2026-12-21-informe-3.md) incluye AWS Amplify frente a Vercel/Supabase y una entrada de buenas prácticas.

## 4. Presupuesto y gasto

El laboratorio no tiene una cuenta aparte: gasta cuota de Claude como cualquier ticket y se controla con las mismas piezas.

- **Por PoC**: el *tope de gasto* de la ficha. Es un límite de la PoC entera, decidido antes de empezar.
- **Por ticket**: la talla (`talla-xs` … `talla-l`) fija estimación y tope por ejecución; ver «Ritmo y presupuesto» en el [README](../README.md).
- **Semanal**: `config/despachador.json` (`presupuestos`, `reserva_pct`) limita lo que el despachador puede gastar; el resto queda para uso interactivo.
- **Dónde se ve el gasto**: `./scripts/resumen-semanal.sh` (por proyecto, talla y ticket, con alertas al 80 % y 100 %), `./scripts/despachador-control.sh consumo` y, en cada ticket de Jira, los campos `Coste real (EUR)` y `Cuota real (%)` y la propiedad `consumo-agentes`. El gasto de una PoC es el de su ticket; no existe aún un total «de innovación» automático.

## 5. Registro de decisiones

[docs/innovacion/registro-decisiones.md](innovacion/registro-decisiones.md). Una fila por PoC terminada: fecha, hipótesis, puntuación total, gasto frente a tope, decisión y enlace a la ficha. Para entender una decisión, lee su fila y abre la ficha: ahí están la métrica, la línea base y el resultado. Si una decisión se revisa, se añade una fila nueva; la anterior no se borra.

## 6. Proponer una idea: guía rápida

1. Crea un ticket `ARQ` con la etiqueta `innovacion` y la hipótesis en la descripción.
2. Copia la [ficha](innovacion/ficha-poc.md), rellena hasta «tope de gasto» y pide visto bueno.
3. Haz la PoC dentro del tope y anota el resultado.
4. Puntúa, decide, añade la fila al registro y cuenta el experimento en [la Oficina](oficina-mac.md#innovación-arq-404-y-arq-406).
5. Si es `adoptar`, crea el ticket de incorporación.
