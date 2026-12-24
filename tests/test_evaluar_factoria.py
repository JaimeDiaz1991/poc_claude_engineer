import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import evaluar_factoria as ev  # noqa: E402


def test_ab_simulacro_cli(tmp_path, monkeypatch):
    def prohibido():
        pytest.fail("El simulacro intentó construir el ejecutor real")

    monkeypatch.setattr(ev, "ejecutor_real", prohibido)
    salida, informe = tmp_path / "ab.jsonl", tmp_path / "ab.md"
    assert ev.main(["ejecutar", "--ab", "--brazos", "B", "A", "--dorados", "dorado-1",
                    "--repeticiones", "2", "--max-coste", "0.56", "--salida", str(salida),
                    "--informe", str(informe)]) == 0
    filas = [json.loads(linea) for linea in salida.read_text().splitlines()]
    assert [(r["brazo"], r["clave"], r["repeticion"], r["verde_primera"],
             r["rondas_revisor"], r["coste"], r["minutos"]) for r in filas] == [
        (brazo, "dorado-1", n, verde, vueltas, coste, minutos)
        for n in (1, 2)
        for brazo, verde, vueltas, coste, minutos in (
            ("B", True, 0, 0.10, 2.5), ("A", False, 1, 0.18, 4.0))
    ]
    texto = informe.read_text()
    assert "| Éxito a la primera (%) | 0.00 | 100.00 | 100.00 |" in texto
    assert "| Vueltas medias | 1.00 | 0.00 | -1.00 |" in texto
    assert "| Coste total ($eq) | 0.36 | 0.20 | -0.16 |" in texto
    assert "| Tiempo total (min) | 8.00 | 5.00 | -3.00 |" in texto
    assert "Datos simulados" in texto


def test_ab_aborta_y_conserva_la_ejecucion_que_supera_el_tope(tmp_path, monkeypatch):
    llamadas = []
    simulado = ev.simulado_ab

    def falso(dorado, brazo):
        llamadas.append(brazo)
        return simulado(dorado, brazo)

    monkeypatch.setattr(ev, "simulado_ab", falso)
    salida = tmp_path / "ab.jsonl"
    with pytest.raises(SystemExit) as error:
        ev.main(["ejecutar", "--ab", "--dorados", "dorado-1", "--repeticiones", "2",
                 "--max-coste", "0.20", "--salida", str(salida)])
    assert error.value.code == 2
    assert llamadas == ["A", "B"]
    assert len(salida.read_text().splitlines()) == 2


def test_ab_real_rechaza_presupuesto_insuficiente_antes_de_lanzar(tmp_path, monkeypatch):
    def prohibido():
        pytest.fail("Se intentó ejecutar sin presupuesto suficiente")

    monkeypatch.setattr(ev, "ejecutor_real", prohibido)
    salida = tmp_path / "ab.jsonl"
    with pytest.raises(SystemExit) as error:
        ev.main(["ejecutar", "--ab", "--real", "--dorados", "dorado-1",
                 "--max-coste", "0.3", "--salida", str(salida)])
    assert error.value.code == 2
    assert not salida.exists()


@pytest.mark.parametrize("brazo,revisiones", [("A", 2), ("B", 1)])
def test_ab_real_reusa_prompt_y_mide_delegacion_sin_llamar_al_modelo(tmp_path, monkeypatch, brazo, revisiones):
    llamadas = []
    stub = _correr(llamadas)

    def correr(cmd, **kw):
        if cmd[0] == "claude":
            roles = json.loads(cmd[cmd.index("--agents") + 1])
            assert roles.keys() == ev.ROLES_AB[brazo]
            prompt = cmd[2]
            assert ("Delega en `constructor`" in prompt) == (brazo == "B")
            assert ("Delega en `planificador`" in prompt) == (brazo == "A")
            resultado = Path(cmd[cmd.index("--add-dir") + 1]) / "resultado.json"
            resultado.write_text('{"resultado":"ok","veredicto":"APROBADO"}')
            stats = dict.fromkeys(roles, 1)
            stats["revisor"] = revisiones
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "total_cost_usd": 0.2, "subagent_stats": {"by_type": stats},
            }))
        return stub(cmd, **kw)

    monkeypatch.setattr(ev.tempfile, "mkdtemp", lambda **kw: str(tmp_path))
    monkeypatch.setattr(ev.motor, "exigir_guardarrailes", lambda ruta: None)
    monkeypatch.setattr(ev.gasto, "apuntar", lambda *args, **kw: None)
    reloj = iter((0, 120, 120))
    r = ev.ejecutor_real(tmp_path, correr=correr, reloj=lambda: next(reloj))(ev.cargar_dorados()[0], brazo)
    assert r["resultado"] == "ok"
    assert r["verde_primera"] == (revisiones == 1)
    assert (r["rondas_revisor"], r["coste"], r["minutos"]) == (revisiones - 1, 0.2, 2.0)


def _correr(llamadas, commits="1", salida='{"total_cost_usd": 0.25}'):
    def correr(cmd, **kw):
        llamadas.append((cmd, kw))
        if cmd[:2] == ["git", "rev-parse"]:
            return SimpleNamespace(returncode=0, stdout="abc123\n")
        if cmd[:2] == ["git", "rev-list"]:
            return SimpleNamespace(returncode=0, stdout=commits + "\n")
        return SimpleNamespace(returncode=0, stdout=salida)
    return correr


def test_real_sin_commits_es_fallo(tmp_path):
    r = ev.ejecutor_real(tmp_path, correr=_correr([], commits="0"))(ev.cargar_dorados()[0])
    assert r["resultado"] == "fallo" and r["verde_primera"] is False


def test_real_con_coste_ilegible_cuenta_el_tope(tmp_path):
    d = ev.cargar_dorados()[0]
    for salida in ("no es json", "{}", "[]", '{"total_cost_usd": null}'):
        assert ev.ejecutor_real(tmp_path, correr=_correr([], salida=salida))(d)["coste"] == ev.TOPE_TALLA[d["talla"]]


def test_real_lanza_el_agente_y_los_tests_sin_secretos(tmp_path, monkeypatch):
    monkeypatch.setenv("JIRA_API_TOKEN", "x")
    monkeypatch.setenv("GH_TOKEN", "x")
    llamadas = []
    ev.ejecutor_real(tmp_path, correr=_correr(llamadas))(ev.cargar_dorados()[0])
    lanzados = [(c, kw) for c, kw in llamadas if c[0] == "claude" or "pytest" in c]
    assert len(lanzados) == 2
    for _, kw in lanzados:
        assert "JIRA_API_TOKEN" not in kw["env"] and "GH_TOKEN" not in kw["env"]
    assert "Bash(git push:*)" in lanzados[0][0]


def test_informe_avisa_de_datos_simulados():
    simulados = ev.ejecutar(ev.cargar_dorados(), ev.simulado, 5.0)
    assert "simulados" in ev.informe(simulados, [])
    assert "simulados" not in ev.informe([{"clave": "A-1"}], [])


def test_ejecutor_real_usa_rama_desechable_y_la_borra(tmp_path):
    registro = []
    r = ev.ejecutor_real(tmp_path, correr=_correr(registro))(ev.cargar_dorados()[0])
    evento, = ev.gasto.leer_libro(tmp_path / "logs" / "gasto")
    assert evento["origen"] == "evaluacion" and evento["ticket"] == "sin-ticket"
    assert evento["coste_nativo_micro"] == 250000
    llamadas = [c for c, _ in registro]
    assert r["resultado"] == "ok" and r["coste"] == 0.25 and r["rama"].startswith("dorado/")
    assert any(c[:3] == ["git", "worktree", "add"] for c in llamadas)
    assert any(c[:3] == ["git", "branch", "-D"] for c in llamadas)


def test_informe_consumo_y_oficina_consumen_metricas():
    raiz = Path(__file__).resolve().parent.parent / "scripts"
    assert "metricas_factoria" in (raiz / "informe_consumo.py").read_text()
    assert "metricas_factoria" in (raiz / "oficina.py").read_text()
