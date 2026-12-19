#!/usr/bin/env python3
"""Traza por ticket: máquina de estados persistida en LOGS/trazas/<CLAVE>.json.

Etapas: refinado → planificado → construyendo → validando → en_pr → desplegado.
Avanzan de una en una; repetir la actual es idempotente; retroceder no se permite.
Uso: python3 scripts/traza.py ver CLAVE-N [--json] | listar
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from traspasos import _TICKET, _atomico  # noqa: E402

ETAPAS = ("refinado", "planificado", "construyendo", "validando", "en_pr", "desplegado")
SCHEMA = 1
CAMPOS = ("spec", "plan", "commits", "pr_url", "checks", "validacion", "riesgo",
          "despliegue", "coste", "retrospectiva", "execution_id")
MAX_TEXTO = 2000


class ErrorTraza(Exception):
    pass


def _carpeta(logs: Path) -> Path:
    return Path(logs) / "trazas"


def _ruta(logs: Path, ticket: str) -> Path:
    if not isinstance(ticket, str) or not _TICKET.fullmatch(ticket):
        raise ErrorTraza(f"clave de ticket inválida: {ticket!r}")
    # Segunda barrera: la Oficina recibe la clave por URL y nunca debe salir de trazas/
    base = os.path.realpath(_carpeta(logs))
    ruta = os.path.realpath(os.path.join(base, f"{ticket}.json"))
    if not ruta.startswith(base + os.sep):
        raise ErrorTraza(f"la traza de {ticket} queda fuera de {base}")
    return Path(ruta)


def _recortar(v):
    if isinstance(v, str):
        return v[:MAX_TEXTO]
    if isinstance(v, (list, tuple)):
        return [_recortar(x) for x in v][:100]
    if isinstance(v, dict):
        return {str(k)[:60]: _recortar(x) for k, x in list(v.items())[:50]}
    return v


def cargar(logs: Path, ticket: str) -> dict | None:
    """Devuelve la traza o None si no existe. Un JSON corrupto lanza ErrorTraza (no se pisa)."""
    ruta = _ruta(logs, ticket)
    try:
        texto = ruta.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        traza = json.loads(texto)
        if not isinstance(traza, dict) or traza.get("etapa") not in ETAPAS:
            raise ValueError("estructura inesperada")
    except ValueError as e:
        raise ErrorTraza(f"traza corrupta en {ruta}: {e}") from e
    return traza


def etapa_actual(traza: dict | None) -> str | None:
    return traza["etapa"] if traza else None


def avanzar(logs: Path, ticket: str, etapa: str, reiniciar: bool = False, **datos) -> dict:
    if etapa not in ETAPAS:
        raise ErrorTraza(f"etapa desconocida: {etapa!r}")
    traza = cargar(logs, ticket)
    ahora = dt.datetime.now().isoformat(timespec="seconds")
    if traza is None or reiniciar:
        if etapa != ETAPAS[0]:
            raise ErrorTraza(f"una traza nueva empieza en {ETAPAS[0]}, no en {etapa}")
        traza = {"schema_version": SCHEMA, "ticket": ticket, "etapa": etapa,
                 "historial": [{"etapa": etapa, "ts": ahora}]}
    else:
        i, j = ETAPAS.index(traza["etapa"]), ETAPAS.index(etapa)
        if j > i + 1:
            raise ErrorTraza(f"no se puede saltar de {traza['etapa']} a {etapa}")
        if j < i:
            raise ErrorTraza(f"no se puede retroceder de {traza['etapa']} a {etapa}")
        if j == i + 1:
            traza["etapa"] = etapa
            traza["historial"].append({"etapa": etapa, "ts": ahora})
    for k, v in datos.items():
        if k in CAMPOS and v is not None:
            traza[k] = _recortar(v)
    _atomico(_ruta(logs, ticket), traza)
    return traza


def debe_saltar(traza: dict | None, etapa: str) -> bool:
    """¿Ya se completó `etapa`? Es decir, la traza está en una posterior."""
    if not traza or etapa not in ETAPAS:
        return False
    return ETAPAS.index(traza["etapa"]) > ETAPAS.index(etapa)


def resumen(traza: dict) -> str:
    lineas = [f"{traza['ticket']}: etapa {traza['etapa']}"]
    for h in traza.get("historial", []):
        lineas.append(f"  {h['ts']}  {h['etapa']}")
    for k in CAMPOS:
        if k in traza:
            v = traza[k]
            lineas.append(f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}")
    return "\n".join(lineas)


def _logs() -> Path:
    import despachador
    return despachador.LOGS


def main(argv=None, logs: Path | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("ver")
    v.add_argument("ticket")
    v.add_argument("--json", action="store_true")
    sub.add_parser("listar")
    a = ap.parse_args(argv)
    logs = logs or _logs()
    try:
        if a.cmd == "ver":
            traza = cargar(logs, a.ticket)
            if traza is None:
                print(f"No hay traza de {a.ticket}", file=sys.stderr)
                return 1
            print(json.dumps(traza, ensure_ascii=False, indent=2) if a.json else resumen(traza))
            return 0
        carpeta = _carpeta(logs)
        claves = sorted(p.stem for p in carpeta.glob("*.json")) if carpeta.is_dir() else []
        if not claves:
            print("No hay trazas", file=sys.stderr)
            return 1
        for c in claves:
            try:
                print(f"{c}\t{etapa_actual(cargar(logs, c))}")
            except ErrorTraza as e:
                print(f"{c}\tcorrupta ({e})")
        return 0
    except ErrorTraza as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
