# ARQ-404 · Qwen Code en la Oficina · 16 minutos

## 0–2 min · Contexto y valor

Las tareas web pequeñas compiten por capacidad con otros trabajos de la factoría. La pregunta de negocio es si un modelo que ya puede correr en el Mac entrega un cambio comprobable y registra su resultado sin coste de API. La meta del piloto es aprender cuándo merece la pena usarlo. La decisión que se pide hoy es si iterar en I+D.

## 2–5 min · Del ticket a la entrega

Abrir Técnica. Mostrar el canal privado de GitHub, la invitación y la confirmación de un intento por el propietario. El despachador adquiere el cerrojo compartido, registra la fase antes de invocar el motor y reconcilia GitHub. Jira conserva su papel en la cola habitual. Qwen Code 0.34.0 usa Qwen3 8B en Ollama mediante loopback, en un entorno temporal con el cliente sin herramientas ni credenciales de la factoría. La Oficina de Agentes sirve el HTML de prueba en un marco con origen aislado y política de contenido restrictiva.

## 5–8 min · Demo en vivo

Desde Innovación, abrir «ARQ-404 · Qwen Code por GitHub» y «Demo y evidencias». El campo de Celsius está asociado a su etiqueta visible. Probar 0 (32 °F), 100 (212 °F), −40 (−40 °F) y vacío. Usar teclado para uno de los valores. Advertir que el HTML original saluda con 0 °F antes de la primera conversión. Abrir la evidencia SHA-256 y el vídeo real como alternativa a la demo en vivo.

## 8–11 min · Dos series y calidad

Serie del canal. Qwen Code 0.34.0 y Qwen3 8B. Quinto intento funcional: 137,22 s, 1.528 tokens de entrada, 1.539 de salida y 0 € de API. Los cinco intentos registraron 364,49 s de cliente. Dos fallaron al arrancar, uno superó el límite de herramientas y otro entregó pruebas incompatibles con Node. El intento final pasó cinco pruebas Node y Chromium a 1440 y 390 px. El HTML conserva los bytes de Qwen. Las pruebas publicadas en el PR incorporan una corrección de robustez de una línea, con huella separada.

Serie asistida. Qwen Code 0.34.0, Qwen3.5 4B y Qwen2.5-Coder 7B. Seis intentos, 804,04 s, 95.984 tokens reportados y 0 € de API. Ninguna salida autónoma cumplió la aceptación de ese encargo. El orquestador corrigió accesibilidad, validación, actualización y arnés. Se registraron 3.090 pruebas generales, 7 omisiones, 84 pruebas de Oficina, 17 de demo y comprobaciones Chrome a 1280 y 360 px. Su valoración de 14/25 y propuesta de iterar se refieren a esta serie.

## 11–14 min · Riesgo, coste y mantenimiento

Mantener ambas series separadas. Sus modelos, encargos y grados de intervención son distintos. Falta una línea base equivalente con Claude, Codex u OpenCode. También faltan electricidad, tiempo humano y rendimiento completo desde el ticket hasta la entrega. El coste de API no mide el coste total. La continuidad del canal depende del cerrojo, las autorizaciones atribuibles al dueño y la reconciliación de un intento interrumpido. El sondeo activo en macOS es un canario local en el LaunchAgent existente. Una versión distribuida requiere la revisión y publicación normales del repositorio.

## 14–16 min · Decisión y siguiente prueba

Propuesta: iterar en I+D. Usar el mismo encargo, equipo y prueba de aceptación al medir otro caso, registrar revisión humana y reintentos, y fijar un umbral de éxito antes de repetir. No extrapolar un caso a la cola ni cambiar el selector hasta la decisión humana. Pregunta de cierre: ¿qué tiempo máximo de revisión justificaría usar este canal en tareas acotadas?
