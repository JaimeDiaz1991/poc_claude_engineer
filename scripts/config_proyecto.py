"""Configuración del proyecto (ARQ-55): config/proyecto.json, esquema en docs/config-proyecto.md.

Sin dependencias. Como CLI (para los workflows): `python3 scripts/config_proyecto.py sitio|board|clave|web`.
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
RUTA = RAIZ / "config" / "proyecto.json"
CLAVE = re.compile(r"[A-Z][A-Z0-9]+")
PUBLICACIONES = ("auto", "ninguna", "cloudflare", "script", "actions", "deploy-ci")
SECRETOS_CLOUDFLARE = {"secreto_token": "CLOUDFLARE_API_TOKEN", "secreto_cuenta": "CLOUDFLARE_ACCOUNT_ID"}
AUTONOMIAS = (0, 1, 2, 3)          # ARQ-92: ver FACTORY_RULES.md
AUTONOMIA_POR_DEFECTO = 1
TESTS_POR_DEFECTO = ("python3 -m pytest -q", "npm test")
CHECKS_POR_DEFECTO = ("tests",)
VERSION_ESQUEMA = 1


class ErrorProyecto(ValueError):
    """Fichero mal escrito; el mensaje dice dónde y cómo arreglarlo."""


@dataclass(frozen=True)
class DatosProyecto:
    clave: str
    repo: str                      # relativa a la raíz de este repo, absoluta o con ~
    web: str = ""
    tests: tuple = TESTS_POR_DEFECTO
    publicacion: str = "auto"
    en_actions: bool = False
    bloques: tuple = ()            # bloques opcionales del prompt-agente.md (ARQ-56)
    cloudflare: tuple = ()          # pares (opción, valor) de publicar.yml (ARQ-57)
    autonomia: int = AUTONOMIA_POR_DEFECTO
    spec_xs_sin_aprobacion: bool = False
    preview: bool = False          # ARQ-95: preview por PR (docs/preview.md)
    rutas_riesgo_alto: tuple = ()   # ARQ-96: se suman a las fijas de riesgo.py
    checks: tuple = CHECKS_POR_DEFECTO
    fusion_automatica: bool = False   # ARQ-321: fusiona riesgo medio y alto no reservado
    e2e: object = None             # ARQ-243: None = detectar; False = no; pares (opción, valor)


@dataclass(frozen=True)
class ConfigProyecto:
    sitio: str
    board: str
    proyectos: tuple               # el primero es el principal
    schema_version: int = VERSION_ESQUEMA

    @property
    def claves(self) -> tuple:
        return tuple(p.clave for p in self.proyectos)


def _objeto(valor, donde: str, validas: tuple, obligatorias: tuple) -> dict:
    if not isinstance(valor, dict):
        raise ErrorProyecto(f"{donde}: debe ser un objeto {{...}}")
    for k in valor:
        if k not in validas:
            raise ErrorProyecto(f"{donde}: clave desconocida «{k}» (válidas: {', '.join(validas)})")
    for k in obligatorias:
        if k not in valor:
            raise ErrorProyecto(f"{donde}: falta «{k}»")
    return valor


def _texto(valor, donde: str) -> str:
    if not isinstance(valor, str) or not valor.strip() or "\n" in valor:
        raise ErrorProyecto(f"{donde}: debe ser un texto no vacío de una línea")
    return valor.strip()


def _url(valor, donde: str) -> str:
    url = _texto(valor, donde).rstrip("/")
    if not re.fullmatch(r"https://[A-Za-z0-9._~:/-]+", url):
        raise ErrorProyecto(f"{donde}: debe ser una URL https://…")
    return url


def _cloudflare(valor, donde: str) -> tuple:
    d = _objeto(valor, donde, ("worker", "directorio", "carpeta", *SECRETOS_CLOUDFLARE), ())
    ruta = r"(?!.*\.\.)[A-Za-z0-9_][A-Za-z0-9._/-]*"
    reglas = {"worker": r"[a-z0-9][a-z0-9-]*", "directorio": ruta, "carpeta": ruta}
    for k, v in d.items():
        # Los secretos se limitan a CLOUDFLARE_*: la config no puede sacar otros secretos del repo
        patron = reglas.get(k, r"CLOUDFLARE_[A-Z0-9_]+")
        if not isinstance(v, str) or not re.fullmatch(patron, v):
            raise ErrorProyecto(f"{donde}.{k}: valor no válido (patrón {patron})")
    return tuple(d.items())


WEB_WORKERS = re.compile(r"https://([a-z0-9][a-z0-9-]*)\.([a-z0-9][a-z0-9-]*)\.workers\.dev")


def url_preview(proyecto, n_pr: int) -> str:
    """URL del Worker efímero del PR (<worker>-pr-<n>), o «» si el proyecto no tiene preview."""
    m = WEB_WORKERS.fullmatch(proyecto.web) if proyecto.preview else None
    return f"https://{m[1]}-pr-{int(n_pr)}.{m[2]}.workers.dev" if m else ""


def salidas_publicacion(p: DatosProyecto) -> dict:
    """Valores para publicar.yml. auto y actions equivalen a cloudflare; con deploy-ci el
    despliegue es cosa de ci.yml, así que publicar.yml no despliega."""
    modo = {"auto": "cloudflare", "actions": "cloudflare", "deploy-ci": "ninguna"}.get(p.publicacion, p.publicacion)
    return {"modo": modo, "worker": "", "directorio": "", "carpeta": "", **SECRETOS_CLOUDFLARE, **dict(p.cloudflare)}


def _patrones(valor, donde: str) -> tuple:
    if not isinstance(valor, list) or not valor or not all(isinstance(r, str) and r for r in valor):
        raise ErrorProyecto(f"{donde}: debe ser una lista no vacía de textos")
    return tuple(valor)


def _e2e(valor, donde: str):
    """ARQ-243: e2e previos al PR."""
    if valor is None or valor is False:
        return valor
    d = _objeto(valor, donde, ("comando", "rutas", "tiempo_max", "cubren"), ())
    opciones = []
    if "comando" in d:
        comando = _texto(d["comando"], f"{donde}.comando")
        try:
            shlex.split(comando)
        except ValueError as e:
            raise ErrorProyecto(f"{donde}.comando: comillas sin cerrar") from e
        opciones.append(("comando", comando))
    if "rutas" in d:
        opciones.append(("rutas", _patrones(d["rutas"], f"{donde}.rutas")))
    if "tiempo_max" in d:
        if type(d["tiempo_max"]) is not int or d["tiempo_max"] <= 0:
            raise ErrorProyecto(f"{donde}.tiempo_max: debe ser un entero positivo (segundos)")
        opciones.append(("tiempo_max", d["tiempo_max"]))
    if "cubren" in d:
        if not isinstance(d["cubren"], dict):
            raise ErrorProyecto(f"{donde}.cubren: debe ser un objeto {{patrón: [specs]}}")
        opciones.append(("cubren", tuple((patron, _patrones(specs, f"{donde}.cubren.{patron}"))
                                         for patron, specs in d["cubren"].items())))
    return tuple(opciones)


def _proyecto(valor, donde: str) -> DatosProyecto:
    d = _objeto(valor, donde, ("clave", "repo", "web", "tests", "publicacion", "en_actions", "bloques", "cloudflare", "autonomia",
                        "spec_xs_sin_aprobacion", "preview", "rutas_riesgo_alto", "checks",
                        "fusion_automatica", "e2e"), ("clave", "repo"))
    rutas = d.get("rutas_riesgo_alto", [])
    if not isinstance(rutas, list) or not all(isinstance(r, str) and r for r in rutas):
        raise ErrorProyecto(f"{donde}.rutas_riesgo_alto: debe ser una lista de patrones")
    clave = _texto(d["clave"], f"{donde}.clave")
    if not CLAVE.fullmatch(clave):
        raise ErrorProyecto(f"{donde}.clave: «{clave}» no es una clave de Jira (p. ej. «ABC»)")
    tests = d.get("tests", list(TESTS_POR_DEFECTO))
    if not isinstance(tests, list) or not tests:
        raise ErrorProyecto(f"{donde}.tests: debe ser una lista no vacía de comandos")
    for i, orden in enumerate(tests):
        try:
            shlex.split(_texto(orden, f"{donde}.tests[{i}]"))
        except ErrorProyecto:
            raise
        except ValueError as e:
            raise ErrorProyecto(f"{donde}.tests[{i}]: comillas sin cerrar") from e
    checks = d.get("checks", list(CHECKS_POR_DEFECTO))
    if not isinstance(checks, list) or not checks:
        raise ErrorProyecto(f"{donde}.checks: debe ser una lista no vacía de nombres de check")
    checks = tuple(_texto(nombre, f"{donde}.checks[{i}]") for i, nombre in enumerate(checks))
    if "tests" not in checks:
        raise ErrorProyecto(f"{donde}.checks: debe incluir el check obligatorio «tests»")
    if len(set(checks)) != len(checks):
        raise ErrorProyecto(f"{donde}.checks: no puede repetir nombres")
    publicacion = d.get("publicacion", "auto")
    if publicacion not in PUBLICACIONES:
        raise ErrorProyecto(f"{donde}.publicacion: debe ser una de {', '.join(PUBLICACIONES)}")
    en_actions = d.get("en_actions", False)
    if not isinstance(en_actions, bool):
        raise ErrorProyecto(f"{donde}.en_actions: debe ser true o false")
    bloques = d.get("bloques", [])
    if not isinstance(bloques, list) or not all(isinstance(b, str) and re.fullmatch(r"[a-z0-9-]+", b) for b in bloques):
        raise ErrorProyecto(f"{donde}.bloques: debe ser una lista de nombres (minúsculas, p. ej. «web»)")
    autonomia = d.get("autonomia", AUTONOMIA_POR_DEFECTO)
    if type(autonomia) is not int or autonomia not in AUTONOMIAS:  # bool y 1.0 no valen
        raise ErrorProyecto(f"{donde}.autonomia: debe ser un entero de 0 a 3")
    spec_xs = d.get("spec_xs_sin_aprobacion", False)
    if type(spec_xs) is not bool:
        raise ErrorProyecto(f"{donde}.spec_xs_sin_aprobacion: debe ser true o false")
    fusion = d.get("fusion_automatica", False)
    if type(fusion) is not bool:
        raise ErrorProyecto(f"{donde}.fusion_automatica: debe ser true o false")
    web = _url(d["web"], f"{donde}.web") if d.get("web") else ""
    preview = d.get("preview", False)
    if type(preview) is not bool:
        raise ErrorProyecto(f"{donde}.preview: debe ser true o false")
    if preview and not WEB_WORKERS.fullmatch(web):
        raise ErrorProyecto(f"{donde}.preview: exige «web» de la forma https://<worker>.<subdominio>.workers.dev")
    return DatosProyecto(clave, _texto(d["repo"], f"{donde}.repo"), web, tuple(tests), publicacion, en_actions, tuple(bloques),
                         _cloudflare(d.get("cloudflare", {}), f"{donde}.cloudflare"),
                         autonomia, spec_xs, preview, tuple(rutas), checks, fusion,
                         _e2e(d.get("e2e"), f"{donde}.e2e"))


def validar(datos) -> ConfigProyecto:
    raiz = _objeto(datos, "proyecto.json", ("schema_version", "jira", "proyectos"), ("jira", "proyectos"))
    schema_version = raiz.get("schema_version", VERSION_ESQUEMA)  # sin campo = contrato legado v1
    if type(schema_version) is not int or schema_version != VERSION_ESQUEMA:
        raise ErrorProyecto(f"proyecto.json.schema_version: versión no compatible ({schema_version!r}); soportada: {VERSION_ESQUEMA}")
    jira = _objeto(raiz["jira"], "jira", ("sitio", "board"), ("sitio", "board"))
    lista = raiz["proyectos"]
    if not isinstance(lista, list) or not lista:
        raise ErrorProyecto("proyectos: debe ser una lista con al menos un proyecto")
    proyectos = tuple(_proyecto(p, f"proyectos[{i}]") for i, p in enumerate(lista))
    claves = [p.clave for p in proyectos]
    if len(set(claves)) != len(claves):
        raise ErrorProyecto("proyectos: hay claves repetidas")
    return ConfigProyecto(_url(jira["sitio"], "jira.sitio"), _texto(jira["board"], "jira.board"), proyectos,
                          schema_version)


def cargar(ruta: Path = RUTA) -> ConfigProyecto:
    try:
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise ErrorProyecto(f"Falta {ruta}: copia config/proyecto.ejemplo.json y rellénalo") from e
    except (OSError, ValueError) as e:
        raise ErrorProyecto(f"{ruta}: no se puede leer como JSON ({e})") from e
    return validar(datos)


if __name__ == "__main__":
    try:
        cfg = cargar()
        valores = {"sitio": cfg.sitio, "board": cfg.board,
                   "clave": cfg.proyectos[0].clave, "web": cfg.proyectos[0].web}
        valores["publicacion"] = "\n".join(f"{k}={v}" for k, v in salidas_publicacion(cfg.proyectos[0]).items())
        if len(sys.argv) != 2 or sys.argv[1] not in valores:
            sys.exit(f"Uso: config_proyecto.py {'|'.join(valores)}")
        print(valores[sys.argv[1]])
    except ErrorProyecto as e:
        sys.exit(str(e))
