// Convierte el texto del campo de temperatura en número, de forma controlada.
// Number()/parseFloat() aceptan cosas no deseadas ("" -> 0, "0x10" -> 16, "12abc" -> 12).

// Decimal con punto, notación exponencial opcional; solo dígitos ASCII.
const RE_NUMERO = /^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/;
// Comienzo de un número aún sin terminar ("-", ".", "1e", "1e-"...): no es un error mientras se escribe.
const RE_INCOMPLETO = /^[+-]?(\.?|(\d+(\.\d*)?|\.\d+)[eE][+-]?)$/;

/**
 * @param {string} texto
 * @returns {{ok: true, valor: number} | {ok: false, motivo: "vacio" | "incompleto" | "formato"}}
 */
export function parsearTemperatura(texto) {
  if (typeof texto !== "string") throw new TypeError("El texto debe ser string");
  let t = texto.trim();
  if (t === "") return { ok: false, motivo: "vacio" };

  t = t.replace(/^−/, "-"); // signo menos tipográfico (U+2212)
  // Coma o punto decimal, pero solo uno y nunca ambos (sin separadores de miles)
  const comas = (t.match(/,/g) || []).length;
  const puntos = (t.match(/\./g) || []).length;
  if (comas + puntos > 1) return { ok: false, motivo: "formato" };
  t = t.replace(",", ".");

  if (RE_INCOMPLETO.test(t)) return { ok: false, motivo: "incompleto" };
  if (!RE_NUMERO.test(t)) return { ok: false, motivo: "formato" };
  // Puede dar Infinity ("1e999"): convertir() lo rechaza como no finito
  return { ok: true, valor: Number(t) };
}
