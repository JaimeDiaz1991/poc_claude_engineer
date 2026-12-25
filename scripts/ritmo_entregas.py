"""ARQ-324: fuente única de entregas para la Oficina, sin IA. Funciones puras: reciben datos y devuelven cifras.

Una entrega es un ticket que está en «Finalizada»; su fecha es la del último cambio a ese estado
(`statuscategorychangedate`), en Europe/Madrid. Las épicas son hitos y los tickets `sustituido` no cuentan.
Definiciones completas en docs/evaluar-factoria.md.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from statistics import median
from typing import Optional
from zoneinfo import ZoneInfo

from gasto import departamentos_de

ZONA = ZoneInfo("Europe/Madrid")
AGRUPACIONES = ("dia", "semana", "mes")
CAMPOS_JIRA = ["summary", "status", "statuscategorychangedate", "labels", "issuetype", "fixVersions"]
ETIQUETA_SUSTITUIDO = "sustituido"
SIN_DATO = "sin dato"
CAUSAS = ("cuota", "temporizador", "sin_tickets", "pausa")
TOPE_PARADA = 60  # minutos: el intervalo máximo del despachador; más silencio (Mac dormido) no se atribuye
RE_ESPERA_HUMANA = re.compile(r"[A-Z][A-Z0-9]*-\d+: (?:👤 Revisión humana necesaria|Continúo el PR abierto)")
ACTIVIDAD = ("Motor", "Modo Nitro", "Proyectos atendidos", "Lanzando ", "Siguiente ticket:", "Sin Claude disponible")
MAX_DIAS = 800
# Unidad de cada motor (docs/checklist-revision.md); opencode es local y no tiene coste.
UNIDADES = {"claude": "eq_usd", "codex": "usd"}


def fecha_madrid(texto) -> Optional[dt.datetime]:
    """ISO de Jira (`+0100`) o del log y el consumo (sin zona: hora de Madrid) -> datetime en Madrid."""
    if isinstance(texto, dt.datetime):
        f = texto
    else:
        try:
            f = dt.datetime.fromisoformat(re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", str(texto)))
        except ValueError:
            return None
    return f.astimezone(ZONA) if f.tzinfo else f.replace(tzinfo=ZONA)


def ticket_de_jira(issue: dict) -> dict:
    """Reduce un issue de la API a lo que se guarda en caché."""
    f = issue.get("fields") or {}
    versiones = f.get("fixVersions") or []
    return {"clave": issue["key"], "titulo": f.get("summary") or "",
            # Por categoría: el nombre del estado cambia con el idioma de la cuenta («Done», «Finalizada»).
            "hecho": ((f.get("status") or {}).get("statusCategory") or {}).get("key") == "done",
            "cerrado": f.get("statuscategorychangedate"),
            "etiquetas": f.get("labels") or [],
            "epica": (f.get("issuetype") or {}).get("name") in ("Epic", "Épica"),
            "version": versiones[-1].get("name") if versiones else None}


def inicio_periodo(dia: dt.date, agrupacion: str) -> dt.date:
    if agrupacion == "semana":
        return dia - dt.timedelta(days=dia.weekday())
    return dia.replace(day=1) if agrupacion == "mes" else dia


def validar_intervalo(desde: dt.date, hasta: dt.date, agrupacion: str) -> None:
    if agrupacion not in AGRUPACIONES:
        raise ValueError("agrupación no válida")
    if not 0 <= (hasta - desde).days < MAX_DIAS:
        raise ValueError("intervalo no válido")


def percentil(valores: list, p: float) -> Optional[float]:
    """Rango más cercano: siempre es un valor observado."""
    if not valores:
        return None
    return sorted(valores)[max(0, math.ceil(p / 100 * len(valores)) - 1)]


def _resumen_tiempos(valores: list) -> dict:
    if not valores:
        return {"mediana": SIN_DATO, "p90": SIN_DATO, "n": 0}
    return {"mediana": round(median(valores), 1), "p90": round(percentil(valores, 90), 1), "n": len(valores)}


def datos_del_log(eventos: list[dict]) -> tuple[dict, dict]:
    """(último PR abierto por ticket, intervenciones humanas registradas por ticket)."""
    pr, humanas = {}, {}
    for e in eventos:
        msg = e["msg"]
        if m := re.match(r"PR abierto ([A-Z][A-Z0-9]*-\d+) ", msg):
            pr[m.group(1)] = fecha_madrid(e["ts"])
        elif m := (re.match(r"(?:BLOQUEADO|APARTADO) ([A-Z][A-Z0-9]*-\d+)\b", msg)
                   or re.match(r"([A-Z][A-Z0-9]*-\d+): 👤 Revisión humana necesaria", msg)):
            humanas[m.group(1)] = humanas.get(m.group(1), 0) + 1
    return pr, humanas


def _causa(msg: str) -> Optional[str]:
    """Causa de la espera que abre esta línea del log; None si no abre ninguna."""
    if msg.startswith("Pasada terminada sin encadenar:"):
        return _causa(msg.split(":", 1)[1].strip()) or "temporizador"
    if msg.startswith(("Despachador en pausa manual", "Hay una sesión interactiva")):
        return "pausa"
    if msg.startswith(("En pausa por límite de uso", "LÍMITE DE USO", "Topes diarios de tickets")):
        return "cuota"
    if "pero espero: " in msg:
        motivo = msg.split("pero espero: ", 1)[1]
        if motivo.startswith("descanso entre tickets"):  # también tras un fallo: se espera por tiempo
            return "temporizador"
        return "sin_tickets" if motivo.startswith("no hay tickets") else "cuota"
    if msg.startswith(("No hay tickets pendientes", "Nada que despachar", "No hay tickets motor-opencode aptos")):
        return "sin_tickets"
    # Fin de un ticket: hasta la próxima línea de actividad se espera a la siguiente pasada.
    if msg.startswith(("HECHO ", "BLOQUEADO ", "APARTADO ", "Fuera de franja", "Fallo del motor con ",
                       "Sin conexión con la API al procesar", "Parado por ")) or RE_ESPERA_HUMANA.match(msg):
        return "temporizador"
    return None


def paradas(eventos: list[dict]) -> list[tuple[dt.datetime, str, float]]:
    """(instante, causa, minutos): cada aviso de parada dura hasta el siguiente aviso o arranque."""
    marcas: list = []
    for e in eventos:
        causa, ts = _causa(e["msg"]), fecha_madrid(e["ts"])
        if e["msg"].startswith("No hay tickets motor-opencode aptos") and marcas and marcas[-1][1]:
            continue  # sin cuota se prueba con opencode: que no haya tickets para él no es la causa
        if causa or e["msg"].startswith(ACTIVIDAD):
            marcas.append((ts, causa))
    salida = []
    for (ts, causa), (siguiente, _) in zip(marcas, marcas[1:]):
        minutos = (siguiente - ts).total_seconds() / 60
        if causa and minutos > 0:
            salida.append((ts, causa, min(minutos, TOPE_PARADA)))
    return salida


def _importes(gasto: dict, entre: int = 1) -> dict:
    return {u: round(v / entre, 4) for u, v in gasto.items()}


def trabajo(eventos: list[dict]) -> list[tuple[dt.datetime, float]]:
    """(instante, minutos) de cada agente o validación: desde que se lanza hasta la siguiente línea del log."""
    marcas = [(fecha_madrid(e["ts"]), e["msg"].startswith(("Lanzando ", "Validando "))) for e in eventos]
    return [(ts, min((fin - ts).total_seconds() / 60, TOPE_PARADA))
            for (ts, lanza), (fin, _) in zip(marcas, marcas[1:]) if lanza and fin > ts]


def _es_entrega(t: dict, proyectos: list[str]) -> bool:
    return bool(t["hecho"] and not t["epica"] and ETIQUETA_SUSTITUIDO not in t["etiquetas"]
                and t["clave"].rsplit("-", 1)[0] in proyectos)


def inicio_ultimos(hasta: dt.date, agrupacion: str) -> dt.date:
    """Primer día de la vista: 14 días, 12 semanas o 12 meses hasta `hasta`."""
    if agrupacion == "semana":
        return inicio_periodo(hasta, agrupacion) - dt.timedelta(weeks=11)
    if agrupacion == "mes":
        return dt.date(hasta.year - (hasta.month < 12), hasta.month % 12 + 1, 1)
    return hasta - dt.timedelta(days=13)


def mismo_tramo(tickets: list[dict], ahora: dt.datetime, proyectos: list[str]) -> dict:
    """Entregas de hoy, esta semana y este mes frente al mismo tramo del periodo anterior.

    Se compara la hora de reloj de Madrid (así un cambio de hora no descuadra el tramo). Un tramo que acaba
    antes de la primera entrega conocida es «sin dato», no un cero.
    """
    def pared(momento: dt.datetime) -> dt.datetime:
        return momento.astimezone(ZONA).replace(tzinfo=None) if momento.tzinfo else momento

    cierres = [pared(f) for t in {t["clave"]: t for t in tickets}.values()
               if _es_entrega(t, proyectos) and (f := fecha_madrid(t["cerrado"]))]
    primero = min(cierres, default=None)
    ahora, salida = pared(ahora), {}
    for agrupacion in AGRUPACIONES:
        inicio = inicio_periodo(ahora.date(), agrupacion)
        antes = inicio_periodo(inicio - dt.timedelta(days=1), agrupacion)
        inicio, antes = (dt.datetime.combine(d, dt.time()) for d in (inicio, antes))
        # Un 31 frente a un mes de 30 días: el tramo anterior se corta al acabar su mes.
        tramos = {"actual": (inicio, ahora), "anterior": (antes, min(antes + (ahora - inicio), inicio - dt.timedelta.resolution))}
        salida[agrupacion] = {
            k: sum(a <= c <= b for c in cierres)
            if primero is not None and primero <= b else SIN_DATO for k, (a, b) in tramos.items()}
    return salida


def agregar(tickets: list[dict], registros: list[dict], eventos: list[dict], hitos_propios: list[dict],
            desde: dt.date, hasta: dt.date, agrupacion: str, proyectos: list[str], sitio: str) -> dict:
    validar_intervalo(desde, hasta, agrupacion)
    periodos: dict = {}
    dia = desde
    while dia <= hasta:
        clave = inicio_periodo(dia, agrupacion)
        p = periodos.setdefault(clave, {
            "desde": dia, "entregas": {x: {"producto": 0, "factoria": 0} for x in proyectos},
            "total_entregas": 0, "tickets": [], "hitos": [], **{g: dict.fromkeys(UNIDADES.values(), 0.0) for g in ("coste", "abiertos", "supuesto")},
            "con_coste": set(), "ciclo": [], "espera": [], "trabajo": 0.0, "humanas": [], "paradas": dict.fromkeys(CAUSAS, 0.0)})
        p["hasta"] = dia
        dia += dt.timedelta(days=1)

    def periodo(momento: Optional[dt.datetime]) -> Optional[dict]:
        if momento is None or not desde <= momento.date() <= hasta:
            return None
        return periodos[inicio_periodo(momento.date(), agrupacion)]

    inicios: dict = {}
    for r in registros:
        momento = fecha_madrid(r.get("inicio"))
        if momento and r.get("clave") and not r.get("fase"):
            inicios[r["clave"]] = min(momento, inicios.get(r["clave"], momento))
    pr, humanas = datos_del_log(eventos)
    hechos = {t["clave"] for t in tickets if t["hecho"]}

    for t in {t["clave"]: t for t in tickets}.values():
        cerrado = fecha_madrid(t["cerrado"])
        p = periodo(cerrado)
        if not t["hecho"] or p is None or ETIQUETA_SUSTITUIDO in t["etiquetas"]:
            continue
        clave, proyecto = t["clave"], t["clave"].rsplit("-", 1)[0]
        if t["epica"]:
            p["hitos"].append({"tipo": "epica", "fecha": cerrado.date().isoformat(), "clave": clave,
                               "texto": t["titulo"]})
            continue
        if proyecto not in p["entregas"]:
            continue
        # El primer proyecto es el motor: todo lo suyo es factoría; en el resto lo marca el departamento.
        clase = "factoria" if proyecto == proyectos[0] or departamentos_de(t["etiquetas"]) else "producto"
        p["entregas"][proyecto][clase] += 1
        p["total_entregas"] += 1
        inicio = inicios.get(clave)
        if inicio and inicio <= cerrado:
            p["ciclo"].append((cerrado - inicio).total_seconds() / 60)
        if clave in pr and pr[clave] <= cerrado:
            p["espera"].append((cerrado - pr[clave]).total_seconds() / 60)
        n = humanas.get(clave) or (1 if "revision-humana" in t["etiquetas"] else None)
        if n:
            p["humanas"].append(n)
        p["tickets"].append({"clave": clave, "titulo": t["titulo"], "version": t["version"] or SIN_DATO,
                             "enlace": f"{sitio.rstrip('/')}/browse/{clave}", "clase": clase,
                             "fecha": cerrado.date().isoformat(), "intervenciones": n or SIN_DATO})

    for r in registros:
        p, coste = periodo(fecha_madrid(r.get("inicio"))), r.get("coste")
        if p is None or not isinstance(coste, (int, float)) or isinstance(coste, bool):
            continue
        unidad = UNIDADES.get(r.get("motor") or "claude")  # las filas antiguas, sin motor, son de Claude
        if unidad is None:
            continue
        if r.get("coste_verificado") is False:  # el motor no dio el coste y se anotó el tope
            p["supuesto"][unidad] += coste
            continue
        p["coste"][unidad] += coste
        p["con_coste"].add(unidad)
        if r.get("clave") and r["clave"] not in hechos:
            p["abiertos"][unidad] += coste
    for h in hitos_propios:
        momento = fecha_madrid(h["fecha"])
        if p := periodo(momento):
            p["hitos"].append({"tipo": "propio", "fecha": h["fecha"], "texto": h["texto"]})
    for ts, causa, minutos in paradas(eventos):
        if p := periodo(ts):
            p["paradas"][causa] += minutos

    for ts, minutos in trabajo(eventos):
        if p := periodo(ts):
            p["trabajo"] += minutos

    primer_cierre = min((f.date() for t in tickets
                         if _es_entrega(t, proyectos) and (f := fecha_madrid(t["cerrado"]))), default=None)
    primer_evento = min((fecha_madrid(e["ts"]) for e in eventos), default=None)
    primer_gasto = min((f for r in registros if (f := fecha_madrid(r.get("inicio")))), default=None)
    salida = []
    for p in periodos.values():
        n, humanas_p = p["total_entregas"], p["humanas"]
        con_log = primer_evento is not None and primer_evento.date() <= p["hasta"]
        con_gasto = primer_gasto is not None and primer_gasto.date() <= p["hasta"]
        salida.append({
            "desde": p["desde"].isoformat(), "hasta": p["hasta"].isoformat(),
            "entregas": p["entregas"], "total_entregas": n,
            "con_entregas": primer_cierre is not None and primer_cierre <= p["hasta"], "tickets": p["tickets"], "hitos": p["hitos"],
            "coste_total": _importes(p["coste"]) if con_gasto else SIN_DATO,
            # Una unidad sin ningún coste verificado en el periodo es desconocida, no un cero (ARQ-325).
            "coste_por_entrega": {u: v if u in p["con_coste"] else SIN_DATO
                                  for u, v in _importes(p["coste"], n).items()} if n and con_gasto else SIN_DATO,
            "gasto_en_abiertos": _importes(p["abiertos"]) if con_gasto else SIN_DATO,
            "coste_supuesto": _importes(p["supuesto"]) if con_gasto else SIN_DATO,
            "ciclo_minutos": _resumen_tiempos(p["ciclo"]), "espera_pr_minutos": _resumen_tiempos(p["espera"]),
            "espera_pr_total_minutos": round(sum(p["espera"])) if p["espera"] else SIN_DATO,
            "minutos_trabajo": round(p["trabajo"]) if con_log else SIN_DATO,
            # La media es solo sobre entregas con constancia; las demás no son un cero.
            "intervenciones_por_entrega": round(sum(humanas_p) / len(humanas_p), 2) if humanas_p else SIN_DATO,
            "intervenciones_sin_dato": n - len(humanas_p),
            "minutos_parados": {c: round(m) for c, m in p["paradas"].items()} if con_log else SIN_DATO})
    return {"desde": desde.isoformat(), "hasta": hasta.isoformat(), "agrupacion": agrupacion,
            "zona": "Europe/Madrid", "periodos": salida}
