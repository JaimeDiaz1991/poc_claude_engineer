#!/usr/bin/env python3
"""Importa logs/consumo.jsonl al libro de gasto (idempotente). Uso: importar_consumo.py [consumo] [libro]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gasto  # noqa: E402


def main(argv):
    logs = Path(__file__).resolve().parent.parent / "logs"
    consumo = Path(argv[1]) if len(argv) > 1 else logs / "consumo.jsonl"
    libro = Path(argv[2]) if len(argv) > 2 else logs / "gasto"
    nuevos = gasto.importar_historico(consumo, libro)
    print(f"importados {nuevos} eventos; consumo={gasto.suma_micro(consumo)} libro={gasto.suma_libro_micro(libro)} (micro)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
