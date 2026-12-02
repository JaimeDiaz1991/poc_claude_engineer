import { test } from "node:test";
import assert from "node:assert/strict";

import { formatearTemperatura, formatearNumero } from "../web/formato.js";

test("máximo 2 decimales, coma decimal, símbolo de la unidad", () => {
  const casos = [
    [-459.66999999999996, "F", "-459,67 °F"],
    [98.60000000000001, "F", "98,6 °F"],
    [273.15, "K", "273,15 K"],
    [0, "K", "0 K"],
    [212, "F", "212 °F"],
    [26.850000000000023, "C", "26,85 °C"],
    [2.5555555555555562, "C", "2,56 °C"],
    [-40, "C", "-40 °C"],
    [491.67, "R", "491,67 °R"],
    [0, "R", "0 °R"],
  ];
  for (const [valor, unidad, esperado] of casos) {
    assert.equal(formatearTemperatura(valor, unidad), esperado);
  }
});

test("signo menos ASCII (es lo que produce Intl en es-ES)", () => {
  assert.equal(formatearTemperatura(-1, "C").charCodeAt(0), 0x2d);
});

test("cero sin signo", () => {
  assert.equal(formatearTemperatura(-0, "C"), "0 °C");
  assert.equal(formatearTemperatura(-0.001, "C"), "0 °C");
  assert.equal(formatearTemperatura(-0.004999, "F"), "0 °F");
});

test("sin separador de miles", () => {
  assert.equal(formatearNumero(1000), "1000");
  assert.equal(formatearNumero(1800032), "1800032");
  assert.equal(formatearNumero(1234567.891), "1234567,89");
});

test("números enormes en notación científica para no desbordar la pantalla", () => {
  assert.equal(formatearNumero(1.8e300), "1,8E300");
  assert.equal(formatearNumero(-5.555555555555556e299), "-5,56E299");
  assert.equal(formatearNumero(999999999999999), "999999999999999");
});
