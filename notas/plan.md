# Plan ARQ-158
ARQ-164 ya aisla logs/ en los tests (DESPACHADOR_LOGS). Queda la Oficina: leer_limite ignora un limite.json "desconocido" sin ejecucion real en consumo.jsonl (misma clave, inicio entre -10 min y 12 h antes de "detectado") y avisa por stderr. Test en tests/test_oficina.py.
