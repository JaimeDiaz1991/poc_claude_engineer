import { PUBLICABLES } from "./estados.js";
import { ErrorApi, slug } from "./validacion.js";

export const claveIdempotencia = (piezaId, canal, version) =>
  `${slug(piezaId, "pieza_id")}+${slug(canal, "canal")}+${version}`;

/**
 * Guarda la clave de idempotencia ANTES de llamar al publicador. Solo quien recibe `nueva: true` puede publicar.
 * Con `nueva: false` ya hubo un intento: si sigue «reservada», su resultado es incierto y hay que comprobar en el
 * canal si existe, no publicar otra vez.
 */
export async function reservarPublicacion(db, { piezaId, canal, version }, ahora = new Date().toISOString()) {
  const clave = claveIdempotencia(piezaId, canal, version);
  const { meta } = await db.prepare(
    "INSERT INTO publicaciones (clave, pieza_id, canal, version, estado, creada_en, actualizada_en) "
    + "SELECT ?, id, ?, version, 'reservada', ?, ? FROM piezas WHERE id = ? AND version = ? "
    + `AND estado IN (${PUBLICABLES.map(() => "?").join(", ")}) AND (caduca_en IS NULL OR caduca_en > ?) `
    // Una pieza se publica en un solo canal: tiene un único estado y un único post_id.
    + "AND NOT EXISTS (SELECT 1 FROM publicaciones p WHERE p.pieza_id = piezas.id AND p.version = piezas.version) "
    + "ON CONFLICT (clave) DO NOTHING")
    .bind(clave, canal, ahora, ahora, piezaId, version, ...PUBLICABLES, ahora).run();
  const reserva = await db.prepare("SELECT * FROM publicaciones WHERE clave = ?").bind(clave).first();
  if (!reserva) {
    throw new ErrorApi(409, "no_publicable", "la pieza no está aprobada ni programada, ha caducado, cambió de versión o va por otro canal");
  }
  return { ...reserva, nueva: meta.changes === 1 };
}
