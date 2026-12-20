"""ARQ-176: el agente constructor integra la pauta de planificación y está en opencode."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def test_constructor_planifica_y_esta_sincronizado():
    agente = (RAIZ / ".claude/agents/constructor.md").read_text()
    assert "name: constructor" in agente
    assert "Pauta de planificación" in agente
    assert (RAIZ / ".opencode/agent/constructor.md").is_file()
