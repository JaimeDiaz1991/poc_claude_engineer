#!/usr/bin/env python3
"""Comprueba la puesta en marcha (ARQ-59): qué falta y cómo arreglarlo. Solo lectura.

Uso: python3 scripts/doctor.py [--clave ABC]. Sale con 1 si falta algo. Nunca muestra el token.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import config_proyecto

TRANSICIONES = ("Por hacer", "En curso", "In Review", "Listo")
ETIQUETA_LAUNCHD = "dev.agentes-lab.despachador"
ETIQUETA_GUARDIAN = "dev.agentes-lab.guardian"


def ejecutar(orden: list, cwd: Path = None) -> tuple:
    """(código, salida estándar); 127 si no se puede ejecutar."""
    try:
        r = subprocess.run(orden, cwd=cwd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""
    return r.returncode, r.stdout


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # la cabecera Authorization no sale del sitio
        return None


def pedir_json(url: str, login: str, token: str):
    credencial = base64.b64encode(f"{login}:{token}".encode()).decode()
    peticion = urllib.request.Request(url, headers={"Authorization": f"Basic {credencial}"})
    with urllib.request.build_opener(_SinRedireccion).open(peticion, timeout=30) as r:
        return json.load(r)


def leer_login(env) -> str:
    if env.get("JIRA_LOGIN"):
        return env["JIRA_LOGIN"]
    try:
        texto = (Path.home() / ".config/.jira/.config.yml").read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r"^login:\s*['\"]?([^'\"\s]+)", texto, re.M)
    return m.group(1) if m else ""


def transiciones_jira(sitio: str, clave: str, login: str, token: str, pedir) -> tuple:
    jql = urllib.parse.quote(f"project = {clave}")
    incidencias = pedir(f"{sitio}/rest/api/3/search/jql?jql={jql}&maxResults=1&fields=key", login, token)["issues"]
    if not incidencias:
        return False, f"crea un ticket de prueba en {clave} para poder leer sus transiciones"
    datos = pedir(f"{sitio}/rest/api/3/issue/{incidencias[0]['key']}/transitions", login, token)
    faltan = [t for t in TRANSICIONES if t not in {x["name"] for x in datos["transitions"]}]
    return not faltan, f"añade en el flujo de {clave} las transiciones: {', '.join(faltan)}" if faltan else ""


def comprobar_publicacion(p, repo: Path, run) -> tuple:
    """(nombre, ok, arreglo) según el modo de publicación, con el mismo orden que el despachador."""
    flujos = repo / ".github" / "workflows"
    ci = flujos / "ci.yml"
    modo = p.publicacion
    if modo in ("auto", "actions"):
        if (flujos / "publicar.yml").exists():
            modo = "cloudflare"
        elif ci.exists() and re.search(r"^  deploy:", ci.read_text(encoding="utf-8"), re.M):
            modo = "deploy-ci"
        else:
            modo = "script" if modo == "auto" else "cloudflare"
    nombre = f"publicación ({modo})"
    if modo == "ninguna":
        return nombre, True, ""
    if modo == "script":
        ok = any(os.access(repo / "scripts" / s, os.X_OK) for s in ("publish.sh", "publicar.sh"))
        return nombre, ok, "crea scripts/publish.sh y dale permiso con chmod +x"
    if modo == "deploy-ci":
        ok = ci.exists() and bool(re.search(r"^  deploy:", ci.read_text(encoding="utf-8"), re.M))
        return nombre, ok, "añade un job «deploy» a .github/workflows/ci.yml"
    if not (flujos / "publicar.yml").exists():
        return nombre, False, "falta .github/workflows/publicar.yml (ver scripts/init-proyecto.py)"
    salidas = config_proyecto.salidas_publicacion(p)
    codigo, salida = run(["gh", "secret", "list", "--env", "produccion", "--json", "name"], repo)
    hay = {s["name"] for s in json.loads(salida or "[]")} if codigo == 0 else set()
    faltan = [salidas[k] for k in config_proyecto.SECRETOS_CLOUDFLARE if salidas[k] not in hay]
    return nombre, not faltan, "; ".join(f"gh secret set {s} --env produccion" for s in faltan)


def copias_revision(repo: Path) -> list:
    """Workflows del repo que copian la lógica de revisión en vez de llamar al de ARQ (ARQ-255)."""
    if (repo / "scripts" / "despachador.py").is_file():
        return []  # el repo del motor es el dueño del original
    copias = []
    for f in sorted((repo / ".github" / "workflows").glob("*.y*ml")):
        texto = f.read_text(encoding="utf-8", errors="replace")
        if "CAMBIOS_NECESARIOS" in texto:
            copias.append(f.name)
    return copias


def comprobar(config, proyectos, *, run=ejecutar, pedir=pedir_json, env=os.environ,
              plataforma=sys.platform, raiz: Path = config_proyecto.RAIZ) -> list:
    """Lista de (nombre, ok, arreglo)."""
    res = []

    def orden(nombre, args, arreglo, cwd=None):
        res.append((nombre, run(args, cwd)[0] == 0, arreglo))

    orden("jira-cli", ["jira", "version"], "instálalo (brew install jira-cli) y ejecuta jira init")
    token = env.get("JIRA_API_TOKEN", "")
    if not token:
        codigo, salida = run(["security", "find-generic-password", "-s", "jira-cli", "-w"], None)
        token = salida.strip() if codigo == 0 else ""
    res.append(("token de Jira en el llavero", bool(token),
                'security add-generic-password -s jira-cli -a "$USER" -w'))
    login = leer_login(env)
    res.append(("login de Jira", bool(login), "ejecuta jira init o define JIRA_LOGIN"))
    orden("gh autenticado", ["gh", "auth", "status"], "gh auth login")
    orden("claude disponible", ["claude", "--version"], "instala Claude Code e inicia sesión")

    for p in proyectos:
        if token and login:
            try:
                ok, arreglo = transiciones_jira(config.sitio, p.clave, login, token, pedir)
            except Exception as e:  # red, permisos o respuesta inesperada: sin volcar cabeceras
                ok, arreglo = False, f"no se pudo consultar Jira ({type(e).__name__}); revisa sitio, token y permisos"
        else:
            ok, arreglo = False, "sin token o login no se puede comprobar"
        res.append((f"{p.clave}: transiciones de Jira", ok, arreglo))
        # Misma precedencia que el despachador (ARQ-164): la variable de entorno manda sobre la configuración
        fija = env.get(f"DESPACHADOR_REPO_{p.clave}")
        repo = Path(fija) if fija else Path(os.path.normpath(raiz / Path(p.repo).expanduser()))
        if not repo.is_dir():
            res.append((f"{p.clave}: repo", False, f"no existe {repo}: clónalo o corrige config/proyecto.json"))
            continue
        for fichero in ("VERSION",):
            res.append((f"{p.clave}: {fichero}", (repo / fichero).is_file(),
                        "créalo con scripts/init-proyecto.py"))
        codigo, salida = run(["gh", "api", "repos/{owner}/{repo}/rules/branches/main"], repo)
        try:
            exigidos = [c["context"] for r in json.loads(salida) if r["type"] == "required_status_checks"
                        for c in r["parameters"]["required_status_checks"]] if codigo == 0 else []
        except (ValueError, KeyError, TypeError):
            exigidos = []
        res.append((f"{p.clave}: ruleset con check «tests»", "tests" in exigidos,
                    "Settings → Rules: ruleset de main que exija el check «tests»" if codigo == 0 else
                    "no se pudo consultar con gh: revisa gh auth status y los permisos sobre el repo"))
        if p.autonomia >= 2:  # ARQ-94
            res.append((f"{p.clave}: ruleset con check «validacion-aceptacion»", "validacion-aceptacion" in exigidos,
                        "Settings → Rules: añade el check «validacion-aceptacion» a la ruleset de main"
                        if codigo == 0 else "no se pudo consultar con gh: revisa gh auth status"))
        for copia in copias_revision(repo):
            res.append((f"{p.clave}: copia local de la revisión ({copia})", False,
                        "llama al workflow reutilizable de ARQ (docs/adoptar-en-un-proyecto.md)"))
        nombre, ok, arreglo = comprobar_publicacion(p, repo, run)
        res.append((f"{p.clave}: {nombre}", ok, arreglo))

    if plataforma == "darwin":
        orden("launchd (despachador)", ["launchctl", "print", f"gui/{os.getuid()}/{ETIQUETA_LAUNCHD}"],
              "./scripts/despachador-control.sh encender")
        orden("launchd (guardián)", ["launchctl", "print", f"gui/{os.getuid()}/{ETIQUETA_GUARDIAN}"],
              "./scripts/despachador-control.sh encender")
    else:
        res.append(("launchd (despachador)", False, "solo en macOS: usa despachador.yml en Actions"))
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--clave", help="comprobar solo este proyecto")
    a = ap.parse_args(argv)
    try:
        config = config_proyecto.cargar()
    except config_proyecto.ErrorProyecto as e:
        print(f"✗ config/proyecto.json: {e}")
        return 1
    proyectos = [p for p in config.proyectos if a.clave in (None, p.clave)]
    if not proyectos:
        print(f"✗ {a.clave} no está en config/proyecto.json: ejecuta scripts/init-proyecto.py")
        return 1
    resultados = comprobar(config, proyectos)
    for nombre, ok, arreglo in resultados:
        print(f"✓ {nombre}" if ok else f"✗ {nombre}\n    → {arreglo}")
    faltan = sum(not ok for _, ok, _ in resultados)
    print(f"\n{faltan} comprobación(es) pendiente(s)." if faltan else "\nTodo listo.")
    return 1 if faltan else 0


if __name__ == "__main__":
    sys.exit(main())
