// Huella del contenido publicado (web/), usada para vigilar que se sube VERSION en sw.js.
// La línea `const VERSION = "..."` se excluye, para que la huella dependa solo del contenido.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

// fileURLToPath decodifica %20 y similares y da rutas válidas también en Windows
export const RAIZ = fileURLToPath(new URL("..", import.meta.url));
export const WEB = join(RAIZ, "web");
export const SELLO = join(RAIZ, "tests-js", "sello-sw.json");
const RE_VERSION = /^const VERSION = "([^"]+)";$/m;

/** Rutas relativas a web/ ("app.js", "iconos/icono-192.png"...), ordenadas, sin ocultos. */
export function archivosWeb(dir = WEB) {
  const salida = [];
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    if (e.name.startsWith(".")) continue;
    const ruta = join(dir, e.name);
    if (e.isDirectory()) salida.push(...archivosWeb(ruta));
    else salida.push(relative(WEB, ruta).split(sep).join("/"));
  }
  return salida.sort();
}

export function versionSw() {
  const m = readFileSync(join(WEB, "sw.js"), "utf8").match(RE_VERSION);
  if (!m) throw new Error('sw.js debe contener una línea `const VERSION = "...";`');
  return m[1];
}

export function huellaWeb() {
  const hash = createHash("sha256");
  for (const archivo of archivosWeb()) {
    let datos = readFileSync(join(WEB, archivo));
    if (archivo === "sw.js") datos = Buffer.from(datos.toString("utf8").replace(RE_VERSION, ""));
    hash.update(archivo + "\0").update(datos).update("\0");
  }
  return hash.digest("hex");
}
