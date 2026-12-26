from types import SimpleNamespace

import auditor

TALLAS = [SimpleNamespace(nombre=n, coste_medio=c) for n, c in (("XS", 0.25), ("S", 0.55), ("M", 0.90))]


def registro(*usd, previsto=0.25, estado="ok"):
    presupuesto = {"talla": "XS", "previsto_usd": previsto, "tope_usd": 1.0} if previsto else None
    return {"presupuesto": presupuesto,
            "ejecuciones": {f"log{i}": {"usd": u, "tokens": None, "estado": estado} for i, u in enumerate(usd)}}


def test_sin_desviacion():
    texto = auditor.informe(registro(0.30), TALLAS, ["log0"])
    assert "Previsto: 0.25" in texto and "Real: 0.30" in texto and "sin desviación" in texto


def test_desviacion_con_propuesta():
    texto = auditor.informe(registro(0.95), TALLAS)
    assert "al alza" in texto and "Propuesta: talla M" in texto


def test_desviacion_a_la_baja():
    texto = auditor.informe(registro(0.20, previsto=0.90), TALLAS)
    assert "a la baja" in texto and "Propuesta" not in texto  # XS es la propia talla del registro


def test_reintentos_no_atribuyen_a_la_talla():
    texto = auditor.informe(registro(0.5, 0.6), TALLAS)
    assert "1.10 $eq en 2 ejecuciones" in texto and "no basta" in texto and "Propuesta:" not in texto


def test_diferencia_en_eur():
    reg = registro(0.4, 0.8, previsto=1.0)
    reg["presupuesto"].update(previsto_eur=1.0, factores={"pro_eur_mes": 52 / 12, "iva": 0.0,
                                                          "capacidad_semanal": 1.0})
    texto = auditor.informe(reg, TALLAS)
    assert "Previsto: 1.00 EUR" in texto and "Real: 1.20 EUR" in texto and "Diferencia: +0.20 EUR" in texto


def test_datos_incompletos():
    for reg, esperadas in ((registro(0.9, previsto=None), []), (registro(0.9, None), []),
                           (registro(0.9), ["otro"]), (registro(), [])):
        texto = auditor.informe(reg, TALLAS, esperadas)
        assert "no concluyente" in texto and "desviación relevante" not in texto


def test_publica_con_doble_de_jira_y_no_lanza():
    comentarios, avisos = [], []
    api = lambda metodo, ruta: {"value": registro(0.30)}
    auditor.auditar("ARQ-1", api, tallas=TALLAS, comentar=lambda k, t: comentarios.append((k, t)))
    assert comentarios[0][0] == "ARQ-1" and "0.30" in comentarios[0][1]

    def rota(metodo, ruta):
        raise OSError("sin red")

    auditor.auditar("ARQ-1", rota, tallas=TALLAS, comentar=comentarios.append, log=avisos.append)
    assert len(comentarios) == 1 and avisos
