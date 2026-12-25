#!/usr/bin/env python3
"""Métricas de la factoría (ARQ-99): fuente única para el informe semanal y la Oficina.

Funciones puras sobre los registros de `logs/consumo.jsonl`. Un dato ausente nunca cuenta como 0:
la métrica devuelve None (sin dato). Campos usados (todos opcionales): `resultado` (ok = PR fusionado o
entregado a una persona para que lo fusione), `minutos` (duración del agente, no de spec-ok a desplegado),
`verde_primera`, `rondas_revisor`, `coste`, `rollback`, `revision_humana`.
Registros con `fase` (validación, correcciones) no son tickets: se ignoran salvo para sumar coste.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

METRICAS = ("exito_primera", "vueltas_revision", "tiempo_ciclo_min", "coste_por_pr",
            "tasa_rollback", "pct_sin_humano")
# Sentido de la mejora: True = más alto es mejor.
MAS_ES_MEJOR = {"exito_primera": True, "vueltas_revision": False, "tiempo_ciclo_min": False,
                "coste_por_pr": False, "tasa_rollback": False, "pct_sin_humano": True}


def _num(x) -> Optional[float]:
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _media(valores: list) -> Optional[float]:
    return round(sum(valores) / len(valores), 4) if valores else None


def _pct(parte: int, total: int) -> Optional[float]:
    return round(100.0 * parte / total, 1) if total else None


def calcular(registros: list) -> dict:
    """Métricas de un conjunto de registros. Devuelve también `n` (tickets) y `fusionados`."""
    tickets = [r for r in registros if isinstance(r, dict) and "fase" not in r]
    fusionados = [r for r in tickets if r.get("resultado") == "ok"]
    con_primera = [r for r in tickets if isinstance(r.get("verde_primera"), bool)]
    rondas = [_num(r.get("rondas_revisor")) for r in tickets]
    ciclos = [_num(r.get("minutos")) for r in fusionados]
    coste_total = sum(_num(r.get("coste")) or 0.0 for r in registros if isinstance(r, dict))
    # Solo cuentan los registros que traen el campo: sin él no se sabe, y no es ni 0 % ni 100 %.
    # Un rollback cuenta aunque el ticket acabara en fallo (la publicación se deshizo)
    rollback = [r["rollback"] for r in tickets if isinstance(r.get("rollback"), bool)
                and (r["rollback"] or r.get("resultado") == "ok")]
    humano = [r["revision_humana"] for r in fusionados if isinstance(r.get("revision_humana"), bool)]
    return {
        "n": len(tickets),
        "fusionados": len(fusionados),
        "exito_primera": _pct(sum(1 for r in con_primera if r["verde_primera"]), len(con_primera)),
        "vueltas_revision": _media([x for x in rondas if x is not None]),
        "tiempo_ciclo_min": _media([x for x in ciclos if x is not None]),
        "coste_por_pr": round(coste_total / len(fusionados), 4) if fusionados else None,
        "tasa_rollback": _pct(sum(rollback), len(rollback)),
        "pct_sin_humano": _pct(len(humano) - sum(humano), len(humano)),
    }


def comparar(antes: dict, despues: dict) -> list:
    """Filas {metrica, antes, despues, delta, veredicto} (mejora|empeora|igual|sin dato)."""
    filas = []
    for m in METRICAS:
        a, d = antes.get(m), despues.get(m)
        if a is None or d is None:
            filas.append({"metrica": m, "antes": a, "despues": d, "delta": None, "veredicto": "sin dato"})
            continue
        delta = round(d - a, 4)
        if delta == 0:
            v = "igual"
        else:
            v = "mejora" if (delta > 0) == MAS_ES_MEJOR[m] else "empeora"
        filas.append({"metrica": m, "antes": a, "despues": d, "delta": delta, "veredicto": v})
    return filas


def leer_registros(ruta: Path) -> list:
    out = []
    if Path(ruta).exists():
        for linea in Path(ruta).read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(linea))
            except ValueError:
                continue
    return out


def main(argv: Optional[list] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    ruta = Path(args[0]) if args else Path(__file__).resolve().parent.parent / "logs" / "consumo.jsonl"
    print(json.dumps(calcular(leer_registros(ruta)), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
