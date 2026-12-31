from pathlib import Path

import pytest


GUIA = Path(__file__).resolve().parents[1] / "docs" / "diagnostico-oficina.md"


@pytest.mark.parametrize(
    ("senal", "fuentes"),
    [
        ("Servicio apagado", ("`./scripts/despachador-control.sh estado`",)),
        ("Hay tickets en", ("Jira", "`jira issue list")),
        ("Hay tickets, pero ninguno elegible", ("--simular", "--atascos")),
        ("Motor elegido no viable", ("`estado`", "`log`", "Oficina")),
        ("PR pendiente", ("GitHub", "`logs/pr-abiertos.json`")),
        ("Freno global o pausa", ("`./scripts/despachador-control.sh log`", "`logs/latido.json`")),
    ],
)
def test_matriz_de_diagnostico_asigna_fuentes_a_cada_senal(senal, fuentes):
    filas = GUIA.read_text(encoding="utf-8").splitlines()
    fila = next((linea for linea in filas if linea.startswith(f"| {senal}")), "")
    assert fila, f"Falta la fila de diagnóstico para {senal}"
    columna_fuentes = fila.split("|")[2]
    assert all(fuente in columna_fuentes for fuente in fuentes)


def test_guia_no_confunde_el_control_del_servicio_con_el_tracker():
    assert "despachador-control.sh jira" not in GUIA.read_text(encoding="utf-8")
