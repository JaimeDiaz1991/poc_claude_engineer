// Consistencia de la PWA: manifest, iconos, precache del service worker y VERSION.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { SELLO, WEB, archivosWeb, huellaWeb, versionSw } from "../scripts/huella-sw.mjs";

const leer = (ruta) => readFileSync(join(WEB, ruta), "utf8");

function listaPrecache() {
  const m = leer("sw.js").match(/const PRECACHE = \[([\s\S]*?)\];/);
  assert.ok(m, "sw.js debe declarar `const PRECACHE = [...]`");
  return [...m[1].matchAll(/"([^"]+)"/g)].map((x) => x[1]);
}

function dimensionesPng(ruta) {
  const b = readFileSync(join(WEB, ruta));
  assert.equal(b.toString("latin1", 1, 4), "PNG", ruta);
  return [b.readUInt32BE(16), b.readUInt32BE(20)];
}

test("manifest válido con lo que exigen Chrome e iOS", () => {
  const m = JSON.parse(leer("manifest.webmanifest"));
  assert.equal(m.name, "Conversor de temperaturas");
  assert.equal(m.short_name, "Temperaturas");
  assert.equal(m.start_url, "./");
  assert.equal(m.scope, "./");
  assert.equal(m.display, "standalone");
  assert.match(m.theme_color, /^#[0-9a-f]{6}$/i);
  assert.match(m.background_color, /^#[0-9a-f]{6}$/i);
  for (const icono of m.icons) {
    assert.ok(existsSync(join(WEB, icono.src)), icono.src);
    const [ancho, alto] = dimensionesPng(icono.src);
    assert.equal(`${ancho}x${alto}`, icono.sizes, icono.src);
  }
  const tamanos = m.icons.filter((i) => (i.purpose ?? "any").includes("any")).map((i) => i.sizes);
  assert.ok(tamanos.includes("192x192") && tamanos.includes("512x512"));
  assert.ok(m.icons.some((i) => i.purpose === "maskable"));
});

test("apple-touch-icon de 180x180", () => {
  assert.deepEqual(dimensionesPng("iconos/apple-touch-icon.png"), [180, 180]);
});

test("el precache contiene exactamente todos los archivos de web/ (salvo sw.js)", () => {
  const precache = listaPrecache();
  assert.ok(precache.includes("./"), "falta ./ en el precache");
  const esperado = archivosWeb().filter((a) => a !== "sw.js").map((a) => `./${a}`);
  assert.deepEqual(precache.filter((p) => p !== "./").sort(), esperado);
});

test("todo recurso local enlazado desde index.html está en el precache", () => {
  const precache = new Set(listaPrecache());
  const html = leer("index.html");
  const refs = [...html.matchAll(/(?:href|src)="([^"#:]+)"/g)].map((m) => m[1]);
  assert.ok(refs.length > 0);
  for (const ref of refs) {
    const ruta = ref.startsWith("./") ? ref : `./${ref}`;
    if (ruta === "./sw.js") continue;
    assert.ok(precache.has(ruta), `${ref} no está en el precache`);
  }
});

test("una sola región viva: el <output> no se anuncia por sí mismo (lo hace #anuncio)", () => {
  const html = leer("index.html");
  const output = html.match(/<output\b[^>]*>/);
  assert.ok(output, "index.html debe tener un <output>");
  // <output> tiene rol implícito status (aria-live polite): se desactiva para no duplicar
  assert.match(output[0], /\baria-live="off"/);
  assert.match(html, /<p id="anuncio"[^>]*aria-live="polite"/);
  assert.equal((html.match(/aria-live="polite"/g) || []).length, 1);
});

test("los desplegables De y A ofrecen Rankine (°R)", () => {
  const html = leer("index.html");
  for (const id of ["desde", "hacia"]) {
    const select = html.match(new RegExp(`<select id="${id}"[\\s\\S]*?</select>`));
    assert.ok(select, `falta <select id="${id}">`);
    assert.match(select[0], /<option value="R"[^>]*>Rankine \(°R\)<\/option>/, id);
  }
});

test("VERSION del service worker subida tras cualquier cambio en web/", () => {
  assert.ok(existsSync(SELLO), "Falta tests-js/sello-sw.json: ejecuta `npm run sellar-sw`");
  const sello = JSON.parse(readFileSync(SELLO, "utf8"));
  const version = versionSw();
  const huella = huellaWeb();
  if (huella !== sello.huella) {
    assert.notEqual(
      version, sello.version,
      `web/ ha cambiado: sube VERSION en web/sw.js (ahora "${version}") y ejecuta \`npm run sellar-sw\``,
    );
    assert.fail(`VERSION subida a "${version}": ejecuta \`npm run sellar-sw\` para registrar el cambio`);
  }
  assert.equal(version, sello.version, "VERSION cambiada sin cambios en web/: ejecuta `npm run sellar-sw`");
});
