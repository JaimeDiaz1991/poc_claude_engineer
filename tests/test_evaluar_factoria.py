import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import evaluar_factoria as ev  # noqa: E402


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
