import assert from "node:assert/strict";
import test from "node:test";
import { ESTADOS, LATERALES } from "../src/estados.js";
import { reservarPublicacion } from "../src/publicaciones.js";
import { AHORA, PASOS, entorno } from "./apoyo.js";

// Escrita aparte a propósito: si cambia la tabla del motor, este test obliga a mirarlo.
const PERMITIDAS = new Set(`
  detectada>verificada detectada>descartada detectada>caducada detectada>fallida
  verificada>redactada verificada>descartada verificada>caducada verificada>fallida
  redactada>renderizada redactada>descartada redactada>caducada redactada>fallida
  renderizada>revisada renderizada>redactada renderizada>descartada renderizada>rechazada renderizada>caducada
  renderizada>fallida
  revisada>pendiente_aprobacion revisada>redactada revisada>descartada revisada>rechazada revisada>caducada
  revisada>fallida
  pendiente_aprobacion>aprobada pendiente_aprobacion>programada pendiente_aprobacion>redactada
  pendiente_aprobacion>rechazada pendiente_aprobacion>caducada pendiente_aprobacion>fallida
  aprobada>programada aprobada>publicada aprobada>redactada aprobada>rechazada aprobada>caducada aprobada>fallida
  programada>publicada programada>redactada programada>rechazada programada>caducada programada>fallida
  publicada>medida publicada>retirada medida>retirada`.trim().split(/\s+/));

for (const desde of ESTADOS) {
  test(`transiciones desde ${desde}`, async () => {
    for (const hasta of ESTADOS) {
      const t = entorno({ MODO: "veto" });
      await t.alta();
      t.colocar(desde);
      if (hasta === "publicada" && ["aprobada", "programada"].includes(desde)) {
        await reservarPublicacion(t.env.DB, { piezaId: "p1", canal: "instagram", version: 1 }, AHORA);
      }
      const r = await t.mover(hasta, {
        motivo: "prueba", ...(hasta === "publicada" ? { canal: "instagram", post_id: "123" } : {}),
      });
      const permitida = PERMITIDAS.has(`${desde}>${hasta}`);
      assert.equal(r.status, permitida ? 200 : 409, `${desde} > ${hasta}: ${JSON.stringify(r)}`);
      assert.equal(t.eventos().length, permitida ? 2 : 1, `auditoría de ${desde} > ${hasta}`);
      if (!permitida) assert.equal(r.error, "transicion_no_permitida");
    }
  });
}

test("el camino completo deja un evento por paso, con actor, motivo, hash y coste", async () => {
  const t = entorno();
  assert.equal((await t.alta({ coste: 0.5 })).status, 201);
  for (const [estado, datos] of PASOS) assert.equal((await t.mover(estado, datos)).status, 200, estado);
  assert.equal((await t.mover("programada", { coste: 0.25, motivo: "a las 18:00" })).pieza.coste, 0.75);
  await reservarPublicacion(t.env.DB, { piezaId: "p1", canal: "instagram", version: 1 }, AHORA);
  assert.equal((await t.mover("publicada", { canal: "instagram", post_id: "123" })).pieza.post_id, "123");
  assert.equal((await t.mover("medida")).status, 200);

  const { eventos } = await t.pedir("GET", "/piezas/p1");
  assert.deepEqual(eventos.map((e) => e.estado_nuevo),
    ["detectada", ...PASOS.map(([e]) => e), "programada", "publicada", "medida"]);
  assert.deepEqual(eventos.slice(1).map((e) => e.estado_anterior), eventos.slice(0, -1).map((e) => e.estado_nuevo));
  assert.equal(eventos[0].actor, "radar");
  assert.equal(eventos[1].coste, null, "un coste desconocido no es 0");
  assert.equal(eventos[7].motivo, "a las 18:00");
  assert.ok(eventos.every((e) => /^[0-9a-f]{64}$/.test(e.hash_contenido) && e.ts === AHORA));
  assert.notEqual(eventos[1].hash_contenido, eventos[2].hash_contenido, "cambia el texto, cambia el hash");
  assert.equal(eventos[3].hash_contenido, eventos[6].hash_contenido, "lo aprobado es lo renderizado");
});

test("la auditoría no se puede modificar ni borrar", async () => {
  const t = entorno();
  await t.alta();
  assert.throws(() => t.env.DB.sqlite.exec("UPDATE eventos SET actor = 'otro'"), /solo alta/);
  assert.throws(() => t.env.DB.sqlite.exec("DELETE FROM eventos"), /solo alta/);
});

test("las salidas laterales y las vueltas atrás exigen motivo", async () => {
  for (const hasta of [...LATERALES].filter((e) => e !== "retirada").concat("redactada")) {
    const t = entorno();
    await t.alta();
    t.colocar("revisada");
    assert.equal((await t.mover(hasta)).status, 400, hasta);
    assert.equal(t.eventos().length, 1);
  }
});

test("editar crea otra versión, quita el vídeo y obliga a repetir la aprobación", async () => {
  const t = entorno();
  await t.alta();
  t.colocar("aprobada");
  const { pieza } = await t.mover("redactada", { motivo: "errata", cambios: { caption: "Hola de nuevo" } });
  assert.deepEqual([pieza.version, pieza.caption, pieza.media_r2], [2, "Hola de nuevo", null]);
  assert.equal((await t.mover("renderizada", { cambios: { media_r2: "v/2.mp4" } })).error, "version_distinta");
  assert.equal((await t.mover("renderizada", { version: 2 })).status, 400, "sin vídeo nuevo no avanza");
});

test("el contenido no cambia después de renderizar", async () => {
  const t = entorno();
  await t.alta();
  t.colocar("pendiente_aprobacion");
  assert.equal((await t.mover("aprobada", { cambios: { caption: "Otro" } })).status, 400);
  assert.equal(t.eventos().length, 1);
});

test("en modo aprobacion no se programa sin aprobar, y un modo desconocido cuenta como aprobacion", async () => {
  for (const MODO of [undefined, "aprobacion", "VETO", "otro"]) {
    const t = entorno({ MODO });
    await t.alta();
    t.colocar("pendiente_aprobacion");
    assert.equal((await t.mover("programada")).error, "falta_aprobacion");
  }
});

test("una pieza caducada no avanza, pero sí puede cerrarse", async () => {
  const t = entorno();
  await t.alta({ caduca_en: "2030-01-01T12:00:00+01:00" });
  const tarde = { ahora: "2030-01-01T11:00:00.000Z" };
  assert.equal((await t.mover("verificada", {}, tarde)).error, "caducada");
  assert.equal((await t.mover("caducada", { motivo: "fuera de plazo" }, tarde)).status, 200);
});

test("una noticia no se verifica sin hecho y fuente", async () => {
  const t = entorno();
  await t.alta({ tipo: "noticia" });
  assert.equal((await t.mover("verificada")).status, 400);
  const cambios = { hecho_id: "h1", fuentes: ["https://fuente.example/nota"] };
  assert.deepEqual((await t.mover("verificada", { cambios })).pieza.fuentes, cambios.fuentes);
});

test("de dos cambios simultáneos solo entra uno y solo queda un evento", async () => {
  const t = entorno();
  await t.alta();
  t.colocar("pendiente_aprobacion");
  const r = await Promise.all([t.mover("aprobada"), t.mover("rechazada", { motivo: "no" })]);
  assert.deepEqual(r.map((x) => x.status).sort(), [200, 409]);
  assert.equal(t.eventos().length, 2);
});
