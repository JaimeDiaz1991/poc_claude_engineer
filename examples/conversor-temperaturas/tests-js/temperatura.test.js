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
    assert.deepEqual({ ...CERO_ABSOLUTO }, { C: -273.15, F: -459.67, K: 0, R: 0 });
    assert.ok(Object.isFrozen(CERO_ABSOLUTO));
  });
});

describe("unidades", () => {
  test("válidas", () => {
    const casos = {
      C: "C", F: "F", K: "K", c: "C", f: "F", k: "K",
      " Celsius ": "C", celsius: "C", centigrade: "C", FAHRENHEIT: "F", KELVIN: "K", kelvin: "K",
      "°C": "C", "°F": "F", "°c": "C", " °f ": "F",
      // Alias aprobados: ordinal masculino U+00BA y símbolos ℃ / ℉
      "ºC": "C", "ºF": "F", "ºc": "C", " ºf ": "F",
      "℃": "C", "℉": "F", " ℃ ": "C",
      // Rankine (ARQ-4): solo "R" y "rankine", sin distinguir mayúsculas
      R: "R", r: "R", rankine: "R", RANKINE: "R", " Rankine ": "R",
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
      "", "   ", "X", "°K", "ºK", "cel", "Réaumur", " Réaumur ", "Re",
      "°R", "ºR", // decisión ARQ-4: Rankine no acepta alias con grado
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
    assertCerca(convertir(0, "Grado Celsius", "Fahrenheit"), 32);
    assertCerca(convertir(100, " grados Celsius ", "Fahrenheit"), 212);
    assertCerca(convertir(100, " celsius ", "°F"), 212);
    assertCerca(convertir(100, "centigrade", "°F"), 212);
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

  test("el resultado es number en las 16 combinaciones", () => {
    for (const desde of "CFKR") {
      for (const hacia of "CFKR") {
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
      [1e308, "K", "R"], // k * 9 desborda
      [1e308, "C", "R"], // (c + 273.15) * 9 desborda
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
  // Rankine
  [0, "K", "R", 0.0], [273.15, "K", "R", 491.67],
  [0, "C", "R", 491.67], [100, "C", "R", 671.67],
  [32, "F", "R", 491.67], [212, "F", "R", 671.67],
  [491.67, "R", "C", 0.0], [491.67, "R", "F", 32.0],
  [491.67, "R", "K", 273.15], [671.67, "R", "C", 100.0],
  [0, "R", "F", -459.67], [0, "R", "C", -273.15], [0, "R", "K", 0.0],
];

describe("valores de referencia", () => {
  test("31 referencias (abs 1e-9)", () => {
    for (const [valor, desde, hacia, esperado] of REFERENCIAS) {
      assertCerca(convertir(valor, desde, hacia), esperado, {}, `${valor} ${desde}->${hacia}`);
    }
  });

  test("misma unidad", () => {
    assert.equal(convertir(25, "C", "C"), 25);
    assert.equal(convertir(-459.67, "F", "F"), -459.67);
    assert.equal(convertir(0, "K", "K"), 0);
    assert.equal(convertir(0, "R", "R"), 0);
  });
});

// Resultados exactos de la biblioteca Python (repr() del float), generados con:
//   valores de REFERENCIAS + {36.6, 1e6, -273.15, 1e300, 0.1, -40.5} en las 12 rutas
//   (las 6 de Rankine con {0, 32, 100, 273.15, 491.67, 36.6, 1e6, -273.15, 1e300, 0.1, -40.5};
//   omitiendo los que quedan bajo el cero absoluto de origen).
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
  // Rankine (ARQ-4)
  [0.0, "K", "R", 0.0],
  [0.0, "R", "K", 0.0],
  [0.0, "F", "R", 459.67],
  [0.0, "R", "F", -459.67],
  [0.0, "C", "R", 491.66999999999996],
  [0.0, "R", "C", -273.15],
  [32.0, "K", "R", 57.6],
  [32.0, "R", "K", 17.77777777777778],
  [32.0, "F", "R", 491.67],
  [32.0, "R", "F", -427.67],
  [32.0, "C", "R", 549.27],
  [32.0, "R", "C", -255.3722222222222],
  [100.0, "K", "R", 180.0],
  [100.0, "R", "K", 55.55555555555556],
  [100.0, "F", "R", 559.6700000000001],
  [100.0, "R", "F", -359.67],
  [100.0, "C", "R", 671.67],
  [100.0, "R", "C", -217.59444444444443],
  [273.15, "K", "R", 491.66999999999996],
  [273.15, "R", "K", 151.75],
  [273.15, "F", "R", 732.8199999999999],
  [273.15, "R", "F", -186.52000000000004],
  [273.15, "C", "R", 983.3399999999999],
  [273.15, "R", "C", -121.39999999999998],
  [491.67, "K", "R", 885.006],
  [491.67, "R", "K", 273.15],
  [491.67, "F", "R", 951.34],
  [491.67, "R", "F", 32.0],
  [491.67, "C", "R", 1376.676],
  [491.67, "R", "C", 0.0],
  [36.6, "K", "R", 65.88000000000001],
  [36.6, "R", "K", 20.333333333333332],
  [36.6, "F", "R", 496.27000000000004],
  [36.6, "R", "F", -423.07],
  [36.6, "C", "R", 557.55],
  [36.6, "R", "C", -252.81666666666663],
  [1000000.0, "K", "R", 1800000.0],
  [1000000.0, "R", "K", 555555.5555555555],
  [1000000.0, "F", "R", 1000459.67],
  [1000000.0, "R", "F", 999540.33],
  [1000000.0, "C", "R", 1800491.67],
  [1000000.0, "R", "C", 555282.4055555555],
  [-273.15, "F", "R", 186.52000000000004],
  [-273.15, "C", "R", 0.0],
  [1e+300, "K", "R", 1.8e+300],
  [1e+300, "R", "K", 5.555555555555556e+299],
  [1e+300, "F", "R", 1e+300],
  [1e+300, "R", "F", 1e+300],
  [1e+300, "C", "R", 1.8e+300],
  [1e+300, "R", "C", 5.555555555555556e+299],
  [0.1, "K", "R", 0.18],
  [0.1, "R", "K", 0.05555555555555555],
  [0.1, "F", "R", 459.77000000000004],
  [0.1, "R", "F", -459.57],
  [0.1, "C", "R", 491.85],
  [0.1, "R", "C", -273.09444444444443],
  [-40.5, "F", "R", 419.17],
  [-40.5, "C", "R", 418.77],
  // int > 2**53/9 en las rutas de Rankine
  [10000000000000004, "K", "R", 1.8000000000000006e+16],
  [10000000000000004, "R", "K", 5555555555555557.0],
  [10000000000000004, "F", "R", 1.0000000000000464e+16],
  [10000000000000004, "R", "F", 9999999999999544.0],
  [10000000000000004, "C", "R", 1.80000000000005e+16],
  [10000000000000004, "R", "C", 5555555555555284.0],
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
      for (const hacia of "CFKR") {
        assert.doesNotThrow(() => convertir(limite, unidad, hacia), `${unidad}->${hacia}`);
      }
    }
    assert.equal(convertir(0, "K", "C"), -273.15);
    assert.equal(convertir(0, "K", "F"), -459.67);
    assert.equal(convertir(-459.67, "F", "K"), 0);
    assertCerca(convertir(-459.67, "F", "C"), -273.15);
  });

  test("límites exactos en Rankine", () => {
    assert.equal(convertir(-459.67, "F", "R"), 0);
    assert.equal(convertir(-273.15, "C", "R"), 0);
    assert.equal(convertir(0, "K", "R"), 0);
    assert.equal(convertir(0, "R", "F"), -459.67);
    assert.equal(convertir(0, "R", "C"), -273.15);
    assert.equal(convertir(0, "R", "K"), 0);
  });

  test("por debajo rechazados, con datos estructurados", () => {
    for (const [valor, unidad] of [
      [-0.0001, "K"], [-273.16, "C"], [-459.68, "F"], [-1000, "C"], [-273.15000000000003, "C"],
      [-0.0001, "R"],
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
    assert.throws(
      () => convertir(-1, "rankine", "K"),
      (e) => e instanceof TemperaturaBajoCeroAbsolutoError && e.unidad === "R" && e.limite === 0,
    );
  });
});

describe("ida y vuelta", () => {
  test("doce rutas sin recortes", () => {
    for (const c of [-273.15, -40, 0, 36.6, 1000, 1e6]) {
      const porUnidad = {
        C: c, F: convertir(c, "C", "F"), K: convertir(c, "C", "K"), R: convertir(c, "C", "R"),
      };
      for (const desde of "CFKR") {
        for (const hacia of "CFKR") {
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
      for (const hacia of "CFKR") {
        if (desde === hacia) continue;
        const vuelta = convertir(convertir(limite, desde, hacia), hacia, desde);
        assertCerca(vuelta, limite);
      }
    }
  });
});
