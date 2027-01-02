"""ARQ-319: recetas sin IA para los atascos conocidos."""
import datetime as dt
import json
from unittest import mock

import pytest

import despachador as d
import resolutor as r

AHORA = dt.datetime(2026, 12, 25, 12, tzinfo=dt.timezone.utc)
ARRANQUE = AHORA - dt.timedelta(minutes=20)
RED = "Sin conexión con la API (error de red)."
TIEMPO = "Falló `python3 -m pytest -q…` (código 1):\ntests/test_lento.py: Timeout"


def bloqueado(clave="ARQ-1", motivo=RED, **extra):
    return {"clave": clave, "estado": "por_hacer", "etiquetas": ["bloqueado"], "motivo": motivo,
            "fecha": (AHORA - dt.timedelta(hours=1)).isoformat(), **extra}


def en_curso(**extra):
    return {"clave": "ARQ-237", "estado": "en_curso", "etiquetas": [], "mio": True, "estado_local": True,
            "reclamo": ARRANQUE - dt.timedelta(minutes=5), **extra}


def plan(tickets, historial=()):
    return r.planificar(tickets, list(historial), AHORA, ARRANQUE)


def linea(clave, causa="red", receta="devolver", horas=2, resultado="ok"):
    return {"ticket": clave, "causa": causa, "receta": receta, "resultado": resultado,
            "evento": (AHORA - dt.timedelta(hours=horas)).isoformat()}


@pytest.mark.parametrize("motivo,causa", [
    (RED, "red"),
    ("Falló `jira issue move ARQ-1…` (código 1):\ndial tcp: i/o timeout", "jira"),
    ("Falló `jira issue move ARQ-1…` (código 1):\nstatus 503", "jira"),
    ("Falló `jira issue move ARQ-1…` (código 1):\nstatus 401", None),
    ("El CI no arrancó en el PR", "ci_no_arranca"),
    ("Falló el CI: tests", None),
    (TIEMPO, "tiempo_test:tests/test_lento.py"),
    ("Command ['claude', 'tests/test_lento.py'] timed out after 9 seconds", None),
    ("Tiempo agotado", None),
    ("algo raro", None),
])
def test_clasificar(motivo, causa):
    assert r.clasificar(bloqueado(motivo=motivo, diff=["scripts/otro.py"])) == causa


@pytest.mark.parametrize("diff", [["tests/test_lento.py"], ["scripts/lento.py"], None])
def test_timeout_que_toca_el_diff_o_sin_diff_no_tiene_receta(diff):
    assert plan([bloqueado(motivo=TIEMPO, diff=diff)])[0].receta == "sin_receta"


def test_devuelve_como_maximo_dos_veces():
    assert plan([bloqueado()], [linea("ARQ-1", horas=30)])[0].receta == "devolver"
    tercera = plan([bloqueado()], [linea("ARQ-1", horas=30), linea("ARQ-1", horas=40)])[0]
    assert (tercera.receta, tercera.resultado) == ("sin_receta", "tope agotado")


@pytest.mark.parametrize("extra", [{"etiquetas": ["bloqueado", "manual"]},
                                   {"etiquetas": ["bloqueado", "revision-humana"]},
                                   {"pr": "url"}, {"reintento": True}, {"estado": "en_curso"}])
def test_no_toca(extra):
    assert plan([bloqueado(**extra)]) == []


def test_huerfano_anterior_al_arranque():
    assert [a.receta for a in plan([en_curso()])] == ["huerfano"]


@pytest.mark.parametrize("extra", [{"reclamo": AHORA}, {"estado_local": False}, {"pr": "url"}, {"mio": False}])
def test_huerfano_que_no_se_toca(extra):
    assert plan([en_curso(**extra)]) == []


def test_tres_tickets_en_24h_escalan():
    assert {a.receta for a in plan([bloqueado("ARQ-1"), bloqueado("ARQ-2")])} == {"devolver"}
    assert {a.receta for a in plan([bloqueado(f"ARQ-{n}") for n in (1, 2, 3)])} == {"escalar"}
    viejos = [linea("ARQ-8", horas=30), linea("ARQ-9", horas=30)]
    assert plan([bloqueado()], viejos)[0].receta == "devolver"


@pytest.mark.parametrize("motivo", [
    "Falló `pytest`:\nFAILED tests/test_despachador_red.py::test_x - AssertionError: assert timeout == 30",
    "Falló `pytest`:\ntests/test_lento.py: KeyError\nel servidor: Timeout",
    "Falló `pytest`:\nFAILED tests/test_a.py::test_b - Failed: Timeout >10.0s\nFAILED tests/test_c.py::test_d - KeyError",
    "Falló `pytest`:\ntests/test_red.py::test_x - KeyError: timeout_s",
])
def test_timeout_sin_marca_del_test_o_con_asercion(motivo):
    assert r.clasificar(bloqueado(motivo=motivo, diff=["scripts/despachador.py"])) is None


def test_formato_pytest_timeout():
    motivo = "FAILED tests/test_lento.py::test_x - Failed: Timeout >10.0s"
    assert r.clasificar(bloqueado(motivo=motivo, diff=["a.py"])) == "tiempo_test:tests/test_lento.py"


def test_timeout_de_jira_via_subprocess():
    motivo = "Command '['jira', 'issue', 'move']' timed out after 600 seconds"
    assert r.clasificar(bloqueado(motivo=motivo)) == "jira"


def test_bloqueo_ya_devuelto_no_se_toca():
    hecho = linea("ARQ-1", horas=1)
    assert plan([bloqueado()], [hecho]) == []
    assert plan([bloqueado()], [{**hecho, "resultado": "error: x"}])[0].receta == "devolver"


def test_causa_con_arregla_motor_abierto_no_se_reintenta():
    assert r.planificar([bloqueado()], [], AHORA, ARRANQUE, abiertas={"red"})[0].receta == "escalar"


def test_etiqueta_de_causa_larga_no_colisiona():
    a, b = (f"tiempo_test:tests/test_un_nombre_de_fichero_muy_largo_{x}.py" for x in "ab")
    assert d._etiqueta_causa(a) != d._etiqueta_causa(b)
    assert d._etiqueta_causa("red") == "causa-red"


def test_parsear_arranque():
    assert r.parsear_arranque("{ sec = 100, usec = 5 } x").timestamp() == 100
    assert r.parsear_arranque("") is None


# --- adaptador en despachador.py ---

@pytest.fixture
def jira(tmp_path, monkeypatch):
    """Jira falso: bloqueados por red; guarda los comandos que escriben."""
    estado = {"claves": ["ARQ-1"], "motor": [], "comandos": [], "comentarios": [], "labels": ["bloqueado"],
              "hilo": [("yo", f"⛔ No pude.\n\n{RED}")], "dependencias": {}}
    hace_una_hora = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.000+0000")

    def api(metodo, ruta, cuerpo=None, params=None):
        if ruta.endswith("/myself"):
            return {"accountId": "yo"}
        if ruta.endswith("/comment"):
            return {"comments": [{"created": hace_una_hora, "body": texto, "author": {"accountId": autor}}
                                 for autor, texto in estado["hilo"]]}
        if "/issue/" in ruta:
            clave = ruta.rsplit("/", 1)[1]
            fin = estado["dependencias"][clave]  # sin entrada: Jira falla
            return {"key": estado.get("alias", {}).get(clave, clave),
                    "fields": {"status": {"statusCategory": {"key": fin}},
                               "statuscategorychangedate": "2026-12-27T10:00:00.000+0000"}}
        if "arregla-motor" in params["jql"]:
            return {"issues": estado["motor"]}
        return {"issues": [{"key": k, "fields": {"labels": estado["labels"],
                                                 "status": {"statusCategory": {"key": "new"}}}}
                           for k in estado["claves"]]}

    monkeypatch.setattr(d, "LOGS", tmp_path)
    monkeypatch.setattr(d, "CONSUMO", tmp_path / "consumo.jsonl")
    monkeypatch.setattr(d, "api", api)
    monkeypatch.setattr(d, "jira", lambda *a: estado["comandos"].append(a))
    monkeypatch.setattr(d, "comentar", lambda k, t: estado["comentarios"].append((k, t)))
    monkeypatch.setattr(d, "log", lambda m: None)
    monkeypatch.setattr(d, "pr_abierto_de", lambda k: None)
    monkeypatch.setattr(d.validador, "leer_reintento", lambda logs, k: None)
    monkeypatch.setattr(d, "sh_resultado", lambda *a, **k: (1, "", ""))
    estado["registro"] = lambda: [json.loads(x) for x in (tmp_path / "resolutor.jsonl").read_text().splitlines()]
    estado["logs"] = tmp_path
    return estado


def test_devuelve_y_anota(jira):
    d.resolver_atascos()
    assert jira["comandos"] == [("issue", "edit", "ARQ-1", "--label", "-bloqueado", "--no-input")]
    fila = jira["registro"]()[0]
    assert {k: fila[k] for k in ("ticket", "causa", "receta", "intento", "resultado")} == {
        "ticket": "ARQ-1", "causa": "red", "receta": "devolver", "intento": 1, "resultado": "ok"}


def test_simular_no_escribe(jira):
    assert [a.receta for a in d.resolver_atascos(simular=True)] == ["devolver"]
    assert jira["comandos"] == [] and not (jira["logs"] / "resolutor.jsonl").exists()


def test_escalado_crea_uno_y_luego_actualiza(jira):
    jira["claves"] = ["ARQ-1", "ARQ-2", "ARQ-3"]
    d.resolver_atascos()
    assert [c[:2] for c in jira["comandos"]] == [("issue", "create")]
    assert "-larregla-motor" in jira["comandos"][0] and "-lmanual" in jira["comandos"][0]
    jira["motor"] = [{"key": "ARQ-99", "fields": {"description": "Afectados: ARQ-1, ARQ-2, ARQ-3"}}]
    d.resolver_atascos()
    jira["claves"].append("ARQ-4")
    d.resolver_atascos()
    assert len(jira["comandos"]) == 1
    assert [(k, "ARQ-4" in t) for k, t in jira["comentarios"]] == [("ARQ-99", True)]
    assert len(jira["registro"]()) == 4


def test_sin_receta_no_escribe_en_jira_ni_repite(jira, monkeypatch):
    monkeypatch.setattr(r, "clasificar", lambda t: None)
    d.resolver_atascos()
    d.resolver_atascos()
    assert jira["comandos"] == [] and jira["comentarios"] == []
    assert [f["resultado"] for f in jira["registro"]()] == ["sin receta"]


def test_fallo_de_jira_no_interrumpe(jira, monkeypatch):
    monkeypatch.setattr(d, "jira", mock.Mock(side_effect=RuntimeError("caído")))
    d.resolver_atascos()
    assert jira["registro"]()[0]["resultado"].startswith("error")
    monkeypatch.setattr(d, "api", mock.Mock(side_effect=RuntimeError("caído")))
    assert d.resolver_atascos() == []


@pytest.mark.parametrize("rescate", [True, False])
def test_huerfano_reutiliza_recolector_y_conserva_commits(jira, monkeypatch, rescate):
    monkeypatch.setattr(d, "_ramas_locales", lambda *a: ["ARQ-237-x"])
    monkeypatch.setattr(d, "rescatar_rama", lambda *a: rescate)
    recoger = mock.Mock(return_value=["ARQ-237"])
    monkeypatch.setattr(d, "recoger_huerfanos", recoger)
    if rescate:
        assert d._recoger_tras_reinicio("ARQ-237") == "ok"
        assert recoger.call_args.kwargs["espera"] == dt.timedelta(0)
    else:
        with pytest.raises(RuntimeError):
            d._recoger_tras_reinicio("ARQ-237")
        recoger.assert_not_called()


def test_recolector_sin_espera_no_bloquea(jira, monkeypatch):
    reciente = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    cambio = {"created": reciente, "historyMetadata": {"type": d._TIPO_RECLAMO, "extraData": {"reclamo": "a" * 32}}}
    mover, etiquetar = mock.Mock(), mock.Mock()
    assert d.recoger_huerfanos(buscar=lambda: [{"key": "ARQ-237"}], cuenta="yo", historial=lambda *a: cambio,
                               vigente=lambda *a: True, pr_de=lambda k: None, mover=mover,
                               etiquetar=etiquetar, comentar_fn=mock.Mock(), espera=dt.timedelta(0)) == ["ARQ-237"]
    mover.assert_called_once_with("ARQ-237")


@pytest.mark.parametrize("autor,posterior", [
    ("yo", "Recuperado: la ejecución anterior se interrumpió (10:00)"),
    ("yo", "El PR se cerró sin fusionar: url"),
    ("otro", "Lo dejo parado"),
    ("otro", f"⛔ No pude.\n\n{RED}"),
])
def test_un_comentario_posterior_anula_el_bloqueo_antiguo(jira, autor, posterior):
    jira["hilo"].insert(0, (autor, posterior))  # del más nuevo al más antiguo
    assert [a.receta for a in d.resolver_atascos()] == ["sin_receta"]
    assert jira["comandos"] == []


@pytest.mark.parametrize("posterior", ["🔁 Retrospectiva\n\ntexto", "[vigía] Cuello de botella"])
def test_un_comentario_inocuo_no_anula_el_bloqueo(jira, posterior):
    jira["hilo"].insert(0, ("yo", posterior.replace("[vigía]", d.MARCA_VIGIA)))
    assert [a.receta for a in d.resolver_atascos()] == ["devolver"]


def test_no_devuelve_dos_veces_el_mismo_bloqueo(jira):
    d.resolver_atascos()
    d.resolver_atascos()
    assert len(jira["comandos"]) == 1


def test_arregla_motor_abierto_frena_tras_24h(jira):
    viejo = {**linea("ARQ-8", receta="escalar", horas=48), "huella": "x"}
    (jira["logs"] / "resolutor.jsonl").write_text(json.dumps(viejo) + "\n")
    jira["motor"] = [{"key": "ARQ-99", "fields": {"labels": ["arregla-motor", "causa-red"], "description": ""}}]
    assert [a.receta for a in d.resolver_atascos()] == ["escalar"]
    assert [k for k, _ in jira["comentarios"]] == ["ARQ-99"] and jira["comandos"] == []


# --- ARQ-427: apartados que esperaban dependencias ---

# Motivo real de ARQ-331 (26/12/2026), tal como lo publica apartar().
MOTIVO_331 = ("Falta la dependencia ARQ-328: /pausa usa lo que ella cree, y en la referencia local de origin/main "
              "(25/12/2026) no hay ningún commit de ARQ-328 ni mecanismo de pausa o interruptor en "
              "plantillas/redaccion. ARQ-326 sí está fusionado. Una persona debe fusionar ARQ-328 y enlazarlo como "
              "bloqueante, o decidir sacar /pausa y /reanudar de este ticket. Conviene resolver a la vez las "
              "preguntas de «Contexto».")


def apartado(motivo=MOTIVO_331, cabecera="⏸️ Aplazado: faltan datos o evidencia."):
    return ("yo", f"{cabecera}\n\n{motivo}\n\nLog: /ruta/log\nCuando esté resuelto, quita la etiqueta.")


@pytest.fixture
def espera(jira):
    jira.update(claves=["ARQ-331"], labels=["aplazado", "talla-s"], hilo=[apartado()],
                dependencias={"ARQ-328": "done", "ARQ-326": "done"})
    return jira


def test_arq331_antes_y_despues(espera):
    espera["dependencias"]["ARQ-328"] = "indeterminate"
    assert d.resolver_atascos() == [] and espera["comandos"] == []
    espera["dependencias"]["ARQ-328"] = "done"
    d.resolver_atascos()
    assert espera["comandos"] == [("issue", "edit", "ARQ-331", "--label", "-aplazado", "--no-input")]
    assert "ARQ-328, ARQ-326" in espera["comentarios"][0][1]
    fila = espera["registro"]()[0]
    assert fila["causa"] == "dependencias" and fila["dependencias_terminadas"].startswith("2026-12-27")
    d.resolver_atascos()  # el mismo apartado no se devuelve dos veces
    assert len(espera["comandos"]) == 1 and len(espera["registro"]()) == 1


def test_bloqueado_por_dependencia_quita_solo_bloqueado(espera):
    espera.update(labels=["bloqueado", "talla-s"], hilo=[
        ("yo", "🔁 Retrospectiva: nada"),
        apartado("Depende de ARQ-328.", "⛔ El equipo de agentes no pudo completar este ticket.")])
    d.resolver_atascos()
    assert espera["comandos"] == [("issue", "edit", "ARQ-331", "--label", "-bloqueado", "--no-input")]


@pytest.mark.parametrize("cambio", [
    {"dependencias": {"ARQ-328": "done"}},  # ARQ-326 no consultable
    {"alias": {"ARQ-328": "ARQ-999"}},
    {"hilo": [("yo", MOTIVO_331)]},  # sin marca automática
    {"hilo": [("yo", "Esperad, no lo cojáis"), apartado()]},  # comentario posterior, misma cuenta
    {"hilo": [apartado("No hay fuente; ver ARQ-328.")]},
    {"hilo": [apartado("Depende de ARQ-328 y además falta la fuente.")]},
    {"hilo": [apartado("Depende de ARQ-328. " + "x" * 1500)]},
    {"labels": ["aplazado", "bloqueado"]},
    *({"hilo": [apartado(m)]} for m in (
        "Depende de ARQ-328 y de que una persona apruebe el gasto.",
        "Depende de ARQ-328; antes hay que decidir el proveedor.",
        "Pendiente de ARQ-328 y de la clave de API de Cloudflare.",
        "Falta la dependencia ARQ-328 y las credenciales de Instagram.",
        "Falta la dependencia ARQ-328 y la spec no está aprobada.",
        "Depende de ARQ-328. La spec no está aprobada.",
        "Depende de ARQ-328 y ARQ-326..330.")),
    *({"labels": ["aplazado", e]} for e in ("manual", "revision-humana", "atasco", "arregla-motor", "seguridad")),
])
def test_ante_la_duda_no_toca(espera, cambio):
    espera.update(cambio)
    d.resolver_atascos()
    assert espera["comandos"] == [] and espera["comentarios"] == []


# Motivos reales recortados (BOLO-181, BOLO-239, ARQ-110) y los dos de la validación, sin nombres.
@pytest.mark.parametrize("motivo", [
    "Depende de ARQ-328. La persona responsable debe decidir el formato de salida.",
    "Depende de ARQ-328. Los criterios son contradictorios.",
    "Depende de ARQ-328: hay que elegir entre dos formatos.",
    "Depende de ARQ-328. ARQ-326 sí está fusionado. No está claro qué dispara el envío.",
    "Faltan decisiones que debe tomar el responsable del producto: (1) si la validación legal está aprobada.",
    "Faltan la dependencia y las decisiones de las que parte el ticket: (1) el esquema de BOLO-229.",
    "Falta que una persona confirme (entre paréntesis, mi propuesta): 1) Cuenta, público, idioma y tono.",
])
def test_motivo_que_pide_algo_mas_no_es_espera(motivo):
    assert r.claves_en_espera(motivo, "ARQ-331") == []


def test_limite_total_por_ticket(espera):
    filas = [linea("ARQ-331", horas=h) for h in (50, 60)]
    (espera["logs"] / "resolutor.jsonl").write_text("".join(json.dumps(f) + "\n" for f in filas))
    assert [a.resultado for a in d.resolver_atascos()] == ["tope agotado"]
    assert d.resolver_atascos() == [] and espera["comandos"] == []
    assert espera["registro"]()[:2] == filas


def test_simular_dependencias(espera, monkeypatch):
    mensajes = []
    monkeypatch.setattr(d, "log", mensajes.append)
    d.resolver_atascos(simular=True)
    assert "quitaría «aplazado» (terminadas: ARQ-328, ARQ-326)" in mensajes[-1]
    assert espera["comandos"] == [] and espera["comentarios"] == []
    assert not (espera["logs"] / "resolutor.jsonl").exists()
