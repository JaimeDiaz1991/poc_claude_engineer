#!/usr/bin/env python3
"""Sprint semanal (ARQ-81): resumen para humanos en notas/sprints/AAAA-Wss.md y comentario en ARQ-66.

Reutiliza informe_consumo.informe(); aquí no se recalcula el consumo.
Uso: sprint.py [--semana-pasada] [--json] [--comentar]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_proyecto  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
RAIZ = Path(__file__).resolve().parent.parent
EPICA = "ARQ-66"
ESTADOS_HECHO = {"finalizada", "done", "listo", "hecho"}
MARCADOR_DIAGNOSTICO = "<!-- diagnostico ARQ-128 -->"


def _fecha(txt: str) -> dt.datetime:
    return dt.datetime.fromisoformat(txt)


def construir_sprint(inf: dict, inf_anterior: Optional[dict], tickets: list, ahora: dt.datetime) -> dict:
    """Datos del sprint: abordados (Finalizada), bloqueados (etiqueta) y arrastrados (el resto)."""
    fin = _fecha(inf["semana_fin"])
    dias = max(0, (fin.date() - ahora.date()).days)
    abordados = [t for t in tickets if (t.get("estado") or "").strip().lower() in ESTADOS_HECHO]
    resto = [t for t in tickets if (t.get("estado") or "").strip().lower() not in ESTADOS_HECHO]
    bloqueados = [t for t in resto if "bloqueado" in (t.get("etiquetas") or [])]
    arrastrados = [t for t in resto if t not in bloqueados]
    con_fallo = {f["clave"] for f in inf.get("fallidas", [])}
    # Si el informe da ejecuciones por ticket, exige además una sola ejecución; si no, solo "sin fallos".
    por_t = inf.get("ejecuciones_por_ticket")
    exacto = por_t is not None
    exito = [t for t in abordados if t["clave"] not in con_fallo and (not exacto or por_t.get(t["clave"]) == 1)]
    return {
        "inicio": inf["semana_inicio"], "fin": inf["semana_fin"], "dias_restantes": dias,
        "gastado": inf["total_usd"], "presupuesto": inf["presupuesto"]["presupuesto"],
        "pct_presupuesto": inf["presupuesto"].get("pct_presupuesto"),
        "gastado_anterior": inf_anterior["total_usd"] if inf_anterior else None,
        "por_proyecto": inf["por_proyecto"], "por_talla": inf["por_talla"],
        "abordados": abordados, "bloqueados": bloqueados, "arrastrados": arrastrados,
        "fallidas": inf.get("fallidas", []),
        "topes_superados": inf.get("topes_superados", {}).get("superados", []),
        "exito_primera": len(exito), "exito_exacto": exacto,
        "ejecuciones": inf.get("ejecuciones", 0),
    }


def _lista(ts: list) -> list:
    return [f"- {t['clave']}: {t.get('resumen', '')}" for t in ts] or ["- (ninguno)"]


def a_markdown(s: dict) -> str:
    l = [f"# Sprint {s['inicio'][:10]} -> {s['fin'][:10]}", "", "## Hecho"]
    if not s["abordados"]:
        l.append("Nada finalizado esta semana.")
    proyectos = sorted({t["clave"].split("-")[0] for t in s["abordados"]})
    for p in proyectos:
        l.append(f"### {p}")
        for t in s["abordados"]:
            if t["clave"].split("-")[0] == p:
                v = f" (v{t['version']})" if t.get("version") else ""
                l.append(f"- {t['clave']}: {t.get('resumen', '')}{v}")
    l += ["", "## Gasto",
          f"Gastado: {s['gastado']:.2f} $eq de {s['presupuesto']:.2f} presupuestados."]
    if s["gastado_anterior"] is not None:
        l.append(f"Vs sprint anterior: {s['gastado'] - s['gastado_anterior']:+.2f} $eq "
                 f"(antes {s['gastado_anterior']:.2f}).")
    for titulo, k in (("Por proyecto", "por_proyecto"), ("Por talla", "por_talla")):
        l.append(f"{titulo}: " + (", ".join(f"{a} {v:.2f}" for a, v in sorted(s[k].items())) or "nada"))
    l += ["", "## Incidencias",
          "Fallidas/cortadas: " + (", ".join(f"{f['clave']} [{f['estado']}]" for f in s["fallidas"]) or "ninguna"),
          "Topes superados: " + (", ".join(f"{t['clave']} ({t['coste']:.2f}>={t['tope']:.2f})"
                                           for t in s["topes_superados"]) or "ninguno"),
          f"Éxito a la primera: {s['exito_primera']} de {len(s['abordados'])} tickets finalizados"
          + ("." if s["exito_exacto"] else " (aproximado: sin fallos registrados; el informe no da ejecuciones por ticket)."),
          "", "## Bloqueados"] + _lista(s["bloqueados"]) + ["", "## Arrastrados"] + _lista(s["arrastrados"])
    l += ["", f"Días restantes del sprint: {s['dias_restantes']}", "", MARCADOR_DIAGNOSTICO, ""]
    return "\n".join(l)


def parsear_issues(texto: str) -> list:
    """Convierte la salida `jira issue list --raw` (JSON) en dicts simples; ignora entradas sin clave."""
    try:
        datos = json.loads(texto)
    except ValueError:
        return []
    out = []
    for it in datos if isinstance(datos, list) else []:
        f = it.get("fields") or {}
        if not it.get("key"):
            continue
        vs = [(v.get("name") or "").lstrip("v") for v in (f.get("fixVersions") or [])]
        out.append({"clave": it["key"], "resumen": f.get("summary", ""),
                    "estado": (f.get("status") or {}).get("name", ""),
                    "etiquetas": list(f.get("labels") or []), "version": ", ".join(v for v in vs if v) or None})
    return out


def jql_sprint(inicio: str, fin: str) -> str:
    """Resueltos dentro de la ventana [inicio, fin) del informe, más los aún sin resolver."""
    i, f = _fecha(inicio).strftime("%Y-%m-%d %H:%M"), _fecha(fin).strftime("%Y-%m-%d %H:%M")
    claves = config_proyecto.cargar_con_locales(config_proyecto.ruta_logs())[0].claves
    return (f'project in ({", ".join(claves)}) AND ((resolved >= "{i}" AND resolved < "{f}") OR resolution = EMPTY) '
            "ORDER BY key")


def tickets_de_jira(inicio: str, fin: str) -> list:
    """Tickets del sprint vía jira-cli (solo lo usa el job; los subagentes no tocan Jira)."""
    r = subprocess.run(["jira", "issue", "list", "--jql", jql_sprint(inicio, fin), "--raw"],
                       capture_output=True, text=True, timeout=120, check=True)
    return parsear_issues(r.stdout)


def comentar_jira(clave: str, texto: str) -> None:
    """Comenta usando un fichero temporal (--template) en vez de un argumento largo."""
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write(texto)
    try:
        subprocess.run(["jira", "issue", "comment", "add", clave, "--template", f.name, "--no-input"],
                       capture_output=True, text=True, timeout=120, check=True)
    finally:
        os.unlink(f.name)


def generar(inf: dict, inf_anterior: Optional[dict], ahora: dt.datetime, salida: Path,
            consulta: Callable = tickets_de_jira, comentar: Optional[Callable] = None) -> int:
    """Escribe notas/sprints/AAAA-Wss.md (sobrescribe) y, si se pide, comenta. Nunca rompe el job."""
    try:
        tickets = consulta(inf["semana_inicio"], inf["semana_fin"])
    except Exception as e:  # Jira caído: se genera igualmente, sin tickets
        print(f"aviso: sin datos de Jira ({type(e).__name__})", file=sys.stderr)
        tickets = []
    s = construir_sprint(inf, inf_anterior, tickets, ahora)
    md = a_markdown(s)
    iso = _fecha(inf["semana_inicio"]).isocalendar()
    salida.mkdir(parents=True, exist_ok=True)
    ruta = salida / f"{iso[0]}-W{iso[1]:02d}.md"
    ruta.write_text(md, encoding="utf-8")
    print(f"Sprint: {ruta}")
    if comentar:
        try:
            comentar(EPICA, md)
        except Exception as e:
            print(f"aviso: no se pudo comentar en {EPICA} ({type(e).__name__})", file=sys.stderr)
    return 0


def _informe_real(a_semana_pasada: bool, ahora: dt.datetime):
    import config_despachador
    import costes
    import informe_consumo as ic
    d = ic._despachador()
    config = config_despachador.cargar(d.RUTA_CONFIG, os.environ)
    factores = costes.factores_desde_env(os.environ)
    registros = d.leer_consumo(d.LOGS / "consumo.jsonl")
    estados = ic.estados_de_logs(d.LOGS)
    return lambda ref, pasada: ic.informe(registros, config, ref, factores, estados, pasada)


def main(argv: Optional[list] = None, ahora: Optional[dt.datetime] = None, *, informe_fn: Optional[Callable] = None,
         salida: Optional[Path] = None, consulta: Callable = tickets_de_jira,
         comentar: Callable = comentar_jira) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--semana-pasada", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--comentar", action="store_true")
    a = ap.parse_args(argv)
    ahora = ahora or dt.datetime.now()
    informe_fn = informe_fn or _informe_real(a.semana_pasada, ahora)
    inf = informe_fn(ahora, a.semana_pasada)
    # semana anterior a la del informe: se desplaza "ahora" siete días con el mismo criterio
    ant = informe_fn(ahora - dt.timedelta(days=7), a.semana_pasada)
    if a.json:
        print(json.dumps(construir_sprint(inf, ant, [], ahora), ensure_ascii=False, indent=2))
        return 0
    return generar(inf, ant, ahora, salida or RAIZ / "notas" / "sprints", consulta,
                   comentar if a.comentar else None)


if __name__ == "__main__":
    sys.exit(main())
