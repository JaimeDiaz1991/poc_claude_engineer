// Conversor de temperaturas C/F/K/R con validación.
// Adaptación de src/temperatura.py con el mismo comportamiento (paridad vigilada por
// tests-js/temperatura.test.js). Equivalencias de nombres:
//   normalizar_unidad -> normalizarUnidad
//   ValueError        -> RangeError (base nativa de ErrorTemperatura)
// Cualquier cambio de reglas debe hacerse en ambas versiones.

export const CERO_ABSOLUTO = Object.freeze({ C: -273.15, F: -459.67, K: 0, R: 0 });

// Map y no objeto literal: así "constructor" o "__proto__" no resuelven por el prototipo.
// Debe coincidir con _ALIAS en src/temperatura.py.
const ALIAS = new Map([
  ["grado celsius", "C"], ["grados celsius", "C"],
  ["c", "C"], ["celsius", "C"], ["centigrade", "C"], ["°c", "C"], ["ºc", "C"], ["℃", "C"],
  ["f", "F"], ["fahrenheit", "F"], ["°f", "F"], ["ºf", "F"], ["℉", "F"],
  ["k", "K"], ["kelvin", "K"],
  // Rankine sin alias con grado ("°R"/"ºR"): decisión de ARQ-4
  ["r", "R"], ["rankine", "R"],
]);

// Mismo conjunto de espacios que str.isspace()/str.strip() de Python.
// No se usa trim(): JS quita además el BOM (U+FEFF) y no quita \x1c-\x1f ni \x85.
const ESPACIOS = "\\t\\n\\v\\f\\r\\x1c-\\x1f \\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000";
const RE_BORDES = new RegExp(`^[${ESPACIOS}]+|[${ESPACIOS}]+$`, "g");

// Fórmulas copiadas literalmente de Python, con el mismo orden de operaciones.
// No simplificar a * 1.8 o / 1.8: cambiaría el resultado bit a bit.
const FORMULAS = new Map([
  ["C>F", (c) => c * 9 / 5 + 32],
  ["F>C", (f) => (f - 32) * 5 / 9],
  ["C>K", (c) => c + 273.15],
  ["K>C", (k) => k - 273.15],
  ["F>K", (f) => (f + 459.67) * 5 / 9],
  ["K>F", (k) => k * 9 / 5 - 459.67],
  ["K>R", (k) => k * 9 / 5],
  ["R>K", (r) => r * 5 / 9],
  ["F>R", (f) => f + 459.67],
  ["R>F", (r) => r - 459.67],
  ["C>R", (c) => (c + 273.15) * 9 / 5],
  ["R>C", (r) => r * 5 / 9 - 273.15],
]);

/** Base de los errores de valor; se lanza directamente si el valor o el resultado no son finitos. */
export class ErrorTemperatura extends RangeError {
  constructor(mensaje, valor) {
    super(mensaje);
    this.name = "ErrorTemperatura";
    this.valor = valor;
  }
}

export class UnidadDesconocidaError extends ErrorTemperatura {
  constructor(unidad) {
    super(`Unidad desconocida: ${JSON.stringify(unidad)}`);
    this.name = "UnidadDesconocidaError";
    this.unidad = unidad; // entrada original, sin normalizar
  }
}

export class TemperaturaBajoCeroAbsolutoError extends ErrorTemperatura {
  constructor(valor, unidad, limite) {
    super(`${valor} ${unidad} está por debajo del cero absoluto (${limite} ${unidad})`, valor);
    this.name = "TemperaturaBajoCeroAbsolutoError";
    this.unidad = unidad; // canónica
    this.limite = limite;
  }
}

/** Devuelve "C", "F", "K" o "R" a partir de la unidad o de uno de sus alias. */
export function normalizarUnidad(unidad) {
  if (typeof unidad !== "string") {
    throw new TypeError(`La unidad debe ser string, no ${tipo(unidad)}`);
  }
  const canonica = ALIAS.get(unidad.replace(RE_BORDES, "").toLowerCase());
  if (canonica === undefined) throw new UnidadDesconocidaError(unidad);
  return canonica;
}

/** Convierte `valor` de la escala `desde` a la escala `hacia`. No redondea. */
export function convertir(valor, desde, hacia) {
  // Solo number primitivo: rechaza booleanos, strings, BigInt y new Number(...)
  if (typeof valor !== "number") {
    throw new TypeError(`El valor debe ser number, no ${tipo(valor)}`);
  }
  if (!Number.isFinite(valor)) {
    throw new ErrorTemperatura(`El valor debe ser finito, no ${valor}`, valor);
  }
  const origen = normalizarUnidad(desde);
  const destino = normalizarUnidad(hacia);

  const limite = CERO_ABSOLUTO[origen];
  if (valor < limite) throw new TemperaturaBajoCeroAbsolutoError(valor, origen, limite);

  const resultado = origen === destino ? valor : FORMULAS.get(`${origen}>${destino}`)(valor);
  if (!Number.isFinite(resultado)) {
    // p. ej. 1e308 C -> F: c * 9 desborda a Infinity
    throw new ErrorTemperatura("El valor o el resultado no caben en un número finito", valor);
  }
  return resultado;
}

function tipo(x) {
  if (x === null) return "null";
  if (typeof x === "object") return x.constructor?.name ?? "object";
  return typeof x;
}
