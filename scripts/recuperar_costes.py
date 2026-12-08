#!/usr/bin/env python3
"""Recupera en Jira el coste histórico de los tickets a partir de los logs (CONV-30).

  python3 scripts/recuperar_costes.py                      # simula: solo muestra la tabla, sin red
  python3 scripts/recuperar_costes.py --aplicar --ticket CONV-1   # probar antes con un ticket
  python3 scripts/recuperar_costes.py --aplicar            # escribe en Jira (se puede repetir)

--logs DIR (repetible; incluye subcarpetas) permite añadir artefactos de la nube descargados.
Solo lee los logs de ejecución CLAVE-N-FECHA-HORA.log. No usa consumo.jsonl (repetiría
ejecuciones) y no inventa presupuesto para los tickets antiguos.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import costes  # noqa: E402

LOG_DE_EJECUCION = re.compile(r"^([A-Z][A-Z0-9]*-\d+)-\d{8}-\d{6}\.log$")


def leer_logs(carpetas: list[Path]) -> dict[str, dict]:
    """{clave: registro} con las ejecuciones de todas las carpetas, sin duplicados."""
    registros: dict[str, dict] = {}
    for carpeta in carpetas:
        for ruta in sorted(carpeta.rglob("*.log")):
            m = LOG_DE_EJECUCION.match(ruta.name)
            if m:
                clave = m.group(1)
                registros[clave] = costes.fusionar(registros.get(clave) or costes.registro_vacio(),
                                                   [costes.ejecucion_desde_log(ruta)])
    return registros


def _orden(clave: str) -> tuple[str, int]:
    proyecto, numero = clave.rsplit("-", 1)
    return proyecto, int(numero)


def tabla(registros: dict[str, dict], f: costes.Factores) -> str:
    formato = "{:<12} {:>5} {:>8} {:>9} {:>9} {:>8} {:>13}"
    lineas = [formato.format("Ticket", "Ejec.", "sin-dato", "USD-eq", "EUR", "% cuota", "Tokens")]

    def fila(nombre, t):
        return formato.format(nombre, t["ejecuciones"], t["sin_dato"], f"{t['usd']:.2f}",
                              f"{costes.a_eur(t['usd'], f):.4f}", f"{costes.a_cuota(t['usd'], f):.2f}",
                              t["tokens"])

    suma = {"ejecuciones": 0, "sin_dato": 0, "usd": 0.0, "tokens": 0}
    for clave in sorted(registros, key=_orden):
        t = costes.totales(registros[clave])
        suma = {k: v + t[k] for k, v in suma.items()}
        lineas.append(fila(clave, t))
    lineas.append(fila("TOTAL", suma))
    lineas.append(f"\n{len(registros)} tickets. Las ejecuciones sin-dato no suman: su coste real es un mínimo.")
    return "\n".join(lineas)


def main(argv: Optional[list[str]] = None, api: Optional[Callable] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--aplicar", action="store_true", help="escribe en Jira (sin esto, solo simula)")
    parser.add_argument("--logs", action="append", type=Path, metavar="DIR",
                        help="carpeta de logs (repetible). Por defecto, DESPACHADOR_LOGS o logs/")
    parser.add_argument("--ticket", action="append", metavar="CLAVE-N", help="limitar a estos tickets")
    args = parser.parse_args(argv)

    carpetas = args.logs or [Path(os.environ.get("DESPACHADOR_LOGS")
                                  or Path(__file__).resolve().parent.parent / "logs")]
    for carpeta in carpetas:
        if not carpeta.is_dir():
            parser.error(f"no existe la carpeta de logs {carpeta}")
    try:
        factores = costes.factores_desde_env(os.environ)
    except ValueError as e:
        parser.error(str(e))

    registros = leer_logs(carpetas)
    if args.ticket:
        desconocidos = [k for k in args.ticket if k not in registros]
        if desconocidos:
            parser.error(f"sin logs de ejecución para: {', '.join(desconocidos)} "
                         "(la clave va en mayúsculas, p. ej. CONV-1)")
        registros = {k: v for k, v in registros.items() if k in args.ticket}
    print(tabla(registros, factores))
    if not args.aplicar:
        print("Simulación: no se ha escrito nada. Usa --aplicar para escribir en Jira.")
        return 0

    if api is None:
        import despachador  # solo aquí hace falta la red
        despachador.cargar_token()
        api = despachador.api
    sin_campos: list[str] = []
    fallidos = [
        clave for clave in sorted(registros, key=_orden)
        if costes.registrar(clave, api, ejecuciones=[{"id": i, **e} for i, e in
                                                     registros[clave]["ejecuciones"].items()],
                            sin_campos=sin_campos) is None
    ]
    print(f"Registro guardado en la propiedad de {len(registros) - len(fallidos)} de {len(registros)} tickets.")
    if sin_campos:
        print(f"Sin ningún campo rellenado ({len(sin_campos)}): {', '.join(sin_campos)}. "
              "Su registro está en la propiedad, pero no se ve en los campos del ticket.")
    if fallidos:
        print(f"Fallaron: {', '.join(fallidos)}. Se puede repetir sin duplicar nada.")
    return 1 if fallidos else 0


if __name__ == "__main__":
    sys.exit(main())
