import { test } from "node:test";
import assert from "node:assert/strict";

import { parsearTemperatura } from "../web/entrada.js";

test("textos válidos", () => {
  const casos = {
    "25": 25, "36,6": 36.6, "36.6": 36.6, " -40 ": -40, "−40": -40, "+5": 5,
    ".5": 0.5, ",5": 0.5, "5.": 5, "5,": 5, "1e3": 1000, "1E-2": 0.01, "2,5e2": 250,
    "-273,15": -273.15, "0": 0, " 12 ": 12,
  };
  for (const [texto, valor] of Object.entries(casos)) {
    assert.deepEqual(parsearTemperatura(texto), { ok: true, valor }, JSON.stringify(texto));
  }
});

test("-0 se conserva (la lógica lo acepta y el formato lo muestra como 0)", () => {
  const r = parsearTemperatura("-0");
  assert.ok(r.ok && Object.is(r.valor, -0));
});

test("vacío", () => {
  for (const texto of ["", "   ", "\t"]) {
    assert.deepEqual(parsearTemperatura(texto), { ok: false, motivo: "vacio" });
  }
});

test("formato inválido", () => {
  const textos = [
    "abc", "12abc", "1,2,3", "1.000,5", "1,000.5", "1.2.3", "0x10", "Infinity", "-Infinity", "NaN",
    "--5", "+-5", "e3", "1e3.5", "5 5", "1_000", "٣", "１", "-e", "1e--", "1,e,", "1e3e",
  ];
  for (const texto of textos) {
    assert.deepEqual(parsearTemperatura(texto), { ok: false, motivo: "formato" }, JSON.stringify(texto));
  }
});

test("incompleto: a medio escribir, puede llegar a ser un número válido", () => {
  const textos = [
    "-", "+", "−", ",", ".", "-,", "+.", "−.", "1e", "1E", "1e-", "1e+", "-1e", "1.e", "2,5e",
    ".5E-", "−1e+", " -  ",
  ];
  for (const texto of textos) {
    assert.deepEqual(parsearTemperatura(texto), { ok: false, motivo: "incompleto" }, JSON.stringify(texto));
  }
});

test("desbordamiento: la regex pasa y convertir() se encarga de rechazarlo", () => {
  assert.deepEqual(parsearTemperatura("1e999"), { ok: true, valor: Infinity });
});

test("no string -> TypeError", () => {
  assert.throws(() => parsearTemperatura(5), TypeError);
});
