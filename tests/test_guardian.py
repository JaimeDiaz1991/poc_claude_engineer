"""ARQ-318: guardián del despachador con reloj, launchctl y sysctl simulados."""
import datetime as dt
import fcntl
import json
import os
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import guardian  # noqa: E402

AHORA = dt.datetime(2026, 12, 25, 3, 30)


class Sistema:
    """Simula launchctl, sysctl y osascript."""

    def __init__(self, cargado=True, despertado=None, kickstart=0):
        self.cargado, self.despertado, self.kickstart = cargado, despertado, kickstart
        self.llamadas, self.avisos = [], []

    def __call__(self, orden, **_):
        self.llamadas.append(orden)
        codigo, salida = 0, ""
        if orden[0] == "launchctl" and orden[1] == "print":
            codigo = 0 if self.cargado else 113
        elif orden[0] == "launchctl":
            codigo = self.kickstart
        elif orden[0] == "sysctl":
            if self.despertado is None:
                codigo = 1
            else:
                salida = f"{{ sec = {int(self.despertado.timestamp())}, usec = 5 }} Fri Dec 25"
        return subprocess.CompletedProcess(orden, codigo, salida, "")

    def notificar(self, titulo, texto, activo=False):
        self.avisos.append((titulo, texto, activo))
        return True

    def kicks(self):
        return [o for o in self.llamadas if o[:2] == ["launchctl", "kickstart"]]


def latido(logs, hace_min):
    fin = AHORA - dt.timedelta(minutes=hace_min)
    (logs / "latido.json").write_text(json.dumps({"fin": fin.isoformat()}))


def pasar(logs, sistema, ahora=AHORA):
    return guardian.revisar(logs, ahora, ejecutar=sistema, notificar=sistema.notificar, uid=501)


def registro(logs):
    ruta = logs / "guardian.jsonl"
    return [json.loads(x) for x in ruta.read_text().splitlines()] if ruta.exists() else []


def test_latido_viejo_relanza_sin_k_y_lo_anota(tmp_path):
    latido(tmp_path, 25)
    s = Sistema()
    assert pasar(tmp_path, s) == "kickstart"
    assert s.kicks() == [["launchctl", "kickstart", "gui/501/dev.agentes-lab.despachador"]]
    [linea] = registro(tmp_path)
    assert linea["hora"] == AHORA.isoformat(timespec="seconds")
    assert linea["minutos_parados"] == 25 and linea["accion"] == "kickstart"


@pytest.mark.parametrize("intervalo,hace,actua", [(None, 20, False), (None, 21, True),
                                                  ("30", 45, False), ("30", 61, True), ("basura", 21, True)])
def test_umbral_de_dos_intervalos(tmp_path, intervalo, hace, actua):
    if intervalo:
        (tmp_path / "intervalo").write_text(intervalo)
    latido(tmp_path, hace)
    s = Sistema()
    pasar(tmp_path, s)
    assert bool(s.kicks()) is actua


@pytest.mark.parametrize("caso", ["cerrojo", "manual", "limite", "apagado"])
def test_no_hace_nada(tmp_path, caso):
    latido(tmp_path, 90)
    s = Sistema(cargado=caso != "apagado")
    hasta = (AHORA + dt.timedelta(hours=1)).astimezone()
    cerrojo = None
    if caso == "cerrojo":
        cerrojo = open(tmp_path / "despachador.lock", "w")
        fcntl.flock(cerrojo, fcntl.LOCK_EX)
    elif caso == "manual":
        guardian.horarios.escribir_pausa(tmp_path / "pausa-manual", hasta)
    elif caso == "limite":
        (tmp_path / "pausa-hasta").write_text(hasta.replace(tzinfo=None).isoformat())
    assert pasar(tmp_path, s) == ""
    assert not s.kicks() and not s.avisos and not registro(tmp_path)
    if cerrojo:
        cerrojo.close()


@pytest.mark.parametrize("emitir", [False, True])
def test_consumo_de_la_fase_real_con_lock_ocupado(tmp_path, monkeypatch, emitir):
    muestra = Path(__file__).parent / "fixtures" / "arq412_fase_agente.json"
    fase = json.loads(muestra.read_text())
    desde, vence = map(guardian._fecha, (fase["desde"], fase["timeout"]))
    estado = tmp_path / "ARQ-338.estado.json"
    with (tmp_path / "despachador.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        inicio = (desde - dt.timedelta(minutes=1)).timestamp()
        os.utime(lock.fileno(), (inicio, inicio))
        if emitir:
            import despachador as d
            monkeypatch.setattr(d, "LOGS", tmp_path)
            monkeypatch.setattr(d.estado_ticket, "_ahora", lambda: desde.astimezone())
            d.anotar_estado({"clave": "ARQ-338", "vueltas": fase["vuelta"]}, fase["fase"],
                            "programador corrigiendo", (vence - desde).total_seconds())
        else:
            estado.write_text(muestra.read_text())
        os.utime(estado, (desde.timestamp(), desde.timestamp()))
        s = Sistema(despertado=desde - dt.timedelta(hours=1))
        assert pasar(tmp_path, s, desde) == "ejecucion_activa"
        assert pasar(tmp_path, Sistema(), vence) == "host_no_observable"
        assert pasar(tmp_path, s, vence) == "ejecucion_activa" and not s.avisos  # margen para que corte el despachador
        vencida = vence + dt.timedelta(seconds=guardian.GRACIA_FASE)
        assert pasar(tmp_path, s, vencida) == "ejecucion_colgada"
        assert pasar(tmp_path, s, vencida + dt.timedelta(minutes=5)) == "ejecucion_colgada"
        assert len(s.avisos) == 1
        if emitir:
            d.anotar_estado({"clave": "ARQ-338"}, "ci", "esperando el CI", 3600)
            os.utime(estado, (desde.timestamp(), desde.timestamp()))
            assert pasar(tmp_path, s, desde) == "espera_saludable"
            assert pasar(tmp_path, s, vence) == "sondeo_atrasado"
            t = {"clave": "ARQ-338", "_limite_fusion": vence.astimezone()}
            aviso = d._aviso_de_fase(t, ("tests", d.CHECK_REVISION))
            checks = [{"name": nombre, "workflow": d._workflow_de(nombre), "bucket": "pass"}
                      for nombre in ("tests", d.CHECK_REVISION)]
            aviso(checks)
            os.utime(estado, (desde.timestamp(), desde.timestamp()))
            assert json.loads(estado.read_text())["fase"] == "fusion"
            assert pasar(tmp_path, s, desde) == "espera_saludable"
            assert pasar(tmp_path, Sistema(), desde) == "host_no_observable"
            assert pasar(tmp_path, s, vence) == "sondeo_atrasado"
            assert len(s.avisos) == 1
        assert not s.kicks()


@pytest.fixture
def pasada(tmp_path):
    """Pasada con el cerrojo tomado desde hace 2 h y un agente con el plazo vencido hace media."""
    def estado(nombre="ARQ-1", minutos=90, **campos):
        desde = AHORA - dt.timedelta(minutes=minutos)
        ruta = tmp_path / f"{nombre}.estado.json"
        ruta.write_text(json.dumps({"fase": "agente", "desde": desde.isoformat(),
                                    "timeout": (desde + dt.timedelta(hours=1)).isoformat(), **campos}))
        os.utime(ruta, (desde.timestamp(), desde.timestamp()))
        return ruta

    with (tmp_path / "despachador.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        inicio = (AHORA - dt.timedelta(hours=2)).timestamp()
        os.utime(lock.fileno(), (inicio, inicio))
        yield estado


DESPIERTO = AHORA - dt.timedelta(hours=8)


def test_el_veto_de_claude_no_calla_a_otro_motor(tmp_path, pasada):
    pasada()
    (tmp_path / "veto-claude").touch()
    s = Sistema(despertado=DESPIERTO)
    assert pasar(tmp_path, s) == "ejecucion_colgada" and len(s.avisos) == 1


def test_ignora_el_estado_de_una_pasada_anterior(tmp_path, pasada):
    """También en una pasada de innovación, que no escribe estado de ticket."""
    pasada(minutos=121)
    s = Sistema(despertado=DESPIERTO)
    assert pasar(tmp_path, s) == "" and not s.avisos


@pytest.mark.parametrize("campos", [{"timeout": None}, {"timeout": "basura"}, {"desde": None}, {"fase": "otra"}])
def test_estado_sin_plazo_legible_no_avisa(tmp_path, pasada, campos):
    pasada(**campos)
    s = Sistema(despertado=DESPIERTO)
    assert pasar(tmp_path, s) == "" and not s.avisos


def test_estado_corrupto_no_tumba_al_guardian(tmp_path, pasada):
    ruta = pasada()
    hora = ruta.stat().st_mtime
    ruta.write_text("{")
    os.utime(ruta, (hora, hora))
    assert pasar(tmp_path, Sistema(despertado=DESPIERTO)) == ""


def test_un_aviso_que_no_sale_se_reintenta(tmp_path, pasada):
    pasada()
    s = Sistema(despertado=DESPIERTO)
    intentos = []
    s.notificar = lambda *a: intentos.append(a) or len(intentos) > 1
    for _ in range(3):
        assert pasar(tmp_path, s) == "ejecucion_colgada"
    assert len(intentos) == 2


@pytest.mark.parametrize("ocupado", [False, True])
def test_solo_la_pasada_que_toma_el_cerrojo_renueva_su_inicio(tmp_path, monkeypatch, ocupado):
    import despachador as d
    ruta = tmp_path / "despachador.lock"
    ruta.touch()
    os.utime(ruta, (1000, 1000))
    vistos = []
    monkeypatch.setattr(d, "LOGS", tmp_path)
    monkeypatch.setattr(sys, "argv", ["despachador.py"])
    monkeypatch.setattr(d, "_pasada_con_cerrojo", lambda *a: vistos.append(ruta.stat().st_mtime) or 0)
    with ruta.open("a") as otro:
        if ocupado:
            fcntl.flock(otro, fcntl.LOCK_EX)
        assert d.main() == 0
    if ocupado:
        assert not vistos and ruta.stat().st_mtime == 1000
    else:
        assert vistos[0] > 1000


def test_cada_turno_de_opencode_estrena_plazo(tmp_path, monkeypatch):
    """Planificador, programador y revisor suman más de una hora sin que ninguno agote la suya."""
    import despachador as d
    monkeypatch.setattr(d, "LOGS", tmp_path)
    reloj = [AHORA.astimezone()]
    monkeypatch.setattr(d.estado_ticket, "_ahora", lambda: reloj[0])
    plazos = []

    def lanzar(*_, al_empezar, **__):
        for turno, rol in enumerate(("planificador", "programador", "revisor"), 1):
            al_empezar(rol, turno)
            plazos.append(json.loads((tmp_path / "ARQ-1.estado.json").read_text())["timeout"])
            reloj[0] += dt.timedelta(minutes=40)
        return {"veredicto": "APROBADO", "plan": "Plan", "resumen": "", "total_cost_usd": 0}

    monkeypatch.setattr(d, "lanzar_opencode", lanzar)
    d._ejecutar_opencode_legacy({"ticket": {"clave": "ARQ-1"}, "ruta": tmp_path, "prompt": "", "fase": "completa",
                                 "log_agente": tmp_path / "a.log", "resultado": tmp_path / "r.json"})
    esperados = [AHORA.astimezone() + dt.timedelta(minutes=60 + 40 * i) for i in range(3)]
    assert [dt.datetime.fromisoformat(p) for p in plazos] == esperados


@pytest.mark.parametrize("motor,accion", [("claude", ""), ("codex", ""), ("opencode", "kickstart")])
def test_pausa_por_limite_segun_motor(tmp_path, monkeypatch, motor, accion):
    monkeypatch.delenv("DESPACHADOR_MOTOR", raising=False)
    latido(tmp_path, 90)
    (tmp_path / "motor").write_text(motor + "\n")
    (tmp_path / "pausa-hasta").write_text((AHORA + dt.timedelta(hours=1)).isoformat())
    assert pasar(tmp_path, Sistema()) == accion


def test_kickstart_colgado_cuenta_como_intento(tmp_path):
    latido(tmp_path, 30)

    class Colgado(Sistema):
        def __call__(self, orden, **kw):
            if orden[:2] == ["launchctl", "kickstart"]:
                raise subprocess.TimeoutExpired(orden, 30)
            return super().__call__(orden, **kw)

    s = Colgado()
    assert [pasar(tmp_path, s) for _ in range(4)] == ["kickstart_fallido"] * 3 + ["aviso"]


def test_pausa_por_limite_vencida_no_frena(tmp_path):
    latido(tmp_path, 90)
    (tmp_path / "pausa-hasta").write_text((AHORA - dt.timedelta(minutes=1)).isoformat())
    assert pasar(tmp_path, Sistema()) == "kickstart"


def test_tres_por_hora_y_un_solo_aviso(tmp_path):
    latido(tmp_path, 30)
    s = Sistema()
    acciones = [pasar(tmp_path, s, AHORA + dt.timedelta(minutes=5 * i)) for i in range(8)]
    assert acciones == ["kickstart"] * 3 + ["aviso"] + [""] * 4
    assert len(s.kicks()) == 3 and len(s.avisos) == 1 and s.avisos[0][2] is True
    # pasada la hora vuelve a intentar, sin avisar otra vez
    despues = [pasar(tmp_path, s, AHORA + dt.timedelta(minutes=60 + 5 * i)) for i in range(5)]
    assert despues.count("kickstart") == 3 and len(s.avisos) == 1


def test_recuperar_el_latido_rearma_el_aviso(tmp_path):
    latido(tmp_path, 30)
    s = Sistema()
    for i in range(4):
        pasar(tmp_path, s, AHORA + dt.timedelta(minutes=5 * i))
    latido(tmp_path, -20)
    assert pasar(tmp_path, s, AHORA + dt.timedelta(minutes=21)) == ""
    for i in range(5):
        pasar(tmp_path, s, AHORA + dt.timedelta(minutes=90 + 5 * i))
    assert len(s.avisos) == 2


def test_kickstart_fallido_queda_anotado(tmp_path):
    latido(tmp_path, 30)
    assert pasar(tmp_path, Sistema(kickstart=1)) == "kickstart_fallido"
    assert registro(tmp_path)[0]["accion"] == "kickstart_fallido"


@pytest.mark.parametrize("hace_despertar,reposo", [(2, True), (300, False), (None, None)])
def test_registro_distingue_el_reposo(tmp_path, hace_despertar, reposo):
    latido(tmp_path, 60)
    despertado = None if hace_despertar is None else AHORA - dt.timedelta(minutes=hace_despertar)
    pasar(tmp_path, Sistema(despertado=despertado))
    assert registro(tmp_path)[0]["reposo"] is reposo


def test_sin_latido_cuenta_desde_la_primera_pasada(tmp_path):
    s = Sistema()
    assert pasar(tmp_path, s) == ""
    assert pasar(tmp_path, s, AHORA + dt.timedelta(minutes=25)) == "kickstart"
    assert registro(tmp_path)[0]["reposo"] is None


def test_estado_corrupto_no_rompe(tmp_path):
    latido(tmp_path, 30)
    (tmp_path / "guardian.json").write_text('{"intentos": 7}')
    assert pasar(tmp_path, Sistema()) == "kickstart"


def test_plist_cada_cinco_minutos_y_sin_ia():
    datos = plistlib.loads((RAIZ / "scripts" / "guardian.plist").read_bytes())
    assert datos["Label"] == "dev.agentes-lab.guardian"
    assert datos["StartInterval"] == 300 and datos["RunAtLoad"] is False
    assert datos["ProgramArguments"][-1].endswith("/scripts/guardian.py")
