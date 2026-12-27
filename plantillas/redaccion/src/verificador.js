const ENLACES = /(?:[a-z][a-z\d+.-]*:\/\/|www\.)[^\s<>"']+|\b(?:[\p{L}\d-]+\.)+[\p{L}]{2,}(?:\/[^\s<>"']*)?/giu;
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
    const destino = new URL(url.replace(/[.,!?;)\]]+$/, ""));
    return ["https:", "http:"].includes(destino.protocol) && !destino.username && !destino.password
      && hosts.includes(destino.hostname);
  } catch {
    return false;
  }
}

export function verificar(pieza, { perfil, hecho, assets }, ahora) {
  if (typeof pieza.caption !== "string" || typeof hecho?.texto !== "string" || !hecho.texto.trim()
    || !Array.isArray(hecho.fuentes) || hecho.id !== pieza.hecho_id
    || typeof perfil?.marca !== "string" || !perfil.marca.trim()
    || typeof perfil.hojaPersonaje !== "string" || !perfil.hojaPersonaje.trim()
    || !Array.isArray(perfil.hosts)) return ["entrada_invalida"];

  const avisos = new Set();
  const urls = [...pieza.fuentes, ...hecho.fuentes, ...(pieza.caption.match(ENLACES) ?? []), ...(hecho.texto.match(ENLACES) ?? [])];
  if (urls.some((url) => typeof url !== "string" || !permitida(url, perfil.hosts))) avisos.add("url_no_permitida");

  const caption = pieza.caption.replace(ENLACES, " ");
  const fuente = hecho.texto.replace(ENLACES, " ");
  const datos = new Set((fuente.match(DATOS) ?? []).map(normalizar));
  if ((caption.match(DATOS) ?? []).some((dato) => !datos.has(normalizar(dato)))) avisos.add("dato_no_respaldado");

  const nombres = new Set(([fuente, perfil.marca, perfil.hojaPersonaje].join(" ").match(PALABRAS) ?? []).map(normalizar));
  for (const frase of caption.split(/[.!?\n]+(?=\s|$)/u)) {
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
