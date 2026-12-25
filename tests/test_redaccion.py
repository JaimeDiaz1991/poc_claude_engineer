"""Plantilla del Worker «redaccion» (ARQ-326): sus tests de JS, sin red, y su aislamiento del resto."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
PLANTILLA = RAIZ / "plantillas" / "redaccion"
FICHEROS = [f for f in PLANTILLA.rglob("*") if f.is_file() and not {"node_modules", ".wrangler"} & set(f.parts)]


def _node_con_sqlite() -> bool:
    if not shutil.which("node"):
        return False
    version = subprocess.run(["node", "--version"], capture_output=True, text=True, check=True).stdout
    return tuple(map(int, re.findall(r"\d+", version)[:2])) >= (22, 13)


def test_worker():
    if not _node_con_sqlite():
        assert not os.environ.get("CI"), "el CI necesita Node 22.13 o posterior"
        pytest.skip("hace falta Node 22.13 o posterior (node:sqlite)")
    r = subprocess.run(["npm", "test"], cwd=PLANTILLA, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-6000:] + r.stderr[-2000:]


def test_plantilla_generica_y_sin_ids_ni_dependencias():
    assert FICHEROS
    for fichero in FICHEROS:
        texto = fichero.read_text(encoding="utf-8")
        assert not re.search(r"b[oó]l[oó]metro|bolazo|\bBOLO\b", texto, re.I), fichero
        assert not re.search(r"\b[0-9a-f]{32}\b|[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|account_id", texto), fichero
    paquete = json.loads((PLANTILLA / "package.json").read_text(encoding="utf-8"))
    assert not {"dependencies", "devDependencies"} & set(paquete)
    ejemplo = (PLANTILLA / "wrangler.ejemplo.jsonc").read_text(encoding="utf-8")
    assert '"MODO": "aprobacion"' in ejemplo and "<ID_DE_TU_BASE_D1>" in ejemplo
    assert not (PLANTILLA / "wrangler.jsonc").exists()  # nada desplegable por accidente


def test_los_tickets_normales_no_cargan_el_modulo():
    cargadores = [*(RAIZ / "scripts").glob("*"), *(RAIZ / ".claude" / "agents").glob("*.md"), RAIZ / "CLAUDE.md"]
    for fichero in cargadores:
        if fichero.is_file():
            assert "plantillas/redaccion" not in fichero.read_text(encoding="utf-8", errors="ignore"), fichero
