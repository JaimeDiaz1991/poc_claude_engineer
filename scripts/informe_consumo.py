#!/usr/bin/env python3
"""Informe de consumo semanal y alertas de presupuesto (ARQ-29).

Lee los logs locales (`logs/consumo.jsonl` y los `CLAVE-N-*.log`) y produce texto, JSON o un HTML
autocontenido (CSS y SVG inline, sin URLs externas ni JS). Solo vale en local: Actions no guarda `logs/`.
Las funciones del núcleo son puras: reciben los datos por parámetro. Un ticket sin talla o sin coste
va a `sin_dato`, nunca se cuenta como 0.

  informe_consumo.py [--por motor|fase|departamento|cubo] [--semana-pasada] [--logs DIR] [--json] [--html [RUTA]] [--alertas] [--epicas]
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import config_despachador  # noqa: E402
import auditoria_gasto
import gasto
import cuadre
import costes  # noqa: E402
import metricas_factoria  # noqa: E402
import presupuesto_epicas  # noqa: E402

UMBRALES = (80, 100)  # % del presupuesto semanal en que se avisa
FALLOS_SEGUIDOS = 3   # nº de ejecuciones seguidas fallidas que disparan una notificación


def _despachador():
    """Carga despachador.py (no es importable limpio); lo reutiliza si ya está cargado."""
    if "despachador" in sys.modules:
        return sys.modules["despachador"]
    spec = importlib.util.spec_from_file_location("despachador", AQUI / "despachador.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["despachador"] = mod
    spec.loader.exec_module(mod)
    return mod


def topes_de_tallas() -> dict:
    return {t.nombre: t.tope for t in _despachador().TALLAS.values()}


def proyecto_de(clave: str) -> str:
    return str(clave).rsplit("-", 1)[0]


def _fecha(r: dict) -> dt.datetime:
    return dt.datetime.fromisoformat(r["inicio"])


def _coste(r: dict) -> Optional[float]:
    c = r.get("coste")
    return c if isinstance(c, (int, float)) and not isinstance(c, bool) else None


# --- Núcleo puro ---------------------------------------------------------------------------
def agrupar(registros: list, desde: dt.datetime, hasta: dt.datetime) -> dict:
    """Gasto de [desde, hasta) por talla, proyecto y ticket. Sin coste o sin talla -> sin_dato."""
    out = {"por_talla": {}, "por_proyecto": {}, "por_ticket": {}, "sin_dato": []}
    for r in registros:
        if not (desde <= _fecha(r) < hasta):
            continue
        clave, coste, talla = r.get("clave", "?"), _coste(r), r.get("talla")
        if coste is None or not talla:
            if clave not in out["sin_dato"]:
                out["sin_dato"].append(clave)
            if coste is None:
                continue
        for grupo, k in (("por_proyecto", proyecto_de(clave)), ("por_ticket", clave),
                         ("por_talla", talla)):
            if k:
                out[grupo][k] = round(out[grupo].get(k, 0.0) + coste, 6)
    return out


def gasto_vs_presupuesto(gastado: float, semana: float, reserva_semana: Optional[float] = None) -> dict:
    """% del presupuesto semanal y % del límite efectivo (la reserva, si recorta el presupuesto)."""
    limite = semana if reserva_semana is None else min(semana, reserva_semana)
    return {"gastado": gastado, "presupuesto": semana, "limite": limite,
            "pct_presupuesto": gastado / semana * 100 if semana else None,
            "pct_limite": gastado / limite * 100 if limite else None}


def topes_superados(registros: list, topes: dict) -> dict:
    """Ejecuciones cuyo coste >= tope de su talla. Talla desconocida o sin coste -> sin_dato."""
    superados, sin_dato = [], []
    for r in registros:
        tope, coste = topes.get(r.get("talla")), _coste(r)
        if tope is None or coste is None:
            sin_dato.append(r.get("clave"))
        elif coste >= tope:
            superados.append({"clave": r.get("clave"), "coste": coste, "tope": tope})
    return {"superados": superados, "sin_dato": sin_dato}


def semanas(registros: list, reinicio: tuple, n: int, ahora: dt.datetime) -> list:
    """Gasto de las últimas n semanas de cuota, la más antigua primero."""
    inicio = _despachador().inicio_semana(ahora, reinicio)
    out = []
    for i in range(n - 1, -1, -1):
        desde = inicio - dt.timedelta(days=7 * i)
        hasta = desde + dt.timedelta(days=7)
        gasto = sum(c for r in registros if desde <= _fecha(r) < hasta and (c := _coste(r)) is not None)
        out.append({"inicio": desde.isoformat(timespec="minutes"), "gasto": round(gasto, 4)})
    return out


def fallidas(registros: list, estados_log: Optional[dict] = None) -> list:
    """Ejecuciones con `limite` true o cuyo log acabó en error/limite (estados_log: {clave: estado})."""
    estados_log = estados_log or {}
    out = []
    for r in registros:
        estado = "limite" if r.get("limite") else estados_log.get(r.get("clave"))
        if estado in ("limite", "error"):
            out.append({"clave": r.get("clave"), "inicio": r.get("inicio"), "estado": estado})
    return out


def intentos_por_ticket(registros: list) -> dict:
    """ARQ-259: {clave: nº de intentos}; correcciones, refinado, validación y retrospectiva no cuentan."""
    fases = _despachador().FASES_SIN_INTENTO
    vistos: dict = {}
    for r in registros:
        if r.get("clave") and r.get("fase") not in fases:
            vistos.setdefault(r["clave"], set()).add(r.get("inicio"))
    return {k: len(v) for k, v in vistos.items()}


def causas_de_fallo(registros: list) -> dict:
    """ARQ-125: {causa: nº} de las ejecuciones fallidas; los registros viejos sin causa cuentan «sin_dato»."""
    cuenta: dict = {}
    for r in registros:
        if r.get("resultado") == "fallo":
            c = r.get("causa_fallo") or "sin_dato"
            cuenta[c] = cuenta.get(c, 0) + 1
    return cuenta


def avisos_e2e(registros: list) -> list:
    """ARQ-125: tickets cuyo agente declaró e2e escritos sin ejecutar."""
    return sorted({r.get("clave") for r in registros if r.get("e2e_sin_ejecutar") and r.get("clave")})


def umbrales(gastado: float, semana: float, previo: list) -> list:
    """Umbrales (80, 100) alcanzados y aún no avisados."""
    if semana <= 0:
        return []
    pct = gastado / semana * 100
    return [u for u in UMBRALES if pct >= u and u not in previo]


# --- Alertas -------------------------------------------------------------------------------
def leer_estado(ruta: Path, inicio: dt.datetime) -> list:
    """Umbrales ya avisados esta semana (el estado de otra semana se ignora)."""
    try:
        e = json.loads(ruta.read_text())
        return list(e["avisados"]) if e.get("semana_inicio") == inicio.isoformat() else []
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def guardar_estado(ruta: Path, inicio: dt.datetime, avisados: list) -> None:
    ruta.write_text(json.dumps({"semana_inicio": inicio.isoformat(), "avisados": sorted(avisados)}))


def comentar_alerta(api: Optional[Callable], clave: Optional[str], texto: str) -> bool:
    """Comenta en el ticket tracker con `api(clave, texto)`. Nunca propaga errores."""
    if api is None or not clave:
        return False
    try:
        api(clave, texto)
        return True
    except Exception:  # noqa: BLE001 - una alerta no puede romper el despachador
        return False


def evaluar_alertas(registros: list, semana: float, inicio: dt.datetime, ruta_estado: Path,
                    clave_tracker: Optional[str] = None, api: Optional[Callable] = None,
                    log: Callable = print) -> list:
    """Avisa (log + comentario opcional) una vez por semana y umbral. Devuelve los umbrales nuevos."""
    gasto = _despachador().gastado(registros, inicio)
    previo = leer_estado(ruta_estado, inicio)
    nuevos = umbrales(gasto, semana, previo)
    for u in nuevos:
        texto = f"Presupuesto semanal al {u} %: {gasto:.2f} de {semana:.2f} $eq"
        log(texto)
        comentar_alerta(api, clave_tracker, texto)
    if nuevos:
        guardar_estado(ruta_estado, inicio, previo + nuevos)
    return nuevos


def notificar(titulo: str, texto: str, activo: bool = False, ejecutar: Callable = subprocess.run,
              plataforma: Optional[str] = None) -> bool:
    """Notificación de macOS (osascript). Solo en darwin y con `notificar` activo; nunca propaga."""
    if not activo or (plataforma or sys.platform) != "darwin":
        return False

    def esc(s: str) -> str:
        return str(s).replace("\\", "\\\\").replace('"', '\\"')

    try:
        ejecutar(["osascript", "-e", f'display notification "{esc(texto)}" with title "{esc(titulo)}"'],
                 check=False, timeout=10)
        return True
    except Exception:  # noqa: BLE001
        return False


# --- Informe -------------------------------------------------------------------------------
def estados_de_logs(directorio: Path) -> dict:
    """{CLAVE: estado} del log más reciente de cada ticket (vía costes.ejecucion_desde_log)."""
    out = {}
    for ruta in sorted(directorio.glob("*-[0-9]*-[0-9]*.log")):
        clave = ruta.stem.rsplit("-", 2)[0]
        out[clave] = costes.ejecucion_desde_log(ruta)["estado"]
    return out


def informe(registros: list, config: config_despachador.Config, ahora: dt.datetime,
            factores: costes.Factores, estados_log: Optional[dict] = None,
            semana_pasada: bool = False) -> dict:
    d = _despachador()
    pres = d.presupuesto_de_config(config)
    inicio = d.inicio_semana(ahora, config.reinicio)
    if semana_pasada:
        inicio -= dt.timedelta(days=7)
    fin = inicio + dt.timedelta(days=7)
    ag = agrupar(registros, inicio, fin)
    total = round(sum(ag["por_ticket"].values()), 6)
    vs = gasto_vs_presupuesto(total, pres.semana, pres.reserva_semana)
    en_semana = [r for r in registros if inicio <= _fecha(r) < fin]
    topes = topes_de_tallas()
    return {
        "semana_inicio": inicio.isoformat(timespec="minutes"), "semana_fin": fin.isoformat(timespec="minutes"),
        "total_usd": total, "total_eur": round(costes.a_eur(total, factores), 4),
        "cuota_pct": round(costes.a_cuota(total, factores), 3),
        "presupuesto": vs,
        "por_talla": ag["por_talla"], "por_proyecto": ag["por_proyecto"], "por_ticket": ag["por_ticket"],
        "sin_dato": ag["sin_dato"],
        "topes": {t: topes[t] for t in topes},
        "topes_superados": topes_superados(en_semana, topes),
        "semanas": semanas(registros, config.reinicio, 4, ahora),
        "fallidas": fallidas(en_semana, estados_log),
        "ejecuciones": len(en_semana),
        "intentos": intentos_por_ticket(en_semana),
        "causas_fallo": causas_de_fallo(en_semana),
        "avisos_e2e": avisos_e2e(en_semana),
        "factoria": metricas_factoria.calcular(en_semana),
    }


TITULO_EPICAS = "Presupuesto por épica (desviación positiva = gasto por encima)"


def _pct(x) -> str:
    return "-" if x is None else f"{x:.0f} %"


def auditoria(logs, ahora, por="motor"):
    raiz = logs / "gasto"
    semana = gasto.semana_cuota(ahora)
    return auditoria_gasto.informe(gasto.leer_libro(raiz), semana, gasto.cargar_tarifas(),
                                   cuadre.cuadrar(semana, raiz), por)


def _tablas(inf):
    datos = inf.get("auditoria", {})
    for nombre, filas in datos.get("secciones", {}).items():
        titulo = f"Gasto semanal {datos['semana']} por {nombre}"
        yield titulo, list(filas[0]) if filas else ["Sin datos"], [
            ["—" if v is None else str(v) for v in fila.values()] for fila in filas]


def a_texto(inf: dict) -> str:
    p = inf["presupuesto"]
    l = [f"Semana {inf['semana_inicio']} -> {inf['semana_fin']}",
         f"Gasto: {inf['total_eur']:.2f} EUR ({inf['cuota_pct']:.1f} % de la cuota) | "
         f"{inf['total_usd']:.2f} $eq de {p['presupuesto']:.2f} ({_pct(p['pct_presupuesto'])}), "
         f"{inf['ejecuciones']} ejecuciones"]
    l.append(f"⚠️ Gasto acumulado de la semana: {inf['total_usd']:.2f} $eq de una cuota semanal de "
             f"{p['presupuesto']:.2f} $eq ({_pct(p['pct_presupuesto'])})")
    for titulo, clave in (("Por proyecto", "por_proyecto"), ("Por talla", "por_talla"), ("Por ticket", "por_ticket")):
        l.append(f"{titulo}:")
        l += [f"  {k:<12}{v:>8.2f} $eq" for k, v in sorted(inf[clave].items(), key=lambda kv: -kv[1])] or ["  (nada)"]
    intentos = inf.get("intentos", {})
    l.append("Intentos por ticket: " + (", ".join(
        f"{k}={v}" for k, v in sorted(intentos.items(), key=lambda kv: (-kv[1], kv[0]))) or "ninguno"))
    l.append("Por semana: " + ", ".join(f"{s['inicio'][:10]} {s['gasto']:.2f}" for s in inf["semanas"]))
    ts = inf["topes_superados"]["superados"]
    l.append("Topes superados: " + (", ".join(f"{t['clave']} ({t['coste']:.2f}>={t['tope']:.2f})" for t in ts) or "ninguno"))
    l.append("Fallidas/cortadas: " + (", ".join(f"{f['clave']} [{f['estado']}]" for f in inf["fallidas"]) or "ninguna"))
    l.append("Causas de fallo: " + (", ".join(f"{k}={v}" for k, v in sorted(inf.get("causas_fallo", {}).items())) or "ninguna"))
    l.append("⚠️ e2e sin ejecutar: " + (", ".join(inf.get("avisos_e2e", [])) or "ninguno"))
    l.append("Sin dato: " + (", ".join(inf["sin_dato"]) or "ninguno"))
    l.append("Factoría: " + ", ".join(f"{k}={v}" for k, v in inf.get("factoria", {}).items()))
    if "por_epica" in inf:
        l.append(TITULO_EPICAS + ":")
        if inf["por_epica"] is None:
            l.append("  no disponible (fallo al leer Jira)")
        else:
            filas = presupuesto_epicas.filas(inf["por_epica"])
            l += [" | ".join(f) for f in [presupuesto_epicas.COLUMNAS, *filas]] if filas else ["  (nada)"]
    for titulo, columnas, filas in _tablas(inf):
        l.extend([titulo, " | ".join(columnas), *(" | ".join(f) for f in filas)])
    return "\n".join(l)


# --- HTML autocontenido --------------------------------------------------------------------
def _barras(items: list, ancho: int = 560, titulo: str = "", unidad: str = "$eq") -> str:
    """SVG de barras horizontales para [(etiqueta, valor, marca_opcional)]. Sin JS ni recursos externos."""
    if not items:
        return "<p>Sin datos.</p>"
    maximo = max(max(v, m or 0) for _, v, m in items) or 1
    alto = 22 * len(items) + 8
    filas = []
    for i, (et, v, m) in enumerate(items):
        y = 4 + i * 22
        w = v / maximo * (ancho - 250)
        filas.append(f'<text x="0" y="{y + 13}" font-size="11" fill="currentColor">{html.escape(str(et))}</text>'
                     f'<rect x="150" y="{y}" width="{w:.1f}" height="16" fill="#3b82f6"/>'
                     f'<text x="{154 + w:.1f}" y="{y + 13}" font-size="11" fill="currentColor">'
                     f'{v if isinstance(v, int) else format(v, ".2f")} {unidad}</text>')
        if m:
            filas.append(f'<line x1="{150 + m / maximo * (ancho - 250):.1f}" x2="{150 + m / maximo * (ancho - 250):.1f}" '
                         f'y1="{y - 2}" y2="{y + 18}" stroke="#dc2626" stroke-width="2"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{ancho}" height="{alto}" role="img" '
            f'aria-label="{html.escape(titulo)}">{"".join(filas)}</svg>')


def _tabla(cabeceras: list, filas: list) -> str:
    e = html.escape
    cab = "".join(f"<th>{e(str(c))}</th>" for c in cabeceras)
    cuerpo = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in f) + "</tr>" for f in filas)
    return f"<table><tr>{cab}</tr>{cuerpo}</table>"


def a_html(inf: dict, factores: costes.Factores, cabecera: str = "") -> str:
    e = html.escape
    pt = inf["presupuesto"]
    tickets = sorted(inf["por_ticket"].items(), key=lambda kv: -kv[1])
    tope_semana = pt["presupuesto"]
    g_semanas = [(s["inicio"][:10], s["gasto"], tope_semana) for s in inf["semanas"]]
    reparto = ([(f"proy. {k}", v, None) for k, v in inf["por_proyecto"].items()]
               + [(f"talla {k}", v, None) for k, v in inf["por_talla"].items()])
    fall = inf["fallidas"]
    sec = [
        ("Gasto por ticket (EUR y % de cuota)",
         _barras([(k, v, None) for k, v in tickets], titulo="Gasto por ticket"),
         _tabla(["Ticket", "Intentos", "$eq", "EUR", "% cuota"],
                [(k, inf.get("intentos", {}).get(k, 0), f"{v:.2f}", f"{costes.a_eur(v, factores):.3f}",
                  f"{costes.a_cuota(v, factores):.2f}")
                 for k, v in tickets])),
        ("Gasto por semana frente al presupuesto semanal (marca roja)",
         _barras(g_semanas, titulo="Gasto por semana"),
         _tabla(["Semana", "$eq", "Presupuesto $eq"], [(a, f"{b:.2f}", f"{tope_semana:.2f}") for a, b, _ in g_semanas])),
        ("Reparto por proyecto y talla", _barras(reparto, titulo="Reparto"),
         _tabla(["Grupo", "$eq"], [(a, f"{b:.2f}") for a, b, _ in reparto])),
        ("Ejecuciones fallidas o cortadas por límite",
         _barras([(f["clave"], 1, None) for f in fall], titulo="Fallidas", unidad="ejecución"),
         _tabla(["Ticket", "Inicio", "Estado"], [(f["clave"], f["inicio"], f["estado"]) for f in fall])),
        ("Sin presupuesto / sin dato", "",
         _tabla(["Ticket"], [(c,) for c in inf["sin_dato"]]) if inf["sin_dato"] else "<p>Ninguno.</p>"),
    ]
    sec[:0] = [(titulo, "", _tabla(columnas, filas)) for titulo, columnas, filas in _tablas(inf)]
    if "por_epica" in inf:
        g = inf["por_epica"]
        sec.insert(0, (TITULO_EPICAS, "", "<p>No disponible (fallo al leer Jira).</p>" if g is None
                       else _tabla(presupuesto_epicas.COLUMNAS, presupuesto_epicas.filas(g))))
    cuerpo = "".join(f"<section><h2>{e(t)}</h2>{g}{tb}</section>" for t, g, tb in sec)
    return ("<!doctype html><html lang=\"es\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<meta name=\"color-scheme\" content=\"light dark\">"
            "<title>Factoría: informe de consumo semanal</title><style>"
            ":root{--bg:#15171b;--ink:#ebe7dc;--card:#1f2329;--line:#343a44;--mut:#9ba4af;--activo:#6cb8d8;--alerta:#e8a33d}"
            "@media(prefers-color-scheme:light){:root{--bg:#f2f1ec;--ink:#1d2228;--card:#fff;--line:#d6d3ca;--mut:#5b636d;--activo:#1d6e8f;--alerta:#a8650f}}"
            "body{font:15px/1.5 ui-sans-serif,-apple-system,\"Helvetica Neue\",sans-serif;max-width:52rem;margin:1rem auto;padding:0 1rem;background:var(--bg);color:var(--ink)}"
            "h1,h2{font-family:Charter,Georgia,serif;font-weight:600}h1{font-size:24px}h2{font-size:18px}"
            "section{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 14px;margin:12px 0}"
            ".cabecera{display:flex;gap:12px;align-items:center;margin-bottom:8px}.cabecera a{color:var(--activo)}"
            "table{border-collapse:collapse;margin:.5rem 0;width:100%}td,th{border-bottom:1px solid var(--line);padding:.25rem .5rem;text-align:left}"
            "</style></head><body>"
            f"{cabecera}"
            f"<h1>Consumo semanal {e(inf['semana_inicio'])} a {e(inf['semana_fin'])}</h1>"
            f"<p>{inf['total_usd']:.2f} $eq = {inf['total_eur']:.2f} EUR ({inf['cuota_pct']:.1f} % de la cuota); "
            f"{e(_pct(pt['pct_presupuesto']))} del presupuesto.</p>"
            "<p>$eq es una estimación del consumo en dólares equivalentes; no es una factura.</p>"
            f"{cuerpo}</body></html>")


# --- CLI -----------------------------------------------------------------------------------
def main(argv: Optional[list] = None, ahora: Optional[dt.datetime] = None,
         api: Optional[Callable] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--semana-pasada", action="store_true")
    ap.add_argument("--por", choices=auditoria_gasto.DIMENSIONES)
    ap.add_argument("--logs", type=Path)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--html", nargs="?", const="", metavar="RUTA")
    ap.add_argument("--alertas", action="store_true")
    ap.add_argument("--epicas", action="store_true")
    a = ap.parse_args(argv)
    d = _despachador()
    logs = a.logs or d.LOGS
    ahora = ahora or dt.datetime.now()
    config = d.cargar_config()
    factores = costes.factores_desde_env(__import__("os").environ)
    registros = d.leer_consumo(logs / "consumo.jsonl")
    if a.alertas:
        pres = d.presupuesto_de_config(config)
        inicio = d.inicio_semana(ahora, config.reinicio)
        # sin cliente Jira inyectado solo queda el log; el orquestador comenta si hay ticket_tracker
        evaluar_alertas(registros, pres.semana if pres.reserva_semana is None else pres.reserva_semana,
                        inicio, logs / "alertas-semana.json", config.ticket_tracker, None, print)
        return 0
    inf = informe(registros, config, ahora, factores, estados_de_logs(logs), a.semana_pasada)
    if a.por:
        inf["auditoria"] = auditoria(logs, ahora - dt.timedelta(weeks=int(a.semana_pasada)), a.por)
    if a.epicas:
        try:
            inf["por_epica"] = presupuesto_epicas.calcular(inf["por_ticket"], factores,
                                                           api or presupuesto_epicas.api_real(d))
        except Exception as e:  # el informe de consumo sale igualmente
            inf["por_epica"] = None
            print(f"aviso: sin presupuesto por épica ({type(e).__name__})", file=sys.stderr)
    if a.html is not None:
        ruta = Path(a.html) if a.html else logs / "informe-semanal.html"
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(a_html(inf, factores), encoding="utf-8")
        print(f"Informe HTML: {ruta}")
    if a.json:
        print(json.dumps(inf, ensure_ascii=False, indent=2))
    elif a.html is None:
        print(a_texto(inf))
    return 0


if __name__ == "__main__":
    sys.exit(main())
