// Máquina de estados de una pieza. Lo que no está en la tabla está prohibido.
export const TRANSICIONES = Object.freeze({
  detectada: ["verificada", "descartada", "caducada", "fallida"],
  verificada: ["redactada", "descartada", "caducada", "fallida"],
  redactada: ["renderizada", "descartada", "caducada", "fallida"],
  renderizada: ["revisada", "redactada", "descartada", "rechazada", "caducada", "fallida"],
  revisada: ["pendiente_aprobacion", "redactada", "descartada", "rechazada", "caducada", "fallida"],
  pendiente_aprobacion: ["aprobada", "programada", "redactada", "rechazada", "caducada", "fallida"],
  aprobada: ["programada", "publicada", "redactada", "rechazada", "caducada", "fallida"],
  programada: ["publicada", "redactada", "rechazada", "caducada", "fallida"],
  publicada: ["medida", "retirada"],
  medida: ["retirada"],
  descartada: [],
  rechazada: [],
  caducada: [],
  fallida: [],
  retirada: [],
});

export const ESTADOS = Object.freeze(Object.keys(TRANSICIONES));

// Salidas laterales: son finales y exigen motivo.
export const LATERALES = new Set(["descartada", "rechazada", "caducada", "fallida", "retirada"]);

// Desde aquí se puede reservar una publicación.
export const PUBLICABLES = Object.freeze(["aprobada", "programada"]);

// Una pieza caducada no avanza a ninguno de estos estados.
export const EXIGEN_VIGENCIA = new Set([
  "verificada", "redactada", "renderizada", "revisada", "pendiente_aprobacion", "aprobada", "programada",
]);

// Contenido que se puede cambiar al entrar en cada estado. Después de «renderizada» nada cambia: lo que se
// revisa y se aprueba es lo que se publica. Para editar se vuelve a «redactada», que crea otra versión.
export const CAMBIOS_PERMITIDOS = Object.freeze({
  verificada: ["hecho_id", "fuentes", "pilar", "caduca_en"],
  redactada: ["caption", "fuentes", "pilar", "caduca_en"],
  renderizada: ["media_r2"],
});

export const permitida = (desde, hasta) =>
  Object.hasOwn(TRANSICIONES, desde) && TRANSICIONES[desde].includes(hasta);

export const esVueltaAtras = (desde, hasta) => hasta === "redactada" && desde !== "verificada";
