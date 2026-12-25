export class ErrorApi extends Error {
  constructor(status, codigo, mensaje, datos = {}) {
    super(mensaje);
    Object.assign(this, { status, codigo, datos });
  }
}

export const invalido = (mensaje) => new ErrorApi(400, "invalido", mensaje);

const SLUG = /^[a-z0-9][a-z0-9._-]{0,63}$/; // el mismo que scripts/rrss.py; sin «+», que separa la clave
const FECHA = /^(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}(:\d{2}(\.\d{1,3})?)?(Z|[+-]\d{2}:\d{2})$/;

export function slug(valor, campo) {
  if (typeof valor !== "string" || !SLUG.test(valor)) throw invalido(`${campo} debe ser un identificador estable`);
  return valor;
}

export function texto(valor, campo, max = 200) {
  if (typeof valor !== "string" || !valor.trim() || valor.length > max) {
    throw invalido(`${campo} debe ser texto no vacío de hasta ${max} caracteres`);
  }
  return valor.trim();
}

export function fecha(valor, campo) {
  const partes = typeof valor === "string" ? FECHA.exec(valor) : null;
  const dia = partes && new Date(`${partes[1]}T00:00:00Z`);
  // El segundo control rechaza días que no existen (30 de febrero), que Date corre al mes siguiente.
  if (!partes || Number.isNaN(Date.parse(valor)) || Number.isNaN(dia.getTime())
      || dia.toISOString().slice(0, 10) !== partes[1]) {
    throw invalido(`${campo} debe ser una fecha ISO 8601 con zona horaria`);
  }
  return new Date(valor).toISOString();
}

export function fuentes(valor) {
  if (!Array.isArray(valor) || valor.length > 20) throw invalido("fuentes debe ser una lista de hasta 20 URL");
  return valor.map((entrada) => {
    let url;
    try {
      url = new URL(texto(entrada, "fuentes", 2000));
    } catch {
      throw invalido("fuentes solo admite URL HTTPS sin credenciales");
    }
    if (url.protocol !== "https:" || url.username || url.password) {
      throw invalido("fuentes solo admite URL HTTPS sin credenciales");
    }
    return url.href;
  });
}

export function coste(valor) {
  if (valor === undefined || valor === null) return null; // desconocido, no 0
  if (typeof valor !== "number" || !Number.isFinite(valor) || valor < 0) {
    throw invalido("coste debe ser un número en USD mayor o igual que 0, o null si no se sabe");
  }
  return valor;
}

export function soloCampos(objeto, permitidos, nombre) {
  if (objeto === null || typeof objeto !== "object" || Array.isArray(objeto)) {
    throw invalido(`${nombre} debe ser un objeto JSON`);
  }
  const sobra = Object.keys(objeto).find((clave) => !permitidos.includes(clave));
  if (sobra !== undefined) throw invalido(`${nombre} tiene un campo no admitido: ${sobra.slice(0, 60)}`);
  return objeto;
}

export const CONTENIDO = Object.freeze({
  pilar: (v) => texto(v, "pilar"),
  hecho_id: (v) => texto(v, "hecho_id"),
  fuentes,
  caption: (v) => texto(v, "caption", 4000),
  media_r2: (v) => texto(v, "media_r2", 1000),
  caduca_en: (v) => fecha(v, "caduca_en"),
});
