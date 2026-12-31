"""ARQ-255: la revisión con Claude es un workflow reutilizable; los proyectos no la copian."""

import re
from pathlib import Path

import pytest

from scripts import despachador as d

RAIZ = Path(__file__).resolve().parents[1]
WORKFLOW = (RAIZ / ".github/workflows/revision-claude.yml").read_text(encoding="utf-8")
DOC = (RAIZ / "docs/adoptar-en-un-proyecto.md").read_text(encoding="utf-8")
LLAMADOR = DOC.split("<!-- llamador-revision -->\n```yaml\n")[1].split("```")[0]


def test_reutilizable_conserva_disparo_propio_y_nombre_del_check():
    for trozo in ("\n  pull_request:\n", "\n  workflow_call:\n", "    name: revision-claude\n",
                  "CLAUDE_CODE_OAUTH_TOKEN:\n        required: false", "${{ inputs.reglas }}",
                  "inputs.modelo", "limite_temprano = estado == 429 and sin_uso",
                  "github.event.pull_request.head.repo.full_name == github.repository",
                  "github.actor != 'dependabot[bot]'"):
        assert trozo in WORKFLOW


def test_scripts_del_motor_nunca_salen_del_pr():
    esperado = "repository: ${{ inputs.repo_motor || github.repository }}"
    assert WORKFLOW.count(esperado) == 3  # exención de VERSION, respaldo por 429 y gasto
    assert "head.sha }}\n          path:" not in WORKFLOW


def test_llamador_conserva_el_check_requerido():
    assert f"name: {d.WORKFLOW_DE_CHECK[d.CHECK_REVISION]} " in LLAMADOR
    puerta = LLAMADOR.split(f"\n  {d.CHECK_REVISION}:\n")[1]
    assert f"name: {d.CHECK_REVISION}\n" in puerta
    assert 'test "$RESULTADO" = success' in puerta
    assert "always()" in puerta
    assert "CAMBIOS_NECESARIOS" not in LLAMADOR


@pytest.mark.parametrize("condicion", [
    "!github.event.pull_request.draft",
    "github.event.pull_request.head.repo.full_name == github.repository",
    "github.actor != 'dependabot[bot]'",
])
def test_puerta_se_salta_igual_que_la_revision(condicion):
    assert condicion in WORKFLOW
    assert condicion in LLAMADOR


def test_entradas_del_llamador_existen():
    declaradas = WORKFLOW.split("workflow_call:")[1].split("\npermissions:")[0]
    for nombre in re.findall(r"^      (\w+):", LLAMADOR.split("revision-claude:\n")[0], re.M):
        if nombre not in ("contents",):
            assert f"      {nombre}:" in declaradas
