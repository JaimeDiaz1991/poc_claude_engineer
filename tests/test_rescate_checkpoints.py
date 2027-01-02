"""ARQ-228: defensa en código de los checkpoints y del rescate de trabajo."""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador as d  # noqa: E402
import traspasos  # noqa: E402

RAMA = "ARQ-9-algo"


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=cwd,
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    origen, repo = tmp_path / "origen.git", tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origen)], check=True)
    subprocess.run(["git", "clone", "-q", str(origen), str(repo)], check=True, capture_output=True)
    git(repo, "config", "user.name", "t")  # el código bajo prueba también crea commits: no depende de la máquina
    git(repo, "config", "user.email", "t@example.invalid")
    git(repo, "switch", "-q", "-c", "main")
    (repo / "f.txt").write_text("base")
    git(repo, "add", "f.txt")
    git(repo, "commit", "-qm", "base")
    git(repo, "push", "-q", "origin", "main")
    proyecto = mock.Mock(repo=repo)
    raiz = tmp_path / "wt"
    raiz.mkdir()
    with mock.patch.object(d, "LOGS", tmp_path / "logs"), mock.patch.object(d, "proyecto_de", return_value=proyecto), \
            mock.patch.object(d, "CONSUMO", tmp_path / "logs" / "consumo.jsonl"), \
            mock.patch.object(d, "preparar_raiz_worktrees", return_value=raiz):
        yield repo


def rama_con_commit(repo, fichero):
    git(repo, "switch", "-q", "-C", RAMA, "main")
    (repo / fichero).write_text(fichero)
    git(repo, "add", fichero)
    git(repo, "commit", "-qm", fichero)
    sha = git(repo, "rev-parse", "HEAD")
    git(repo, "switch", "-q", "main")
    return sha


def test_preparar_worktree_con_rama_remota_rescata_los_commits_locales(repo):
    remoto = rama_con_commit(repo, "remoto.txt")
    git(repo, "push", "-q", "origin", RAMA)
    local = rama_con_commit(repo, "local.txt")
    t = {"clave": "ARQ-9", "resumen": "algo"}
    ruta, rama = d.preparar_worktree(t)
    assert (rama, git(ruta, "rev-parse", "HEAD")) == (RAMA, remoto)
    assert t["rescates"] == [f"rescate/{RAMA}-{local[:7]}"]
    assert git(repo, "rev-parse", t["rescates"][0]) == local


def test_rescate_imposible_explica_que_hacer(repo):
    rama_con_commit(repo, "local.txt")
    git(repo, "branch", "rescate", "main")
    with pytest.raises(RuntimeError, match=f"git branch copia/{RAMA} {RAMA}.*git branch -D {RAMA}.*bloqueado"):
        d.preparar_worktree({"clave": "ARQ-9", "resumen": "algo"})


def test_limpiar_conserva_cambios_sin_commit_y_el_reintento_los_copia(repo):
    t = {"clave": "ARQ-9", "resumen": "algo"}
    ruta, rama = d.preparar_worktree(t)
    (ruta / "f.txt").write_text("sin commit")
    d.limpiar(t, ruta, rama, rescatar=True)  # sin puntero: registro «completada»
    assert (ruta / "f.txt").read_text() == "sin commit"
    nuevo = {"clave": "ARQ-9", "resumen": "algo"}
    d.preparar_worktree(nuevo)
    assert git(repo, "show", f"{nuevo['rescates'][0]}:f.txt") == "sin commit"


def test_limpiar_retira_el_worktree_sin_cambios_versionados(repo):
    t = {"clave": "ARQ-9", "resumen": "algo"}
    ruta, rama = d.preparar_worktree(t)
    (ruta / "nuevo.txt").write_text("sin seguimiento")
    d.limpiar(t, ruta, rama, rescatar=True)
    assert not ruta.exists()


def test_el_bloqueo_en_jira_nombra_la_rama_rescate(repo, tmp_path):
    sha = rama_con_commit(repo, "local.txt")
    with mock.patch.object(d, "jira"), mock.patch.object(d, "comentar") as comentar, \
            mock.patch.object(d, "anotar_estado"), mock.patch.object(d, "log"):
        d.bloquear({"clave": "ARQ-9", "rama": RAMA}, "fallo", tmp_path / "a.log")
    assert f"rescate/{RAMA}-{sha[:7]}" in comentar.call_args.args[1]


@pytest.mark.parametrize("contrato", [True, False])
def test_no_se_completa_con_cambios_necesarios(tmp_path, contrato):
    almacen = traspasos.AlmacenEjecuciones(tmp_path)
    reg = almacen.iniciar("ARQ-9", RAMA, str(tmp_path))
    reg = almacen.guardar(reg, "planificada", plan="p", validar=contrato)
    reg = almacen.guardar(reg, "implementada")
    reg = almacen.guardar(reg, "revisada", findings="CAMBIOS NECESARIOS")
    with pytest.raises(traspasos.ErrorRegistro):
        almacen.guardar(reg, "completada")


def test_lanzar_agente_usa_el_plan_del_checkpoint(tmp_path):
    fuente = tmp_path / "prompt.md"
    fuente.write_text("ticket {clave}; resultado {resultado}")
    resultado = tmp_path / "resultado.json"
    logs = tmp_path / "logs"

    def motor(t, ruta, *a, **k):
        almacen = traspasos.AlmacenEjecuciones(logs)
        puntero = json.loads((almacen.raiz / "ARQ-9" / "incompleta.json").read_text())
        reg = almacen.leer("ARQ-9", puntero["execution_id"], RAMA, str(ruta))
        reg = almacen.guardar(reg, "planificada", plan="plan del checkpoint")
        reg = almacen.guardar(reg, "implementada")
        reg = almacen.guardar(reg, "revisada", findings="APROBADO")
        almacen.guardar(reg, "completada")
        resultado.write_text(json.dumps({"resultado": "ok", "plan": "otro plan del JSON"}))
        return {"total_cost_usd": 0}

    t = {"clave": "ARQ-9", "rama": RAMA, "tipo": "Task", "resumen": "algo", "descripcion": "",
         "talla": d.TALLAS["talla-s"], "motor": "claude"}
    with mock.patch.object(d, "LOGS", logs), mock.patch.object(d, "exigir_guardarrailes"), \
            mock.patch.object(d, "comentar_info") as comentar, mock.patch.object(d, "_ejecutar_motor", motor):
        datos = d.lanzar_agente(t, tmp_path, resultado, tmp_path / "a.log", plantilla_path=fuente)
    assert datos["plan"] == t["plan"] == "plan del checkpoint"
    assert "plan del checkpoint" in comentar.call_args_list[0].args[1]


@pytest.mark.parametrize("motor", ["opencode", "claude", "codex", None])
def test_codex_prepara_segun_el_motor_del_checkpoint(repo, motor):
    ticket = {"clave": "ARQ-9", "resumen": "algo", "motor": "codex"}
    ruta, rama = d.preparar_worktree(ticket)
    (ruta / "avance.txt").write_text("avance confirmado")
    git(ruta, "add", "avance.txt")
    git(ruta, "commit", "-qm", "avance confirmado")
    avance = git(ruta, "rev-parse", "HEAD")
    (ruta / "f.txt").write_text("en índice")
    git(ruta, "add", "f.txt")
    (ruta / "f.txt").write_text("en disco")
    (ruta / "nuevo.txt").write_text("sin seguimiento")
    (repo / ".git" / "info" / "exclude").write_text("local.tmp\n")
    (ruta / "local.tmp").write_text("ignorado")
    almacen = traspasos.AlmacenEjecuciones(d.LOGS)
    estado = almacen.iniciar(ticket["clave"], rama, str(ruta), motor=motor)
    estado = almacen.guardar(estado, "planificada", plan="Plan")
    carpeta = almacen.ruta(ticket["clave"], estado["execution_id"])
    puntero = carpeta.parent / "incompleta.json"
    bytes_puntero = puntero.read_bytes()

    nueva, _ = d.preparar_worktree(ticket)
    if motor in {"codex", None}:
        assert nueva == ruta
        assert puntero.read_bytes() == bytes_puntero
        assert git(ruta, "show", ":f.txt") == "en índice"
        with mock.patch.object(d, "exigir_guardarrailes"), mock.patch.object(d, "_ejecutar_motor") as ejecutar, \
                pytest.raises(traspasos.ErrorRegistro, match="checkpoint Codex parcial"):
            d.lanzar_agente({**ticket, "rama": rama}, ruta, ruta / "resultado.json", ruta / "motor.log")
        ejecutar.assert_not_called()
        return
    assert git(nueva, "rev-parse", "HEAD") == git(repo, "rev-parse", "origin/main")
    assert git(nueva, "status", "--porcelain") == ""
    rescate, = ticket["rescates"]
    assert git(repo, "show", f"{rescate}:f.txt") == "en disco"
    assert git(repo, "show", f"{rescate}^:f.txt") == "en índice"
    assert git(repo, "show", f"{rescate}:nuevo.txt") == "sin seguimiento"
    assert git(repo, "rev-parse", f"{rescate}^^") == avance
    assert not puntero.exists()
    assert (carpeta / "interrumpida-cambio-motor.json").read_bytes() == bytes_puntero
    assert (carpeta / "estado.json").exists()
    copia = ruta.parent / f".rescate-{ticket['clave']}-{estado['execution_id']}"
    assert (copia / "local.tmp").read_text() == "ignorado"

    with mock.patch.object(d, "exigir_guardarrailes"), \
            mock.patch.object(d, "_ejecutar_motor", side_effect=RuntimeError("máquina de prueba")), \
            pytest.raises(RuntimeError, match="máquina de prueba"):
        d.lanzar_agente({**ticket, "rama": rama}, nueva, nueva / "resultado.json", nueva / "motor.log")
    nuevo = almacen.reanudar(ticket["clave"], rama, str(nueva))
    assert nuevo["execution_id"] != estado["execution_id"]
    assert (nuevo["motor"], nuevo["phase"]) == ("codex", "iniciada")


def test_codex_bloquea_si_no_puede_guardar_el_rescate(repo):
    ticket = {"clave": "ARQ-9", "resumen": "algo", "motor": "codex"}
    ruta, rama = d.preparar_worktree(ticket)
    (ruta / "nuevo.txt").write_text("avance")
    almacen = traspasos.AlmacenEjecuciones(d.LOGS)
    estado = almacen.iniciar(ticket["clave"], rama, str(ruta), motor="opencode")
    carpeta = almacen.ruta(ticket["clave"], estado["execution_id"])
    puntero = carpeta.parent / "incompleta.json"
    antes = puntero.read_bytes(), (carpeta / "estado.json").read_bytes()
    git(repo, "branch", "rescate")
    with pytest.raises(d.ErrorRescateCheckpoint, match="rescate/") as fallo:
        d.preparar_worktree(ticket)
    assert not d.es_fallo_motor({**ticket, "preparando": True}, fallo.value)
    assert d.causa_de_fallo(fallo.value) == "registro"
    assert (puntero.read_bytes(), (carpeta / "estado.json").read_bytes()) == antes
    assert (ruta / "nuevo.txt").read_text() == "avance"
    assert git(ruta, "branch", "--show-current") == rama


def test_codex_conserva_checkpoint_si_no_puede_mover_el_worktree(repo):
    ticket = {"clave": "ARQ-9", "resumen": "algo", "motor": "codex"}
    ruta, rama = d.preparar_worktree(ticket)
    (ruta / "nuevo.txt").write_text("avance")
    almacen = traspasos.AlmacenEjecuciones(d.LOGS)
    estado = almacen.iniciar(ticket["clave"], rama, str(ruta), motor="opencode")
    puntero = almacen.ruta(ticket["clave"], estado["execution_id"]).parent / "incompleta.json"
    git(repo, "worktree", "lock", str(ruta))

    with pytest.raises(traspasos.ErrorRegistro, match="worktree move"):
        d.preparar_worktree(ticket)
    assert almacen.reanudar(ticket["clave"], rama, str(ruta)) == estado
    assert puntero.exists()
    assert (ruta / "nuevo.txt").read_text() == "avance"
    assert git(ruta, "branch", "--show-current") == rama


@pytest.fixture
def checkpoint_discordante(repo):
    ticket = {"clave": "ARQ-9", "resumen": "algo"}
    ruta, rama = d.preparar_worktree(ticket)
    (ruta / "f.txt").write_text("en índice")
    git(ruta, "add", "f.txt")
    (ruta / "f.txt").write_text("en disco")
    (ruta / "nuevo.txt").write_text("sin seguimiento")
    almacen = traspasos.AlmacenEjecuciones(d.LOGS)
    estado = almacen.iniciar(ticket["clave"], rama + "-largo", str(ruta), motor="opencode")
    carpeta = almacen.ruta(ticket["clave"], estado["execution_id"])
    return ticket, ruta, rama, carpeta


@pytest.mark.parametrize("motor", ["claude", "codex", "opencode"])
def test_discordancia_aparta_antes_de_preparar_git(repo, checkpoint_discordante, motor):
    ticket, ruta, rama, carpeta = checkpoint_discordante
    puntero = carpeta.parent / "incompleta.json"
    indice = Path(git(ruta, "rev-parse", "--path-format=absolute", "--git-path", "index"))

    def instantanea():
        return (git(repo, "show-ref"), git(repo, "worktree", "list", "--porcelain"),
                indice.read_bytes(), (ruta / "f.txt").read_bytes(), (ruta / "nuevo.txt").read_bytes(),
                puntero.read_bytes(), (carpeta / "estado.json").read_bytes())

    antes = instantanea()
    with mock.patch.object(d, "preparar_raiz_worktrees") as preparar, mock.patch.object(d, "log") as log:
        with pytest.raises(d.ErrorCheckpointApartado, match="identidad pendiente"):
            d.preparar_worktree({**ticket, "motor": motor})
    preparar.assert_not_called()
    mensaje, = [c.args[0] for c in log.call_args_list]
    assert f"«{rama}-largo»" in mensaje and f"«{rama}»" in mensaje
    assert instantanea() == antes


@pytest.mark.parametrize("nitro", [False, True])
@pytest.mark.parametrize("peso_cero", [False, True])
def test_selector_aparta_entre_motores_y_reclasifica(repo, checkpoint_discordante, nitro, peso_cero, monkeypatch):
    ticket, ruta, rama, carpeta = checkpoint_discordante
    issue = {"key": ticket["clave"], "fields": {"labels": ["talla-s", "spec-ok", "motor-opencode"],
                                               "description": "OBJETIVO: x\nFICHEROS: f.txt\nHECHO CUANDO: y",
                                               "priority": {"name": "High"}}}
    pendiente = {"key": "ARQ-10", "fields": {"labels": ["talla-s", "spec-propuesta"]}}
    if peso_cero:
        pendiente["fields"] = {**issue["fields"], "priority": {"name": "Low"}}
    motivo_identidad = d._TEXTOS_DESPACHADOR["checkpoint_identidad_pendiente"]
    puntero = carpeta.parent / "incompleta.json"
    puntero_original = puntero.read_bytes()
    aceptar = mock.Mock(return_value="")
    config = SimpleNamespace(motores_auto=("claude", "codex", "opencode"))
    presupuesto = d.Presupuesto(pesos_proyectos={"ARQ": 0} if peso_cero else {})

    def api_jira(_metodo, _ruta, *, params, **_):
        if params.get("nextPageToken") == "segunda":
            return {"issues": [pendiente], "isLast": True}
        return {"issues": [issue], "nextPageToken": "segunda", "isLast": False}

    monkeypatch.setattr(d, "api", api_jira)
    monkeypatch.setattr(d, "main_en_rojo", lambda *_: "")
    monkeypatch.setattr(d, "nitro_activo", lambda: nitro)
    monkeypatch.setattr(d, "motores_frenados", lambda *_: {})
    monkeypatch.setattr(d, "orden_auto", lambda *_: (config.motores_auto, presupuesto))
    monkeypatch.setattr(d, "preparar_motor_auto", lambda *_: (presupuesto, ""))
    monkeypatch.setenv("DESPACHADOR_MOTOR", "auto")

    def seleccionar(motor, *, auto=False, local=False):
        monkeypatch.setenv("DESPACHADOR_MOTOR", motor)
        salida = {}
        elegido = d.siguiente_ticket(p=presupuesto, exigir_spec=True, nitro=nitro, solo_opencode=local,
                                     motor=motor if auto else None, aceptar=aceptar, salida=salida)
        assert salida.get("motivo") == motivo_identidad
        return elegido

    with mock.patch.object(d, "_detalle_ticket", side_effect=lambda t, _: t) as detalle, \
            mock.patch.object(d, "log") as log, mock.patch.object(d, "preflight_ticket_motor") as preflight:
        for motor in ("claude", "codex", "opencode"):
            assert seleccionar(motor) is None
            assert seleccionar(motor, auto=True) is None
        elegido, motor, motivo, espera = d.elegir_auto(config, [], presupuesto, d.dt.datetime.now())
        assert elegido is None and not motor and espera
        assert motivo == motivo_identidad
        assert seleccionar("claude", local=True) is None
        assert d.procesar_ticket(ticket.copy(), mock.Mock(), []) == (0, True)
        detalle.assert_not_called()
        aceptar.assert_not_called()
        preflight.assert_not_called()
        assert sum("identidad pendiente" in c.args[0] for c in log.call_args_list) == 1
        assert puntero.read_bytes() == puntero_original

        git(ruta, "commit", "--allow-empty", "-qm", "cambio de HEAD")
        assert seleccionar("codex", auto=True) is None
        assert sum("identidad pendiente" in c.args[0] for c in log.call_args_list) == 2
        assert (carpeta.parent / "incompleta.json").exists()
        assert not list(carpeta.glob("interrumpida-*.json"))

        movido = ruta.with_name("movido")
        git(repo, "worktree", "move", str(ruta), str(movido))
        assert seleccionar("codex", auto=True) is None
        assert seleccionar("opencode") is None
        assert sum("identidad pendiente" in c.args[0] for c in log.call_args_list) == 3
        assert (carpeta.parent / "incompleta.json").exists()

        git(movido, "branch", "-m", rama + "-largo")
        git(repo, "worktree", "move", str(movido), str(ruta))
        assert d.preparar_worktree({**ticket, "motor": "claude"}) == (ruta, rama + "-largo")
        assert not (carpeta / "identidad-pendiente.json").exists()


# Proyección de registros, cierres y trazas reales del 30/12/2026, sin rutas ni textos de agentes.
MUESTRAS_OPENCODE = json.loads(
    (Path(__file__).parent / "fixtures" / "checkpoints_opencode_arq414_415.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("muestra", MUESTRAS_OPENCODE, ids=["ARQ-414", "ARQ-415"])
@pytest.mark.parametrize("fuente", [
    "libro", "traza", "traza_larga", "evento_antiguo", "traza_anterior", "sin_evidencia",
])
def test_codex_atribuye_checkpoint_antiguo(repo, muestra, fuente):
    estado = dict(muestra["estado"])
    traza = muestra["traza"]
    inicio = d.dt.datetime.fromisoformat(traza["inicio"]).astimezone()
    if fuente in ("traza_larga", "evento_antiguo"):
        # Conserva el evento real y ajusta el intervalo de la ejecución para la regresión.
        evento = d.dt.datetime.fromtimestamp(traza["evento"]["timestamp"] / 1000).astimezone()
        inicio = evento - d.dt.timedelta(minutes=44)
        demora = 22 if fuente == "traza_larga" else 62
        estado["updated_at"] = (evento + d.dt.timedelta(minutes=demora)).isoformat()
    ticket = {"clave": estado["ticket"], "resumen": "algo", "motor": "codex"}
    ruta, rama = d.preparar_worktree(ticket)
    estado.update(worktree=str(ruta), branch=rama, plan="Plan", findings="APROBADO")
    almacen = traspasos.AlmacenEjecuciones(d.LOGS)
    carpeta = almacen.ruta(ticket["clave"], estado["execution_id"])
    carpeta.mkdir(parents=True)
    puntero = carpeta.parent / "incompleta.json"
    puntero.write_text(json.dumps(muestra["puntero"]))
    (carpeta / "estado.json").write_text(json.dumps(estado))
    d.preparar_agentes_opencode(carpeta)
    assert (carpeta / muestra["config_opencode"]).exists()
    if fuente == "libro":
        cierre = dict(muestra["cierre"])
        # El libro original usa hora local de Madrid. La prueba puede ejecutarse en otra zona.
        instante = d.dt.datetime.fromisoformat(cierre["ts"] + "+01:00")
        cierre["ts"] = instante.astimezone().replace(tzinfo=None).isoformat()
        libro = d.LOGS / "gasto" / "2026-W52.jsonl"
        libro.parent.mkdir()
        libro.write_text(json.dumps(cierre) + "\n")
    if fuente in ("traza", "traza_larga", "evento_antiguo", "traza_anterior"):
        (d.LOGS / f"{ticket['clave']}-{inicio:%Y%m%d-%H%M%S}.log").write_text(
            json.dumps(traza["evento"]) + "\n")
        if fuente == "traza_anterior":
            posterior = inicio + d.dt.timedelta(minutes=1)
            (d.LOGS / f"{ticket['clave']}-{posterior:%Y%m%d-%H%M%S}.log").touch()
    (ruta / "avance.txt").write_text("trabajo recuperable")
    nueva, _ = d.preparar_worktree(ticket)
    if fuente in ("libro", "traza", "traza_larga"):
        assert not puntero.exists()
        assert (carpeta / "interrumpida-cambio-motor.json").is_file()
        assert git(nueva, "rev-parse", "HEAD") == git(repo, "rev-parse", "origin/main")
        assert not (nueva / "avance.txt").exists()
        assert git(repo, "show", f"{ticket['rescates'][0]}:avance.txt") == "trabajo recuperable"
    else:
        assert puntero.exists()
        assert (nueva / "avance.txt").read_text() == "trabajo recuperable"


@pytest.mark.parametrize("tipo", ["medido", "devuelto", "ajeno"])
def test_codex_atribuye_checkpoint_antiguo_por_consumo(repo, tipo):
    # Proyección de una fila real de consumo.jsonl tras un fallo de revisión.
    muestra = Path(__file__).parent / "fixtures" / "consumo_opencode_bolo258.jsonl"
    consumo = json.loads(muestra.read_text(encoding="utf-8"))
    ticket = {"clave": consumo["clave"], "resumen": "algo", "motor": "codex"}
    ruta, rama = d.preparar_worktree(ticket)
    almacen = traspasos.AlmacenEjecuciones(d.LOGS)
    estado = almacen.iniciar(ticket["clave"], rama, str(ruta))
    carpeta = almacen.ruta(ticket["clave"], estado["execution_id"])
    inicio = d.dt.datetime.fromisoformat(consumo["inicio"])
    actualizado = inicio + d.dt.timedelta(minutes=5)
    estado.update(phase="implementada", plan="Plan", updated_at=actualizado.astimezone().isoformat())
    (carpeta / "estado.json").write_text(json.dumps(estado))
    if tipo != "medido":
        # Si el adaptador no escribió la fila, devolver_por_motor la crea al fallar, sin duración.
        consumo.pop("minutos")
        demora = 10 if tipo == "devuelto" else d.TIEMPO_MAX_AGENTE + 61
        consumo.update(inicio=(actualizado + d.dt.timedelta(seconds=demora)).isoformat(),
                       devuelto_motor=True)
    d.CONSUMO.write_text(json.dumps(consumo) + "\n")
    (ruta / "avance.txt").write_text("trabajo recuperable")
    nueva, _ = d.preparar_worktree(ticket)
    if tipo == "ajeno":
        assert (carpeta.parent / "incompleta.json").is_file()
        assert (nueva / "avance.txt").is_file()
    else:
        assert (carpeta / "interrumpida-cambio-motor.json").is_file()
        assert not (nueva / "avance.txt").exists()
        assert git(repo, "show", f"{ticket['rescates'][0]}:avance.txt") == "trabajo recuperable"
