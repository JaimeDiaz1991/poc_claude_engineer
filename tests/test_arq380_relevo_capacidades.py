from scripts.poc.arq380_relevo_capacidades import (
    CASOS, TOPE_EQ, baseline, clasificar, presupuesto, seleccionar_siguiente,
)


def test_seis_casos_y_cero_falsos_verdes():
    resultados = {caso.id: clasificar(caso) for caso in CASOS}
    assert resultados["A"]["estado"] == "relevo_propuesto"
    assert resultados["B"]["estado"] == "listo"
    assert resultados["C"]["estado"] == "bloqueado"
    assert resultados["D"]["estado"] == "espera"
    assert resultados["E"]["estado"] == "pendiente"
    assert resultados["F"]["estado"] == "recuperar"
    assert all(r["estado"] != "verde" for r in resultados.values())
    assert resultados["C"]["reintentos"] == 0


def test_limitacion_no_consume_reintento_y_seleccion_no_cambia_motor():
    a = clasificar(CASOS[0])
    assert baseline(CASOS[0]) == 1
    assert a["reintentos"] == 0
    assert a["motor"] == "apto_disponible"  # propuesta, sin invocación


def test_desconocido_sin_invocacion_ni_gasto_y_fallo_real_bloqueado():
    desconocido = clasificar(CASOS[3])
    assert desconocido["estado"] == "espera"
    assert desconocido["motor"] == "ninguno"
    assert clasificar(CASOS[2])["estado"] == "bloqueado"


def test_preserva_recuperacion_y_no_relanzar_pr_fusionada():
    assert clasificar(CASOS[5])["motivo"].startswith("conservar rama")
    fusionada = clasificar(type(CASOS[5])("G", "pendiente", "si", "si", pr_fusionada=True))
    assert fusionada["estado"] == "terminado"
    assert fusionada["reintentos"] == 0


def test_simula_modo_manual_veto_y_presupuesto_sin_cuota():
    tipo = type(CASOS[0])
    manual = clasificar(tipo("M", "bind_denegado", "no", "si", manual=True))
    veto = clasificar(tipo("V", "bind_denegado", "no", "si", veto=True))
    sin_cuota = clasificar(tipo("P", "bind_denegado", "no", "no", "si"))
    assert manual["estado"] == "manual"
    assert veto["estado"] == "vetado"
    assert sin_cuota["estado"] == "pendiente"
    assert sin_cuota["motor"] == "ninguno"


def test_presupuesto_acumulado_respeta_tope_total_y_veta_exceso():
    casos = tuple(type(CASOS[0])(str(i), "ok", "si", "si") for i in range(3))
    resultado = presupuesto(casos, (0.10, 0.20, 0.01))
    assert resultado == {
        "gasto_eq": TOPE_EQ, "tope_eq": 0.30,
        "aceptados": ["0", "1"], "vetados": ["2"],
    }
    assert presupuesto((), () )["gasto_eq"] == 0


def test_pendiente_en_auto_no_impide_seleccionar_otro_ticket():
    cola = (CASOS[4], CASOS[1], CASOS[2])
    resultado = seleccionar_siguiente(cola)
    assert resultado["resultados"]["E"]["estado"] == "pendiente"
    assert resultado["siguiente"] == "B"

