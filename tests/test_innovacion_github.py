import json
from unittest.mock import Mock

import pytest

import despachador
import innovacion_github as canal


def issue(numero=17, intento=1, **cambios):
    datos = {
        "number": numero,
        "state": "open",
        "user": {"id": 12547437, "login": "JaimeDiaz1991"},
        "labels": [{"name": "innovacion-ejecutar"}],
        "body": '<!-- arq-innovation:v1 -->\n' + json.dumps(
            {"motor": "qwen", "trabajo": "ARQ-404", "intento": intento}
        ),
    }
    return {**datos, **cambios}


RESULTADO = {
    "estado": "completado",
    "resumen": "Pruebas locales superadas.",
    "evidencias": {"demo": "http://127.0.0.1:8765/demo"},
    "metricas": {"duracion_segundos": 42, "tokens_entrada": None, "coste_eur": 0},
    "modelo": "qwen3:8b",
    "version_motor": "0.34.0",
}


class GitHubFalso:
    def __init__(self, *issues):
        self.items = {i["number"]: i for i in issues}
        self.comentarios = {}
        self.aprobaciones = {i["number"]: [aprobacion(i)] for i in issues}
        self.perder = ""
        self.lecturas = 0

    def verificar(self):
        self.lecturas += 1

    def issues(self, numero):
        if numero is not None:
            return [self.items[numero]]
        return list(self.items.values())

    def aprobado(self, encargo):
        return any(canal.aprueba(c, encargo) for c in self.aprobaciones.get(encargo.issue, ()))

    def comentario(self, numero, marcador):
        return self.comentarios.get((numero, marcador))

    def publicar(self, numero, marcador, cuerpo, previo):
        clave = numero, marcador
        actual = self.comentarios.get(clave)
        assert prev_id(previo) == prev_id(actual)
        self.comentarios[clave] = {"id": prev_id(actual) or len(self.comentarios) + 1, "body": cuerpo}
        if self.perder and self.perder in cuerpo:
            self.perder = ""
            raise canal.ErrorCanal("respuesta perdida")


def aprobacion(datos, **cambios):
    return {
        "user": {"id": 12547437, "login": "JaimeDiaz1991"},
        "created_at": "2026-12-29T14:00:00Z",
        "updated_at": "2026-12-29T14:00:00Z",
        "body": "<!-- arq-innovation-approval:v1 -->\n" + datos["body"].splitlines()[-1],
        **cambios,
    }


def prev_id(comentario):
    return comentario["id"] if comentario else None


@pytest.fixture
def runner():
    def ejecutar(_encargo, carpeta):
        (carpeta / "resultado.json").write_text(json.dumps(RESULTADO), encoding="utf-8")
    return Mock(side_effect=ejecutar)


@pytest.mark.parametrize("cambios", [
    {"body": '<!-- factory-work-item:v1 jira_id=21 jira_key=ARQ-404 -->'},
    {"body": '<!-- arq-innovation:v1 -->\n{"motor":"claude","trabajo":"ARQ-404","intento":1}'},
    {"body": '<!-- arq-innovation:v1 -->\n{"motor":"qwen","trabajo":"ARQ-404","intento":true}'},
    {"body": '<!-- arq-innovation:v1 -->\n{"motor":"qwen","trabajo":"ARQ-404","intento":1,"cmd":"ls"}'},
    {"body": '<!-- arq-innovation:v1 -->\n{"motor":"qwen","motor":"qwen","trabajo":"ARQ-404","intento":1}'},
    {"user": {"id": 12547438, "login": "JaimeDiaz1991"}},
    {"labels": [{"name": "innovacion"}]},
    {"state": "closed"},
    {"pull_request": {}},
])
def test_descarta_entradas_no_autorizadas(cambios):
    assert canal.encargo_de(issue(**cambios)) is None


def test_recepcion_y_publicacion_unicas_ante_issues_duplicadas(tmp_path, runner):
    gh = GitHubFalso(issue(), issue(18))
    assert canal.atender(gh, tmp_path, runner)
    assert not canal.atender(gh, tmp_path, runner)
    assert not canal.atender(gh, tmp_path, runner, numero=18)
    runner.assert_called_once()
    assert len(gh.comentarios) == 1
    comentario = next(iter(gh.comentarios.values()))
    assert "**Estado:** completado" in comentario["body"]
    assert RESULTADO["evidencias"]["demo"] in comentario["body"]


def test_respuesta_final_perdida_se_reconcilia_incluso_sin_etiqueta(tmp_path, runner):
    gh = GitHubFalso(issue())
    gh.perder = "**Estado:** completado"
    with pytest.raises(canal.ErrorCanal):
        canal.atender(gh, tmp_path, runner)
    gh.items[17]["labels"] = []
    assert not canal.atender(gh, tmp_path, runner)
    runner.assert_called_once()
    assert len(gh.comentarios) == 1
    assert "completado" in next(iter(gh.comentarios.values()))["body"]


def test_caida_tras_reclamar_antes_de_arrancar_se_reintenta(tmp_path, runner):
    gh = GitHubFalso(issue())
    gh.perder = "**Estado:** ejecutando"
    with pytest.raises(canal.ErrorCanal):
        canal.atender(gh, tmp_path, runner)
    runner.assert_not_called()
    assert canal.atender(gh, tmp_path, runner)
    runner.assert_called_once()


def test_caida_con_arranque_incierto_exige_otro_intento_explicito(tmp_path, runner):
    gh = GitHubFalso(issue())
    cae = Mock(side_effect=KeyboardInterrupt)
    with pytest.raises(KeyboardInterrupt):
        canal.atender(gh, tmp_path, cae)
    assert not canal.atender(gh, tmp_path, runner)
    runner.assert_not_called()
    assert "revision_manual" in next(iter(gh.comentarios.values()))["body"]
    gh.items[17] = issue(intento=3)
    assert not canal.atender(gh, tmp_path, runner)
    gh.items[17] = issue(intento=2)
    assert not canal.atender(gh, tmp_path, runner)
    runner.assert_not_called()
    gh.aprobaciones[17].append(aprobacion(gh.items[17]))
    assert canal.atender(gh, tmp_path, runner)
    runner.assert_called_once()
    assert len(gh.comentarios) == 2


def test_recupera_resultado_despues_de_la_inferencia(tmp_path, runner):
    gh = GitHubFalso(issue())

    def cae(encargo, carpeta):
        runner(encargo, carpeta)
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        canal.atender(gh, tmp_path, cae)
    assert not canal.atender(gh, tmp_path, runner)
    runner.assert_called_once()
    assert "completado" in next(iter(gh.comentarios.values()))["body"]


def test_comentario_previo_sin_checkpoint_no_lanza_motor(tmp_path, runner):
    gh = GitHubFalso(issue())
    assert canal.atender(gh, tmp_path / "host1", runner)
    assert not canal.atender(gh, tmp_path / "host2", runner)
    runner.assert_called_once()


@pytest.mark.parametrize("repo", [
    {"id": 1516597379, "full_name": "JaimeDiaz1991/factory-work-items", "private": False},
    {"id": 7, "full_name": "JaimeDiaz1991/factory-work-items", "private": True},
])
def test_github_rechaza_destino_no_privado_o_distinto(monkeypatch, repo):
    gh = canal.GitHub()
    monkeypatch.setattr(gh, "_api", Mock(return_value=repo))
    with pytest.raises(canal.ErrorCanal):
        gh.verificar()
    gh._api.assert_called_once()


def test_desactiva_sin_marcador_local_y_simulacion(monkeypatch, tmp_path):
    llama = Mock(return_value=True)
    monkeypatch.setattr(canal, "procesar", llama)
    monkeypatch.setattr(despachador, "LOGS", tmp_path)
    monkeypatch.setattr(despachador.sys, "platform", "darwin")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(despachador.sys, "argv", ["despachador.py"])
    assert despachador.atender_innovacion_github() is None
    (tmp_path / "innovacion-github.activo").touch()
    monkeypatch.setattr(despachador.sys, "argv", ["despachador.py", "--simular"])
    assert despachador.atender_innovacion_github() is None
    llama.assert_not_called()
    monkeypatch.setattr(despachador.sys, "argv", ["despachador.py"])
    assert despachador.atender_innovacion_github() == 0
    llama.assert_called_once()


def test_ejecucion_manual_acata_cerrojo_y_no_cae_en_jira(monkeypatch, tmp_path):
    llama = Mock(return_value=True)
    jira = Mock(side_effect=AssertionError("Jira se ejecutó"))
    monkeypatch.setattr(despachador, "cargar_token", jira)
    monkeypatch.setattr(canal, "procesar", llama)
    monkeypatch.setattr(despachador, "LOGS", tmp_path)
    monkeypatch.setattr(despachador.sys, "platform", "darwin")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(despachador.sys, "argv", ["despachador.py", "--innovacion-github", "17"])
    with (tmp_path / "despachador.lock").open("a") as lock:
        despachador.fcntl.flock(lock, despachador.fcntl.LOCK_EX)
        assert despachador.main() == 0
        llama.assert_not_called()
    assert despachador.main() == 0
    assert llama.call_args.kwargs["numero"] == 17
    jira.assert_not_called()


def test_prologo_y_marcadores_reservados():
    cuerpo = issue()["body"]
    actual = canal.encargo_de(issue(body=f"Antecedentes de la PoC.\n\n{cuerpo}\n"))
    assert actual and actual.intento == 1
    assert canal.encargo_de(issue(body=f"{canal.MARCADOR}\n{cuerpo}")) is None
    assert canal.encargo_de(issue(body=f"<!-- factory-work-item:v1 jira_id=21 -->\n{cuerpo}")) is None


def test_solo_campos_permitidos_y_sin_credenciales(tmp_path):
    resultado = {
        **RESULTADO,
        "log_privado": "Nada aquí es evidencia pública",
        "evidencias": {"demo": "https://demo.example/?token=privado", "archivo": "/tmp/log"},
    }
    gh = GitHubFalso(issue())

    def ejecutar(_encargo, carpeta):
        (carpeta / "resultado.json").write_text(json.dumps(resultado), encoding="utf-8")

    assert canal.atender(gh, tmp_path, ejecutar)
    cuerpo = next(iter(gh.comentarios.values()))["body"]
    assert "token=" not in cuerpo
    assert "/tmp/log" not in cuerpo
    assert "Nada aquí" not in cuerpo


def test_receta_hereda_cerrojo_pero_no_credenciales(monkeypatch, tmp_path):
    proceso = Mock()
    fabrica = Mock(return_value=proceso)
    proceso.__enter__ = Mock(return_value=proceso)
    proceso.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(canal.subprocess, "Popen", fabrica)
    monkeypatch.setenv("GH_TOKEN", "credencial-github-simulada")
    monkeypatch.setenv("JIRA_API_TOKEN", "credencial-jira-simulada")
    monkeypatch.setenv("OPENAI_API_KEY", "credencial-inferencia-simulada")
    canal.ejecutar_receta(canal.encargo_de(issue()), tmp_path, tmp_path, fd_cerrojo=17)
    assert fabrica.call_args.kwargs["pass_fds"] == (17,)
    assert fabrica.call_args.kwargs["start_new_session"]
    assert not {"GH_TOKEN", "JIRA_API_TOKEN", "OPENAI_API_KEY"} & fabrica.call_args.kwargs["env"].keys()
    assert fabrica.call_args.args[0][1] == str(tmp_path / "innovacion_qwen.py")
    proceso.wait.assert_called_once_with(timeout=30 * 60)


def test_ignora_backlink_anadido_por_integracion_github_jira():
    cuerpo = issue()["body"]
    cuerpo += "\n\n[ARQ-404]: https://jira.example/browse/ARQ-404?source=github\n"
    actual = canal.encargo_de(issue(body=cuerpo))
    assert actual and actual.trabajo == "ARQ-404"


def test_fallo_publicacion_final_conserva_turno_del_despachador(monkeypatch, tmp_path):
    publicar = Mock(side_effect=canal.ErrorPublicacion("respuesta perdida"))
    monkeypatch.setattr(canal, "procesar", publicar)
    monkeypatch.setattr(despachador, "LOGS", tmp_path)
    monkeypatch.setattr(despachador.sys, "platform", "darwin")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(despachador.sys, "argv", ["despachador.py"])
    (tmp_path / "innovacion-github.activo").touch()
    assert despachador.atender_innovacion_github() == 0


def test_publica_huellas_permitidas_de_artefactos(tmp_path):
    resultado = {
        **RESULTADO,
        "evidencias": {
            "demo_sha256": "a" * 64,
            "pruebas_sha256": "b" * 64,
            "procedencia_sha256": "f" * 7,
            "otro_sha256": "c" * 64,
        },
    }
    gh = GitHubFalso(issue())

    def ejecutar(_encargo, carpeta):
        (carpeta / "resultado.json").write_text(json.dumps(resultado), encoding="utf-8")

    assert canal.atender(gh, tmp_path, ejecutar)
    cuerpo = next(iter(gh.comentarios.values()))["body"]
    assert f"demo_sha256: `{'a' * 64}`" in cuerpo
    assert f"pruebas_sha256: `{'b' * 64}`" in cuerpo
    assert "procedencia_sha256:" not in cuerpo
    assert "otro_sha256:" not in cuerpo


def test_actions_jamas_sondea_el_canal(monkeypatch, tmp_path):
    procesar = Mock()
    monkeypatch.setattr(canal, "procesar", procesar)
    monkeypatch.setattr(despachador, "LOGS", tmp_path)
    monkeypatch.setattr(despachador.sys, "platform", "darwin")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    (tmp_path / "innovacion-github.activo").touch()
    monkeypatch.setattr(despachador.sys, "argv", ["despachador.py"])
    assert despachador.atender_innovacion_github() is None
    monkeypatch.setattr(despachador.sys, "argv", ["despachador.py", "--innovacion-github"])
    assert despachador.atender_innovacion_github() == 1
    procesar.assert_not_called()


def test_editar_issue_o_poner_etiqueta_no_equivale_a_autorizacion(tmp_path, runner):
    gh = GitHubFalso(issue())
    gh.aprobaciones.clear()
    assert not canal.atender(gh, tmp_path, runner)
    runner.assert_not_called()
    assert not gh.comentarios


@pytest.mark.parametrize("cambios", [
    {"user": {"id": 13, "login": "JaimeDiaz1991"}},
    {"user": {"id": 12547437, "login": "cuenta-distinta"}},
    {"updated_at": "2026-12-29T15:00:00Z"},
    {"created_at": None, "updated_at": None},
    {"body": '<!-- arq-innovation-approval:v1 -->\n{"motor":"claude","trabajo":"ARQ-404","intento":1}'},
    {"body": '<!-- arq-innovation-approval:v1 -->\n{"motor":"qwen","trabajo":"ARQ-404","intento":2}'},
])
def test_confirmacion_no_autoriza_un_contrato_distinto_o_editado(cambios, tmp_path, runner):
    gh = GitHubFalso(issue())
    gh.aprobaciones[17] = [aprobacion(issue(), **cambios)]
    assert not canal.atender(gh, tmp_path, runner)
    runner.assert_not_called()


def test_confirmacion_vinculada_a_issue_no_se_traslada(tmp_path, runner):
    gh = GitHubFalso(issue(17), issue(18))
    gh.aprobaciones.pop(18)
    assert not canal.atender(gh, tmp_path, runner, numero=18)
    runner.assert_not_called()


def test_intento_correctivo_tras_completar_exige_confirmacion_nueva(tmp_path, runner):
    gh = GitHubFalso(issue())
    assert canal.atender(gh, tmp_path, runner)
    runner.assert_called_once()

    gh.items[17] = issue(intento=3)
    gh.aprobaciones[17].append(aprobacion(gh.items[17]))
    assert not canal.atender(gh, tmp_path, runner)

    gh.items[17] = issue(intento=2)
    assert not canal.atender(gh, tmp_path, runner)
    runner.assert_called_once()

    gh.aprobaciones[17].append(aprobacion(gh.items[17]))
    assert canal.atender(gh, tmp_path, runner)
    assert runner.call_count == 2

    assert not canal.atender(gh, tmp_path, runner)
    assert runner.call_count == 2
    assert len(gh.comentarios) == 2


def test_solo_valida_el_nodo_del_comentario_rest_que_aprueba(monkeypatch):
    gh = canal.GitHub()
    datos = issue(17, intento=2)
    candidato = aprobacion(datos, node_id="IC_aprobado")
    otro_intento = aprobacion(issue(), node_id="IC_otro")
    api = Mock(side_effect=[
        [otro_intento, candidato],
        {"data": {"node": {"__typename": "IssueComment", "editor": None, "lastEditedAt": None}}},
    ])
    monkeypatch.setattr(gh, "_api", api)
    assert gh.aprobado(canal.encargo_de(datos))
    assert api.call_count == 2
    assert api.call_args.args == ("POST", "graphql")
    consulta = api.call_args.kwargs["datos"]
    assert consulta["variables"] == {"id": "IC_aprobado"}
    assert "IC_aprobado" not in consulta["query"]
    assert "query" in consulta["query"] and "mutation" not in consulta["query"]


@pytest.mark.parametrize("respuesta", [
    {"data": {"node": {"__typename": "IssueComment", "editor": {"login": "editor"}, "lastEditedAt": None}}},
    {"data": {"node": {"__typename": "IssueComment", "editor": None, "lastEditedAt": "2026-12-29T14:00:00Z"}}},
    {"data": {"node": {"__typename": "IssueComment", "editor": None}}},
    {"data": {"node": {"__typename": "IssueComment", "lastEditedAt": None}}},
    {"data": {"node": {"editor": None, "lastEditedAt": None}}},
    {"data": {"node": {"__typename": "PullRequestReviewComment", "editor": None, "lastEditedAt": None}}},
    {"data": {"node": None}},
    {"data": None},
    {"errors": [{"message": "sin permiso"}],
     "data": {"node": {"__typename": "IssueComment", "editor": None, "lastEditedAt": None}}},
])
def test_validacion_graphql_incompleta_o_con_edicion_no_autoriza(monkeypatch, respuesta):
    gh = canal.GitHub()
    datos = issue()
    candidato = aprobacion(datos, node_id="IC_aprobado")
    monkeypatch.setattr(gh, "_api", Mock(side_effect=[[candidato], respuesta]))
    assert not gh.aprobado(canal.encargo_de(datos))


def test_aprobacion_sin_node_id_no_autoriza(monkeypatch):
    gh = canal.GitHub()
    datos = issue()
    api = Mock(return_value=[aprobacion(datos)])
    monkeypatch.setattr(gh, "_api", api)
    assert not gh.aprobado(canal.encargo_de(datos))
    api.assert_called_once()


@pytest.mark.parametrize("atendido, salida", [(False, 3), (True, 0)])
def test_sondeo_solicita_turno_sin_atender_jira(monkeypatch, tmp_path, atendido, salida):
    monkeypatch.setattr(despachador, "LOGS", tmp_path)
    monkeypatch.setattr(despachador.sys, "platform", "darwin")
    monkeypatch.setattr(despachador.sys, "argv", ["despachador.py", "--sondear-innovacion-github"])
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    (tmp_path / canal.ACTIVACION).touch()
    monkeypatch.setattr(despachador, "motivo_de_pausa", lambda *_: "")
    monkeypatch.setattr(despachador, "resolver_motor", lambda *_: pytest.fail("El sondeo entró en la cola Jira"))

    def sondeo(logs, scripts, *, numero, fd_cerrojo):
        assert numero is None
        assert fd_cerrojo is not None
        return atendido

    monkeypatch.setattr(canal, "procesar", sondeo)
    assert despachador.main_con_latido() == salida
