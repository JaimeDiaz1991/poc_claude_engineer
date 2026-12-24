"""Contrato de solo lectura del agente controlador (ARQ-102)."""
import importlib.util
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("sincronizar", RAIZ / "scripts" / "sincronizar-agentes.py")
sincronizar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sincronizar)


def test_solo_declara_herramientas_de_lectura():
    datos, cuerpo = sincronizar.partir((RAIZ / ".claude/agents/controlador.md").read_text())

    assert {h.strip() for h in datos["tools"].split(",")} == {"Read", "Glob", "Grep"}
    for texto in ("Estimador", "Auditor", "Revisor de cálculos", "Solo lees"):
        assert texto in cuerpo


def test_la_copia_de_opencode_niega_escritura_y_ejecucion():
    copia = (RAIZ / ".opencode/agent/controlador.md").read_text()

    for herramienta in ("write", "edit", "bash"):
        assert f"  {herramienta}: false" in copia
    assert "Solo lees" in copia


def test_la_copia_de_opencode_deniega_lo_no_declarado():
    copia = (RAIZ / ".opencode/agent/controlador.md").read_text()

    assert 'tools:\n  "*": false\n  read: true' in copia
