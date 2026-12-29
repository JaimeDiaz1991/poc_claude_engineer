import { cambiarPausa, estadoPausa } from "./control.js";
import { crear, detalle, listar, transitar } from "./piezas.js";
import { ErrorApi, invalido } from "./validacion.js";
import { revisar } from "./juez.js";

const MAX_CUERPO = 64 * 1024;
const MIN_TOKEN = 32;

const responder = (status, datos) => Response.json(datos, {
  status,
  headers: { "cache-control": "no-store", ...(status === 401 ? { "www-authenticate": "Bearer" } : {}) },
});

const resumen = async (valor) =>
  new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(valor)));

async function autorizado(request, env) {
  const esperado = env.TOKEN_SERVICIO;
  if (typeof esperado !== "string" || esperado.length < MIN_TOKEN) {
    console.error(`TOKEN_SERVICIO falta o tiene menos de ${MIN_TOKEN} caracteres: se rechaza todo`);
    return false;
  }
  const recibido = /^Bearer (\S+)$/i.exec(request.headers.get("authorization") ?? "")?.[1] ?? "";
  // Se comparan los resúmenes completos para no filtrar por tiempo cuántos caracteres coinciden.
  const [a, b] = await Promise.all([resumen(recibido), resumen(esperado)]);
  return a.reduce((diferencia, byte, i) => diferencia | (byte ^ b[i]), 0) === 0;
}

async function cuerpo(request) {
  if (Number(request.headers.get("content-length")) > MAX_CUERPO) {
    throw new ErrorApi(413, "demasiado_grande", "el cuerpo supera 64 kB");
  }
  const bytes = await request.arrayBuffer();
  if (bytes.byteLength > MAX_CUERPO) throw new ErrorApi(413, "demasiado_grande", "el cuerpo supera 64 kB");
  try {
    return JSON.parse(new TextDecoder().decode(bytes));
  } catch {
    throw invalido("el cuerpo no es JSON válido");
  }
}

async function salud(db, modo) {
  const { results } = await db.prepare("SELECT estado, COUNT(*) AS total FROM piezas GROUP BY estado").all();
  const { pausa } = await estadoPausa(db);
  return { ok: true, modo, pausa, piezas: Object.fromEntries(results.map((f) => [f.estado, f.total])) };
}

async function enrutar(request, env, ahora) {
  const url = new URL(request.url);
  const modo = env.MODO === "veto" ? "veto" : "aprobacion"; // cualquier otro valor es el modo prudente
  const [recurso, id, accion, ...resto] = url.pathname.slice(1).split("/");
  const ruta = `${request.method} ${[recurso, id && ":id", accion, ...resto].filter((p) => p !== undefined).join("/")}`;
  if (url.pathname === "/control/pausa") {
    if (request.method === "GET") return responder(200, await estadoPausa(env.DB));
    if (request.method === "POST") return responder(200, await cambiarPausa(env.DB, await cuerpo(request), ahora));
  }
  switch (ruta) {
    case "GET salud": return responder(200, await salud(env.DB, modo));
    case "GET piezas": return responder(200, await listar(env.DB, Object.fromEntries(url.searchParams)));
    case "POST piezas": return responder(201, { pieza: await crear(env.DB, await cuerpo(request), ahora) });
    case "GET piezas/:id": return responder(200, await detalle(env.DB, id));
    case "POST piezas/:id/revision":
      return responder(200, await revisar(env.DB, id, await cuerpo(request), {
        ahora, evaluar: env.EVALUAR_REVISION, modelo: env.MODELO_REVISION,
      }));
    case "POST piezas/:id/transiciones":
      return responder(200, { pieza: await transitar(env.DB, id, await cuerpo(request), {
        ahora, modo, exigeRevision: env.EVALUAR_REVISION !== undefined,
      }) });
    default: throw new ErrorApi(404, "ruta_desconocida", "la ruta o el método no existen");
  }
}

export async function atender(request, env, ahora = new Date().toISOString()) {
  try {
    if (!await autorizado(request, env)) return responder(401, { error: "no_autorizado" });
    return await enrutar(request, env, ahora);
  } catch (error) {
    if (error instanceof ErrorApi) {
      return responder(error.status, { error: error.codigo, mensaje: error.message, ...error.datos });
    }
    console.error("error interno", error);
    return responder(500, { error: "interno" });
  }
}

export default { fetch: (request, env) => atender(request, env) };
