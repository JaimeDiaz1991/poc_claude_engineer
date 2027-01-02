#!/usr/bin/env python3
"""Oficina de agentes: servidor local que dibuja el trabajo REAL del despachador.

    python3 scripts/oficina.py            # http://127.0.0.1:8765
    python3 scripts/oficina.py --puerto 9000

Lee (solo lectura): tickets de Jira (jira-cli, todos los proyectos), `logs/despachador.log`
y `logs/pausa-hasta`. Sirve `oficina/` (lista cerrada), `/estado.json` y `/ritmo-entregas.json`
(ARQ-324, con caché en `logs/entregas-cache.json`). En logs solo escribe ficheros
señal para el despachador (`nitro`, `motor`, `cuota.json`, `hoy-desde`, `sin-tope-diario`).
`POST /reiniciar` (solo desde esta máquina) relanza el propio proceso para cargar el código nuevo.
`POST /nitro` con `{"activo": true|false}` (solo desde esta máquina) activa o desactiva el Modo Nitro
(ARQ-113): con `logs/nitro` el despachador ignora el presupuesto de ritmo.
`POST /motor` con un motor disponible (solo desde esta máquina) elige el motor de la
siguiente pasada (ARQ-182): escribe o borra `logs/motor`.
`POST /enfoque` con `{"enfoque": ["innovacion"]}` (solo desde esta máquina) limita Claude a tickets con esas
etiquetas: escribe `logs/enfoque` («todos» si va vacío). `POST /proyectos` con `{"proyectos": ["ARQ"]}` (solo desde esta máquina) limita los proyectos que atiende el
despachador (ARQ-221): escribe `logs/proyectos`; lista vacía o «todos» lo borra.
`POST /proyectos/alta` con `{"clave": "ABC", "repo": "/ruta"}` (solo desde esta máquina, y con confirmación en el Mac)
añade un proyecto a `logs/proyectos-locales.json` sin marcarlo y relanza el servidor (ARQ-352).
`GET /proyectos/CLAVE/pendiente.json` dice qué le falta a uno de esos proyectos.
"""
from __future__ import annotations

import argparse
import base64
from functools import partial
import datetime as dt
import fcntl
import html
import hashlib
import json
import math
import os
import plistlib
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.parsers.expat import ExpatError
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import acciones_oficina  # noqa: E402
import alta_proyecto  # noqa: E402
import atender_pr  # noqa: E402
import config_proyecto  # noqa: E402
import despachador as motor_cola  # noqa: E402
from gasto import DEPARTAMENTOS  # noqa: E402
import hitos  # noqa: E402
import metricas_factoria  # noqa: E402
import oficina_copia  # noqa: E402
import ritmo_entregas  # noqa: E402
from riesgo import ETIQUETA_HUMANO  # noqa: E402
import runtime_descartado  # noqa: E402
import informe_consumo  # noqa: E402
import eventos as registro_eventos  # noqa: E402
import sacos  # noqa: E402
import traza as traza_ticket  # noqa: E402
import traspasos  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
LOG = RAIZ / "logs" / "despachador.log"
ACCIONES = RAIZ / "logs" / "acciones-humanas.jsonl"  # ARQ-339: una línea por intento
PAUSA = RAIZ / "logs" / "pausa-hasta"
NITRO = RAIZ / "logs" / "nitro"  # misma señal que scripts/despachador.py
MOTOR = RAIZ / "logs" / "motor"  # ARQ-182: misma señal que scripts/despachador.py
ENFOQUE_FICHERO = RAIZ / "logs" / "enfoque"  # misma señal que scripts/despachador.py
PROYECTOS_FICHERO = RAIZ / "logs" / "proyectos"  # ARQ-221: misma señal que scripts/despachador.py
VETO_CLAUDE = RAIZ / "logs" / "veto-claude"  # ARQ-291: solo lo quita una persona desde aquí
MOTORES = motor_cola.MOTORES  # catálogo y lista blanca del contrato compartido
OLLAMA_URL = "http://127.0.0.1:11434/api/version"  # igual que scripts/despachador.py
CUOTA = RAIZ / "logs" / "cuota.json"  # ARQ-140: % de /usage anotado a mano
HOY_DESDE = RAIZ / "logs" / "hoy-desde"          # ARQ-143: mismas señales que scripts/despachador.py
SIN_TOPE_DIA = RAIZ / "logs" / "sin-tope-diario"
CERROJO = RAIZ / "logs" / "despachador.lock"  # ARQ-172: lo toma el despachador durante la pasada
PAUSA_MANUAL = RAIZ / "logs" / "pausa-manual"
CONFIG_DESPACHADOR = RAIZ / "config" / "despachador.json"
SERVICIO = "dev.agentes-lab.despachador"
LATIDO = RAIZ / "logs" / "latido.json"  # ARQ-163
LIMITE_USO = RAIZ / "logs" / "limite.json"  # ARQ-144: lo escribe el despachador al alcanzar un límite
MAX_CUERPO = 1024
MAX_CUERPO_ACCION = 8192  # ARQ-341: cabe la indicación (1000 caracteres, también escapados)
PAGINA = RAIZ / "oficina" / "index.html"
COPIA = oficina_copia.instalada(RAIZ)  # ARQ-373: lo que se cargó al arrancar
# Lista cerrada de ficheros de la página: lo que no esté aquí no se sirve.
ESTATICOS = {f"/{n}": tipo for tipo, nombres in (
    ("text/css; charset=utf-8", ("tokens.css", "base.css", "paneles.css", "saco.css", "portada.css", "entregas.css", "innovacion.css", "presentacion.css")),
    ("text/javascript; charset=utf-8", ("datos.js", "ritmo.js", "despachador.js", "atencion.js", "historico.js",
                                        "saco.js", "linea.js", "portada.js", "entregas.js", "eventos.js", "tablero.js", "detalle.js", "pintado.js", "dom.js", "decisiones.js", "acciones.js", "alta.js", "arranque.js", "presentacion.js", "innovacion.js", "locales-pr.js")),
    ("application/manifest+json", ("manifest.webmanifest",)),
    ("image/png", ("icon-192.png", "icon-512.png")),
) for n in nombres}
PROYECTOS = motor_cola.CONFIG_PROYECTO.claves  # con los añadidos en esta máquina (ARQ-352)
INTERVALO = 600  # segundos: StartInterval de despachador.plist
MAX_FINALIZADAS = 4

RE_LINEA = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] (.*)$")
RE_CLAVE = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")
ESTADOS = {"Tareas por hacer": "por_hacer", "En curso": "en_curso", "In Review": "revision",
           "En revisión": "revision", "Finalizada": "hecho"}


def parsear_log(texto: str) -> list[dict]:
    """Líneas `[fecha] mensaje` → eventos; las que no cumplen el formato (trazas) se ignoran."""
    eventos = []
    for linea in texto.splitlines():
        m = RE_LINEA.match(linea)
        if m:
            eventos.append({"ts": dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"), "msg": m.group(2)})
    return eventos


# ARQ-73: líneas del log que cambian la fase del ticket activo.
MARCAS_DEPLOY = ("PR fusionado", "PR de opencode fusionado", "Publicación en GitHub Actions",
                 "Sin publicar.yml", "Job deploy", "Publicado v")


def fase_de_linea(msg: str, clave: str) -> Optional[str]:
    """Fase que abre esta línea del log para el ticket `clave`; None si no la cambia."""
    if msg.startswith("Lanzando refinado"):
        return "planificacion"
    if msg.startswith(("Lanzando agente", "Lanzando corrección")):
        return "desarrollo"
    if msg.startswith(f"PR abierto {clave} "):
        return "ci"
    if msg.startswith(MARCAS_DEPLOY):
        return "deploy"
    return None


def paso_de_linea(msg: str, clave: str) -> Optional[str]:
    """ARQ-276: paso del viaje que abre esta línea; más fino que la fase (separa corrección y validación)."""
    if msg.startswith("Lanzando corrección"):
        return "correccion"
    if msg.startswith(f"Validando {clave} "):
        return "validacion"
    return {"planificacion": "refinado", "desarrollo": "agente", "ci": "pr", "deploy": "publicacion"}.get(
        fase_de_linea(msg, clave))


RE_MOTOR = re.compile(r"Motor: ([a-z]+) \((?:logs/motor|auto)\)")  # la escribe cada pasada tras tomar el cerrojo
RE_MODELO_CODEX = re.compile(r"Codex: modelo ([\w.-]+), esfuerzo ")  # ARQ-309: la escribe cada turno de Codex


def _fin_de_viaje(msg: str, clave: str) -> bool:
    """¿El ticket ya no está en marcha? También si la pasada se cortó o ha empezado otra (solo hay una a la vez)."""
    return (msg.startswith((f"HECHO {clave}", f"BLOQUEADO {clave}")) or bool(RE_MOTOR.match(msg))
            or msg.startswith("LÍMITE DE USO") and f" con {clave}:" in msg)


def estado_despachador(eventos: list[dict]) -> dict:
    """Qué hace el despachador según las últimas líneas del log.

    modo: trabajando (agente lanzado sin HECHO/BLOQUEADO posterior), durmiendo (espera por un
    motivo), ocioso (nada pendiente), ocupado (otra instancia) o desconocido.
    """
    activo = motor = None
    for e in eventos:
        msg = e["msg"]
        if m := RE_MOTOR.match(msg):
            motor = m.group(1)
        if msg.startswith("Lanzando "):
            m = re.search(r"worktrees/(?:\S*/)?([A-Z][A-Z0-9]+-\d+)(?=\s|$)", msg)
            previo, activo = activo, None
            if m:  # ARQ-281: el inicio y las correcciones son del viaje, no del último lanzamiento
                mismo = previo if previo and previo["clave"] == m.group(1) else None
                activo = {"clave": m.group(1), "desde": e["ts"], "fase": fase_de_linea(msg, m.group(1)),
                          "inicio": mismo["inicio"] if mismo else e["ts"],
                          "correcciones": (mismo["correcciones"] if mismo else 0)
                          + msg.startswith("Lanzando corrección"), "gastando": True,
                          "motor": motor, "paso": paso_de_linea(msg, m.group(1)), "paso_desde": e["ts"]}
        elif activo and _fin_de_viaje(msg, activo["clave"]):
            activo = None
        elif activo:
            if m := RE_MODELO_CODEX.match(msg):
                activo["modelo"] = m.group(1)
            if msg.startswith(f"Validando {activo['clave']} "):  # otro agente, aunque la fase siga en ci
                activo["gastando"] = True
            elif fase_de_linea(msg, activo["clave"]) in ("ci", "deploy"):
                activo["gastando"] = False
            activo["fase"] = fase_de_linea(msg, activo["clave"]) or activo["fase"]
            paso = paso_de_linea(msg, activo["clave"])
            if paso and paso != activo["paso"]:
                activo.update(paso=paso, paso_desde=e["ts"])
    ultimo = eventos[-1] if eventos else None
    res = {"modo": "desconocido", "motivo": "", "ticket": None, "fase": None, "ultimo_ts": None}
    if not ultimo:
        return res
    res["ultimo_ts"] = ultimo["ts"]
    if activo and (ultimo["ts"] - activo["desde"]).total_seconds() < 3600 + INTERVALO:
        res.update(modo="trabajando", ticket=activo["clave"], fase=activo["fase"], motivo="Agente trabajando en el ticket",
                   inicio=activo["inicio"], correcciones=activo["correcciones"], gastando=activo["gastando"],
                   motor=activo["motor"], paso=activo["paso"], paso_desde=activo["paso_desde"],
                   modelo=activo.get("modelo"))
        return res
    # Último mensaje de «pasada» (ignora las líneas «Salto …», que son ruido de cada pasada).
    for e in reversed(eventos):
        msg = e["msg"]
        if msg.startswith("Salto "):
            continue
        m = re.match(r"Hay (\d+) tickets, pero espero: (.*)", msg)
        pausa = re.match(r"(?:En pausa por límite de uso|LÍMITE DE USO .*?: pausa|Despachador en (pausa manual)) hasta "
                         r"(\d{4}-\d\d-\d\d \d\d:\d\d)", msg)
        if m:
            res.update(modo="durmiendo", motivo=m.group(2), pendientes=int(m.group(1)))
        elif pausa:
            res.update(modo="durmiendo", motivo=f"{pausa.group(1) or 'límite de uso'} hasta {pausa.group(2)}")
        elif msg.startswith("No hay tickets pendientes"):
            res.update(modo="ocioso", motivo="No hay tickets pendientes")
        elif msg.startswith("Nada que despachar"):
            res.update(modo="ocioso", motivo=msg)
        elif msg.startswith("Ya hay un despachador"):
            res.update(modo="ocupado", motivo="Otra instancia está trabajando")
        elif msg.startswith("BLOQUEADO "):
            res.update(modo="bloqueado", motivo=msg[:120], ticket=(RE_CLAVE.search(msg) or [None, None])[1])
        elif msg.startswith("Modo Nitro:"):
            res.update(modo="nitro", motivo="Nitro: el despachador ignora el presupuesto de ritmo")
        elif msg.startswith("HECHO "):
            res.update(modo="celebrando", motivo=msg[:90], ticket=(RE_CLAVE.search(msg) or [None, None])[1])
        else:
            continue
        break
    return res


RE_TRACEBACK = re.compile(r"^Traceback \(most recent call last\)")
_cache_racha: dict = {"clave": None, "valor": ([], None)}


def incidencias_log(texto: str) -> tuple[list[dt.datetime], Optional[dt.datetime]]:
    """ARQ-71: (incidencias, primer evento). Incidencia = línea `BLOQUEADO …` (el PR cerrado por CI acaba
    en BLOQUEADO) o un `Traceback`, que hereda la hora del último evento con fecha."""
    incidencias, ultimo, primero = [], None, None
    for linea in texto.splitlines():
        m = RE_LINEA.match(linea)
        if m:
            ultimo = dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
            primero = primero or ultimo
            if m.group(2).startswith("BLOQUEADO "):
                incidencias.append(ultimo)
        elif ultimo and RE_TRACEBACK.match(linea):
            incidencias.append(ultimo)
    return incidencias, primero


def racha_sin_incidencias(incidencias: list[dt.datetime], primero: Optional[dt.datetime],
                          ahora: Optional[dt.datetime] = None) -> dict:
    """Días desde la última incidencia y récord de rachas cerradas. Cuenta todos los proyectos
    juntos (un solo log, un solo despachador). `record_batido`: la racha actual supera el récord."""
    ahora = ahora or dt.datetime.now()
    if not primero:
        return {"dias": 0, "record": 0, "ultima": None, "record_batido": False}
    inicio, record = primero, 0.0
    for t in incidencias:
        record = max(record, (t - inicio).total_seconds() / 86400)
        inicio = max(inicio, t)
    dias = int(max(0.0, (ahora - inicio).total_seconds() / 86400))
    return {"dias": dias, "record": int(record),
            "ultima": incidencias[-1].isoformat(timespec="seconds") if incidencias else None,
            "record_batido": bool(incidencias) and dias > int(record)}


def racha_cacheada(ahora: Optional[dt.datetime] = None) -> dict:
    """Lee el log entero (el récord es histórico) y lo reparsea solo si cambió."""
    try:
        st = LOG.stat()
        clave = (str(LOG), st.st_mtime_ns, st.st_size)
        if _cache_racha["clave"] != clave:
            _cache_racha.update(clave=clave, valor=incidencias_log(LOG.read_text(errors="replace")))
    except OSError:
        _cache_racha.update(clave=None, valor=([], None))
    return racha_sin_incidencias(*_cache_racha["valor"], ahora=ahora)


def proximo_ciclo(ultimo: Optional[dt.datetime], ahora: dt.datetime, intervalo: int = INTERVALO) -> dt.datetime:
    """Próxima pasada: la última marca del log + k·intervalo, la primera que cae en el futuro."""
    if ultimo is None:
        return ahora + dt.timedelta(seconds=intervalo)
    k = int((ahora - ultimo).total_seconds() // intervalo) + 1
    return ultimo + dt.timedelta(seconds=max(k, 1) * intervalo)


RE_DEP = re.compile(r"depend|bloquead|requiere|necesita|despu[eé]s de|blocked|requires|needs|after", re.I)
RE_TALLA = re.compile(r"^talla-(xs|s|m|l|xl)$")
TALLAS_CONFIRMABLES = ("xs", "s", "m", "l")
PRIORIDADES = {"Highest": 0, "High": 1, "Medium": 2, "Low": 3, "Lowest": 4}


def _texto(cuerpo) -> str:
    """Texto plano de un comentario o descripción de Jira (cadena o documento ADF)."""
    if isinstance(cuerpo, str):
        return cuerpo
    if isinstance(cuerpo, dict):
        partes = [cuerpo.get("text", "")] if "text" in cuerpo else []
        sub = [_texto(c) for c in cuerpo.get("content", [])]
        sep = "\n" if cuerpo.get("type") in ("doc", "bulletList", "orderedList") else ""
        return "".join(partes) + sep.join(sub) + ("\n" if cuerpo.get("type") == "paragraph" else "")
    return ""


def _bloqueo(comentarios: list) -> tuple[str, str]:
    """Motivo breve y fecha del último comentario de bloqueo."""
    for c in reversed(comentarios):
        txt = _texto(c.get("body")).strip()
        if txt.startswith(("⛔", "⚠")):
            motivo = txt.splitlines()[0]
            cabecera = "⛔ El equipo de agentes no pudo completar este ticket."
            if motivo == cabecera:
                detalle = txt[len(cabecera):].strip()
                lineas = [linea.strip() for linea in detalle.splitlines() if linea.strip()]
                motivo = lineas[0] if lineas else ""
                if len(lineas) > 1 and lineas[1].startswith("El revisor tiene una petición de cambios vigente"):
                    motivo = lineas[1]
            return motivo[:160], c.get("created", "")
    return "", ""


def parsear_tickets(proyecto_json: list[dict], max_finalizadas: int = MAX_FINALIZADAS) -> list[dict]:
    salida, hechas = [], 0
    for it in proyecto_json:
        f = it.get("fields", {})
        estado = ESTADOS.get(f.get("status", {}).get("name", ""), "otro")
        if estado == "hecho":
            hechas += 1
            if hechas > max_finalizadas:
                continue
        etiquetas = f.get("labels") or []
        conf = next((m.group(1) for e in etiquetas if (m := RE_TALLA.match(e))), None)
        prop = next((e.rsplit("-", 1)[-1] for e in etiquetas if e.startswith("talla-propuesta-")), None)
        bloqueantes = []
        # ARQ-223: jira-cli (`--raw`) usa issueLinks/issueType y el estado anidado trae solo el nombre.
        for l in f.get("issuelinks") or f.get("issueLinks") or []:
            ing = l.get("inwardIssue")
            est = (ing or {}).get("fields", {}).get("status", {})
            hecho = (est.get("statusCategory") or {}).get("key") == "done" or ESTADOS.get(est.get("name", "")) == "hecho"
            if ing and "blocked by" in (l.get("type") or {}).get("inward", "") and not hecho:
                bloqueantes.append(ing.get("key"))
        clave = it.get("key")
        citadas = []
        for linea in _texto(f.get("description")).splitlines():
            if RE_DEP.search(linea):
                citadas += [k for k in RE_CLAVE.findall(linea) if k != clave and k not in citadas]
        motivo, desde = _bloqueo((f.get("comment") or {}).get("comments") or [])
        salida.append({"clave": clave, "resumen": f.get("summary", ""), "estado": estado,
                       "bloqueado": "bloqueado" in etiquetas, "etiquetas": etiquetas,
                       "epica": (f.get("issuetype") or f.get("issueType") or {}).get("name") == "Epic",
                       "talla": (conf or prop or "").upper() or None, "talla_propuesta": conf is None and prop is not None,
                       "riesgo": next((e[7:] for e in etiquetas if e.startswith("riesgo-")), None),
                       "apto_opencode": motor_cola.apto_opencode(etiquetas, f.get("description")),
                       "creado": f.get("created") or "", "criterios": motor_cola.tiene_criterios(f.get("description")),
                       "prioridad": (f.get("priority") or {}).get("name", "Medium"),
                       "bloqueantes": bloqueantes, "citadas": citadas,
                       "motivo_bloqueo": motivo, "bloqueado_desde": desde,
                       "decision": acciones_oficina.leer_decision(f.get("description"))
                       if acciones_oficina.ETIQUETA_DECISION in etiquetas else None})
    return salida


def _entorno_jira() -> dict:
    env = dict(os.environ)
    if not env.get("JIRA_API_TOKEN"):
        try:
            r = subprocess.run(["security", "find-generic-password", "-s", "jira-cli", "-w"],
                               capture_output=True, text=True, timeout=10)
            if r.returncode == 0 and r.stdout.strip():
                env["JIRA_API_TOKEN"] = r.stdout.strip()
        except (subprocess.SubprocessError, OSError):  # sin `security` (no macOS): sigue sin token
            pass
    return env


PAGINA_JIRA, MAX_ABIERTOS = 100, 1000  # ARQ-269: ARQ superó 300 tickets abiertos


def _buscar_jira(jql: str, env: dict, limite: int = MAX_ABIERTOS,
                 campos: Optional[list[str]] = None) -> list[dict]:
    """ARQ-269: búsqueda paginada por la API REST (search/jql con nextPageToken).
    `jira issue list --paginate` ignora el desplazamiento cuando hay orden y repite la primera página:
    por eso la Oficina veía 300 «abiertos» que eran 100 repetidos."""
    texto = motor_cola.leer_config_jira(env)
    m = re.search(r"^server:\s*(\S+)", texto or "", re.M)
    if not m:
        raise ValueError("Falta server en el config de jira-cli")
    login = motor_cola.resolver_login(env, texto)
    auth = base64.b64encode(f"{login}:{env.get('JIRA_API_TOKEN', '')}".encode()).decode()
    datos: list[dict] = []
    siguiente = None
    while len(datos) < limite:
        cuerpo = {"jql": jql, "maxResults": PAGINA_JIRA, "fields": campos or ["*all"]}
        if siguiente:
            cuerpo["nextPageToken"] = siguiente
        req = urllib.request.Request(
            m.group(1).rstrip("/") + "/rest/api/3/search/jql", data=json.dumps(cuerpo).encode(), method="POST",
            headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            pagina = json.load(r)
        datos += pagina.get("issues", [])
        siguiente = pagina.get("nextPageToken")
        if pagina.get("isLast") or not siguiente or not pagina.get("issues"):
            break
    return datos[:limite]


def _leer_jira_rest(ruta: str, env: dict) -> dict:
    texto = motor_cola.leer_config_jira(env)
    m = re.search(r"^server:\s*(\S+)", texto or "", re.M)
    if not m:
        raise ValueError("Falta server en el config de jira-cli")
    auth = base64.b64encode(f"{motor_cola.resolver_login(env, texto)}:{env.get('JIRA_API_TOKEN', '')}".encode())
    req = urllib.request.Request(m.group(1).rstrip("/") + ruta, headers={
        "Authorization": f"Basic {auth.decode()}", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


class JiraOficina:
    """ARQ-341: lo que las acciones leen y escriben en Jira, siempre recién consultado."""

    def ticket(self, clave: str) -> tuple[dict, list[dict]]:
        env = _entorno_jira()
        t = parsear_tickets(_buscar_jira(f"key = {clave}", env, limite=1))[0]
        citadas = [k for k in t["citadas"] if k.split("-")[0] in PROYECTOS]
        otros = parsear_tickets(_buscar_jira(f"key in ({','.join(citadas)})", env), len(citadas)) if citadas else []
        return t, [t, *otros]

    def comentarios(self, clave: str) -> list[str]:
        datos = _leer_jira_rest(f"/rest/api/3/issue/{clave}/comment?orderBy=-created&maxResults=100",
                                _entorno_jira())
        return [_texto(c.get("body")) for c in datos.get("comments") or []]

    def _escribir(self, *orden: str) -> None:
        subprocess.run(["jira", "issue", *orden, "--no-input"], capture_output=True, text=True, timeout=60,
                       env=_entorno_jira(), check=True)

    def comentar(self, clave: str, texto: str) -> None:
        self._escribir("comment", "add", clave, texto)

    def desbloquear(self, clave: str) -> None:
        self._escribir("edit", clave, "--label", "-bloqueado")


def _lista_jira(p: str, hechas: bool, env: dict) -> list[dict]:
    if not hechas:
        return _buscar_jira(f"project = {p} AND statusCategory != Done ORDER BY created DESC", env)
    tramos = ["0:4"]
    datos: list[dict] = []
    # jira-cli añade proyecto y orden automáticamente a la consulta.
    filtro = "statusCategory = Done"
    orden = ["--order-by", "updated"]
    for tramo in tramos:
        r = subprocess.run(["jira", "issue", "list", "-p", p, "--raw", "-q", filtro, *orden, "--paginate", tramo],
                           capture_output=True, text=True, timeout=60, env=env)
        if r.returncode:
            raise subprocess.CalledProcessError(r.returncode, "jira")
        pagina = json.loads(r.stdout)
        datos += pagina
        if len(pagina) < PAGINA_JIRA:
            break
    return datos


class LoteJira(list):
    incompleto = False


def leer_tickets() -> list[dict]:
    env, tickets, sin_marcar = _entorno_jira(), LoteJira(), locales_sin_marcar()
    for p in PROYECTOS:
        try:
            abiertos = _lista_jira(p, False, env)
            tickets += parsear_tickets(abiertos)
            if len(abiertos) >= MAX_ABIERTOS:
                tickets.incompleto = True
            tickets += parsear_tickets(_lista_jira(p, True, env))
        except (subprocess.SubprocessError, ValueError, OSError):
            tickets.incompleto = tickets.incompleto or p not in sin_marcar  # no se atiende: no frena la previsión
    return tickets


def dependencias_pendientes(t: dict, todos: list[dict]) -> list[str]:
    estados = {x["clave"]: x["estado"] for x in todos}
    bloqueantes = t.get("bloqueantes") or []
    return list(bloqueantes) + [k for k in t.get("citadas") or []
                                if estados.get(k) not in (None, "hecho") and k not in bloqueantes]


def motivo_no_elegible(t: dict, todos: list[dict]) -> str:
    """Por qué el despachador no cogería este ticket «por hacer» (vacío si es elegible). Solo mira Jira."""
    et = t.get("etiquetas") or []
    pend = dependencias_pendientes(t, todos)
    if "manual" in et:
        return "manual: lo hace una persona"
    if "aplazado" in et:
        return "aplazado"
    if "bloqueado" in et:
        return "bloqueado"
    if motor_cola.ETIQUETA_ATASCO in et:
        return "atasco"
    if pend:
        return "depende de " + ", ".join(pend)
    if "talla-xl" in et:
        return "XL ya dividida" if "dividido" in et else "XL por partir"
    if t.get("talla_propuesta"):
        return f"propuesta {t['talla']}?, sin confirmar"
    if not t.get("talla"):
        return "sin talla"
    return ""


def cola_despachador(tickets: list[dict], *, registros=(), presupuesto=None, ahora=None,
                     motor="claude", pausa="", nitro=False, rojos=(), limite="", ollama=False,
                     sin_marcar=(), auto=False, opencode_frenado=False, con_topes=True,
                     motores_auto=None) -> dict:
    """Previsión sin reclamar, refinar ni consultar Jira por ticket."""
    d = motor_cola
    ahora = ahora or dt.datetime.now()
    presupuesto = presupuesto or d.Presupuesto()
    local = motor == "opencode"
    sin_cuota_claude = local or (auto and motor == "codex")
    # ARQ-223: como el despachador (ARQ-174), las épicas nunca entran en la cola.
    orden = sorted((t for t in tickets if t["estado"] == "por_hacer" and not t.get("epica")),
                   key=lambda t: (PRIORIDADES.get(t.get("prioridad"), 2), t["creado"]))
    esperando, candidatos = [], []
    for t in orden:
        etiquetas = t["etiquetas"]
        if t["clave"].rsplit("-", 1)[0] in sin_marcar:  # ARQ-352: el despachador ni lo consulta
            esperando.append({"clave": t["clave"], "motivo": "proyecto sin marcar en Control"})
            continue
        motivo = motivo_no_elegible(t, tickets)
        if not motivo and t["clave"].rsplit("-", 1)[0] in rojos and d.ETIQUETA_ARREGLA_MAIN not in etiquetas:
            motivo = "CI de main en rojo"
        candidato = t
        if not motivo and d.ETIQUETA_SPEC_OK not in etiquetas and not t["criterios"]:
            if d.ETIQUETA_SPEC_PROPUESTA in etiquetas:
                motivo = "Pendiente de aprobar la especificación"
            elif local:
                motivo = "Faltan criterios de aceptación para opencode"
            else:
                candidato = dict(t, refinar=True)
        if not motivo and not d.elegibles_para_motor([candidato], motor):
            motivo = "Prioridad o talla no admitida por opencode"
        if motivo:
            esperando.append({"clave": t["clave"], "motivo": motivo})
        else:
            candidatos.append(candidato)
    siguiente = None
    sin_tickets = (d._TEXTOS_DESPACHADOR["oficina_sin_tickets_admisibles"] if auto else
                   "Ningún ticket se puede coger ahora" if orden else "No hay tickets por hacer")
    motivo = pausa or sin_tickets
    if auto:
        if motores_auto is None:
            motores_auto = d.cargar_config().motores_auto
        # La reserva web para Claude prevalece sobre la afinidad del ticket.
        candidatos = [c for c in candidatos
                      if (motor == "claude" if d.requiere_claude_web(c)
                          else d.afinidad_auto(c["clave"], registros, motores_auto) in ("", motor))
                      and presupuesto.pesos_proyectos.get(d.proyecto_de_clave(c["clave"]), 1) > 0]
    # ARQ-241: como el despachador, lo frenado por el tope diario no puede ser el siguiente.
    con_cupo = candidatos
    if con_topes and not (sin_cuota_claude or nitro):
        con_cupo = d.aplicar_topes_diarios(candidatos, list(registros), ahora, presupuesto)
    frenados = [c for c in candidatos if c not in con_cupo]
    if frenados:
        topes = d.frenos_tope_diario(list(registros), ahora, presupuesto)
        freno_tope = " | ".join(topes)
        for c in frenados:  # cada ticket, solo el tope total y el de su proyecto
            suyos = (" total (", f" de {d.proyecto_de_clave(c['clave'])} (")
            esperando.append({"clave": c["clave"], "motivo": " | ".join(t for t in topes if any(s in t for s in suyos))})
        if not con_cupo and not pausa:
            motivo = freno_tope
    if auto:
        con_cupo = d.aplicar_enfoque(con_cupo, d.enfoque_configurado())
    if con_cupo and not pausa and (sin_cuota_claude or not limite):
        comprobados = {}

        def aceptar(talla, refinar):
            efectiva = d.talla_calibrada(talla, registros)
            combinacion = efectiva.nombre, efectiva.tope, refinar
            if combinacion not in comprobados:
                try:
                    d.preflight_ticket_motor(motor, talla=efectiva.nombre, presupuesto_usd=efectiva.tope,
                                             refinar=refinar)
                except (d.contrato_motores.ErrorPreflightCandidato, d.GuardError) as err:
                    comprobados[combinacion] = str(err)
                else:
                    comprobados[combinacion] = ""
            return comprobados[combinacion]

        try:
            elegido, motivo = d.elegir_ticket(con_cupo, list(registros), ahora, presupuesto, nitro,
                                              sin_cuota_claude, opencode_frenado,
                                              aceptar=aceptar if auto else None)
        except (ValueError, KeyError, d.ErrorAutenticacionClaude) as err:
            elegido, motivo = None, str(err)
        siguiente = elegido["clave"] if elegido else None
        if elegido:
            motivo = ""
        for c in con_cupo:
            talla = d.TALLAS["talla-xs"] if c.get("refinar") else d.talla_de(c["etiquetas"])
            cabe, razon = d.cabe(talla, registros, ahora, presupuesto, nitro, sin_cuota_claude)
            if not cabe:
                esperando.append({"clave": c["clave"], "motivo": razon})
    # El intento local excepcional nunca refina ni consume presupuesto de Claude.
    sin_presupuesto = candidatos and not siguiente and not motivo.startswith(d.MOTIVO_DESCANSO)
    if not auto and not pausa and not local and (limite or sin_presupuesto):
        motivo = limite or motivo
        aptos = d.elegibles_para_motor(
            [c for c in candidatos if c["apto_opencode"] and not c.get("refinar")], "opencode")
        if not ollama:
            motivo += " · Ollama no responde"
        elif not aptos:
            motivo += " · Sin tickets preparados para la alternativa opencode"
        else:
            siguiente = d.alternar_proyecto(aptos, list(registros))[0]["clave"]
            motivo += " · Alternativa local con opencode"
            esperando = [e for e in esperando if e["clave"] != siguiente]
    salida = {"siguiente": siguiente, "esperando": esperando, "motivo": motivo}
    if local and con_topes and (topes := d.frenos_tope_diario(list(registros), ahora, presupuesto)):
        salida["tope_informativo"] = " | ".join(topes)
    return salida


def _motivo_motor(motor: str, motivo: str) -> dict:
    textos = motor_cola._TEXTOS_DESPACHADOR
    entrada = {"motor": motor, "motivo": motivo}
    if motivo == textos.get(f"{motor}_auth_titulo") and motivo:
        entrada["accion"] = textos["oficina_accion_pendiente"].format(aviso=textos[f"{motor}_auth_aviso"])
    return entrada



def _motivo_motor_auto(motor: str, motivo: str) -> dict:
    """La pausa impide ejecutar, pero no oculta una sesión de Claude cerrada confirmada."""
    entrada = _motivo_motor(motor, motivo)
    if motor != "claude" or not motivo.startswith("límite de uso hasta "):
        return entrada
    d = motor_cola
    adaptador = d.ADAPTADORES_EJECUCION.get(d.contrato_motores.CONTRATOS["claude"].adaptador)
    if adaptador is None or d.claude_vetado():
        return entrada
    diagnostico = adaptador.diagnosticar()
    if not diagnostico.disponible:
        sesion = _motivo_motor("claude", diagnostico.detalle)
        if sesion.get("accion"):
            return {**entrada, "motivo": f"{motivo} · {sesion['motivo']}", "accion": sesion["accion"]}
    return entrada


def _sin_motor(cola: dict, motivos: list[dict]) -> dict:
    return {**cola, "motores_en_espera": motivos,
            "titulo_motores_en_espera": motor_cola._TEXTOS_DESPACHADOR["oficina_motores_en_espera"]}


def _freno_cuota_claude(p, ahora, nitro):
    freno = None if nitro else motor_cola.freno_cuota(p, ahora)
    if not freno:
        return ""
    motivo, reinicio = freno
    if reinicio is not None:
        return motor_cola._TEXTOS_DESPACHADOR["oficina_cuota_reinicio"].format(
            motivo=motivo, reinicio=motor_cola.texto_momento(reinicio, ahora))
    return motivo


def _prevision(tickets, ahora, motor, ollama, nitro, rojos, incompleto, codex=None):
    d = motor_cola
    try:
        config = d.config_despachador.cargar(CONFIG_DESPACHADOR, os.environ, ritmo=motor_cola.LOGS / "ritmo.json")
        p = d.con_ajustes_manuales(d.con_ventanas_reales(d.presupuesto_de_config(config), ahora), ahora)
        pausa = d.motivo_de_pausa(config, ahora.astimezone(), ahora)
        hasta = d.leer_pausa(PAUSA)
        limite = f"Límite de Claude hasta {hasta:%Y-%m-%d %H:%M}" if hasta and hasta > ahora else ""
        if incompleto:
            pausa = "Datos incompletos de Jira. No se puede confirmar el siguiente ticket."
        registros = d.leer_consumo(d.CONSUMO)
        opciones = dict(registros=registros, ahora=ahora, nitro=nitro, rojos=rojos,
                        ollama=ollama, sin_marcar=locales_sin_marcar())
        motores_activos = config.motores_auto if motor == "auto" else (motor,)
        sesion_codex = {}
        if "codex" in motores_activos and codex and not codex.get("disponible"):
            sesion_codex = _motivo_motor("codex", codex.get("detalle", ""))
        if motor == "auto":
            pausa = pausa or d.freno_motor(registros)
        if pausa:
            if motor == "auto":
                cola = {"siguiente": None, "esperando": [], "motivo": pausa, "motor": None}
            else:
                cola = cola_despachador(tickets, presupuesto=p, motor=motor, pausa=pausa, **opciones)
            acciones = []
            if sesion_codex.get("accion"):
                pausa_codex = d.leer_pausa(d.ruta_pausa_motor("codex"))
                if pausa_codex and ahora < pausa_codex:
                    motivo = f"límite de uso hasta {pausa_codex:%Y-%m-%d %H:%M} · {sesion_codex['motivo']}"
                    sesion_codex = {**sesion_codex, "motivo": motivo}
                acciones.append(sesion_codex)
            if "claude" in motores_activos:
                if motor == "auto":
                    detalle = d.motor_fuera("claude", ahora)
                else:
                    diagnostico = d.diagnosticar_motor("claude")
                    detalle = "" if diagnostico.disponible else diagnostico.detalle
                entrada = (_motivo_motor_auto("claude", detalle) if motor == "auto"
                           else _motivo_motor("claude", detalle))
                if entrada.get("accion"):
                    acciones.append(entrada)
            if acciones:
                cola["motores_en_espera"] = acciones
            return cola
        if motor == "auto":
            cola = {"siguiente": None, "esperando": [], "motivo": "", "motor": None}
            frenados = d.motores_frenados(config, registros, ahora, solo_lectura=True)
            motivos = []
            orden, p_orden = d.orden_auto(config.motores_auto, p, ahora, frenados)
            for indice, candidato in enumerate(orden):
                p_motor, fuera = d.preparar_motor_auto(candidato, p, ahora, nitro)
                if fuera:
                    if candidato == "codex" and d.en_pausa_o_vetado(candidato, ahora):
                        cuota = p_orden if p_orden.cuota_codex else d.con_cuota_codex(p, candidato)
                        agotada = d.freno_codex(cuota, ahora, nitro=True)
                        if agotada:
                            fuera = d._TEXTOS_DESPACHADOR["oficina_cuota_y_pausa"].format(
                                cuota=agotada, pausa=fuera)
                    entrada = _motivo_motor_auto(candidato, fuera)
                    if candidato == "codex" and sesion_codex.get("accion") and not entrada.get("accion"):
                        entrada["motivo"] = f"{fuera} · {sesion_codex['motivo']}"
                        entrada["accion"] = sesion_codex["accion"]
                    motivos.append(entrada)
                    continue
                cola = cola_despachador(tickets, presupuesto=p_motor, motor=candidato, auto=True,
                                        motores_auto=config.motores_auto,
                                        opencode_frenado=candidato != "opencode" and "opencode" in frenados,
                                        **opciones)
                if cola["siguiente"] or cola["motivo"].startswith(d.MOTIVO_DESCANSO):
                    resumen = [f"{entrada['motor']}: {entrada['motivo']}" for entrada in motivos]
                    previsto = candidato if cola["siguiente"] else None
                    acciones = [entrada for entrada in motivos if entrada.get("accion")]
                    # Una sesión cerrada requiere atención aunque ya haya un motor previsto.
                    if sesion_codex.get("accion") and not any(a["motor"] == "codex" for a in acciones):
                        acciones.append(sesion_codex)
                    if "claude" in orden[indice + 1:]:
                        entrada = _motivo_motor_auto("claude", d.motor_fuera("claude", ahora))
                        if entrada.get("accion"):
                            acciones.append(entrada)
                    return {**cola, "motor": previsto,
                            "motores_en_espera": acciones,
                            "motivo": " · ".join(filter(None, [previsto, *resumen, cola["motivo"]]))}
                cuota = _freno_cuota_claude(p_motor, ahora, nitro) if candidato == "claude" else ""
                motivos.append(_motivo_motor(candidato, cuota or cola["motivo"]))
            resumen = " · ".join(f"{entrada['motor']}: {entrada['motivo']}" for entrada in motivos)
            return _sin_motor({**cola, "motor": None, "motivo": resumen}, motivos)
        sesion = ""
        if motor not in MOTORES:
            pausa = "Motor no válido"
        elif motor == "opencode" and not ollama:
            pausa = "Ollama no responde"
        elif motor == "claude":
            diagnostico = d.diagnosticar_motor(motor)
            if not diagnostico.disponible:
                pausa = diagnostico.detalle
        elif motor == "codex":
            if not (codex or {}).get("disponible"):
                detalle = (codex or {}).get("detalle") or "preflight no disponible"
                pausa = f"Codex no disponible: {detalle}"
                if detalle == d._TEXTOS_DESPACHADOR["codex_auth_titulo"]:
                    sesion = detalle
            else:
                p = d.con_cuota_codex(p, motor)
        cola = cola_despachador(tickets, presupuesto=p, motor=motor, pausa=pausa, limite=limite, **opciones)
        if cola["siguiente"] or motor not in MOTORES or cola["motivo"].startswith(d.MOTIVO_DESCANSO):
            return cola
        motivo = cola["motivo"]
        if sesion:
            motivo = sesion
        elif motor == "claude" and not pausa:
            motivo = limite or _freno_cuota_claude(p, ahora, nitro) or motivo
        elif motor == "codex" and not pausa:
            motivo = d.freno_codex(p, ahora, nitro) or motivo
        if motivo in ("Ningún ticket se puede coger ahora", "No hay tickets por hacer"):
            motivo = d._TEXTOS_DESPACHADOR["oficina_sin_tickets_admisibles"]
        return _sin_motor(cola, [_motivo_motor(motor, motivo)])
    except (OSError, ValueError, KeyError, TypeError):
        return {"siguiente": None, "esperando": [], "motivo": "No se pudo leer la configuración o el consumo"}


_prs_abiertas: dict = {"t": 0.0, "claves": None, "humanos": set()}  # ARQ-280: caché corta de las PR abiertas


_urls_pr: dict = {}  # ARQ-278: URL de cada PR abierta, para el detalle del ticket


def _repos_proyectos() -> list:
    """ARQ-280: cada proyecto tiene su repo; sus PR están ahí, no en RAIZ. Un local sin marcar no cuenta: si gh
    falla en él, no se sabría nada de los demás (ARQ-352)."""
    sin_marcar = locales_sin_marcar()
    return [p.repo for k, p in motor_cola.TODOS_LOS_PROYECTOS.items() if k not in sin_marcar]


def claves_con_pr_abierta(ahora: Optional[float] = None) -> Optional[set]:
    """ARQ-280: claves (ARQ-N, BOLO-N…) con una PR abierta en la rama o el título, en todos los repos.
    None si no se puede saber (gh falla en algún repo)."""
    ahora = time.time() if ahora is None else ahora
    if _prs_abiertas["claves"] is not None and ahora - _prs_abiertas["t"] < 60:
        return _prs_abiertas["claves"]
    claves: set = set()
    humanos: set = set()
    try:
        for repo in _repos_proyectos():
            r = subprocess.run(["gh", "pr", "list", "--state", "open", "--json",
                                "headRefName,title,url,labels,baseRefName,isCrossRepository,body", "--limit", "200"],
                               capture_output=True, text=True, timeout=30, cwd=str(repo))
            if r.returncode:
                return None
            for pr in json.loads(r.stdout or "[]"):
                if any(e.get("name") == ETIQUETA_HUMANO for e in pr.get("labels") or []):
                    proyecto = (pr.get("headRefName") or "").partition("-")[0]
                    if clave := atender_pr.clave_propia(pr, proyecto):
                        humanos.add(clave)
                for texto in (pr.get("headRefName") or "", pr.get("title") or ""):
                    m = RE_CLAVE.search(texto)
                    if m:
                        claves.add(m.group(1))
                        if pr.get("url"):
                            _urls_pr[m.group(1)] = pr["url"]
                        break
    except (subprocess.SubprocessError, OSError, ValueError):
        return None
    _prs_abiertas.update(t=ahora, claves=claves, humanos=humanos)
    return claves


def _accion_de_bloqueo(t: dict, tickets: list[dict], con_pr: Optional[set]) -> dict:
    """ARQ-341: qué botón lleva el aviso («reintentar» o «relanzar») o por qué no lleva ninguno."""
    if t["estado"] == "en_curso" and acciones_oficina.publicacion_fallida(t.get("motivo_bloqueo")):
        return {"accion": "relanzar"}
    if t["estado"] != "por_hacer":
        return {}
    if porque := acciones_oficina.motivo_sin_reintento(t, tickets):
        return {"sin_reintento": porque}
    return {"accion": "reintentar", "pr_abierta": t["clave"] in (con_pr or ())}


def atencion(tickets: list[dict], con_pr: Optional[set] = None, rechazos: Optional[set] = None,
             etiquetados_gh: Optional[set] = None) -> dict:
    """Lo que necesita a una persona: bloqueados, tallas propuestas por confirmar y XL por partir."""
    # ARQ-223: las épicas no se despachan (ARQ-174) y una XL «dividido» ya está partida: no piden a nadie.
    vivos = [t for t in tickets if t["estado"] != "hecho" and not t.get("epica")]
    # ARQ-223: «manual» y «aplazado» no se despachan ni piden nada ahora: se listan aparte, fuera del total.
    espera = [t for t in vivos if {"manual", "aplazado"} & set(t.get("etiquetas") or [])]
    vivos = [t for t in vivos if t not in espera]
    bloq = [{"clave": t["clave"], "resumen": t["resumen"], "motivo": t.get("motivo_bloqueo", ""),
             "desde": t.get("bloqueado_desde", ""), **_accion_de_bloqueo(t, tickets, con_pr)}
            for t in vivos if t["bloqueado"]]
    tallas = [{"clave": t["clave"], "talla": t["talla"], "resumen": t["resumen"]}
              for t in vivos if t.get("talla_propuesta")]
    xl = [{"clave": t["clave"], "resumen": t["resumen"]} for t in vivos
          if "talla-xl" in (t.get("etiquetas") or []) and "dividido" not in (t.get("etiquetas") or [])]
    # Conserva el rechazo recién recogido en la bandeja aunque la factoría ya haya cerrado el PR.
    en_revision_humana = (etiquetados_gh or set()) | (rechazos or set())
    humanos = [{"clave": t["clave"], "resumen": t["resumen"], "riesgo": t.get("riesgo")}
               for t in vivos if t["clave"] in en_revision_humana
               or (ETIQUETA_HUMANO in (t.get("etiquetas") or []) and (con_pr is None or t["clave"] in con_pr))]
    en_espera = [{"clave": t["clave"], "resumen": t["resumen"],
                  "motivo": "manual" if "manual" in t["etiquetas"] else "aplazado"} for t in espera]
    # ARQ-342: specs que el despachador espera (sin criterios no construye) y decisiones pendientes.
    specs = [{"clave": t["clave"], "resumen": t["resumen"], "jira": _url_jira(t["clave"])} for t in vivos
             if t["estado"] == "por_hacer" and not t.get("criterios")
             and acciones_oficina.motor.ETIQUETA_SPEC_PROPUESTA in (t.get("etiquetas") or [])
             and acciones_oficina.motor.ETIQUETA_SPEC_OK not in (t.get("etiquetas") or [])]
    # Las decisiones también salen de los «manual» y «aplazado»: es lo que los retiene.
    decisiones = [{"clave": t["clave"], "resumen": t["resumen"], "jira": _url_jira(t["clave"]),
                   "decision": t.get("decision")} for t in (*vivos, *espera)
                  if acciones_oficina.ETIQUETA_DECISION in (t.get("etiquetas") or [])]
    if specs or decisiones:
        bloquea: dict = {}
        for t in tickets:
            if t["estado"] != "hecho":
                for k in dependencias_pendientes(t, tickets):
                    bloquea[k] = bloquea.get(k, 0) + 1
        for grupo in (specs, decisiones):
            for x in grupo:
                x["desbloquea"] = bloquea.get(x["clave"], 0)
            grupo.sort(key=lambda x: -x["desbloquea"])
    # Un ticket puede estar a la vez bloqueado y XL: el total cuenta claves únicas, no filas.
    avisos = {x["clave"] for grupo in (bloq, tallas, xl, humanos, specs, decisiones) for x in grupo}
    por_clave = {t["clave"]: t for t in (*vivos, *espera)}
    for x in (*bloq, *tallas, *xl, *humanos, *specs, *decisiones):
        if pend := dependencias_pendientes(por_clave[x["clave"]], tickets):
            x["depende"] = pend
    return {"bloqueados": bloq, "tallas": tallas, "xl": xl, "humanos": humanos, "en_espera": en_espera,
            "specs": specs, "decisiones": decisiones, "total": len(avisos)}


def cola_baja() -> Optional[dict]:
    """ARQ-428: lo que dejó el vigía si la cola está bajo el umbral; la cuenta no se repite aquí."""
    try:
        cola = json.loads(motor_cola.VIGIA_ESTADO.read_text())["cola"]
        if cola["disponibles"] >= cola["umbral"]:
            return None
        return {"disponibles": cola["disponibles"],
                **{k: [{"clave": c, "jira": _url_jira(c)} for c in cola.get(k, [])]
                   for k in ("specs", "tallas", "ideas")}}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _atencion_con_pr(tickets: list[dict]) -> dict:
    """ARQ-339: la bandeja, con la situación en GitHub de cada PR que espera a una persona."""
    con_pr = claves_con_pr_abierta()
    etiquetados_gh = con_pr & _prs_abiertas.get("humanos", set()) if con_pr is not None else set()
    a = atencion(tickets, con_pr, acciones_oficina.rechazos_en_seguimiento(), etiquetados_gh)
    if cola := cola_baja():
        a["cola"] = cola
    registros = leer_consumo_seguro(CONSUMO)[0]
    for x in a["bloqueados"]:
        if x.get("accion") == "reintentar":
            x["intentos"] = sum(r.get("clave") == x["clave"] for r in registros)
    prs = acciones_oficina.situacion({x["clave"] for x in a["humanos"]})
    for x in a["humanos"]:
        x["pr"] = prs[x["clave"]]
    return a


def confirmar_talla(clave: str, talla: str) -> None:
    """Quita la propuesta del ticket (si la tiene en la caché) y pone la talla confirmada. Lanza RuntimeError."""
    cmd = ["jira", "issue", "edit", clave, "--no-input"]
    t = next((x for x in _cache["tickets"] if x["clave"] == clave), None)
    if t and t.get("talla_propuesta"):
        cmd += ["--label", "-talla-propuesta-" + t["talla"].lower()]
    cmd += ["--label", "+talla-" + talla]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=_entorno_jira())
    except (subprocess.SubprocessError, OSError) as e:
        raise RuntimeError("jira no responde") from e
    if r.returncode != 0:
        raise RuntimeError("jira rechazó el cambio")
    _cache["t"] = 0  # fuerza releer Jira en el próximo estado


def leer_consumo() -> tuple[str, str]:
    """(primera línea del --estado, línea «Freno actual: …» tal cual la escribe el despachador)."""
    try:
        r = subprocess.run(["python3", str(RAIZ / "scripts" / "despachador.py"), "--estado"],
                           capture_output=True, text=True, timeout=30)  # ARQ-421: lee la cuota de Claude y Codex
        lineas = r.stdout.splitlines() if r.returncode == 0 else []
        return (lineas[0] if lineas else "",
                next((l for l in lineas if l.startswith("Freno actual: ")), ""))
    except (subprocess.SubprocessError, OSError):
        return "", ""


_cache: dict = {"t": 0.0, "tickets": [], "consumo": "", "freno": ""}
_cerrojo = threading.Lock()


def desglose_saco(registros: list) -> dict:
    """En qué se va lo gastado ($eq, de logs/consumo.jsonl). Cada registro cae en una sola
    categoría, por prioridad: bucles (vueltas de corrección) > descarte (fallo sin PR) >
    soporte (refinado, validación, retro) > útil (ticket que llegó a PR)."""
    cats = {"bucles": 0.0, "descarte": 0.0, "soporte": 0.0, "util": 0.0}
    for r in registros:
        if not isinstance(r, dict):
            continue
        coste = r.get("coste")
        coste = float(coste) if isinstance(coste, (int, float)) and not isinstance(coste, bool) else 0.0
        if (r.get("vuelta") or 0) > 0 or r.get("fase") == "correccion":
            cats["bucles"] += coste
        elif r.get("resultado") == "fallo":
            cats["descarte"] += coste
        elif "fase" in r:
            cats["soporte"] += coste
        else:
            cats["util"] += coste
    return {"total": round(sum(cats.values()), 2),
            "categorias": {k: round(v, 2) for k, v in cats.items()}}


def _etapa_traza(ticket: Optional[str]) -> Optional[str]:
    """Etapa real (traza ARQ-100) del ticket en curso; None si no hay o no se puede leer."""
    if not ticket:
        return None
    try:
        return traza_ticket.etapa_actual(traza_ticket.cargar(motor_cola.LOGS, ticket))
    except Exception:  # noqa: BLE001
        return None


RE_VERSION = re.compile(r"^v\d+\.\d+\.\d+$")


def _numero(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0


def leer_consumo_seguro(ruta: Path) -> tuple[list[dict], bool]:
    """ARQ-281: (registros válidos, íntegro). No íntegro si falta el fichero o alguna línea está dañada."""
    def finito(texto: str) -> float:
        valor = float(texto)
        if not math.isfinite(valor):
            raise ValueError("número no finito")
        return valor

    try:
        lineas = Path(ruta).read_bytes().split(b"\n")
    except OSError:
        return [], False
    registros, integro = [], True
    for linea in lineas:
        if not linea.strip():
            continue
        try:
            r = json.loads(linea.decode("utf-8"), parse_float=finito, parse_constant=finito)
            if not isinstance(r, dict) or (r.get("coste") is not None and not _numero(r["coste"])):
                raise ValueError("registro inesperado")
        except (ValueError, RecursionError):
            integro = False
            continue
        registros.append(r)
    return registros, integro


def _fecha(v) -> Optional[dt.datetime]:
    try:
        f = dt.datetime.fromisoformat(v)
        return f.astimezone().replace(tzinfo=None) if f.tzinfo else f
    except (TypeError, ValueError, OverflowError):
        return None


def _fase_checkpoint(clave: str, inicio: Optional[dt.datetime]) -> Optional[str]:
    """Fase confirmada de la ejecución vigente: la incompleta o, si ya se completó, la de esta pasada."""
    almacen = traspasos.AlmacenEjecuciones(motor_cola.LOGS)

    def registro(execution_id) -> dict:
        r = json.loads((almacen.ruta(clave, execution_id) / "estado.json").read_text(encoding="utf-8"))
        if r.get("ticket") != clave or r.get("execution_id") != execution_id or r.get("phase") not in traspasos.FASES:
            raise ValueError("registro de otra ejecución")
        return r

    try:
        puntero = almacen.raiz / clave / "incompleta.json"
        if puntero.exists():
            return registro(json.loads(puntero.read_text(encoding="utf-8"))["execution_id"])["phase"]
        completadas = []
        for archivo in (almacen.raiz / clave).glob("*/estado.json"):
            try:
                r = registro(archivo.parent.name)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                continue
            fecha = _fecha(r.get("updated_at"))
            if r["phase"] == "completada" and inicio and fecha and fecha >= inicio:
                completadas.append(fecha)
        return "completada" if completadas else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def _etapas_traza(traza) -> list[dict]:
    """Solo etapa conocida y hora válida: la traza guarda además textos que no se publican."""
    try:
        pares = [(h["etapa"], _fecha(h["ts"])) for h in traza["historial"]]
        return [{"etapa": e, "ts": f.isoformat(timespec="seconds")} for e, f in pares
                if e in traza_ticket.ETAPAS and f]
    except (KeyError, TypeError):
        return []


def _traza_segura(clave: str) -> Optional[dict]:
    try:
        traza = traza_ticket.cargar(motor_cola.LOGS, clave)
        return traza if traza and traza.get("ticket") == clave else None
    except Exception:  # noqa: BLE001
        return None


def _ultimo_publicado() -> Optional[dict]:
    publicados = []
    for archivo in (Path(motor_cola.LOGS) / "trazas").glob("*.json"):
        traza = _traza_segura(archivo.stem)
        if traza and traza["etapa"] == "desplegado":
            etapas = _etapas_traza(traza)
            if etapas and etapas[-1]["etapa"] == "desplegado":
                publicados.append((etapas[-1]["ts"], archivo.stem, traza, etapas))
    return max(publicados, key=lambda p: p[:2], default=None)


def viaje(d: dict, tickets: list[dict], registros: list[dict], integro: bool) -> Optional[dict]:
    """ARQ-281: viaje del ticket en curso o, si no hay, el último publicado. Lo desconocido es None."""
    en_curso = d["modo"] == "trabajando"
    if en_curso:
        clave, traza = d["ticket"], _traza_segura(d["ticket"])
        if traza and traza["etapa"] == "desplegado":  # de un viaje anterior
            traza = None
        etapas = _etapas_traza(traza) if traza else []
        inicio = d.get("inicio")
    else:
        ultimo = _ultimo_publicado()
        if not ultimo:
            return None
        _, clave, traza, etapas = ultimo
        inicio = _fecha(etapas[0]["ts"])
    propios = [r for r in registros if r.get("clave") == clave]
    fiable = integro and bool(propios) and all(
        _numero(r.get("coste")) and r.get("coste_verificado") is not False for r in propios)
    ficha = next((t for t in tickets if t.get("clave") == clave), None)
    talla = motor_cola.talla_de(ficha.get("etiquetas") or []) if ficha else None
    tope = talla.tope if talla else next(
        (r["tope"] for r in reversed(propios) if _numero(r.get("tope"))), None)
    version = str((traza or {}).get("despliegue") or "")
    ultimo_propio = propios[-1] if propios else {}
    paso, desde = d.get("paso"), d.get("paso_desde")
    motor = d.get("motor") if en_curso else ultimo_propio.get("motor")
    if en_curso and not (inicio and (_fecha(ultimo_propio.get("inicio")) or dt.datetime.min) >= inicio):
        ultimo_propio = {}  # lo anotado es de un viaje anterior: no dice con qué modelo va este
    if en_curso:
        correcciones = d.get("correcciones")
    else:
        correcciones = sum(r.get("fase") == "correccion" for r in propios) if integro and propios else None
    return {
        "clave": clave,
        "en_curso": en_curso,
        "fase": _fase_checkpoint(clave, inicio) if en_curso else None,
        "inicio": inicio.isoformat(timespec="seconds") if inicio else None,
        "fin": None if en_curso else etapas[-1]["ts"],
        "etapas": etapas or None,
        "coste": round(sum(r["coste"] for r in propios), 4) if fiable else None,
        "tope": tope,
        "sin_contar": en_curso and bool(d.get("gastando")),
        "correcciones": correcciones,
        "version": version if RE_VERSION.match(version) else None,
        # ARQ-276: qué ocurre ahora según el log, y con qué
        "paso": paso if en_curso else None,
        "paso_desde": desde.isoformat(timespec="seconds") if en_curso and desde else None,
        "limite_min": motor_cola.TIEMPO_MAX_AGENTE // 60 if en_curso and d.get("gastando") else None,
        "motor": motor if motor in MOTORES else None,
        "modelo": str(modelo)[:40] if (modelo := (en_curso and d.get("modelo")) or ultimo_propio.get("modelo")) else None,
    }


def _viaje_seguro(*args) -> Optional[dict]:
    try:
        return viaje(*args)
    except Exception:  # noqa: BLE001 - un registro raro no puede tumbar /estado.json
        return None


def semaforo_pr(ticket: Optional[str], ejecutar=None) -> Optional[dict]:
    """ARQ-74: semáforo del check `tests` del PR abierto del ticket (solo lectura con gh).

    Devuelve {"ticket", "estado": verde|rojo|pendiente|sin_pr|desconocido, "url"}; None si no hay ticket.
    """
    if not ticket:
        return None
    ejecutar = ejecutar or partial(motor_cola.sh_resultado, timeout=8)
    proyecto = motor_cola.TODOS_LOS_PROYECTOS.get(ticket.rsplit("-", 1)[0])
    base = {"ticket": ticket, "estado": "desconocido", "url": ""}
    if proyecto is None:
        return base
    try:
        codigo, salida, _ = ejecutar("gh", "pr", "list", "--state", "open", "--limit", "50",
                                     "--json", "headRefName,url,statusCheckRollup", cwd=proyecto.repo)
        prs = json.loads(salida or "[]") if codigo == 0 else None
    except Exception:  # noqa: BLE001
        prs = None
    if not isinstance(prs, list):
        return base
    pr = next((p for p in prs if isinstance(p, dict) and str(p.get("headRefName", "")).startswith(ticket + "-")), None)
    if pr is None:
        return {**base, "estado": "sin_pr"}
    base["url"] = pr.get("url") or ""
    checks = [c for c in (pr.get("statusCheckRollup") or []) if isinstance(c, dict) and c.get("name") == "tests"]
    if not checks:
        return {**base, "estado": "pendiente"}
    c = checks[-1]
    if c.get("status") not in (None, "COMPLETED"):
        return {**base, "estado": "pendiente"}
    concl = str(c.get("conclusion") or c.get("state") or "").upper()
    if concl in ("SUCCESS", "NEUTRAL", "SKIPPED"):
        return {**base, "estado": "verde"}
    if concl in ("FAILURE", "TIMED_OUT", "CANCELLED", "ERROR", "STARTUP_FAILURE", "ACTION_REQUIRED"):
        return {**base, "estado": "rojo"}
    return {**base, "estado": "pendiente"}


_cache_pr: dict = {"t": 0.0, "ticket": None, "valor": None}


def _semaforo_cacheado(ticket: Optional[str]) -> Optional[dict]:
    if not ticket:
        return None
    if _cache_pr["ticket"] != ticket or time.time() - _cache_pr["t"] > 30:
        _cache_pr.update(t=time.time(), ticket=ticket, valor=semaforo_pr(ticket))
    return _cache_pr["valor"]


def _api_jira(metodo: str, ruta: str, cuerpo: Optional[dict] = None, params: Optional[dict] = None):
    """API de Jira del despachador, con el token del llavero si el entorno no lo trae."""
    token = _entorno_jira().get("JIRA_API_TOKEN")
    if token:
        os.environ.setdefault("JIRA_API_TOKEN", token)
    return acciones_oficina.motor.api(metodo, ruta, cuerpo, params, esperas=[])


def _url_jira(clave: str) -> Optional[str]:
    try:
        m = re.search(r"^server:\s*(https?://\S+)", motor_cola.leer_config_jira(dict(os.environ)) or "", re.M)
    except (OSError, ValueError):
        return None
    return f"{m.group(1).rstrip('/')}/browse/{clave}" if m else None


def detalle_ticket(clave: str) -> dict:
    """ARQ-278: viaje, coste y enlaces de un ticket para el panel lateral. Lo desconocido es None."""
    traza = _traza_segura(clave)
    registros, integro = leer_consumo_seguro(CONSUMO)
    propios = [r for r in registros if r.get("clave") == clave]
    fiable = integro and bool(propios) and all(
        _numero(r.get("coste")) and r.get("coste_verificado") is not False for r in propios)
    pr = str((traza or {}).get("pr_url") or _urls_pr.get(clave) or "")
    return {"clave": clave, "etapas": (_etapas_traza(traza) or None) if traza else None,
            "coste": round(sum(r["coste"] for r in propios), 4) if fiable else None,
            "jira": _url_jira(clave), "pr": pr if pr.startswith("https://") else None}


def _refrescar_tickets(sello: float) -> None:
    consumo, freno = leer_consumo()
    lote = leer_tickets()
    proyectos = {t["clave"].rsplit("-", 1)[0] for t in lote if t["estado"] == "por_hacer"}
    rojos = {k for k, proyecto in motor_cola.TODOS_LOS_PROYECTOS.items()
             if k in proyectos and motor_cola.main_en_rojo(proyecto, partial(motor_cola.sh_resultado, timeout=5))}
    if _cache["t"] == sello:  # una acción puede haber invalidado los datos durante la consulta
        _cache.update(t=time.time(), tickets=lote, consumo=consumo, freno=freno, rojos=rojos,
                      incompleto=getattr(lote, "incompleto", False))


def _refrescar_tickets_en_segundo_plano(sello: float) -> None:
    try:
        _refrescar_tickets(sello)
    finally:
        _cerrojo.release()


def _snapshot_tickets() -> dict:
    sello = _cache["t"]
    if not sello:
        with _cerrojo:
            if not _cache["t"]:
                _refrescar_tickets(0)
    elif time.time() - sello > 30 and _cerrojo.acquire(blocking=False):
        try:
            threading.Thread(target=_refrescar_tickets_en_segundo_plano, args=(sello,), daemon=True).start()
        except BaseException:
            _cerrojo.release()
            raise
    return _cache.copy()


def estado(ahora: Optional[dt.datetime] = None) -> dict:
    ahora = ahora or dt.datetime.now()
    cache = _snapshot_tickets()
    rojos, incompleto = cache.get("rojos", set()), cache.get("incompleto", False)
    tickets, consumo, freno = list(cache["tickets"]), cache["consumo"], cache["freno"]
    try:
        eventos = parsear_log(LOG.read_text(errors="replace")[-200_000:])
    except OSError:
        eventos = []
    d = estado_despachador(eventos)
    sig = proximo_ciclo(d["ultimo_ts"], ahora, leer_intervalo())
    pausa = PAUSA.read_text().strip() if PAUSA.exists() else ""
    try:  # el fichero se queda con la última pausa: solo cuenta si todavía no ha pasado
        if pausa and dt.datetime.fromisoformat(pausa) <= ahora:
            pausa = ""
    except ValueError:
        pausa = ""
    motor, ollama, nitro = leer_motor(), ollama_cacheado(), nitro_restante()
    registros_consumo, consumo_integro = leer_consumo_seguro(CONSUMO)
    diagnostico_codex = diagnostico_codex_cacheado()
    codex = {"disponible": diagnostico_codex.disponible, "detalle": diagnostico_codex.detalle}
    cola = _prevision(tickets, ahora, motor, ollama, nitro != 0, rojos, incompleto, codex)
    if motor == "auto" and cola.get("motor") in ("codex", "opencode"):
        freno = ""
    return {
        "ahora": ahora.isoformat(timespec="seconds"),
        "despachador": {"modo": d["modo"], "motivo": d["motivo"], "ticket": d["ticket"], "fase": d["fase"],
                        "pendientes": d.get("pendientes"),
                        "ultima_pasada": d["ultimo_ts"].isoformat(timespec="seconds") if d["ultimo_ts"] else None,
                        "siguiente": sig.isoformat(timespec="seconds"), "intervalo": leer_intervalo(), "ritmo": leer_ritmo_actual(), "pausa_hasta": pausa,
                        "nitro": nitro != 0, "nitro_restante": nitro, "nitro_aviso": aviso_nitro(),
                        "hoy_desde": leer_hoy_desde(), "sin_tope_diario": SIN_TOPE_DIA.exists(),
                        "motor": motor, "ollama": ollama, "codex": codex,
                        "veto_claude": VETO_CLAUDE.exists(),
                        "motor_trabajando": leer_motor_trabajando() if d["modo"] == "trabajando" else None, "proyectos": leer_proyectos(), "enfoque": leer_enfoque(), "franjas": leer_franjas()},
        "consumo": consumo,
        "racha": racha_cacheada(ahora),
        "metricas_factoria": metricas_factoria.calcular(registros_consumo),
        "saco": desglose_saco(registros_consumo),
        "sacos": sacos.sacos(registros_consumo),
        "freno": freno,
        "cola": cola,
        "atencion": _atencion_con_pr(tickets),
        "cuota": leer_cuota(),
        "limite": leer_limite(),
        "latido": leer_latido(ahora=ahora, trabajando=d["modo"] == "trabajando"),
        "runtime": runtime_descartado.leer(motor_cola.LOGS),
        "copia": oficina_copia.estado_copia(RAIZ, COPIA),
        "tickets": tickets,
        "etapa": _etapa_traza(d["ticket"]),
        "viaje": _viaje_seguro(d, tickets, registros_consumo, consumo_integro),
        "semaforo": _semaforo_cacheado(d["ticket"]) if d["modo"] == "trabajando" else None,
        "eventos": [{"ts": e["ts"].isoformat(timespec="seconds"), "msg": e["msg"][:160]}
                    for e in eventos if not e["msg"].startswith("Salto ")][-12:],
    }


def eventos_legibles(filtros: dict) -> dict:
    """ARQ-375: /eventos.json."""
    proyectos = tuple(PROYECTOS)
    return registro_eventos.consultar(registro_eventos.cargar(LOG, proyectos), filtros, leer_intervalo(), proyectos)


def etiqueta_estado(datos: dict) -> str:
    """ARQ-275: ETag de /estado.json sin lo que cambia solo por el paso del tiempo (el cuerpo no cambia)."""
    despachador = datos.get("despachador", {})
    estable = {**datos, "ahora": None,  # los minutos de Nitro sí se muestran; los segundos no
               "despachador": {**despachador, "nitro_restante": None if despachador.get("nitro_restante") is None else despachador["nitro_restante"] // 60}}
    return '"%s"' % hashlib.sha256(json.dumps(estable, sort_keys=True).encode()).hexdigest()[:32]


def factoria_html(ahora: Optional[dt.datetime] = None) -> str:
    """ARQ-NET: el informe de consumo de la factoría dentro de la Oficina (GET /factoria), con enlace de vuelta.
    Se genera al pedirlo desde los mismos datos que el informe semanal; si falla, se dice en la página."""
    try:
        import config_despachador
        d = informe_consumo._despachador()
        config = d.cargar_config()
        factores = informe_consumo.costes.factores_desde_env(os.environ)
        registros = d.leer_consumo(d.LOGS / "consumo.jsonl")
        inf = informe_consumo.informe(registros, config, ahora or dt.datetime.now(), factores,
                                      informe_consumo.estados_de_logs(d.LOGS), False)
        cabecera = '<nav class="cabecera"><a href="/">← Oficina</a><strong>Factoría</strong></nav>'
        panel = informe_consumo.auditoria(d.LOGS, ahora or dt.datetime.now())
        inf["auditoria"] = {"semana": panel["semana"],
                            "secciones": {"motor y cubo": panel["secciones"]["motor y cubo"]}}
        return informe_consumo.a_html(inf, factores, cabecera=cabecera)
    except Exception as e:  # noqa: BLE001 - la página nunca se queda en blanco
        return ('<!doctype html><html lang="es"><meta charset="utf-8"><title>Factoría</title>'
                '<body><nav><a href="/">← Oficina</a></nav>'
                f'<p>No se pudo generar el informe: {html.escape(str(e))[:300]}</p></body></html>')


def calendario_mes(mes: str) -> dict:
    """ARQ-70: datos reales (tags, log, consumo, cuota, franjas, config/hitos.json) para la cuadrícula."""
    try:
        salida = subprocess.run(["git", "for-each-ref", "--format=%(refname:short) %(creatordate:short)", "refs/tags"],
                                cwd=RAIZ, capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        salida = ""
    versiones = [tuple(l.split()) for l in salida.splitlines() if len(l.split()) == 2]
    try:
        eventos = parsear_log(LOG.read_text(errors="replace")[-200_000:])
    except OSError:
        eventos = []
    try:
        registros = [json.loads(l) for l in CONSUMO.read_text().splitlines() if l.strip()]
    except (OSError, ValueError):
        registros = []
    registros = [r for r in registros if isinstance(r, dict)]
    franjas = _franjas_config()  # ARQ-70: las franjas viven en config/despachador.json, no en config_proyecto
    return hitos.calendario(mes, versiones, eventos, registros, leer_cuota(), franjas,
                            hitos.leer_hitos_propios(RAIZ / "config" / "hitos.json"))


ENTREGAS_TTL = 600  # segundos entre consultas a Jira
ENTREGAS_MARGEN = 15  # minutos de solape en la consulta incremental
MAX_ENTREGAS = 20_000
ENTREGAS_REINTENTO = 60  # segundos sin volver a llamar a Jira tras un fallo
_fallo_entregas: dict[Path, float] = {}
_cerrojo_entregas = threading.Lock()


class EntregasSinDatos(Exception):
    """Jira no responde y no hay caché: devolver ceros sería mentir."""


def tickets_entregas(ruta: Optional[Path] = None, ahora: Optional[float] = None) -> tuple[list[dict], bool]:
    """ARQ-324: (tickets en caché, desactualizado); EntregasSinDatos si falla Jira y no hay caché. La primera vez carga los finalizados; después solo
    pide lo cambiado desde la última consulta buena, en cualquier estado (así salen los reabiertos)."""
    ruta = ruta or motor_cola.LOGS / "entregas-cache.json"
    ahora = time.time() if ahora is None else ahora
    with _cerrojo_entregas:
        try:
            cache = json.loads(ruta.read_text())
            tickets, visto = dict(cache["tickets"]), float(cache["visto"])
            completa = cache["proyectos"] == list(PROYECTOS)
        except (OSError, ValueError, KeyError, TypeError):
            tickets, visto, completa = {}, 0.0, False
        if completa and 0 <= ahora - visto < ENTREGAS_TTL:
            return list(tickets.values()), False
        fallo = _fallo_entregas.get(ruta)
        if fallo is not None and ahora - fallo < ENTREGAS_REINTENTO:
            if not completa:
                raise EntregasSinDatos
            return list(tickets.values()), True
        jql = f"project in ({', '.join(PROYECTOS)})"
        if completa:
            jql += f' AND updated >= "-{int((ahora - visto) // 60) + ENTREGAS_MARGEN}m"'
        else:
            jql += " AND statusCategory = Done"
        empieza = time.monotonic()
        try:
            datos = _buscar_jira(jql + " ORDER BY updated DESC", _entorno_jira(), MAX_ENTREGAS,
                                 ritmo_entregas.CAMPOS_JIRA)
        except (subprocess.SubprocessError, ValueError, OSError, RuntimeError) as e:  # RuntimeError: sin login
            _fallo_entregas[ruta] = ahora + time.monotonic() - empieza  # desde el fallo: Jira tarda 60 s en rendirse
            if not completa:
                raise EntregasSinDatos from e
            return list(tickets.values()), True
        if not completa:
            tickets = {}
        for t in map(ritmo_entregas.ticket_de_jira, datos):
            tickets[t["clave"]] = t
        ruta.parent.mkdir(parents=True, exist_ok=True)
        _escribir_atomico(ruta, json.dumps({"visto": ahora, "proyectos": list(PROYECTOS),
                                            "tickets": tickets}).encode())
        return list(tickets.values()), False


def entregas(consulta: str, hoy: Optional[dt.date] = None) -> dict:
    """ARQ-324: datos de /ritmo-entregas.json. ValueError si la consulta no es válida."""
    q = dict(urllib.parse.parse_qsl(consulta))
    ahora = dt.datetime.now(ritmo_entregas.ZONA)
    hasta = dt.date.fromisoformat(q["hasta"]) if "hasta" in q else (hoy or ahora.date())
    agrupacion = q.get("agrupacion", "dia")
    if "desde" in q:
        desde = dt.date.fromisoformat(q["desde"])
    elif "ultimos" in q:  # ARQ-325: el rango de la vista lo decide el servidor
        desde = ritmo_entregas.inicio_ultimos(hasta, agrupacion)
    else:
        desde = hasta - dt.timedelta(days=29)
    ritmo_entregas.validar_intervalo(desde, hasta, agrupacion)
    tickets, viejo = tickets_entregas()
    registros, integro = leer_consumo_seguro(CONSUMO)
    try:
        eventos = parsear_log(LOG.read_text(errors="replace"))
    except OSError:
        eventos = []
    datos = ritmo_entregas.agregar(
        tickets, registros, eventos, hitos.leer_hitos_propios(RAIZ / "config" / "hitos.json"),
        desde, hasta, agrupacion, list(PROYECTOS), config_proyecto.cargar().sitio)
    return {**datos, "desactualizado": viejo, "consumo_integro": integro,
            "tramos": ritmo_entregas.mismo_tramo(tickets, ahora, list(PROYECTOS))}


HOSTS_LOCALES = {"127.0.0.1", "localhost"}


def peticion_local_valida(ip_cliente: str, host: str, cabecera: str) -> bool:
    """Reinicio solo desde esta máquina: IP de loopback, Host local y cabecera propia.

    La cabecera personalizada obliga a un preflight CORS que este servidor nunca concede, así que
    una web externa abierta en el navegador no puede lanzar el POST (CSRF / DNS rebinding).
    """
    return ip_cliente == "127.0.0.1" and host.rsplit(":", 1)[0] in HOSTS_LOCALES and cabecera == "1"


def pasada_en_curso(ruta: Optional[Path] = None) -> bool:
    """True si el cerrojo del despachador está tomado (hay una pasada en curso). Lo suelta enseguida."""
    ruta = CERROJO if ruta is None else ruta
    try:
        f = open(ruta, "a")
    except OSError:
        return False
    try:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(f, fcntl.LOCK_UN)
        return False
    finally:
        f.close()


def motivo_pausa(ahora: Optional[dt.datetime] = None) -> str:
    """Motivo de pausa activa (manual, límite de uso o fuera de franja); cadena vacía si no hay."""
    ahora = ahora or dt.datetime.now()
    try:
        import horarios
        m = horarios.pausa_manual(PAUSA_MANUAL, ahora)
        if m:
            return f"pausa manual hasta {m:%H:%M}"
        lim = leer_limite(ahora=ahora)
        if lim:
            return f"límite de uso hasta {lim['reinicio'][11:16]}"
        import config_despachador
        cfg = config_despachador.cargar(CONFIG_DESPACHADOR if CONFIG_DESPACHADOR.exists() else None, os.environ,
                                       ritmo=motor_cola.LOGS / "ritmo.json")
        if not horarios.en_franja(ahora.astimezone(), cfg.franjas):
            return "fuera de franja"
    except Exception:  # noqa: BLE001 - el aviso es informativo; nunca debe impedir despertar
        return ""
    return ""


def despertar(ejecutar=subprocess.run, cerrojo: Optional[Path] = None, uid: Optional[int] = None,
              pausa=None) -> tuple:
    """(estado HTTP, cuerpo). Sin -k: nunca mata una pasada en curso."""
    if pasada_en_curso(cerrojo):
        return 409, {"estado": "en_curso"}
    argv = ["launchctl", "kickstart", f"gui/{os.getuid() if uid is None else uid}/{SERVICIO}"]
    try:
        r = ejecutar(argv, capture_output=True, text=True, timeout=15)
        ok, err = r.returncode == 0, (r.stderr or r.stdout or "")
    except (OSError, subprocess.SubprocessError) as e:
        ok, err = False, str(e)
    if not ok:
        return 503, {"estado": "apagado", "detalle": err.strip()[:200]}
    cuerpo = {"estado": "lanzado"}
    motivo = (motivo_pausa if pausa is None else pausa)()
    if motivo:
        cuerpo["pausa"] = motivo
        cuerpo["aviso"] = f"Despertado, pero está en pausa ({motivo}): la pasada terminará sin coger ticket"
    return 202, cuerpo


HORAS_PAUSA = (1, 3, 6, 12, 24)  # ARQ-67: duraciones fijas; la página no manda comandos libres


def pausa_manual(accion: str, horas: int = 3, ejecutar=subprocess.run) -> tuple:
    """(estado HTTP, cuerpo). Solo ejecuta `despachador.py --pausar N` o `--reanudar` con argv fijo."""
    if accion == "pausar":
        if isinstance(horas, bool) or horas not in HORAS_PAUSA:
            return 400, {"estado": "horas_no_validas"}
        # El argumento sale de una lista fija, no de la petición (CodeQL no ve la validación de arriba)
        texto = next(t for t in ("1", "3", "6", "12", "24") if int(t) == horas)
        argv = [sys.executable, str(RAIZ / "scripts" / "despachador.py"), "--pausar", texto]
    elif accion == "reanudar":
        argv = [sys.executable, str(RAIZ / "scripts" / "despachador.py"), "--reanudar"]
    else:
        return 400, {"estado": "accion_no_valida"}
    try:
        r = ejecutar(argv, capture_output=True, text=True, timeout=30)
        ok, err = r.returncode == 0, (r.stderr or r.stdout or "")
    except (OSError, subprocess.SubprocessError) as e:
        ok, err = False, str(e)
    if not ok:
        return 502, {"estado": "error", "detalle": err.strip()[:200]}
    return 200, {"estado": "en_pausa" if accion == "pausar" else "reanudado"}


def nitro_restante(ruta: Optional[Path] = None, ahora: Optional[float] = None) -> Optional[int]:
    """Consulta la señal sin borrarla. None indica Nitro sin caducidad."""
    import despachador as d
    try:
        return d.nitro_restante(ruta or NITRO, ahora, config_path=CONFIG_DESPACHADOR, limpiar=False)
    except d.config_despachador.ErrorConfig:
        return 0


def aviso_nitro(config_path: Optional[Path] = None) -> Optional[str]:
    """Texto de la confirmación de Nitro según la configuración; None si no se puede leer (ARQ-372)."""
    d = motor_cola
    try:
        c = d.config_despachador.cargar(config_path or CONFIG_DESPACHADOR, {}, ritmo=d.LOGS / "ritmo.json")
    except (d.config_despachador.ErrorConfig, OSError, ValueError):
        return None
    if c.nitro_horas is None:
        caducidad = "No caduca: seguirá activo hasta que lo desactives."
    else:
        horas, minutos = divmod(max(1, round(c.nitro_horas * 60)), 60)
        duracion = " ".join(f"{n} {u}" for n, u in ((horas, "h"), (minutos, "min")) if n)
        caducidad = f"Se apaga solo {'a los' if not horas else 'a la' if horas == 1 else 'a las'} {duracion}."
    topes = [f"{c.tope_diario_total} tickets al día en total"] if c.tope_diario_total is not None else []
    topes += [f"{n} al día en {p}" for p, n in c.tope_diario_por_proyecto.items() if n is not None]
    ignora = ["el presupuesto de ritmo (día, ventana de 5 h y semana)",
              f"la reserva de cuota de Claude (sesión {c.reserva_sesion_pct:g} %, semana {c.reserva_pct:g} %)",
              f"la reserva de Codex (5 h {c.reserva_codex_sesion_pct:g} %, semana {c.reserva_codex_semana_pct:g} %)",
              "el descanso entre tickets y tras fallo", "con Claude, el corte por fallos seguidos"]
    if topes:
        ignora.append(f"el tope diario de tickets ({', '.join(topes)})")
    vigente = ["el tope de gasto por ticket", "la pausa por límite real de uso", "la pausa manual", "las franjas horarias",
               "el enfoque y los pesos por proyecto",
               "las ventanas de Codex al 100 %", "el corte por fallos seguidos con opencode o Codex",
               "el freno por fallos del motor", "los bloqueos y dependencias", "la puerta de riesgo y el CI"]
    if c.max_pr_abiertos is not None:
        vigente.append(f"el máximo de {c.max_pr_abiertos} PR abiertos")
    if c.pausa_sesion_interactiva:
        vigente.append("la pausa por sesión interactiva")
    return (f"Modo Nitro. {caducidad}\n\nSe ignoran: {'; '.join(ignora)}.\n\n"
            f"Siguen vigentes: {'; '.join(vigente)}.\n\n¿Activarlo?")


def cambiar_nitro(activo: bool, ruta: Optional[Path] = None) -> None:
    """Crea o borra el fichero señal del Modo Nitro."""
    ruta = NITRO if ruta is None else ruta
    if activo:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.touch()
    else:
        ruta.unlink(missing_ok=True)


def leer_motor(ruta: Optional[Path] = None) -> str:
    """Motor que usará el despachador según logs/motor: claude, opencode o «invalido».

    El DESPACHADOR_MOTOR del entorno de la oficina no se mira: no es el del despachador.
    """
    ruta = MOTOR if ruta is None else ruta
    try:
        motor = ruta.read_text().strip().lower()
    except OSError:
        return "claude"
    if not motor:
        return "claude"
    return motor if motor in (*MOTORES, "auto") else "invalido"


def leer_motor_trabajando(ruta: Optional[Path] = None) -> Optional[str]:
    """Motor real del ticket en curso (lo escribe el despachador)."""
    try:
        motor = (ruta or MOTOR.with_name("motor-trabajando")).read_text().strip()
    except OSError:
        return None
    return motor if motor in MOTORES else None


def cambiar_veto_claude(activo: bool, ruta: Optional[Path] = None) -> None:
    ruta = VETO_CLAUDE if ruta is None else ruta
    if not activo:
        ruta.unlink(missing_ok=True)
        return
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.touch()


def cambiar_motor(motor, ruta: Optional[Path] = None) -> None:
    """Escribe (opencode) o borra (claude) logs/motor. Solo valores de la lista blanca."""
    if not isinstance(motor, str) or motor not in (*MOTORES, "auto"):
        raise ValueError(f"motor desconocido: {motor!r}")
    ruta = MOTOR if ruta is None else ruta
    if motor == "claude":  # es el defecto: sin fichero
        ruta.unlink(missing_ok=True)
        return
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(motor + "\n")
    os.replace(tmp, ruta)  # atómico: el despachador nunca lee un fichero a medias


def claves_proyectos() -> list[str]:
    """Las que puede atender el despachador: config/proyecto.json y, al final, las añadidas en esta máquina."""
    return list(motor_cola.TODOS_LOS_PROYECTOS)


def claves_locales() -> list[str]:
    """ARQ-352: las de logs/proyectos-locales.json."""
    return [k for k, p in motor_cola.TODOS_LOS_PROYECTOS.items() if getattr(p, "local", False)]


def locales_sin_marcar() -> set[str]:
    return set(claves_locales()) - set(leer_proyectos()["activos"])


def leer_proyectos(ruta: Optional[Path] = None) -> dict:
    """Selección de logs/proyectos: {"disponibles": [...], "activos": [...], "origen": ..., "valido": bool}.

    El DESPACHADOR_PROYECTOS del entorno de la oficina no se mira: no es el del despachador.
    """
    ruta = PROYECTOS_FICHERO if ruta is None else ruta
    todos, locales = claves_proyectos(), claves_locales()
    res = {"disponibles": todos, "activos": [c for c in todos if c not in locales], "locales": locales,
           "aviso": motor_cola.AVISO_LOCALES, "origen": "todos", "valido": True}
    try:
        texto = ruta.read_text()
    except (OSError, UnicodeDecodeError):
        return res
    pedidos = [c.strip().upper() for c in texto.replace(",", "\n").splitlines() if c.strip()]
    if not pedidos:
        return res
    if any(c not in todos for c in pedidos):
        return {**res, "valido": False}  # el despachador avisará y atenderá todos
    return {**res, "activos": list(dict.fromkeys(pedidos)), "origen": "logs/proyectos"}


def cambiar_proyectos(proyectos, ruta: Optional[Path] = None) -> list[str]:
    """Escribe logs/proyectos; lista vacía, «todos» o exactamente los versionados lo borran. Un proyecto local solo
    se atiende si el fichero lo nombra, así que marcarlos todos también se escribe (ARQ-352)."""
    todos = claves_proyectos()
    versionados = [c for c in todos if c not in claves_locales()]
    if proyectos == "todos":
        proyectos = []
    if not isinstance(proyectos, list) or not all(isinstance(c, str) for c in proyectos):
        raise ValueError("proyectos debe ser una lista de claves")
    claves = list(dict.fromkeys(c.strip().upper() for c in proyectos if c.strip()))
    if len(claves) > len(todos) or any(c not in todos for c in claves):
        raise ValueError("proyecto desconocido")
    ruta = PROYECTOS_FICHERO if ruta is None else ruta
    if not claves or set(claves) == set(versionados):  # el defecto: sin fichero
        ruta.unlink(missing_ok=True)
        return versionados
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text("\n".join(claves) + "\n")
    os.replace(tmp, ruta)
    return claves


def leer_enfoque(ruta: Optional[Path] = None) -> dict:
    """Enfoque por departamento: {"disponibles", "activos" ([] = todos), "origen": «logs/enfoque»|«config»}."""
    ruta = ENFOQUE_FICHERO if ruta is None else ruta
    try:
        cfg = tuple(json.loads((RAIZ / "config" / "despachador.json").read_text()).get("enfoque") or ())
    except (OSError, ValueError, AttributeError):
        cfg = ()
    activos, origen = list(cfg), "config"
    try:
        etiquetas = [e.strip().lower() for e in ruta.read_text().replace(",", "\n").splitlines() if e.strip()]
    except (OSError, UnicodeDecodeError):
        etiquetas = []
    if etiquetas:
        activos, origen = ([] if etiquetas == ["todos"] else list(dict.fromkeys(etiquetas))), "logs/enfoque"
    return {"disponibles": list(dict.fromkeys([*DEPARTAMENTOS, *activos])), "activos": activos, "origen": origen}


def cambiar_enfoque(enfoque, ruta: Optional[Path] = None) -> list[str]:
    """Escribe logs/enfoque («todos» si la lista va vacía: así pisa también lo que diga la config)."""
    if not isinstance(enfoque, list) or not all(isinstance(e, str) for e in enfoque):
        raise ValueError("enfoque debe ser una lista de etiquetas")
    etiquetas = list(dict.fromkeys(e.strip().lower() for e in enfoque if e.strip()))
    if len(etiquetas) > len(DEPARTAMENTOS) or any(e not in DEPARTAMENTOS for e in etiquetas):
        raise ValueError("departamento desconocido")
    ruta = ENFOQUE_FICHERO if ruta is None else ruta
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text("\n".join(etiquetas or ["todos"]) + "\n")
    os.replace(tmp, ruta)
    return etiquetas


DIAS_ES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def _franjas_config(logs: Optional[Path] = None, config: Optional[Path] = None) -> dict:
    """Franjas efectivas para mostrar; un fichero roto no rompe la página."""
    try:
        franjas = json.loads((config or CONFIG_DESPACHADOR).read_text()).get("franjas") or {}
    except (OSError, ValueError, AttributeError):
        franjas = {}
    try:
        local = json.loads(((logs or motor_cola.LOGS) / "ritmo.json").read_text())
        if "franjas_permitidas" in local:
            franjas = {**franjas, "permitidas": local["franjas_permitidas"]}
    except (OSError, ValueError, TypeError):
        pass
    return franjas


def proxima_apertura(ahora: dt.datetime, franjas: dict) -> str:
    """ARQ-69: «el lunes a las 09:00» (o «hoy a las …») para la siguiente hora en franja; "" si no hay."""
    import horarios
    ini = ahora.astimezone(horarios.ZONA).replace(second=0, microsecond=0)
    for i in range(1, 8 * 24 * 60 + 1):
        t = ini + dt.timedelta(minutes=i)
        if horarios.en_franja(t, franjas):
            cuando = "hoy" if t.date() == ini.date() else "mañana" if (t.date() - ini.date()).days == 1 \
                else "el " + DIAS_ES[t.weekday()]
            return f"{cuando} a las {t:%H:%M}"
    return ""


def leer_franjas(ahora: Optional[dt.datetime] = None) -> dict:
    """{"permitidas": [...], "fuera": bool, "vuelve": texto}; solo informativo, nunca lanza."""
    ahora = ahora or dt.datetime.now().astimezone()
    franjas = _franjas_config()
    perm = franjas.get("permitidas") if isinstance(franjas.get("permitidas"), list) else []
    res = {"permitidas": perm, "fuera": False, "vuelve": ""}
    try:
        import horarios
        if not horarios.en_franja(ahora, franjas):
            res.update(fuera=True, vuelve=proxima_apertura(ahora, franjas))
    except Exception:  # noqa: BLE001 - config rota: sin escena
        pass
    return res


INTERVALOS = (5, 10, 15, 30, 60)  # minutos
DESCANSOS = (0, 15, 30, 60, 120, 240)
MAX_FRANJAS = 20
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{SERVICIO}.plist"
_cerrojo_ritmo = threading.Lock()


class Ocupado(RuntimeError):
    """Hay una pasada en curso: no se puede recargar launchd."""


def leer_intervalo(logs: Optional[Path] = None) -> int:
    """Segundos entre pasadas según logs/intervalo (lo mismo que usa despachador-control.sh)."""
    try:
        minutos = int(((logs or motor_cola.LOGS) / "intervalo").read_text().strip())
    except (OSError, ValueError):
        return INTERVALO
    return minutos * 60 if minutos > 0 else INTERVALO


def leer_ritmo_actual(logs: Optional[Path] = None, config: Optional[Path] = None) -> dict:
    logs = logs or motor_cola.LOGS
    descanso = 0
    for ruta in (config or CONFIG_DESPACHADOR, logs / "ritmo.json"):
        try:
            descanso = json.loads(ruta.read_text()).get("descanso_minutos", descanso)
        except (OSError, ValueError, AttributeError):
            pass
    return {"intervalo_minutos": leer_intervalo(logs) // 60, "descanso_minutos": descanso}


def _validar_ritmo(datos, logs: Path, config: Path) -> dict:
    import config_despachador
    import horarios
    claves = ("intervalo_minutos", "descanso_minutos", "permitidas")
    if not isinstance(datos, dict) or not datos or set(datos) - set(claves):
        raise ValueError("indica solo intervalo, descanso o franjas")
    for clave, opciones in (("intervalo_minutos", INTERVALOS), ("descanso_minutos", DESCANSOS)):
        if clave in datos and (type(datos[clave]) is not int or datos[clave] not in opciones):
            raise ValueError(f"{clave}: elige entre {', '.join(map(str, opciones))}")
    if "permitidas" in datos:
        perm = datos["permitidas"]
        if not isinstance(perm, list) or len(perm) > MAX_FRANJAS:
            raise ValueError(f"las franjas son una lista de {MAX_FRANJAS} como máximo")
        for f in perm:
            if not isinstance(f, dict) or set(f) != {"dias", "desde", "hasta"} or not f["dias"]:
                raise ValueError("cada franja necesita días, desde y hasta")
            if f["desde"] == f["hasta"]:
                raise ValueError("«desde» y «hasta» no pueden ser iguales")
        config_despachador._franjas({"permitidas": perm}, "franjas")
        franjas = {**_franjas_config(logs, config), "permitidas": perm}
        ahora = dt.datetime.now().astimezone()
        if not horarios.en_franja(ahora, franjas) and not proxima_apertura(ahora, franjas):
            raise ValueError("con esas franjas el despachador no abriría en los próximos 7 días")
    config_despachador.leer_ritmo(logs / "ritmo.json")  # un fichero roto no se pisa a ciegas
    return datos


def previa_ritmo(datos, logs: Optional[Path] = None, config: Optional[Path] = None) -> dict:
    """Valida y describe el efecto sin escribir nada."""
    logs, config = logs or motor_cola.LOGS, config or CONFIG_DESPACHADOR
    datos = _validar_ritmo(datos, logs, config)
    resumen, vigencia = [], []
    if "intervalo_minutos" in datos:
        n = datos["intervalo_minutos"]
        resumen.append(f"Buscará trabajo cada {n} minutos (hasta {24 * 60 // n} pasadas al día).")
        vigencia.append("Intervalo: al guardar si el despachador está encendido; si no, al encenderlo.")
    if "descanso_minutos" in datos:
        n = datos["descanso_minutos"]
        nitro = nitro_restante(logs / "nitro") != 0
        if n and (nitro or leer_motor(logs / "motor") == "opencode"):
            modo = "el Modo Nitro" if nitro else "el motor opencode"
            resumen.append(f"El descanso de {n} minutos entre tickets no se aplicará mientras siga activo "
                           f"{modo}; solo frena con el motor Claude sin Nitro.")
        else:
            resumen.append(f"Descansará {n} minutos entre tickets." if n else "No descansará entre tickets.")
    if "permitidas" in datos:
        tramos = [f"{', '.join(f['dias'])} de {f['desde']} a {f['hasta']}" for f in datos["permitidas"]]
        resumen.append("Trabajará solo en: " + "; ".join(tramos) + " (hora de Madrid)."
                       if tramos else "Podrá trabajar a cualquier hora.")
        if _franjas_config(logs, config).get("prohibidas"):
            resumen.append("Las franjas prohibidas de la configuración se siguen respetando.")
    if "descanso_minutos" in datos or "permitidas" in datos:
        vigencia.append("Descanso y franjas: desde la siguiente pasada, cuando la versión del "
                        "despachador en ejecución incluya estos ajustes.")
    return {"resumen": resumen, "vigencia": vigencia}


def _escribir_atomico(ruta: Path, contenido: bytes) -> None:
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_bytes(contenido)
    os.replace(tmp, ruta)


def _recargar(segundos: int, plist: Path, ejecutar, uid: int) -> None:
    """Cambia StartInterval y recarga si estaba cargado; si falla, deja el plist como estaba."""
    def launchctl(*args):
        try:
            return ejecutar(["launchctl", *args], capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError) as e:
            return subprocess.CompletedProcess(args, 1, "", str(e))

    estado = launchctl("print", f"gui/{uid}/{SERVICIO}")
    cargado = estado.returncode == 0
    if cargado and re.search(r"state = running", estado.stdout or ""):
        raise Ocupado("hay una pasada en curso; inténtalo cuando termine")
    if not plist.exists():
        if cargado:
            raise RuntimeError("no se encuentra el plist instalado")
        return  # «encender» lo creará con logs/intervalo
    try:
        anterior = plist.read_bytes()
        datos = plistlib.loads(anterior)
        datos["StartInterval"] = segundos
        _escribir_atomico(plist, plistlib.dumps(datos))
    except (OSError, ValueError, TypeError, ExpatError) as e:
        raise RuntimeError("no se pudo actualizar el plist") from e
    if not cargado:
        return
    launchctl("bootout", f"gui/{uid}/{SERVICIO}")
    if launchctl("bootstrap", f"gui/{uid}", str(plist)).returncode == 0:
        return
    _escribir_atomico(plist, anterior)
    if launchctl("bootstrap", f"gui/{uid}", str(plist)).returncode == 0:
        raise RuntimeError("launchd rechazó el cambio; se mantiene el intervalo anterior")
    raise RuntimeError("launchd no recargó el despachador: ejecuta «despachador-control.sh encender»")


def guardar_ritmo(datos, logs: Optional[Path] = None, config: Optional[Path] = None,
                  plist: Optional[Path] = None, ejecutar=subprocess.run, uid: Optional[int] = None) -> dict:
    logs, config = logs or motor_cola.LOGS, config or CONFIG_DESPACHADOR
    with _cerrojo_ritmo:
        respuesta = previa_ritmo(datos, logs, config)
        logs.mkdir(parents=True, exist_ok=True)
        minutos = datos.get("intervalo_minutos")
        if minutos is not None and minutos * 60 != leer_intervalo(logs):
            # el cerrojo se mantiene durante la recarga para que no empiece otra pasada
            with open(logs / "despachador.lock", "a") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as e:
                    raise Ocupado("hay una pasada en curso; inténtalo cuando termine") from e
                _recargar(minutos * 60, plist or PLIST, ejecutar, os.getuid() if uid is None else uid)
                _escribir_atomico(logs / "intervalo", f"{minutos}\n".encode())
        local = {("franjas_permitidas" if k == "permitidas" else k): v
                 for k, v in datos.items() if k != "intervalo_minutos"}
        if local:
            import config_despachador
            local = {**config_despachador.leer_ritmo(logs / "ritmo.json"), **local}
            _escribir_atomico(logs / "ritmo.json", (json.dumps(local, indent=2) + "\n").encode())
    return respuesta


def ollama_responde(abrir=urllib.request.urlopen) -> bool:
    try:
        with abrir(OLLAMA_URL, timeout=1) as r:
            return 200 <= r.status < 300
    except Exception:  # noqa: BLE001 - cualquier fallo es «no responde»
        return False


_cache_ollama: dict = {"t": 0.0, "ok": False}


def ollama_cacheado() -> bool:
    """ollama_responde() como mucho cada 30 s, para que el sondeo de la web no espere en cada petición."""
    if time.time() - _cache_ollama["t"] > 30:
        _cache_ollama.update(t=time.time(), ok=ollama_responde())
    return _cache_ollama["ok"]


_cache_codex: dict = {"t": 0.0, "diagnostico": None}
_cache_codex_lock = threading.Lock()


def diagnostico_codex_cacheado():
    """Preflight de Codex sin turno, limitado a una comprobación cada 30 segundos."""
    with _cache_codex_lock:
        if time.monotonic() - _cache_codex["t"] > 30 or _cache_codex["diagnostico"] is None:
            contrato = motor_cola.contrato_motores
            adaptador = motor_cola.ADAPTADORES_EJECUCION.get("codex-app-server")
            try:
                if adaptador is None:
                    diagnostico = contrato.DiagnosticoMotor(False, "adaptador Codex no registrado")
                else:
                    diagnostico = adaptador.diagnosticar()
                    contrato.preflight("codex", diagnostico=diagnostico)
            except Exception as exc:  # noqa: BLE001 - cualquier error de preflight bloquea Codex
                diagnostico = contrato.DiagnosticoMotor(False, str(exc))
            _cache_codex.update(t=time.monotonic(), diagnostico=diagnostico)
    return _cache_codex["diagnostico"]


def _porcentaje(v) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100:
        return None
    return round(float(v), 1)


def guardar_cuota(datos: dict, ruta: Optional[Path] = None, ahora: Optional[dt.datetime] = None,
                  origen: str = "manual") -> dict:
    """Guarda el % de /usage (sesión y/o semana). Lanza ValueError si el dato no es válido.

    Solo se guarda lo que da el usuario o la línea de estado de Claude Code, con su fecha y origen;
    nunca se calcula ni se infiere.
    """
    ruta = CUOTA if ruta is None else ruta
    if not isinstance(datos, dict):
        raise ValueError
    cuota = {}
    for clave in ("sesion", "semana"):
        if clave in datos:
            valor = _porcentaje(datos[clave])
            if valor is None:
                raise ValueError
            cuota[clave] = valor
            texto = datos.get(f"reinicio_{clave}", "")
            cuota[f"reinicio_{clave}"] = texto.strip()[:40] if isinstance(texto, str) else ""
            ts = datos.get(f"reinicio_{clave}_ts")
            if isinstance(ts, (int, float)) and not isinstance(ts, bool) and ts > 0:
                cuota[f"reinicio_{clave}_ts"] = int(ts)  # ARQ-142: fecha exacta del reinicio (epoch)
    if not cuota:
        raise ValueError
    # ARQ-236: el último reinicio de sesión sobrevive a las reescrituras sin dato de sesión
    ultimo = cuota.get("reinicio_sesion_ts") if origen == "claude-code" else None
    if ultimo is None:
        ultimo = _reinicio_sesion_guardado(ruta)
    if ultimo is not None:
        cuota["ultimo_reinicio_sesion_ts"] = ultimo
    cuota.update(anotado=(ahora or dt.datetime.now()).isoformat(timespec="seconds"), origen=origen)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(cuota, ensure_ascii=False))
    return cuota


def _reinicio_sesion_guardado(ruta: Path) -> Optional[int]:
    """El reinicio de sesión de Claude Code que ya constaba en el fichero, o None."""
    previo = leer_cuota(ruta) or {}
    ts = previo.get("reinicio_sesion_ts") if previo.get("origen") == "claude-code" else None
    ts = ts or previo.get("ultimo_reinicio_sesion_ts")
    return ts if isinstance(ts, int) and not isinstance(ts, bool) and ts > 0 else None


def leer_cuota(ruta: Optional[Path] = None) -> Optional[dict]:
    """La última cuota anotada, o None si no hay o el fichero no es válido."""
    ruta = CUOTA if ruta is None else ruta
    try:
        c = json.loads(ruta.read_text())
    except (OSError, ValueError):
        return None
    return c if isinstance(c, dict) and "anotado" in c else None


def cambiar_hoy(datos: dict, ahora: Optional[dt.datetime] = None,
                ruta_hoy: Optional[Path] = None, ruta_sin_tope: Optional[Path] = None) -> dict:
    """ARQ-143. {"accion": "reiniciar"}: el contador de hoy cuenta desde ahora (no borra registros).
    {"ignorar": bool}: no aplicar (o volver a aplicar) el tope diario. ValueError si no es ninguna."""
    ruta_hoy = HOY_DESDE if ruta_hoy is None else ruta_hoy
    ruta_sin_tope = SIN_TOPE_DIA if ruta_sin_tope is None else ruta_sin_tope
    if not isinstance(datos, dict):
        raise ValueError
    if datos.get("accion") == "reiniciar" and "ignorar" not in datos:
        ruta_hoy.parent.mkdir(parents=True, exist_ok=True)
        ruta_hoy.write_text((ahora or dt.datetime.now()).isoformat(timespec="seconds"))
    elif isinstance(datos.get("ignorar"), bool) and "accion" not in datos:
        if datos["ignorar"]:
            ruta_sin_tope.parent.mkdir(parents=True, exist_ok=True)
            ruta_sin_tope.touch()
        else:
            ruta_sin_tope.unlink(missing_ok=True)
    else:
        raise ValueError
    _cache["t"] = 0.0  # que el panel muestre ya el contador nuevo
    return {"hoy_desde": leer_hoy_desde(ruta_hoy), "sin_tope_diario": ruta_sin_tope.exists()}


def leer_hoy_desde(ruta: Optional[Path] = None) -> str:
    """Hora (ISO) del último «Reiniciar hoy» de hoy, o cadena vacía."""
    ruta = HOY_DESDE if ruta is None else ruta
    try:
        t = dt.datetime.fromisoformat(ruta.read_text().strip())
    except (OSError, ValueError):
        return ""
    return t.isoformat(timespec="seconds") if t.date() == dt.datetime.now().date() else ""


def leer_latido(ruta: Optional[Path] = None, ahora: Optional[dt.datetime] = None,
                trabajando: bool = False) -> Optional[dict]:
    """ARQ-163: latido del despachador con sus avisos: «error» si la última pasada falló,
    «viejo» si hace más de 25 min y no hay agente trabajando."""
    ruta = LATIDO if ruta is None else ruta
    ahora = ahora or dt.datetime.now()
    try:
        c = json.loads(ruta.read_text())
        fin = dt.datetime.fromisoformat(c["fin"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not isinstance(c, dict):
        return None
    viejo = (ahora - fin) > dt.timedelta(minutes=25) and not trabajando
    return {"fin": fin.isoformat(timespec="seconds"), "resultado": c.get("resultado"),
            "motivo": str(c.get("motivo") or "")[:300], "ticket": c.get("ticket") or "",
            "error": c.get("resultado") == "error", "viejo": viejo, "motor": c.get("motor")}


CONSUMO = RAIZ / "logs" / "consumo.jsonl"


def _respaldado(c: dict, consumo: Path) -> bool:
    """ARQ-158: hay en consumo.jsonl una ejecución real del ticket cercana a «detectado»."""
    try:
        det = dt.datetime.fromisoformat(c["detectado"])
        clave = str(c["ticket"])
        lineas = consumo.read_text().splitlines()
    except (OSError, ValueError, KeyError, TypeError):
        return False
    for linea in lineas:
        try:
            r = json.loads(linea)
            ini = dt.datetime.fromisoformat(r["inicio"])
        except (ValueError, KeyError, TypeError):
            continue
        if isinstance(r, dict) and r.get("clave") == clave and dt.timedelta(minutes=-10) <= det - ini <= dt.timedelta(hours=12):
            return True
    return False


def leer_limite(ruta: Optional[Path] = None, ahora: Optional[dt.datetime] = None,
                consumo: Optional[Path] = None) -> Optional[dict]:
    """El límite de uso alcanzado (5 h o semana) mientras no llegue su reinicio; None si no hay o ya pasó.

    Un límite de tipo «desconocido» solo se da por bueno si una ejecución real de consumo.jsonl lo respalda."""
    ruta = LIMITE_USO if ruta is None else ruta
    ahora = ahora or dt.datetime.now()
    try:
        c = json.loads(ruta.read_text())
        fin = dt.datetime.fromisoformat(c.get("reinicio") or c["hasta"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not isinstance(c, dict) or ahora >= fin or c.get("tipo") not in ("5h", "semana", "desconocido"):
        return None
    if c["tipo"] == "desconocido" and not _respaldado(c, CONSUMO if consumo is None else consumo):
        print("Aviso: limite.json «desconocido» sin ejecución real que lo respalde; se ignora.", file=sys.stderr)
        return None
    return {"tipo": c["tipo"], "detectado": c.get("detectado"), "reinicio": fin.isoformat(timespec="seconds"),
            "origen": "limite"}


def reiniciar() -> None:
    """Sustituye el proceso por una copia nueva con los mismos argumentos (mismo puerto).

    Los sockets de Python no se heredan en exec, así que el puerto queda libre para la copia.
    """
    os.execv(sys.executable, [sys.executable] + sys.argv)


def reiniciar_al_acabar() -> None:
    """Espera a la acción en curso, si la hay, y reinicia sin dejar que empiece otra."""
    with acciones_oficina.sin_acciones("la Oficina se está reiniciando"):
        time.sleep(0.3)  # deja salir la respuesta de la acción que acaba de terminar
        reiniciar()


class Servidor(ThreadingHTTPServer):
    """La página pide unos 20 ficheros a la vez; con la cola de 5 por defecto se cortan conexiones."""
    request_queue_size = 128

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            super().handle_error(request, client_address)


class Manejador(BaseHTTPRequestHandler):
    def end_headers(self):
        self.send_header("X-Frame-Options", "DENY")
        super().end_headers()

    def do_POST(self):  # noqa: N802
        ruta = self.path.split("?")[0]
        if ruta not in ("/reiniciar", "/nitro", "/motor", "/veto-claude", "/proyectos", "/proyectos/alta", "/enfoque", "/ritmo", "/ritmo/previa", "/cuota", "/hoy", "/talla", "/fusionar", "/cambios", "/rechazar", "/reintentar", "/relanzar", "/spec", "/decidir", "/despertar", "/pausar", "/reanudar"):
            self.send_error(404)
            return
        if not peticion_local_valida(self.client_address[0], self.headers.get("Host", ""),
                                     self.headers.get("X-Oficina", "")):
            self.send_error(403)
            return
        if ruta == "/nitro":
            self._nitro()
            return
        if ruta == "/motor":
            self._motor()
            return
        if ruta == "/veto-claude":
            self._veto_claude()
            return
        if ruta == "/proyectos":
            self._proyectos()
            return
        if ruta == "/proyectos/alta":
            self._alta_proyecto()
            return
        if ruta == "/enfoque":
            self._enfoque()
            return
        if ruta in ("/ritmo", "/ritmo/previa"):
            self._ritmo(ruta == "/ritmo")
            return
        if ruta == "/cuota":
            self._cuota()
            return
        if ruta == "/hoy":
            self._hoy()
            return
        if ruta == "/talla":
            self._talla()
            return
        if ruta in ("/fusionar", "/cambios", "/rechazar"):
            self._accion_pr(ruta[1:])
            return
        if ruta in ("/reintentar", "/relanzar"):
            self._accion_de_ticket(ruta[1:])
            return
        if ruta in ("/spec", "/decidir"):
            self._responder_persona(ruta)
            return
        if ruta in ("/pausar", "/reanudar"):
            horas = 3
            if ruta == "/pausar":
                try:
                    largo = int(self.headers.get("Content-Length", "0"))
                    if 0 < largo <= MAX_CUERPO:
                        horas = json.loads(self.rfile.read(largo))["horas"]
                except (ValueError, KeyError, TypeError):
                    horas = 0
            status, res = pausa_manual(ruta[1:], horas)
            cuerpo = json.dumps(res).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)
            return
        if ruta == "/despertar":
            status, res = despertar()
            cuerpo = json.dumps(res).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)
            return
        if acciones_oficina.ocupada():  # reiniciar ahora dejaría una fusión a medias
            self.send_error(409)
            return
        self.send_response(202)
        self.send_header("Content-Length", "0")
        self.end_headers()
        self.wfile.flush()
        threading.Thread(target=reiniciar_al_acabar).start()

    def _sin_marcar(self, clave: str) -> bool:
        """ARQ-352: responde 409 si el ticket es de un proyecto local sin marcar. Todas las acciones sobre un ticket
        pasan por aquí antes de preguntar, anotar o escribir. La marca se lee ahora, no al arrancar."""
        proyecto = clave.rsplit("-", 1)[0]
        if proyecto not in locales_sin_marcar():
            return False
        self._json(409, {"error": f"{proyecto} no está marcado: márcalo antes en Control"})
        return True

    def _talla(self) -> None:
        """Cuerpo {"clave": "ARQ-12", "talla": "xs|s|m|l"}; XL nunca se confirma desde aquí."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO:
                raise ValueError
            d = json.loads(self.rfile.read(largo))
            clave, talla = d["clave"], d["talla"]
            if not (isinstance(clave, str) and RE_CLAVE.fullmatch(clave)
                    and clave.split("-")[0] in PROYECTOS and talla in TALLAS_CONFIRMABLES):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            self.send_error(400)
            return
        if self._sin_marcar(clave):
            return
        try:
            confirmar_talla(clave, talla)
        except RuntimeError as e:
            self.send_error(502, str(e))
            return
        cuerpo = json.dumps({"clave": clave, "talla": talla}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _accion_pr(self, accion: str) -> None:
        """Las órdenes añaden texto y una petición idempotente al cuerpo de /fusionar."""
        orden = accion != "fusionar"
        host = self.headers.get("Host", "")
        if orden and self.headers.get("Origin", f"http://{host}") != f"http://{host}":
            self.send_error(403)
            return
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            # Hasta 12 bytes por carácter si el JSON escapa un carácter astral.
            if not 0 < largo <= MAX_CUERPO + (12 * acciones_oficina.MAX_ORDEN if orden else 0):
                raise ValueError
            d = json.loads(self.rfile.read(largo))
            campos = {"clave", "numero", "commit"}
            if orden:
                campos.update(("texto", "peticion"))
            if not isinstance(d, dict) or set(d) != campos:
                raise ValueError
            clave, numero, commit = d["clave"], d["numero"], d["commit"]
            if not (isinstance(clave, str) and re.fullmatch(r"[A-Z][A-Z0-9]{1,19}-[0-9]{1,9}", clave)
                    and clave.rsplit("-", 1)[0] in motor_cola.TODOS_LOS_PROYECTOS
                    and type(numero) is int and numero > 0
                    and isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit)):
                raise ValueError
        except ValueError:
            self.send_error(400)
            return
        if self._sin_marcar(clave):
            return
        if orden:
            if not isinstance(d["peticion"], str):
                self.send_error(400)
                return
            self._json(*acciones_oficina.pedir_orden(accion, clave, numero, commit, d["texto"], d["peticion"], ACCIONES))
            return
        status, res = acciones_oficina.fusionar(clave, numero, commit, ACCIONES)
        if status == 200:
            _prs_abiertas.update(t=0.0, claves=None)  # el PR deja de estar «a la espera» en la siguiente consulta
        cuerpo = json.dumps(res).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _accion_de_ticket(self, accion: str) -> None:
        """ARQ-341. Cuerpo {"clave": "ARQ-12"} (y "indicacion" al reintentar): un ticket por petición."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO_ACCION:
                raise ValueError
            d = json.loads(self.rfile.read(largo))
            opcionales = {"indicacion"} if accion == "reintentar" else set()
            if not isinstance(d, dict) or not {"clave"} <= set(d) <= {"clave"} | opcionales:
                raise ValueError
            clave, indicacion = d["clave"], d.get("indicacion", "")
            if not (isinstance(clave, str) and re.fullmatch(r"[A-Z][A-Z0-9]{1,19}-[0-9]{1,9}", clave)
                    and clave.rsplit("-", 1)[0] in motor_cola.TODOS_LOS_PROYECTOS
                    and isinstance(indicacion, str) and len(indicacion) <= acciones_oficina.MAX_INDICACION):
                raise ValueError
        except ValueError:
            self.send_error(400)
            return
        if self._sin_marcar(clave):
            return
        if accion == "reintentar":
            status, res = acciones_oficina.reintentar(clave, indicacion, ACCIONES, JiraOficina())
        else:
            status, res = acciones_oficina.relanzar(clave, ACCIONES, JiraOficina())
        if status == 200:
            _cache["t"] = 0  # fuerza releer Jira en el próximo estado
        cuerpo = json.dumps(res).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _json(self, status: int, res: dict) -> None:
        cuerpo = json.dumps(res).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _responder_persona(self, ruta: str) -> None:
        """ARQ-342. /spec: {"clave", "comentario", "huella"}. /decidir: {"clave", "opcion", "huella", "nota"}."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= 4 * MAX_CUERPO:  # la nota libre, ya escapada, no cabe en MAX_CUERPO
                raise ValueError
            d = json.loads(self.rfile.read(largo))
            campos = {"clave", "comentario", "huella"} if ruta == "/spec" else {"clave", "opcion", "huella", "nota"}
            if not isinstance(d, dict) or set(d) != campos:
                raise ValueError
            clave, huella = d["clave"], d["huella"]
            if not (isinstance(clave, str) and re.fullmatch(r"[A-Z][A-Z0-9]{1,19}-[0-9]{1,9}", clave)
                    and clave.rsplit("-", 1)[0] in PROYECTOS
                    and isinstance(huella, str) and re.fullmatch(r"[0-9a-f]{64}", huella)):
                raise ValueError
            if ruta == "/spec":
                if not (isinstance(d["comentario"], str) and re.fullmatch(r"[0-9]{1,20}", d["comentario"])):
                    raise ValueError
            elif not (type(d["opcion"]) is int and isinstance(d["nota"], str)
                      and len(d["nota"]) <= acciones_oficina.MAX_NOTA):
                raise ValueError
        except ValueError:
            self.send_error(400)
            return
        if self._sin_marcar(clave):
            return
        if ruta == "/spec":
            status, res = acciones_oficina.aprobar_spec(clave, d["comentario"], huella, ACCIONES, _api_jira)
        else:
            status, res = acciones_oficina.decidir(clave, d["opcion"], huella, d["nota"].strip(), ACCIONES, _api_jira)
        if status == 200:
            _cache["t"] = 0  # fuerza releer Jira en el próximo estado
        self._json(status, res)

    def _hoy(self) -> None:
        """Cuerpo {"accion": "reiniciar"} o {"ignorar": bool}; cualquier otra cosa es 400."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO:
                raise ValueError
            res = cambiar_hoy(json.loads(self.rfile.read(largo)))
        except ValueError:
            self.send_error(400)
            return
        cuerpo = json.dumps(res).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _cuota(self) -> None:
        """Cuerpo JSON {"sesion": 0-100, "semana": 0-100, "reinicio_*": texto}; otra cosa es 400."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO:
                raise ValueError
            cuota = guardar_cuota(json.loads(self.rfile.read(largo)))
        except ValueError:
            self.send_error(400)
            return
        cuerpo = json.dumps(cuota).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _nitro(self) -> None:
        """Cuerpo JSON {"activo": bool}; cualquier otra cosa es 400 (que "false" no active nada)."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO:
                raise ValueError
            datos = json.loads(self.rfile.read(largo))
            if not isinstance(datos, dict) or not isinstance(datos.get("activo"), bool):
                raise ValueError
        except ValueError:  # incluye JSON roto y UnicodeDecodeError
            self.send_error(400)
            return
        if datos["activo"] and aviso_nitro() is None:  # sin configuración no hay confirmación fiable
            self.send_error(409)
            return
        cambiar_nitro(datos["activo"])
        cuerpo = json.dumps({"nitro": datos["activo"]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _veto_claude(self) -> None:
        """ARQ-291: veto manual a Claude, cuerpo JSON {"activo": bool}."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO:
                raise ValueError
            datos = json.loads(self.rfile.read(largo))
            if not isinstance(datos, dict) or not isinstance(datos.get("activo"), bool):
                raise ValueError
        except ValueError:  # incluye JSON roto y UnicodeDecodeError
            self.send_error(400)
            return
        cambiar_veto_claude(datos["activo"])
        cuerpo = json.dumps({"veto_claude": datos["activo"]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _proyectos(self) -> None:
        """Cuerpo JSON {"proyectos": ["ARQ", ...]}; vacío o «todos» = todos. Clave desconocida: 400."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO:
                raise ValueError
            datos = json.loads(self.rfile.read(largo))
            if not isinstance(datos, dict):
                raise ValueError
            activos = cambiar_proyectos(datos.get("proyectos"))
        except (ValueError, TypeError):
            self.send_error(400)
            return
        cuerpo = json.dumps({"proyectos": activos}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _alta_proyecto(self) -> None:
        """ARQ-352. Cuerpo {"clave": "ABC", "repo": "/ruta"} y nada más. Espera al diálogo del Mac."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO_ACCION:
                raise ValueError
            d = json.loads(self.rfile.read(largo))
            if not isinstance(d, dict) or set(d) != {"clave", "repo"} or not all(isinstance(v, str) for v in d.values()):
                raise ValueError
        except ValueError:
            self.send_error(400)
            return
        status, res = alta_proyecto.alta(d["clave"], d["repo"], motor_cola.LOGS, ACCIONES, env=_entorno_jira())
        try:
            self._json(status, res)
            self.wfile.flush()
        finally:  # aunque la página ya no escuche: la configuración solo se lee al arrancar
            if status == 200:
                threading.Thread(target=reiniciar_al_acabar).start()

    def _pendiente(self, clave: str) -> None:
        """ARQ-352: qué le falta a un proyecto local. gh y Jira tardan, pero solo esperan quienes lo piden."""
        p = next((p for p in motor_cola.CONFIG_PROYECTO.proyectos if p.clave == clave and p.local), None)
        if p is None:
            self.send_error(404)
            return
        try:
            self._json(200, alta_proyecto.pendiente(p, motor_cola.JIRA, env=_entorno_jira()))
        except acciones_oficina.Rechazo as e:
            self._json(e.estado, {"error": str(e)})

    def _enfoque(self) -> None:
        """Cuerpo JSON {"enfoque": ["innovacion", ...]}; vacío = sin enfoque. Departamento desconocido: 400."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO:
                raise ValueError
            datos = json.loads(self.rfile.read(largo))
            if not isinstance(datos, dict):
                raise ValueError
            activos = cambiar_enfoque(datos.get("enfoque"))
        except (ValueError, TypeError):
            self.send_error(400)
            return
        cuerpo = json.dumps({"enfoque": activos}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _ritmo(self, guardar: bool) -> None:
        """POST /ritmo/previa y /ritmo (ARQ-197): {"resumen", "vigencia"} o {"error"}."""
        estado = 200
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO:
                raise ValueError("cuerpo no válido")
            datos = json.loads(self.rfile.read(largo))
            res = guardar_ritmo(datos) if guardar else previa_ritmo(datos)
        except Ocupado as e:
            estado, res = 409, {"error": str(e)}
        except (ValueError, TypeError) as e:
            estado, res = 400, {"error": str(e)[:200]}
        except RuntimeError as e:
            estado, res = 503, {"error": str(e)[:200]}
        except OSError:
            estado, res = 500, {"error": "no se pudo guardar el ajuste"}
        cuerpo = json.dumps(res).encode()
        self.send_response(estado)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _motor(self) -> None:
        """Selecciona un motor permitido; Codex requiere preflight disponible antes de persistir."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO:
                raise ValueError
            datos = json.loads(self.rfile.read(largo))
            if not isinstance(datos, dict) or datos.get("motor") not in (*MOTORES, "auto"):
                raise ValueError
        except (ValueError, TypeError):  # incluye JSON roto, UnicodeDecodeError y valores no hashables
            self.send_error(400)
            return
        diagnostico = None
        if datos["motor"] == "codex":
            diagnostico = diagnostico_codex_cacheado()
            if not diagnostico.disponible:
                cuerpo = json.dumps({"motor": "codex", "codex": {
                    "disponible": False, "detalle": diagnostico.detalle,
                }}).encode()
                self.send_response(503)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)
                return
        cambiar_motor(datos["motor"])
        respuesta = {"motor": datos["motor"], "ollama": ollama_cacheado()}
        if diagnostico is not None:
            respuesta["codex"] = {"disponible": True, "detalle": diagnostico.detalle}
        cuerpo = json.dumps(respuesta).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):  # noqa: N802
        hosts = self.headers.get_all("Host", [])
        if (self.client_address[0] != "127.0.0.1" or len(hosts) != 1
                or not re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?", hosts[0], re.I)):
            self.send_error(403)
            return
        ruta = self.path.split("?")[0]
        etiqueta = None
        if m := re.fullmatch(r"/spec/([A-Z][A-Z0-9]{1,19}-[0-9]{1,9})\.json", ruta):
            if m.group(1).rsplit("-", 1)[0] not in PROYECTOS:
                self.send_error(404)
                return
            try:
                self._json(200, acciones_oficina.leer_spec(m.group(1), _api_jira))
            except acciones_oficina.Rechazo as e:
                self._json(e.estado, {"error": str(e)})
            return
        if m := re.fullmatch(r"/proyectos/([A-Z][A-Z0-9]{1,19})/pendiente\.json", ruta):
            self._pendiente(m.group(1))
            return
        if ruta == "/estado.json":
            datos = estado()
            etiqueta = etiqueta_estado(datos)
            if self.headers.get("If-None-Match") == etiqueta:
                self.send_response(304)
                self.send_header("ETag", etiqueta)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
            cuerpo, tipo = json.dumps(datos).encode(), "application/json"
        elif ruta in ("/", "/index.html"):
            cuerpo, tipo = PAGINA.read_bytes(), "text/html; charset=utf-8"
        elif ruta == "/calendario.json":
            mes = (re.search(r"[?&]mes=([^&]*)", self.path) or [None, ""])[1] or dt.date.today().strftime("%Y-%m")
            if not hitos.mes_valido(mes):
                self.send_error(400)
                return
            cuerpo, tipo = json.dumps(calendario_mes(mes)).encode(), "application/json"
        elif ruta == "/ritmo-entregas.json":
            try:
                datos = entregas(urllib.parse.urlsplit(self.path).query)
            except (ValueError, OverflowError):  # fuera del calendario: 0001-01-01, 9999-12-31
                self.send_error(400)
                return
            except EntregasSinDatos:
                self.send_error(503)
                return
            cuerpo, tipo = json.dumps(datos).encode(), "application/json"
        elif ruta == "/eventos.json":
            filtros = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            cuerpo, tipo = json.dumps(eventos_legibles(filtros)).encode(), "application/json"
        elif ruta == "/factoria":
            cuerpo, tipo = factoria_html().encode(), "text/html; charset=utf-8"
        elif ruta == "/innovacion/catalogo.json":
            cuerpo, tipo = json.dumps(catalogo_innovacion()).encode(), "application/json"
        elif ruta.startswith("/innovacion/"):
            archivo = archivos_innovacion().get(ruta)
            if archivo is None:
                self.send_error(404)
                return
            fichero, tipo = archivo
            carpeta = (PAGINA.parent / "innovacion").resolve()
            if not fichero.resolve().is_relative_to(carpeta) or not fichero.is_file():
                self.send_error(404)
                return
            if tipo == "video/webm":
                self._video_innovacion(fichero)
                return
            cuerpo = fichero.read_bytes()
        elif ruta in ESTATICOS:
            cuerpo, tipo = PAGINA.with_name(ruta[1:]).read_bytes(), ESTATICOS[ruta]
        elif re.fullmatch(r"/ticket/[A-Z][A-Z0-9]+-\d+\.json", ruta):
            cuerpo, tipo = json.dumps(detalle_ticket(ruta[8:-5])).encode(), "application/json"
        elif re.fullmatch(r"/traza/[A-Z][A-Z0-9]+-\d+\.json", ruta):
            try:
                traza = traza_ticket.cargar(motor_cola.LOGS, ruta[7:-5])
            except traza_ticket.ErrorTraza:
                traza = None
            if traza is None:
                self.send_error(404)
                return
            cuerpo, tipo = json.dumps(traza).encode(), "application/json"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "no-store")
        if ruta.startswith("/innovacion/"):
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "sandbox allow-scripts allow-forms; default-src 'none'; "
                             "script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "form-action 'none'; frame-ancestors 'self'; base-uri 'none'")
        if etiqueta:
            self.send_header("ETag", etiqueta)
        self.end_headers()
        self.wfile.write(cuerpo)

    def _video_innovacion(self, fichero: Path) -> None:
        """Sirve el vídeo con rangos de bytes para los controles de reproducción."""
        with fichero.open("rb") as video:
            total = os.fstat(video.fileno()).st_size
            rango = self.headers.get("Range")
            inicio, fin = 0, total - 1
            if rango:
                limites = re.fullmatch(r"bytes=(\d{0,14})-(\d{0,14})", rango)
                if limites and limites[1]:
                    inicio = int(limites[1])
                    if limites[2]:
                        fin = min(fin, int(limites[2]))
                elif limites and limites[2] and int(limites[2]) > 0:
                    inicio = max(0, total - int(limites[2]))
                else:
                    inicio = total
                if inicio > fin:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            cantidad = fin - inicio + 1
            self.send_response(206 if rango else 200)
            self.send_header("Content-Type", "video/webm")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(cantidad))
            self.send_header("X-Content-Type-Options", "nosniff")
            if rango:
                self.send_header("Content-Range", f"bytes {inicio}-{fin}/{total}")
            self.end_headers()
            video.seek(inicio)
            while cantidad and (bloque := video.read(min(cantidad, 65_536))):
                self.wfile.write(bloque)
                cantidad -= len(bloque)

    def log_message(self, *a):  # silencio
        pass


def catalogo_innovacion() -> dict:
    """Combina las fichas locales, las del canal y las del laboratorio, de la más reciente a la más antigua."""
    carpeta = PAGINA.parent / "innovacion"
    fichas = {}
    for nombre in ("catalogo.json", "catalogo-canal.json", "catalogo-laboratorio.json"):
        ruta = carpeta / nombre
        if not ruta.is_file():
            continue
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        if datos["schema_version"] != 1:
            raise ValueError(f"Versión de catálogo no compatible: {nombre}")
        for ficha in datos["experimentos"]:
            clave = ficha["id"]
            previa = fichas.get(clave)
            if previa:
                archivos = list(dict.fromkeys(previa.get("archivos", []) + ficha.get("archivos", [])))
                ficha = {**previa, **ficha, "archivos": archivos}
            fichas[clave] = ficha
    return {"schema_version": 1, "experimentos": sorted(fichas.values(), key=lambda f: f.get("fecha", ""), reverse=True)}


def archivos_innovacion() -> dict[str, tuple[Path, str]]:
    """Construye las rutas servibles a partir del catálogo local aprobado."""
    carpeta = PAGINA.parent / "innovacion"
    html = "text/html; charset=utf-8"
    texto = "text/plain; charset=utf-8"
    tipos = {"index.html": html, "evidencia.json": "application/json", "encargo.txt": texto,
             "ajuste.txt": texto, "entrega.txt": texto, "correccion-coder.txt": texto, "pruebas.cjs": texto, "README.md": texto, "verificacion.txt": texto,
             "presentacion.md": texto, "transcripcion.txt": texto, "video.webm": "video/webm",
             "subtitulos.vtt": "text/vtt; charset=utf-8"}
    rutas = {}
    for ficha in catalogo_innovacion()["experimentos"]:
        clave = ficha["id"]
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", clave):
            continue
        for nombre in ficha.get("archivos", []):
            if nombre in tipos:
                rutas[f"/innovacion/{clave}/{nombre}"] = (carpeta / clave / nombre, tipos[nombre])
            if nombre == "index.html":
                rutas[f"/innovacion/{clave}/codigo.txt"] = (carpeta / clave / nombre, texto)
    return rutas


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--puerto", type=int, default=8765)
    a = ap.parse_args()
    print(f"Oficina en http://127.0.0.1:{a.puerto}  (Ctrl+C para salir)")
    Servidor(("127.0.0.1", a.puerto), Manejador).serve_forever()


if __name__ == "__main__":
    main()
