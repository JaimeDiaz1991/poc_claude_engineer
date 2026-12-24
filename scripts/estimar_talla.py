"""Estimación de talla para los tickets que no la tienen (ARQ-26).

Heurística sin coste (ni modelo ni red): longitud, puntos de lista, palabras clave, elementos repetidos
con cardinalidad explícita y número de escenarios de la spec (ARQ-187).
La talla se propone (talla-propuesta-x); el usuario la confirma cambiándola a talla-x.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

PREFIJO_PROPUESTA = "talla-propuesta-"
TALLAS_AUTO = ("XS", "S")                      # las únicas que se pueden aceptar solas
UMBRALES = (("XS", 2), ("S", 8), ("M", 12), ("L", 18))  # puntuación máxima; por encima, XL
PALABRAS_POR_PUNTO = 60
ELEMENTOS_POR_PUNTO = 4
ESCENARIOS_POR_PUNTO = 2
ORDEN = ("XS", "S", "M", "L", "XL")
MARCA_DIVISION = "🤖 Propuesta de división"

# Raíces sin acentos, buscadas al principio de palabra.
GRANDES = ("migra", "refactor", "reescri", "arquitectura", "redisen", "autenticacion", "base de datos",
           "sincroniza", "integracion", "desde cero", "multiusuario", "pagos")
PEQUENAS = ("typo", "errata", "renombra", "color", "icono", "enlace roto", "ignorar", "ortografi")

_PUNTO = re.compile(r"^\s*(?:[*#-]+|\d+[.)])\s+\S", re.MULTILINE)


_REPETIDO = re.compile(r"\b(?:cada un[oa]|(?:para|por|a|de|en) cada|todos los|todas las|un[oa] por un[oa])\b")
_CANTIDAD = re.compile(r"(?<![\w.,:/-])(?<!cada )(\d{1,4})\s+([a-z]{2,})")
# Tras un número, estas palabras no son elementos de una colección.
_NO_ELEMENTOS = frozenset(("ms", "seg", "segundos", "min", "minutos", "horas", "dias", "semanas", "meses", "anos",
                           "veces", "px", "kb", "mb", "gb", "eq", "eur", "euros", "lineas", "palabras",
                           "caracteres", "de", "del", "en", "por", "al", "el", "la", "los", "las", "con", "para",
                           "que", "se", "es", "son", "como", "sin"))


@dataclass(frozen=True)
class Estimacion:
    talla: str                  # XS, S, M, L o XL
    razones: tuple
    sin_descripcion: bool = False


def _normalizar(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()


def _presentes(raices, texto: str) -> list[str]:
    return [r for r in raices if re.search(rf"\b{r}", texto)]


def _elementos(texto: str) -> int:
    """Cardinalidad de la colección sobre la que se repite el trabajo; 0 si no consta.
    Exige en el mismo párrafo la repetición («para cada…») y un número seguido
    de su nombre en plural (así «HTTP 500» no cuenta)."""
    return max((int(n) for parrafo in re.split(r"\n\s*\n", texto) if _REPETIDO.search(parrafo)
                for n, nombre in _CANTIDAD.findall(parrafo)
                if nombre.endswith("s") and nombre not in _NO_ELEMENTOS and int(n) > 1),
               default=0)


def estimar(resumen: str, descripcion: str | None, escenarios: int = 0) -> Estimacion:
    resumen, descripcion = resumen or "", (descripcion or "").strip()
    texto = _normalizar(f"{resumen}\n{descripcion}")
    puntos = len(_PUNTO.findall(descripcion))
    palabras = len(texto.split())
    grandes, pequenas = _presentes(GRANDES, texto), _presentes(PEQUENAS, texto)
    elementos = _elementos(texto)
    nota = (puntos + palabras / PALABRAS_POR_PUNTO + 2 * len(grandes) - 1.5 * len(pequenas)
            + elementos / ELEMENTOS_POR_PUNTO + escenarios / ESCENARIOS_POR_PUNTO)
    talla = next((t for t, maximo in UMBRALES if nota <= maximo), "XL")
    razones = [f"{palabras} palabras", f"{puntos} puntos de lista"]
    if grandes:
        razones.append(f"indicios de trabajo grande: {', '.join(grandes)}")
    if pequenas:
        razones.append(f"indicios de cambio pequeño: {', '.join(pequenas)}")
    if elementos:
        razones.append(f"trabajo repetido sobre {elementos} elementos")
    if escenarios:
        razones.append(f"{escenarios} escenarios de aceptación")
    if not descripcion:
        # Sin descripción no hay base para llamarlo trivial.
        if talla == "XS" and not pequenas:
            talla = "S"
        razones.append("sin descripción: estimación poco fiable")
    return Estimacion(talla, tuple(razones), not descripcion)


def propuesta_division(e: Estimacion, talla: str) -> str | None:
    """Comentario si la estimación supera la talla (y el tope) del ticket; None si cabe."""
    if ORDEN.index(e.talla) <= ORDEN.index(talla):
        return None
    return (f"{MARCA_DIVISION}: la estimación ({e.talla}) supera el tope de la talla {talla} del ticket. "
            f"Motivo: {'; '.join(e.razones)}. Conviene partirlo en tickets más pequeños (uno por entregable). "
            "No se cambia la talla ni se detiene el despacho.")


def necesita_estimacion(etiquetas, bloqueo: str) -> bool:
    """False si ya tiene talla o propuesta (cualquier «talla-*») o está bloqueado."""
    return not any(e.lower() == bloqueo or e.lower().startswith("talla-") for e in etiquetas or ())


def decidir(e: Estimacion, aceptar_auto: bool) -> tuple[str, str]:
    """(etiqueta a poner, comentario) para una estimación."""
    razones = "; ".join(e.razones)
    minuscula = e.talla.lower()
    if aceptar_auto and e.talla in TALLAS_AUTO and not e.sin_descripcion:
        return (f"talla-{minuscula}",
                f"🤖 Talla {e.talla} aceptada automáticamente (aceptar_talla_auto). Motivo: {razones}. "
                "Si no es correcta, cambia la etiqueta.")
    etiqueta = PREFIJO_PROPUESTA + minuscula
    comentario = f"🤖 Talla propuesta: {e.talla}. Motivo: {razones}. "
    if e.talla == "XL":
        comentario += ("Conviene partirlo en tickets más pequeños (uno por entregable) y ponerle talla "
                       "a cada uno; los XL no se despachan.")
    else:
        comentario += (f"Para confirmarla, cambia la etiqueta {etiqueta} por talla-{minuscula} "
                       "(o por la talla que prefieras).")
    return etiqueta, comentario
