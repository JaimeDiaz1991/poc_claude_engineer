# ADR ARQ-182: señal `logs/motor` para elegir el motor del despachador

**Contexto.** El motor (claude u opencode con Ollama) solo se elegía con `DESPACHADOR_MOTOR`, que en launchd exige editar el plist. Se quiere cambiarlo desde la Oficina con un clic. Oficina y despachador ya se comunican por ficheros señal en el `logs/` compartido (`nitro`, `pausa-manual`, `hoy-desde`).

**Decisión.** Nuevo contrato: fichero `logs/motor` con el texto `opencode` (o `claude`); si no existe, `claude`. Precedencia: `DESPACHADOR_MOTOR` > `logs/motor` > `claude`. Un valor desconocido en el fichero hace que la pasada no arranque y lo registra en el log. El despachador lo resuelve una vez al inicio de `main()` y lo exporta a `os.environ["DESPACHADOR_MOTOR"]`; `motor_de(env)` sigue leyendo solo el entorno. La Oficina escribe el fichero de forma atómica (`.tmp` + `os.replace`) y lo borra al volver a claude; `POST /motor` solo desde esta máquina.

**Alternativas descartadas.**
- Que `motor_de` lea el fichero en cada llamada: el motor podría cambiar a mitad de pasada y todos los tests tendrían que aislar el fichero.
- Guardarlo en `config/despachador.json`: es configuración versionada; un clic de la web no debe modificar ficheros del repo.
- Editar el plist y recargar launchd desde la Oficina: más permisos y frágil.

**Consecuencias.** El cambio se aplica desde la siguiente pasada (cada pasada es un proceso nuevo). La variable sigue mandando (Actions, pruebas). Solo surte efecto en launchd cuando el runtime se actualice a una versión que lo incluya. Si la Oficina corre desde otra copia con otro `logs/`, la señal no llega (igual que con Nitro).
