#!/usr/bin/env python3
"""Puesta en marcha de un repo y un proyecto de Jira nuevos (ARQ-59).

Uso: python3 scripts/init-proyecto.py --sitio https://X.atlassian.net --clave ABC --repo ../mi-repo
No sobrescribe ficheros existentes ni toca Jira o GitHub: deja instrucciones. No pide ni escribe tokens.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import config_proyecto

RAIZ = config_proyecto.RAIZ
MODOS = config_proyecto.PUBLICACIONES
# Ficheros que delatan un proyecto que ya funciona: no se le imponen tests (ARQ-61)
SENALES_EXISTENTE = ("scripts/prompt-agente.md", "scripts/publicar.sh", "scripts/publish.sh",
                     ".github/workflows/ci.yml", ".github/workflows/publicar.yml")
# Sin .gitignore, las cachés de los tests dejan el worktree «sucio» y el despachador bloquea el ticket (ARQ-62)
GITIGNORE = "__pycache__/\n.pytest_cache/\nnode_modules/\n"
# Sin ningún test, pytest sale con código 5 y el CI de un repo vacío nace en rojo (ARQ-62)
TEST_INICIAL = "def test_repo_listo():\n    assert True\n"
PUBLISH_SH = '#!/bin/sh\nset -eu\necho "Edita scripts/publish.sh con tu despliegue" >&2\nexit 1\n'


def configurar(sitio: str, clave: str, repo: Path, *, publicacion: str, tests: list | None, board: str = "",
               web: str = "", raiz: Path = RAIZ, reemplazar: bool = False) -> str:
    """Añade el proyecto a <raiz>/config/proyecto.json, validando antes de escribir."""
    ruta = raiz / "config" / "proyecto.json"
    sitio = sitio.rstrip("/")
    nuevo = {"clave": clave, "repo": os.path.relpath(repo.resolve(), raiz.resolve()),
             **({"publicacion": publicacion} if publicacion != "auto" else {}),
             **({"tests": tests} if tests else {}), **({"web": web} if web else {})}
    datos = {"jira": {"sitio": sitio, "board": board or f"Tablero de {clave}"}, "proyectos": []}
    if ruta.exists() and not reemplazar:
        config_proyecto.cargar(ruta)
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        if datos["jira"]["sitio"].rstrip("/") != sitio:
            raise config_proyecto.ErrorProyecto(
                f"{ruta} apunta a otro sitio de Jira; usa --reemplazar para sustituir la configuración")
        if any(p["clave"] == clave for p in datos["proyectos"]):
            return f"sin cambios: {clave} ya está en config/proyecto.json"
    datos["proyectos"].append(nuevo)
    config_proyecto.validar(datos)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return f"escrito: config/proyecto.json ({clave})"


def tiene_despliegue(repo: Path) -> bool:
    """¿Hay algo que el modo auto pueda detectar? Sin ello intentaría ejecutar un script que no existe."""
    if any((repo / f).exists() for f in (".github/workflows/publicar.yml", "scripts/publish.sh",
                                         "scripts/publicar.sh")):
        return True
    ci = repo / ".github" / "workflows" / "ci.yml"
    return ci.exists() and bool(re.search(r"^  deploy:", ci.read_text(encoding="utf-8"), re.M))


def copiar_plantillas(repo: Path, *, sitio: str, clave: str, publicacion: str, tests: list,
                      raiz: Path = RAIZ) -> list:
    def plantilla(nombre: str) -> str:
        return (raiz / "plantillas" / nombre).read_text(encoding="utf-8")

    sin_tests = (not (repo / ".github" / "workflows" / "ci.yml").exists()
                 and any("pytest" in t for t in tests)
                 and not any(repo.rglob("test_*.py")) and not any(repo.rglob("*_test.py")))
    ficheros = {
        "VERSION": "0.1.0\n",
        ".gitignore": GITIGNORE,
        **({"tests/test_inicial.py": TEST_INICIAL} if sin_tests else {}),
        "scripts/prompt-agente.md": (raiz / "scripts" / "prompt-agente.md").read_text(encoding="utf-8"),
        "CLAUDE.md": plantilla("CLAUDE.md").replace("{clave}", clave).replace("{sitio}", sitio)
                     .replace("{tests}", "\n".join(f"- `{t}`" for t in tests)),
        ".github/workflows/ci.yml": plantilla("ci.yml").replace(
            "{ordenes}", "\n".join(f"          {t}" for t in tests)),
    }
    if publicacion == "cloudflare":
        ficheros[".github/workflows/publicar.yml"] = plantilla("publicar.yml")
    if publicacion == "script":
        ficheros["scripts/publish.sh"] = PUBLISH_SH
    hechos = []
    for nombre, contenido in ficheros.items():
        destino = repo / nombre
        if destino.exists():
            hechos.append(f"ya existe (no se toca): {nombre}")
            continue
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(contenido, encoding="utf-8")
        if nombre.endswith(".sh"):
            destino.chmod(0o755)
        hechos.append(f"creado: {nombre}")
    return hechos


def instrucciones(clave: str, publicacion: str) -> str:
    pasos = [
        f"Jira ({clave}): en el flujo de trabajo crea las transiciones «Por hacer», «En curso», «In Review» y "
        "«Listo» (jira-cli no puede crearlas). La etiqueta «bloqueado» se crea sola al ponerla en un ticket.",
        "Token de Jira en el llavero (lo pide de forma oculta): security add-generic-password -s jira-cli -a \"$USER\" -w",
        "GitHub: gh auth login; gh repo edit --enable-auto-merge --enable-squash-merge --delete-branch-on-merge",
        "Sube las plantillas a main (repo vacío: commit y git push -u origin main; si ya tiene main: en un PR) "
        "y crea en Settings → Rules una ruleset de main que exija PR y el check «tests».",
        f"Crea un primer ticket en {clave} antes de doctor (sin ninguno no puede leer las transiciones) "
        "y ponle una etiqueta de talla (p. ej. talla-xs): sin ella el despachador no lo coge.",
    ]
    if publicacion == "cloudflare":
        pasos.append("Añade wrangler.toml, crea el environment «produccion» (solo main) y ejecuta: "
                     "gh secret set CLOUDFLARE_API_TOKEN --env produccion; "
                     "gh secret set CLOUDFLARE_ACCOUNT_ID --env produccion")
    if publicacion == "script":
        pasos.append("Edita scripts/publish.sh con tu despliegue.")
    pasos.append(f"Comprueba: python3 scripts/doctor.py --clave {clave}; después "
                 "./scripts/despachador-control.sh encender")
    return "\n".join(f"{i}. {p}" for i, p in enumerate(pasos, 1))


def main(argv=None, *, raiz: Path = RAIZ) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sitio", required=True)
    ap.add_argument("--clave", required=True)
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--board", default="")
    ap.add_argument("--web", default="")
    ap.add_argument("--publicacion", choices=MODOS,
                    help="por defecto: auto (detectar) si el repo ya despliega; si no, ninguna")
    ap.add_argument("--test", action="append", dest="tests", help="comando de test (repetible)")
    ap.add_argument("--reemplazar", action="store_true", help="descarta los proyectos ya configurados")
    a = ap.parse_args(argv)
    repo = a.repo.expanduser()
    if not repo.is_dir():
        print(f"No existe el directorio del repo: {repo}", file=sys.stderr)
        return 1
    existente = any((repo / f).exists() for f in SENALES_EXISTENTE)
    publicacion = a.publicacion or ("auto" if tiene_despliegue(repo) else "ninguna")
    # En las plantillas siempre hay órdenes; en la configuración de un proyecto existente solo las explícitas
    tests = a.tests or ["python3 -m pytest -q", *(["npm test"] if (repo / "package.json").exists() else [])]
    try:
        print(configurar(a.sitio, a.clave, repo, publicacion=publicacion,
                         tests=a.tests if existente else tests, board=a.board,
                         web=a.web, raiz=raiz, reemplazar=a.reemplazar))
    except config_proyecto.ErrorProyecto as e:
        print(e, file=sys.stderr)
        return 1
    for linea in copiar_plantillas(repo, sitio=a.sitio.rstrip("/"), clave=a.clave,
                                   publicacion=publicacion, tests=tests, raiz=raiz):
        print(linea)
    print("\nPasos pendientes:\n" + instrucciones(a.clave, publicacion))
    return 0


if __name__ == "__main__":
    sys.exit(main())
