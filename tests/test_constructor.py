"""ARQ-176: el agente constructor integra la pauta de planificación y está en opencode."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def test_constructor_planifica_y_esta_sincronizado():
    agente = (RAIZ / ".claude/agents/constructor.md").read_text()
    assert "name: constructor" in agente
    assert "Pauta de planificación" in agente
    assert (RAIZ / ".opencode/agent/constructor.md").is_file()


def test_despachador_usa_esquema_constructor():
    import sys
    sys.path.insert(0, str(RAIZ / "scripts"))
    import config_despachador, despachador
    cfg = config_despachador.cargar(RAIZ / "config" / "despachador.json", {})
    assert cfg.esquema_agentes == "constructor"
    plantilla = despachador.plantilla_de((RAIZ / "scripts" / "prompt-agente.md").read_text(encoding="utf-8"), "completo")
    prompt = despachador.prompt_constructor(plantilla)
    assert "Delega en `constructor`" in prompt
    assert "Delega en `planificador`" not in prompt and "Delega en `programador`" not in prompt
    assert "Delega en `revisor`" in prompt
    assert despachador.aviso_delegacion({"constructor": 1, "revisor": 1}) == ""
