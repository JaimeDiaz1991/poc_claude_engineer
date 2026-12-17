import pytest
import os

def test_guide_commands_present():
    """
    Verifica que la guía de diagnóstico contiene los comandos clave
    para la distinción entre cola vacía y bloqueo.
    """
    guide_path = "docs/diagnostico-oficina.md"
    assert os.path.exists(guide_path)
    
    # Comando 1: Listar tareas (para cola vacía)
    assert "jira issue list" in open(guide_path, 'r').read()
    
    # Comando 2: Consultar log del despachador
    assert "scripts/despachador-control.sh" in open(guide_path, 'r').read()

def test_guide_distinction_check():
    """
    Verifica que la guía aborda la distinción entre cola vacía y bloqueos.
    """
    guide_path = "docs/diagnostico-oficina.md"
    assert os.path.exists(guide_path)
    
    # La guía debe hablar de la ausencia de candidatos (cola vacía)
    assert "no hay salida, la cola de tareas está vacía" in open(guide_path, 'r').read()
    
    # La guía debe hablar de la distinción de bloqueo (revisor)
    assert "bloqueado por el revisor" in open(guide_path, 'r').read()

def test_guide_commands_used_in_commit_plan():
    """
    Esta prueba es una verificación de proceso y no de funcionalidad.
    Asegura que los archivos están listos para el commit local.
    """
    # En un entorno real, se usaría git status para verificar,
    # pero aquí simulamos la existencia de archivos necesarios.
    assert os.path.exists("docs/diagnostico-oficina.md")
    assert os.path.exists("tests/test_diagnostico_oficina.py")

# Ejecución de verificación final:
# 1. git status --porcelain debe ser limpio.
# 2. pytest debe pasar.
