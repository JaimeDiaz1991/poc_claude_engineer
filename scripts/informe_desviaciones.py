#!/usr/bin/env python3
"""PoC (ARQ-107): desviación previsto vs real por ticket y talla. Solo lee; no escribe en ninguna fuente.

- Previsto: campo de Jira «Presupuesto (EUR)» (coste medio de la talla, fijado una sola vez).
- Real: suma de `coste` ($eq) de TODAS las ejecuciones del ticket en consumo.jsonl (sin filtro de fechas,
  con reintentos, correcciones, refinado, validación y retrospectiva), pasada a EUR con los factores actuales.
- Talla: la primera registrada en el log.
- Desviación = real - previsto; % sobre el previsto. Por talla se calcula sobre las sumas.
- Un ticket con alguna ejecución sin coste no es comparable: una suma parcial daría un real de menos.

  informe_desviaciones.py --jira EXPORTACION.json [--log consumo.jsonl] [--json]

EXPORTACION.json es la respuesta de la búsqueda REST (/rest/api/3/search/jql) con `fields=*navigable&expand=names`
(un objeto, o una lista con todas sus páginas).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import costes  # noqa: E402

LOG = Path(__file__).resolve().parent.parent / "logs" / "consumo.jsonl"


def _numero(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def leer_log(ruta: Path) -> list:
    registros = []
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(linea)
        except json.JSONDecodeError:
            continue
        if isinstance(r, dict) and r.get("clave"):
            registros.append(r)
    return registros


def previstos_de_jira(datos) -> dict:
    """{clave: EUR} de la exportación. Falla si el campo no aparece en `names` (falta `expand=names`)."""
    paginas = datos if isinstance(datos, list) else [datos]
    ids = {ident for p in paginas for ident, nombre in (p.get("names") or {}).items()
           if nombre == costes.CAMPO_PRESUPUESTO}
    if not ids:
        raise ValueError(f"la exportación no incluye el campo «{costes.CAMPO_PRESUPUESTO}» en `names`")
    return {i["key"]: i["fields"][c] for p in paginas for i in p.get("issues", [])
            for c in ids if _numero(i.get("fields", {}).get(c))}


def _desviacion(previsto: float, real: float) -> dict:
    return {"previsto_eur": round(previsto, 6), "real_eur": round(real, 6),
            "desviacion_eur": round(real - previsto, 6),
            "desviacion_pct": round((real - previsto) / previsto * 100, 1)}


def informe(registros: list, previstos: dict, factores: costes.Factores) -> dict:
    por_clave: dict = {}
    for r in registros:
        por_clave.setdefault(r["clave"], []).append(r)
    comparables, sin_datos, por_talla = {}, {}, {}
    for clave in sorted(set(por_clave) | set(previstos)):
        rs = sorted(por_clave.get(clave, []), key=lambda r: str(r.get("inicio", "")))
        tallas = [r["talla"] for r in rs if r.get("talla")]
        previsto = previstos.get(clave)
        motivos = []
        if previsto is None or previsto <= 0:
            motivos.append("sin_previsto")
        if not rs or not all(_numero(r.get("coste")) for r in rs):
            motivos.append("sin_real")
        if not tallas:
            motivos.append("sin_talla")
        if motivos:
            sin_datos[clave] = motivos
            continue
        real = costes.a_eur(sum(r["coste"] for r in rs), factores)
        comparables[clave] = {"talla": tallas[0], "talla_cambiada": len(set(tallas)) > 1,
                              "ejecuciones": len(rs), **_desviacion(previsto, real)}
    for talla in sorted({t["talla"] for t in comparables.values()}):
        claves = [c for c, t in comparables.items() if t["talla"] == talla]
        por_talla[talla] = {"claves": claves, **_desviacion(sum(previstos[c] for c in claves),
                                                            sum(comparables[c]["real_eur"] for c in claves))}
    total = len(comparables) + len(sin_datos)
    return {"cobertura": {"tickets": total, "comparables": len(comparables),
                          "pct": round(len(comparables) / total * 100, 1) if total else None},
            "por_ticket": comparables, "por_talla": por_talla, "sin_datos": sin_datos}


def a_texto(inf: dict) -> str:
    def linea(nombre, f):
        return (f"  {nombre:<14} previsto {f['previsto_eur']:.4f}  real {f['real_eur']:.4f}  "
                f"desviación {f['desviacion_eur']:+.4f} EUR ({f['desviacion_pct']:+.1f} %)")

    c = inf["cobertura"]
    lineas = [f"Cobertura: {c['comparables']} de {c['tickets']} tickets comparables", "Por talla:"]
    lineas += [linea(t, f) + f"  [{', '.join(f['claves'])}]" for t, f in inf["por_talla"].items()]
    lineas.append("Por ticket:")
    lineas += [linea(f"{k} ({f['talla']}{', cambió' if f['talla_cambiada'] else ''})", f)
               for k, f in inf["por_ticket"].items()]
    lineas.append("Sin datos suficientes:")
    lineas += [f"  {k}: {', '.join(m)}" for k, m in inf["sin_datos"].items()]
    return "\n".join(lineas)


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--jira", type=Path, required=True)
    ap.add_argument("--log", type=Path, default=LOG)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        previstos = previstos_de_jira(json.loads(a.jira.read_text(encoding="utf-8")))
        inf = informe(leer_log(a.log), previstos, costes.factores_desde_env(os.environ))
    except (OSError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(inf, ensure_ascii=False, indent=2) if a.json else a_texto(inf))
    return 0


if __name__ == "__main__":
    sys.exit(main())
