import assert from "node:assert/strict";
import test from "node:test";
import { TOKEN, entorno } from "./apoyo.js";

const RUTAS = [["GET", "/salud"], ["GET", "/control/pausa"], ["POST", "/control/pausa"], ["GET", "/piezas?estado=detectada"], ["GET", "/piezas/p1"], ["POST", "/piezas"],
  ["POST", "/piezas/p1/transiciones"], ["GET", "/"], ["GET", "/no-existe"]];

test("ninguna ruta responde sin el token correcto", async () => {
  const t = entorno();
  for (const [metodo, ruta] of RUTAS) {
    for (const token of [null, "otro", TOKEN.slice(0, -1), `${TOKEN}x`]) {
      const r = await t.pedir(metodo, ruta, metodo === "POST" ? {} : undefined, { token });
      assert.deepEqual(r, { status: 401, error: "no_autorizado" }, `${metodo} ${ruta}`);
    }
  }
});

test("sin token configurado, o con uno corto, se rechaza todo", async (contexto) => {
  contexto.mock.method(console, "error", () => {});
  for (const TOKEN_SERVICIO of [undefined, "", "corto"]) {
    const t = entorno({ TOKEN_SERVICIO });
    for (const token of [null, "undefined", "corto"]) {
      assert.equal((await t.pedir("GET", "/salud", undefined, { token })).status, 401);
    }
  }
});

test("salud cuenta las piezas y dice el modo", async () => {
  const t = entorno();
  await t.alta();
  assert.deepEqual(await t.pedir("GET", "/salud"),
    { status: 200, ok: true, modo: "aprobacion", pausa: false, piezas: { detectada: 1 } });
});

test("alta: crea en detectada, y repetirla no duplica ni pisa", async () => {
  const t = entorno();
  const { pieza } = await t.alta({ caduca_en: "2030-01-01T12:00:00+01:00" });
  assert.deepEqual([pieza.estado, pieza.version, pieza.coste, pieza.caduca_en],
    ["detectada", 1, null, "2030-01-01T11:00:00.000Z"]);
  const otra = await t.alta({ pilar: "otro" });
  assert.deepEqual([otra.status, otra.error, otra.estado], [409, "ya_existe", "detectada"]);
  const juntas = await Promise.all([t.alta({ id: "p2" }), t.alta({ id: "p2" })]);
  assert.deepEqual(juntas.map((r) => r.status).sort(), [201, 409]);
  assert.equal(t.eventos().length, 2);
});

test("alta: rechaza datos inválidos sin escribir nada", async () => {
  const t = entorno();
  const malos = [{ id: "Con Espacios" }, { id: "a+b" }, { tipo: "otro" }, { pilar: "" }, { actor: undefined },
    { estado: "aprobada" }, { coste: -1 }, { coste: "1" }, { caduca_en: "mañana" }, { caduca_en: "2030-01-01T10:00:00" },
    { caduca_en: "2030-02-30T10:00:00Z" }, { fuentes: "https://a.example" }, { fuentes: ["http://a.example"] },
    { fuentes: ["https://u:p@a.example"] }];
  for (const datos of malos) assert.equal((await t.alta(datos)).status, 400, JSON.stringify(datos));
  for (const cuerpo of ["{", "null", "[]", '"x"']) assert.equal((await t.pedir("POST", "/piezas", cuerpo)).status, 400);
  assert.equal((await t.pedir("POST", "/piezas", "x".repeat(70_000))).status, 413);
  assert.equal(t.eventos().length, 0);
});

test("consulta por estado, con límite y paginada", async () => {
  const t = entorno();
  for (const id of ["a", "b", "c"]) await t.alta({ id });
  const ids = async (consulta) => (await t.pedir("GET", `/piezas?${consulta}`)).piezas.map((p) => p.id);
  assert.deepEqual(await ids("estado=detectada"), ["a", "b", "c"]);
  assert.deepEqual(await ids("estado=detectada&limite=2"), ["a", "b"]);
  assert.deepEqual(await ids("estado=detectada&limite=2&despues_de=b"), ["c"]);
  assert.deepEqual(await ids("estado=publicada"), []);
  for (const mala of ["", "estado=x", "estado=detectada&limite=0", "estado=detectada&limite=101"]) {
    assert.equal((await t.pedir("GET", `/piezas?${mala}`)).status, 400, mala);
  }
});

test("pieza o ruta inexistente da 404 y un fallo interno no cuenta detalles", async (contexto) => {
  contexto.mock.method(console, "error", () => {});
  const t = entorno();
  assert.equal((await t.pedir("GET", "/piezas/nada")).error, "no_existe");
  assert.equal((await t.mover("verificada")).status, 404);
  assert.equal((await t.pedir("DELETE", "/piezas/p1")).error, "ruta_desconocida");
  t.env.DB.sqlite.exec("DROP TABLE eventos");
  assert.deepEqual(await t.alta(), { status: 500, error: "interno" });
  assert.equal((await t.pedir("GET", "/salud")).piezas.detectada, undefined, "sin auditoría no hay alta");
});
