#!/usr/bin/env python3
"""ARQ-257: caso dorado del revisor interno. Le pasa un diff con un fallo conocido y comprueba que lo marca.

Uso: python3 scripts/revision_dorada.py [--caso tests/revision-dorada/arq-247.json] [--tope 0.25]
Llama a `claude` sin herramientas y consume cuota del plan: se lanza a mano, no en CI. Sale con 1 si no lo marca.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional

RAIZ = Path(__file__).resolve().parent.parent
CASO = RAIZ / "tests" / "revision-dorada" / "arq-247.json"


def prompt_de(caso: Path, raiz: Path = RAIZ) -> str:
    """Las instrucciones reales del revisor y la checklist común, con el plan y el diff del caso."""
    plan = json.loads(caso.read_text(encoding="utf-8"))["plan"]
    agente = (raiz / ".claude" / "agents" / "revisor.md").read_text(encoding="utf-8").split("---", 2)[2]
    checklist = (raiz / "docs" / "checklist-revision.md").read_text(encoding="utf-8")
    diff = caso.with_suffix(".diff").read_text(encoding="utf-8")
    return (f"{agente}\n\nNo tienes herramientas: la checklist y el diff van aquí y no hay tests que ejecutar.\n\n"
            f"{checklist}\n\n## Plan\n{plan}\n\n## Diff\n{diff}")


def fallos(respuesta: str, caso: Path) -> list:
    """Lo que le falta a la respuesta del revisor para dar el caso por detectado."""
    datos = json.loads(caso.read_text(encoding="utf-8"))
    lineas = [linea.strip(" *`.").upper() for linea in respuesta.splitlines() if linea.strip()]
    faltan = [] if lineas and lineas[-1].endswith(datos["veredicto"]) else [f"veredicto {datos['veredicto']}"]
    # Cada hallazgo va de su marcador al siguiente: un [MEJORA] no cuenta como parte del [GRAVE] anterior
    trozos = re.split(r"(?=\[(?:grave|mejora|ok)\])", respuesta.lower())
    graves = " ".join(trozo for trozo in trozos if trozo.startswith("[grave]"))
    return faltan + [f"un [GRAVE] que mencione «{p}»" for p in datos["debe_mencionar"] if p not in graves]


def main(argv: Optional[list] = None, ejecutar=subprocess.run) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--caso", type=Path, default=CASO)
    parser.add_argument("--tope", default="0.25", help="tope de gasto en $eq")
    parser.add_argument("--modelo", default="sonnet")
    args = parser.parse_args(argv)
    orden = ["claude", "-p", "--model", args.modelo, "--tools", "", "--max-budget-usd", args.tope]
    try:
        salida = ejecutar(orden, input=prompt_de(args.caso), capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"No se pudo ejecutar el revisor: {error}")
        return 2
    if salida.returncode != 0:
        print(f"No se pudo ejecutar el revisor: {(salida.stderr or salida.stdout)[-500:]}")
        return 2
    print(salida.stdout)
    faltan = fallos(salida.stdout, args.caso)
    print("DETECTADO" if not faltan else f"NO DETECTADO: falta {', '.join(faltan)}")
    return 1 if faltan else 0


if __name__ == "__main__":
    sys.exit(main())
