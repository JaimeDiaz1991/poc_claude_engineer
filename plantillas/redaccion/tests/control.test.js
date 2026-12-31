import assert from "node:assert/strict";
import test from "node:test";
import { inicios } from "../src/control.js";
import { reservarPublicacion } from "../src/publicaciones.js";
import { entorno } from "./apoyo.js";

// Enero de 2030: el 7 es lunes; Madrid va en UTC+1.
const LUNES = "2030-01-07T10:00:00.000Z";

async function preparar(extra, total = 6) {
  const t = entorno(extra);
  for (let i = 1; i <= total; i++) await t.alta({ id: `p${i}` });
  t.env.DB.sqlite.exec("UPDATE piezas SET estado = 'aprobada', caption = 'Hola', media_r2 = 'v/1.mp4'");
  t.reservar = (n, ahora = LUNES, canal = "instagram") =>
    reservarPublicacion(t.env, { piezaId: `p${n}`, canal, version: 1 }, ahora);
  // El orden que seguirá el publicador: reservar y, solo con `nueva`, llamar al canal.
  t.llamadas = [];
  t.publicar = async (n, ahora) => { if ((await t.reservar(n, ahora)).nueva) t.llamadas.push(n); };
  t.pausa = (pausa) => t.pedir("POST", "/control/pausa", { pausa, actor: "jaime" });
  t.total = () => t.env.DB.sqlite.prepare("SELECT COUNT(*) AS n FROM publicaciones").get().n;
  return t;
}

test("con la pausa activa no se llama al publicador y al reanudar no se duplica", async () => {
  const t = await preparar();
  assert.equal((await t.pausa(true)).pausa, true);
  await assert.rejects(t.publicar(1), { status: 409, codigo: "en_pausa" });
  t.env.DB.sqlite.exec("UPDATE piezas SET estado = 'programada' WHERE id = 'p2'");
  await assert.rejects(t.publicar(2), { codigo: "en_pausa" });
  assert.deepEqual([t.llamadas, t.total()], [[], 0]);
  assert.equal((await t.pedir("GET", "/piezas/p1")).pieza.estado, "aprobada");
  assert.equal((await t.pedir("GET", "/salud")).pausa, true);
  await t.pausa(false);
  await t.publicar(1);
  await t.publicar(1);
  assert.deepEqual([t.llamadas, t.total()], [[1], 1]);
});

test("repetir una reserva vale en pausa, con el tope lleno y sin configuración; confirmar también", async () => {
  const t = await preparar();
  await t.reservar(1);
  await t.pausa(true);
  assert.equal((await t.reservar(1)).nueva, false);
  delete t.env.ZONA_HORARIA;
  assert.equal((await t.reservar(1)).nueva, false);
  assert.equal((await t.mover("publicada", { canal: "instagram", post_id: "9" })).status, 200);
});

test("tope diario en la zona del perfil, por canal", async () => {
  const t = await preparar();
  await t.reservar(1, "2030-01-07T23:00:00.000Z"); // 00:00 del martes en Madrid
  await assert.rejects(t.reservar(2, "2030-01-08T22:59:59.999Z"), { codigo: "tope_diario" });
  assert.equal((await t.reservar(3, "2030-01-08T22:00:00.000Z", "otro")).nueva, true);
  assert.equal((await t.reservar(2, "2030-01-08T23:00:00.000Z")).nueva, true);
});

test("tope semanal: la quinta no sale hasta el lunes, y la semana cruza de año", async () => {
  const t = await preparar();
  // Lunes 31 de diciembre de 2029 a domingo 6 de enero de 2030.
  for (const [n, dia] of [[1, "2029-12-31"], [2, "2030-01-01"], [3, "2030-01-02"], [4, "2030-01-03"]]) {
    await t.reservar(n, `${dia}T10:00:00.000Z`);
  }
  await assert.rejects(t.reservar(5, "2030-01-06T22:59:00.000Z"), { codigo: "tope_semanal" });
  assert.equal((await t.reservar(5, "2030-01-06T23:00:00.000Z")).nueva, true);
});

test("las fallidas no cuentan y las confirmadas sí", async () => {
  const t = await preparar();
  await t.reservar(1);
  await t.mover("fallida", { motivo: "el canal la rechazó" });
  await t.reservar(2);
  t.env.DB.sqlite.exec("UPDATE publicaciones SET estado = 'confirmada' WHERE pieza_id = 'p2'");
  await assert.rejects(t.reservar(3), { codigo: "tope_diario" });
});

test("dos intentos simultáneos con un solo hueco: solo uno reserva", async () => {
  const t = await preparar();
  const r = await Promise.allSettled([t.reservar(1), t.reservar(2)]);
  assert.deepEqual(r.map((x) => x.status).sort(), ["fulfilled", "rejected"]);
  assert.equal(r.find((x) => x.status === "rejected").reason.codigo, "tope_diario");
  assert.equal(t.total(), 1);
});

test("topes configurables; 0 cierra el canal", async () => {
  const t = await preparar({ TOPES: '{"instagram": {"dia": 2}, "otro": {"dia": 0}}' });
  await t.reservar(1);
  await t.reservar(2);
  await assert.rejects(t.reservar(3), { codigo: "tope_diario" });
  await assert.rejects(t.reservar(3, LUNES, "otro"), { codigo: "tope_diario" });
  assert.equal((await t.reservar(3, LUNES, "constructor")).nueva, true);
});

test("configuración inválida o pausa ilegible: no se reserva", async () => {
  for (const extra of [
    { ZONA_HORARIA: undefined }, { ZONA_HORARIA: "" }, { ZONA_HORARIA: "Marte/Olimpo" },
    { TOPES: "{" }, { TOPES: "" }, { TOPES: null }, { TOPES: [] }, { TOPES: { instagram: 1 } },
    { TOPES: { instagram: { dia: -1 } } }, { TOPES: { instagram: { semana: 1.5 } } },
    { TOPES: { instagram: { dias: 1 } } }, { TOPES: { Instagram: { dia: 0 } } }, { TOPES: { otro: { dia: "1" } } },
  ]) {
    const t = await preparar(extra);
    await assert.rejects(t.reservar(1), { codigo: "configuracion_invalida" }, JSON.stringify(extra));
    assert.equal(t.total(), 0);
  }
  const t = await preparar();
  t.env.DB.sqlite.exec("DELETE FROM control");
  await assert.rejects(t.reservar(1), { codigo: "en_pausa" });
  assert.equal((await t.pedir("GET", "/control/pausa")).pausa, true);
  assert.equal(t.total(), 0);
});

test("la pausa arranca inactiva y cada cambio aceptado queda auditado sin poder tocarlo", async () => {
  const t = await preparar();
  assert.deepEqual(await t.pedir("GET", "/control/pausa"), { status: 200, pausa: false, evento: null });
  const eventos = () => t.env.DB.sqlite.prepare("SELECT pausa, actor, motivo FROM control_eventos").all()
    .map((f) => ({ ...f }));
  assert.equal((await t.pedir("POST", "/control/pausa", { pausa: true, actor: "x" }, { token: "" })).status, 401);
  for (const mal of [{ pausa: "true", actor: "x" }, { pausa: true }, { pausa: true, actor: "x", otro: 1 }]) {
    assert.equal((await t.pedir("POST", "/control/pausa", mal)).status, 400);
  }
  assert.deepEqual(eventos(), []);
  await t.pedir("POST", "/control/pausa", { pausa: true, actor: "jaime", motivo: "dato erróneo" });
  assert.deepEqual(eventos(), [{ pausa: 1, actor: "jaime", motivo: "dato erróneo" }]);
  assert.throws(() => t.env.DB.sqlite.exec("UPDATE control_eventos SET actor = 'y'"), /solo alta/);
  assert.throws(() => t.env.DB.sqlite.exec("DELETE FROM control_eventos"), /solo alta/);
});

test("comienzos de día y semana con cambios de hora", () => {
  assert.deepEqual(inicios("Europe/Madrid", "2030-03-31T12:00:00.000Z"),
    { dia: "2030-03-30T23:00:00.000Z", semana: "2030-03-24T23:00:00.000Z" });
  assert.equal(inicios("Europe/Madrid", "2030-04-01T12:00:00.000Z").dia, "2030-03-31T22:00:00.000Z");
  assert.equal(inicios("Europe/Madrid", "2030-10-28T12:00:00.000Z").dia, "2030-10-27T23:00:00.000Z");
  // En Santiago la medianoche se salta: el día empieza a la 01:00 locales.
  assert.equal(inicios("America/Santiago", "2030-09-08T12:00:00.000Z").dia, "2030-09-08T04:00:00.000Z");
});
