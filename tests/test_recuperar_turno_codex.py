"""ARQ-408: cambios que Codex deja sin commit cuando se corta una corrección. Git real, motor doble.

Secuencia real de ARQ-340 (29/12/2026) y ARQ-412 (30/12/2026): la validación falla, Codex corrige, el límite de uso
corta el turno y el intento siguiente encuentra el árbol sucio. Los motivos citados salen de sus registros."""

import datetime as dt
import json
import subprocess
from unittest import mock

import pytest

import despachador as d
import turnos_codex

LIMITE = "You’ve hit your usage limit. Upgrade to Pro or try again at 7:47 PM."
MOTIVO_GIT = ("La puerta falló porque los cambios siguen sin commit. El commit corresponde a la factoría.")
MOTIVO_SOCKETS = ("No pude verificar la corrección: la prueba relacionada falla al iniciar el servidor local con "
                  "`PermissionError: [Errno 1] Operation not permitted` al enlazar `127.0.0.1`.")


def git(ruta, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          cwd=ruta, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def worktree(tmp_path, monkeypatch):
    for quien in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{quien}_NAME", "t")
        monkeypatch.setenv(f"GIT_{quien}_EMAIL", "t@example.invalid")
    repo, ruta = tmp_path / "repo", tmp_path / "ARQ-1"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("a", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "inicio")
    git(repo, "worktree", "add", "-q", "-b", "ARQ-1-x", str(ruta))
    git(repo, "remote", "add", "origin", str(repo))
    git(repo, "fetch", "-q", "origin", "main")
    return ruta


@pytest.fixture
def ticket():
    return {"clave": "ARQ-1", "tipo": "Tarea", "resumen": "Un cambio", "descripcion": "d", "comentarios": "-",
            "talla": d.TALLAS["talla-s"], "etiquetas": ["talla-s"], "motor": "codex", "rama": "ARQ-1-x"}


@pytest.fixture
def entorno(tmp_path, worktree, ticket):
    """Rama con el commit del agente ya hecho, como cuando empieza una corrección."""
    (worktree / "a.txt").write_text("v1", encoding="utf-8")
    git(worktree, "commit", "-qam", "ARQ-1: primera versión")
    with mock.patch.multiple(d, LOGS=tmp_path / "logs", CONSUMO=tmp_path / "c.jsonl", comentar_info=mock.DEFAULT,
                             exigir_guardarrailes=mock.DEFAULT, ejecutar_tests=mock.DEFAULT, ejecutar_e2e=mock.DEFAULT,
                             _ejecutar_motor=mock.DEFAULT,
                             ruta_resultado=lambda clave, sufijo="": tmp_path / f"resultado{sufijo}.json") as dobles:
        dobles["ejecutar_e2e"].return_value = ""
        yield dobles


def turno(t, ruta, motor, origen="validación"):
    return d.corregir_con_programador(t, ruta, "falla el escenario 2", 1, origen, lanzar=motor)


def cortar(t, ruta, error=None, origen="validación"):
    """Un turno que cambia un fichero, crea otro y se corta."""
    def motor(_t, ruta, *a, **kw):
        (ruta / "a.txt").write_text("v2", encoding="utf-8")
        (ruta / "nuevo.txt").write_text("n", encoding="utf-8")
        raise error or d.ErrorLimiteUso(LIMITE, dt.datetime.now())

    with pytest.raises(type(error) if error else d.ErrorLimiteUso):
        turno(t, ruta, motor, origen)


def bloquear_turno(t, ruta, motivo, cambia=True):
    def motor(_t, ruta, prompt, talla, tope, log, resultado, **kw):
        if cambia:
            (ruta / "a.txt").write_text("a medias", encoding="utf-8")
        resultado.write_text(json.dumps({"resultado": "bloqueado", "motivo": motivo, "resumen": "", "rechazados": []}))

    with pytest.raises(RuntimeError, match="no pudo corregir"):
        turno(t, ruta, motor)


def rechaza(t, ruta, patron, entorno):
    """No confirma nada, no llama al modelo, no toca el worktree y deja copia en rescate/."""
    antes, estado = git(ruta, "rev-parse", "HEAD"), git(ruta, "status", "--porcelain")
    with pytest.raises(d.ErrorTrabajoSinCommit, match=patron) as e:
        d.verificar_con_correccion(t, ruta)
    entorno["_ejecutar_motor"].assert_not_called()
    entorno["ejecutar_tests"].assert_not_called()
    assert git(ruta, "rev-parse", "HEAD") == antes and git(ruta, "status", "--porcelain") == estado
    return str(e.value)


@pytest.mark.parametrize("error", [None, d.ErrorRed("Sin conexión con la API")])
def test_un_turno_cortado_se_confirma_sin_llamar_al_modelo(entorno, worktree, ticket, error):
    base = git(worktree, "rev-parse", "HEAD")
    cortar(ticket, worktree, error)
    d.verificar_con_correccion(ticket, worktree)  # el intento siguiente
    entorno["_ejecutar_motor"].assert_not_called()
    entorno["ejecutar_tests"].assert_called_once()
    assert git(worktree, "status", "--porcelain") == ""
    assert git(worktree, "rev-parse", "HEAD^") == base
    assert git(worktree, "show", "--name-only", "--format=").split() == ["a.txt", "nuevo.txt"]
    assert ticket["sin_revisor_interno"] is True
    aviso = entorno["comentar_info"].call_args.args[1]
    assert git(worktree, "rev-parse", "HEAD")[:12] in aviso and "Sin otra llamada al modelo" in aviso
    assert turnos_codex.leer(d.LOGS, "ARQ-1") is None


def test_un_ok_que_cae_antes_del_commit_se_recupera(entorno, worktree, ticket):
    def motor(_t, ruta, prompt, talla, tope, log, resultado, **kw):
        (ruta / "a.txt").write_text("v2", encoding="utf-8")
        resultado.write_text(json.dumps({"resultado": "ok", "resumen": "r", "rechazados": []}))

    with mock.patch.object(d, "confirmar_trabajo_codex", side_effect=KeyboardInterrupt), pytest.raises(KeyboardInterrupt):
        turno(ticket, worktree, motor)
    d.verificar_con_correccion(ticket, worktree)
    entorno["_ejecutar_motor"].assert_not_called()
    assert git(worktree, "show", "HEAD:a.txt") == "v2"


def test_con_los_tests_en_rojo_corrige_sobre_el_fallo_real(entorno, worktree, ticket):
    cortar(ticket, worktree)
    entorno["ejecutar_tests"].side_effect = [RuntimeError("1 failed: test_a"), None]
    corregir = mock.Mock()
    d.verificar_con_correccion(ticket, worktree, corregir_fn=corregir)
    hallazgos = corregir.call_args.args[2]
    assert "test_a" in hallazgos and "sin commit:\n" not in hallazgos


def test_las_pruebas_que_faltan_quedan_pendientes(entorno, worktree, ticket):
    cortar(ticket, worktree)
    entorno["ejecutar_e2e"].return_value = "listen EPERM 127.0.0.1"
    d.verificar_con_correccion(ticket, worktree)
    assert ticket["e2e_sin_ejecutar"] is True
    assert "SIN EJECUTAR" in entorno["comentar_info"].call_args.args[1]


@pytest.mark.parametrize("motivo", [MOTIVO_GIT, MOTIVO_SOCKETS])
def test_un_bloqueado_nunca_cuenta_como_ok(entorno, worktree, ticket, motivo):
    """Ni aunque el motivo culpe a Git o al sandbox: el texto de Codex no es prueba."""
    bloquear_turno(ticket, worktree, motivo)
    rechaza(ticket, worktree, "incompleto", entorno)


def test_un_bloqueado_sin_cambios_no_deja_registro(entorno, worktree, ticket):
    bloquear_turno(ticket, worktree, MOTIVO_SOCKETS, cambia=False)
    assert turnos_codex.leer(d.LOGS, "ARQ-1") is None
    d.verificar_con_correccion(ticket, worktree)


def test_sin_registro_no_se_atribuye_y_el_aviso_no_se_repite(entorno, worktree, ticket):
    """El estado en que quedaron ARQ-340 y ARQ-412: anteriores al registro de turnos."""
    (worktree / "a.txt").write_text("¿de quién?", encoding="utf-8")
    primero = rechaza(ticket, worktree, "no hay registro", entorno)
    rama = f"rescate/ARQ-1-x-wip-{turnos_codex.arbol(worktree)[:12]}"
    assert rama in primero and rama in ticket["rescates"]
    assert git(worktree, "show", f"{rama}:a.txt") == "¿de quién?"
    segundo = rechaza(ticket, worktree, "igual que en el aviso anterior", entorno)
    assert len(segundo) < len(primero)
    assert len(git(worktree, "branch", "--list", "rescate/*").splitlines()) == 1


def test_lo_que_cambia_otro_despues_del_turno_no_se_confirma(entorno, worktree, ticket):
    cortar(ticket, worktree)
    (worktree / "ajeno.txt").write_text("de una persona", encoding="utf-8")
    rechaza(ticket, worktree, "han cambiado después", entorno)


def test_otro_commit_en_la_rama_invalida_el_registro(entorno, worktree, ticket):
    cortar(ticket, worktree)
    git(worktree, "commit", "-q", "--allow-empty", "-m", "ajeno")
    rechaza(ticket, worktree, "cambiado de commit", entorno)


@pytest.mark.parametrize("campo", ["rama", "worktree", "ticket"])
def test_el_registro_de_otro_trabajo_no_vale(entorno, worktree, ticket, campo):
    cortar(ticket, worktree)
    turnos_codex.guardar(d.LOGS, "ARQ-1", {**turnos_codex.leer(d.LOGS, "ARQ-1"), campo: "otro"})
    rechaza(ticket, worktree, "otro ticket, rama o worktree", entorno)


@pytest.mark.parametrize("error", [RuntimeError("Codex no devolvió JSON válido"), d.ErrorTope("sin presupuesto")])
def test_un_fallo_de_contrato_o_de_tope_no_se_recupera(entorno, worktree, ticket, error):
    cortar(ticket, worktree, error)
    rechaza(ticket, worktree, "estado: fallido", entorno)


def test_una_caida_a_mitad_del_turno_no_se_recupera(entorno, worktree, ticket):
    def motor(_t, ruta, *a, **kw):
        (ruta / "a.txt").write_text("v2", encoding="utf-8")
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        turno(ticket, worktree, motor)
    rechaza(ticket, worktree, "estado: en_curso", entorno)


def test_la_correccion_de_una_revision_de_pr_no_se_sube_a_medias(entorno, worktree, ticket):
    cortar(ticket, worktree, origen="revisión")
    rechaza(ticket, worktree, "otra puerta", entorno)


def test_el_puntero_alterado_para_antes_de_usar_git(entorno, worktree, ticket):
    cortar(ticket, worktree)
    (worktree / ".git").write_text("gitdir: /otro/sitio", encoding="utf-8")
    with mock.patch.object(d, "sh") as sh, pytest.raises(d.ErrorTrabajoSinCommit, match="puntero .git"):
        d.verificar_con_correccion(ticket, worktree)
    sh.assert_not_called()


def test_un_repositorio_anidado_no_se_confirma(entorno, worktree, ticket):
    cortar(ticket, worktree)
    (worktree / "x").mkdir()
    git(worktree / "x", "init", "-q")
    with pytest.raises(d.ErrorTrabajoSinCommit, match="repositorio Git"):
        d.verificar_con_correccion(ticket, worktree)
    entorno["_ejecutar_motor"].assert_not_called()


@pytest.mark.parametrize("nombre, texto", [
    (".env", "X=1"), ("conf/servidor.pem", "clave-privada"), ("b.py", "t = '" + "gh" + "p_" + "a1B2" * 9 + "'")])
def test_los_secretos_no_entran_en_el_commit_ni_en_el_aviso(entorno, worktree, ticket, nombre, texto):
    def motor(_t, ruta, *a, **kw):
        (ruta / nombre).parent.mkdir(exist_ok=True)
        (ruta / nombre).write_text(texto, encoding="utf-8")
        raise d.ErrorLimiteUso(LIMITE, dt.datetime.now())

    with pytest.raises(d.ErrorLimiteUso):
        turno(ticket, worktree, motor)
    assert texto not in rechaza(ticket, worktree, "secretos: " + nombre, entorno)


def test_un_ejemplo_de_entorno_no_es_un_secreto(worktree):
    (worktree / ".env.example").write_text("TOKEN=", encoding="utf-8")
    assert turnos_codex.ficheros_con_secretos(worktree, "HEAD", turnos_codex.arbol(worktree)) == []


def test_si_cambia_durante_el_commit_se_deshace(entorno, worktree, ticket):
    cortar(ticket, worktree)
    confirmar = d.confirmar_trabajo_codex

    def con_carrera(t, ruta, puntero):
        (ruta / "tarde.txt").write_text("x", encoding="utf-8")
        confirmar(t, ruta, puntero)

    base = git(worktree, "rev-parse", "HEAD")
    with mock.patch.object(d, "confirmar_trabajo_codex", con_carrera), \
            pytest.raises(d.ErrorTrabajoSinCommit, match="mientras"):
        d.verificar_con_correccion(ticket, worktree)
    assert git(worktree, "rev-parse", "HEAD") == base and (worktree / "tarde.txt").exists()


@pytest.mark.parametrize("motor", ["claude", "opencode"])
def test_los_otros_motores_siguen_igual(entorno, worktree, ticket, motor):
    ticket["motor"] = motor
    (worktree / "a.txt").write_text("v2", encoding="utf-8")
    corregir = mock.Mock(side_effect=lambda t, ruta, *a: git(ruta, "commit", "-qam", "ARQ-1: corrige"))
    d.verificar_con_correccion(ticket, worktree, corregir_fn=corregir)
    assert "cambios sin commit" in corregir.call_args.args[2]


def test_el_diagnostico_no_gasta_en_retrospectiva_ni_cuenta_como_fallo_del_motor():
    error = d.ErrorTrabajoSinCommit("x")
    with mock.patch.object(d, "retrospectiva_de_fallo") as retro:
        assert d.fallo_tras_retrospectiva({"clave": "ARQ-1"}, error, None, None) is error
    retro.assert_not_called()
    assert not d.es_fallo_motor({"clave": "ARQ-1"}, error)


def test_limpiar_conserva_el_worktree_si_codex_solo_creo_ficheros(entorno, worktree, ticket):
    def motor(_t, ruta, *a, **kw):
        (ruta / "nuevo.txt").write_text("n", encoding="utf-8")
        raise d.ErrorLimiteUso(LIMITE, dt.datetime.now())

    with pytest.raises(d.ErrorLimiteUso):
        turno(ticket, worktree, motor)
    d.limpiar(ticket, worktree, "ARQ-1-x", rescatar=True)
    assert (worktree / "nuevo.txt").exists()


def solo_nuevo(_t, ruta, *a, **kw):
    (ruta / "nuevo.txt").write_text("n", encoding="utf-8")
    raise d.ErrorLimiteUso(LIMITE, dt.datetime.now())


def cortar_solo_nuevo(t, ruta):
    with pytest.raises(d.ErrorLimiteUso):
        turno(t, ruta, solo_nuevo)


def test_limpiar_tambien_conserva_con_el_motor_del_entorno(entorno, worktree, ticket, monkeypatch):
    del ticket["motor"]
    monkeypatch.setenv("DESPACHADOR_MOTOR", "codex")
    cortar_solo_nuevo(ticket, worktree)
    d.limpiar(ticket, worktree, "ARQ-1-x", rescatar=True)
    assert (worktree / "nuevo.txt").exists()


def test_un_registro_antiguo_no_retiene_un_worktree_limpio(entorno, worktree, ticket):
    cortar(ticket, worktree)
    git(worktree, "stash", "-qu")
    assert turnos_codex.leer(d.LOGS, "ARQ-1")
    assert d.turno_codex_pendiente("ARQ-1", worktree) is None


@pytest.mark.parametrize("origen", ["tope", "integración con main"])
def test_las_puertas_previas_al_pr_se_recuperan(entorno, worktree, ticket, origen):
    cortar(ticket, worktree, origen=origen)
    d.verificar_con_correccion(ticket, worktree)
    entorno["_ejecutar_motor"].assert_not_called()
    assert git(worktree, "show", "HEAD:a.txt") == "v2"


@pytest.fixture
def con_pr(entorno, worktree, tmp_path, monkeypatch):
    """Worktree de un ticket con PR abierto: la rama local está en la cabeza remota."""
    proyecto = mock.Mock(repo=tmp_path / "repo", worktrees=tmp_path)
    monkeypatch.setattr(d, "proyecto_de", lambda clave: proyecto)
    git(worktree, "remote", "add", "pr", str(tmp_path / "remoto"))
    git(tmp_path, "clone", "-q", "--bare", str(tmp_path / "repo"), str(tmp_path / "remoto"))
    git(worktree, "remote", "set-url", "origin", str(tmp_path / "remoto"))
    git(worktree, "fetch", "-q", "origin", "ARQ-1-x:refs/remotes/origin/ARQ-1-x")
    return {"rama": "ARQ-1-x"}


def test_con_pr_abierto_recupera_y_no_vuelve_a_corregir(con_pr, entorno, worktree, ticket):
    cortar(ticket, worktree)
    assert d.recuperar_para_reintento(ticket, con_pr) == (worktree, "ARQ-1-x")
    assert git(worktree, "show", "HEAD:nuevo.txt") == "n"
    ticket["_turno_recuperado"] = True
    previo = {"url_pr": "https://github.com/o/r/pull/7", "rama": "ARQ-1-x", "reintentos": 0}
    with mock.patch.object(d, "automerge_parado", return_value=True), \
            mock.patch.object(d, "desactivar_automerge"), mock.patch.object(d, "corregir_con_programador") as corregir, \
            mock.patch.object(d, "version_al_fusionar", return_value=True), \
            mock.patch.object(d, "verificar_con_correccion", side_effect=InterruptedError), \
            pytest.raises(InterruptedError):
        d.reintentar_validacion(ticket, worktree, "ARQ-1-x", previo)
    corregir.assert_not_called()


def test_con_pr_recupera_tambien_la_segunda_vuelta(con_pr, entorno, worktree, ticket):
    git(worktree, "commit", "-q", "--allow-empty", "-m", "ARQ-1: vuelta 1, sin subir")
    cortar(ticket, worktree, origen="tests")
    assert d.recuperar_para_reintento(ticket, con_pr) == (worktree, "ARQ-1-x")
    assert git(worktree, "show", "HEAD:a.txt") == "v2"


def test_con_el_pr_avanzado_sigue_la_via_normal(con_pr, entorno, worktree, ticket, tmp_path):
    cortar(ticket, worktree)
    otro = tmp_path / "otro"
    git(tmp_path, "clone", "-q", "-b", "ARQ-1-x", str(tmp_path / "remoto"), str(otro))
    git(otro, "commit", "-q", "--allow-empty", "-m", "de una persona")
    git(otro, "push", "-q", "origin", "ARQ-1-x")
    assert d.recuperar_para_reintento(ticket, con_pr) is None
    assert (worktree / "nuevo.txt").exists()


@pytest.mark.parametrize("preparar", ["bloqueado", "ajeno"])
def test_con_pr_lo_no_atribuible_no_bloquea(con_pr, entorno, worktree, ticket, preparar):
    if preparar == "bloqueado":
        bloquear_turno(ticket, worktree, MOTIVO_SOCKETS)
    else:
        cortar(ticket, worktree)
        (worktree / "ajeno.txt").write_text("x", encoding="utf-8")
    antes = git(worktree, "rev-parse", "HEAD")
    assert d.recuperar_para_reintento(ticket, con_pr) is None
    assert git(worktree, "rev-parse", "HEAD") == antes and git(worktree, "status", "--porcelain")


def test_el_worktree_de_un_pr_se_copia_antes_de_borrarlo(entorno, worktree, ticket, tmp_path):
    cortar_solo_nuevo(ticket, worktree)
    d.atender_pr._cerrar_worktree(d, mock.Mock(repo=tmp_path / "repo"), worktree)
    assert not worktree.exists()
    rama = git(tmp_path / "repo", "branch", "--list", "rescate/*", "--format=%(refname:short)")
    assert git(tmp_path / "repo", "show", f"{rama}:nuevo.txt") == "n"
    assert turnos_codex.leer(d.LOGS, "ARQ-1") is None


def test_el_reintento_copia_los_ficheros_nuevos_antes_de_rehacer_el_worktree(con_pr, entorno, worktree, ticket, tmp_path):
    ticket["resumen"] = "x"
    cortar_solo_nuevo(ticket, worktree)
    with mock.patch.object(d, "preparar_raiz_worktrees", return_value=tmp_path):
        ruta, rama = d.preparar_worktree(ticket)
    assert (ruta, rama) == (worktree, "ARQ-1-x") and not (worktree / "nuevo.txt").exists()
    copia = next(r for r in ticket["rescates"] if "-wip-" in r)
    assert git(tmp_path / "repo", "show", f"{copia}:nuevo.txt") == "n"
