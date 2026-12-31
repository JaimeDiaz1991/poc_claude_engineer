# ARQ-404 · Qwen Code local

Solicitud y estados del canal en [GitHub](https://github.com/JaimeDiaz1991/factory-work-items/issues/175).
Caso sintético basado en [dorado-3 de ARQ-327](https://jaime-is-a-dev.atlassian.net/browse/ARQ-327), con
un campo sin etiqueta como punto de partida y conversiones de referencia para la prueba de navegador.

## Hipótesis y límites

Qwen Code puede generar una interfaz accesible y sus pruebas con un modelo Qwen servido en el mismo Mac.
El tope de inferencia facturada es 0 €. La API local recibe solo datos sintéticos. Se mide el tiempo del
cliente, los tokens que declare y el resultado de las verificaciones. El tiempo humano y la electricidad
requieren medición aparte. Una comparación de productividad requiere ejecutar la misma adaptación con una
línea base medible, incluidos preparación, revisión y reintentos.

## Reproducción

1. Verificar `qwen --version`, `ollama list` y que `qwen3:8b` es el modelo local instalado. El cliente se
   fija en 0.34.0. El runner usa la API compatible en `http://127.0.0.1:11434/v1`.
2. En un Mac con el contrato del canal disponible y con un intento autorizado, ejecutar
   `python3 scripts/despachador.py --innovacion-github 175` para el canario. El runner toma el encargo de
   su receta local, usa un directorio temporal con un HOME vacío y conserva los artefactos en registros
   privados. Una pasada sobre el mismo intento puede conciliar sus estados sin repetir la inferencia.
3. Revisar la demo y el test generados antes de ejecutarlos. Colocar la demo aprobada en
   `oficina/innovacion/arq-404-canal/index.html`. El servidor la sirve con una política CSP que restringe red, formularios,
   origen y acceso al documento de la Oficina.
4. Ejecutar `node --test pruebas.cjs` junto a `index.html` en la carpeta de evidencias. Para la prueba de
   recorrido, ejecutar `node tests/e2e/innovacion-arq-404.cjs http://127.0.0.1:8765` con `playwright`
   resoluble por Node y Chromium disponible. `CHROMIUM_EXECUTABLE` permite indicar un Chromium instalado.
5. En la Oficina abrir **Innovación → ARQ-404 · Qwen Code por GitHub**. La ficha agrupa negocio, técnica, demo y decisión.

## Decisión

El experimento evalúa una adaptación de un solo dorado. La extrapolación a la cola operativa queda pendiente
de evidencia comparable y valoración humana. El selector operativo de motores sigue su configuración.

## Resultado medido

Qwen Code 0.34.0 con Qwen3 8B generó la demo y sus pruebas en el quinto intento.
Consumió 1.528 tokens de entrada y 1.539 de salida en 137,22 s, con 0 € de API.
Los cinco intentos registran 364,49 s de cliente. Dos fallaron antes de la inferencia,
uno llegó al límite de herramientas y otro generó pruebas incompatibles con Node.
Pasaron las cinco pruebas del artefacto final y el recorrido de Chromium a 1440 y 390 px,
incluidos teclado, campo etiquetado, tres conversiones y entrada vacía.
El artefacto conserva los bytes generados. Muestra 0 °F al cargar y 32 °F tras convertir 0 °C.

No se encontró una medición equivalente de línea base. Recomendación pendiente de aprobación:
iterar sobre una tarea equivalente y medir el tiempo humano, el consumo local y la fiabilidad.

## Presentación y vídeo

La sección Decisión enlaza el guion de 16 minutos. En Demo y evidencias están la transcripción y los subtítulos, y el
Mac de la factoría sirve la grabación real (128,44 s, VP9, 1280 × 720, 7.988.119 bytes). Su huella figura en el registro
de evidencia. El vídeo se mantiene en el Mac, dentro de su Oficina local, y el repositorio contiene el guion de captura.
Para repetir la captura con Chromium y Playwright, abrir la Oficina con ambas fichas publicadas y ejecutar
`node tests/e2e/grabar-innovacion-arq-404.cjs http://127.0.0.1:8765 /tmp/arq404-video`.
La grabación bloquea las conexiones externas y captura las interacciones reales con la aplicación.
