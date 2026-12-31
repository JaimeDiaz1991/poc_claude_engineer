#!/usr/bin/env python3
"""ARQ-347: ¿el PR solo sube el número de VERSION? Entonces `revision-claude` no llama a Claude.

Se ejecuta desde el commit BASE del PR y decide solo por el contenido, leído por la API de GitHub:
nunca por título, rama, autor o etiqueta. Ante cualquier duda o error no hay exención.
"""
import argparse
import base64
import json
import os
import re
import subprocess
from typing import Callable, Optional

FICHERO = "VERSION"
_NUMERO = rb"(0|[1-9][0-9]*)"
_VERSION = re.compile(_NUMERO + rb"\." + _NUMERO + rb"\." + _NUMERO + rb"(\n?)")


def gh_api(ruta: str):
    salida = subprocess.run(["gh", "api", ruta], check=True, capture_output=True, text=True, timeout=60).stdout
    return json.loads(salida)


def _raiz(repo: str, commit: str, api: Callable) -> dict:
    arbol = api(f"repos/{repo}/git/trees/{commit}")
    if arbol.get("truncated") is not False:
        raise ValueError("árbol incompleto")
    return {e["path"]: (e["mode"], e["type"], e["sha"]) for e in arbol["tree"]}


def _version(repo: str, sha: str, api: Callable) -> tuple:
    blob = api(f"repos/{repo}/git/blobs/{sha}")
    if blob.get("encoding") != "base64":
        raise ValueError("contenido ilegible")
    m = _VERSION.fullmatch(base64.b64decode(blob["content"]))
    if not m:
        raise ValueError(f"{FICHERO} no es exactamente un X.Y.Z")
    return tuple(int(x) for x in m.groups()[:3]), m.group(4)


def decidir(repo: str, pr: int, sha: str, api: Callable = gh_api) -> tuple[bool, str]:
    """(exento, motivo) del PR en la cabeza `sha`."""
    try:
        datos = api(f"repos/{repo}/pulls/{pr}")
        if datos["head"]["sha"] != sha:
            return False, "la cabeza del PR ha cambiado"
        ficheros = api(f"repos/{repo}/pulls/{pr}/files?per_page=100")
        if datos["changed_files"] != 1 or len(ficheros) != 1:
            return False, "cambia más de un fichero (o ninguno)"
        unico = ficheros[0]
        if unico["filename"] != FICHERO or unico["status"] != "modified" or unico.get("previous_filename"):
            return False, f"el cambio no es una modificación de {FICHERO} en la raíz"
        comun = api(f"repos/{repo}/compare/{datos['base']['sha']}...{sha}")["merge_base_commit"]["sha"]
        antes, despues = _raiz(repo, comun, api), _raiz(repo, sha, api)
        # Los SHA de los subárboles cubren todo el repo: solo puede diferir la entrada VERSION.
        if {n for n in antes.keys() | despues.keys() if antes.get(n) != despues.get(n)} != {FICHERO}:
            return False, f"el árbol cambia algo más que {FICHERO}"
        viejo, nuevo = antes[FICHERO], despues[FICHERO]
        if viejo[:2] != ("100644", "blob") or nuevo[:2] != ("100644", "blob"):
            return False, f"{FICHERO} cambia de modo o no es un fichero normal"
        (anterior, fin_a), (siguiente, fin_b) = _version(repo, viejo[2], api), _version(repo, nuevo[2], api)
        if fin_a != fin_b:
            return False, f"{FICHERO} cambia algo además del número"
        if siguiente <= anterior:
            return False, "la versión nueva no es mayor"
        texto = [".".join(map(str, v)) for v in (anterior, siguiente)]
        return True, f"el PR solo sube {FICHERO} de {texto[0]} a {texto[1]}"
    except Exception as e:  # ante la duda, se revisa
        return False, f"no se pudo comprobar ({type(e).__name__}: {e})"


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args(argv)
    exento, motivo = decidir(args.repo, args.pr, args.sha)
    print(("Exento de revisión: " if exento else "Sin exención: ") + " ".join(motivo.split()))
    for variable, texto in (("GITHUB_OUTPUT", f"exento={'true' if exento else 'false'}\n"),
                            ("GITHUB_STEP_SUMMARY",
                             f"## Revisión Claude no necesaria\n\nNo se llama a Claude: {motivo}. "
                             "El check `tests` sigue siendo obligatorio.\n" if exento else "")):
        if texto and os.environ.get(variable):
            with open(os.environ[variable], "a", encoding="utf-8") as salida:
                salida.write(texto)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
