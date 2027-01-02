# Mapa de documentación

Cada documento tiene una sola responsabilidad. Si dos parecen decir lo mismo, manda el que figura como referencia.

## Según lo que buscas

| Perfil | Ruta recomendada |
|---|---|
| **Sin perfil técnico** | [README](../README.md#en-60-segundos) → [un caso real contado paso a paso](ejemplos/ARQ-249.md) |
| **Voy a usarla u operarla** | [Guía de usuario](../USER_GUIDE.md) → [Flujo de trabajo](flujo-de-trabajo.md) → [Despachador](despachador.md) |
| **Quiero evaluar su arquitectura** | [Arquitectura](arquitectura/README.md) → [Agentes y contexto](arquitectura/agentes-y-contexto.md) → [Motores y recuperación](arquitectura/motores-y-recuperacion.md) → [Costes](costes.md) |

## Conceptos

| Documento | Responde a |
|---|---|
| [Arquitectura](arquitectura/README.md) | Qué piezas hay, dónde están las fronteras y qué está implementado |
| [Agentes y contexto](arquitectura/agentes-y-contexto.md) | Quién hace qué y qué información recibe |
| [Motores y recuperación](arquitectura/motores-y-recuperacion.md) | Cómo se elige motor y qué pasa cuando falla |
| [Costes](costes.md) | En qué se va el gasto y qué lo reduce |
| [Flujo de trabajo](flujo-de-trabajo.md) | Del ticket a producción, con diagramas de secuencia y estados |
| [Buenas prácticas agénticas](buenas-practicas.md) | Qué reglas seguimos y de qué fuentes salen |

## Guías

| Documento | Para |
|---|---|
| [Adoptar en un proyecto](adoptar-en-un-proyecto.md) | Conectar un repo que ya existe |
| [Extender la factoría](arquitectura/extender.md) | Añadir un agente, un motor, una skill o un proyecto |
| [Publicación](publicacion.md) | Desplegar, relanzar y poner en marcha los secretos |
| [Preview por PR](preview.md) | Publicar una vista previa de cada PR |
| [Diagnóstico de la Oficina](diagnostico-oficina.md) | Distinguir una cola vacía de un bloqueo |
| [Supervisor operativo](supervisor-operativo.md) | Ociosidad, fiabilidad e I+D; telemetría en sombra, contrato, canario y límites |
| [Oficina en el Mac](oficina-mac.md) y [en el Dock](oficina-dock.md) | Tener el panel siempre a mano |
| [Evaluar la factoría](evaluar-factoria.md) | Medir un cambio del arnés con tickets dorados |

## Referencia

| Documento | Contiene |
|---|---|
| [Inventario](generado/inventario.md) | Agentes, motores, tallas, estados, skills y workflows (generado) |
| [Despachador](despachador.md) | Modo autónomo, variables, runtime, nube y validación |
| [Checklist común de revisión](checklist-revision.md) | Lo que comprueban el revisor interno y `revision-claude` |
| [Contrato de proyecto](config-proyecto.md) | Todos los campos de `config/proyecto.json` |
| [Importador Jira → GitHub](importador-jira-github.md) | Contrato, dry-run e identidad del importador privado |
| [Ritmo y presupuesto](ritmo-y-presupuesto.md) | Tallas, frenos, fórmulas y libro de gasto |
| [Traza por ticket](traza.md) | Etapas, esquema y reanudación |
| [Señales](senales.md) | Sentry y Search Console convertidas en tickets |
| [Seguridad](seguridad.md) y [privacidad en git](privacidad-git.md) | Puerta de `main`, revisión y datos personales |
| [Política de seguridad](politica-seguridad.md) | Severidad y plazos, qué es público, avisos y claves expuestas |
| [Sistema visual de la Oficina](sistema-visual.md) | Tokens, componentes y reglas del panel, con su [maqueta navegable](diseno/oficina-maqueta.html) |
| [Skills](skills.md) | Política y guardarraíles de skills de terceros |
| [Plantilla de spec](plantilla-spec.md) | Cómo se escribe un ticket construible |
| [RRSS](rrss.md) | Módulo opcional de redes sociales y plantilla del Worker `redaccion` |

## Decisiones y memoria

| Documento | Contiene |
|---|---|
| [ADR](adr) | Decisiones de arquitectura con sus alternativas |
| [Reconciliación por etapas](adr/ADR-412-reconciliacion-por-etapas.md) y [ficha de PoC](innovacion/poc/ARQ-412-reconciliacion.md) | Simulación de capacidad durante CI, revisión humana y publicación |
| [PoC de conflictos al integrar main](innovacion/poc/ARQ-377-conflictos.md) | Clasificación por ruta y resolución experimental con un remoto local |
| [Laboratorio de innovación](laboratorio-innovacion.md) | Cómo se prueba una idea antes de adoptarla, y su [registro de decisiones](innovacion/registro-decisiones.md) |
| [Lecciones](lecciones.md) | Qué enseñó cada ticket fallido |
| [Spike de modern-web-guidance](spike-modern-web-guidance.md) | Evaluación de esa skill |

## Sobre la propia documentación

[Documentación viva](documentacion-viva.md): qué se genera, qué se comprueba, la gramática visual y las obligaciones de quien cambia algo.
