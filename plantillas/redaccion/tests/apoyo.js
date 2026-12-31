// D1 simulado sobre SQLite en memoria: mismas migraciones, sin red ni wrangler.
import { readFileSync, readdirSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { atender } from "../src/index.js";

const MIGRACIONES = new URL("../migrations/", import.meta.url);
export const TOKEN = "token-de-prueba-".repeat(3);
export const AHORA = "2030-01-01T10:00:00.000Z";

class Sentencia {
  constructor(sqlite, sql, valores = []) { Object.assign(this, { sqlite, sql, valores }); }
  bind(...valores) { return new Sentencia(this.sqlite, this.sql, valores); }
  ejecutar() {
    if (/^SELECT/.test(this.sql)) return { success: true, results: this.filas(), meta: { changes: 0 } };
    const { changes } = this.sqlite.prepare(this.sql).run(...this.valores);
    return { success: true, meta: { changes: Number(changes) } };
  }
  async run() { return this.ejecutar(); }
  filas() { return this.sqlite.prepare(this.sql).all(...this.valores).map((f) => ({ ...f })); }
  async all() { return { results: this.filas() }; }
  async first() { return (await this.all()).results[0] ?? null; }
}

export function baseDatos() {
  const sqlite = new DatabaseSync(":memory:");
  sqlite.exec("PRAGMA foreign_keys = ON");
  for (const nombre of readdirSync(MIGRACIONES).sort()) sqlite.exec(readFileSync(new URL(nombre, MIGRACIONES), "utf8"));
  return {
    sqlite,
    prepare: (sql) => new Sentencia(sqlite, sql),
    async batch(sentencias) {
      sqlite.exec("BEGIN");
      try {
        const resultados = sentencias.map((s) => s.ejecutar());
        sqlite.exec("COMMIT");
        return resultados;
      } catch (error) {
        sqlite.exec("ROLLBACK");
        throw error;
      }
    },
  };
}

export function entorno(extra = {}) {
  const env = { DB: baseDatos(), TOKEN_SERVICIO: TOKEN, ZONA_HORARIA: "Europe/Madrid", ...extra };
  const pedir = async (metodo, ruta, datos, { token = TOKEN, ahora = AHORA } = {}) => {
    const respuesta = await atender(new Request(`https://redaccion.example${ruta}`, {
      method: metodo,
      headers: token ? { authorization: `Bearer ${token}` } : {},
      body: datos === undefined ? undefined : typeof datos === "string" ? datos : JSON.stringify(datos),
    }), env, ahora);
    return { status: respuesta.status, ...(await respuesta.json()) };
  };
  const mover = (estado, datos = {}, opciones) =>
    pedir("POST", "/piezas/p1/transiciones", { estado, version: 1, actor: "prueba", ...datos }, opciones);
  const alta = (datos = {}) =>
    pedir("POST", "/piezas", { id: "p1", tipo: "evergreen", pilar: "consejos", actor: "radar", ...datos });
  // Coloca la pieza en un estado sin recorrer el camino, para probar cada celda de la tabla.
  const colocar = (estado) => env.DB.sqlite.prepare(
    "UPDATE piezas SET estado = ?, caption = 'Hola', media_r2 = 'v/1.mp4' WHERE id = 'p1'").run(estado);
  const eventos = () => env.DB.sqlite.prepare("SELECT * FROM eventos ORDER BY id").all();
  return { env, pedir, mover, alta, colocar, eventos };
}

export const PASOS = [
  ["verificada", {}],
  ["redactada", { cambios: { caption: "Hola" } }],
  ["renderizada", { cambios: { media_r2: "v/1.mp4" } }],
  ["revisada", {}],
  ["pendiente_aprobacion", {}],
  ["aprobada", {}],
];
