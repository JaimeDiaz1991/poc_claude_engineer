// Registra en tests-js/sello-sw.json la VERSION actual de web/sw.js y la huella de web/.
// Uso: tras cambiar cualquier archivo de web/, sube VERSION en web/sw.js y ejecuta
//   npm run sellar-sw
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { SELLO, huellaWeb, versionSw } from "./huella-sw.mjs";

const actual = { version: versionSw(), huella: huellaWeb() };
const previo = existsSync(SELLO) ? JSON.parse(readFileSync(SELLO, "utf8")) : null;

if (previo && previo.huella !== actual.huella && previo.version === actual.version) {
  console.error(`web/ ha cambiado pero VERSION sigue en "${actual.version}". Súbela en web/sw.js y repite.`);
  process.exit(1);
}
writeFileSync(SELLO, JSON.stringify(actual, null, 2) + "\n");
console.log(`Sello actualizado: VERSION ${actual.version}`);
