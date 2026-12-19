

def test_ejecutor_real_usa_rama_desechable_y_la_borra(tmp_path):
    import evaluar_factoria as ev
    llamadas = []

    class R:
        returncode = 0
        stdout = '{"total_cost_usd": 0.25}'

    def correr(cmd, **kw):
        llamadas.append(cmd)
        return R()

    r = ev.ejecutor_real(tmp_path, correr=correr)(ev.cargar_dorados()[0])
    assert r["resultado"] == "ok" and r["coste"] == 0.25 and r["rama"].startswith("dorado/")
    assert any(c[:3] == ["git", "worktree", "add"] for c in llamadas)
    assert any(c[:3] == ["git", "branch", "-D"] for c in llamadas)


def test_informe_consumo_y_oficina_consumen_metricas():
    from pathlib import Path
    raiz = Path(__file__).resolve().parent.parent / "scripts"
    assert "metricas_factoria" in (raiz / "informe_consumo.py").read_text()
    assert "metricas_factoria" in (raiz / "oficina.py").read_text()
