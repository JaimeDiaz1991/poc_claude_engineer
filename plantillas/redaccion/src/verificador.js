const TOKENS_ESQUEMA = /[a-z\d+.-]+/gi;
const DOMINIOS = /[\p{L}\d-]+(?:\.[\p{L}\d-]+)*/gu;
const ENLACE = /www\.[^\s<>"']+|\b(?:[\p{L}\d-]+\.)+[\p{L}]{2,}(?:\/[^\s<>"']*)?/iuy;
const CUERPO_ENLACE = /[^\s<>"']+/y;
const DATOS = /\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)(?:\s+de\s+\d{4})?|[+−-]?(?:[$€£]\s*)?\d+(?:[.,:/-]\d+)*(?:[ \u00a0]\d{3}\b)*(?:\s*(?:[$€£%]|EUR\b|USD\b|GBP\b|euros?\b|[ap]\.?m\.?\b))?/giu;
const PALABRAS = /\p{L}[\p{L}\p{M}]*/gu;
const normalizar = (texto) => texto.normalize("NFC").toLowerCase().replace(/\s+/g, " ").trim();

function futura(fecha, zona, ahora) {
  // El offset desambigua las horas repetidas durante el cambio de hora.
  if (typeof zona !== "string" || typeof fecha !== "string"
    || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|[+-]\d\d:\d\d)$/.test(fecha)) return false;
  const instante = Date.parse(fecha);
  if (!(instante > Date.parse(ahora))) return false;
  try {
    const formato = new Intl.DateTimeFormat("en-GB", {
      timeZone: zona, year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
    });
    const partes = Object.fromEntries(formato.formatToParts(instante).map(({ type, value }) => [type, value]));
    const { year, month, day, hour, minute, second } = partes;
    return fecha.slice(0, 19) === [year, month, day].join("-") + "T" + [hour, minute, second].join(":");
  } catch {
    return false;
  }
}

function permitida(url, hosts) {
  try {
    let fin = url.length;
    while (fin > 0 && ".,!?;)]".includes(url[fin - 1])) fin--;
    const destino = new URL(url.slice(0, fin));
    return ["https:", "http:"].includes(destino.protocol) && !destino.username && !destino.password
      && hosts.includes(destino.hostname);
  } catch {
    return false;
  }
}

function extraerEnlaces(texto, urls) {
  const inicios = new Set();
  const esquemas = new Map();
  for (const token of texto.matchAll(TOKENS_ESQUEMA)) {
    const finToken = token.index + token[0].length;
    if (!texto.startsWith("://", finToken)) continue;
    const letra = token[0].search(/[a-z]/i);
    if (letra === -1) continue;
    const inicio = token.index + letra;
    inicios.add(inicio);
    esquemas.set(inicio, finToken + 3);
  }
  for (const prefijo of texto.matchAll(/www\./gi)) inicios.add(prefijo.index);
  for (const dominio of texto.matchAll(DOMINIOS)) {
    if (!dominio[0].includes(".")) continue;
    // Los sufijos del mismo dominio no necesitan otro intento si el primero falla.
    const anterior = dominio.index > 0 ? texto[dominio.index - 1] : "";
    const limite = /\b(?=[\p{L}\d-])/gu;
    limite.lastIndex = anterior.length;
    const inicio = limite.exec(anterior + dominio[0]);
    if (inicio) inicios.add(dominio.index - anterior.length + inicio.index);
  }
  let fin = 0;
  const partes = [];
  for (const inicio of [...inicios].sort((a, b) => a - b)) {
    if (inicio < fin) continue;
    ENLACE.lastIndex = inicio;
    CUERPO_ENLACE.lastIndex = esquemas.get(inicio) ?? texto.length;
    const cuerpo = CUERPO_ENLACE.exec(texto);
    const enlace = cuerpo ?? ENLACE.exec(texto);
    if (!enlace) continue;
    const finEnlace = cuerpo ? CUERPO_ENLACE.lastIndex : ENLACE.lastIndex;
    urls.push(texto.slice(inicio, finEnlace));
    partes.push(texto.slice(fin, inicio), " ");
    fin = finEnlace;
  }
  partes.push(texto.slice(fin));
  return partes.join("");
}

export function verificar(pieza, { perfil, hecho, assets }, ahora) {
  if (typeof pieza.caption !== "string" || typeof hecho?.texto !== "string" || !hecho.texto.trim()
    || !Array.isArray(hecho.fuentes) || hecho.id !== pieza.hecho_id
    || typeof perfil?.marca !== "string" || !perfil.marca.trim()
    || typeof perfil.hojaPersonaje !== "string" || !perfil.hojaPersonaje.trim()
    || !Array.isArray(perfil.hosts)) return ["entrada_invalida"];

  const avisos = new Set();
  const urls = [...pieza.fuentes, ...hecho.fuentes];
  const caption = extraerEnlaces(pieza.caption, urls);
  const fuente = extraerEnlaces(hecho.texto, urls);
  if (urls.some((url) => typeof url !== "string" || !permitida(url, perfil.hosts))) avisos.add("url_no_permitida");

  const datos = new Set((fuente.match(DATOS) ?? []).map(normalizar));
  if ((caption.match(DATOS) ?? []).some((dato) => !datos.has(normalizar(dato)))) avisos.add("dato_no_respaldado");

  const nombres = new Set(([fuente, perfil.marca, perfil.hojaPersonaje].join(" ").match(PALABRAS) ?? []).map(normalizar));
  for (const frase of caption.split(/(?<![.!?\n])[.!?\n]+(?=\s|$)/u)) {
    const palabras = frase.match(PALABRAS) ?? [];
    if (palabras.slice(1).some((palabra) => /^\p{Lu}/u.test(palabra) && !nombres.has(normalizar(palabra)))) {
      avisos.add("dato_no_respaldado");
    }
  }
  if (!futura(hecho.fecha, perfil.zonaHoraria, ahora)) avisos.add("fecha_no_futura");
  if (!Array.isArray(assets) || !assets.some((asset) => asset?.id === pieza.media_r2)
    || assets.some((asset) => typeof asset?.id !== "string" || !asset.id || asset.propio !== true)) {
    avisos.add("asset_no_propio");
  }
  return [...avisos];
}
