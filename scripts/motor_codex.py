"""Adaptador Codex app-server con presupuesto incremental y sandbox por turno.

ARQ-219: solo se ejecuta tras selección explícita y preflight de CLI/app-server.
El coste desconocido, la salida inválida o el sandbox no aplicado fallan cerrado.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, replace
from decimal import Decimal, InvalidOperation
import json
import math
import os
import queue
import re
import shlex
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

try:  # módulo importado como scripts.motor_codex
    from . import gasto
    from .motores import (
        SEPARADOR_ORDENES, AdaptadorMotor, ContratoMotor, DiagnosticoMotor, ResultadoMotor,
    )
    from .poc.arq191_codex_guard import (
        BudgetGuard, CAP, CONTEXT_WINDOW, IN_FLIGHT_RESERVE, CodexConnectionError, GuardError, UsageLimitError,
        VERSION_DESCONOCIDA, avisar_version_no_probada, leer_version_cli, start_local_app_server,
        WEB_SEARCH_CON_ETIQUETA, WEB_SEARCH_POR_DEFECTO, cerrar_grupo,
    )
    from .poc.arq191_codex_probe import AppServerProbe
except ImportError:  # scripts/ en sys.path (despachador y pytest)
    import gasto
    from motores import SEPARADOR_ORDENES, AdaptadorMotor, ContratoMotor, DiagnosticoMotor, ResultadoMotor
    from poc.arq191_codex_guard import (
        BudgetGuard, CAP, CONTEXT_WINDOW, IN_FLIGHT_RESERVE, CodexConnectionError, GuardError, UsageLimitError,
        VERSION_DESCONOCIDA, avisar_version_no_probada, leer_version_cli, start_local_app_server,
        WEB_SEARCH_CON_ETIQUETA, WEB_SEARCH_POR_DEFECTO, cerrar_grupo,
    )
    from poc.arq191_codex_probe import AppServerProbe


CONTRATO_CODEX = ContratoMotor(
    version=1,
    nombre="codex",
    roles=("planificador", "programador", "revisor"),
    tallas=None,
    coste="presupuesto",
    adaptador="codex-app-server",
)


def codex_child_environment(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Keep Codex login/path settings but never inherit dispatcher credentials."""
    origen = os.environ if env is None else env
    prohibidas = {
        "GH_TOKEN", "GITHUB_TOKEN", "DESPACHADOR_GH_TOKEN", "JIRA_API_TOKEN", "JIRA_LOGIN",
        "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
        "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "SSH_AUTH_SOCK", "GIT_ASKPASS", "SSH_ASKPASS",
    }
    return {
        k: v for k, v in origen.items()
        if k not in prohibidas and not k.endswith(("_TOKEN", "_SECRET", "_API_KEY"))
        and not k.startswith(("GH_", "GITHUB_", "JIRA_", "CLOUDFLARE_", "AWS_"))
    }


def sandbox_policy_for(cwd: str | os.PathLike[str]) -> dict[str, object]:
    """Build the only supported Codex write policy: this ticket worktree, offline."""
    ruta = str(Path(cwd).resolve())
    if not Path(ruta).is_dir():
        raise ValueError(f"El directorio de trabajo de Codex no existe: {ruta}")
    return {"type": "workspaceWrite", "writableRoots": [ruta], "networkAccess": False,
            "excludeTmpdirEnvVar": True, "excludeSlashTmp": True}


def output_schema_for(fase: str) -> dict[str, object]:
    """Strict structured outputs consumed by each dispatcher path."""
    if fase == "refinado":
        props = {"resultado": {"type": "string", "enum": ["ok"]}, "spec": {"type": "string"},
                 "escenarios": {"type": "array", "items": {
                     "type": "object", "properties": {campo: {"type": "string"}
                                                           for campo in ("nombre", "dado", "cuando", "entonces")},
                     "required": ["nombre", "dado", "cuando", "entonces"], "additionalProperties": False,
                 }}}
        required = list(props)
    elif fase == "validacion":
        textos = ("nombre", "dado", "cuando", "entonces", "detalle")
        props = {"escenarios": {"type": "array", "items": {
            "type": "object", "properties": {**{campo: {"type": "string"} for campo in textos},
                                             "pasa": {"type": "boolean"}},
            "required": [*textos, "pasa"], "additionalProperties": False,
        }}}
        required = list(props)
    elif fase == "correccion":
        props = {"resultado": {"type": "string", "enum": ["ok", "bloqueado", "rechazado"]},
                 "resumen": {"type": "string"}, "motivo": {"type": "string"},
                 "rechazados": {"type": "array", "items": {
                     "type": "object", "properties": {"hallazgo": {"type": "string"},
                                                          "motivo": {"type": "string"}},
                     "required": ["hallazgo", "motivo"], "additionalProperties": False,
                 }}}
        required = list(props)
    else:
        props = {"resultado": {"type": "string", "enum": ["ok", "bloqueado"]},
                 "plan": {"type": "string"}, "resumen": {"type": "string"},
                 "veredicto": {"type": "string", "enum": ["APROBADO", "BLOQUEADO"]},
                 "hallazgos": {"type": "string"},
                 "skills": {"type": "array", "items": {"type": "string"}},
                 "tests": {"type": "array", "items": {
                     "type": "object", "properties": {
                         "name": {"type": "string"},
                         "command": {"type": "string"},
                         "status": {"type": "string", "enum": ["passed", "failed", "not_run"]},
                     }, "required": ["name", "command", "status"], "additionalProperties": False,
                 }},
                 "motivo": {"type": "string"}}
        required = list(props)
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


_RESULTADO_OK_CONTRADICCIONES = re.compile(
    r"(?m)^\s*(?:bloquead[oa]|blocked)\b"
    r"|\b(?:implementaci[oó]n|tarea|cambio|trabajo|ejecuci[oó]n)\s+(?:est[aá]\s+)?bloquead[oa]\b"
    r"|\b(?:task|implementation|change|work|run)\s+(?:is\s+)?blocked\b"
    r"|\b(?:not implemented|not tested|could not|unable to)\b"
    r"|\bno (?:se )?(?:pudo|pude) (?:ejecutar|implementar|probar|verificar|editar|leer)\b"
    r"|\bno (?:se )?implement(?:ó|o)\b"
    r"|\bno (?:se )?(?:ejecutaron|se corrieron) (?:los )?(?:tests|pruebas)\b"
    r"|\btests? (?:were )?not run\b"
)
_OPCIONES_CONSULTA_COMUNES = {
    "--help", "-h", "-?", "--version", "-V",
    "--collect-only", "--collectonly", "--co", "--setup-plan",
    "--fixtures", "--fixtures-per-test",
}
_PUNTUACION_SHELL = frozenset("();<>|&")
_ASIGNACION = re.compile(r"[A-Za-z_]\w*\+?=")
_PYTHON = re.compile(r"python(?:3(?:\.\d+)?)?")
_VARIABLES_DE_RUTA = re.compile(r"\$\{?(?:PWD|TMPDIR)\}?(?!\w)")
_FALLO_EN_SALIDA = re.compile(
    r"(?im)\b[1-9]\d* (?:failed|errors?)\b|^\s*(?:FAILED|ERROR)\b|\bno tests ran\b"
    r"|^Traceback \(|^\s*(?:#|ℹ)?\s*fail\s+[1-9]"
)
_SECRETO = re.compile(r"(?i)(\w*(?:token|secret|password|api_?key)\w*[= ])\S+")


def _interior_wrapper_shell(command: str) -> str:
    try:
        parts = shlex.split(command)
    except ValueError:
        return command
    if (len(parts) == 3 and os.path.basename(parts[0]) in {"zsh", "bash", "sh"}
            and parts[1] in {"-lc", "-c"}):
        return parts[2]
    return command


def _en_una_linea(script: str) -> str | None:
    """Cambia los saltos de línea sin comillas por `;`, quita comentarios y veta la sustitución de órdenes."""
    salida: list[str] = []
    comilla = ""
    i = 0
    while i < len(script):
        c = script[i]
        if comilla != "'" and (c == "`" or script.startswith("$(", i)):
            return None
        if c == "\\" and comilla != "'":
            par = script[i:i + 2]
            salida.append(" " if par == "\\\n" else par)
            i += 2
            continue
        if comilla:
            comilla = "" if c == comilla else comilla
        elif c in "'\"":
            comilla = c
        elif c == "\n":
            c = " ; "
        elif c == "#" and (i == 0 or script[i - 1] in " \t\n;&"):
            fin = script.find("\n", i)
            i = len(script) if fin < 0 else fin
            continue
        salida.append(c)
        i += 1
    return "".join(salida)


def _ordenes_encadenadas(command: str) -> list[list[str]] | None:
    """Parte en órdenes unidas por `&&`, `;` o salto de línea (marcando los `;`); None si hay otro operador."""
    linea = _en_una_linea(_interior_wrapper_shell(command))
    if linea is None:
        return None
    lexer = shlex.shlex(linea, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    ordenes: list[list[str]] = [[]]
    i = 0
    while i < len(tokens):
        if tokens[i:i + 3] == ["2", ">&", "1"]:
            i += 3
            continue
        token = tokens[i]
        if token and set(token) <= _PUNTUACION_SHELL:
            if token == ";":
                ordenes += [[";"], []]
            elif token == "&&":
                ordenes.append([])
            else:
                return None
        else:
            ordenes[-1].append(token)
        i += 1
    return [orden for orden in ordenes if orden]


def _invocacion_test(words: list[str]) -> tuple[str, tuple[str, ...]] | None:
    """Reconoce una orden suelta de pruebas y la normaliza (sin variables, ruta del intérprete ni temporales)."""
    while words and (words[0] == "env" or _ASIGNACION.match(words[0])):
        words = words[1:]
    if not words:
        return None
    programa = os.path.basename(words[0]).casefold()
    minusculas = [word.casefold() for word in words]
    if _PYTHON.fullmatch(programa) and minusculas[1:2] == ["-m"] and minusculas[2:3] in (["pytest"], ["unittest"]):
        runner, args = minusculas[2], words[3:]
    elif programa in {"pytest", "py.test"}:
        runner, args = "pytest", words[1:]
    elif programa == "npm" and minusculas[1:2] == ["test"]:
        runner, args = "npm", words[2:]
    elif programa == "npm" and minusculas[1:3] == ["run", "test"]:
        runner, args = "npm", words[3:]
    elif programa == "node" and minusculas[1:2] == ["--test"]:
        runner, args = "node", words[2:]
    else:
        return None
    denied = set(_OPCIONES_CONSULTA_COMUNES)
    if runner in {"npm", "node"}:
        denied.add("-v")
    if any(arg.casefold().split("=", 1)[0] in denied or "$" in _VARIABLES_DE_RUTA.sub("", arg) for arg in args):
        return None
    relevantes: list[str] = []
    i = 0
    while i < len(args):
        if runner == "pytest" and args[i] == "--basetemp":
            i += 2
        elif runner == "pytest" and args[i:i + 2] == ["-p", "no:cacheprovider"]:
            i += 2
        elif runner == "pytest" and args[i].startswith("--basetemp="):
            i += 1
        else:
            relevantes.append(args[i])
            i += 1
    return runner, tuple(relevantes)


def _invocaciones_test(command: str) -> list[tuple[tuple[str, tuple[str, ...]], bool]]:
    """Órdenes de pruebas de una línea de shell. El booleano avisa de que un `;` posterior tapa su código de salida."""
    ordenes = _ordenes_encadenadas(command)
    if ordenes is None or any(orden[0] in {"exit", "exec"} for orden in ordenes):
        return []
    encontradas = []
    for indice, orden in enumerate(ordenes):
        invocacion = _invocacion_test(orden)
        if invocacion is not None:
            resto = ordenes[indice + 1:]
            tapada = [";"] in resto and any(o != [";"] for o in resto[resto.index([";"]):])
            encontradas.append((invocacion, tapada))
    return encontradas


def _invocaciones_exitosas(events: list[dict[str, object]]) -> list[tuple[tuple[str, tuple[str, ...]], bool, str]]:
    exitosas = []
    for event in events:
        if not isinstance(event, dict):
            continue
        command, output = event.get("command"), event.get("output")
        if (event.get("status") != "completed" or type(event.get("exit_code")) is not int
                or event["exit_code"] != 0 or not isinstance(output, str) or not output.strip()
                or not isinstance(command, str)):
            continue
        exitosas += [(invocacion, tapada, output) for invocacion, tapada in _invocaciones_test(command)]
    return exitosas


def _ordenes_ejecutadas(events: list[dict[str, object]]) -> str:
    """Resumen acotado y sin secretos de lo que ejecutó Codex, para diagnosticar un rechazo."""
    lineas = []
    for event in events[-15:]:
        if not isinstance(event, dict):
            continue
        orden = " ".join(_interior_wrapper_shell(str(event.get("command"))).split())
        orden = _SECRETO.sub(r"\1***", orden.replace(str(Path.home()), "~"))
        if len(orden) > 250:
            orden = orden[:120] + " … " + orden[-120:]
        lineas.append(f"- [salida {event.get('exit_code')}] {orden}")
    return SEPARADOR_ORDENES + ("\n" + "\n".join(lineas) if lineas else " ninguna")


def _exigir_pruebas(declaradas: list[str], events: list[dict[str, object]]) -> None:
    """Cada prueba declarada como pasada debe verse ejecutada con éxito; lo que no es una prueba no cuenta."""
    disponibles = _invocaciones_exitosas(events)
    verificadas = 0
    for command in declaradas:
        for invocacion, _ in _invocaciones_test(command):
            candidatas = [i for i, (vista, _, _) in enumerate(disponibles) if vista == invocacion]
            if not candidatas:
                raise GuardError("falta evidencia app-server de un comando de prueba exitoso"
                                 + _ordenes_ejecutadas(events))
            elegida = next((i for i in candidatas
                            if _salida_test_exitosa(invocacion[0], disponibles[i][2])
                            and not (disponibles[i][1] and _FALLO_EN_SALIDA.search(disponibles[i][2]))), None)
            if elegida is None:
                raise GuardError("la salida de pruebas no acredita que se ejecutaran y pasaran"
                                 + _ordenes_ejecutadas(events))
            disponibles.pop(elegida)
            verificadas += 1
    if not verificadas:
        raise GuardError("evidencia app-server no contiene un comando de pruebas compatible"
                         + _ordenes_ejecutadas(events))


def _salida_test_exitosa(runner: str, output: str) -> bool:
    if runner == "pytest":
        return re.search(r"(?im)^\s*(?:={2,}\s*)?[1-9]\d*\s+passed\b", output) is not None
    if runner == "unittest":
        ran = re.search(r"(?im)^\s*Ran\s+([1-9]\d*)\s+tests?\b", output)
        return ran is not None and re.search(r"(?im)^\s*OK(?:\s|$)", output) is not None
    counters = {}
    for label, amount in re.findall(r"(?im)^\s*(?:#|ℹ)?\s*(tests?|pass|fail)\s+(\d+)\s*$", output):
        counters[label.casefold()] = int(amount)
    return counters.get("tests", 0) >= 1 and counters.get("pass", 0) >= 1 and counters.get("fail") == 0


def validar_y_guardar_salida(output: str, fase: str, resultado: object, *,
                             command_executions: list[dict[str, object]] | None = None
                             ) -> dict[str, object]:
    try:
        data = json.loads(output)
    except (TypeError, ValueError) as exc:
        raise GuardError("Codex no devolvió JSON válido para el contrato del despachador") from exc
    if not isinstance(data, dict):
        raise GuardError("la salida estructurada de Codex no es un objeto")
    if fase == "completa":
        if (data.get("resultado") not in ("ok", "bloqueado")
                or not isinstance(data.get("plan"), str)
                or (data["resultado"] == "ok" and not data["plan"].strip())
                or not isinstance(data.get("resumen"), str)
                or not isinstance(data.get("hallazgos"), str)
                or not isinstance(data.get("skills"), list)
                or any(not isinstance(skill, str) for skill in data["skills"])
                or not isinstance(data.get("tests"), list)
                or any(not isinstance(test, dict) or set(test) != {"name", "command", "status"}
                       or not isinstance(test.get("name"), str) or not test["name"].strip()
                       or not isinstance(test.get("command"), str)
                       or test.get("status") not in ("passed", "failed", "not_run")
                       or (test["status"] == "passed" and not test["command"].strip())
                       for test in data["tests"])
                or not isinstance(data.get("motivo"), str)):
            raise GuardError("Codex devolvió un resultado completo mal formado")
        if data["resultado"] == "ok":
            pruebas_pasadas = [test for test in data["tests"] if test["status"] == "passed"]
            if data.get("veredicto") != "APROBADO" or not pruebas_pasadas:
                raise GuardError("Codex aprobó una tarea sin tests pasados"
                                 + _ordenes_ejecutadas(command_executions or []))
            if command_executions is None:
                raise GuardError("falta evidencia app-server de las pruebas declaradas")
            _exigir_pruebas([test["command"] for test in pruebas_pasadas], command_executions)
            texto = f"{data['resumen']}\n{data['hallazgos']}".casefold()
            if _RESULTADO_OK_CONTRADICCIONES.search(texto):
                raise GuardError("Codex aprobó una tarea que describe bloqueo o falta de verificación")
        elif data.get("veredicto") != "BLOQUEADO":
            raise GuardError("Codex devolvió una tarea bloqueada con veredicto aprobado")
        else:
            data["motivo"] = next((x for x in (data["motivo"], data["hallazgos"], data["resumen"]) if x.strip()), "")
            if not data["motivo"]:
                raise GuardError("Codex devolvió una tarea bloqueada sin motivo")
    elif fase == "refinado":
        if (data.get("resultado") != "ok" or not isinstance(data.get("spec"), str)
                or not data["spec"].strip() or not isinstance(data.get("escenarios"), list)):
            raise GuardError("Codex no devolvió una spec y escenarios válidos")
    elif fase == "validacion":
        if not isinstance(data.get("escenarios"), list) or not data["escenarios"]:
            raise GuardError("Codex no devolvió los escenarios validados")
    elif fase == "correccion":
        if data.get("resultado") not in ("ok", "bloqueado", "rechazado"):
            raise GuardError("Codex devolvió un resultado de corrección desconocido")
        if (not isinstance(data.get("resumen"), str) or not isinstance(data.get("motivo"), str)
                or not isinstance(data.get("rechazados"), list)
                or any(not isinstance(item, dict) or set(item) != {"hallazgo", "motivo"}
                       or not all(isinstance(item.get(key), str) for key in ("hallazgo", "motivo"))
                       for item in data["rechazados"])):
            raise GuardError("Codex no devolvió un resumen de corrección")
    else:
        raise GuardError(f"fase Codex no admitida: {fase}")
    ruta_resultado = Path(str(resultado))
    temporal = ruta_resultado.with_suffix(ruta_resultado.suffix + ".tmp")
    temporal.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temporal.replace(ruta_resultado)
    return data


CARPETA_TEMPORAL = ".tmp-codex"
# Traería reglas y servidores MCP que corren fuera del sandbox
ERROR_CODEX_EN_REPO = "el repo tiene una carpeta .codex; Codex no se lanza"


def web_search_para(contexto: Mapping[str, object]) -> str:
    """Solo la etiqueta `web` del ticket abre la búsqueda, y solo en caché (ARQ-308)."""
    ticket = contexto.get("ticket")
    etiquetas = ticket.get("etiquetas") if isinstance(ticket, Mapping) else None
    return WEB_SEARCH_CON_ETIQUETA if "web" in (etiquetas or ()) else WEB_SEARCH_POR_DEFECTO


def _start_sanitized_app_server(tmpdir: Path | None = None,
                                web_search: str = WEB_SEARCH_POR_DEFECTO) -> Any:
    entorno = codex_child_environment()
    if tmpdir is not None:
        entorno.update({"TMPDIR": str(tmpdir), "TMP": str(tmpdir), "TEMP": str(tmpdir)})
    return start_local_app_server(env=entorno, web_search=web_search)


VENTANAS_CUOTA = {300: "sesion", 10080: "semana"}  # duración en minutos → ventana


def extraer_limites_codex(resultado: object) -> dict[str, dict[str, float | None]]:
    """ARQ-304: ventanas de `account/rateLimits/read`, reconocidas por su duración y no por su posición.

    Devuelve {"sesion"|"semana": {"pct": % usado, "reinicio": epoch en segundos o None}}; solo las que vengan.
    """
    def numero(v: object) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

    res: dict[str, dict[str, float | None]] = {}
    limites = resultado.get("rateLimits") if isinstance(resultado, Mapping) else None
    if not isinstance(limites, Mapping):
        return res
    for ventana in limites.values():
        if not isinstance(ventana, Mapping) or not numero(ventana.get("usedPercent")):
            continue
        duracion = ventana.get("windowDurationMins")
        nombre = VENTANAS_CUOTA.get(duracion) if numero(duracion) else None
        if nombre:
            reinicio = ventana.get("resetsAt")
            res[nombre] = {"pct": float(ventana["usedPercent"]),
                           "reinicio": float(reinicio) if numero(reinicio) else None}
    return res


def leer_limites_codex(lanzar: Callable[[], Any] | None = None,
                       timeout: float = 15.0) -> dict[str, dict[str, float | None]]:
    """ARQ-304: cuota real de Codex sin iniciar ningún turno (no consume cuota de modelo).
    Devuelve {} si no hay codex, no responde o no expone el dato. Nunca lanza."""
    try:
        proc = (lanzar or _start_sanitized_app_server)()
        try:
            limite = time.monotonic() + timeout
            cola: queue.Queue = queue.Queue()

            def lector() -> None:  # readline() bloquea: se lee en un hilo y el plazo se aplica al consumir
                try:
                    for linea in iter(proc.stdout.readline, ""):
                        cola.put(linea)
                except (OSError, ValueError):
                    pass
                cola.put(None)

            threading.Thread(target=lector, daemon=True).start()

            def enviar(mensaje: dict) -> None:
                proc.stdin.write(json.dumps({"jsonrpc": "2.0", **mensaje}) + "\n")
                proc.stdin.flush()

            def pedir(id_: int, metodo: str, params: dict) -> Any:
                enviar({"id": id_, "method": metodo, "params": params})
                while True:
                    restante = limite - time.monotonic()
                    if restante <= 0:
                        return None
                    try:
                        linea = cola.get(timeout=restante)
                    except queue.Empty:
                        return None
                    if linea is None:
                        return None
                    msg = json.loads(linea)
                    if isinstance(msg, dict) and msg.get("id") == id_:
                        return msg.get("result") if "error" not in msg else None

            if pedir(1, "initialize", {"clientInfo": {"name": "factoria", "title": "factoria",
                                                      "version": "1"}}) is None:
                return {}
            enviar({"method": "initialized"})
            return extraer_limites_codex(pedir(2, "account/rateLimits/read", {}))
        finally:
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
            try:
                cerrar_grupo(proc)  # mata el grupo y borra el CODEX_HOME temporal
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001 - la lectura es best-effort
        return {}


def _borrar_temporal(ruta: Path) -> None:
    """Borra aunque un test dejara carpetas de solo lectura; si algo queda, error: acabaría en el commit."""
    if ruta.is_symlink() or ruta.is_file():
        ruta.unlink()
        return
    if ruta.is_dir():
        ruta.chmod(0o700)
    for base, carpetas, _ in os.walk(ruta):  # de arriba abajo y sin seguir enlaces
        for nombre in carpetas:
            if not os.path.islink(os.path.join(base, nombre)):
                os.chmod(os.path.join(base, nombre), 0o700)
    shutil.rmtree(ruta, ignore_errors=True)
    if ruta.exists():
        raise GuardError(f"no pude borrar {CARPETA_TEMPORAL}")


@contextmanager
def carpeta_temporal(cwd: Path) -> Iterator[Path]:
    """Temporales dentro del worktree (el sandbox excluye los del sistema), ignorados por Git y borrados al acabar."""
    ruta = cwd / CARPETA_TEMPORAL
    if ruta.is_symlink():
        raise GuardError(f"{CARPETA_TEMPORAL} es un enlace simbólico")
    _borrar_temporal(ruta)
    ruta.mkdir()
    (ruta / ".gitignore").write_text("*\n", encoding="utf-8")
    try:
        yield ruta
    finally:
        _borrar_temporal(ruta)


class CodexAppServerAdapter(AdaptadorMotor):
    """Ejecuta un turno de rol, registra su uso y exige acuse de interrupción."""

    nombre = "codex"
    contrato = CONTRATO_CODEX
    PRESUPUESTO_MAXIMO_USD = float(CAP)

    def __init__(self, *, process_factory: Callable[[], Any] | None = None,
                 probe_factory: Callable[[Any], AppServerProbe] = AppServerProbe,
                 binary_exists: Callable[[], bool] | None = None,
                 cwd: str | os.PathLike[str] | None = None,
                 version_reader: Callable[[], str] | None = None,
                 tarifas: Callable[[], dict] | None = None):
        self._version_reader = version_reader or (lambda: leer_version_cli(codex_child_environment()))
        self._tarifas = tarifas or gasto.cargar_tarifas
        self._process_factory = process_factory
        self._probe_factory = probe_factory
        self._binary_exists = binary_exists or (lambda: shutil.which("codex") is not None)
        self._cwd = Path(cwd or Path.cwd()).resolve()

    def _arrancar(self, tmpdir: Path | None = None, web_search: str = WEB_SEARCH_POR_DEFECTO) -> Any:
        if self._process_factory:
            return self._process_factory()
        return _start_sanitized_app_server(tmpdir, web_search)

    def _version_cli(self) -> str:
        if not self._binary_exists():
            return VERSION_DESCONOCIDA
        version = self._version_reader()
        avisar_version_no_probada(version)
        return version

    def diagnosticar(self) -> DiagnosticoMotor:
        """Comprueba CLI, handshake, ventana efectiva y thread/start sin iniciar un turno."""
        if not self._binary_exists():
            return DiagnosticoMotor(False, "No se encuentra el ejecutable codex")
        if not self._cwd.is_dir():
            return DiagnosticoMotor(False, "El directorio de trabajo de Codex no existe")
        proceso = probe = None
        version = self._version_cli()
        try:
            proceso = self._arrancar()
            probe = self._probe_factory(proceso)
            policy = sandbox_policy_for(self._cwd)
            probe.connect_and_start_thread(str(self._cwd), sandbox_policy=policy)
            modelo, _, _ = self._modelo_del_hilo(probe)
            avisos = "".join(f"; {aviso}" for aviso in probe.avisos)
            return DiagnosticoMotor(True, f"app-server listo; codex-cli {version}; modelo={modelo}; "
                                    f"model_context_window={CONTEXT_WINDOW}{avisos}")
        except Exception as exc:  # el diagnóstico informa; nunca inicia turn/start
            return DiagnosticoMotor(False, f"Codex app-server no disponible (codex-cli {version}): {exc}")
        finally:
            if probe is not None:
                try:
                    probe.close()
                except Exception:
                    if proceso is not None:
                        try:
                            proceso.terminate()
                        except Exception:
                            pass
            elif proceso is not None:
                try:
                    proceso.terminate()
                    proceso.wait(timeout=2)
                except Exception:
                    pass

    def _modelo_del_hilo(self, probe: Any) -> tuple[str, dict, Decimal]:
        """(modelo, precios, factor) según `thread/start`; sin precio completo falla antes de gastar."""
        modelo = getattr(probe, "model", None)
        if not isinstance(modelo, str) or not modelo.strip():
            raise GuardError("thread/start no dijo qué modelo usa Codex")
        try:
            precios, tope = gasto.modelo_codex(self._tarifas(), modelo)
        except (OSError, ValueError) as exc:
            raise GuardError(str(exc)) from exc
        reserva = 2 * CONTEXT_WINDOW * precios["output"] / 1_000_000
        if tope <= reserva:
            raise GuardError(f"tope_usd {tope} del modelo de Codex «{modelo}» no cubre la reserva en curso "
                             f"({reserva} $); súbelo en config/tarifas.json")
        return modelo, precios, tope / CAP

    @staticmethod
    def _cap(presupuesto_usd: float | None) -> Decimal:
        if isinstance(presupuesto_usd, bool) or presupuesto_usd is None:
            raise GuardError("Codex necesita un presupuesto finito antes de iniciar el turno")
        try:
            cap = Decimal(str(presupuesto_usd))
        except (InvalidOperation, ValueError) as exc:
            raise GuardError("presupuesto de Codex no válido") from exc
        if not cap.is_finite() or cap <= 0 or cap > CAP:
            raise GuardError(f"el presupuesto de Codex debe estar entre 0 y {CAP} $eq")
        if cap <= IN_FLIGHT_RESERVE:
            raise GuardError("el presupuesto no cubre la reserva de salida en curso")
        return cap

    @classmethod
    def validar_presupuesto(cls, presupuesto_usd: float | None) -> Decimal:
        """Public preflight hook so the dispatcher can reject oversized tickets before claim."""
        return cls._cap(presupuesto_usd)

    def ejecutar(self, *, roles: tuple[str, ...], prompt: str, presupuesto_usd: float | None,
                 contexto: Mapping[str, object]) -> ResultadoMotor:
        version = self._version_cli()
        resultado = self._ejecutar(roles, prompt, presupuesto_usd, contexto)
        return replace(
            resultado,
            uso=None if resultado.uso is None else {**resultado.uso, "version_cli": version},
            error=None if resultado.error is None else f"{resultado.error} [codex-cli {version}]",
            metadatos={**(resultado.metadatos or {}), "version_cli": version})

    def _ejecutar(self, roles: tuple[str, ...], prompt: str, presupuesto_usd: float | None,
                  contexto: Mapping[str, object]) -> ResultadoMotor:
        rol = contexto.get("rol")
        if rol not in self.contrato.roles or rol not in roles:
            return ResultadoMotor(1, "error", None, None, {}, f"rol Codex no admitido: {rol!r}")
        try:
            cap = self._cap(presupuesto_usd)
        except GuardError as exc:
            return ResultadoMotor(1, "error", None, None, {}, str(exc))
        try:
            policy = sandbox_policy_for(contexto.get("cwd") or contexto.get("ruta") or self._cwd)
        except (OSError, TypeError, ValueError) as exc:
            return ResultadoMotor(1, "error", None, None, {}, str(exc))
        cwd = Path(policy["writableRoots"][0])
        if (cwd / ".codex").exists():
            return ResultadoMotor(1, "error", None, None, {}, ERROR_CODEX_EN_REPO)
        if not self._binary_exists():
            return ResultadoMotor(1, "error", None, None, {}, "No se encuentra el ejecutable codex")

        try:
            with carpeta_temporal(cwd) as tmpdir:
                return self._turno(cap, policy, cwd, tmpdir, rol, prompt, contexto)
        except (OSError, GuardError) as exc:
            return ResultadoMotor(1, "error", None, None, {}, str(exc))

    def _turno(self, cap: Decimal, policy: dict[str, object], cwd: Path, tmpdir: Path, rol: object,
               prompt: str, contexto: Mapping[str, object]) -> ResultadoMotor:
        guard = modelo = None
        metadatos: dict[str, object] = {"modelo": None}
        proceso = None
        probe = None
        respuesta_cruda = ""
        try:
            web_search = web_search_para(contexto)
            proceso = self._arrancar(tmpdir, web_search)
            probe = self._probe_factory(proceso)
            thread_id = probe.connect_and_start_thread(str(cwd), sandbox_policy=policy, web_search=web_search)
            avisar = contexto.get("avisar")
            for aviso in probe.avisos:
                avisar(aviso) if callable(avisar) else print(aviso, file=sys.stderr)
            modelo, precios, factor = self._modelo_del_hilo(probe)
            metadatos = {"modelo": modelo, "factor_tope": float(factor)}
            guard = BudgetGuard(precios, cap * factor)
            fase = str(contexto.get("fase") or "completa")
            ruta_resultado = contexto.get("resultado")
            if ruta_resultado is None:
                raise GuardError("falta la ruta de resultado normalizado de Codex")
            prompt_codex = (prompt + "\n\nLa factoría validará tu respuesta final como JSON estructurado "
                            "y escribirá el fichero de resultado. No escribas fuera del worktree. "
                            "Incluye todos los campos requeridos por el esquema de salida. "
                            "Las pruebas deben ejecutar sus cuerpos; no uses opciones de consulta. "
                            "Para Node, usa el reporter predeterminado de `node --test`, no el reporter dot, "
                            "para incluir el resumen con tests, pass y fail.")
            salida = probe.execute_bounded_turn(thread_id, prompt_codex, guard,
                                                sandbox_policy=policy, cwd=str(cwd),
                                                output_schema=output_schema_for(fase))
            respuesta_cruda = salida["output"]
            if not respuesta_cruda.strip():
                raise GuardError("Codex completó el turno sin salida de agente")
            data = validar_y_guardar_salida(salida["output"], fase, ruta_resultado,
                                            command_executions=salida["command_executions"])
            uso = {"rol": rol, "modelo": modelo, "thread_id": thread_id, "turn_id": salida["turn_id"],
                   "contadores": asdict(salida["usage"]), "model_context_window": CONTEXT_WINDOW,
                   "coste_calculado_desde_tokens": True}
            if salida["interrupted"]:
                return ResultadoMotor(1, "error", float(salida["cost_usd"]), uso,
                                      {"result": salida["output"]}, "presupuesto de Codex alcanzado; turno interrumpido",
                                      {**metadatos, "returncode": 1})
            respuesta = {"total_cost_usd": float(salida["cost_usd"]), "api_error": None,
                         "result": json.dumps(data, ensure_ascii=False), "num_turns": 1,
                         "subagent_stats": {"by_type": {}}}
            return ResultadoMotor(1, "ok", float(salida["cost_usd"]), uso, respuesta,
                                  metadatos={**metadatos, "returncode": 0})
        except Exception as exc:
            latest = guard.latest if guard is not None else None
            coste = float(guard.cost) if latest is not None and math.isfinite(float(guard.cost)) else None
            uso = {"rol": rol, "modelo": modelo, "contadores": asdict(latest)} if latest is not None else None
            # Aparte de `result`: así su texto no se confunde con un error de red de la API
            rechazada = {"respuesta_rechazada": respuesta_cruda} if respuesta_cruda else {}
            if isinstance(exc, UsageLimitError):  # mismo aviso que Claude: el despachador pausa y suelta el ticket
                rechazada = {"api_error": "usage_limit_reached", "result": str(exc)}
            elif isinstance(exc, CodexConnectionError):
                rechazada["api_error"] = "connection_failed"
            return ResultadoMotor(1, "error", coste, uso, rechazada, str(exc),
                                  {**metadatos, "returncode": 1})
        finally:
            if probe is not None:
                try:
                    probe.close()
                except Exception:
                    if proceso is not None:
                        try:
                            proceso.terminate()
                        except Exception:
                            pass
            elif proceso is not None:
                try:
                    proceso.terminate()
                    proceso.wait(timeout=2)
                except Exception:
                    pass
