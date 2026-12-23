"""Publica solo métricas de Actions, una propiedad independiente por evento."""
import json
import os
import re
import sys
from pathlib import Path

import gasto

CLAVE = r"[A-Z][A-Z0-9_]*-[0-9]+"


def revision(raiz, env):
    try:
        mensajes = json.loads(Path(env["ARCHIVO_EJECUCION"]).read_text())
    except (OSError, ValueError, KeyError):
        gasto.logger.warning("Revisión sin métricas legibles")
        mensajes = []
    r = next((m for m in reversed(mensajes) if isinstance(m, dict) and m.get("type") == "result"), {})
    clave = re.search(rf"\b({CLAVE})\b", env.get("GITHUB_HEAD_REF", "") + " " + env.get("TITULO", ""))
    uso = r.get("modelUsage") or {}
    coste = gasto.a_micro(r.get("total_cost_usd"))
    return gasto.apuntar({
        "id_clave": f"revision_pr|{env['GITHUB_RUN_ID']}|{env['GITHUB_RUN_ATTEMPT']}",
        "origen": "revision_pr", "motor_pagador": "claude", "fase": "revision",
        "ticket": clave[1] if clave else "sin-ticket", "proyecto": clave[1].split("-")[0] if clave else None,
        "modelo": next(iter(uso), None) if len(uso) == 1 else None,
        "tokens": gasto.tokens_de_model_usage(uso), "coste_nativo_micro": coste,
        "fuente": "total_cost_usd" if coste is not None else None, "unidad": "eq_usd",
        "minutos": r["duration_ms"] / 60000 if r.get("duration_ms") is not None else None,
        "resultado": "ok" if r and not r.get("is_error") else "fallo",
    }, raiz=raiz)


def publicar(raiz, api):
    for e in gasto.leer_libro(raiz):
        try:
            clave = e.get("ticket")
            if re.fullmatch(CLAVE, clave or "") and re.fullmatch("[a-f0-9]{20}", e["id"]):
                api("PUT", f"/rest/api/3/issue/{clave}/properties/gasto-{e['id']}", e, esperas=[])
        except Exception as exc:
            gasto.logger.warning("Fallo al registrar gasto en Jira (%s)", type(exc).__name__)


if __name__ == "__main__":
    try:
        raiz = Path(sys.argv[1])
        if "--revision" in sys.argv:
            revision(raiz, os.environ)
        from despachador import api
        publicar(raiz, api)
    except Exception as exc:
        gasto.logger.warning("Gasto de Actions incompleto (%s)", type(exc).__name__)
