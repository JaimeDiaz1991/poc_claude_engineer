#!/usr/bin/env python3
"""Sincroniza los agentes de Claude con opencode (ARQ-52).

  .claude/agents/*.md  →  .opencode/agent/*.md   (modo primary, para `opencode run --agent X`)
  CLAUDE.md            →  AGENTS.md              (con cabecera de fichero generado)

Uso:
  python3 scripts/sincronizar-agentes.py              # escribe los ficheros
  python3 scripts/sincronizar-agentes.py --comprobar  # sale con 1 si hay desfases (no escribe)

La fuente de verdad son los ficheros de Claude: no edites a mano los generados.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
AVISO = "GENERADO por scripts/sincronizar-agentes.py desde {origen}: no lo edites a mano."

# Herramientas de Claude → herramientas de opencode.
HERRAMIENTAS = {"Read": "read", "Write": "write", "Edit": "edit", "Bash": "bash", "Glob": "glob", "Grep": "grep"}
TODAS = ("read", "write", "edit", "bash", "glob", "grep")
# Con bash disponible: nada de push ni de gh (lo hace el despachador), ni de leer credenciales.
BASH_DENEGADO = ("git push*", "gh *", "security *", "*JIRA_API_TOKEN*")


def partir(texto: str) -> tuple[dict[str, str], str]:
    """(frontmatter plano clave: valor, cuerpo). Sin frontmatter devuelve ({}, texto)."""
    if not texto.startswith("---\n"):
        return {}, texto
    fin = texto.find("\n---\n", 4)
    if fin < 0:
        raise ValueError("frontmatter sin cerrar")
    datos = {}
    for linea in texto[4:fin].splitlines():
        if ":" in linea:
            k, v = linea.split(":", 1)
            datos[k.strip()] = v.strip()
    return datos, texto[fin + 5:].lstrip("\n")


def comillas(valor: str) -> str:
    return '"' + valor.replace("\\", "\\\\").replace('"', '\\"') + '"'


def convertir_agente(texto: str, origen: str) -> str:
    datos, cuerpo = partir(texto)
    if "description" not in datos:
        raise ValueError(f"{origen}: falta description")
    pedidas = [h.strip() for h in datos.get("tools", "").split(",") if h.strip()]
    desconocidas = [h for h in pedidas if h not in HERRAMIENTAS]
    if desconocidas:
        raise ValueError(f"{origen}: herramientas sin equivalente en opencode: {', '.join(desconocidas)}")
    activas = {HERRAMIENTAS[h] for h in pedidas}
    lineas = ["---", f"description: {comillas(datos['description'])}", "mode: primary", "tools:"]
    if not activas & {"write", "edit", "bash"}:
        # Solo lectura: opencode permite lo no listado (subagentes, red, MCP...). Va primero: gana la última regla.
        lineas.append('  "*": false')
    lineas += [f"  {h}: {'true' if h in activas else 'false'}" for h in TODAS]
    if "bash" in activas:
        lineas += ["permission:", "  bash:", '    "*": allow']
        lineas += [f'    "{p}": deny' for p in BASH_DENEGADO]
    lineas += ["---", "", f"<!-- {AVISO.format(origen=origen)} -->", "", cuerpo.rstrip("\n"), ""]
    return "\n".join(lineas)


def convertir_instrucciones(texto: str) -> str:
    return f"<!-- {AVISO.format(origen='CLAUDE.md')} -->\n\n{texto.rstrip(chr(10))}\n"


def generar(raiz: Path = RAIZ) -> dict[Path, str]:
    """Ruta (relativa a raiz) → contenido esperado."""
    salida: dict[Path, str] = {}
    for f in sorted((raiz / ".claude" / "agents").glob("*.md")):
        salida[Path(".opencode") / "agent" / f.name] = convertir_agente(f.read_text(), f".claude/agents/{f.name}")
    claude = raiz / "CLAUDE.md"
    if claude.exists():
        salida[Path("AGENTS.md")] = convertir_instrucciones(claude.read_text())
    return salida


def desfases(raiz: Path = RAIZ) -> list[str]:
    """Descripción de cada fichero que falta, difiere o sobra en .opencode/agent."""
    esperado = generar(raiz)
    problemas = []
    for ruta, contenido in esperado.items():
        real = raiz / ruta
        if not real.exists():
            problemas.append(f"falta {ruta}")
        elif real.read_text() != contenido:
            problemas.append(f"desfasado {ruta}")
    destino = raiz / ".opencode" / "agent"
    if destino.is_dir():
        for f in sorted(destino.glob("*.md")):
            if Path(".opencode") / "agent" / f.name not in esperado:
                problemas.append(f"sobra .opencode/agent/{f.name} (no existe en .claude/agents)")
    return problemas


def escribir(raiz: Path = RAIZ) -> list[Path]:
    esperado = generar(raiz)
    destino = raiz / ".opencode" / "agent"
    if destino.is_dir():  # quita los agentes que ya no existen en Claude
        for f in destino.glob("*.md"):
            if Path(".opencode") / "agent" / f.name not in esperado:
                f.unlink()
    cambiados = []
    for ruta, contenido in esperado.items():
        real = raiz / ruta
        if not real.exists() or real.read_text() != contenido:
            real.parent.mkdir(parents=True, exist_ok=True)
            real.write_text(contenido)
            cambiados.append(ruta)
    return cambiados


def main(argv: list[str]) -> int:
    if "--comprobar" in argv:
        problemas = desfases()
        for p in problemas:
            print(p)
        if problemas:
            print("Ejecuta: python3 scripts/sincronizar-agentes.py")
            return 1
        print("Agentes de opencode sincronizados.")
        return 0
    cambiados = escribir()
    print("Actualizado: " + ", ".join(map(str, cambiados)) if cambiados else "Nada que cambiar.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
