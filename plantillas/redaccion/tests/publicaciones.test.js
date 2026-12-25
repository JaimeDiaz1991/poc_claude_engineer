import assert from "node:assert/strict";
import test from "node:test";
import { claveIdempotencia, reservarPublicacion } from "../src/publicaciones.js";
import { AHORA, entorno } from "./apoyo.js";

const aprobada = async (datos) => {
  const t = entorno();
  await t.alta(datos);
  t.colocar("aprobada");
  t.reservar = (extra = {}, ahora = AHORA) =>
    reservarPublicacion(t.env.DB, { piezaId: "p1", canal: "instagram", version: 1, ...extra }, ahora);
  t.filas = () => t.env.DB.sqlite.prepare("SELECT clave, estado, post_id FROM publicaciones").all()
    .map((f) => ({ ...f }));
  return t;
};

test("la clave es pieza_id+canal+version y no admite separadores ambiguos", () => {
  assert.equal(claveIdempotencia("p1", "instagram", 3), "p1+instagram+3");
  assert.throws(() => claveIdempotencia("p1+x", "instagram", 1));
  assert.throws(() => claveIdempotencia("p1", undefined, 1));
});

test("solo el primer intento puede publicar, aunque lleguen a la vez", async () => {
  const t = await aprobada();
  const intentos = await Promise.all([t.reservar(), t.reservar(), t.reservar()]);
  assert.equal(intentos.filter((r) => r.nueva).length, 1);
  assert.deepEqual(t.filas(), [{ clave: "p1+instagram+1", estado: "reservada", post_id: null }]);
});

test("no se marca publicada sin reserva previa del mismo canal", async () => {
  const t = await aprobada();
  const datos = { canal: "instagram", post_id: "123" };
  assert.equal((await t.mover("publicada", datos)).error, "sin_reserva");
  await t.reservar({ canal: "otro" });
  assert.equal((await t.mover("publicada", datos)).status, 409);
  assert.equal(t.eventos().length, 1);
});

test("confirmar guarda el post_id y un reintento posterior no vuelve a publicar", async () => {
  const t = await aprobada();
  await t.reservar();
  assert.equal((await t.mover("publicada", { canal: "instagram", post_id: "123" })).status, 200);
  assert.deepEqual(t.filas(), [{ clave: "p1+instagram+1", estado: "confirmada", post_id: "123" }]);
  const repetida = await t.reservar();
  assert.deepEqual([repetida.nueva, repetida.estado, repetida.post_id], [false, "confirmada", "123"]);
});

test("con una publicación en curso no se edita, rechaza ni caduca", async () => {
  const t = await aprobada();
  await t.reservar();
  for (const hasta of ["redactada", "rechazada", "caducada", "programada"]) {
    assert.equal((await t.mover(hasta, { motivo: "x" })).error, "publicacion_en_curso", hasta);
  }
  assert.equal((await t.mover("fallida", { motivo: "el canal la rechazó" })).status, 200);
  assert.equal(t.filas()[0].estado, "fallida");
  assert.equal((await t.reservar()).nueva, false);
});

test("no se reserva sin aprobar, caducada ni con otra versión", async () => {
  const t = await aprobada({ caduca_en: "2030-01-02T00:00:00Z" });
  await assert.rejects(t.reservar({ version: 2 }), { codigo: "no_publicable" });
  await assert.rejects(t.reservar({}, "2030-01-02T00:00:00.000Z"), { codigo: "no_publicable" });
  t.colocar("pendiente_aprobacion");
  await assert.rejects(t.reservar(), { codigo: "no_publicable" });
  assert.deepEqual(t.filas(), []);
});

test("una pieza va por un solo canal", async () => {
  const t = await aprobada();
  await t.reservar();
  await assert.rejects(t.reservar({ canal: "otro" }), { codigo: "no_publicable" });
  assert.equal(t.filas().length, 1);
});
