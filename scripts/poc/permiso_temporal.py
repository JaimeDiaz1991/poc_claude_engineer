"""ARQ-433: PoC en modo sombra de una autorización temporal del propietario. Puro: sin red ni escrituras.

Nadie lo importa: no fusiona, no toca GitHub ni Jira y no cambia ninguna puerta. El nombre lleva
«permiso» a propósito: así `riesgo.py` lo deja reservado a una persona."""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import riesgo  # noqa: E402

VERSION = 1
DURACION_MAXIMA = timedelta(hours=72)
PROYECTOS = ("ARQ", "BOLO")
TALLAS = ("XS", "S")
CHECKS_EXIGIDOS = {"ARQ": ("tests", "revision-claude"), "BOLO": ("tests",)}
CLAVES_PERMISO = {"version", "origen", "activado_utc", "fin_utc", "revocado_utc", "meta_alcanzada_utc",
                  "proyectos", "tallas"}
# Además de lo reservado por ARQ-321. Ningún permiso las abre.
RUTAS_EXCLUIDAS = (
    "*autoriza*", "*caducidad*", "*permiso*", "*segur*", "*security*", "*privacidad*", "*escaneo*",
    "*publica*", "*cuota*", "*concurren*", "*ruleset*", "*codeowners*",
    # Motor y plantillas: enteros, sin clasificar fichero a fichero. Y los tests que hacen cumplir protecciones
    "scripts/*", "plantillas/*", "*gitleaks*", "tests/test_ci*", "tests/test_guardarrailes*", "tests/test_workflow*",
    "tests/test_revision*", "tests/test_despachador*", "tests/test_guia_factoria*", "tests/test_traspasos*",
    "docs/checklist-revision.md", "*gemfile*", "*cargo.*", "*go.mod", "*go.sum")


def _utc(texto) -> datetime:
    momento = datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    if momento.tzinfo is None:
        raise ValueError("instante sin zona horaria")
    return momento.astimezone(timezone.utc)


def _sha(texto) -> str | None:
    return texto if isinstance(texto, str) and re.fullmatch(r"[0-9a-f]{40}", texto) else None


def causas_permiso(permiso, ahora: datetime) -> list[str]:
    """Por defecto deniega: solo una lista vacía significa permiso vigente."""
    if not permiso:
        return ["permiso ausente"]
    try:
        if sobran := set(permiso) - CLAVES_PERMISO:
            return [f"permiso con campos no admitidos ({len(sobran)})"]
        inicio, fin = _utc(permiso["activado_utc"]), _utc(permiso["fin_utc"])
        causas = []
        if type(permiso["version"]) is not int or permiso["version"] != VERSION:
            causas.append("versión del permiso no admitida")
        if permiso["origen"] != "propietario":
            causas.append("el permiso no viene del propietario")
        if permiso.get("revocado_utc") is not None:
            causas.append("permiso revocado")
        if not timedelta() < fin - inicio <= DURACION_MAXIMA:
            causas.append("duración del permiso fuera de (0, 72 h]")
        if ahora < inicio:
            causas.append("permiso aún no activo")
        if ahora >= fin:
            causas.append("permiso vencido")
        if (meta := permiso.get("meta_alcanzada_utc")) is not None and ahora >= _utc(meta):
            causas.append("permiso terminado: mejora significativa alcanzada")
        for campo, admitidos in (("proyectos", PROYECTOS), ("tallas", TALLAS)):
            if not isinstance(permiso[campo], list) or not permiso[campo] or set(permiso[campo]) - set(admitidos):
                causas.append(f"ámbito de {campo} no admitido")
        return causas
    except (KeyError, TypeError, ValueError, AttributeError):
        return ["permiso incompleto o ilegible"]


def causas_diff(candidato, rutas_altas=()) -> list[str]:
    """Filtro estático del diff: reservado, excluido, ilegible o demasiado grande."""
    try:
        ficheros = [(ruta, lineas) for ruta, lineas in candidato["ficheros"]]
        borrados = candidato.get("borrados")
        if borrados is not None and not (isinstance(borrados, list) and all(isinstance(r, str) for r in borrados)):
            raise ValueError("borrados")
        if not ficheros or not all(isinstance(r, str) and r and type(n) is int for r, n in ficheros):
            raise ValueError("diff")
    except (KeyError, TypeError, ValueError):
        return ["no se pudo leer el diff"]
    politica = {"rutas_altas": tuple(rutas_altas)}
    if borrados is not None:
        politica["borrados"] = set(borrados)
    causas = riesgo.reservados(ficheros, politica)
    if excluidas := [r for r, _ in ficheros if any(fnmatchcase(r.lower(), p) for p in RUTAS_EXCLUIDAS)]:
        causas.append(f"ruta excluida de la autorización: {', '.join(excluidas[:3])}")
    # Quitar líneas de un test puede desarmar una protección; sin el dato, cualquier cambio cuenta
    if recortados := [r for r, _ in ficheros if fnmatchcase(r.lower(), "*test*")
                      and (borrados is None or r in borrados)]:
        causas.append(f"tests recortados: {', '.join(recortados[:3])}")
    if any(n < 0 for _, n in ficheros):
        causas.append("diff no legible: binarios")
    if (total := riesgo._lineas(ficheros)) > 600:
        causas.append(f"diff no acotado ({total} líneas)")
    return causas


def causas_candidato(candidato, permiso, rutas_altas=()) -> list[str]:
    if not isinstance(candidato, dict):
        return ["falta el candidato"]
    causas = causas_diff(candidato, rutas_altas)
    proyecto, ticket = candidato.get("proyecto"), str(candidato.get("ticket") or "")
    ambito = permiso if isinstance(permiso, dict) else {}
    if proyecto not in PROYECTOS or proyecto not in (ambito.get("proyectos") or []):
        causas.append("proyecto fuera del ámbito")
    if not re.fullmatch(rf"{re.escape(str(proyecto))}-\d+", ticket):
        causas.append("el ticket no es del proyecto")
    if candidato.get("talla") not in TALLAS or candidato.get("talla") not in (ambito.get("tallas") or []):
        causas.append("talla fuera del ámbito o desconocida")
    if candidato.get("ticket_propio") is not True or candidato.get("pr_propio") is not True:
        causas.append("sin ticket y PR propios acreditados")
    head = _sha(candidato.get("head_sha"))
    if not head:
        causas.append("falta el SHA de HEAD")
    evidencias = {}
    for nombre in ("checks", "revision", "aceptacion"):
        dato = candidato.get(nombre)
        evidencias[nombre] = dato if isinstance(dato, dict) else {}
        if not evidencias[nombre]:
            causas.append(f"falta {nombre}")
        elif evidencias[nombre].get("sha") != head:
            causas.append(f"{nombre} es de otro SHA")
    estados = evidencias["checks"].get("estados")
    estados = estados if isinstance(estados, dict) else {}
    if faltan := [c for c in CHECKS_EXIGIDOS.get(proyecto, ("tests",)) if c not in estados]:
        causas.append(f"faltan checks: {', '.join(faltan)}")
    if not estados or any(v != "success" for v in estados.values()):
        causas.append("hay checks sin éxito")
    if evidencias["revision"].get("independiente") is not True:
        causas.append("la revisión no es independiente")
    if not riesgo._aprobado(str(evidencias["revision"].get("veredicto") or "")):
        causas.append("el revisor no ha aprobado")
    if evidencias["aceptacion"].get("resultado") != "ok":
        causas.append("sin validación de aceptación «ok»")
    return causas


def evaluar(candidato, permiso, ahora: str, rutas_altas=()) -> dict:
    """Decisión simulada y su evidencia. `rutas_altas` viene de la configuración, nunca del candidato."""
    try:
        instante = _utc(ahora)
        causas = causas_permiso(permiso, instante) + causas_candidato(candidato, permiso, rutas_altas)
    except (TypeError, ValueError, AttributeError):
        instante, causas = None, ["dato ilegible"]
    datos = candidato if isinstance(candidato, dict) else {}
    vigente = permiso if isinstance(permiso, dict) else {}
    parte = lambda n: datos.get(n) if isinstance(datos.get(n), dict) else {}  # noqa: E731
    return {
        "modo": "sombra", "version": VERSION, "decision": "no_elegible" if causas else "elegible",
        "causas": causas, "evaluado_utc": instante.isoformat() if instante else None,
        "vigencia": {k: vigente.get(k) for k in ("activado_utc", "fin_utc", "revocado_utc")},
        "ambito": {k: vigente.get(k) for k in ("proyectos", "tallas")},
        "ticket": datos.get("ticket"), "sha": _sha(datos.get("head_sha")),
        "checks": parte("checks").get("estados"), "aceptacion": parte("aceptacion").get("resultado"),
        "revisor_aprueba": riesgo._aprobado(str(parte("revision").get("veredicto") or "")),
    }


def minutos(eventos: dict, desde: str, hasta: str) -> float | None:
    """None = no observado (nunca cero)."""
    if not eventos.get(desde) or not eventos.get(hasta):
        return None
    valor = (_utc(eventos[hasta]) - _utc(eventos[desde])).total_seconds() / 60
    return round(valor, 1) if valor >= 0 else None


TRAMOS = {"aprobacion": ("listo_utc", "fusion_utc"), "ci": ("ci_inicio_utc", "ci_fin_utc"),
          "aceptacion": ("aceptacion_inicio_utc", "aceptacion_fin_utc"),
          "cuota": ("cuota_inicio_utc", "cuota_fin_utc"), "total_sin_separar": ("aviso_utc", "fusion_utc")}


def _suma(valores: list) -> dict:
    vistos = [v for v in valores if v is not None]
    return {"minutos": round(sum(vistos), 1) if vistos else None, "observados": len(vistos),
            "desconocidos": len(valores) - len(vistos)}


def informe(registros: list[dict], permiso, rutas_altas=None) -> dict:
    """Cada registro: candidato, `evaluado_utc` y `eventos`. Las esperas se cuentan por separado."""
    filas = []
    for r in registros:
        candidato = r["candidato"]
        extra = (rutas_altas or {}).get(candidato.get("proyecto"), ())
        decision = evaluar(candidato, permiso, r.get("evaluado_utc"), extra)
        eventos = r.get("eventos") or {}
        filas.append({"ticket": candidato.get("ticket"), "pr": candidato.get("pr"),
                      "decision": decision["decision"], "causas": decision["causas"],
                      "diff_candidato": candidato.get("talla") in TALLAS and not causas_diff(candidato, extra),
                      "esperas": {t: minutos(eventos, *p) for t, p in TRAMOS.items()}})
    grupos = {"todos": filas, "elegibles": [f for f in filas if f["decision"] == "elegible"],
              "candidatos_por_diff": [f for f in filas if f["diff_candidato"]]}
    return {"modo": "sombra", "version": VERSION, "filas": filas,
            "resumen": {n: {"prs": len(g), "esperas": {t: _suma([f["esperas"][t] for f in g]) for t in TRAMOS}}
                        for n, g in grupos.items()},
            # Solo la aprobación observada de un PR elegible es tiempo que el permiso habría evitado
            "evitable": _suma([f["esperas"]["aprobacion"] for f in grupos["elegibles"]])}


if __name__ == "__main__":
    datos = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(json.dumps(informe(datos["registros"], datos.get("permiso")), ensure_ascii=False, indent=2))
