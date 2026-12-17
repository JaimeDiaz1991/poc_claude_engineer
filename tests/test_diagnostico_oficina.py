import pytest
import os

def test_diagnostico_oficina_commands_are_present():
    """
    Verifica que docs/diagnostico-oficina.md incluye los comandos de consulta
    para diagnosticar el estado de la oficina.
    """
    # Asumimos que el archivo ha sido creado en el paso anterior.
    if not os.path.exists("docs/diagnostico-oficina.md"):
        pytest.fail("El archivo docs/diagnostico-oficina.md no existe.")

    with open("docs/diagnostico-oficina.md", "r", encoding="utf-8") as f:
        content = f.read()

    # Criterio de aceptación: debe mencionar los comandos de consulta de manera robusta.
    assert "jira issue list" in content.lower() and "jira issue view" in content.lower(), "El diagnóstico no menciona los comandos de consulta requeridos."

def test_diagnostico_oficina_is_in_spanish():
    """
    Asegura que la guía está en español, aunque es difícil de probar de forma perfecta.
    Se verifica la presencia de frases clave en español.
    """
    content = ""
    try:
        with open("docs/diagnostico-oficina.md", "r", encoding="utf-8") as f:
            content = f.read()
    except FileNotFoundError:
        pytest.fail("El archivo docs/diagnostico-oficina.md no existe para la verificación.")

    # Criterio de aceptación: la guía debe estar en español (verificación por frases clave).
    assert "diagnóstico de estado" in content.lower() or "cola vacía" in content.lower() or "bloqueo de opencode" in content.lower(), "La guía no parece estar en español."

def test_diagnostico_oficina_has_clear_distinction():
    """
    Verifica que la guía distingue entre cola vacía y bloqueo.
    """
    content = ""
    try:
        with open("docs/diagnostico-oficina.md", "r", encoding="utf-8") as f:
            content = f.read()
    except FileNotFoundError:
        pytest.fail("El archivo docs/diagnostico-oficina.md no existe para la verificación.")

    # Criterio de aceptación: la guía debe distinguir claramente los estados.
    assert "cola vacía" in content.lower() and "bloqueo de opencode" in content.lower(), "La guía no distingue claramente la cola vacía ni el bloqueo de OpenCode."