#!/usr/bin/env python3
"""Despachador de tickets de Jira para el equipo de agentes.

Cada ejecución toma UN ticket del proyecto CONV en «Tareas por hacer» (el de más prioridad
y más antiguo, sin la etiqueta «bloqueado») y lo lleva hasta producción sin intervención:

  1. Lo reclama: se lo asigna y lo mueve a «En curso».
  2. Crea una rama CONV-N-... en un worktree aparte (no toca tu copia de trabajo).
  3. Lanza Claude Code sin ventana (claude -p, modo auto) con el flujo
     planificador → programador → revisor. El agente comenta en el ticket y hace commit.
  4. Comprueba de forma independiente que los tests pasan.
  5. Sube la versión (Bug → parche, resto → menor), abre el PR y lo fusiona.
  6. Etiqueta la versión en GitHub, despliega en Cloudflare y publica la versión en Jira
     (fixVersion del ticket) y mueve el ticket a «Finalizada».

Si algo falla, devuelve el ticket a «Tareas por hacer» con la etiqueta «bloqueado» y un
comentario con el motivo. Para reintentarlo, quita la etiqueta.

Uso:
  python3 scripts/despachador.py            # procesa un ticket, si hay
  python3 scripts/despachador.py --simular  # solo muestra qué ticket cogería
"""

from __future__ import annotations

import base64
import datetime as dt
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

# --- Configuración -------------------------------------------------------------------------
JIRA = "https://jaime-is-a-dev.atlassian.net"
LOGIN = "Jaime7.inf@gmail.com"
PROYECTO = "CONV"
WEB_PUBLICA = "https://poc-conversor.agentes-lab.workers.dev"
REPO = Path(__file__).resolve().parent.parent           # ~/agentes-lab
WORKTREES = REPO.parent / "agentes-lab-worktrees"        # fuera del repo
LOGS = REPO / "logs"
TIEMPO_MAX_AGENTE = 60 * 60                              # segundos
TIPOS_PARCHE = {"bug", "error", "fallo"}                 # el resto sube versión menor
ETIQUETA_BLOQUEO = "bloqueado"

# Transiciones (nombres para `jira issue move`; no coinciden con los estados del tablero)
T_EN_CURSO, T_POR_HACER, T_LISTO = "En curso", "Por hacer", "Listo"

JQL_PENDIENTES = (
    f'project = {PROYECTO} AND status = "To Do" '
    f'AND (labels IS EMPTY OR labels NOT IN ({ETIQUETA_BLOQUEO})) '
    "ORDER BY priority DESC, created ASC"
)


# --- Utilidades ----------------------------------------------------------------------------
def ahora() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    print(f"[{ahora()}] {msg}", flush=True)


def sh(*args: str, cwd: Path | None = None, timeout: int = 600, check: bool = True) -> str:
    """Ejecuta un comando y devuelve stdout. Si check y falla, lanza RuntimeError."""
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        salida = (r.stdout + r.stderr).strip()[-2000:]
        raise RuntimeError(f"Falló `{' '.join(args[:4])}…` (código {r.returncode}):\n{salida}")
    return r.stdout.strip()


def cargar_token() -> None:
    if not os.environ.get("JIRA_API_TOKEN"):
        os.environ["JIRA_API_TOKEN"] = sh("security", "find-generic-password", "-s", "jira-cli", "-w")


def api(metodo: str, ruta: str, cuerpo: dict | None = None, params: dict | None = None):
    url = JIRA + ruta + ("?" + urllib.parse.urlencode(params) if params else "")
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    cred = base64.b64encode(f"{LOGIN}:{os.environ['JIRA_API_TOKEN']}".encode()).decode()
    req = urllib.request.Request(url, data=datos, method=metodo, headers={
        "Authorization": f"Basic {cred}", "Accept": "application/json",
        "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        texto = r.read().decode()
    return json.loads(texto) if texto else None


def jira(*args: str) -> str:
    return sh("jira", *args, timeout=120)


def comentar(clave: str, texto: str) -> None:
    jira("issue", "comment", "add", clave, texto, "--no-input")


def slug(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:40].strip("-") or "tarea"


def subir_version(version: str, tipo: str) -> str:
    mayor, menor, parche = (int(x) for x in version.split("."))
    if tipo.lower() in TIPOS_PARCHE:
        return f"{mayor}.{menor}.{parche + 1}"
    return f"{mayor}.{menor + 1}.0"


# --- Pasos ---------------------------------------------------------------------------------
def siguiente_ticket() -> dict | None:
    r = api("GET", "/rest/api/3/search/jql", params={
        "jql": JQL_PENDIENTES, "fields": "summary", "maxResults": "1"})
    if not r["issues"]:
        return None
    clave = r["issues"][0]["key"]
    f = api("GET", f"/rest/api/2/issue/{clave}", params={
        "fields": "summary,description,issuetype,priority,comment"})["fields"]
    comentarios = "\n\n".join(
        f"- {c['author']['displayName']}: {c['body']}" for c in f["comment"]["comments"][-10:])
    return {
        "clave": clave, "resumen": f["summary"], "descripcion": f.get("description") or "(sin descripción)",
        "tipo": f["issuetype"]["name"], "comentarios": comentarios or "(sin comentarios)",
    }


def reclamar(t: dict) -> None:
    jira("issue", "assign", t["clave"], jira("me"))
    jira("issue", "move", t["clave"], T_EN_CURSO)
    comentar(t["clave"], f"🤖 El equipo de agentes toma este ticket ({ahora()}).")


def preparar_worktree(t: dict) -> tuple[Path, str]:
    rama = f"{t['clave']}-{slug(t['resumen'])}"
    ruta = WORKTREES / t["clave"]
    sh("git", "fetch", "origin", "main", cwd=REPO)
    if ruta.exists():
        sh("git", "worktree", "remove", "--force", str(ruta), cwd=REPO, check=False)
        shutil.rmtree(ruta, ignore_errors=True)
    sh("git", "branch", "-D", rama, cwd=REPO, check=False)
    sh("git", "worktree", "add", "-b", rama, str(ruta), "origin/main", cwd=REPO)
    return ruta, rama


def lanzar_agente(t: dict, ruta: Path, resultado: Path, log_agente: Path) -> dict:
    plantilla = (REPO / "scripts" / "prompt-agente.md").read_text()
    prompt = plantilla.format(resultado=resultado, **t)
    resultado.unlink(missing_ok=True)
    log(f"Lanzando agente en {ruta} (log: {log_agente})")
    with open(log_agente, "w") as salida:
        r = subprocess.run(
            ["claude", "-p", prompt, "--permission-mode", "auto", "--permission-prompts", "none",
             "--add-dir", str(LOGS), "--output-format", "json"],
            cwd=ruta, stdout=salida, stderr=subprocess.STDOUT, text=True, timeout=TIEMPO_MAX_AGENTE)
    if r.returncode != 0:
        raise RuntimeError(f"El agente terminó con código {r.returncode}. Ver {log_agente}")
    if not resultado.exists():
        raise RuntimeError(f"El agente no escribió {resultado.name}. Ver {log_agente}")
    datos = json.loads(resultado.read_text())
    if datos.get("resultado") != "ok":
        raise RuntimeError("El agente no pudo completar el ticket: " + datos.get("motivo", "sin motivo"))
    return datos


def verificar(ruta: Path) -> None:
    if sh("git", "status", "--porcelain", cwd=ruta):
        raise RuntimeError("El agente dejó cambios sin commit:\n" + sh("git", "status", "--short", cwd=ruta))
    if sh("git", "rev-list", "--count", "origin/main..HEAD", cwd=ruta) == "0":
        raise RuntimeError("El agente no hizo ningún commit en la rama.")
    sh("python3", "-m", "pytest", "-q", cwd=ruta, timeout=900)
    if (ruta / "package.json").exists():
        sh("npm", "test", cwd=ruta, timeout=900)


def publicar(t: dict, ruta: Path, rama: str, datos: dict) -> tuple[str, str]:
    actual = (ruta / "VERSION").read_text().strip()
    nueva = subir_version(actual, t["tipo"])
    (ruta / "VERSION").write_text(nueva + "\n")
    sh("git", "commit", "-am", f"{t['clave']}: versión {nueva}", cwd=ruta)
    sh("git", "push", "-u", "origin", rama, cwd=ruta, timeout=300)

    cuerpo = (f"Ticket: {JIRA}/browse/{t['clave']}\n\n{datos.get('resumen', '')}\n\n"
              f"Veredicto del revisor: {datos.get('veredicto', '-')}\n\n"
              "🤖 Desarrollado y fusionado automáticamente por el despachador de agentes.")
    url_pr = sh("gh", "pr", "create", "--base", "main", "--head", rama,
                "--title", f"{t['clave']}: {t['resumen']} (v{nueva})", "--body", cuerpo, cwd=ruta)
    sh("gh", "pr", "merge", url_pr, "--squash", cwd=ruta, timeout=300)
    sh("git", "push", "origin", "--delete", rama, cwd=ruta, check=False)

    # Etiqueta y release sobre el main fusionado, y despliegue desde ese mismo estado
    sh("git", "fetch", "origin", "main", cwd=ruta)
    sh("git", "checkout", "--detach", "origin/main", cwd=ruta)
    sh("git", "tag", f"v{nueva}", cwd=ruta)
    sh("git", "push", "origin", f"v{nueva}", cwd=ruta)
    sh("gh", "release", "create", f"v{nueva}", "--title", f"v{nueva}",
       "--notes", f"{t['clave']}: {t['resumen']}\n\n{url_pr}", cwd=ruta)
    sh(str(ruta / "scripts" / "publicar.sh"), cwd=ruta, timeout=900)
    return nueva, url_pr


def cerrar_en_jira(t: dict, version: str, url_pr: str) -> None:
    nombre = f"v{version}"
    proyecto = api("GET", f"/rest/api/3/project/{PROYECTO}")
    if nombre not in {v["name"] for v in proyecto.get("versions", [])}:
        api("POST", "/rest/api/3/version", {
            "name": nombre, "projectId": int(proyecto["id"]), "released": True,
            "releaseDate": dt.date.today().isoformat(),
            "description": f"{t['clave']}: {t['resumen']}"})
    jira("issue", "edit", t["clave"], "--fix-version", nombre, "--no-input")
    jira("issue", "move", t["clave"], T_LISTO)
    comentar(t["clave"], f"✅ Publicado en {nombre}.\nPR: {url_pr}\nWeb: {WEB_PUBLICA}")


def bloquear(t: dict, motivo: str, log_agente: Path) -> None:
    log(f"BLOQUEADO {t['clave']}: {motivo}")
    try:
        jira("issue", "move", t["clave"], T_POR_HACER)
        jira("issue", "edit", t["clave"], "--label", ETIQUETA_BLOQUEO, "--no-input")
        comentar(t["clave"], f"⛔ El equipo de agentes no pudo completar este ticket.\n\n{motivo[:1500]}\n\n"
                             f"Log en el Mac: {log_agente}\nPara reintentarlo, quita la etiqueta «{ETIQUETA_BLOQUEO}».")
    except Exception as e:  # no ocultar el error original si Jira también falla
        log(f"Además falló al actualizar Jira: {e}")


def limpiar(ruta: Path, rama: str) -> None:
    sh("git", "worktree", "remove", "--force", str(ruta), cwd=REPO, check=False)
    sh("git", "branch", "-D", rama, cwd=REPO, check=False)


# --- Principal -----------------------------------------------------------------------------
def main() -> int:
    LOGS.mkdir(exist_ok=True)
    WORKTREES.mkdir(exist_ok=True)
    cerrojo = open(LOGS / "despachador.lock", "w")
    try:
        fcntl.flock(cerrojo, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("Ya hay un despachador trabajando; salgo.")
        return 0

    cargar_token()
    t = siguiente_ticket()
    if t is None:
        log("No hay tickets pendientes.")
        return 0
    log(f"Siguiente ticket: {t['clave']} [{t['tipo']}] {t['resumen']}")
    if "--simular" in sys.argv:
        return 0

    log_agente = LOGS / f"{t['clave']}-{dt.datetime.now():%Y%m%d-%H%M%S}.log"
    resultado = LOGS / f"{t['clave']}-resultado.json"
    ruta, rama = None, ""
    reclamar(t)
    try:
        ruta, rama = preparar_worktree(t)
        datos = lanzar_agente(t, ruta, resultado, log_agente)
        verificar(ruta)
        version, url_pr = publicar(t, ruta, rama, datos)
        cerrar_en_jira(t, version, url_pr)
        log(f"HECHO {t['clave']} → v{version} ({url_pr})")
    except Exception as e:
        bloquear(t, str(e), log_agente)
        return 1
    finally:
        if ruta is not None:
            limpiar(ruta, rama)
    return 0


if __name__ == "__main__":
    sys.exit(main())
