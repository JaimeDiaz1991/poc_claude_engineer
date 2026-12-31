"""Previsión de talla y coste a partir de tickets parecidos (ARQ-103).

Complementa a `estimar_talla.py` (que propone la talla antes del reclamo): esta previsión acompaña al plan
y no cambia etiquetas, topes ni presupuestos. Sin coste: ni modelo ni red.

- Comparable: ticket con cierre «fusionado» en el libro de gasto. Su coste real suma todas las llamadas de
  todos sus intentos, en $eq; si alguna no tiene coste medido en $eq, el ticket no sirve para coste.
- Parecido: palabras en común entre el ticket y el plan y resumen guardados del comparable.
- Rango: mínimo y máximo observados (no es un intervalo de confianza).

Uso: python3 scripts/estimar_coste.py CLAVE-N "resumen" ["descripción"] [--logs RUTA]
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
import unicodedata
from pathlib import Path

import gasto

MINIMO_COMPARABLES = 2  # lo mínimo para dar un rango
MAXIMO_COMPARABLES = 5
SIMILITUD_MINIMA = 0.04  # baja: se compara un ticket corto con planes largos
PALABRAS_COMUNES_MINIMAS = 2
ORDEN = ("XS", "S", "M", "L", "XL")
TITULO = "📐 Previsión de talla y coste (histórico)"

_VACIAS = frozenset((
    "cuando", "entonces", "dado", "para", "como", "pero", "porque", "desde", "hasta", "entre", "sobre",
    "este", "esta", "estos", "estas", "debe", "deben", "cada", "todo", "todos", "solo", "tambien", "donde",
    "ticket", "tickets", "criterios", "aceptacion", "contexto", "comportamiento", "esperado", "alcance",
    "fuera", "riesgo", "medio", "spec", "propuesta", "cambio", "cambios", "tests", "test", "scripts",
    "docs", "plan", "anade", "usar", "hace", "tiene", "sin", "con", "que", "los", "las", "del", "una",
))


def _palabras(texto: str) -> frozenset:
    plano = unicodedata.normalize("NFKD", (texto or "").lower()).encode("ascii", "ignore").decode()
    return frozenset(p for p in re.findall(r"[a-z]{3,}", plano) if p not in _VACIAS)


def _texto_guardado(logs: Path, clave: str) -> str:
    try:
        datos = json.loads((logs / "agentes" / clave / "resultado.json").read_text(encoding="utf-8"))
        return f"{datos.get('plan') or ''}\n{datos.get('resumen') or ''}"
    except (OSError, ValueError, AttributeError):
        return ""


def historico(logs) -> list[dict]:
    """Un registro por ticket fusionado: clave, talla, coste en $eq (o None) y palabras."""
    logs = Path(logs)
    tickets: dict[str, list] = {}
    for e in gasto.leer_libro(logs / "gasto"):
        if isinstance(e, dict) and e.get("ticket"):
            tickets.setdefault(e["ticket"], []).append(e)
    salida = []
    for clave, eventos in tickets.items():
        if not any(e.get("origen") == "cierre" and e.get("resultado") == "fusionado" for e in eventos):
            continue
        llamadas = [e for e in eventos if e.get("origen") != "cierre"]
        completo = llamadas and all(
            e.get("unidad") == "eq_usd" and e.get("coste_nativo_micro") is not None
            and e.get("fuente") != "tope_supuesto" for e in llamadas)
        tallas = [e["talla"] for e in sorted(eventos, key=lambda e: e.get("ts") or "") if e.get("talla") in ORDEN]
        salida.append({"clave": clave, "talla": tallas[-1] if tallas else None,
                       "coste": sum(e["coste_nativo_micro"] for e in llamadas) / 1e6 if completo else None,
                       "palabras": _palabras(_texto_guardado(logs, clave))})
    return salida


def comparables(clave: str, texto: str, registros: list[dict]) -> list[dict]:
    """Los más parecidos, con su similitud (coseno sobre conjuntos) y las palabras compartidas."""
    propias, hallados = _palabras(texto), []
    for r in registros:
        comunes = propias & r["palabras"]
        if r["clave"] == clave or len(comunes) < PALABRAS_COMUNES_MINIMAS:
            continue
        similitud = len(comunes) / math.sqrt(len(propias) * len(r["palabras"]))
        if similitud >= SIMILITUD_MINIMA:
            hallados.append(dict(r, similitud=similitud, comunes=sorted(comunes, key=lambda p: (-len(p), p))[:5]))
    hallados.sort(key=lambda r: (-r["similitud"], r["clave"]))
    return hallados[:MAXIMO_COMPARABLES]


def informe(clave: str, texto: str, logs) -> str:
    cercanos = comparables(clave, texto, historico(logs))
    tallas = [r["talla"] for r in cercanos if r["talla"]]
    costes = [r["coste"] for r in cercanos if r["coste"] is not None]
    lineas = [TITULO]
    if len(tallas) >= MINIMO_COMPARABLES:
        # La más frecuente; en empate, la mayor.
        talla = max(set(tallas), key=lambda t: (tallas.count(t), ORDEN.index(t)))
        lineas.append(f"- Talla propuesta: {talla} ({tallas.count(talla)} de {len(tallas)} comparables)")
    else:
        lineas.append(f"- Talla propuesta: sin evidencia suficiente ({len(tallas)} de {MINIMO_COMPARABLES} "
                      "comparables necesarios)")
    if len(costes) >= MINIMO_COMPARABLES:
        lineas.append(f"- Coste previsto: {statistics.median(costes):.2f} $eq (mediana de {len(costes)})")
        lineas.append(f"- Rango observado: {min(costes):.2f}–{max(costes):.2f} $eq")
    else:
        motivo = f"sin evidencia suficiente ({len(costes)} de {MINIMO_COMPARABLES} comparables con coste completo)"
        lineas += [f"- Coste previsto: {motivo}", f"- Rango ($eq): {motivo}"]
    if cercanos:
        lineas.append("- Comparables (fusionados, con palabras en común con este ticket):")
        for r in cercanos:
            coste = "sin coste completo" if r["coste"] is None else f"{r['coste']:.2f} $eq"
            lineas.append(f"  - {r['clave']}: talla {r['talla'] or 'sin talla'}, {coste}, parecido "
                          f"{r['similitud']:.0%}; comparten: {', '.join(r['comunes'])}")
    else:
        lineas.append("- Comparables: ninguno suficientemente parecido")
    return "\n".join(lineas)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("clave")
    p.add_argument("resumen")
    p.add_argument("descripcion", nargs="?", default="")
    p.add_argument("--logs", default=str(Path(__file__).resolve().parent.parent / "logs"))
    a = p.parse_args(argv)
    print(informe(a.clave, f"{a.resumen}\n{a.descripcion}", a.logs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
