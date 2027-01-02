#!/usr/bin/env python3
"""Documentación viva (ARQ-268): genera, comprueba y analiza el impacto en la documentación. Sin dependencias.

  python3 scripts/documentacion.py generar                 # diagramas SVG e inventario (determinista)
  python3 scripts/documentacion.py comprobar               # lo que exige el check «tests» (tests/test_documentacion.py)
  python3 scripts/documentacion.py impacto [--base REF] [--estricto]   # qué documentación afecta tu rama
  python3 scripts/documentacion.py vista [FICHERO]         # HTML como lo pinta GitHub (usa `gh`)
  python3 scripts/documentacion.py consumo --logs DIR      # refresca docs/datos/consumo.json (solo en local)

Política y gramática visual: docs/documentacion-viva.md.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import statistics
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

import diagramas  # noqa: E402

DATOS = Path("docs/datos/consumo.json")
INVENTARIO = Path("docs/generado/inventario.md")
ASSETS = Path("docs/assets")
MAX_SVG = 40_000          # bytes por diagrama
MAX_ASSETS = 400_000      # bytes en total
FASES = (("completa", "Construcción"), ("validacion", "Validación"), ("correccion", "Corrección"),
         ("refinado", "Refinado de la spec"), ("retrospectiva", "Retrospectiva"),
         ("diagnostico", "Diagnóstico"))
MERMAID = ("flowchart", "sequenceDiagram", "stateDiagram-v2")

# Área → (ficheros que la definen, documentos donde se explica). Basta con tocar uno de los documentos.
IMPACTO = {
    "agentes": ((".claude/agents/*", "scripts/prompt-agente.md", "scripts/traspasos.py"),
                ("docs/arquitectura/agentes-y-contexto.md", "docs/flujo-de-trabajo.md")),
    "skills": ((".claude/skills/*", ".claude/skills.lock.json"), ("docs/skills.md",)),
    "motores": (("scripts/motores.py", "scripts/motor_*.py", "scripts/revision_opencode.py", "opencode.json"),
                ("docs/arquitectura/motores-y-recuperacion.md", "docs/despachador.md")),
    "despachador": (("scripts/despachador.py", "scripts/bucles.py", "scripts/validador.py", "scripts/vigia.py"),
                    ("docs/despachador.md", "docs/flujo-de-trabajo.md", "docs/arquitectura/README.md",
                     "docs/ritmo-y-presupuesto.md")),
    "riesgo y reglas": (("scripts/riesgo.py", "FACTORY_RULES.md"), ("FACTORY_RULES.md", "docs/seguridad.md")),
    "contrato de proyecto": (("scripts/config_proyecto.py", "config/proyecto*.json", "scripts/init-proyecto.py",
                              "scripts/doctor.py", "plantillas/*"),
                             ("docs/config-proyecto.md", "docs/adoptar-en-un-proyecto.md")),
    "ritmo": (("config/despachador.json", "scripts/config_despachador.py", "scripts/horarios.py"),
              ("docs/ritmo-y-presupuesto.md", "docs/despachador.md")),
    "costes": (("config/tarifas.json", "scripts/gasto.py", "scripts/costes.py", "scripts/cuadre.py"),
               ("docs/costes.md", "docs/ritmo-y-presupuesto.md")),
    "traza": (("scripts/traza.py",), ("docs/traza.md",)),
    "PoC de reconciliación": (("scripts/poc/arq412_reconciliacion.py", "scripts/guardian.py"),
                              ("docs/innovacion/poc/ARQ-412-reconciliacion.md",
                               "docs/adr/ADR-412-reconciliacion-por-etapas.md")),
    "supervisor operativo": (("scripts/supervisor.py", "scripts/telemetria_capacidad.py",
                              "scripts/ficha_canario.py", "tests/test_supervisor.py", "scripts/guardian.py",
                              "scripts/resolutor.py", "scripts/vigia.py", "scripts/ritmo_entregas.py",
                              "scripts/metricas_factoria.py"),
                             ("docs/supervisor-operativo.md", "docs/diagnostico-oficina.md",
                              "docs/evaluar-factoria.md", "docs/laboratorio-innovacion.md",
                              "docs/arquitectura/README.md")),
    "oficina": (("scripts/oficina*.py", "oficina/*"), ("docs/despachador.md", "docs/oficina-mac.md")),
    "publicación": ((".github/workflows/publicar.yml", "examples/*/scripts/publicar.sh"), ("docs/publicacion.md",)),
    "puerta de CI": ((".github/workflows/ci.yml", ".github/workflows/revision-claude.yml",
                      ".github/workflows/dependabot-automerge.yml"), ("docs/seguridad.md",)),
    "documentación": (("scripts/documentacion.py", "scripts/diagramas.py"), ("docs/documentacion-viva.md",)),
}
RE_NO_APLICA = re.compile(r"^Docs: no aplica[ \t]*[-—:][ \t]*(\S.+)$", re.M)


# --- Instantánea de consumo ---------------------------------------------------------------------
def resumir_consumo(registros: list[dict], caso: str, version: str) -> dict:
    """Agrega consumo.jsonl sin textos ni rutas. Los registros sin «motor» y con coste son de Claude (previos al campo)."""
    motor = lambda x: x.get("motor") or "claude"
    fase = lambda x: x.get("fase") or "completa"
    claude = [x for x in registros if motor(x) == "claude"]
    fases = [{"nombre": nombre, "llamadas": len(v), "coste": round(sum(x["coste"] or 0 for x in v), 2)}
             for clave, nombre in FASES for v in [[x for x in claude if fase(x) == clave]] if v]
    tallas = []
    for t in ("XS", "S", "M", "L"):
        v = [x for x in claude if x.get("motor") and fase(x) == "completa" and x.get("talla") == t and not x.get("limite")
             and x.get("resultado") != "espera"]  # ARQ-312: un apartado no es un intento
        if len(v) >= 10:  # con menos muestras, los percentiles no dicen nada
            costes = [x["coste"] for x in v]
            q = statistics.quantiles(costes, n=4, method="inclusive")
            tallas.append({"talla": t, "n": len(v), "ok": sum(x.get("resultado") in ("ok", "aviso_e2e") for x in v),
                           "p25": round(q[0], 2), "mediana": round(q[1], 2), "p75": round(q[2], 2),
                           "coste_total": round(sum(costes), 2),
                           "coste_fallido": round(sum(x["coste"] for x in v if x.get("resultado") not in ("ok", "aviso_e2e")), 2),
                           "minutos": round(statistics.median(x["minutos"] for x in v), 1)})
    tokens = {k: 0 for k in ("entrada", "salida", "cache_lectura", "cache_creacion")}
    con_tokens = [x for x in claude if isinstance(x.get("tokens"), dict)]
    for x in con_tokens:
        for k in tokens:
            tokens[k] += x["tokens"].get(k) or 0
    otros = []
    for m in ("codex", "opencode"):
        v = [x for x in registros if x.get("motor") == m]
        otros.append({"motor": m, "llamadas": len(v), "coste": round(sum(x["coste"] or 0 for x in v), 4)})
    del_caso = [x for x in registros if x["clave"] == caso]
    completa = next(x for x in del_caso if fase(x) == "completa")
    vistos: dict[str, int] = {}
    pasos = []
    for x in del_caso:
        f = {"completa": "construccion"}.get(fase(x), fase(x))
        vistos[f] = vistos.get(f, 0) + 1
        etiqueta = {"construccion": "Construcción", "validacion": "Validación", "correccion": "Corrección"}[f]
        pasos.append({"id": f if vistos[f] == 1 else f"{f}-{vistos[f]}", "tipo": f,
                      "etiqueta": etiqueta + (f" {vistos[f]}" if f == "validacion" else ""),
                      "coste": x["coste"], "minutos": x.get("minutos"), "tokens": x.get("tokens"),
                      "resultado": x.get("validacion") or x.get("resultado") or "ok"})
    return {"nota": "Instantánea agregada de logs/consumo.jsonl. Se refresca con: python3 scripts/documentacion.py consumo",
            "desde": min(x["inicio"] for x in registros)[:10], "hasta": max(x["inicio"] for x in registros)[:10],
            "registros": len(registros), "limites_de_uso": sum(bool(x.get("limite")) for x in registros),
            "claude": {"fases": fases, "tallas": tallas, "tokens": {"llamadas": len(con_tokens), **tokens}},
            "otros_motores": otros,
            "caso": {"clave": caso, "talla": completa["talla"], "motor": completa["motor"], "modelo": completa["modelo"],
                     "tope": completa["tope"], "version": version, "pasos": pasos}}


# --- Generación ---------------------------------------------------------------------------------
def _despachador():
    import despachador  # tardío: solo hace falta para leer TALLAS
    return despachador


def _partir():
    spec = importlib.util.spec_from_file_location("sincronizar_agentes", RAIZ / "scripts" / "sincronizar-agentes.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo.partir


def disparadores(yaml: str) -> list[str]:
    """Claves de primer nivel bajo «on:» (sin parser de YAML: nuestros workflows usan sangría de 2)."""
    bloque = re.search(r"^on:\n((?:(?:[ #].*)?\n)*)", yaml, re.M)
    return re.findall(r"^  ([a-z_]+):", bloque.group(1), re.M) if bloque else []


def inventario(raiz: Path = RAIZ) -> str:
    import config_despachador
    import config_proyecto
    import motores
    import riesgo
    import traspasos
    import traza
    despachador = _despachador()
    num = lambda v: f"{v:.2f}".replace(".", ",")
    partir = _partir()
    s = ["<!-- GENERADO por scripts/documentacion.py: no lo edites a mano. -->", "", "# Inventario de la factoría", "",
         "Leído del código y la configuración. Si no coincide, el check `tests` falla; se regenera con "
         "`python3 scripts/documentacion.py generar`.", ""]

    def tabla(titulo, fuente, cabecera, filas):
        s.extend([f"## {titulo}", "", f"Fuente: [`{fuente}`](../../{fuente})", "", "| " + " | ".join(cabecera) + " |",
                  "|" + "---|" * len(cabecera)])
        s.extend("| " + " | ".join(str(c).replace("|", "\\|") for c in f) + " |" for f in filas)
        s.append("")

    filas = []
    for f in sorted((raiz / ".claude" / "agents").glob("*.md")):
        datos, _ = partir(f.read_text(encoding="utf-8"))
        filas.append((f"[`{f.stem}`](../../.claude/agents/{f.name})", datos["description"], datos.get("tools", "todas")))
    tabla("Agentes", ".claude/agents", ("Agente", "Para qué", "Herramientas"), filas)
    tabla("Motores", "scripts/motores.py", ("Motor", "Tallas que admite", "Política de coste", "Adaptador", "No atiende prioridad"),
          [(f"`{c.nombre}`", ", ".join(c.tallas) if c.tallas else "todas las despachables", f"`{c.coste}`",
            f"`{c.adaptador}`", ", ".join(c.prioridades_excluidas) or "—") for c in motores.CONTRATOS.values()])
    orden = config_despachador.cargar(raiz / "config/despachador.json", {}).motores_auto
    tabla("Preferencia en Auto", "config/despachador.json", ("Configuración del repo", "Orden"),
          [("motores_auto", " → ".join(f"`{motor}`" for motor in orden))])
    tabla("Límites de encadenado", "scripts/despachador.py", ("Límite", "Valor"),
          [("Tickets por pasada", despachador.TICKETS_POR_PASADA),
           ("Tiempo para iniciar otro ticket (min)", f"{despachador.PASADA_MAX.total_seconds() / 60:g}")])
    tabla("Tallas", "scripts/despachador.py", ("Etiqueta", "Coste estimado ($eq)", "Tope ($eq)", "Flujo"),
          [(f"`{k}`", num(t.coste_medio), num(t.tope), t.flujo) for k, t in despachador.TALLAS.items()])
    tabla("Checkpoints de una ejecución", "scripts/traspasos.py", ("Fase", "Puede pasar a"),
          [(f"`{f}`", ", ".join(f"`{x}`" for x in traspasos.FASES if x in traspasos.TRANSICIONES[f]) or "—")
           for f in traspasos.FASES])
    tabla("Etapas de la traza", "scripts/traza.py", ("Orden", "Etapa"),
          [(i, f"`{e}`") for i, e in enumerate(traza.ETAPAS, 1)])
    tabla("Riesgo alto por ruta", "scripts/riesgo.py", ("Motivo", "Patrones"),
          [(m, " ".join(f"`{p}`" for p in ps)) for m, ps in riesgo.RUTAS_ALTAS.items()])
    lock = json.loads((raiz / ".claude" / "skills.lock.json").read_text(encoding="utf-8"))
    tabla("Skills", ".claude/skills.lock.json", ("Skill", "Fuente", "Versión"),
          [(f"[`{k}`](../../.claude/skills/{k}/SKILL.md)", v["fuente"], f"`{v['version'][:12]}`") for k, v in sorted(lock.items())])
    filas = []
    for f in sorted((raiz / ".github" / "workflows").glob("*.yml")):
        texto = f.read_text(encoding="utf-8")
        nombre = re.search(r"^name: *(.+)$", texto, re.M).group(1)
        filas.append((f"[`{f.name}`](../../.github/workflows/{f.name})", nombre, ", ".join(f"`{d}`" for d in disparadores(texto))))
    tabla("Workflows", ".github/workflows", ("Fichero", "Nombre", "Se dispara con"), filas)
    tabla("Proyectos consumidores", "config/proyecto.json", ("Clave", "Autonomía", "Publicación"),
          [(f"`{p.clave}`", p.autonomia, f"`{p.publicacion}`") for p in config_proyecto.cargar().proyectos])
    return "\n".join(s)


def esperado(raiz: Path = RAIZ) -> dict[Path, str]:
    """Ruta relativa → contenido de todo lo generado."""
    import config_despachador
    import motores
    datos = json.loads((raiz / DATOS).read_text(encoding="utf-8"))
    topes = {t.nombre: t.tope for t in _despachador().TALLAS.values()}
    filas = [{**f, "tope": topes[f["talla"]]} for f in datos["claude"]["tallas"]]
    orden = config_despachador.cargar(raiz / "config/despachador.json", {}).motores_auto
    codex = ("preferido en Auto" if orden[0] == "codex" else
             "alternativa en Auto" if "codex" in orden else "elección explícita")
    nombres = {"claude": ("Claude", "por defecto"), "codex": ("Codex", codex),
               "opencode": ("opencode", "Ollama en local")}
    lista = [{"nombre": nombres.get(m, (m, ""))[0], "linea": nombres.get(m, ("", "adaptador propio"))[1]} for m in motores.CONTRATOS]
    if len(lista) > 3:
        raise SystemExit("El diagrama de arquitectura solo tiene sitio para 3 motores: amplía diagramas.arquitectura().")
    periodo = f"{datos['desde']} a {datos['hasta']}"
    locales = ", ".join(motores.CONTRATOS["opencode"].tallas)
    salida: dict[Path, str] = {}
    for tema in diagramas.TEMAS:
        for nombre, pinta in (("viaje", lambda t, a: diagramas.viaje(t, a, datos["caso"])),
                              ("arquitectura", lambda t, a: diagramas.arquitectura(t, a, lista)),
                              ("recuperacion", lambda t, a: diagramas.recuperacion(t, a, locales))):
            salida[ASSETS / f"{nombre}-{tema}.svg"] = pinta(tema, True)
            salida[ASSETS / f"{nombre}-estatico-{tema}.svg"] = pinta(tema, False)
        salida[ASSETS / f"coste-fases-{tema}.svg"] = diagramas.barras_fase(tema, False, datos["claude"]["fases"], periodo)
        salida[ASSETS / f"coste-tallas-{tema}.svg"] = diagramas.tallas(tema, False, filas)
    salida[INVENTARIO] = inventario(raiz)
    return salida


def generar(raiz: Path = RAIZ) -> list[Path]:
    """Escribe solo lo que cambia y retira los SVG que ya nadie genera."""
    todo, cambiados = esperado(raiz), []
    for ruta, texto in todo.items():
        destino = raiz / ruta
        if not destino.exists() or destino.read_text(encoding="utf-8") != texto:
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(texto, encoding="utf-8")
            cambiados.append(ruta)
    for f in (raiz / ASSETS).glob("*.svg"):
        if f.relative_to(raiz) not in todo and "GENERADO por scripts/documentacion.py" in f.read_text(encoding="utf-8"):
            f.unlink()
            cambiados.append(f.relative_to(raiz))
    return cambiados


# --- Comprobación -------------------------------------------------------------------------------
def documentos(raiz: Path = RAIZ) -> list[Path]:
    return [raiz / f for f in ("README.md", "CONTRIBUTING.md", "USER_GUIDE.md", "MISSION.md", "FACTORY_RULES.md")
            if (raiz / f).exists()] + sorted((raiz / "docs").rglob("*.md"))


def sin_codigo(texto: str) -> str:
    return re.sub(r"`[^`\n]*`", "", re.sub(r"^ *```.*?^ *```", "", texto, flags=re.S | re.M))


def anclas(texto: str) -> set[str]:
    """Anclas que GitHub crea para los encabezados, más las explícitas."""
    salida: set[str] = set(re.findall(r'<a (?:id|name)="([^"]+)"', texto))
    cuerpo = re.sub(r"^ *```.*?^ *```", "", texto, flags=re.S | re.M)
    for titulo in re.findall(r"^#{1,6} +(.+?) *$", cuerpo, re.M):
        titulo = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", titulo)
        base = re.sub(r"[^\w\- ]", "", titulo.lower()).replace(" ", "-")
        ancla, i = base, 0
        while ancla in salida:
            i += 1
            ancla = f"{base}-{i}"
        salida.add(ancla)
    return salida


def problemas_de_enlaces(raiz: Path = RAIZ) -> list[str]:
    problemas = []
    for doc in documentos(raiz):
        texto = sin_codigo(doc.read_text(encoding="utf-8"))
        destinos = re.findall(r"\]\(<?([^)\s>]+)>?(?: \"[^\"]*\")?\)", texto)
        destinos += re.findall(r'(?:href|src|srcset)="([^"]+)"', texto)
        for destino in destinos:
            if re.match(r"[a-z][a-z0-9+.-]*:", destino) or destino.startswith("//"):
                continue
            ruta, _, ancla = destino.partition("#")
            fichero = (doc.parent / ruta).resolve() if ruta else doc
            origen = doc.relative_to(raiz)
            if not fichero.exists():
                problemas.append(f"{origen}: enlace roto → {destino}")
            elif ancla and fichero.suffix == ".md" and ancla not in anclas(fichero.read_text(encoding="utf-8")):
                problemas.append(f"{origen}: no existe el ancla → {destino}")
    return problemas


def problemas_de_contenido(raiz: Path = RAIZ) -> list[str]:
    problemas = []
    for doc in documentos(raiz):
        origen, texto = doc.relative_to(raiz), doc.read_text(encoding="utf-8")
        if len(re.findall(r"^ *```", texto, re.M)) % 2:
            problemas.append(f"{origen}: bloque ``` sin cerrar")
        for bloque in re.findall(r"^ *```mermaid\n(.*?)^ *```", texto, re.S | re.M):
            if not bloque.lstrip().startswith(MERMAID):
                problemas.append(f"{origen}: tipo de diagrama Mermaid no admitido (usa {', '.join(MERMAID)})")
        limpio = sin_codigo(texto)
        if re.search(r"!\[\s*\]\(", limpio) or any(not re.search(r'alt="[^"]+"', i) for i in re.findall(r"<img [^>]*>", limpio)):
            problemas.append(f"{origen}: imagen sin texto alternativo")
        if re.search(r"ATATT|gh[pousr]_\w{20}|github_pat_|sk-ant-|/Users/\w+", texto):
            problemas.append(f"{origen}: parece contener un secreto o una ruta personal")
    indice = raiz / "docs" / "README.md"
    if indice.exists():
        texto = indice.read_text(encoding="utf-8")
        for doc in sorted([*(raiz / "docs").glob("*.md"), *(raiz / "docs" / "arquitectura").glob("*.md"),
                           *(raiz / "docs" / "ejemplos").glob("*.md")]):
            ruta = doc.relative_to(raiz / "docs").as_posix()
            if doc != indice and f"]({ruta})" not in texto:
                problemas.append(f"docs/{ruta}: no está en el índice; enlázalo desde docs/README.md")
    return problemas


def problemas_de_svg(raiz: Path = RAIZ) -> list[str]:
    problemas, total = [], 0
    for f in sorted((raiz / ASSETS).glob("*.svg")):
        texto, n = f.read_text(encoding="utf-8"), f.stat().st_size
        total += n
        if n > MAX_SVG:
            problemas.append(f"{f.name}: {n} bytes (máximo {MAX_SVG})")
        if re.search(r"<script|<foreignObject|\bon\w+=|@import|url\(|href=", texto):
            problemas.append(f"{f.name}: contiene código activo o referencias externas")
        if "@keyframes" in texto and "prefers-reduced-motion" not in texto:
            problemas.append(f"{f.name}: animado sin respetar prefers-reduced-motion")
    if total > MAX_ASSETS:
        problemas.append(f"{ASSETS}: {total} bytes en total (máximo {MAX_ASSETS})")
    return problemas


def comprobar(raiz: Path = RAIZ) -> list[str]:
    todo = esperado(raiz)
    viejos = [f"{r}: desfasado; ejecuta python3 scripts/documentacion.py generar" for r, texto in todo.items()
              if not (raiz / r).exists() or (raiz / r).read_text(encoding="utf-8") != texto]
    viejos += [f"{f.relative_to(raiz)}: sobra; ya no lo genera nadie" for f in sorted((raiz / ASSETS).glob("*.svg"))
               if f.relative_to(raiz) not in todo]
    return viejos + problemas_de_enlaces(raiz) + problemas_de_contenido(raiz) + problemas_de_svg(raiz)


# --- Impacto ------------------------------------------------------------------------------------
def analizar_impacto(cambiados: list[str]) -> list[dict]:
    """Áreas tocadas, con su documentación y si la rama ya la actualiza. Puro."""
    salida = []
    for area, (patrones, docs) in IMPACTO.items():
        motivos = [f for f in cambiados if any(fnmatchcase(f, p) for p in patrones)]
        if motivos:
            salida.append({"area": area, "ficheros": motivos, "docs": list(docs),
                           "al_dia": any(d in cambiados for d in docs)})
    return salida


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=RAIZ, check=True, capture_output=True, text=True).stdout


def impacto(base: str, estricto: bool) -> int:
    try:
        origen = _git("merge-base", base, "HEAD").strip()
    except subprocess.CalledProcessError:
        print(f"No encuentro la base {base}: haz git fetch origin o usa --base.")
        return 2
    cambiados = sorted(set(_git("diff", "--name-only", origen).split("\n")
                           + _git("ls-files", "--others", "--exclude-standard").split("\n")) - {""})
    areas = analizar_impacto(cambiados)
    if not areas:
        print("Sin impacto en la documentación.")
        return 0
    for a in areas:
        print(f"[{'al día' if a['al_dia'] else 'REVISAR'}] {a['area']}: {', '.join(a['ficheros'][:4])}"
              + ("" if a["al_dia"] else f"\n    ¿Sigue siendo cierto? {' · '.join(a['docs'])}"))
    if all(a["al_dia"] for a in areas):
        return 0
    justificado = RE_NO_APLICA.search(_git("log", "--format=%B", f"{origen}..HEAD"))
    if justificado:
        print(f"Justificado en un commit: {justificado.group(1)}")
        return 0
    print("Si no hace falta cambiar nada, dilo en un commit con una línea «Docs: no aplica — <motivo>».")
    return 1 if estricto else 0


# --- Vista previa -------------------------------------------------------------------------------
def vista(fichero: str) -> int:
    origen = (RAIZ / fichero).resolve()
    html = subprocess.run(["gh", "api", "--method", "POST", "markdown", "-f", "mode=gfm", "-F", f"text=@{origen}"],
                          check=True, capture_output=True, text=True).stdout
    destino = RAIZ / "logs" / "vista-documentacion.html"
    destino.parent.mkdir(exist_ok=True)
    destino.write_text('<!doctype html><meta charset="utf-8"><meta name="color-scheme" content="light dark">'
                       f'<base href="{origen.parent.as_uri()}/"><style>body{{max-width:900px;margin:2rem auto;padding:0 1rem;'
                       'font:16px/1.5 system-ui}img{max-width:100%}table{border-collapse:collapse}td,th{border:1px solid #8886;'
                       f'padding:6px 12px}}pre{{overflow:auto;padding:1rem;background:#8882}}</style>{html}', encoding="utf-8")
    print(f"{destino}\n(Mermaid se ve como código: para verlo dibujado, abre la rama en GitHub.)")
    return 0


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="orden", required=True)
    sub.add_parser("generar")
    sub.add_parser("comprobar")
    i = sub.add_parser("impacto")
    i.add_argument("--base", default="origin/main")
    i.add_argument("--estricto", action="store_true")
    v = sub.add_parser("vista")
    v.add_argument("fichero", nargs="?", default="README.md")
    c = sub.add_parser("consumo")
    c.add_argument("--logs", type=Path, default=RAIZ / "logs")
    c.add_argument("--caso", default="ARQ-249")
    c.add_argument("--version", default="v1.90.0")
    a = p.parse_args(argv)
    if a.orden == "impacto":
        return impacto(a.base, a.estricto)
    if a.orden == "vista":
        return vista(a.fichero)
    if a.orden == "consumo":
        lineas = (a.logs / "consumo.jsonl").read_text(encoding="utf-8").splitlines()
        datos = resumir_consumo([json.loads(x) for x in lineas if x.strip()], a.caso, a.version)
        (RAIZ / DATOS).parent.mkdir(parents=True, exist_ok=True)
        (RAIZ / DATOS).write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Escrito {DATOS}. Ahora: python3 scripts/documentacion.py generar")
        return 0
    if a.orden == "generar":
        cambiados = generar()
        print("\n".join(map(str, cambiados)) if cambiados else "Nada que cambiar.")
        return 0
    problemas = comprobar()
    print("\n".join(problemas) if problemas else "Documentación al día.")
    return 1 if problemas else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
