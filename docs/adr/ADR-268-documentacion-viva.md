# ADR-268: Documentación viva con SVG animados y sin dependencias

## Contexto

El README era una lista de enlaces y la documentación contradecía al código en varios puntos: autonomía «declarativa», Nitro sin caducidad, Codex fuera de la Oficina o un agente con el token de Jira. Nada avisaba. Se quería además que la arquitectura se viera funcionando.

## Decisión

1. **SVG animados con CSS**, generados por `scripts/diagramas.py` con la biblioteca estándar.
2. **Inventario generado** desde el código y la configuración, comprobado byte a byte.
3. **Cifras desde una instantánea versionada** y agregada de `logs/consumo.jsonl`.
4. **Comprobación dentro del check `tests`**, sin workflow nuevo.
5. **Análisis de impacto que avisa** y admite justificar que no hay nada que documentar.

## Alternativas

- **GIF**: funciona en todas partes, pero no admite tema claro y oscuro, no respeta «reducir movimiento», pesa mucho más y exige herramientas de captura.
- **Solo Mermaid**: editable y nativo, pero no se anima ni permite una identidad propia. Se mantiene para secuencias, decisiones y ciclos.
- **Structurizr, MkDocs o Docusaurus**: buenas herramientas para un portal, pero añaden dependencias y un sitio que mantener.
- **Un agente que documente cada cambio**: gasta cuota en cada PR para algo que en su mayoría detecta una regla.
- **Impacto bloqueante**: obligaría a inventar cambios de texto para pasar el CI y frenaría al despachador.

## Consecuencias

- Cambiar un agente, un motor, una talla o un workflow exige ejecutar `generar`; el mensaje del test lo dice.
- El inventario no lista los scripts: se añaden casi a diario y provocarían conflictos entre ramas, que bloquean el despachador.
- La animación depende de que GitHub siga sirviendo los SVG sin quitarles el CSS. Si cambia, queda el dibujo completo y quieto.
- Los diagramas de componentes se mantienen a mano en código.
- Vuelta atrás: borrar los dos scripts, su test y `docs/assets`; el Markdown no depende de ellos.
