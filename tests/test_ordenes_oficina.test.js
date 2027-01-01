const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

function oficina() {
  const elementos = new Map(), peticiones = [];
  function elemento(id) {
    if (!elementos.has(id)) {
      elementos.set(id, {
        eventos: {}, open: false, value: "",
        addEventListener(tipo, fn) { (this.eventos[tipo] ||= []).push(fn); },
        showModal() { this.open = true; },
        close() { this.open = false; for (const fn of this.eventos.close || []) fn(); },
        focus() {},
      });
    }
    return elementos.get(id);
  }
  const contexto = vm.createContext({
    $: elemento, esc: String, document: {documentElement: {lang: "es"}},
    crypto: {randomUUID: () => "aaaabbbb-cccc-dddd-eeee-ffff00001111"},
    avisar() {}, cargar: async () => {},
    enviar: async (ruta, cuerpo) => {
      peticiones.push({ruta, cuerpo});
      return contexto.respuesta;
    },
  });
  for (const fichero of ["locales-pr.js", "atencion.js"]) {
    vm.runInContext(readFileSync("oficina/" + fichero, "utf8"), contexto);
  }
  const pr = {numero: 12, commit: "a".repeat(40), ordenable: true, situacion: "listo"};
  const fila = () => contexto.filaPR({pr, clave: "ARQ-1", resumen: "Título"}, new Map());
  contexto.paneles = () => { elemento("atencion").innerHTML = fila(); };
  const boton = {
    dataset: {ordenPr: "cambios", ticket: "ARQ-1", numero: "12", commit: pr.commit},
    isConnected: true, focus() {},
  };
  function abrir() {
    const e = {target: {closest: selector => selector === "button[data-orden-pr]" ? boton : null}};
    // Los listeners de talla y fusión también se registran en la bandeja.
    for (const fn of elemento("atencion").eventos.click) fn(e);
  }
  return {elemento, contexto, pr, fila, abrir, peticiones,
    submit: () => elemento("form-orden-pr").eventos.submit[0]({preventDefault() {}})};
}

test("revela ambos botones con conflicto o checks en rojo y avisa de la publicación", () => {
  const o = oficina();
  for (const situacion of ["conflicto", "rojo"]) {
    o.pr.situacion = situacion;
    assert.match(o.fila(), /data-fusionar="ARQ-1"[^>]+ disabled/);
    for (const accion of ["cambios", "rechazar"]) {
      assert.match(o.fila(), new RegExp(`data-orden-pr="${accion}"[^>]+aria-haspopup="dialog">`));
    }
  }
  o.abrir();
  assert.match(o.elemento("aviso-orden-pr").textContent, /GitHub.*ARQ.*público/);
});

test("conserva el borrador y el commit visto al repintar, muestra el fallo y reintenta con la misma petición", async () => {
  const o = oficina();
  const visto = o.pr.commit;
  o.abrir();
  o.elemento("texto-orden-pr").value = "Cambia el título\ny añade un ejemplo";
  o.pr.commit = "b".repeat(40);
  o.contexto.paneles();
  o.contexto.respuesta = {ok: false, json: async () => ({error: "Fallo de GitHub"})};
  await o.submit();
  assert.equal(o.elemento("estado-orden-pr").textContent, "Fallo de GitHub");
  assert.equal(o.elemento("texto-orden-pr").value, "Cambia el título\ny añade un ejemplo");
  assert.equal(o.peticiones[0].cuerpo.commit, visto);
  o.contexto.respuesta = {ok: true, json: async () => ({})};
  await o.submit();
  assert.equal(o.peticiones[0].cuerpo.peticion, o.peticiones[1].cuerpo.peticion);
  assert.match(o.fila(), /Pedido/);
  assert.equal((o.fila().match(/ disabled/g) || []).length, 3);
  o.pr.peticion = o.peticiones[0].cuerpo.peticion;
  o.pr.orden = "terminada";
  assert.match(o.fila(), /Recogido/);
  assert.doesNotMatch(o.fila(), / disabled/);
});

test("cancelar el formulario y enviar texto vacío o demasiado largo no lanzan una petición", async () => {
  const o = oficina();
  o.abrir();
  for (const valor of ["  ", "a".repeat(2001)]) {
    o.elemento("texto-orden-pr").value = valor;
    await o.submit();
    assert.match(o.elemento("estado-orden-pr").textContent, /2.000/);
  }
  o.elemento("cancelar-orden-pr").onclick();
  assert.equal(o.elemento("orden-pr").open, false);
  assert.deepEqual(o.peticiones, []);
});
