"""ARQ-98: retrospectiva de tickets fallidos. Ejecución corta y sin herramientas del agente principal,
comentario en Jira y, como mucho una vez por semana, un PR (que nunca se fusiona solo) con las lecciones."""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Callable

INSTRUCCIONES = Path(__file__).resolve().with_name("retrospectiva.md")
CAUSAS = ("spec-ambigua", "falta-de-contexto", "regla-ausente", "limite-del-modelo", "entorno", "otra")
DESTINOS = ("CLAUDE.md", "FACTORY_RULES.md", "docs/plantilla-spec.md",
            "scripts/refinar-spec.md", "scripts/retrospectiva.md")
LECCIONES = "docs/lecciones.md"
SECCION = "## Lecciones de la factoría"
TOPE = 0.30  # $eq por retrospectiva
CADA = dt.timedelta(days=7)
SIN_HERRAMIENTAS = ("Bash", "Read", "Write", "Edit", "NotebookEdit", "Glob", "Grep", "Agent", "Task",
                    "Skill", "WebFetch", "WebSearch")
_PRIVADO = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|\b(?:sk-|gh[opsu]_|github_pat_|ATATT)[\w=-]{8,}|\bAKIA[0-9A-Z]{16}\b|(?i:bearer)\s+[\w.~+/=-]{8,}"
                      r"|\b[A-Za-z0-9_+=-]{32,}\b|(?:/Users|/home)/[^\s:'\"]+")


def limpio(texto, limite: int = 500) -> str:
    """Una sola línea, sin correos, tokens ni rutas locales (acaba en un repo público)."""
    return _PRIVADO.sub("[oculto]", " ".join(str(texto).split()))[:limite]


def prompt(t: dict, motivo: str, log_texto: str, diff: str) -> str:
    datos = {"clave": t["clave"], "resumen": t.get("resumen"), "descripcion": str(t.get("descripcion"))[:3000],
             "comentarios": str(t.get("comentarios"))[-3000:], "motivo": motivo[:2000],
             "log": log_texto[-4000:], "diff": diff[:8000]}
    return f"{INSTRUCCIONES.read_text()}\n## Datos\n\n{json.dumps(datos, ensure_ascii=False)}\n"


def interpretar(texto: str) -> dict:
    """La respuesta del agente (dato no fiable) validada. ValueError si no es el JSON pedido."""
    datos = json.JSONDecoder().raw_decode(texto[texto.index("{"):])[0]
    causa = datos.get("causa") if datos.get("causa") in CAUSAS else "otra"
    p = datos.get("propuesta")
    propuesta = None
    if isinstance(p, dict) and p.get("fichero") in DESTINOS and str(p.get("linea") or "").strip():
        linea = limpio(p["linea"], 300).lstrip("#-* ").replace("<!--", "").replace("{", "(").replace("}", ")")
        propuesta = {"fichero": p["fichero"], "linea": linea}
    return {"causa": causa, "analisis": limpio(datos.get("analisis", ""), 800), "propuesta": propuesta}


def comentario(r: dict, a_pr: bool) -> str:
    texto = f"🔁 Retrospectiva\n\nCausa: {r['causa']}\n{r['analisis']}"
    if r["propuesta"]:
        texto += f"\n\nPropuesta para {r['propuesta']['fichero']}: {r['propuesta']['linea']}"
        if a_pr:
            texto += "\n(Irá en el PR semanal de lecciones, riesgo alto: lo revisa una persona.)"
    return texto


def leer_cola(cola: Path) -> list[dict]:
    try:
        lineas = cola.read_text().splitlines()
    except OSError:
        return []
    entradas = []
    for linea in lineas:
        try:
            entradas.append(json.loads(linea))
        except json.JSONDecodeError:  # una línea corrupta no detiene los PR siguientes
            print(f"Lección ilegible en {cola.name}, se descarta", file=sys.stderr)
    return entradas


def encolar(cola: Path, t: dict, r: dict, enlace: str, ahora: dt.datetime) -> None:
    with open(cola, "a") as f:
        f.write(json.dumps({"fecha": ahora.isoformat(timespec="seconds"), "clave": t["clave"],
                            "enlace": enlace, **r}, ensure_ascii=False) + "\n")


def toca_publicar(cola: Path, marca: Path, ahora: dt.datetime) -> bool:
    """Hay lecciones con una semana de antigüedad y no se abrió otro PR en los últimos 7 días."""
    pendientes = leer_cola(cola)
    if not pendientes or ahora - dt.datetime.fromisoformat(pendientes[0]["fecha"]) < CADA:
        return False
    try:
        return ahora - dt.datetime.fromisoformat(marca.read_text().strip()) >= CADA
    except (OSError, ValueError):
        return True


def aplicar(raiz: Path, lecciones: list[dict]) -> None:
    registro = raiz / LECCIONES
    texto = registro.read_text() if registro.exists() else "# Lecciones de la factoría\n"
    for e in lecciones:
        p = e.get("propuesta")
        texto += (f"\n- {e['fecha'][:10]} [{e['clave']}]({e['enlace']}) · {e['causa']}: {e['analisis']}"
                  + (f" → `{p['fichero']}`" if p else ""))
        if p and p["fichero"] in DESTINOS:
            destino = raiz / p["fichero"]
            actual = destino.read_text()
            if p["linea"] in actual:
                continue
            if SECCION not in actual:
                actual = f"{actual.rstrip()}\n\n{SECCION}\n"
            destino.write_text(actual.replace(SECCION + "\n", f"{SECCION}\n\n- {p['linea']} ({e['clave']})\n", 1))
    registro.write_text(texto + "\n")


def publicar_semanal(repo: Path, cola: Path, marca: Path, ahora: dt.datetime, sh: Callable) -> str:
    """Abre el PR agrupado si toca y devuelve su URL. Nunca lo fusiona ni activa auto-merge."""
    if not toca_publicar(cola, marca, ahora):
        return ""
    lecciones = leer_cola(cola)
    marca.write_text(ahora.isoformat(timespec="seconds"))  # antes: un fallo no abre PR en cada pasada
    rama = f"lecciones-{ahora:%Y%m%d-%H%M}"
    base = Path(tempfile.mkdtemp(prefix="lecciones-"))
    ruta = base / "wt"
    try:
        sh("git", "fetch", "origin", "main", cwd=repo)
        sh("git", "worktree", "add", "-b", rama, str(ruta), "origin/main", cwd=repo)
        aplicar(ruta, lecciones)
        sh("git", "add", "-A", cwd=ruta)
        sh("git", "commit", "-m", f"Lecciones de la factoría ({len(lecciones)} tickets)", cwd=ruta)
        sh("git", "push", "-u", "origin", rama, cwd=ruta, timeout=300)
        url = sh("gh", "pr", "create", "--base", "main", "--head", rama,
                 "--title", f"[riesgo alto] Lecciones de la factoría ({ahora:%Y-%m-%d})", "--body",
                 "Cambios propuestos al arnés por las retrospectivas de tickets fallidos.\n\n"
                 "⚠️ Riesgo alto: requiere revisión y fusión humanas.\n\n"
                 + "\n".join(f"- {e['clave']}: {e['causa']}" for e in lecciones), cwd=ruta)
        cola.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n"
                                for e in leer_cola(cola)[len(lecciones):]))
        return url
    finally:
        sh("git", "worktree", "remove", "--force", str(ruta), cwd=repo, check=False)
        sh("git", "branch", "-D", rama, cwd=repo, check=False)
        shutil.rmtree(base, ignore_errors=True)
