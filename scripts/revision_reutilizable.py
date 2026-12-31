#!/usr/bin/env python3
"""ARQ-317: ¿el cambio propio del PR es el que Claude ya aprobó? Entonces no se vuelve a llamar a Claude.

Se ejecuta desde el commit BASE del PR, dentro de un clon con todo el historial cuyo árbol de trabajo
también es el de la base (así `.gitattributes` no lo decide el PR). No mira mensajes de commit, título
ni ramas: solo la review del bot y el contenido. Ante cualquier duda o error se revisa entero.
"""
import argparse
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Callable, Optional

BOT = "github-actions[bot]"
CABECERA = "### Revisión de Claude: APROBADO"
MARCA = re.compile(r"<!-- revisado: ([0-9a-f]{40}) -->")
FICHERO = "VERSION"
_VERSION = re.compile(rb"(0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){2}\n?")


def gh_reviews(repo: str, pr: int) -> list:
    orden = ["gh", "api", "--paginate", "--slurp", f"repos/{repo}/pulls/{pr}/reviews?per_page=100"]
    salida = subprocess.run(orden, check=True, capture_output=True, text=True, timeout=60).stdout
    return [review for pagina in json.loads(salida) for review in pagina]


def _git(cwd: Path, *args: str, admitidos: tuple = (0,)) -> tuple[int, bytes]:
    r = subprocess.run(["git", "--no-replace-objects", "-c", "core.quotePath=true", *args],
                       cwd=cwd, capture_output=True, timeout=120)
    if r.returncode not in admitidos:
        raise RuntimeError(f"git {args[0]} terminó con código {r.returncode}")
    return r.returncode, r.stdout


def aprobada(reviews: list) -> tuple[str, str]:
    """(sha, url) de la última review del bot, solo si es una aprobación vigente de Claude."""
    del_bot = [r for r in reviews if (r.get("user") or {}).get("login") == BOT]
    if not del_bot:
        raise ValueError("no hay ninguna revisión anterior del bot")
    ultima = del_bot[-1]
    lineas = (ultima.get("body") or "").strip().splitlines()
    if ultima.get("state") not in ("APPROVED", "COMMENTED") or not lineas or lineas[0].strip() != CABECERA:
        raise ValueError("la última revisión del bot no es un APROBADO")
    marca = MARCA.fullmatch(lineas[-1].strip())
    if not marca or marca.group(1) != ultima.get("commit_id"):
        raise ValueError("la revisión no acredita qué commit se revisó")
    return marca.group(1), ultima["html_url"]


def _base_comun(cwd: Path, a: str, b: str) -> str:
    bases = _git(cwd, "merge-base", "--all", a, b)[1].split()
    if len(bases) != 1:
        raise ValueError("el ancestro común con la base no es único")
    return bases[0].decode()


def _distintos(cwd: Path, a: str, b: str) -> set:
    salida = _git(cwd, "diff-tree", "-r", "-z", "--no-renames", "--name-only", a, b)[1]
    return {ruta for ruta in salida.split(b"\0") if ruta}


def _cambio_propio(cwd: Path, desde: str, hasta: str) -> list:
    """Parche sin posiciones ni contexto (main puede haber movido las líneas), sin VERSION."""
    salida = _git(cwd, "diff", "-U0", "--no-renames", "--text", "--no-textconv", "--no-ext-diff",
                  "--no-color", desde, hasta, "--", ".", f":(top,exclude,literal){FICHERO}")[1]
    return [linea for linea in salida.split(b"\n") if not linea.startswith((b"@@", b"index "))]


def _version_valida(cwd: Path, commit: str) -> bool:
    entrada = _git(cwd, "ls-tree", commit, "--", FICHERO)[1].split()
    return (len(entrada) == 4 and entrada[0] == b"100644" and entrada[1] == b"blob"
            and bool(_VERSION.fullmatch(_git(cwd, "cat-file", "blob", entrada[2].decode())[1])))


def comparar(cwd: Path, base: str, aprobado: str, cabeza: str) -> tuple[bool, str]:
    """(igual, motivo): ¿`cabeza` es `aprobado` más lo que haya integrado de `base`, y nada más?"""
    integrado = _base_comun(cwd, base, cabeza)
    anterior = _base_comun(cwd, base, aprobado)
    codigo, salida = _git(cwd, "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z",
                          aprobado, integrado, admitidos=(0, 1))
    arbol, *conflictos = [parte for parte in salida.split(b"\0") if parte]
    if codigo == 1 and set(conflictos) != {FICHERO.encode()}:
        return False, "integrar la base da conflictos"
    otros = _distintos(cwd, arbol.decode(), cabeza) - {FICHERO.encode()}
    if otros:
        return False, "hay cambios que no vienen ni de la base ni de lo aprobado"
    if FICHERO.encode() in _distintos(cwd, integrado, cabeza) and not _version_valida(cwd, cabeza):
        return False, f"{FICHERO} no es solo un número de versión"
    if _cambio_propio(cwd, anterior, aprobado) != _cambio_propio(cwd, integrado, cabeza):
        return False, "el cambio propio del PR frente a la base es distinto del aprobado"
    return True, "el cambio propio del PR es idéntico al aprobado"


def decidir(repo: str, pr: int, sha: str, base: str, cwd: Path,
            reviews: Callable = gh_reviews) -> tuple[str, str]:
    """(url de la review reutilizada o "", motivo)."""
    try:
        aprobado, url = aprobada(reviews(repo, pr))
        igual, motivo = comparar(cwd, base, aprobado, sha)
        return (url if igual else ""), motivo
    except Exception as e:  # ante la duda, se revisa
        return "", f"no se pudo comparar ({type(e).__name__}: {e})"


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--base", required=True, help="referencia de la rama base")
    parser.add_argument("--git-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    url, motivo = decidir(args.repo, args.pr, args.sha, args.base, args.git_dir)
    motivo = " ".join(motivo.split())
    print(("Revisión reutilizada: " if url else "Se revisa: ") + motivo)
    for variable, texto in (("GITHUB_OUTPUT", f"reutilizada={'true' if url else 'false'}\n"),
                            ("GITHUB_STEP_SUMMARY",
                             f"## Revisión de Claude reutilizada\n\nNo se llama a Claude: {motivo}. "
                             f"[Revisión aprobada]({url}).\n" if url else "")):
        if texto and os.environ.get(variable):
            with open(os.environ[variable], "a", encoding="utf-8") as salida:
                salida.write(texto)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
