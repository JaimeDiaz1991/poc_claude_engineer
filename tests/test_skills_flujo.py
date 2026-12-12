from pathlib import Path

from scripts import despachador as d

RAIZ = Path(__file__).resolve().parent.parent


def test_texto_skills():
    assert d.texto_skills(["search-first", "python-testing"]) == "search-first, python-testing"
    for vacio in (None, [], "search-first"):
        assert d.texto_skills(vacio) == "ninguna declarada"


def test_prompt_pide_skills():
    texto = (RAIZ / "scripts" / "prompt-agente.md").read_text()
    assert '"skills"' in d.plantilla_de(texto, "completo")


def test_skills_citadas_por_los_agentes_existen():
    for skill in ("search-first", "python-testing", "security-review", "accessibility"):
        assert (RAIZ / ".claude/skills" / skill / "SKILL.md").is_file()
