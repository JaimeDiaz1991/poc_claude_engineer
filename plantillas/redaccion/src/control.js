// Interruptor de emergencia, topes por canal y zona horaria del perfil. Ante la duda no se publica.
import { ErrorApi, invalido, slug, soloCampos, texto } from "./validacion.js";

export const TOPES_POR_DEFECTO = Object.freeze({ dia: 1, semana: 4 });

const mal = (mensaje) => new ErrorApi(409, "configuracion_invalida", mensaje);
const esObjeto = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** `TOPES` es opcional: {"canal": {"dia": n, "semana": n}}, como objeto o texto JSON. */
export function topes(env, canal) {
  if (env.TOPES === undefined) return TOPES_POR_DEFECTO;
  let todos = env.TOPES;
  if (typeof todos === "string") {
    try {
      todos = JSON.parse(todos);
    } catch {
      throw mal("TOPES no es JSON válido");
    }
  }
  if (!esObjeto(todos)) throw mal("TOPES debe ser un objeto por canal");
  // Se valida todo, no solo el canal pedido: una errata en el nombre de una clave no debe pasar callada.
  for (const [canalConfigurado, valor] of Object.entries(todos)) {
    try {
      slug(canalConfigurado, "canal de TOPES");
    } catch (error) {
      if (!(error instanceof ErrorApi)) throw error;
      throw mal("cada canal de TOPES debe usar un identificador estable en minúsculas");
    }
    const bien = esObjeto(valor) && Object.entries(valor).every(([clave, n]) =>
      Object.hasOwn(TOPES_POR_DEFECTO, clave) && Number.isSafeInteger(n) && n >= 0);
    if (!bien) throw mal("cada tope de TOPES es «dia» o «semana», con un entero mayor o igual que 0");
  }
  return { ...TOPES_POR_DEFECTO, ...(Object.hasOwn(todos, canal) ? todos[canal] : {}) };
}

function calendario(zona) {
  if (typeof zona !== "string" || !zona) throw mal("falta ZONA_HORARIA");
  try {
    return new Intl.DateTimeFormat("en-CA", { timeZone: zona, year: "numeric", month: "2-digit", day: "2-digit" });
  } catch {
    throw mal("ZONA_HORARIA no es una zona horaria válida");
  }
}

/**
 * Comienzo, en UTC, del día y de la semana (lunes) locales de `ahora`. Se busca el primer instante con esa fecha
 * local, así vale aunque el cambio de hora caiga a medianoche y esa hora se salte o se repita.
 */
export function inicios(zona, ahora) {
  const formato = calendario(zona);
  const local = (instante) => formato.format(instante); // AAAA-MM-DD
  const primerInstante = (dia) => {
    const centro = Date.parse(`${dia}T00:00:00Z`);
    let [antes, desde] = [centro - 48 * 3600e3, centro + 48 * 3600e3];
    while (desde - antes > 1) {
      const medio = Math.floor((antes + desde) / 2);
      if (local(medio) < dia) antes = medio;
      else desde = medio;
    }
    return new Date(desde).toISOString();
  };
  const hoy = local(Date.parse(ahora));
  const lunes = new Date(`${hoy}T00:00:00Z`);
  lunes.setUTCDate(lunes.getUTCDate() - (lunes.getUTCDay() + 6) % 7);
  return { dia: primerInstante(hoy), semana: primerInstante(lunes.toISOString().slice(0, 10)) };
}

export async function estadoPausa(db) {
  const fila = await db.prepare("SELECT pausa FROM control WHERE id = 1").first();
  const evento = await db.prepare("SELECT * FROM control_eventos ORDER BY id DESC LIMIT 1").first();
  return { pausa: fila?.pausa !== 0, evento }; // sin fila cuenta como pausado
}

export async function cambiarPausa(db, datos, ahora) {
  soloCampos(datos, ["pausa", "actor", "motivo"], "el cuerpo");
  if (typeof datos.pausa !== "boolean") throw invalido("pausa debe ser true o false");
  const actor = texto(datos.actor, "actor");
  const motivo = datos.motivo === undefined ? null : texto(datos.motivo, "motivo", 500);
  const pausa = Number(datos.pausa);
  await db.batch([
    db.prepare("INSERT INTO control (id, pausa) VALUES (1, ?) ON CONFLICT (id) DO UPDATE SET pausa = excluded.pausa")
      .bind(pausa),
    db.prepare("INSERT INTO control_eventos (pausa, actor, motivo, ts) VALUES (?, ?, ?, ?)")
      .bind(pausa, actor, motivo, ahora),
  ]);
  return estadoPausa(db);
}
