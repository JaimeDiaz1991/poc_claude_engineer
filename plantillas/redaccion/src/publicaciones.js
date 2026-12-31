import { inicios, topes } from "./control.js";
import { PUBLICABLES } from "./estados.js";
import { ErrorApi, slug } from "./validacion.js";

export const claveIdempotencia = (piezaId, canal, version) =>
  `${slug(piezaId, "pieza_id")}+${slug(canal, "canal")}+${version}`;

// Una pieza se publica en un solo canal: tiene un único estado y un único post_id.
const ELEGIBLE = "FROM piezas WHERE id = ? AND version = ? "
  + `AND estado IN (${PUBLICABLES.map(() => "?").join(", ")}) AND (caduca_en IS NULL OR caduca_en > ?) `
  + "AND NOT EXISTS (SELECT 1 FROM publicaciones p WHERE p.pieza_id = piezas.id AND p.version = piezas.version)";
const PAUSA = "(SELECT pausa FROM control WHERE id = 1)";
// Una reserva incierta puede haber salido: ocupa hueco igual que una confirmada.
const USADAS = "(SELECT COUNT(*) FROM publicaciones WHERE canal = ? "
  + "AND estado IN ('reservada', 'confirmada') AND creada_en >= ?)";

/**
 * Guarda la clave de idempotencia ANTES de llamar al publicador. Solo quien recibe `nueva: true` puede publicar.
 * Con `nueva: false` ya hubo un intento: si sigue «reservada», su resultado es incierto y hay que comprobar en el
 * canal si existe, no publicar otra vez. La pausa y los topes van en el mismo INSERT, para que dos intentos a la
 * vez no superen un tope; todo paso de publicación tiene que pasar por aquí.
 */
export async function reservarPublicacion(env, { piezaId, canal, version }, ahora = new Date().toISOString()) {
  const db = env.DB;
  const clave = claveIdempotencia(piezaId, canal, version);
  const buscar = () => db.prepare("SELECT * FROM publicaciones WHERE clave = ?").bind(clave).first();
  const previa = await buscar();
  if (previa) return { ...previa, nueva: false };

  const tope = topes(env, canal);
  const desde = inicios(env.ZONA_HORARIA, ahora);
  const elegible = [piezaId, version, ...PUBLICABLES, ahora];
  // En el mismo batch (una transacción), el motivo del rechazo se lee sobre los datos que vio el INSERT.
  const [{ meta }, { results: [motivo] }] = await db.batch([
    db.prepare(
      "INSERT INTO publicaciones (clave, pieza_id, canal, version, estado, creada_en, actualizada_en) "
      + `SELECT ?, id, ?, version, 'reservada', ?, ? ${ELEGIBLE} `
      + `AND ${PAUSA} = 0 AND ${USADAS} < ? AND ${USADAS} < ? `
      + "ON CONFLICT (clave) DO NOTHING")
      .bind(clave, canal, ahora, ahora, ...elegible, canal, desde.dia, tope.dia, canal, desde.semana, tope.semana),
    db.prepare(
      `SELECT EXISTS (SELECT 1 ${ELEGIBLE}) AS elegible, ${PAUSA} AS pausa, ${USADAS} AS dia, ${USADAS} AS semana`)
      .bind(...elegible, canal, desde.dia, canal, desde.semana),
  ]);
  const reserva = await buscar();
  if (reserva) return { ...reserva, nueva: meta.changes === 1 };
  if (motivo.elegible) {
    if (motivo.pausa !== 0) throw new ErrorApi(409, "en_pausa", "la publicación está en pausa: la pieza queda en espera");
    if (motivo.semana >= tope.semana) throw new ErrorApi(409, "tope_semanal", "se alcanzó el tope semanal del canal");
    if (motivo.dia >= tope.dia) throw new ErrorApi(409, "tope_diario", "se alcanzó el tope diario del canal");
  }
  throw new ErrorApi(409, "no_publicable", "la pieza no está aprobada ni programada, ha caducado, cambió de versión o va por otro canal");
}
