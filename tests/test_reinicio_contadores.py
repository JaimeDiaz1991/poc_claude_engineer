"""ARQ-143: reinicio semanal de todos los contadores, «Reiniciar hoy» e «Ignorar tope diario»."""
import datetime as dt

import despachador as d

AHORA = dt.datetime(2026, 12, 11, 17, 0)   # viernes, una hora después del reinicio semanal de las 16:00
TALLA = d.Talla("M", 3, 1.0, 2.0, "")


def reg(hora, coste):
    return {"inicio": dt.datetime(2026, 12, 11, *hora).isoformat(), "coste": coste, "talla": "S", "clave": f"X-{hora}"}


def pres(**kw):
    base = dict(dia=6.0, ventana_5h=4.0, semana=35.0, reinicio=(4, 16), descanso=0)
    base.update(kw)
    return d.Presupuesto(**base)


def test_el_reinicio_semanal_reinicia_hoy_y_semana_pero_no_el_bloque_de_5_h_de_claude():
    registros = [reg((9, 0), 3.0), reg((14, 50), 0.5), reg((16, 30), 0.4)]   # los dos primeros, antes del reinicio
    p = pres(inicio_5h=dt.datetime(2026, 12, 11, 14, 0))                     # bloque real de Claude: 14:00-19:00
    linea = d.estado_presupuesto(registros, AHORA, p)
    assert "hoy 0.40/6.00" in linea and "semana 0.40/35.00" in linea
    assert "5 h 0.90/4.00" in linea                                          # 14:50 y 16:30 siguen en la sesión real
    ok, _ = d.cabe(TALLA, registros, AHORA, pres())
    assert ok                                                                # hoy ya no arrastra el gasto de antes


def test_sin_reinicio_semanal_reciente_hoy_cuenta_desde_medianoche():
    ahora = dt.datetime(2026, 12, 9, 12, 0)   # miércoles: el reinicio fue el viernes anterior
    registros = [{"inicio": "2026-12-09T08:00:00", "coste": 3.0, "talla": "S", "clave": "A"}]
    assert "hoy 3.00/6.00" in d.estado_presupuesto(registros, ahora, pres())


def test_reiniciar_hoy_cuenta_desde_esa_hora_sin_tocar_semana_ni_5h():
    ahora = dt.datetime(2026, 12, 11, 20, 0)
    registros = [reg((17, 0), 2.0), reg((19, 0), 1.0)]
    p = pres(hoy_desde=dt.datetime(2026, 12, 11, 18, 0))
    linea = d.estado_presupuesto(registros, ahora, p)
    assert "hoy 1.00/6.00" in linea and "5 h 3.00/4.00" in linea and "semana 3.00/35.00" in linea


def test_ignorar_tope_diario_deja_pasar_pero_siguen_ventana_y_semana():
    registros = [reg((16, 10), 7.0)]                       # hoy 7.0 > 6.0 y además 5 h 7.0 > 4.0
    assert d.cabe(TALLA, registros, AHORA, pres())[0] is False
    ok, motivo = d.cabe(TALLA, registros, AHORA, pres(sin_tope_dia=True))
    assert not ok and "ventana de 5 h" in motivo           # el tope diario ya no es el que bloquea
    registros = [reg((16, 10), 5.5)]                       # solo hoy 5.5+1.0 > 6.0, la ventana de 5 h (10 $eq) no
    assert d.cabe(TALLA, registros, AHORA, pres(ventana_5h=10.0))[0] is False
    assert d.cabe(TALLA, registros, AHORA, pres(ventana_5h=10.0, sin_tope_dia=True))[0] is True
    assert d.cuando_cabe(TALLA, registros, AHORA, pres(ventana_5h=10.0, sin_tope_dia=True)) is None


def test_ajustes_manuales_desde_ficheros(tmp_path, monkeypatch):
    p = pres()
    assert d.con_ajustes_manuales(p, AHORA) is p                          # sin ficheros no cambia nada
    monkeypatch.setattr(d, "HOY_DESDE", tmp_path / "hoy-desde")
    monkeypatch.setattr(d, "SIN_TOPE_DIA", tmp_path / "sin-tope")
    (tmp_path / "hoy-desde").write_text("2026-12-11T16:45:00")
    (tmp_path / "sin-tope").touch()
    q = d.con_ajustes_manuales(p, AHORA)
    assert q.hoy_desde == dt.datetime(2026, 12, 11, 16, 45) and q.sin_tope_dia is True
    (tmp_path / "hoy-desde").write_text("2027-01-01T00:00:00")           # del futuro: se ignora
    assert d.con_ajustes_manuales(p, AHORA).hoy_desde is None
    (tmp_path / "hoy-desde").write_text("basura")
    assert d.con_ajustes_manuales(p, AHORA).hoy_desde is None
