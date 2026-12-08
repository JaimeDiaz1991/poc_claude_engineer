"""Estimación de talla para los tickets que no la tienen (CONV-26).

Heurística sin coste (ni modelo ni red): longitud, puntos de lista y palabras clave.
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

# Raíces sin acentos, buscadas al principio de palabra.
GRANDES = ("migra", "refactor", "reescri", "arquitectura", "redisen", "autenticacion", "base de datos",
           "sincroniza", "integracion", "desde cero", "multiusuario", "pagos")
PEQUENAS = ("typo", "errata", "renombra", "color", "icono", "enlace roto", "ignorar", "ortografi")

_PUNTO = re.compile(r"^\s*(?:[*#-]+|\d+[.)])\s+\S", re.MULTILINE)


@dataclass(frozen=True)
class Estimacion:
    talla: str                  # XS, S, M, L o XL
    razones: tuple
    sin_descripcion: bool = False


def _normalizar(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()


def _presentes(raices, texto: str) -> list[str]:
    return [r for r in raices if re.search(rf"\b{r}", texto)]


def estimar(resumen: str, descripcion: str | None) -> Estimacion:
    resumen, descripcion = resumen or "", (descripcion or "").strip()
    texto = _normalizar(f"{resumen}\n{descripcion}")
    puntos = len(_PUNTO.findall(descripcion))
    palabras = len(texto.split())
    grandes, pequenas = _presentes(GRANDES, texto), _presentes(PEQUENAS, texto)
    nota = puntos + palabras / PALABRAS_POR_PUNTO + 2 * len(grandes) - 1.5 * len(pequenas)
    talla = next((t for t, maximo in UMBRALES if nota <= maximo), "XL")
    razones = [f"{palabras} palabras", f"{puntos} puntos de lista"]
    if grandes:
        razones.append(f"indicios de trabajo grande: {', '.join(grandes)}")
    if pequenas:
        razones.append(f"indicios de cambio pequeño: {', '.join(pequenas)}")
    if not descripcion:
        # Sin descripción no hay base para llamarlo trivial.
        if talla == "XS" and not pequenas:
            talla = "S"
        razones.append("sin descripción: estimación poco fiable")
    return Estimacion(talla, tuple(razones), not descripcion)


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
