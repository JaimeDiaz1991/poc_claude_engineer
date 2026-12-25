#!/usr/bin/env python3
"""evaluar-factoria (ARQ-99): ejecuta los tickets dorados y compara métricas antes/después de un cambio del arnés.

  evaluar_factoria.py listar
  evaluar_factoria.py ejecutar [--real] [--max-coste USD] --salida RUTA.jsonl [--etiqueta TXT]
  evaluar_factoria.py ejecutar --ab [--real] [--brazos A B] [--dorados ID ...]
      [--repeticiones N] [--max-coste USD] --salida RUTA.jsonl [--informe RUTA.md]
  evaluar_factoria.py comparar ANTES.jsonl DESPUES.jsonl

Sin `--real` simula (coste 0, sin tocar git ni gastar cuota). Con `--real` cada dorado se ejecuta en una rama
desechable (`dorado/<id>-<uuid>`, worktree temporal que se borra), con el entorno sin secretos del despachador; el coste
máximo de la evaluación completa es la suma de topes de talla, y se aborta al superar `--max-coste`.
No hace push ni crea PR: los registros resultantes se comparan con `metricas_factoria`.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from statistics import mean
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
ESQUEMAS_AB = {"A": "tres_agentes", "B": "constructor"}
ROLES_AB = {"A": {"planificador", "programador", "revisor"}, "B": {"constructor", "revisor"}}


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


def prompt_ab(d: dict, brazo: str, resultado: Path) -> str:
    texto = motor.RUTA_PROMPT_AGENTE.read_text(encoding="utf-8")
    plantilla = motor.plantilla_de(motor.aplicar_bloques(texto, ("web",)), "completo")
    if ESQUEMAS_AB[brazo] == "constructor":
        plantilla = motor.prompt_constructor(plantilla)
    return plantilla.format(
        clave=d["id"], tipo=d["tipo"], resumen=d["resumen"],
        descripcion=(f"{d['descripcion']}\nResultado esperado: {d['esperado']}\n"
                     f"Rutas permitidas: {', '.join(d['rutas'])}"),
        comentarios="Ticket dorado local. No uses Jira.",
        verificacion="`python3 -m pytest -q examples/conversor-temperaturas`", resultado=resultado,
    ) + "\nDelega todos los roles del brazo incluso para tickets pequeños. No uses Jira.\n"


def revision_ab(salida: dict, resultado: Path, brazo: str) -> tuple:
    conteos = (salida.get("subagent_stats") or {}).get("by_type") or {}
    observados = {rol for rol, n in conteos.items() if type(n) is int and n > 0}
    roles = ROLES_AB["A"] | ROLES_AB["B"]
    vueltas = conteos["revisor"] - 1 if "revisor" in observados else None
    try:
        datos = json.loads(resultado.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, vueltas
    aprobado = (observados & roles == ROLES_AB[brazo] and isinstance(datos, dict)
                and datos.get("resultado") == "ok" and datos.get("veredicto") == "APROBADO")
    return aprobado, vueltas


def ejecutor_real(raiz: Path = AQUI.parent, correr=subprocess.run, reloj=time.monotonic,
                  fase: Optional[str] = None) -> Callable[..., dict]:
    """Ejecutor real en una rama y un worktree desechables por ejecución."""
    def run(d: dict, brazo: Optional[str] = None) -> dict:
        tope = TOPE_TALLA[d["talla"]]
        entorno = motor.entorno_agente(os.environ)
        base_sha = correr(["git", "rev-parse", "HEAD"], cwd=raiz, check=True, capture_output=True, text=True).stdout.strip()
        rama = f"dorado/{d['id']}-{uuid.uuid4().hex}"
        base = Path(tempfile.mkdtemp(prefix="dorado-"))
        ruta = base / d["id"]
        t0 = reloj()
        coste, fuente, ok, uso = tope, "tope_supuesto", False, None
        modelo, esfuerzo = motor.MODELO_AGENTE, None
        vueltas = None if brazo else 0
        resultado = base / "resultado.json"
        try:
            correr(["git", "worktree", "add", "-b", rama, str(ruta), base_sha], cwd=raiz, check=True, capture_output=True)
            prompt, opciones = prompt_dorado(d), []
            if brazo:
                motor.exigir_guardarrailes(ruta)
                prompt = prompt_ab(d, brazo, resultado)
                agentes = motor.agentes_ajustados(ruta, {"roles": {rol: {} for rol in sorted(ROLES_AB[brazo])}})
                if agentes.keys() != ROLES_AB[brazo]:
                    raise RuntimeError(f"No se cargaron todos los roles del brazo {brazo}")
                opciones = ["--add-dir", str(base), "--agents", json.dumps(agentes)]
            if fase:  # ARQ-316: probar con los tickets dorados el modelo y esfuerzo de una fase
                modelo, esfuerzo, extra = motor.claude_de_fase(fase)
                opciones += extra
            r = correr(["claude", "-p", prompt, "--output-format", "json", "--max-budget-usd", str(tope),
                        "--model", modelo, "--permission-mode", motor.modo_permisos(os.environ),
                        "--permission-prompts", "none", "--strict-mcp-config",
                        *opciones, "--disallowedTools", *motor.HERRAMIENTAS_PROHIBIDAS],
                       cwd=ruta, capture_output=True, text=True, timeout=1800, env=entorno)
            salida = {}
            try:
                salida = json.loads(r.stdout)
                coste = float(salida["total_cost_usd"])
                if not math.isfinite(coste) or coste < 0:
                    raise ValueError("coste inválido")
                fuente = "total_cost_usd"
                uso = salida.get("modelUsage")
            except (ValueError, TypeError, KeyError):
                coste = tope  # coste desconocido: se cuenta el peor caso para que --max-coste siga frenando
            aprobado = True
            if brazo:
                aprobado, vueltas = revision_ab(salida if isinstance(salida, dict) else {}, resultado, brazo)
            commits = correr(["git", "rev-list", "--count", f"{base_sha}..HEAD"], cwd=ruta,
                             capture_output=True, text=True).stdout.strip()
            t = correr([sys.executable, "-m", "pytest", "-q", "examples/conversor-temperaturas"], cwd=ruta,
                       capture_output=True, text=True, timeout=600, env=entorno)
            # Sin commits el agente no hizo el ticket, aunque los tests de partida sigan en verde.
            ok = aprobado and r.returncode == 0 and t.returncode == 0 and commits.isdigit() and int(commits) > 0
            return {"resultado": "ok" if ok else "fallo", "verde_primera": ok and vueltas == 0,
                    "rondas_revisor": vueltas,
                    "minutos": round((reloj() - t0) / 60, 2), "coste": coste, "rama": rama}
        except subprocess.TimeoutExpired:
            return {"resultado": "fallo", "verde_primera": False, "rondas_revisor": vueltas,
                    "minutos": round((reloj() - t0) / 60, 2), "coste": coste, "rama": rama}
        finally:
            try:
                gasto.apuntar({
                    "id_clave": str(uuid.uuid4()), "origen": "evaluacion", "ticket": "sin-ticket",
                    "motor_pagador": "claude", "modelo": modelo, "esfuerzo": esfuerzo, "fase": d["id"],
                    "talla": d["talla"], "coste_nativo_micro": gasto.a_micro(coste),
                    "unidad": "eq_usd", "fuente": fuente, "tokens": gasto.tokens_de_model_usage(uso),
                    "minutos": round((reloj() - t0) / 60, 2), "resultado": "ok" if ok else "fallo",
                }, raiz=raiz / "logs" / "gasto")
            except Exception:
                gasto.logger.exception("No se pudo registrar la evaluación")
            correr(["git", "worktree", "remove", "--force", str(ruta)], cwd=raiz, capture_output=True)
            correr(["git", "branch", "-D", rama], cwd=raiz, capture_output=True)
            try:
                resultado.unlink(missing_ok=True)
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


def simulado_ab(dorado: dict, brazo: str) -> dict:
    if brazo == "A":
        return {**simulado(dorado), "verde_primera": False, "rondas_revisor": 1,
                "coste": 0.18, "minutos": 4.0}
    return {**simulado(dorado), "coste": 0.10, "minutos": 2.5}


def ejecutar_ab(dorados, brazos, repeticiones, max_coste, ejecutor):
    gastado = 0.0
    for repeticion in range(1, repeticiones + 1):
        for d in dorados:
            for brazo in brazos:
                registro = dict(ejecutor(d, brazo))
                registro.update(brazo=brazo, clave=d["id"], talla=d["talla"], repeticion=repeticion)
                gastado = round(gastado + registro["coste"], 10)
                yield registro
                if gastado > max_coste:
                    raise RuntimeError(f"Gasto {gastado:.4f} $eq superó el tope {max_coste}")


def informe_ab(registros: list) -> str:
    filas = ["| Métrica | A | B | B−A |", "|---|---:|---:|---:|"]
    grupos = [[r for r in registros if r["brazo"] == b] for b in ESQUEMAS_AB]
    for nombre, campo, factor, agregar in (
        ("Éxito a la primera (%)", "verde_primera", 100, mean),
        ("Vueltas medias", "rondas_revisor", 1, mean),
        ("Coste total ($eq)", "coste", 1, sum),
        ("Tiempo total (min)", "minutos", 1, sum),
    ):
        valores = [[r[campo] for r in grupo if r[campo] is not None] for grupo in grupos]
        a, b = [agregar(v) * factor if v else None for v in valores]
        delta = b - a if a is not None and b is not None else None
        celdas = [f"{v:.2f}" if v is not None else "Sin dato" for v in (a, b, delta)]
        filas.append(f"| {nombre} | {' | '.join(celdas)} |")
    filas.append(f"\nEjecuciones por brazo: A={len(grupos[0])}, B={len(grupos[1])}.")
    if any(r["rondas_revisor"] is None for r in registros):
        filas.append("Las vueltas medias excluyen ejecuciones sin revisión observada.")
    if any(r.get("simulado") for r in registros):
        filas.append("Datos simulados. No sirven para decidir.")
    return "\n".join(filas)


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
    e.add_argument("--fase", choices=motor.config_despachador.FASES_CLAUDE,
                   help="Con --real: usa el modelo y esfuerzo de esa fase de config/despachador.json")
    e.add_argument("--ab", action="store_true")
    e.add_argument("--brazos", nargs=2, choices=tuple(ESQUEMAS_AB), default=("A", "B"))
    e.add_argument("--dorados", nargs="+", help="IDs mostrados por listar")
    e.add_argument("--repeticiones", type=int, default=1)
    e.add_argument("--informe", type=Path, help="Ruta Markdown. Por defecto se imprime en pantalla.")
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
        if a.fase and not a.real:
            e.error("--fase solo tiene efecto con --real")
        if a.ab:
            por_id = {d["id"]: d for d in dorados}
            ids = a.dorados or list(por_id)
            if len(set(ids)) != len(ids) or set(ids) - por_id.keys():
                e.error("IDs de dorados desconocidos o repetidos")
            dorados = [por_id[clave] for clave in ids]
            if set(a.brazos) != ESQUEMAS_AB.keys() or not dorados or a.repeticiones < 1:
                e.error("Indica ambos brazos y al menos un dorado y una repetición")
            if not math.isfinite(a.max_coste) or a.max_coste <= 0:
                e.error("El tope debe ser positivo y finito")
            if a.informe and a.informe.resolve() == Path(a.salida).resolve():
                e.error("El registro JSONL y el informe requieren rutas distintas")
            if a.real and round(coste_maximo(dorados) * len(a.brazos) * a.repeticiones, 4) > a.max_coste:
                e.error("La suma de los topes por ejecución supera --max-coste")
            ejecutor = ejecutor_real(fase=a.fase) if a.real else simulado_ab
            regs = []
            try:
                with Path(a.salida).open("w", encoding="utf-8") as salida:
                    for registro in ejecutar_ab(dorados, a.brazos, a.repeticiones, a.max_coste, ejecutor):
                        salida.write(json.dumps(registro) + "\n")
                        salida.flush()
                        regs.append(registro)
            except RuntimeError as error:
                e.error(str(error))
            markdown = informe_ab(regs) + "\n"
            if a.informe:
                a.informe.write_text(markdown, encoding="utf-8")
            else:
                print(markdown, end="")
            return 0
        regs = ejecutar(dorados, ejecutor_real(fase=a.fase) if a.real else simulado, a.max_coste, a.etiqueta)
        Path(a.salida).write_text("".join(json.dumps(r) + "\n" for r in regs), encoding="utf-8")
        return 0
    print(informe(metricas_factoria.leer_registros(Path(a.antes)), metricas_factoria.leer_registros(Path(a.despues))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
