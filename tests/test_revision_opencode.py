"""Fallback cerrado de revision-claude ante cuota de Claude (ARQ-184)."""

from scripts.revision_opencode import comprobar, cuerpo_comentario, evaluar_comentarios

SHA = "a" * 40
OTRO_SHA = "b" * 40
OWNER = "JaimeDiaz1991"


def comentario(usuario=OWNER, sha=SHA, veredicto="APROBADO"):
    return {
        "user": {"login": usuario},
        "body": f"<!-- revision-opencode sha={sha} -->\nVeredicto: {veredicto}\n\nHallazgos locales.",
    }


def test_acepta_aprobacion_del_propietario_para_cabeza_actual():
    assert evaluar_comentarios([comentario(usuario="contribuidor")], OWNER, SHA)[0] == ""
    assert evaluar_comentarios([comentario(usuario=OWNER.lower())], OWNER, SHA) == ("APROBADO", "")


def test_rechaza_autor_ajeno_sha_viejo_o_sin_comentario():
    for comentarios in ([comentario(usuario="contribuidor")], [comentario(sha=OTRO_SHA)], []):
        veredicto, motivo = evaluar_comentarios(comentarios, OWNER, SHA)
        assert veredicto == ""
        assert motivo


def test_ultimo_veredicto_del_propietario_para_el_sha_prevalece():
    veredicto, _ = evaluar_comentarios(
        [comentario(veredicto="APROBADO"), comentario(veredicto="CAMBIOS NECESARIOS")], OWNER, SHA
    )
    assert veredicto == "CAMBIOS NECESARIOS"


def test_rechaza_veredictos_duplicados_o_no_reconocidos():
    doble = comentario()
    doble["body"] += "\nVeredicto: APROBADO"
    assert evaluar_comentarios([doble], OWNER, SHA)[0] == ""
    assert evaluar_comentarios([comentario(veredicto="APROBADO CON RESERVAS")], OWNER, SHA)[0] == ""


def test_publica_marca_y_veredicto_atados_a_sha():
    body = cuerpo_comentario("APROBADO", SHA, "Revisión completada.")
    assert f"<!-- revision-opencode sha={SHA} -->" in body
    assert "Veredicto: APROBADO" in body


def test_no_publica_veredicto_o_sha_no_validos():
    import pytest

    with pytest.raises(ValueError):
        cuerpo_comentario("APROBADO CON RESERVAS", SHA, "")
    with pytest.raises(ValueError):
        cuerpo_comentario("APROBADO", "sha-viejo", "")


def test_comprobar_confirma_sha_actual_antes_de_leer_comentarios():
    llamadas = []

    def gh_json(endpoint, *, paginar=False):
        llamadas.append((endpoint, paginar))
        if endpoint.endswith(f"/pulls/7"):
            return {"head": {"sha": SHA}}
        return [comentario()]

    assert comprobar("JaimeDiaz1991/agentes-lab", "7", OWNER, SHA, gh_json) == ("APROBADO", "")
    assert llamadas == [
        ("repos/JaimeDiaz1991/agentes-lab/pulls/7", False),
        ("repos/JaimeDiaz1991/agentes-lab/issues/7/comments?per_page=100", True),
    ]

    llamadas.clear()

    def sha_obsoleto(endpoint, *, paginar=False):
        llamadas.append(endpoint)
        return {"head": {"sha": OTRO_SHA}}

    assert comprobar("JaimeDiaz1991/agentes-lab", "7", OWNER, SHA, sha_obsoleto)[0] == ""
    assert len(llamadas) == 1
