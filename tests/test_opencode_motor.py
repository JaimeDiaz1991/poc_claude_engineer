#!/usr/bin/env python3
# Importar dependencias de despachador para testeo (asumiendo un mocking)
# Importar dependencias de despachador para testeo (asumiendo un mocking)
from scripts.despachador import lanzar_agente, TALLAS, Talla, log, sh, dt, Path
from dataclasses import dataclass, replace
from unittest.mock import patch, MagicMock
from dataclasses import dataclass, replace

# Mocks necesarios
class MockTalla(Talla):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

# Mock del sistema
def mock_sh(cmd, *args, cwd=None, timeout=600, check=True): 
    # Simula el éxito de opencode run
    if cmd == 'opencode':
        return '{"clave": "CONV-51", "summary": "Implementacion OpenCode"}'
    raise Exception('Mocked command not implemented')

# Test de integración
def test_opencode_motor_success():
    mock_resultado = Path('mock_resultado.json')
    # Asumimos que t['agent'] está presente
    mock_ticket = {'clave': 'CONV-51', 'resumen': 'Test', 'descripcion': 'Test', 'talla': MockTalla('S', 2, 0.5, 1.1, '...'), 'agent': 'programador'}

    # Usar el mock de sh
    global sh
    original_sh = sh
    sh = mock_sh
    
    # Ejecutar la función implementada (requiere que el código de despachador.py esté disponible)
    # Lanzar agente debería llamar a sh('opencode', ...)
    try:
        result_content = lanzar_agente(mock_ticket, Path('mock_path'), mock_resultado, Path('mock_log.txt'))
        assert 'CONV-51' in result_content
    finally:
        sh = original_sh

# Test de fallo de opencode
def test_opencode_motor_failure(mock_read_text):
    mock_resultado = Path('mock_resultado_fail.json')
    mock_ticket = {'clave': 'CONV-52', 'resumen': 'Fail Test', 'descripcion': 'Fail Test', 'talla': MockTalla('S', 2, 0.5, 1.1, '...'), 'agent': 'programador'}

    # Simular un error de opencode (RuntimeError) 
    def mock_sh_fail(cmd, *args, cwd=None, timeout=600, check=True): 
        if cmd == 'opencode':
            raise RuntimeError('opencode failed')
        raise Exception('Mocked command not implemented')

    global sh
    original_sh = sh
    sh = mock_sh_fail

    try:
        lanzar_agente(mock_ticket, Path('mock_path'), mock_resultado, Path('mock_log.txt'))
        assert False, "Debería haber levantado un RuntimeError"
    except RuntimeError as e:
        assert 'opencode failed' in str(e)
    finally:
        sh = original_sh
    finally:
        sh = original_sh
