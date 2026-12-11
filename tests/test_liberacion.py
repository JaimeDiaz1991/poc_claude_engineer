"""ARQ-137: hasta cuándo espera el despachador cuando no cabe un ticket."""
import datetime as dt

import despachador as d

AHORA = dt.datetime(2026, 12, 11, 16, 30)
TALLA = d.Talla("M", 3, 1.0, 2.0, "")


def reg(hora, coste, dia=11):
    return {"inicio": dt.datetime(2026, 12, dia, *hora).isoformat(), "coste": coste, "talla": "S", "clave": f"X-{hora}"}


def pres(**kw):
    base = dict(dia=100.0, ventana_5h=4.0, semana=100.0, reinicio=(0, 0), descanso=0)  # semana desde el lunes
    base.update(kw)
    return d.Presupuesto(**base)


def test_ventana_movil_se_libera_cuando_sale_el_gasto_mas_antiguo():
    # 3.5 gastados en la ventana; con 1.0 de coste medio hay que bajar a 3.0: basta con que salga el de 12:00
    registros = [reg((12, 0), 1.0), reg((14, 0), 2.5)]
    assert d.cuando_cabe(TALLA, registros, AHORA, pres()) == dt.datetime(2026, 12, 11, 17, 0)


def test_ventana_movil_puede_necesitar_que_salgan_varios():
    registros = [reg((12, 0), 0.5), reg((13, 0), 0.5), reg((14, 0), 2.5)]  # 3.5 + 1.0 > 4.0: exceso 0.5
    assert d.cuando_cabe(TALLA, registros, AHORA, pres()) == dt.datetime(2026, 12, 11, 17, 0)
    registros = [reg((12, 0), 0.2), reg((13, 0), 0.5), reg((14, 0), 2.8)]  # exceso 0.5: hacen falta los dos primeros
    assert d.cuando_cabe(TALLA, registros, AHORA, pres()) == dt.datetime(2026, 12, 11, 18, 0)


def test_bloque_real_se_libera_en_su_reinicio():
    registros = [reg((14, 30), 3.8)]
    p = pres(inicio_5h=dt.datetime(2026, 12, 11, 14, 0))
    assert d.cuando_cabe(TALLA, registros, AHORA, p) == dt.datetime(2026, 12, 11, 19, 0)


def test_dia_y_semana_se_liberan_en_su_reinicio():
    registros = [reg((9, 0), 5.5)]
    assert d.cuando_cabe(TALLA, registros, AHORA, pres(dia=6.0)) == dt.datetime(2026, 12, 12, 0, 0)
    registros = [reg((16, 10), 34.5)]  # tras el reinicio semanal de las 16:00
    assert d.cuando_cabe(TALLA, registros, AHORA, pres(semana=35.0, ventana_5h=None, reinicio=(4, 16))) == dt.datetime(2026, 12, 18, 16, 0)


def test_se_espera_al_ultimo_de_los_limites_superados():
    registros = [reg((9, 0), 5.5), reg((15, 0), 3.5)]  # día (6.0) y ventana de 5 h (4.0) superados
    p = pres(dia=6.0)
    assert d.cuando_cabe(TALLA, registros, AHORA, p) == dt.datetime(2026, 12, 12, 0, 0)  # lo último: medianoche


def test_descanso_entre_tickets():
    registros = [reg((16, 20), 0.1)]
    assert d.cuando_cabe(TALLA, registros, AHORA, pres(descanso=1200)) == dt.datetime(2026, 12, 11, 16, 40)


def test_sin_espera_o_sin_solucion_devuelve_none():
    assert d.cuando_cabe(TALLA, [reg((15, 0), 0.5)], AHORA, pres()) is None            # cabe
    assert d.cuando_cabe(TALLA, [], AHORA, pres(ventana_5h=0.5)) is None                # nunca cabría


def test_cabe_anade_la_hora_al_motivo_y_texto_momento():
    registros = [reg((12, 0), 1.0), reg((14, 0), 2.5)]
    ok, motivo = d.cabe(TALLA, registros, AHORA, pres())
    assert not ok and motivo.startswith("presupuesto de ventana de 5 h (3.50 + ") and motivo.endswith("; se libera a las 17:00")
    assert d.texto_momento(dt.datetime(2026, 12, 12, 0, 0), AHORA) == "mañana a las 00:00"
    assert d.texto_momento(dt.datetime(2026, 12, 18, 16, 0), AHORA) == "el 18/12 a las 16:00"
