"""Entrada de innovación por invitación en GitHub. Se llama bajo el cerrojo del despachador."""

from __future__ import annotations

import json
import math
import os
import re
import signal
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit

from traspasos import _atomico


REPOSITORIO = "JaimeDiaz1991/factory-work-items"
REPOSITORIO_ID = 1516597379
AUTOR = "JaimeDiaz1991"
AUTOR_ID = 12547437
ETIQUETA = "innovacion-ejecutar"
MARCADOR = "<!-- arq-innovation:v1 -->"
MARCADOR_APROBACION = "<!-- arq-innovation-approval:v1 -->"
CONSULTA_EDICION = """query EdicionConfirmacion($id: ID!) {
  node(id: $id) {
    __typename
    ... on IssueComment {
      editor { login }
      lastEditedAt
    }
  }
}"""
ACTIVACION = "innovacion-github.activo"
CARPETA = "innovacion-github"
RECETAS = {"ARQ-404": ("qwen", "innovacion_qwen.py")}
TERMINALES = {"completado", "bloqueado", "revision_manual"}
ENLACES = {"pr", "ci", "demo", "oficina", "benchmark", "artefactos"}
HUELLAS = {"demo_sha256", "pruebas_sha256", "procedencia_sha256"}
MEDIDAS = {"duracion_segundos", "tokens_entrada", "tokens_salida", "coste_eur", "reintentos"}
PATRON_ID = re.compile(r"[A-Za-z0-9._:+-]{1,64}")
CREDENCIAL = re.compile(
    r"(?i)(?:api[_-]?key|token|password|secret|authorization)\s*[:=]\s*\S+|bearer\s+\S+|"
    r"\b(?:gh[pousr]_|github_pat_|sk-)[A-Z0-9_-]+"
)


class ErrorCanal(RuntimeError):
    """Fallo operativo del canal sin salida de procesos ni contenido privado."""


class ErrorPublicacion(ErrorCanal):
    """El trabajo consumió el turno y su estado todavía no está confirmado."""


def _json_objeto(json_pares):
    objeto = dict(json_pares)
    if len(objeto) != len(json_pares):
        raise ValueError("JSON con claves duplicadas")
    return objeto


@dataclass(frozen=True)
class Encargo:
    issue: int
    trabajo: str
    motor: str
    intento: int

    @property
    def marcador(self) -> str:
        return f"<!-- arq-innovation-result:v1 {self.trabajo} issue={self.issue} intento={self.intento} -->"


def _autor_autorizado(datos: dict) -> bool:
    autor = datos.get("user") or {}
    return autor.get("id") == AUTOR_ID and autor.get("login") == AUTOR


def _encargo_json(payload: str, numero: int) -> Encargo | None:
    try:
        contrato = json.loads(payload, object_pairs_hook=_json_objeto)
    except ValueError:
        return None
    if not isinstance(contrato, dict) or set(contrato) != {"trabajo", "motor", "intento"}:
        return None
    trabajo, motor, intento = (contrato[campo] for campo in ("trabajo", "motor", "intento"))
    receta = RECETAS.get(trabajo) if isinstance(trabajo, str) else None
    if not receta or motor != receta[0] or type(intento) is not int or not 1 <= intento <= 99:
        return None
    return Encargo(numero, trabajo, motor, intento)


def encargo_de(issue: dict) -> Encargo | None:
    cuerpo = issue.get("body")
    numero = issue.get("number")
    if (issue.get("state") != "open" or "pull_request" in issue
            or not _autor_autorizado(issue)
            or type(numero) is not int or numero < 1
            or not any(e.get("name") == ETIQUETA for e in issue.get("labels", ()))
            or not isinstance(cuerpo, str) or len(cuerpo) > 65_536
            or "factory-work-item:" in cuerpo):
        return None
    if cuerpo.count(MARCADOR) != 1:
        return None
    lineas = cuerpo.splitlines()
    try:
        payload = lineas[lineas.index(MARCADOR) + 1]
    except (ValueError, IndexError):
        return None
    return _encargo_json(payload, numero)


def aprueba(comentario: dict, encargo: Encargo) -> bool:
    """Autorización positiva para la issue desde la que GitHub devolvió el comentario."""
    creado = comentario.get("created_at")
    cuerpo = comentario.get("body")
    if (not _autor_autorizado(comentario) or not isinstance(creado, str) or not creado
            or creado != comentario.get("updated_at") or not isinstance(cuerpo, str)
            or len(cuerpo) > 1024):
        return False
    lineas = cuerpo.strip().splitlines()
    return (len(lineas) == 2 and lineas[0] == MARCADOR_APROBACION
            and _encargo_json(lineas[1], encargo.issue) == encargo)


class GitHub:
    """API autenticada por gh. El repositorio, el host y los campos escritos son fijos."""

    def __init__(self):
        self.usuario = None
        self.base = f"repos/{REPOSITORIO}"

    def _api(self, metodo: str, ruta: str, *, paginar=False, datos=None):
        args = ["gh", "api", "--hostname", "github.com", "--method", metodo, ruta]
        if paginar:
            args.extend(["--paginate", "--slurp"])
        if datos is not None:
            args.extend(["--input", "-"])
        try:
            proceso = subprocess.run(
                args, text=True, capture_output=True, timeout=30, check=True,
                input=None if datos is None else json.dumps(datos, ensure_ascii=False),
                env={**os.environ, "GH_PROMPT_DISABLED": "1"},
            )
            salida = json.loads(proceso.stdout)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise ErrorCanal(f"GitHub no confirmó la operación {metodo}") from error
        return [item for pagina in salida for item in pagina] if paginar else salida

    def verificar(self):
        repo = self._api("GET", self.base)
        if repo.get("id") != REPOSITORIO_ID or repo.get("full_name") != REPOSITORIO or repo.get("private") is not True:
            raise ErrorCanal("el repositorio GitHub no coincide con el destino privado autorizado")
        self.usuario = self._api("GET", "user").get("id")
        if type(self.usuario) is not int:
            raise ErrorCanal("GitHub no identificó la cuenta que publicará los estados")

    def issues(self, numero: int | None):
        if numero is not None:
            return [self._api("GET", f"{self.base}/issues/{numero}")]
        consulta = f"state=open&labels={ETIQUETA}&sort=created&direction=asc&per_page=100"
        return self._api("GET", f"{self.base}/issues?{consulta}", paginar=True)

    def _comentarios(self, numero: int):
        ruta = f"{self.base}/issues/{numero}/comments?per_page=100"
        return self._api("GET", ruta, paginar=True)

    def _sin_ediciones(self, comentario: dict) -> bool:
        identificador = comentario.get("node_id")
        if not isinstance(identificador, str) or not identificador:
            return False
        respuesta = self._api(
            "POST", "graphql",
            datos={"query": CONSULTA_EDICION, "variables": {"id": identificador}},
        )
        if not isinstance(respuesta, dict) or "errors" in respuesta:
            return False
        datos = respuesta.get("data")
        nodo = datos.get("node") if isinstance(datos, dict) else None
        return (
            isinstance(nodo, dict) and nodo.get("__typename") == "IssueComment"
            and {"editor", "lastEditedAt"} <= nodo.keys()
            and nodo["editor"] is None and nodo["lastEditedAt"] is None
        )

    def aprobado(self, encargo: Encargo) -> bool:
        return any(
            aprueba(c, encargo) and self._sin_ediciones(c)
            for c in self._comentarios(encargo.issue)
        )

    def comentario(self, numero: int, marcador: str):
        coincidencias = [
            c for c in self._comentarios(numero)
            if (c.get("user") or {}).get("id") == self.usuario
            and (c.get("body") or "").split("\n", 1)[0] == marcador
        ]
        if len(coincidencias) > 1:
            raise ErrorCanal("GitHub contiene más de un estado para el mismo intento")
        return coincidencias[0] if coincidencias else None

    def publicar(self, numero: int, marcador: str, cuerpo: str, previo: dict | None):
        ruta = f"{self.base}/issues/comments/{previo['id']}" if previo else f"{self.base}/issues/{numero}/comments"
        respuesta = self._api("PATCH" if previo else "POST", ruta, datos={"body": cuerpo})
        if respuesta.get("body") != cuerpo:
            raise ErrorCanal("GitHub devolvió un estado diferente del publicado")


def _leer(ruta: Path):
    with ruta.open(encoding="utf-8") as archivo:
        return json.loads(archivo.read(32_769), object_pairs_hook=_json_objeto)


def _leer_estados(base: Path):
    estados = {}
    for ruta in sorted(base.glob("*/*/estado.json")):
        try:
            datos = _leer(ruta)
            encargo = Encargo(**datos["encargo"])
            fase = datos["fase"]
            if (datos["schema_version"] != 1
                    or ruta != base / encargo.trabajo / str(encargo.intento) / "estado.json"
                    or fase not in TERMINALES | {"recibido", "ejecutando"}):
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ErrorCanal("checkpoint de innovación ilegible. Revisar antes de ejecutar") from error
        estados[encargo] = (ruta, datos)
    return estados


def _escribir(ruta: Path, datos: dict, **cambios):
    datos.update(cambios)
    _atomico(ruta, datos)


def _texto_publicable(valor, maximo: int) -> bool:
    return (isinstance(valor, str) and 0 < len(valor) <= maximo
            and valor.isprintable() and not CREDENCIAL.search(valor))


def _evidencia_publicable(nombre: str, valor) -> bool:
    if not _texto_publicable(valor, 512):
        return False
    if nombre in HUELLAS:
        return bool(re.fullmatch(r"[a-f0-9]{64}", valor))
    if nombre == "commit":
        return bool(re.fullmatch(r"[a-f0-9]{7,64}", valor))
    if nombre not in ENLACES:
        return False
    try:
        url = urlsplit(valor)
    except ValueError:
        return False
    return bool(url.hostname and not url.username and not url.password and not url.query and not url.fragment
                and (url.scheme == "https" or (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1")))
                and re.fullmatch(r"[A-Za-z0-9:/._%+~-]+", valor))


def _resultado(ruta: Path):
    try:
        datos = _leer(ruta)
        estado, resumen = datos["estado"], datos["resumen"]
        evidencias, metricas = datos.get("evidencias", {}), datos.get("metricas", {})
        if (estado not in ("completado", "bloqueado") or not _texto_publicable(resumen, 600)
                or not isinstance(evidencias, dict) or not isinstance(metricas, dict)):
            raise ValueError
        resultado = {"estado": estado, "resumen": resumen}
        resultado["evidencias"] = {k: v for k, v in evidencias.items() if _evidencia_publicable(k, v)}
        resultado["metricas"] = {
            k: v for k, v in metricas.items() if k in MEDIDAS and (
                v is None or (type(v) in (float, int) and 0 <= v <= 10**12 and math.isfinite(v))
            )
        }
        for campo in ("modelo", "version_motor"):
            valor = datos.get(campo)
            if isinstance(valor, str) and PATRON_ID.fullmatch(valor) and not CREDENCIAL.search(valor):
                resultado[campo] = valor
        return resultado
    except (OSError, ValueError, KeyError, TypeError):
        return {
            "estado": "revision_manual",
            "resumen": "El proceso pudo arrancar y falta un resultado verificable. Revisar el intento antes de relanzar.",
        }


def _mensaje(encargo: Encargo, fase: str, resultado: dict | None) -> str:
    lineas = [
        encargo.marcador, "### Factoría ARQ · Innovación", "",
        f"**Estado:** {fase}", f"**Trabajo:** {encargo.trabajo}",
        f"**Motor solicitado:** `{encargo.motor}`", f"**Intento:** {encargo.intento}",
    ]
    if resultado:
        resumen = resultado["resumen"].replace("@", "@\u200b").replace("`", "'").replace("<", "&lt;")
        lineas.extend(("", resumen))
        for campo in ("version_motor", "modelo"):
            if campo in resultado:
                lineas.append(f"- {campo}: `{resultado[campo]}`")
        for nombre, url in sorted(resultado.get("evidencias", {}).items()):
            valor = f"<{url}>" if "://" in url else f"`{url}`"
            lineas.append(f"- {nombre}: {valor}")
        for nombre, medida in sorted(resultado.get("metricas", {}).items()):
            valor = "no medido" if medida is None else medida
            lineas.append(f"- {nombre}: {valor}")
    return "\n".join(lineas)


def _publicar(gh, encargo: Encargo, fase: str, resultado: dict | None = None):
    previo = gh.comentario(encargo.issue, encargo.marcador)
    cuerpo = _mensaje(encargo, fase, resultado)
    if not previo or previo["body"] != cuerpo:
        gh.publicar(encargo.issue, encargo.marcador, cuerpo, previo)


def _recuperar(gh, encargo: Encargo, ruta: Path, datos: dict):
    if datos["fase"] == "ejecutando":
        resultado = _resultado(ruta.parent / "evidencias" / "resultado.json")
        _escribir(ruta, datos, fase=resultado["estado"], resultado=resultado)
    if datos["fase"] in TERMINALES and not datos.get("publicado"):
        _publicar(gh, encargo, datos["fase"], datos["resultado"])
        _escribir(ruta, datos, publicado=True)


def atender(gh, base: Path, ejecutar, *, numero: int | None = None) -> bool:
    gh.verificar()
    estados = _leer_estados(base)
    for encargo, (ruta, datos) in estados.items():
        if numero is None or encargo.issue == numero:
            _recuperar(gh, encargo, ruta, datos)

    for issue in gh.issues(numero):
        encargo = encargo_de(issue)
        if not encargo:
            continue
        intentos = {e.intento: datos for e, (_, datos) in estados.items() if e.trabajo == encargo.trabajo}
        if any(datos["encargo"]["issue"] != encargo.issue for datos in intentos.values()):
            continue
        actual = estados.get(encargo)
        if actual and actual[1]["fase"] != "recibido":
            continue
        previo = intentos.get(encargo.intento - 1)
        if encargo.intento > 1 and (not previo or previo["fase"] not in TERMINALES or not previo["publicado"]):
            continue
        if not gh.aprobado(encargo):
            continue
        comentario = gh.comentario(encargo.issue, encargo.marcador)
        if not actual and comentario:
            continue  # El trabajo dejó huella remota sin checkpoint en este host.
        ruta = base / encargo.trabajo / str(encargo.intento) / "estado.json"
        datos = actual[1] if actual else {"schema_version": 1, "encargo": asdict(encargo)}
        _escribir(ruta, datos, fase="recibido")
        if not comentario:
            _publicar(gh, encargo, "recibido")
        _publicar(gh, encargo, "ejecutando")
        carpeta = ruta.parent / "evidencias"
        carpeta.mkdir(mode=0o700, exist_ok=True)
        _escribir(ruta, datos, fase="ejecutando")
        ejecutar(encargo, carpeta)
        try:
            _recuperar(gh, encargo, ruta, datos)
        except (ErrorCanal, OSError) as error:
            raise ErrorPublicacion("el trabajo arrancó y falta reconciliar su estado") from error
        return True
    return False


def ejecutar_receta(encargo: Encargo, carpeta: Path, scripts: Path, *, fd_cerrojo: int | None = None):
    """Solo una receta del runtime. El cuerpo de GitHub no llega al motor."""
    motor, receta = RECETAS[encargo.trabajo]
    if encargo.motor != motor:
        raise ErrorCanal("el motor no coincide con la receta local")
    args = [sys.executable, str(scripts / receta), "--trabajo", encargo.trabajo,
            "--intento", str(encargo.intento), "--directorio", str(carpeta)]
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR") if k in os.environ}
    try:
        with subprocess.Popen(
            args, cwd=carpeta, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
            pass_fds=(fd_cerrojo,) if fd_cerrojo is not None else (),
        ) as proceso:
            try:
                proceso.wait(timeout=30 * 60)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                # Si el padre cae, la receta conserva el descriptor. Si se cancela,
                # paramos todo su grupo para que no quede inferencia huérfana.
                try:
                    os.killpg(proceso.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                raise
    except (OSError, subprocess.TimeoutExpired):
        # El checkpoint «ejecutando» se reconciliará con el artefacto o requerirá revisión.
        pass


def procesar(logs: Path, scripts: Path, *, numero: int | None = None, fd_cerrojo: int | None = None):
    base = logs / CARPETA
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    return atender(
        GitHub(), base, lambda e, ruta: ejecutar_receta(e, ruta, scripts, fd_cerrojo=fd_cerrojo),
        numero=numero,
    )
