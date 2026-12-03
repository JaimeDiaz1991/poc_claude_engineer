#!/usr/bin/env python3
"""Despachador de tickets de Jira para el equipo de agentes.

Cada ejecución toma UN ticket en «Tareas por hacer» de cualquiera de los proyectos de PROYECTOS
(CONV → este repo, BOLO → ~/bolometro), el de más prioridad y más antiguo sin la etiqueta
«bloqueado», y lo lleva hasta producción sin intervención en el repo de su proyecto:

  1. Lo reclama: se lo asigna y lo mueve a «En curso».
  2. Crea una rama CLAVE-N-... en un worktree aparte (no toca tu copia de trabajo).
  3. Lanza Claude Code sin ventana (claude -p, modo auto) con el flujo
     planificador → programador → revisor (el prompt es scripts/prompt-agente.md del repo
     del proyecto). El agente comenta en el ticket y hace commit.
  4. Comprueba de forma independiente que los tests pasan.
  5. Sube la versión (Bug → parche, resto → menor), abre el PR y activa el auto-merge:
     GitHub lo fusiona solo cuando el check requerido «tests» pasa (ruleset de main).
     Si el repo no tiene ruleset o auto-merge, espera él mismo a los checks y después
     fusiona. Nunca fusiona a ciegas. Si el CI falla, cierra el PR y borra la rama.
  6. Publica, con un solo camino según lo que tenga el main fusionado:
       a) .github/workflows/publicar.yml (CONV): GitHub Actions pasa los tests, despliega en
          Cloudflare y crea el tag y la release; el despachador solo espera a ese run.
       b) un job «deploy» en .github/workflows/ci.yml: el despachador crea el tag y la release y
          espera a que el run de ci.yml termine con el job deploy en verde (no ejecuta scripts).
       c) ninguno de los dos: el despachador etiqueta, crea la release y ejecuta
          scripts/publish.sh (o scripts/publicar.sh si no existe) desde el Mac.
     Después publica la versión en Jira (fixVersion del ticket) y mueve el ticket a «Finalizada».

Si algo falla, devuelve el ticket a «Tareas por hacer» con la etiqueta «bloqueado» y un
comentario con el motivo. Para reintentarlo, quita la etiqueta. Excepción: si falla algo
después de fusionar el PR (la publicación en Actions o en el Mac, o el git posterior), el código
ya está en main; el ticket se queda en «En curso» con la etiqueta «bloqueado» y un comentario
con el motivo (y el enlace al run, si lo hay) y cómo relanzar la publicación.

Uso:
  python3 scripts/despachador.py            # procesa un ticket, si hay
  python3 scripts/despachador.py --simular  # solo muestra qué ticket cogería

Variables de entorno opcionales (sin ellas, comportamiento de siempre en el Mac; las usa el
workflow .github/workflows/despachador.yml): DESPACHADOR_PROYECTOS (p. ej. CONV), DESPACHADOR_LOGS,
DESPACHADOR_WORKTREES, DESPACHADOR_PERMISOS (por defecto «auto»), JIRA_API_TOKEN (si no está,
llavero de macOS) y GITHUB_OUTPUT (--simular escribe hay_ticket=true|false).

Login de Jira: variable de entorno JIRA_LOGIN o, si no está, la línea «login:» del config
de jira-cli (~/.config/.jira/.config.yml o $JIRA_CONFIG_FILE). El correo no va en el repo.
Requiere gh >= 2.40 (gh pr checks --json con el campo «bucket»; gh run list --commit).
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
import time
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Optional

# --- Configuración -------------------------------------------------------------------------
JIRA = "https://jaime-is-a-dev.atlassian.net"
RAIZ_DESPACHADOR = Path(__file__).resolve().parent.parent  # ~/agentes-lab


def ruta_logs(env: Mapping[str, str]) -> Path:
    """Logs y cerrojo comunes a todos. DESPACHADOR_LOGS permite fijarlos (artefactos en Actions)."""
    return Path(env.get("DESPACHADOR_LOGS") or RAIZ_DESPACHADOR / "logs")


def ruta_worktrees(proyecto: "Proyecto", env: Mapping[str, str]) -> Path:
    """Por defecto ~/<repo>-worktrees; DESPACHADOR_WORKTREES lo cambia (runner de Actions)."""
    fija = env.get("DESPACHADOR_WORKTREES")
    return Path(fija) if fija else proyecto.repo.parent / f"{proyecto.repo.name}-worktrees"


LOGS = ruta_logs(os.environ)


@dataclass(frozen=True)
class Proyecto:
    """Un proyecto de Jira y el repo donde se desarrollan sus tickets. Cada repo debe tener
    VERSION, scripts/prompt-agente.md, el job «tests» de CI y, para publicar,
    .github/workflows/publicar.yml, un job «deploy» en ci.yml o, si no, scripts/publish.sh
    (o scripts/publicar.sh)."""
    clave: str
    repo: Path
    web: str

    @property
    def worktrees(self) -> Path:                         # fuera del repo: ~/<repo>-worktrees
        return ruta_worktrees(self, os.environ)


TODOS_LOS_PROYECTOS = {p.clave: p for p in (
    Proyecto("CONV", RAIZ_DESPACHADOR, "https://poc-conversor.agentes-lab.workers.dev"),
    Proyecto("BOLO", RAIZ_DESPACHADOR.parent / "bolometro", "https://bolometro.agentes-lab.workers.dev"),
)}


def filtrar_proyectos(todos: dict, env: Mapping[str, str]) -> dict:
    """DESPACHADOR_PROYECTOS (p. ej. «CONV») limita los proyectos atendidos. Sin ella, todos."""
    pedidos = [c.strip().upper() for c in (env.get("DESPACHADOR_PROYECTOS") or "").split(",") if c.strip()]
    if not pedidos:
        return dict(todos)
    desconocidos = [c for c in pedidos if c not in todos]
    if desconocidos:
        raise ValueError(f"DESPACHADOR_PROYECTOS: proyecto desconocido {', '.join(desconocidos)} "
                         f"(válidos: {', '.join(todos)})")
    return {c: todos[c] for c in pedidos}


PROYECTOS = filtrar_proyectos(TODOS_LOS_PROYECTOS, os.environ)
TIEMPO_MAX_AGENTE = 60 * 60                              # segundos
TIPOS_PARCHE = {"bug", "error", "fallo"}                 # el resto sube versión menor
ETIQUETA_BLOQUEO = "bloqueado"
CONFIG_JIRA_CLI = Path.home() / ".config" / ".jira" / ".config.yml"

# Puerta de CI. «tests» es el `name` del job de .github/workflows/ci.yml y el check requerido
# de la ruleset de main: si se renombra allí, hay que cambiarlo aquí y en la ruleset.
CHECKS_REQUERIDOS = ("tests",)
WORKFLOW_CI = "Tests"                                    # `name:` de ci.yml (filtra checks homónimos)
TIEMPO_MAX_FUSION = 25 * 60                              # segundos esperando a que se fusione
ESPERA_APARICION_CHECKS = 3 * 60                         # si el check no aparece: el CI no arrancó
INTERVALO_SONDEO = 15

# Publicación en GitHub Actions (CONV-6)
WORKFLOW_PUBLICAR = "publicar.yml"                       # .github/workflows/publicar.yml
ARCHIVO_CI = "ci.yml"                                    # .github/workflows/ci.yml (puede tener job deploy)
JOB_DEPLOY = "deploy"
ESPERA_APARICION_PUBLICACION = 3 * 60                    # si el run no aparece: no se disparó
TIEMPO_MAX_PUBLICACION = 45 * 60                         # los jobs suman 30 min de timeout, más la cola
CAMPOS_RUN = "databaseId,headSha,event,status,conclusion,createdAt,url"

# Transiciones (nombres para `jira issue move`; no coinciden con los estados del tablero)
T_EN_CURSO, T_POR_HACER, T_LISTO = "En curso", "Por hacer", "Listo"



def construir_jql(claves) -> str:
    return (
        f'project IN ({", ".join(claves)}) AND status = "To Do" '
        f'AND (labels IS EMPTY OR labels NOT IN ({ETIQUETA_BLOQUEO})) '
        "ORDER BY priority DESC, created ASC"
    )


JQL_PENDIENTES = construir_jql(PROYECTOS)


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


def sh_resultado(*args: str, cwd: Path | None = None, timeout: int = 120) -> tuple[int, str, str]:
    """Como sh(), pero nunca lanza: devuelve (código, stdout, stderr). Es el ejecutor inyectable."""
    try:
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout tras {timeout} s"
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def resolver_login(env: Mapping[str, str], texto_config_jira: Optional[str]) -> str:
    """Login (correo) de Jira: primero JIRA_LOGIN del entorno; si no, la línea `login:` del YAML
    de jira-cli. Así el correo no tiene que estar en el código (el repo es público)."""
    login = (env.get("JIRA_LOGIN") or "").strip()
    if login:
        return login
    for linea in (texto_config_jira or "").splitlines():
        m = re.match(r"""^login:\s*(?:"([^"]*)"|'([^']*)'|([^\s#]*))""", linea)
        if m:
            valor = next((g for g in m.groups() if g is not None), "").strip()
            if valor:
                return valor
    raise RuntimeError("Falta JIRA_LOGIN (ni en el entorno ni en el config de jira-cli)")


def leer_config_jira(env: Mapping[str, str] = os.environ) -> Optional[str]:
    ruta = Path(env.get("JIRA_CONFIG_FILE") or CONFIG_JIRA_CLI)
    try:
        return ruta.read_text()
    except OSError:
        return None


def cargar_token(env=os.environ, plataforma: str = sys.platform) -> None:
    """JIRA_API_TOKEN del entorno; si no está, el llavero de macOS; si no, error claro."""
    if env.get("JIRA_API_TOKEN"):
        return
    if plataforma != "darwin":
        raise RuntimeError("Falta JIRA_API_TOKEN en el entorno (el llavero solo existe en macOS)")
    env["JIRA_API_TOKEN"] = sh("security", "find-generic-password", "-s", "jira-cli", "-w")


def descripcion_log(log_agente: Path, env: Mapping[str, str]) -> str:
    """Dónde mirar el log: la ruta en local, el enlace al run en GitHub Actions."""
    if env.get("GITHUB_RUN_ID") and env.get("GITHUB_REPOSITORY"):
        servidor = env.get("GITHUB_SERVER_URL") or "https://github.com"
        return (f"Log (artefacto del run): {servidor}/{env['GITHUB_REPOSITORY']}"
                f"/actions/runs/{env['GITHUB_RUN_ID']}")
    return f"Log: {log_agente}"


def escribir_salida(t: Optional[dict], env: Mapping[str, str]) -> None:
    """En Actions, publica hay_ticket (y clave) en $GITHUB_OUTPUT. Sin la variable, no hace nada."""
    ruta = env.get("GITHUB_OUTPUT")
    if not ruta:
        return
    with open(ruta, "a") as f:
        f.write(f"hay_ticket={'true' if t else 'false'}\n")
        if t:
            f.write(f"clave={t['clave']}\n")


TOKENS_GITHUB = ("GH_TOKEN", "GITHUB_TOKEN", "DESPACHADOR_GH_TOKEN")


def entorno_agente(env: Mapping[str, str]) -> dict:
    """Entorno del subproceso claude sin tokens de GitHub: el agente lee texto de tickets
    (posible inyección de prompt) y no debe poder hacer push; eso lo hace el despachador."""
    return {k: v for k, v in env.items() if k not in TOKENS_GITHUB}


def modo_permisos(env: Mapping[str, str]) -> str:
    return env.get("DESPACHADOR_PERMISOS") or "auto"


def api(metodo: str, ruta: str, cuerpo: dict | None = None, params: dict | None = None):
    url = JIRA + ruta + ("?" + urllib.parse.urlencode(params) if params else "")
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    login = resolver_login(os.environ, leer_config_jira())
    cred = base64.b64encode(f"{login}:{os.environ['JIRA_API_TOKEN']}".encode()).decode()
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


def proyecto_de(clave: str) -> Proyecto:
    """BOLO-3 → el Proyecto BOLO."""
    nombre = clave.rsplit("-", 1)[0]
    if nombre not in PROYECTOS:
        raise ValueError(f"{clave} no es de ningún proyecto configurado ({', '.join(PROYECTOS)})")
    return PROYECTOS[nombre]


def subir_version(version: str, tipo: str) -> str:
    mayor, menor, parche = (int(x) for x in version.split("."))
    if tipo.lower() in TIPOS_PARCHE:
        return f"{mayor}.{menor}.{parche + 1}"
    return f"{mayor}.{menor + 1}.0"


# --- Puerta de CI ---------------------------------------------------------------------------
class ErrorFusion(RuntimeError):
    """El PR no llegó a fusionarse (CI que no arranca, timeout, PR cerrado...)."""


class ErrorCI(ErrorFusion):
    """Un check requerido falló."""


def _inicio_check(c: dict) -> tuple[bool, str]:
    """Clave para ordenar re-runs. Un check en cola (sin fecha o con la fecha cero de gh,
    0001-01-01...) todavía no ha empezado, así que cuenta como el más nuevo."""
    inicio = c.get("startedAt") or ""
    en_cola = not inicio or inicio.startswith("0001-01-01")
    return en_cola, inicio


def clasificar_checks(checks: list[dict], requeridos=CHECKS_REQUERIDOS,
                      workflow: str = WORKFLOW_CI) -> tuple[str, list[dict]]:
    """Devuelve ("ok" | "fallo" | "pendiente", checks problemáticos). Solo cuentan los requeridos,
    y solo si vienen del workflow de CI (un check homónimo de otro workflow no cuenta).

    Si un requerido aparece varias veces (re-run), manda el más reciente.
    """
    fallos, pendientes = [], []
    for nombre in requeridos:
        propios = [c for c in checks if c.get("name") == nombre and c.get("workflow") == workflow]
        if not propios:
            pendientes.append({"name": nombre, "bucket": "ausente", "link": ""})
            continue
        ultimo = max(propios, key=_inicio_check)
        bucket = ultimo.get("bucket")
        if bucket in ("fail", "cancel"):
            fallos.append(ultimo)
        elif bucket not in ("pass", "skipping"):
            pendientes.append(ultimo)
    if fallos:
        return "fallo", fallos
    if pendientes:
        return "pendiente", pendientes
    return "ok", []


def estado_pr(datos: dict) -> str:
    """Estado del JSON de `gh pr view --json state,mergedAt,mergeCommit`."""
    if datos.get("state") == "MERGED" or datos.get("mergedAt"):
        return "fusionado"
    if datos.get("state") == "CLOSED":
        return "cerrado"
    return "abierto"


def es_error_sin_automerge(stderr: str) -> bool:
    """¿Falló `gh pr merge --auto` porque el repo no tiene ruleset o auto-merge activado?"""
    texto = stderr.lower()
    return any(m in texto for m in (
        "protected branch rules not configured",
        "auto merge is not allowed",
        "auto-merge is not allowed",
    ))


def repo_de_url_pr(url_pr: str) -> str:
    """https://github.com/dueno/repo/pull/7 → "dueno/repo"."""
    m = re.match(r"^https://github\.com/([^/]+/[^/]+)/pull/\d+", url_pr)
    if not m:
        raise ValueError(f"URL de PR inesperada: {url_pr}")
    return m.group(1)


def checks_requeridos_en_reglas(reglas: list[dict]) -> set[str]:
    """Contextos de checks requeridos en la salida de GET /repos/{repo}/rules/branches/{rama}."""
    return {
        c.get("context")
        for r in reglas if r.get("type") == "required_status_checks"
        for c in (r.get("parameters") or {}).get("required_status_checks", [])
    }


def _leer_json(codigo: int, salida: str, error: str, que: str):
    """Interpreta la salida de gh. Devuelve None si no hay datos fiables (se reintenta)."""
    if salida:
        try:
            return json.loads(salida)
        except json.JSONDecodeError:
            pass
    if que == "checks" and "no checks reported" in error.lower():
        return []
    log(f"No pude leer {que} con gh (código {codigo}): {error[-300:]}")
    return None


CAMPOS_PR = "state,mergedAt,mergeCommit,autoMergeRequest"


def esperar_fusion(url_pr: str, cwd: Path, *, ejecutar: Optional[Callable] = None,
                   dormir: Optional[Callable] = None, reloj: Optional[Callable] = None,
                   al_pasar_checks: Optional[Callable[[Optional[dict]], bool]] = None) -> str:
    """Sondea el PR y sus checks hasta que esté fusionado. Devuelve el SHA del merge.

    - Un check requerido en rojo lanza ErrorCI sin esperar al timeout.
    - Si el check requerido no aparece en ESPERA_APARICION_CHECKS: «el CI no arrancó».
    - Si pasa TIEMPO_MAX_FUSION, o el PR se cierra sin fusionar: ErrorFusion.
    - `al_pasar_checks(datos_pr)` se llama en cada sondeo con los checks en verde hasta que
      devuelve True (ha fusionado). Lo usa el despachador para fusionar él mismo cuando no hay
      auto-merge.
    Los errores puntuales de gh se registran y se reintenta en el siguiente sondeo.
    """
    ejecutar = ejecutar or sh_resultado
    dormir = dormir or time.sleep
    reloj = reloj or time.monotonic
    inicio = reloj()
    fusionado_por_mi = False
    while True:
        datos = _leer_json(*ejecutar("gh", "pr", "view", url_pr, "--json", CAMPOS_PR, cwd=cwd), "el estado")
        if isinstance(datos, dict):
            estado = estado_pr(datos)
            if estado == "fusionado":
                return (datos.get("mergeCommit") or {}).get("oid", "")
            if estado == "cerrado":
                raise ErrorFusion(f"El PR {url_pr} se ha cerrado sin fusionar.")

        checks = _leer_json(*ejecutar("gh", "pr", "checks", url_pr, "--json",
                                      "name,bucket,state,link,workflow,startedAt", cwd=cwd), "checks")
        transcurrido = reloj() - inicio
        if isinstance(checks, list):
            resultado, problemas = clasificar_checks(checks)
            if resultado == "fallo":
                enlaces = ", ".join(f"{c.get('name')}: {c.get('link') or '(sin enlace)'}" for c in problemas)
                raise ErrorCI(f"Falló el CI del PR {url_pr} → {enlaces}")
            if resultado == "ok" and al_pasar_checks and not fusionado_por_mi:
                fusionado_por_mi = bool(al_pasar_checks(datos if isinstance(datos, dict) else None))
            ausentes = [c["name"] for c in problemas if c.get("bucket") == "ausente"]
            if ausentes and transcurrido > ESPERA_APARICION_CHECKS:
                raise ErrorFusion(f"El CI no arrancó: no aparece el check {', '.join(ausentes)} "
                                  f"en {url_pr} tras {ESPERA_APARICION_CHECKS // 60} min.")
        if transcurrido > TIEMPO_MAX_FUSION:
            raise ErrorFusion(f"Tiempo agotado ({TIEMPO_MAX_FUSION // 60} min) esperando a que "
                              f"se fusione {url_pr}.")
        dormir(INTERVALO_SONDEO)


def fusionar_con_puerta(url_pr: str, cwd: Path, sha_head: str, rama: str) -> str:
    """Activa el auto-merge (GitHub fusiona cuando «tests» pasa) y espera. Devuelve el SHA del merge.

    - Solo usa --auto si la ruleset de main exige los checks: con gh >= 2.x, `--auto` sobre un PR
      sin requisitos pendientes lo fusiona al momento, sin esperar al CI.
    - Sin ruleset o sin auto-merge, espera a los checks y fusiona él mismo (--match-head-commit).
    - Con auto-merge, si los checks pasan pero el PR no tiene auto-merge activo, fusiona él mismo.
    Ante cualquier fallo limpia (ver _limpiar_pr) y re-lanza, salvo que el PR ya esté fusionado.
    """
    def ejecutar(*args, **kw):
        return sh_resultado(*args, **kw)  # se resuelve en cada llamada (los tests lo parchean)

    def fusionar_yo(_datos=None) -> bool:
        c, _, e = ejecutar("gh", "pr", "merge", url_pr, "--squash", "--match-head-commit", sha_head, cwd=cwd)
        if c != 0:
            raise RuntimeError(f"Falló el merge de {url_pr} tras pasar los checks: {e[-500:]}")
        return True

    def fusionar_si_no_hay_auto(datos: Optional[dict]) -> bool:
        if not datos or datos.get("autoMergeRequest") or estado_pr(datos) != "abierto":
            return False  # GitHub se encarga (o no sabemos): se vuelve a mirar en el siguiente sondeo
        log(f"Checks en verde pero {url_pr} no tiene auto-merge activo: fusiono yo.")
        return fusionar_yo()

    try:
        codigo, salida, error = ejecutar("gh", "api", f"repos/{repo_de_url_pr(url_pr)}/rules/branches/main",
                                         cwd=cwd)
        reglas = _leer_json(codigo, salida, error, "las reglas de main")
        puerta = isinstance(reglas, list) and set(CHECKS_REQUERIDOS) <= checks_requeridos_en_reglas(reglas)

        if puerta:
            codigo, salida, error = ejecutar("gh", "pr", "merge", url_pr, "--auto", "--squash",
                                             "--match-head-commit", sha_head, cwd=cwd)
            if codigo == 0:
                al_pasar = fusionar_si_no_hay_auto
            elif es_error_sin_automerge(error + salida):
                log(f"Auto-merge no disponible ({error[-200:]}). Espero a los checks y fusiono yo.")
                al_pasar = fusionar_yo
            else:
                raise RuntimeError(f"No se pudo activar el auto-merge de {url_pr}: {error[-500:]}")
        else:
            log("main no exige el check «tests» (sin ruleset). Espero a los checks y fusiono yo.")
            al_pasar = fusionar_yo
        return esperar_fusion(url_pr, cwd, ejecutar=ejecutar, al_pasar_checks=al_pasar)
    except Exception as e:
        datos = _leer_json(*ejecutar("gh", "pr", "view", url_pr, "--json", CAMPOS_PR, cwd=cwd), "el estado")
        if isinstance(datos, dict) and estado_pr(datos) == "fusionado":
            log(f"{e} — pero el PR {url_pr} ya está fusionado: sigo.")
            return (datos.get("mergeCommit") or {}).get("oid", "")
        _limpiar_pr(url_pr, cwd, rama, str(e), ejecutar)
        raise


def _limpiar_pr(url_pr: str, cwd: Path, rama: str, motivo: str, ejecutar: Callable) -> None:
    """Desactiva el auto-merge, cierra el PR y borra la rama remota para que un reintento pueda
    volver a hacer push. No usa `gh pr close --delete-branch`: en un worktree intenta hacer
    checkout de main (ocupado por la copia principal) y falla antes de borrar la rama remota."""
    log(f"Cierro el PR {url_pr}: {motivo}")
    pasos = [
        ("gh", "pr", "merge", url_pr, "--disable-auto"),
        ("gh", "pr", "close", url_pr, "--comment",
         f"Cerrado por el despachador: no se pudo fusionar.\n\n{motivo[:1000]}"),
        ("git", "push", "origin", "--delete", rama),
    ]
    for comando in pasos:
        codigo, _, error = ejecutar(*comando, cwd=cwd)
        if codigo != 0:
            log(f"Limpieza: `{' '.join(comando[:4])}` terminó con código {codigo}: {error[-300:]}")


# --- Publicación en GitHub Actions ---------------------------------------------------------
class ErrorPublicacion(RuntimeError):
    """Falló (o no se pudo confirmar) la publicación tras fusionar el PR, en Actions o desde el
    Mac. El código YA está en main: no se cierra el PR ni se devuelve el ticket a «Tareas por hacer»."""

    def __init__(self, mensaje: str, url_run: str = ""):
        super().__init__(mensaje)
        self.url_run = url_run


def publica_en_actions(ruta: Path) -> bool:
    """¿Publica este repo con publicar.yml? (si no, job deploy de ci.yml o script del Mac)"""
    return (ruta / ".github" / "workflows" / WORKFLOW_PUBLICAR).is_file()


def tiene_job_deploy(ruta: Path) -> bool:
    """¿Tiene .github/workflows/ci.yml un job «deploy»? Sin dependencias: se busca la línea
    `  deploy:` (sangrada 2 espacios) dentro de la sección `jobs:` de primer nivel."""
    try:
        texto = (ruta / ".github" / "workflows" / ARCHIVO_CI).read_text()
    except OSError:
        return False
    en_jobs = False
    for linea in texto.splitlines():
        if re.match(r"^jobs:\s*(#.*)?$", linea):
            en_jobs = True
        elif en_jobs and re.match(rf"^  {JOB_DEPLOY}:\s*(#.*)?$", linea):
            return True
        elif en_jobs and re.match(r"^[^\s#]", linea):
            en_jobs = False  # otra clave de primer nivel: se acabó `jobs:`
    return False


def script_publicacion(ruta: Path) -> Path:
    """scripts/publish.sh si existe; si no, scripts/publicar.sh (aunque tampoco exista)."""
    nuevo = ruta / "scripts" / "publish.sh"
    return nuevo if nuevo.is_file() else ruta / "scripts" / "publicar.sh"


def elegir_run(runs: list[dict], sha: str) -> Optional[dict]:
    """El run más reciente lanzado por el push de `sha` (se ignoran los workflow_dispatch)."""
    propios = [r for r in runs if r.get("headSha") == sha and r.get("event") == "push"]
    return max(propios, key=lambda r: r.get("createdAt") or "", default=None)


def estado_run(run: dict) -> str:
    """"pendiente" | "ok" | "fallo". Cualquier conclusión distinta de success es fallo."""
    if run.get("status") != "completed":
        return "pendiente"
    return "ok" if run.get("conclusion") == "success" else "fallo"


def id_de_run(texto: str) -> Optional[str]:
    """Id del primer enlace a un run de Actions (…/actions/runs/123) que aparezca en el texto."""
    m = re.search(r"/actions/runs/(\d+)", texto)
    return m.group(1) if m else None


def _estado_job(run: dict, job: str, cwd: Path, ejecutar: Callable) -> tuple[str, str]:
    """("ok" | "fallo" | "error", detalle) del job `job` de un run terminado. `gh run list --json`
    no admite `jobs`; se pide con `gh run view <id> --json jobs`."""
    codigo, salida, error = ejecutar("gh", "run", "view", str(run.get("databaseId")), "--json", "jobs", cwd=cwd)
    datos = _leer_json(codigo, salida, error, f"los jobs del run {run.get('databaseId')}")
    if not isinstance(datos, dict):
        return "error", error or salida or f"código {codigo}"
    propios = [j for j in datos.get("jobs", []) if j.get("name") == job]
    if not propios:
        return "fallo", "no tiene ese job"
    conclusion = propios[-1].get("conclusion") or "sin conclusión"
    return ("ok", "") if conclusion == "success" else ("fallo", conclusion)


def esperar_publicacion(sha: str, version: str, cwd: Path, *, ejecutar: Optional[Callable] = None,
                        dormir: Optional[Callable] = None, reloj: Optional[Callable] = None,
                        workflow: str = WORKFLOW_PUBLICAR, job: Optional[str] = None) -> str:
    """Espera al run de `workflow` (publicar.yml por defecto) del push `sha`.
    Sin `job`, comprueba además que existe la release v{version} (la crea el workflow).
    Con `job`, exige que ese job (p. ej. deploy de ci.yml) termine en success; la release ya
    la creó el despachador. Devuelve la URL del run. Lanza ErrorPublicacion si no aparece,
    falla, no termina a tiempo o termina sin release. Los errores puntuales de gh se
    registran y se reintenta."""
    if ejecutar is None:
        def ejecutar(*args, **kw):
            return sh_resultado(*args, **kw)  # se resuelve en cada llamada (los tests lo parchean)
    dormir = dormir or time.sleep
    reloj = reloj or time.monotonic
    inicio = reloj()
    error_gh = ""  # último error de `gh run list` (vacío si la última consulta fue legible)
    while True:
        respuesta = ejecutar("gh", "run", "list", "--workflow", workflow, "--commit", sha,
                             "--json", CAMPOS_RUN, cwd=cwd)
        runs = _leer_json(*respuesta, f"los runs de {workflow}")
        error_gh = "" if runs is not None else (respuesta[2] or respuesta[1] or f"código {respuesta[0]}")
        transcurrido = reloj() - inicio
        run = elegir_run(runs, sha) if isinstance(runs, list) else None
        url_run = (run or {}).get("url", "")
        if run is not None:
            estado = estado_run(run)
            if estado == "fallo":
                raise ErrorPublicacion(f"Falló la publicación de v{version} en Actions "
                                       f"({run.get('conclusion') or 'sin conclusión'}): {url_run}", url_run)
            if estado == "ok" and job:
                veredicto, detalle = _estado_job(run, job, cwd, ejecutar)
                if veredicto == "ok":
                    return url_run
                if veredicto == "fallo":
                    raise ErrorPublicacion(f"El run {url_run} de {workflow} terminó, pero el job {job} "
                                           f"no salió bien ({detalle}): v{version} no se desplegó.", url_run)
                log(f"No pude leer los jobs del run (reintento): {detalle[-300:]}")
            elif estado == "ok":
                codigo, _, error = ejecutar("gh", "release", "view", f"v{version}", "--json", "tagName", cwd=cwd)
                if codigo == 0:
                    return url_run
                if "not found" in error.lower():
                    raise ErrorPublicacion(f"El run {url_run} terminó bien pero no existe la release "
                                           f"v{version} (¿se saltó el job publicar?).", url_run)
                log(f"No pude comprobar la release v{version} (código {codigo}): {error[-300:]}")
        elif transcurrido > ESPERA_APARICION_PUBLICACION:
            if error_gh:  # no sabemos si el run existe: lo que falla es gh, no el workflow
                raise ErrorPublicacion(f"No pude consultar los runs de {workflow} para {sha[:12]} "
                                       f"en {ESPERA_APARICION_PUBLICACION // 60} min: falló `gh run list` "
                                       f"({error_gh[-300:]}).")
            raise ErrorPublicacion(f"El run de {workflow} para {sha[:12]} no apareció "
                                   f"en {ESPERA_APARICION_PUBLICACION // 60} min.")
        if transcurrido > TIEMPO_MAX_PUBLICACION:
            raise ErrorPublicacion(f"Tiempo agotado ({TIEMPO_MAX_PUBLICACION // 60} min) esperando a "
                                   f"la publicación de v{version}: {url_run or '(sin run)'}", url_run)
        dormir(INTERVALO_SONDEO)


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
    p = proyecto_de(t["clave"])
    rama = f"{t['clave']}-{slug(t['resumen'])}"
    ruta = p.worktrees / t["clave"]
    p.worktrees.mkdir(parents=True, exist_ok=True)
    sh("git", "fetch", "origin", "main", cwd=p.repo)
    if ruta.exists():
        sh("git", "worktree", "remove", "--force", str(ruta), cwd=p.repo, check=False)
        shutil.rmtree(ruta, ignore_errors=True)
    sh("git", "branch", "-D", rama, cwd=p.repo, check=False)
    sh("git", "worktree", "add", "-b", rama, str(ruta), "origin/main", cwd=p.repo)
    return ruta, rama


def lanzar_agente(t: dict, ruta: Path, resultado: Path, log_agente: Path) -> dict:
    plantilla = (ruta / "scripts" / "prompt-agente.md").read_text()  # el del repo del proyecto
    prompt = plantilla.format(resultado=resultado, **t)
    resultado.unlink(missing_ok=True)
    log(f"Lanzando agente en {ruta} (log: {log_agente})")
    with open(log_agente, "w") as salida:
        r = subprocess.run(
            ["claude", "-p", prompt, "--permission-mode", modo_permisos(os.environ), "--permission-prompts", "none",
             "--add-dir", str(LOGS), "--output-format", "json"],
            cwd=ruta, stdout=salida, stderr=subprocess.STDOUT, text=True, timeout=TIEMPO_MAX_AGENTE,
            env=entorno_agente(os.environ))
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
    # Puerta: nunca se fusiona sin que el check requerido «tests» haya pasado
    sha_merge = fusionar_con_puerta(url_pr, ruta, sh("git", "rev-parse", "HEAD", cwd=ruta), rama)
    log(f"PR fusionado: {url_pr} ({sha_merge[:12] or 'sin SHA'})")
    # A partir de aquí el código ya está en main: cualquier fallo es ErrorPublicacion
    # (no se cierra el PR ni se devuelve el ticket a «Tareas por hacer»)
    try:
        _publicar_lo_fusionado(t, ruta, rama, nueva, url_pr, sha_merge)
    except ErrorPublicacion:
        raise
    except Exception as e:
        raise ErrorPublicacion(f"v{nueva} ya está en main, pero falló su publicación: {e}") from e
    return nueva, url_pr


def _publicar_lo_fusionado(t: dict, ruta: Path, rama: str, nueva: str, url_pr: str, sha_merge: str) -> None:
    sh("git", "push", "origin", "--delete", rama, cwd=ruta, check=False)

    # Se publica el main fusionado; el camino lo decide lo que haya en ese main
    sh("git", "fetch", "origin", "main", cwd=ruta)
    sh("git", "checkout", "--detach", "origin/main", cwd=ruta)
    if not sha_merge:
        sha_merge = sh("git", "rev-parse", "origin/main", cwd=ruta)
        log(f"gh no dio el SHA del merge: uso origin/main ({sha_merge[:12]})")
    if publica_en_actions(ruta):
        log(f"Publicación en GitHub Actions ({WORKFLOW_PUBLICAR}): espero al run de {sha_merge[:12]}")
        url_run = esperar_publicacion(sha_merge, nueva, ruta)
        log(f"Publicado v{nueva} por Actions: {url_run}")
    elif tiene_job_deploy(ruta):
        log(f"Job {JOB_DEPLOY} en {ARCHIVO_CI}: creo el tag y la release y espero al run de {sha_merge[:12]}")
        crear_tag_y_release(t, ruta, nueva, url_pr)
        url_run = esperar_publicacion(sha_merge, nueva, ruta, workflow=ARCHIVO_CI, job=JOB_DEPLOY)
        log(f"Publicado v{nueva} por el job {JOB_DEPLOY} de {ARCHIVO_CI}: {url_run}")
    else:
        log("Sin publicar.yml ni job deploy: etiqueto y despliego desde el Mac (scripts/publish.sh o publicar.sh)")
        publicar_desde_el_mac(t, ruta, nueva, url_pr)


def crear_tag_y_release(t: dict, ruta: Path, nueva: str, url_pr: str) -> None:
    """Tag v{nueva} sobre el main fusionado y su GitHub Release."""
    sh("git", "tag", f"v{nueva}", cwd=ruta)
    sh("git", "push", "origin", f"v{nueva}", cwd=ruta)
    sh("gh", "release", "create", f"v{nueva}", "--title", f"v{nueva}",
       "--notes", f"{t['clave']}: {t['resumen']}\n\n{url_pr}", cwd=ruta)


def publicar_desde_el_mac(t: dict, ruta: Path, nueva: str, url_pr: str) -> None:
    """Camino antiguo (sin publicar.yml ni job deploy): tag, release y publish.sh (o publicar.sh)."""
    crear_tag_y_release(t, ruta, nueva, url_pr)
    sh(str(script_publicacion(ruta)), cwd=ruta, timeout=900)


def cerrar_en_jira(t: dict, version: str, url_pr: str) -> None:
    nombre = f"v{version}"
    p = proyecto_de(t["clave"])
    proyecto = api("GET", f"/rest/api/3/project/{p.clave}")
    if nombre not in {v["name"] for v in proyecto.get("versions", [])}:
        api("POST", "/rest/api/3/version", {
            "name": nombre, "projectId": int(proyecto["id"]), "released": True,
            "releaseDate": dt.date.today().isoformat(),
            "description": f"{t['clave']}: {t['resumen']}"})
    jira("issue", "edit", t["clave"], "--fix-version", nombre, "--no-input")
    jira("issue", "move", t["clave"], T_LISTO)
    comentar(t["clave"], f"✅ Publicado en {nombre}.\nPR: {url_pr}\nWeb: {p.web}")


def debe_devolver(e: Exception) -> bool:
    """¿Se devuelve el ticket a «Tareas por hacer»? No si el código ya está en main."""
    return not isinstance(e, ErrorPublicacion)


def bloquear(t: dict, motivo: str, log_agente: Path, devolver: bool = True) -> None:
    """Etiqueta el ticket como bloqueado y comenta el motivo. Con devolver=False (el código ya
    está en main pero falló la publicación) el ticket se queda en «En curso»."""
    log(f"BLOQUEADO {t['clave']}: {motivo}")
    try:
        if devolver:
            jira("issue", "move", t["clave"], T_POR_HACER)
        jira("issue", "edit", t["clave"], "--label", ETIQUETA_BLOQUEO, "--no-input")
        if devolver:
            texto = (f"⛔ El equipo de agentes no pudo completar este ticket.\n\n{motivo[:1500]}\n\n"
                     f"{descripcion_log(log_agente, os.environ)}\nPara reintentarlo, quita la etiqueta «{ETIQUETA_BLOQUEO}».")
        else:
            id_run = id_de_run(motivo)
            rerun = f"`gh run rerun {id_run}`" if id_run else "`gh run rerun <id del run>`"
            texto = (f"⚠️ El código ya está en main, pero falló su publicación.\n\n{motivo[:1500]}\n\n"
                     f"Para relanzarla: {rerun}, o Actions → Publicar → Run workflow con «forzar» "
                     f"(`gh workflow run {WORKFLOW_PUBLICAR} -f forzar=true`); con el job {JOB_DEPLOY} de "
                     f"{ARCHIVO_CI}, relanzar el run (`gh run rerun`); en los repos sin ninguno, "
                     "tag, release y `scripts/publish.sh` (o `publicar.sh`) a mano.\n"
                     "Después hay que cerrar el ticket a mano: fixVersion con la versión publicada y "
                     f"mover a «Listo».\n\n{descripcion_log(log_agente, os.environ)}")
        comentar(t["clave"], texto)
    except Exception as e:  # no ocultar el error original si Jira también falla
        log(f"Además falló al actualizar Jira: {e}")


def limpiar(t: dict, ruta: Path, rama: str) -> None:
    repo = proyecto_de(t["clave"]).repo
    sh("git", "worktree", "remove", "--force", str(ruta), cwd=repo, check=False)
    sh("git", "branch", "-D", rama, cwd=repo, check=False)


# --- Principal -----------------------------------------------------------------------------
def main() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    cerrojo = open(LOGS / "despachador.lock", "w")
    try:
        fcntl.flock(cerrojo, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("Ya hay un despachador trabajando; salgo.")
        return 0

    cargar_token()
    t = siguiente_ticket()
    if "--simular" in sys.argv:
        escribir_salida(t, os.environ)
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
        bloquear(t, str(e), log_agente, devolver=debe_devolver(e))
        return 1
    finally:
        if ruta is not None:
            limpiar(t, ruta, rama)
    return 0


if __name__ == "__main__":
    sys.exit(main())
