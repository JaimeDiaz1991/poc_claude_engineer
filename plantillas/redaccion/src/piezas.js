import {
  CAMBIOS_PERMITIDOS, ESTADOS, EXIGEN_VIGENCIA, LATERALES, esVueltaAtras, permitida,
} from "./estados.js";
import { claveIdempotencia } from "./publicaciones.js";
import { CONTENIDO, ErrorApi, coste, invalido, slug, soloCampos, texto } from "./validacion.js";

const noExiste = () => new ErrorApi(404, "no_existe", "la pieza no existe");
const caducada = (pieza, ahora) => pieza.caduca_en !== null && pieza.caduca_en <= ahora;
const leer = (fila) => ({ ...fila, fuentes: JSON.parse(fila.fuentes) });

export async function hashContenido(pieza) {
  const contenido = JSON.stringify([
    pieza.version, pieza.tipo, pieza.pilar, pieza.hecho_id, pieza.fuentes, pieza.caption, pieza.media_r2,
    pieza.caduca_en,
  ]);
  const bytes = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(contenido)));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export async function obtener(db, id) {
  const fila = await db.prepare("SELECT * FROM piezas WHERE id = ?").bind(id).first();
  if (!fila) throw noExiste();
  return leer(fila);
}

export async function detalle(db, id) {
  const pieza = await obtener(db, id);
  const eventos = await db.prepare(
    "SELECT estado_anterior, estado_nuevo, actor, motivo, hash_contenido, coste, ts "
    + "FROM eventos WHERE pieza_id = ? ORDER BY id").bind(id).all();
  const { results } = await db.prepare(
    "SELECT * FROM revisiones WHERE pieza_id = ? ORDER BY version").bind(id).all();
  const revisiones = results.map((fila) => ({
    ...fila, nota: JSON.parse(fila.nota), avisos: JSON.parse(fila.avisos), fallo_visual: Boolean(fila.fallo_visual),
  }));
  return { pieza, eventos: eventos.results, revisiones };
}

export function guardarRevision(db, pieza, revision, ahora, guarda = "1 = 1") {
  return db.prepare(
    "INSERT INTO revisiones (pieza_id, version, nota, avisos, modelo, coste, fecha, fallo_visual) "
    + "SELECT id, version, ?, ?, ?, ?, ?, ? FROM piezas WHERE id = ? AND version = ? "
    + "AND estado = 'renderizada' AND " + guarda
    + " ON CONFLICT (pieza_id, version) DO UPDATE SET nota = excluded.nota, avisos = excluded.avisos, "
    + "modelo = excluded.modelo, coste = excluded.coste, fecha = excluded.fecha, fallo_visual = excluded.fallo_visual")
    .bind(revision.nota === null ? null : JSON.stringify(revision.nota),
      JSON.stringify(revision.avisos), revision.modelo, revision.coste, ahora,
      Number(revision.fallo_visual), pieza.id, pieza.version);
}

export async function listar(db, { estado, limite = "50", despues_de: despuesDe = "" }) {
  if (!ESTADOS.includes(estado)) throw invalido("estado no es un estado conocido");
  if (!/^\d{1,3}$/.test(limite) || Number(limite) < 1 || Number(limite) > 100) {
    throw invalido("limite debe estar entre 1 y 100");
  }
  const { results } = await db.prepare("SELECT * FROM piezas WHERE estado = ? AND id > ? ORDER BY id LIMIT ?")
    .bind(estado, despuesDe, Number(limite)).all();
  return { piezas: results.map(leer) };
}

export async function crear(db, datos, ahora) {
  soloCampos(datos, ["id", "tipo", "pilar", "hecho_id", "fuentes", "caduca_en", "coste", "actor"], "la pieza");
  if (!["noticia", "evergreen"].includes(datos.tipo)) throw invalido("tipo debe ser noticia o evergreen");
  const actor = texto(datos.actor, "actor");
  const opcional = (campo, defecto) => (datos[campo] == null ? defecto : CONTENIDO[campo](datos[campo]));
  const pieza = {
    id: slug(datos.id, "id"), tipo: datos.tipo, pilar: CONTENIDO.pilar(datos.pilar), estado: "detectada",
    version: 1, hecho_id: opcional("hecho_id", null), fuentes: opcional("fuentes", []), caption: null,
    media_r2: null, caduca_en: opcional("caduca_en", null), post_id: null, coste: coste(datos.coste),
    creada_en: ahora, actualizada_en: ahora,
  };
  const yaExiste = async () => {
    const previa = await db.prepare("SELECT estado FROM piezas WHERE id = ?").bind(pieza.id).first();
    return previa && new ErrorApi(409, "ya_existe", "ya hay una pieza con ese id", { estado: previa.estado });
  };
  const duplicada = await yaExiste();
  if (duplicada) throw duplicada;
  try {
    await db.batch([
      db.prepare(
        "INSERT INTO piezas (id, tipo, pilar, estado, version, hecho_id, fuentes, caduca_en, coste, creada_en, "
        + "actualizada_en) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
        .bind(pieza.id, pieza.tipo, pieza.pilar, pieza.estado, pieza.version, pieza.hecho_id,
          JSON.stringify(pieza.fuentes), pieza.caduca_en, pieza.coste, ahora, ahora),
      db.prepare(
        "INSERT INTO eventos (pieza_id, estado_anterior, estado_nuevo, actor, motivo, hash_contenido, coste, ts) "
        + "VALUES (?, NULL, ?, ?, NULL, ?, ?, ?)")
        .bind(pieza.id, pieza.estado, actor, await hashContenido(pieza), pieza.coste, ahora),
    ]);
  } catch (error) {
    throw (await yaExiste()) || error; // otra petición la creó entre la consulta y el alta
  }
  return pieza;
}

function comprobarRequisitos(pieza, hasta, ahora) {
  if (EXIGEN_VIGENCIA.has(hasta) && caducada(pieza, ahora)) {
    throw new ErrorApi(409, "caducada", "la pieza ha caducado: solo puede salir por un estado lateral");
  }
  if (hasta === "verificada" && pieza.tipo === "noticia" && (!pieza.hecho_id || !pieza.fuentes.length)) {
    throw invalido("una noticia verificada necesita hecho_id y al menos una fuente");
  }
  if (hasta === "redactada" && !pieza.caption) throw invalido("una pieza redactada necesita caption");
  if (hasta === "renderizada" && !pieza.media_r2) throw invalido("una pieza renderizada necesita media_r2");
}

export async function transitar(db, id, datos, { ahora, modo = "aprobacion", revision, exigeRevision = false }) {
  soloCampos(datos, ["estado", "version", "actor", "motivo", "coste", "cambios", "canal", "post_id"], "la transición");
  const hasta = datos.estado;
  if (!ESTADOS.includes(hasta)) throw invalido("estado no es un estado conocido");
  if (!Number.isInteger(datos.version)) throw invalido("version es obligatoria: es la que has visto");
  const actor = texto(datos.actor, "actor");
  const motivo = datos.motivo == null ? null : texto(datos.motivo, "motivo", 1000);
  const gasto = coste(datos.coste);

  const actual = await obtener(db, id);
  const desde = actual.estado;
  if (hasta === "revisada" && exigeRevision && !revision) {
    throw new ErrorApi(409, "revision_obligatoria", "revision_obligatoria");
  }
  if (!permitida(desde, hasta)) {
    throw new ErrorApi(409, "transicion_no_permitida", `no se puede pasar de ${desde} a ${hasta}`, { estado: desde });
  }
  if (datos.version !== actual.version) {
    throw new ErrorApi(409, "version_distinta", "la pieza tiene otra versión", { version: actual.version });
  }
  if (desde === "pendiente_aprobacion" && hasta === "programada" && modo !== "veto") {
    throw new ErrorApi(409, "falta_aprobacion", "en modo aprobacion la pieza pasa antes por aprobada");
  }
  const atras = esVueltaAtras(desde, hasta);
  if ((LATERALES.has(hasta) || atras) && !motivo) throw invalido(`motivo es obligatorio para pasar a ${hasta}`);

  const nueva = { ...actual, estado: hasta };
  if (atras) Object.assign(nueva, { version: actual.version + 1, media_r2: null }); // hay que volver a renderizar
  const cambios = soloCampos(datos.cambios ?? {}, CAMBIOS_PERMITIDOS[hasta] ?? [], "cambios");
  for (const [campo, valor] of Object.entries(cambios)) nueva[campo] = CONTENIDO[campo](valor);
  comprobarRequisitos(nueva, hasta, ahora);

  // Con una publicación reservada no se sabe aún si ha salido: solo cabe confirmarla o darla por fallida.
  let guarda = "NOT EXISTS (SELECT 1 FROM publicaciones p WHERE p.pieza_id = piezas.id AND p.estado = 'reservada')";
  let argumentos = [];
  if (hasta === "publicada") {
    nueva.post_id = texto(datos.post_id, "post_id");
    guarda = "EXISTS (SELECT 1 FROM publicaciones p WHERE p.clave = ? AND p.estado = 'reservada')";
    argumentos = [claveIdempotencia(id, datos.canal, actual.version)];
  } else if (datos.canal !== undefined || datos.post_id !== undefined) {
    throw invalido("canal y post_id solo se admiten al pasar a publicada");
  } else if (hasta === "fallida") {
    guarda = "1 = 1";
  }

  // db.batch es una transacción: con la misma condición, o se escriben el evento y el cambio o ninguno.
  const condicion = `piezas.id = ? AND piezas.estado = ? AND piezas.version = ? AND ${guarda}`;
  const valores = [id, desde, actual.version, ...argumentos];
  const sentencias = [
    db.prepare(
      "INSERT INTO eventos (pieza_id, estado_anterior, estado_nuevo, actor, motivo, hash_contenido, coste, ts) "
      + `SELECT id, estado, ?, ?, ?, ?, ?, ? FROM piezas WHERE ${condicion}`)
      .bind(hasta, actor, motivo, await hashContenido(nueva), gasto, ahora, ...valores),
    db.prepare(
      "UPDATE piezas SET estado = ?, version = ?, pilar = ?, hecho_id = ?, fuentes = ?, caption = ?, media_r2 = ?, "
      + "caduca_en = ?, post_id = ?, actualizada_en = ?, "
      + `coste = CASE WHEN ? IS NULL THEN coste ELSE COALESCE(coste, 0) + ? END WHERE ${condicion}`)
      .bind(hasta, nueva.version, nueva.pilar, nueva.hecho_id, JSON.stringify(nueva.fuentes), nueva.caption,
        nueva.media_r2, nueva.caduca_en, nueva.post_id, ahora, gasto, gasto, ...valores),
  ];
  if (hasta === "publicada" || hasta === "fallida") {
    sentencias.push(db.prepare(
      "UPDATE publicaciones SET estado = ?, post_id = ?, actualizada_en = ? WHERE pieza_id = ? AND version = ? "
      + "AND estado = 'reservada' AND EXISTS (SELECT 1 FROM piezas WHERE id = ? AND estado = ?)"
      + (hasta === "publicada" ? " AND clave = ?" : ""))
      .bind(hasta === "publicada" ? "confirmada" : "fallida", hasta === "publicada" ? nueva.post_id : null, ahora,
        id, actual.version, id, hasta, ...argumentos));
  }
  if (revision) sentencias.unshift(guardarRevision(db, actual, revision, ahora, guarda));
  const resultados = await db.batch(sentencias);
  if (resultados[revision ? 2 : 1].meta.changes !== 1) {
    const reservada = await db.prepare(
      "SELECT 1 AS si FROM publicaciones WHERE pieza_id = ? AND estado = 'reservada'").bind(id).first();
    if (hasta === "publicada" && !reservada) {
      throw new ErrorApi(409, "sin_reserva", "no hay una publicación reservada para ese canal y versión");
    }
    if (reservada) {
      throw new ErrorApi(409, "publicacion_en_curso", "hay una publicación reservada sin resolver");
    }
    throw new ErrorApi(409, "conflicto", "la pieza cambió mientras tanto: vuelve a leerla");
  }
  return obtener(db, id);
}
