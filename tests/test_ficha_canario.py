"""ARQ-439: ficha del canario con telemetría generada por el productor real y Jira simulado."""
import datetime as dt
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import despachador  # noqa: E402
import ficha_canario as fc  # noqa: E402
import telemetria_capacidad as tc  # noqa: E402

SITIO = "https://ejemplo.atlassian.net"
T0 = dt.datetime(2027, 1, 2, 6, tzinfo=dt.timezone.utc)
AHORA = T0 + dt.timedelta(hours=6, minutes=1)


def escribir(logs, version="1.2.3"):
    """Una pasada con un ticket de 600 s y dos evaluaciones iguales separadas 300 s."""
    s = [0]
    reloj = dict(utc=lambda: T0 + dt.timedelta(seconds=s[0]), mono=lambda: float(s[0]))

    def pasada(inicio):
        s[0] = inicio
        r = tc.Registro(logs, version, **reloj)
        r.emitir("inicio")
        r.emitir("evaluacion", modo="auto", freno="ninguno", politica="p",
                 motores={"codex": "cuota", "claude": "sesion"})
        return r

    r = pasada(0)
    r.emitir("fin")
    r = pasada(300)
    r.ocupado = True
    r.emitir("ocupada", motor="codex")
    s[0] = 900
    r.emitir("libre", cierre="hecho")
    r.emitir("fin")


class Jira:
    def __init__(self, fallo=False):
        self.llamadas, self.fallo = [], fallo

    def __call__(self, metodo, ruta, cuerpo=None, params=None, **_):
        self.llamadas.append((metodo, ruta, cuerpo))
        if metodo == "POST" and self.fallo:
            raise OSError("caído")
        return {"key": fc.DESTINO}

    @property
    def comentarios(self):
        return [c for m, _, c in self.llamadas if m == "POST"]


def publicar(logs, jira, codigo=404, ahora=AHORA, version="1.2.3"):
    return fc.publicar(logs, version, SITIO, jira, ahora=ahora, anonimo=lambda _: codigo, log=lambda _: None)


def test_ficha_con_cobertura_y_denominadores(tmp_path):
    escribir(tmp_path)
    ficha = fc.construir(tmp_path, "1.2.3", *fc.ventana(AHORA))
    assert (ficha["desde"], ficha["hasta"]) == ("2027-01-02T06:00Z", "2027-01-02T12:00Z")
    assert ficha["ventana_s"] == 21600
    assert ficha["observados_s"] + ficha["desconocidos_s"] == 21600
    assert (ficha["ocupada_s"], ficha["bloqueada_s"], ficha["ocio_evitable_s"]) == (600, 300, 0)
    assert (ficha["evaluaciones"], ficha["evaluaciones_con_fallo_preflight"]) == (2, 2)
    assert ficha["trabajos_por_motor"] == {"codex": 1, "claude": "desconocido", "opencode": "desconocido"}
    assert ficha["cierres"]["hecho"] == 1
    assert ficha["recuperaciones"] == ficha["intervenciones"] == "desconocido"


def test_falta_de_datos_es_desconocido_y_sin_eventos_no_hay_canario(tmp_path):
    jira = Jira()
    assert publicar(tmp_path, jira) == "sin_eventos"
    escribir(tmp_path)
    assert publicar(tmp_path, jira, version="") == "sin_eventos"
    assert jira.llamadas == []
    registro = tc.Registro(tmp_path, "2.0.0", utc=lambda: T0 + dt.timedelta(hours=1), mono=lambda: 0.0)
    registro.emitir("inicio")
    ficha = fc.construir(tmp_path, "2.0.0", *fc.ventana(AHORA))
    assert ficha["ocio_evitable_s"] == ficha["trabajos_iniciados"] == "desconocido"
    assert set(ficha["trabajos_por_motor"].values()) == {"desconocido"}
    assert ficha["eventos_otras_versiones"] > 0


def test_una_vez_por_ventana_tambien_tras_reinicio(tmp_path):
    escribir(tmp_path)
    jira = Jira()
    assert publicar(tmp_path, jira) == "publicada"
    assert publicar(tmp_path, jira) == "repetida"  # el estado está en disco
    assert len(jira.comentarios) == 1
    s = T0 + dt.timedelta(hours=7)
    tc.Registro(tmp_path, "1.2.3", utc=lambda: s, mono=lambda: 0.0).emitir("inicio")
    assert publicar(tmp_path, jira, ahora=AHORA + dt.timedelta(hours=6)) == "publicada"
    assert len(jira.comentarios) == 2


def test_fallo_de_jira_no_reintenta_ni_da_exito(tmp_path):
    escribir(tmp_path)
    jira = Jira(fallo=True)
    assert publicar(tmp_path, jira) == "fallida"
    assert publicar(tmp_path, jira) == "repetida"
    assert len(jira.comentarios) == 1
    assert json.loads((tmp_path / "capacidad" / fc.ESTADO).read_text())["estado"] == "fallida"


@pytest.mark.parametrize("codigo", [200, 500, 302])
def test_destino_no_verificado_se_queda_en_local(tmp_path, codigo):
    escribir(tmp_path)
    jira = Jira()
    assert publicar(tmp_path, jira, codigo=codigo) == "local"
    assert jira.comentarios == []
    assert (tmp_path / "capacidad" / fc.ULTIMA).exists()


def test_interruptor_y_sitio_ajeno(tmp_path):
    assert not fc.destino_privado("http://ejemplo.atlassian.net", Jira(), lambda _: 404)
    assert not fc.destino_privado("https://evil.example.com", Jira(), lambda _: 404)
    escribir(tmp_path)
    (tmp_path / "capacidad" / fc.INTERRUPTOR).touch()
    jira = Jira()
    assert publicar(tmp_path, jira) == "local"
    assert jira.llamadas == []


def test_estado_ilegible_no_publica(tmp_path):
    escribir(tmp_path)
    (tmp_path / "capacidad" / fc.ESTADO).write_text("{roto")
    jira = Jira()
    assert publicar(tmp_path, jira) == "error"
    assert jira.llamadas == []


@pytest.mark.parametrize("cambio", [
    {"ruta": "ruta-sintetica"}, {"version": "1.2 token=abc"}, {"version_medida": "/tmp"}, {"recuperaciones": "ARQ-1 prompt"},
    {"desde": "ayer"}, {"cierres": {"usuario@example.com": 1}}, {"eventos": True},
    {"trabajos_por_motor": {"codex": "secreto", "claude": 0, "opencode": 0}},
])
def test_campos_o_valores_adicionales_se_deniegan(tmp_path, cambio):
    escribir(tmp_path)
    ficha = fc.construir(tmp_path, "1.2.3", *fc.ventana(AHORA))
    with pytest.raises(ValueError):
        fc.texto({**ficha, **cambio})


def test_lineas_con_texto_libre_no_llegan_al_comentario(tmp_path):
    escribir(tmp_path)
    with (tmp_path / "capacidad" / "2027-01-02.jsonl").open("a") as f:
        f.write(json.dumps({"v": 1, "tipo": "fin", "prompt": f"SECRETO {tmp_path / 'fixture'}"}) + "\n")
    jira = Jira()
    assert publicar(tmp_path, jira) == "publicada"
    cuerpo = json.dumps(jira.comentarios)
    assert "SECRETO" not in cuerpo and "/Users" not in cuerpo and str(tmp_path) not in cuerpo
    assert "lineas_descartadas: 1" in cuerpo


def test_en_seco_no_escribe_y_el_coste_es_bajo(tmp_path, capsys):
    escribir(tmp_path)
    antes = sorted(p.name for p in (tmp_path / "capacidad").iterdir())
    assert fc.main(["--logs", str(tmp_path)]) == 0
    inicio = time.monotonic()
    fc.construir(tmp_path, "1.2.3", *fc.ventana(AHORA))
    assert time.monotonic() - inicio < 1
    assert sorted(p.name for p in (tmp_path / "capacidad").iterdir()) == antes


def test_muestra_real_del_mac(tmp_path):
    """58 líneas del registro del 02-01-2027 (solo enumeraciones, relojes e id aleatorios)."""
    (tmp_path / "capacidad").mkdir()
    muestra = Path(__file__).parent / "datos" / "capacidad-arq439.jsonl"
    (tmp_path / "capacidad" / "2027-01-02.jsonl").write_bytes(muestra.read_bytes())
    ventana = fc.ventana(dt.datetime(2027, 1, 2, 18, 1, tzinfo=dt.timezone.utc))
    ficha = fc.construir(tmp_path, "1.233.1", *ventana)  # actualizado después de la ventana
    assert (ficha["version"], ficha["version_medida"]) == ("1.233.1", "1.232.0")
    assert ficha["lineas_descartadas"] == 0
    assert ficha["eventos"] == 5 and ficha["eventos_otras_versiones"] > 0
    assert 0 < ficha["observados_s"] < ficha["ventana_s"]
    assert "version_medida: 1.232.0" in fc.texto(ficha)


def test_el_despachador_publica_sin_token_previo(monkeypatch, tmp_path):
    """Una pasada en pausa no ha cargado el token: se carga solo al ir a hablar con Jira."""
    escribir(tmp_path)
    jira, cargas = Jira(), []
    real = fc.publicar
    monkeypatch.setattr(despachador.ficha_canario, "publicar",
                        lambda *a, **k: real(*a, ahora=AHORA, anonimo=lambda _: 404, **k))
    monkeypatch.setattr(despachador, "LOGS", tmp_path)
    monkeypatch.setattr(despachador, "JIRA", SITIO)
    monkeypatch.setattr(despachador, "api", jira)
    monkeypatch.setattr(despachador, "cargar_token", lambda: cargas.append(1))
    monkeypatch.setattr(despachador, "version_runtime", lambda: "1.2.3")
    monkeypatch.setattr(despachador, "PROYECTOS", {"BOLO": object()})
    despachador.publicar_ficha_canario()
    assert jira.llamadas == [] and cargas == []
    monkeypatch.setattr(despachador, "PROYECTOS", {"ARQ": object()})
    despachador.publicar_ficha_canario()
    assert len(jira.comentarios) == 1 and cargas
