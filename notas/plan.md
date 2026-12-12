# ARQ-27: modelo, esfuerzo y control de contexto por talla y rol

## Objetivo
Leer de `config/despachador.json` el modelo, esfuerzo, turnos y topes de contexto por talla y rol, sin cambiar el comportamiento por defecto, y medir antes y después.

## Adoptar / extender / construir
Extender `config_despachador.py` y `despachador.py`, y usar las opciones nativas de la CLI. `context-budget` de ECC no se vendoriza (ARQ-15): solo un medidor propio y pequeño.

## Estado actual
- `TALLAS` (despachador.py:236) tiene el tope y el coste medio; `MODELO_AGENTE` y la clave `modelo` son globales (sonnet).
- El comando `claude -p` (despachador.py:2287) no pasa esfuerzo ni turnos.
- Ni planificador, ni programador, ni revisor declaran `model:`.
- Skills (líneas de SKILL.md): search-first 185, python-testing 827, security-review 513, accessibility 164, modern-web-guidance 83.

## Pasos
1. Verificar con `claude --help` y la documentación local de la CLI: `--effort` (valores), `--max-turns` (puede no salir en la ayuda), `--agents` (¿admite `model`, `effort`, `maxTurns`?) y si el frontmatter admite esas claves. Anotar el resultado; si algo no existe, no inventarlo.
2. `config_despachador.py`: clave nueva y opcional `tallas`, con esta forma:
   `{"xs": {"turnos": null, "contexto": {"max_skills": null, "max_tokens": null}, "roles": {"principal": {"modelo": null, "esfuerzo": null}, "planificador": {}, "programador": {}, "revisor": {}}}}`
   `null` o ausente significa lo de hoy (modelo global, sin flag). Validar claves, tallas, roles, enteros positivos y modelos con `MODELOS` (Opus rechazado en todos los roles).
3. `despachador.py`: resolver (talla, rol) y añadir `--effort` y `--max-turns` solo si hay valor. `principal` es la sesión de `claude -p` (en XS es la única). Aplicarlo también a las correcciones. opencode no cambia.
4. Subagentes: pasar modelo y esfuerzo con `--agents` (JSON generado desde los `.md`), solo para los roles configurados. Leer los `.md` antes de lanzar el agente y guardar la copia en `t`, como `plantilla_hallazgos`.
5. Turnos agotados (`error_max_turns`): error claro en el comentario de bloqueo. Guardar en el registro de consumo `turnos` (`num_turns`), `modelo`, `esfuerzo` y coste por modelo (`modelUsage`).
6. Contexto: función o `scripts/medir_contexto.py` que estime tokens (caracteres/4) de CLAUDE.md, prompt-agente.md, cada agente y cada SKILL.md, con la suma por rol. Con topes configurados, `normas_de_consumo` los indica al agente y el medidor avisa si se superan. Es una norma, no un bloqueo real: documentarlo.
7. Normas de consumo: ya piden leer solo lo necesario y no repetir lecturas. Cambiar el texto solo si los datos lo justifican; añadir nada más que los topes cuando existan.
8. Tabla en `docs/innovacion/ARQ-27-medicion.md` y explicación breve en el README. Registrar la clave en `config/despachador.json` sin valores que cambien nada.

## Medición (columna "después" pendiente)
- Antes: `python3 scripts/despachador.py --consumo`, más los registros de consumo y los veredictos de los últimos tickets por talla. El programador rellena solo lo que pueda leer; el resto queda "sin dato".
- Columnas: talla, n, coste medio, % del tope, turnos, rondas de revisor, % aprobados a la primera, bloqueos, tokens de instrucciones.
- Después: un solo cambio cada vez, en 3-5 tickets de la misma talla. Se adopta si baja el coste sin más rondas ni bloqueos; si no, se revierte. Decisión en `registro-decisiones.md`.
- Primer candidato: haiku en XS. No activarlo sin datos.

## Tests
- `test_config.py`: sin `tallas` todo queda igual; valores válidos; rechazo de Opus, talla, rol o clave desconocidos y números no positivos.
- `test_despachador.py`: con la config por defecto el comando es idéntico al actual; con valores aparecen los flags y `--agents`; las correcciones los usan; el registro guarda `turnos`; `error_max_turns` da un mensaje claro.
- `test_normas_prompt.py`: los topes solo salen si están configurados.
- Medidor: cuenta sobre ficheros temporales.
- `python3 -m pytest -q` en verde.

## Riesgos y dudas
- `--agents` pisa la definición del proyecto: debe conservar `description`, `tools` y el cuerpo. En BOLO se leen sus propios `.md`.
- `--max-turns` puede contar solo la sesión principal, no los subagentes: verificarlo.
- Un tope de turnos bajo corta trabajo ya pagado. Por eso el valor inicial es `null`; el criterio "topes desde configuración" se cumple con el mecanismo, y los números se fijan tras medir (duda para el usuario si espera valores ya activos).
- Los nombres `claude-haiku-*` y el soporte de esfuerzo en haiku hay que comprobarlos.
