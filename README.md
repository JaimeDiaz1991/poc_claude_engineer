<h1 align="center">Laboratorio de agentes</h1>

<p align="center">
  <strong>Una factoría de software agéntica: entra un ticket de Jira, sale una versión publicada.</strong><br>
  Planificada, programada, revisada y validada por agentes de IA, con puertas que ningún agente puede saltarse.
</p>

<p align="center">
  <a href="https://github.com/JaimeDiaz1991/poc_claude_engineer/actions/workflows/ci.yml"><img alt="Estado de los tests en main" src="https://github.com/JaimeDiaz1991/poc_claude_engineer/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/JaimeDiaz1991/poc_claude_engineer/releases"><img alt="Última versión publicada" src="https://img.shields.io/github/v/release/JaimeDiaz1991/poc_claude_engineer?label=versi%C3%B3n&color=4b44a8"></a>
</p>

<p align="center">
  <a href="#en-60-segundos">En 60 segundos</a> ·
  <a href="#arquitectura">Arquitectura</a> ·
  <a href="#motores">Motores</a> ·
  <a href="#cuánto-cuesta">Coste</a> ·
  <a href="#inicio-rápido">Inicio rápido</a> ·
  <a href="docs/README.md">Documentación</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/viaje-oscuro.svg">
  <img alt="Animación: el ticket ARQ-249 pasa por despachador, plan, implementación y revisión; la validación falla, se corrige, y acaba en PR, fusión por una persona y publicación. Coste acumulado: 1,11 $eq." src="docs/assets/viaje-claro.svg" width="100%">
</picture>

<p align="center"><sub>
  Ejecución real, no una maqueta: <a href="docs/ejemplos/ARQ-249.md">así fue ARQ-249, paso a paso</a> ·
  <a href="docs/assets/viaje-estatico-claro.svg">versión estática</a>
</sub></p>

## En 60 segundos

| Pregunta | Respuesta |
|---|---|
| **Qué problema resuelve** | Convertir una petición en software probado exige muchos pasos repetitivos. La factoría los hace sola y deja rastro de cada uno. |
| **Qué pones tú** | Un ticket que diga qué quieres y cómo se sabrá que está bien. |
| **Qué hace la IA** | Planifica, escribe el código y sus tests, y revisa. Otro agente que no ha visto ese trabajo comprueba el resultado contra lo que pediste. |
| **Qué hace un programa normal** | Elegir el ticket, controlar el gasto, ejecutar los tests, fusionar y publicar. Esas decisiones no se le dejan a la IA. |
| **Cuándo intervienes** | Al pedir, y cuando el cambio es delicado: los de riesgo alto [los fusiona una persona](FACTORY_RULES.md#puerta-de-revisión-por-riesgo). |
| **Qué obtienes** | Un pull request con sus tests y, al fusionarse, una versión publicada. El ticket se cierra solo, salvo que lo haya fusionado una persona. |

## Arquitectura

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/arquitectura-oscuro.svg">
  <img alt="Arquitectura: Jira alimenta la selección del núcleo, que llama a Claude, opencode o Codex mediante un contrato común; el código vive en el repo del producto, pasa validación, PR con CI y puerta de riesgo, y se publica." src="docs/assets/arquitectura-claro.svg" width="100%">
</picture>

Tres ideas sostienen el diseño:

- **Operaciones y rendimiento (PoC).** El [supervisor operativo](docs/supervisor-operativo.md) mide en sombra la capacidad del despachador para detectar ociosidad y fallos recurrentes y orientar I+D; no actúa y su canario está pendiente.
- **El orquestador es determinista.** [`despachador.py`](scripts/despachador.py) decide y publica; el modelo solo trabaja dentro de un worktree, sin los tokens de Jira, GitHub ni Cloudflare en su entorno.
- **Quien construye no se aprueba.** Un validador independiente prueba los criterios de aceptación sobre una copia limpia, sin ver el plan ni el historial. La vía automática de opencode [aún no tiene esta puerta ni la de riesgo](docs/arquitectura/motores-y-recuperacion.md#límites-conocidos).
- **El motor es una pieza.** Claude, opencode y Codex cumplen el [mismo contrato](docs/arquitectura/motores-y-recuperacion.md).

Un [vigía de atascos](docs/despachador.md#vigía-de-atascos-arq-130-y-arq-131) sin IA revisa los bloqueos entre tickets: pone la etiqueta `atasco` a los que forman un ciclo (no se despachan) y `python3 scripts/despachador.py --atascos` muestra el diagnóstico sin escribir nada.

Para profundizar: [componentes y fronteras](docs/arquitectura/README.md) · [agentes y contexto](docs/arquitectura/agentes-y-contexto.md) · [motores y recuperación](docs/arquitectura/motores-y-recuperacion.md) · [cómo extenderla](docs/arquitectura/extender.md)

## Motores

| Motor | Estado | Dónde corre | Para qué se usa |
|---|---|---|---|
| **Claude Code** | Implementado, selección explícita o alternativa en auto | Suscripción | Todas las tallas |
| **opencode + Ollama** | Implementado | Tu máquina, sin cuota | Tallas XS y S |
| **Codex** | Experimental, preferido en auto con cuota verificable | Suscripción | Tope propio de 0,30 $ por ejecución |

**Modo Auto (ARQ-355):** elige Codex antes de Claude y opencode, si pasan el preflight y sus ventanas de cuota de 5 h y semanal dejan margen según las reservas. Si falta un dato de cuota, prueba la siguiente alternativa; un veto a Claude sigue siendo vinculante. Actívalo desde la Oficina o con `./scripts/despachador-control.sh motor auto`.

Si Claude agota su cuota, el ticket **vuelve a la cola y, si el agente estaba a medias, se retoma tras el reinicio desde la última fase confirmada**. Solo cambia de motor a medias si una persona lo ha marcado para ello; **no hay un relevo general entre los tres motores**: [qué ocurre exactamente](docs/arquitectura/motores-y-recuperacion.md#cuando-se-agota-la-cuota).

## Cuánto cuesta

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/coste-tallas-oscuro.svg">
  <img alt="Coste por ejecución según la talla del ticket, con mediana, mitad central y tope. Los valores están en la tabla de docs/costes.md." src="docs/assets/coste-tallas-claro.svg" width="100%">
</picture>

Datos del propio laboratorio, fallos incluidos. **`$eq` mide cuánta cuota de la suscripción consume una ejecución; no es una factura.** Cada ticket lleva una talla que fija su tope, y hay límites por día, por ventana de 5 horas y por semana. [En qué se va el gasto y cómo reducirlo](docs/costes.md).

## Inicio rápido

Necesitas Python 3.11 o superior, Git, `gh`, [jira-cli](https://github.com/ankitpokhrel/jira-cli) y el motor elegido, ya autenticados (Codex o Claude Code; opencode usa Ollama local). El doctor de instalación comprueba Claude; `--simular` con Auto comprueba también el preflight y la cuota de Codex.

```sh
git clone https://github.com/JaimeDiaz1991/poc_claude_engineer.git && cd poc_claude_engineer
python3 -m pip install -r requirements-dev.txt

# 1. Conecta tu Jira y tu repo (no sobrescribe nada; imprime los pasos manuales que falten)
python3 scripts/init-proyecto.py --sitio https://tu-sitio.atlassian.net --clave ABC --repo ../mi-repo \
  --reemplazar --publicacion ninguna --test "python3 -m pytest -q"

# 2. Comprueba qué falta (solo lectura)
python3 scripts/doctor.py --clave ABC

# 3. Crea un ticket con talla y criterios de aceptación
jira issue create --no-input -tTask -p ABC -l talla-xs -s "Mi primer ticket" \
  -b "HECHO CUANDO: el README explica cómo ejecutar los tests"

# 4. Prioriza Codex por cuota en modo auto; mira qué haría y, si te convence, lánzalo
DESPACHADOR_MOTOR=auto python3 scripts/despachador.py --simular
DESPACHADOR_MOTOR=auto python3 scripts/despachador.py
```

¿Tu repo ya tiene CI y despliegue? Sigue [Adoptar en un proyecto existente](docs/adoptar-en-un-proyecto.md). Para que trabaje solo cada 10 minutos en macOS en modo auto: `./scripts/despachador-control.sh motor auto` y `./scripts/despachador-control.sh encender`.

¿Sin Jira? Ensaya el recorrido completo con Jira, GitHub y el agente simulados: `python3 -m pytest -q tests/test_humo_producto.py`.

## Configuración

| Fichero | Qué decides ahí | Referencia |
|---|---|---|
| [`config/proyecto.json`](config/proyecto.json) | Jira, repos, tests, publicación y autonomía | [Contrato de proyecto](docs/config-proyecto.md) |
| [`config/despachador.json`](config/despachador.json) | Plan, presupuestos, franjas, modelo y ajustes por talla | [Ritmo y presupuesto](docs/ritmo-y-presupuesto.md) |
| [`MISSION.md`](MISSION.md) · [`FACTORY_RULES.md`](FACTORY_RULES.md) | Qué se construye y qué no puede hacer un agente solo | [Reglas](FACTORY_RULES.md) |

## Documentación

| Quiero… | Empieza por |
|---|---|
| Usarla | [Guía de usuario](USER_GUIDE.md) |
| Entender el recorrido completo | [Flujo de trabajo](docs/flujo-de-trabajo.md) |
| Operarla y resolver bloqueos | [Despachador](docs/despachador.md) |
| Saber por qué está hecha así | [Buenas prácticas agénticas](docs/buenas-practicas.md) y [ADR](docs/adr) |
| Ver agentes, motores, tallas y workflows | [Inventario generado](docs/generado/inventario.md) |
| Proponer una idea nueva | [Laboratorio de innovación](docs/laboratorio-innovacion.md) |
| Todo lo demás | [Mapa de documentación](docs/README.md) |

Lee [CONTRIBUTING.md](CONTRIBUTING.md) antes de abrir un PR. Los diagramas y el inventario se generan desde el código, y el CI falla si se quedan atrás: [así funciona](docs/documentacion-viva.md).
