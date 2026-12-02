// Equivalente JS de tests/test_temperatura.py.
// Regla: ningún test compara el texto de los mensajes; se miran clase y propiedades.
import { describe, test } from "node:test";
import assert from "node:assert/strict";

import {
  CERO_ABSOLUTO,
  ErrorTemperatura,
  TemperaturaBajoCeroAbsolutoError,
  UnidadDesconocidaError,
  convertir,
  normalizarUnidad,
} from "../web/temperatura.js";

// Equivalente a math.isclose(a, b, rel_tol=rel, abs_tol=abs)
function cerca(a, b, { abs = 1e-9, rel = 0 } = {}) {
  return Math.abs(a - b) <= Math.max(rel * Math.max(Math.abs(a), Math.abs(b)), abs);
}

function assertCerca(real, esperado, opciones, contexto = "") {
  assert.ok(cerca(real, esperado, opciones), `${contexto} ${real} != ${esperado}`);
}

describe("jerarquía", () => {
  test("subclases", () => {
    for (const Clase of [UnidadDesconocidaError, TemperaturaBajoCeroAbsolutoError]) {
      const e = Clase === UnidadDesconocidaError ? new Clase("X") : new Clase(-1, "K", 0);
      assert.ok(e instanceof ErrorTemperatura);
      assert.ok(e instanceof RangeError);
      assert.ok(e instanceof Error);
      assert.equal(e.name, Clase.name);
    }
    const base = new ErrorTemperatura("mensaje", 1);
    assert.ok(base instanceof RangeError);
    assert.equal(base.name, "ErrorTemperatura");
  });

  test("constante CERO_ABSOLUTO", () => {
    assert.deepEqual({ ...CERO_ABSOLUTO }, { C: -273.15, F: -459.67, K: 0 });
    assert.ok(Object.isFrozen(CERO_ABSOLUTO));
  });
});

describe("unidades", () => {
  test("válidas", () => {
    const casos = {
      C: "C", F: "F", K: "K", c: "C", f: "F", k: "K",
      " Celsius ": "C", celsius: "C", FAHRENHEIT: "F", KELVIN: "K", kelvin: "K",
      "°C": "C", "°F": "F", "°c": "C", " °f ": "F",
      // Alias aprobados: ordinal masculino U+00BA y símbolos ℃ / ℉
      "ºC": "C", "ºF": "F", "ºc": "C", " ºf ": "F",
      "℃": "C", "℉": "F", " ℃ ": "C",
    };
    for (const [entrada, esperado] of Object.entries(casos)) {
      assert.equal(normalizarUnidad(entrada), esperado, JSON.stringify(entrada));
    }
  });

  test("espacios con el mismo conjunto que str.strip() de Python", () => {
    for (const entrada of ["\tC\n", " C", "　F", "\x1cK\x1f", "\x85C", " F ", "\v\fK\r"]) {
      assert.ok(["C", "F", "K"].includes(normalizarUnidad(entrada)), JSON.stringify(entrada));
    }
  });

  test("signo Kelvin (U+212A) se acepta como en Python", () => {
    assert.equal(normalizarUnidad("K"), "K");
    assert.equal(normalizarUnidad("Kelvin"), "K");
  });

  test("desconocidas", () => {
    const entradas = [
      "", "   ", "X", "°K", "ºK", "Rankine", "R", "cel",
      "constructor", "__proto__", "toString", "hasOwnProperty",
      "﻿C", // BOM: lo quita trim() de JS pero no strip() de Python
      "​C", // espacio de ancho cero: no es espacio en ninguno de los dos
    ];
    for (const entrada of entradas) {
      assert.throws(
        () => normalizarUnidad(entrada),
        (e) => e instanceof UnidadDesconocidaError && e.unidad === entrada,
        JSON.stringify(entrada),
      );
    }
  });

  test("no string -> TypeError", () => {
    for (const entrada of [null, undefined, 5, 1.0, ["C"], new String("C")]) {
      assert.throws(() => normalizarUnidad(entrada), TypeError);
    }
  });

  test("error en desde y hacia", () => {
    assert.throws(() => convertir(10, "X", "C"), UnidadDesconocidaError);
    assert.throws(() => convertir(10, "C", "X"), UnidadDesconocidaError);
    assert.throws(() => convertir(10, "C", null), TypeError);
    assert.throws(() => convertir(10, 5, "C"), TypeError);
  });

  test("alias en convertir", () => {
    assertCerca(convertir(100, " celsius ", "°F"), 212);
    assertCerca(convertir(100, "ºC", "℉"), 212);
  });
});

describe("tipos", () => {
  test("rechazados con TypeError", () => {
    for (const valor of [true, false, "25", null, undefined, [1], {}, 10n, new Number(1)]) {
      assert.throws(() => convertir(valor, "C", "F"), TypeError, String(valor));
    }
  });

  test("aceptados", () => {
    assertCerca(convertir(10, "C", "F"), 50);
    assertCerca(convertir(10.5, "C", "C"), 10.5);
  });

  test("el resultado es number en las 9 combinaciones", () => {
    for (const desde of "CFK") {
      for (const hacia of "CFK") {
        assert.equal(typeof convertir(300, desde, hacia), "number");
      }
    }
  });

  test("-0 se acepta y se devuelve -0 en misma unidad", () => {
    assert.ok(Object.is(convertir(-0, "C", "C"), -0));
    assertCerca(convertir(-0, "C", "K"), 273.15);
    assert.doesNotThrow(() => convertir(-0, "K", "C"));
  });
});

describe("orden de validación", () => {
  test("tipo antes que unidad", () => {
    assert.throws(() => convertir("25", "X", "C"), TypeError);
  });

  test("finitud antes que unidad", () => {
    assert.throws(
      () => convertir(NaN, "X", "C"),
      (e) => e instanceof ErrorTemperatura && !(e instanceof UnidadDesconocidaError),
    );
  });

  test("unidades antes que cero absoluto", () => {
    assert.throws(() => convertir(-500, "C", "X"), UnidadDesconocidaError);
    assert.throws(() => convertir(-500, "X", "C"), UnidadDesconocidaError);
  });
});

describe("finitud", () => {
  test("NaN e infinitos -> ErrorTemperatura base", () => {
    for (const valor of [NaN, Infinity, -Infinity]) {
      assert.throws(
        () => convertir(valor, "C", "F"),
        (e) => e.constructor === ErrorTemperatura && e instanceof RangeError && Object.is(e.valor, valor),
      );
    }
  });
});

describe("desbordamiento", () => {
  test("resultado no finito -> ErrorTemperatura base", () => {
    for (const [valor, desde, hacia] of [
      [1e308, "C", "F"],
      [1e308, "K", "F"],
      [Number.MAX_VALUE, "F", "C"], // (f - 32) * 5 desborda
    ]) {
      assert.throws(
        () => convertir(valor, desde, hacia),
        (e) => e.constructor === ErrorTemperatura && e.valor === valor,
        `${valor} ${desde}->${hacia}`,
      );
    }
  });

  test("negativo enorme pero finito: manda el cero absoluto", () => {
    assert.throws(() => convertir(-Number.MAX_VALUE, "C", "F"), TemperaturaBajoCeroAbsolutoError);
  });

  test("valores grandes que caben", () => {
    assert.ok(Number.isFinite(convertir(1e300, "C", "F")));
    assert.equal(convertir(1e308, "C", "C"), 1e308);
  });
});

// Tuplas de TestValoresReferencia.CASOS, copiadas tal cual
const REFERENCIAS = [
  [0, "C", "F", 32.0], [0, "C", "K", 273.15],
  [32, "F", "C", 0.0], [32, "F", "K", 273.15],
  [273.15, "K", "C", 0.0], [273.15, "K", "F", 32.0],
  [100, "C", "F", 212.0], [100, "C", "K", 373.15],
  [212, "F", "C", 100.0], [373.15, "K", "C", 100.0],
  [-40, "C", "F", -40.0], [-40, "F", "C", -40.0],
  [0, "K", "C", -273.15], [0, "K", "F", -459.67],
  [-459.67, "F", "K", 0.0], [-273.15, "C", "K", 0.0],
  [37, "C", "F", 98.6], [300, "K", "C", 26.85],
];

describe("valores de referencia", () => {
  test("18 referencias (abs 1e-9)", () => {
    for (const [valor, desde, hacia, esperado] of REFERENCIAS) {
      assertCerca(convertir(valor, desde, hacia), esperado, {}, `${valor} ${desde}->${hacia}`);
    }
  });

  test("misma unidad", () => {
    assert.equal(convertir(25, "C", "C"), 25);
    assert.equal(convertir(-459.67, "F", "F"), -459.67);
    assert.equal(convertir(0, "K", "K"), 0);
  });
});

// Resultados exactos de la biblioteca Python (repr() del float), generados con:
//   valores de REFERENCIAS + {36.6, 1e6, -273.15, 1e300, 0.1, -40.5} en las 6 rutas
//   (omitiendo los que quedan bajo el cero absoluto de origen).
// Si una fórmula JS se reordena o "simplifica", alguno de estos deja de coincidir.
const PARIDAD_PYTHON = [
  [0.0, "C", "F", 32.0],
  [0.0, "C", "K", 273.15],
  [32.0, "F", "C", 0.0],
  [32.0, "F", "K", 273.15],
  [273.15, "K", "C", 0.0],
  [273.15, "K", "F", 31.999999999999943],
  [100.0, "C", "F", 212.0],
  [100.0, "C", "K", 373.15],
  [212.0, "F", "C", 100.0],
  [373.15, "K", "C", 100.0],
  [-40.0, "C", "F", -40.0],
  [-40.0, "F", "C", -40.0],
  [0.0, "K", "C", -273.15],
  [0.0, "K", "F", -459.67],
  [-459.67, "F", "K", 0.0],
  [-273.15, "C", "K", 0.0],
  [37.0, "C", "F", 98.6],
  [300.0, "K", "C", 26.850000000000023],
  [36.6, "C", "F", 97.88000000000001],
  [36.6, "C", "K", 309.75],
  [36.6, "F", "C", 2.5555555555555562],
  [36.6, "F", "K", 275.7055555555556],
  [36.6, "K", "C", -236.54999999999998],
  [36.6, "K", "F", -393.79],
  [1000000.0, "C", "F", 1800032.0],
  [1000000.0, "C", "K", 1000273.15],
  [1000000.0, "F", "C", 555537.7777777778],
  [1000000.0, "F", "K", 555810.9277777779],
  [1000000.0, "K", "C", 999726.85],
  [1000000.0, "K", "F", 1799540.33],
  [-273.15, "C", "F", -459.66999999999996],
  [-273.15, "F", "C", -169.52777777777777],
  [-273.15, "F", "K", 103.62222222222223],
  [1e+300, "C", "F", 1.8e+300],
  [1e+300, "C", "K", 1e+300],
  [1e+300, "F", "C", 5.555555555555556e+299],
  [1e+300, "F", "K", 5.555555555555556e+299],
  [1e+300, "K", "C", 1e+300],
  [1e+300, "K", "F", 1.8e+300],
  [0.1, "C", "F", 32.18],
  [0.1, "C", "K", 273.25],
  [0.1, "F", "C", -17.72222222222222],
  [0.1, "F", "K", 255.4277777777778],
  [0.1, "K", "C", -273.04999999999995],
  [0.1, "K", "F", -459.49],
  [-40.5, "C", "F", -40.900000000000006],
  [-40.5, "C", "K", 232.64999999999998],
  [-40.5, "F", "C", -40.27777777777778],
  [-40.5, "F", "K", 232.8722222222222],
  // int de Python > 2**53/9: Python debe operar en float igual que JS
  [10000000000000004, "C", "F", 1.8000000000000038e+16],
  [10000000000000004, "K", "F", 1.7999999999999546e+16],
];

test("paridad bit a bit con Python", () => {
  for (const [valor, desde, hacia, esperado] of PARIDAD_PYTHON) {
    assert.ok(
      Object.is(convertir(valor, desde, hacia), esperado),
      `${valor} ${desde}->${hacia}: ${convertir(valor, desde, hacia)} !== ${esperado}`,
    );
  }
});

describe("cero absoluto", () => {
  test("el valor exacto del límite no lanza hacia ningún destino", () => {
    for (const [unidad, limite] of Object.entries(CERO_ABSOLUTO)) {
      for (const hacia of "CFK") {
        assert.doesNotThrow(() => convertir(limite, unidad, hacia), `${unidad}->${hacia}`);
      }
    }
    assert.equal(convertir(0, "K", "C"), -273.15);
    assert.equal(convertir(0, "K", "F"), -459.67);
    assert.equal(convertir(-459.67, "F", "K"), 0);
    assertCerca(convertir(-459.67, "F", "C"), -273.15);
  });

  test("por debajo rechazados, con datos estructurados", () => {
    for (const [valor, unidad] of [
      [-0.0001, "K"], [-273.16, "C"], [-459.68, "F"], [-1000, "C"], [-273.15000000000003, "C"],
    ]) {
      assert.throws(
        () => convertir(valor, unidad, "K"),
        (e) =>
          e instanceof TemperaturaBajoCeroAbsolutoError &&
          e.valor === valor &&
          e.unidad === unidad &&
          e.limite === CERO_ABSOLUTO[unidad] &&
          e.message.length > 0,
        `${valor} ${unidad}`,
      );
    }
  });

  test("la unidad del error es la canónica", () => {
    assert.throws(
      () => convertir(-300, " celsius ", "K"),
      (e) => e instanceof TemperaturaBajoCeroAbsolutoError && e.unidad === "C" && e.limite === -273.15,
    );
  });
});

describe("ida y vuelta", () => {
  test("seis rutas sin recortes", () => {
    for (const c of [-273.15, -40, 0, 36.6, 1000, 1e6]) {
      const porUnidad = { C: c, F: convertir(c, "C", "F"), K: convertir(c, "C", "K") };
      for (const desde of "CFK") {
        for (const hacia of "CFK") {
          if (desde === hacia) continue;
          const valor = porUnidad[desde];
          const vuelta = convertir(convertir(valor, desde, hacia), hacia, desde);
          assertCerca(vuelta, valor, { rel: 1e-12, abs: 1e-9 }, `${valor} ${desde}->${hacia}->${desde}`);
        }
      }
    }
  });

  test("desde el cero absoluto exacto no lanza", () => {
    for (const [desde, limite] of Object.entries(CERO_ABSOLUTO)) {
      for (const hacia of "CFK") {
        if (desde === hacia) continue;
        const vuelta = convertir(convertir(limite, desde, hacia), hacia, desde);
        assertCerca(vuelta, limite);
      }
    }
  });
});
