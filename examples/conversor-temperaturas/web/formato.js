// Formateo para mostrar. La lógica no redondea; el redondeo es solo presentación.

const SIMBOLOS = { C: "°C", F: "°F", K: "K", R: "°R" };

const normal = new Intl.NumberFormat("es-ES", { maximumFractionDigits: 2, useGrouping: false });
const cientifico = new Intl.NumberFormat("es-ES", { notation: "scientific", maximumFractionDigits: 2 });

// A partir de aquí se usa notación científica: evita mostrar cientos de cifras
const LIMITE_CIENTIFICO = 1e15;

/** 98.60000000000001 -> "98,6"; -0.001 -> "0"; 1.8e300 -> "1,8E300" */
export function formatearNumero(valor) {
  const fmt = Math.abs(valor) >= LIMITE_CIENTIFICO ? cientifico : normal;
  const texto = fmt.format(valor);
  // Si redondea a cero (incluido -0), sin signo
  return texto === "-0" ? "0" : texto;
}

/** (98.6, "F") -> "98,6 °F" */
export function formatearTemperatura(valor, unidad) {
  return `${formatearNumero(valor)} ${SIMBOLOS[unidad]}`;
}
