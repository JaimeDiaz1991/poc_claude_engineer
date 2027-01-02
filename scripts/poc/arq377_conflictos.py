"""Experimento local sobre revisiones de confianza y un remoto desechable."""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

GENERADOS = frozenset(
    {"docs/generado/inventario.md"}
    | {f"docs/assets/{nombre}{variante}-{tema}.svg"
       for nombre in ("viaje", "arquitectura", "recuperacion", "coste-fases", "coste-tallas")
       for variante in (("", "-estatico") if not nombre.startswith("coste-") else ("",))
       for tema in ("claro", "oscuro")}
)
PERMITIDOS = GENERADOS | {"VERSION"}


def clasificar(ruta):
    if ruta in PERMITIDOS:
        return "mecanico"
    if ruta.endswith((".py", ".js", ".md", ".html")):
        return "semantico"
    return "desconocido"


def git(cwd, *args, check=True):
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=PoC",
         "-c", "user.email=poc", *args],
        cwd=cwd, check=check, capture_output=True, timeout=180,
    )


def etapas(cwd, ruta):
    registros = git(cwd, "ls-files", "-u", "-z", "--", ruta).stdout.split(b"\0")
    campos = [registro.split(b"\t", 1)[0].split() for registro in registros if registro]
    if [(modo, numero) for modo, _, numero in campos] != [
        (b"100644", b"1"), (b"100644", b"2"), (b"100644", b"3"),
    ]:
        raise ValueError(ruta)
    return [git(cwd, "cat-file", "blob", sha.decode()).stdout for _, sha, _ in campos]


def nueva_version(base, rama, main):
    def version(blob):
        if not re.fullmatch(rb"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\n?", blob):
            raise ValueError("VERSION")
        return tuple(map(int, blob.strip().split(b".")))

    mayor, menor, parche = version(base)
    propia, principal = version(rama), version(main)
    if principal <= (mayor, menor, parche) or principal[0] != mayor:
        raise ValueError("VERSION")
    if propia == (mayor, menor, parche + 1):
        siguiente = (principal[0], principal[1], principal[2] + 1)
    elif propia == (mayor, menor + 1, 0):
        siguiente = (principal[0], principal[1] + 1, 0)
    else:
        raise ValueError("VERSION")
    return (".".join(map(str, siguiente)) + "\n").encode()


def esperado(cwd):
    codigo = (
        "import json, sys; sys.path.insert(0, 'scripts'); "
        "import documentacion; print(json.dumps({str(k): v for k, v "
        "in documentacion.esperado().items()}))"
    )
    salida = subprocess.check_output([sys.executable, "-B", "-c", codigo], cwd=cwd, timeout=120)
    return {ruta: contenido.encode() for ruta, contenido in json.loads(salida).items()}


def resolver(copia, temporal, rutas, rama, main):
    blobs = {ruta: etapas(copia, ruta) for ruta in rutas}
    cambios = {}
    if "VERSION" in blobs:
        cambios["VERSION"] = nueva_version(*blobs["VERSION"])
        etiqueta = "refs/tags/v" + cambios["VERSION"].decode().strip()
        if git(copia, "show-ref", "--verify", "--quiet", etiqueta, check=False).returncode != 1:
            raise ValueError("VERSION")
    generados = GENERADOS.intersection(rutas)
    if generados:
        for numero, sha in ((1, rama), (2, main)):
            padre = temporal / f"padre-{numero}"
            git(copia, "worktree", "add", "--detach", str(padre), sha)
            salida = esperado(padre)
            for ruta in generados:
                if salida.get(ruta) != blobs[ruta][numero]:
                    raise ValueError(ruta)
        salida = esperado(copia)
        for ruta in generados:
            if ruta not in salida:
                raise ValueError(ruta)
            cambios[ruta] = salida[ruta]
    for ruta, contenido in cambios.items():
        destino = copia / ruta
        if destino.resolve() != destino or not destino.is_file():
            raise ValueError(ruta)
        destino.write_bytes(contenido)
        git(copia, "--literal-pathspecs", "add", "--", ruta)


def analizar(origen, rama, main, nombre, pruebas=()):
    """Con pruebas, intenta reproducir el flujo completo en un remoto local efímero."""
    revisiones = []
    for rev in (rama, main):
        lectura = git(origen, "rev-parse", "--verify", "--end-of-options",
                      rev + "^{commit}", check=False)
        if lectura.returncode:
            return {"estado": "no_medida", "conflictos": [], "referencia": rev,
                    "mensaje": "arq377_referencia_ilegible"}
        revisiones.append(lectura.stdout.decode().strip())
    rama, main = revisiones
    ref = f"refs/heads/{nombre}"
    git(origen, "check-ref-format", ref)
    with tempfile.TemporaryDirectory(prefix=".arq377-", dir=Path.cwd()) as directorio:
        temporal = Path(directorio).resolve()
        remoto, copia = temporal / "remoto.git", temporal / "copia"
        git(temporal, "clone", "--shared", "--bare", "--", str(origen.resolve()), str(remoto))
        git(remoto, "update-ref", ref, rama)
        git(temporal, "clone", "--shared", "--branch", nombre, "--", str(remoto), str(copia))
        fusion = git(copia, "merge", "--no-commit", "--no-ff", main, check=False)
        rutas = sorted(os.fsdecode(p) for p in git(
            copia, "diff", "--name-only", "--diff-filter=U", "-z",
        ).stdout.split(b"\0") if p)
        diagnosticos = [
            {"ruta": ruta, "clase": clasificar(ruta), "mensaje": f"arq377_{clasificar(ruta)}"}
            for ruta in rutas
        ]
        resultado = {"estado": "sin_conflictos", "conflictos": diagnosticos}
        if not rutas:
            fusion.check_returncode()
            return resultado
        if fusion.returncode != 1:
            fusion.check_returncode()
        if any(ruta not in PERMITIDOS for ruta in rutas):
            return dict(resultado, estado="revision")
        if not pruebas:
            return dict(resultado, estado="candidato")
        try:
            resolver(copia, temporal, rutas, rama, main)
            for padre in (rama, main):
                git(copia, "diff", "--cached", "--check", padre)
            arbol = git(copia, "write-tree").stdout
        except (ValueError, subprocess.SubprocessError, OSError) as error:
            ruta = str(error) if isinstance(error, ValueError) and str(error) in rutas else None
            return dict(resultado, estado="revision", ruta=ruta, mensaje="arq377_verificacion")
        try:
            verificacion = subprocess.run(pruebas, cwd=copia, stdout=sys.stderr, timeout=1800)
        except (OSError, subprocess.TimeoutExpired):
            return dict(resultado, estado="revision", mensaje="arq377_tests_no_completados")
        if verificacion.returncode:
            return dict(resultado, estado="tests_rojos", codigo=verificacion.returncode,
                        mensaje="arq377_tests_rojos")
        if (git(copia, "write-tree").stdout != arbol
                or git(copia, "diff", "--quiet", check=False).returncode
                or git(copia, "rev-parse", "HEAD", "MERGE_HEAD").stdout.decode().split() != [rama, main]):
            return dict(resultado, estado="revision", mensaje="arq377_verificacion")
        git(copia, "commit", "--no-gpg-sign", "-m", "PoC ARQ-377")
        commit = git(copia, "rev-parse", "HEAD").stdout.decode().strip()
        for padre in (rama, main):
            git(copia, "merge-base", "--is-ancestor", padre, commit)
        push = git(copia, "push", "--porcelain", str(remoto), f"{commit}:{ref}", check=False)
        if push.returncode:
            detalle = b"\n".join((push.stdout.strip(), push.stderr.strip()))
            return dict(resultado, estado="revision", mensaje="arq377_push_rechazado",
                        codigo=push.returncode, detalle=detalle.decode(errors="replace").strip())
        return dict(resultado, estado="publicado_local", commit=commit)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ramas", nargs="+", help="Referencias de la muestra, en orden")
    parser.add_argument("principal", help="Referencia principal común a todos los casos")
    parser.add_argument("--nombre", required=True)
    parser.add_argument("--pruebas", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    resultados = [
        analizar(Path.cwd(), rama, args.principal, args.nombre, args.pruebas)
        for rama in args.ramas
    ]
    if len(resultados) == 1:
        print(json.dumps(resultados[0]))
    else:
        print(json.dumps([dict(caso, rama=rama) for rama, caso in zip(args.ramas, resultados)]))


if __name__ == "__main__":
    main()
