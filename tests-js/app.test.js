// Prueba de humo de la interfaz (web/app.js) con un DOM falso mínimo, sin dependencias.
// No sustituye la prueba manual en navegador; comprueba el cableado de eventos y mensajes.
import { test, before } from "node:test";
import assert from "node:assert/strict";

class Elemento {
  constructor(id) {
    Object.assign(this, { id, value: "", textContent: "", hidden: false, atributos: {}, oyentes: {} });
  }
  addEventListener(tipo, fn) { (this.oyentes[tipo] ??= []).push(fn); }
  disparar(tipo, evento = { preventDefault() {} }) { for (const fn of this.oyentes[tipo] ?? []) fn(evento); }
  setAttribute(n, v) { this.atributos[n] = String(v); }
  removeAttribute(n) { delete this.atributos[n]; }
  focus() {}
}

const ids = ["formulario", "valor", "signo", "desde", "hacia", "intercambiar", "resultado",
  "error", "anuncio", "instalar", "ayuda-ios", "cerrar-ayuda"];
const el = Object.fromEntries(ids.map((id) => [id, new Elemento(id)]));
const ventana = new Elemento("window");

before(async () => {
  el.desde.value = "C";
  el.hacia.value = "F";
  el["ayuda-ios"].hidden = true;
  globalThis.document = { getElementById: (id) => el[id] };
  globalThis.window = ventana;
  Object.defineProperty(globalThis, "navigator", {
    value: { userAgent: "node", platform: "node", maxTouchPoints: 0 }, configurable: true,
  });
  await import("../web/app.js");
});

// Simula teclear en el campo: el evento input llega al formulario con target = campo
function escribir(texto) {
  el.valor.disparar("focus");
  el.valor.value = texto;
  el.formulario.disparar("input", { target: el.valor, preventDefault() {} });
}

function perderFoco() {
  el.valor.disparar("blur");
}

function sinErrorNiResultado(texto) {
  assert.equal(el.resultado.textContent, "", `${texto}: resultado`);
  assert.equal(el.error.hidden, true, `${texto}: error visible`);
  assert.equal(el.valor.atributos["aria-invalid"], undefined, `${texto}: aria-invalid`);
}

test("100 °C -> 212 °F", () => {
  escribir("100");
  assert.equal(el.resultado.textContent, "212 °F");
  assert.equal(el.error.hidden, true);
  assert.equal(el.valor.atributos["aria-invalid"], undefined);
});

test("coma decimal", () => {
  escribir("36,6");
  assert.equal(el.resultado.textContent, "97,88 °F");
});

test("texto no numérico: error de formato y aria-invalid", () => {
  escribir("abc");
  assert.equal(el.resultado.textContent, "");
  assert.equal(el.error.hidden, false);
  assert.match(el.error.textContent, /número válido/);
  assert.equal(el.valor.atributos["aria-invalid"], "true");
  assert.equal(el.valor.atributos["aria-describedby"], "error");
});

test("bajo el cero absoluto: mensaje con el límite formateado", () => {
  escribir("-300");
  assert.match(el.error.textContent, /cero absoluto \(-273,15 °C\)/);
});

test("desbordamiento: mensaje neutro de magnitud (vale también para negativos)", () => {
  for (const texto of ["1e308", "1e999", "-1e999"]) {
    escribir(texto);
    assert.equal(el.error.hidden, false, texto);
    assert.match(el.error.textContent, /fuera de rango/, texto);
    assert.doesNotMatch(el.error.textContent, /grande/, texto);
  }
});

test("a medio escribir: sin resultado y sin error mientras se escribe", () => {
  for (const texto of ["-", "+", "−", ",", ".", "1e", "1e-", "1e+", "-2,5e"]) {
    escribir("abc"); // parte de un error visible, que debe desaparecer
    escribir(texto);
    sinErrorNiResultado(texto);
  }
  perderFoco();
});

test("a medio escribir: el error de formato aparece al perder el foco", () => {
  escribir("1e-");
  sinErrorNiResultado("1e-");
  perderFoco();
  assert.equal(el.error.hidden, false);
  assert.match(el.error.textContent, /número válido/);
  assert.equal(el.valor.atributos["aria-invalid"], "true");
  // Cambiar una unidad sin volver al campo mantiene el error
  el.formulario.disparar("change", { target: el.desde, preventDefault() {} });
  assert.equal(el.error.hidden, false);
  // Al volver a escribir y completar el número, resultado normal
  escribir("1e-3");
  assert.equal(el.error.hidden, true);
  assert.equal(el.resultado.textContent, "32 °F");
  perderFoco();
});

test("perder el foco con un número válido o vacío no muestra error", () => {
  escribir("100");
  perderFoco();
  assert.equal(el.resultado.textContent, "212 °F");
  escribir("");
  perderFoco();
  sinErrorNiResultado("vacío");
});

test("botón ± con el campo vacío: no muestra error", () => {
  escribir("");
  perderFoco(); // en el navegador, pulsar el botón quita el foco al campo
  el.signo.disparar("click");
  assert.equal(el.valor.value, "-");
  sinErrorNiResultado("-");
  escribir("-5");
  assert.equal(el.resultado.textContent, "23 °F");
  el.signo.disparar("click");
  assert.equal(el.valor.value, "5");
});

test("vacío: sin resultado ni error", () => {
  escribir("  ");
  assert.equal(el.resultado.textContent, "");
  assert.equal(el.error.hidden, true);
});

test("botón ± y signo menos tipográfico", () => {
  escribir("40");
  el.signo.disparar("click");
  assert.equal(el.valor.value, "-40");
  assert.equal(el.resultado.textContent, "-40 °F");
  el.signo.disparar("click");
  assert.equal(el.valor.value, "40");
});

test("intercambiar unidades", () => {
  escribir("212");
  el.intercambiar.disparar("click");
  assert.equal(el.desde.value, "F");
  assert.equal(el.hacia.value, "C");
  assert.equal(el.resultado.textContent, "100 °C");
  el.intercambiar.disparar("click");
});

test("Rankine: 100 °C -> 671,67 °R y cero absoluto en °R", () => {
  try {
    el.desde.value = "C";
    el.hacia.value = "R";
    escribir("100");
    assert.equal(el.resultado.textContent, "671,67 °R");
    el.desde.value = "R";
    escribir("-1");
    assert.equal(el.error.hidden, false);
    assert.match(el.error.textContent, /cero absoluto \(0 °R\)/);
  } finally {
    // Restaurar para no afectar a los demás tests
    el.desde.value = "C";
    el.hacia.value = "F";
    escribir("");
    perderFoco();
  }
});

test("botón Instalar aparece con beforeinstallprompt", () => {
  el.instalar.hidden = true;
  let prevenido = false;
  ventana.disparar("beforeinstallprompt", { preventDefault() { prevenido = true; } });
  assert.ok(prevenido);
  assert.equal(el.instalar.hidden, false);
  ventana.disparar("appinstalled");
  assert.equal(el.instalar.hidden, true);
});

test("el anuncio para lectores de pantalla llega con retardo", async () => {
  escribir("0");
  await new Promise((r) => setTimeout(r, 350));
  assert.equal(el.anuncio.textContent, "32 °F");
});
