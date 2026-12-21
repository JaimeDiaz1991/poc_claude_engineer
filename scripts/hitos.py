"""ARQ-70: calendario de hitos de la oficina. Funciones puras: reciben datos, devuelven la cuadrícula del mes."""
from __future__ import annotations

import calendar
import datetime as dt
import json
import re
from pathlib import Path

RE_MES = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
UMBRALES_GASTO = (2.0, 5.0)  # $eq/día: por debajo de 2 bajo, hasta 5 medio, más alto


def mes_valido(mes: str) -> bool:
    return bool(RE_MES.fullmatch(mes or ""))


def nivel_gasto(total: float) -> str:
    if total <= 0:
        return "nada"
    return "bajo" if total < UMBRALES_GASTO[0] else "medio" if total < UMBRALES_GASTO[1] else "alto"


def leer_hitos_propios(ruta: Path) -> list[dict]:
    """config/hitos.json: lista de {"fecha": "YYYY-MM-DD", "texto": "..."}; lo inválido se ignora."""
    try:
        datos = json.loads(ruta.read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(datos, list):
        return []
    return [{"fecha": h["fecha"], "texto": h["texto"][:80]} for h in datos
            if isinstance(h, dict) and isinstance(h.get("fecha"), str) and isinstance(h.get("texto"), str)
            and re.fullmatch(r"\d{4}-\d{2}-\d{2}", h["fecha"])]


def calendario(mes: str, versiones: list[tuple[str, str]], eventos: list[dict], registros: list[dict],
               cuota: dict | None, franjas: dict | None, propios: list[dict]) -> dict:
    """Cuadrícula de `mes` (YYYY-MM). versiones: (tag, 'YYYY-MM-DD'); eventos: {ts, msg} del log."""
    anyo, nmes = int(mes[:4]), int(mes[5:])
    dias: dict[str, dict] = {}
    for sem in calendar.Calendar(0).monthdatescalendar(anyo, nmes):
        for d in sem:
            if d.month == nmes:
                dias[d.isoformat()] = {"fecha": d.isoformat(), "versiones": [], "bloqueos": [], "gasto": 0.0,
                                       "nivel_gasto": "nada", "reinicio_cuota": [], "hitos": []}
    for tag, fecha in versiones:
        if fecha in dias:
            dias[fecha]["versiones"].append(tag)
    for e in eventos:
        fecha = e["ts"].date().isoformat()
        if fecha in dias and e["msg"].startswith("BLOQUEADO "):
            dias[fecha]["bloqueos"].append(e["msg"][:80])
    for r in registros:
        fecha = str(r.get("inicio") or "")[:10]
        coste = r.get("coste")
        if fecha in dias and isinstance(coste, (int, float)) and not isinstance(coste, bool):
            dias[fecha]["gasto"] += coste
    for d in dias.values():
        d["gasto"] = round(d["gasto"], 4)
        d["nivel_gasto"] = nivel_gasto(d["gasto"])
    for clave, valor in (cuota or {}).items():
        if clave.startswith("reinicio_") and clave.endswith("_ts") and isinstance(valor, int) and not isinstance(valor, bool):
            try:
                fecha = dt.datetime.fromtimestamp(valor).date().isoformat()
            except (OverflowError, OSError, ValueError):
                continue
            if fecha in dias:
                dias[fecha]["reinicio_cuota"].append(clave[len("reinicio_"):-3])
    for h in propios:
        if h["fecha"] in dias:
            dias[h["fecha"]]["hitos"].append(h["texto"])
    return {"mes": mes, "primer_dia_semana": dt.date(anyo, nmes, 1).weekday(), "dias": list(dias.values()),
            "franjas": franjas or {}}
