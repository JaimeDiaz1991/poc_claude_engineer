#!/usr/bin/env python3
"""evaluar-factoria (ARQ-99): ejecuta los tickets dorados y compara métricas antes/después de un cambio del arnés.

  evaluar_factoria.py listar
  evaluar_factoria.py ejecutar [--real] [--max-coste USD] --salida RUTA.jsonl [--etiqueta TXT]
  evaluar_factoria.py comparar ANTES.jsonl DESPUES.jsonl

Sin `--real` simula (coste 0, sin tocar git ni gastar cuota). Con `--real` cada dorado se ejecuta en una rama
desechable (`dorado/<id>-<hora>`, worktree temporal que se borra), con el entorno sin secretos del despachador; el coste
máximo de la evaluación completa es la suma de topes de talla, y se aborta al superar `--max-coste`.
No hace push ni crea PR: los registros resultantes se comparan con `metricas_factoria`.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import despachador as motor  # noqa: E402
import gasto  # noqa: E402
import metricas_factoria  # noqa: E402

DORADOS = AQUI.parent / "examples" / "conversor-temperaturas" / "tickets-dorados"
TOPE_TALLA = {"XS": 0.3, "S": 0.6, "M": 1.8}  # $eq; mismo orden de magnitud que las tallas del despachador
CAMPOS = ("id", "slug", "tipo", "talla", "resumen", "descripcion", "esperado", "rutas")
MAX_COSTE_DEFECTO = 5.0  # tope declarado de una ejecución completa (6 dorados, peor caso 4.5 $eq)


def cargar_dorados(directorio: Path = DORADOS) -> list:
    out = []
    for f in sorted(Path(directorio).glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        faltan = [c for c in CAMPOS if c not in d]
        if faltan:
            raise ValueError(f"{f.name}: faltan campos {faltan}")
        if d["talla"] not in TOPE_TALLA:
            raise ValueError(f"{f.name}: talla desconocida {d['talla']}")
        out.append(d)
    return out


def coste_maximo(dorados: list) -> float:
    return round(sum(TOPE_TALLA[d["talla"]] for d in dorados), 4)


def simulado(dorado: dict) -> dict:
    return {"resultado": "ok", "verde_primera": True, "rondas_revisor": 0, "minutos": 0.0, "coste": 0.0,
            "simulado": True}


def prompt_dorado(d: dict) -> str:
    return (f"Ticket dorado {d['id']} ({d['tipo']}): {d['resumen']}\n{d['descripcion']}\n"
            f"Resultado esperado: {d['esperado']}\nToca solo: {', '.join(d['rutas'])}.\n"
            "Implementa con tests y haz commit en esta rama. No hagas push ni uses Jira.")


def ejecutor_real(raiz: Path = AQUI.parent, correr=subprocess.run, reloj=time.time) -> Callable[[dict], dict]:
    """Ejecutor real: rama desechable `dorado/<id>-<hora>` en un worktree temporal que se borra siempre."""
    def run(d: dict) -> dict:
        tope = TOPE_TALLA[d["talla"]]
        entorno = motor.entorno_agente(os.environ)
        base_sha = correr(["git", "rev-parse", "HEAD"], cwd=raiz, check=True, capture_output=True, text=True).stdout.strip()
        rama = f"dorado/{d['id']}-{time.strftime('%Y%m%d%H%M%S')}"
        base = Path(tempfile.mkdtemp(prefix="dorado-"))
        ruta = base / d["id"]
        correr(["git", "worktree", "add", "-b", rama, str(ruta), base_sha], cwd=raiz, check=True, capture_output=True)
        t0 = reloj()
        coste, fuente, ok, uso = tope, "tope_supuesto", False, None
        try:
            r = correr(["claude", "-p", prompt_dorado(d), "--output-format", "json", "--max-budget-usd", str(tope),
                        "--model", motor.MODELO_AGENTE, "--permission-mode", motor.modo_permisos(os.environ),
                        "--permission-prompts", "none", "--strict-mcp-config",
                        "--disallowedTools", *motor.HERRAMIENTAS_PROHIBIDAS],
                       cwd=ruta, capture_output=True, text=True, timeout=1800, env=entorno)
            try:
                salida = json.loads(r.stdout)
                coste = float(salida["total_cost_usd"])
                fuente = "total_cost_usd"
                uso = salida.get("modelUsage")
            except (ValueError, TypeError, KeyError):
                coste = tope  # coste desconocido: se cuenta el peor caso para que --max-coste siga frenando
            commits = correr(["git", "rev-list", "--count", f"{base_sha}..HEAD"], cwd=ruta,
                             capture_output=True, text=True).stdout.strip()
            t = correr([sys.executable, "-m", "pytest", "-q", "examples/conversor-temperaturas"], cwd=ruta,
                       capture_output=True, text=True, timeout=600, env=entorno)
            # Sin commits el agente no hizo el ticket, aunque los tests de partida sigan en verde.
            ok = r.returncode == 0 and t.returncode == 0 and commits.isdigit() and int(commits) > 0
            return {"resultado": "ok" if ok else "fallo", "verde_primera": ok, "rondas_revisor": 0,
                    "minutos": round((reloj() - t0) / 60, 2), "coste": coste, "rama": rama}
        except subprocess.TimeoutExpired:
            return {"resultado": "fallo", "verde_primera": False, "rondas_revisor": 0,
                    "minutos": round((reloj() - t0) / 60, 2), "coste": tope, "rama": rama}
        finally:
            try:
                gasto.apuntar({
                    "id_clave": str(uuid.uuid4()), "origen": "evaluacion", "ticket": "sin-ticket",
                    "motor_pagador": "claude", "modelo": motor.MODELO_AGENTE, "fase": d["id"],
                    "talla": d["talla"], "coste_nativo_micro": gasto.a_micro(coste),
                    "unidad": "eq_usd", "fuente": fuente, "tokens": gasto.tokens_de_model_usage(uso),
                    "minutos": round((reloj() - t0) / 60, 2), "resultado": "ok" if ok else "fallo",
                }, raiz=raiz / "logs" / "gasto")
            except Exception:
                gasto.logger.exception("No se pudo registrar la evaluación")
            correr(["git", "worktree", "remove", "--force", str(ruta)], cwd=raiz, capture_output=True)
            correr(["git", "branch", "-D", rama], cwd=raiz, capture_output=True)
            try:
                base.rmdir()
            except OSError:
                pass
    return run


def ejecutar(dorados: list, ejecutor: Callable[[dict], dict], max_coste: float, etiqueta: str = "") -> list:
    """Corre cada dorado con `ejecutor` (devuelve un registro de consumo). Aborta al pasar `max_coste`."""
    if coste_maximo(dorados) > max_coste:
        raise ValueError(f"coste máximo {coste_maximo(dorados)} supera el tope {max_coste}")
    registros, gastado = [], 0.0
    for d in dorados:
        r = dict(ejecutor(d))
        r.update({"clave": d["id"], "talla": d["talla"], "etiqueta": etiqueta})
        gastado += r.get("coste") or 0.0
        registros.append(r)
        if gastado > max_coste:
            raise RuntimeError(f"gasto {gastado:.2f} superó el tope {max_coste}; evaluación abortada")
    return registros


def informe(antes: list, despues: list) -> str:
    filas = metricas_factoria.comparar(metricas_factoria.calcular(antes), metricas_factoria.calcular(despues))
    out = ["| Métrica | Antes | Después | Δ | Veredicto |", "|---|---|---|---|---|"]
    for f in filas:
        out.append(f"| {f['metrica']} | {f['antes']} | {f['despues']} | {f['delta']} | {f['veredicto']} |")
    if any(r.get("simulado") for r in [*antes, *despues]):
        out.append("\n⚠️ Hay datos simulados (sin `--real`): no sirven para decidir.")
    return "\n".join(out)


def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(prog="evaluar-factoria")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("listar")
    e = sub.add_parser("ejecutar")
    e.add_argument("--real", action="store_true")
    e.add_argument("--max-coste", type=float, default=MAX_COSTE_DEFECTO)
    e.add_argument("--salida", required=True)
    e.add_argument("--etiqueta", default="")
    c = sub.add_parser("comparar")
    c.add_argument("antes")
    c.add_argument("despues")
    a = p.parse_args(argv)
    dorados = cargar_dorados()
    if a.cmd == "listar":
        for d in dorados:
            print(f"{d['id']} [{d['talla']}] {d['resumen']}")
        print(f"coste máximo declarado: {coste_maximo(dorados)} $eq")
        return 0
    if a.cmd == "ejecutar":
        regs = ejecutar(dorados, ejecutor_real() if a.real else simulado, a.max_coste, a.etiqueta)
        Path(a.salida).write_text("".join(json.dumps(r) + "\n" for r in regs), encoding="utf-8")
        return 0
    print(informe(metricas_factoria.leer_registros(Path(a.antes)), metricas_factoria.leer_registros(Path(a.despues))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
