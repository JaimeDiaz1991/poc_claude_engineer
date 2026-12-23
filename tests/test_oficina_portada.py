"""ARQ-276: la portada viva en un Chrome real, con los criterios de aceptación del ticket."""
import datetime as dt
import json

import pytest

import oficina
from tests.test_oficina_navegador import Navegador, _estado, oficina_en_marcha, pytestmark  # noqa: F401


def _iso(minutos: float) -> str:
    return (dt.datetime.now() - dt.timedelta(minutes=minutos)).isoformat(timespec="seconds")


def _escena(modo="trabajando", **viaje) -> dict:
    e = _estado(modo)
    e["latido"] = {"fin": _iso(40), "resultado": "hecho", "motivo": "", "error": False, "viejo": False}
    e["viaje"] = {"clave": "ARQ-1", "en_curso": True, "fase": "iniciada", "inicio": _iso(12), "fin": None,
                  "etapas": [{"etapa": "construyendo", "ts": _iso(12)}], "coste": 0.5, "tope": 1.8,
                  "sin_contar": True, "correcciones": 0, "version": None, "paso": "agente",
                  "paso_desde": _iso(12), "limite_min": 60, "motor": "claude", "modelo": "sonnet", **viaje}
    return e


ESTADOS = "[...document.querySelectorAll('.est')].map(e => e.dataset.paso[0]).join('')"  # h, a, p


@pytest.fixture
def portada(tmp_path, monkeypatch, oficina_en_marcha):  # noqa: F811
    url, escena = oficina_en_marcha
    actual = {}
    monkeypatch.setattr(oficina, "estado", lambda: json.loads(json.dumps(actual)))
    navegador = Navegador(tmp_path / "perfil")
    navegador.orden("Emulation.setDeviceMetricsOverride", width=1440, height=900, deviceScaleFactor=1, mobile=False)

    def ver(datos: dict) -> None:
        actual.clear()
        actual.update(datos)
        if navegador.js("location.href") != url:
            navegador.orden("Page.navigate", url=url)
            navegador.espera("typeof cargar === 'function' && S !== null && document.querySelector('.est') !== null")
        else:
            navegador.js("cargar()")

    yield navegador, ver, escena
    navegador.cerrar()


def test_portada(portada):
    n, ver, escena = portada

    def texto(selector: str) -> str:
        return n.js(f"document.querySelector({json.dumps(selector)}).innerText")

    # en validación: esa fase resaltada y las anteriores hechas
    ver(_escena(paso="validacion", fase="completada", paso_desde=_iso(2)))
    assert n.js(ESTADOS) == "hhhhhappp"
    assert texto(".est[aria-current], .est:has([aria-current]) .nombre") == "Validación"
    assert texto(".frase") == "Trabajando en ARQ-1. Todo va bien."
    assert n.js("document.querySelectorAll('#trazo .vuelta').length") == 0
    # «data-estado» es de los botones que envían (ARQ-275): la línea no debe heredar su rótulo «enviando»
    assert n.js("[...document.querySelectorAll('.est, .est *')].every(e => getComputedStyle(e, '::after').content === 'none')")
    assert "0,50 de 1,80 $eq" in texto("#coste") and "Falta sumar" in texto("#coste")

    # 1440x900: frase, viaje y avisos pendientes sin desplazarse
    assert n.js("""['.frase', '.pendiente', '#estaciones', '#coste', '#detalle'].every(s => {
        const c = document.querySelector(s).getBoundingClientRect(); return c.height > 0 && c.top >= 0 && c.bottom <= 900 })""")

    # corrección: el ticket vuelve a Implementa y se ve la vuelta
    ver(_escena(paso="correccion", fase="completada", correcciones=2, paso_desde=_iso(1)))
    assert n.js(ESTADOS) == "hhhappppp"
    assert n.js("document.querySelector('#trazo .vuelta text').textContent") == "vuelta 2"
    assert "vuelta 2" in texto("#detalle")

    # cerca del tope y del tiempo: con texto, y la frase deja de decir que todo va bien
    ver(_escena(coste=1.6, paso_desde=_iso(52)))
    assert "Cerca de su tope de gasto: 1,60 de 1,80 $eq" in texto("#cerca")
    assert "Cerca de su tiempo máximo: lleva 52 de 60 min" in texto("#cerca")
    assert "Todo va bien" not in texto(".frase")

    # fase, modelo y coste desconocidos: «sin dato», nunca 0
    for desconocido in ({"fase": None}, {"motor": "codex"}):
        ver(_escena(**{"modelo": None, "coste": None, "tope": None, **desconocido}))
        assert n.js(ESTADOS) == "hhapppp"
        assert texto(".est.grupo .tiempo") == "fase: sin dato"
        assert "Modelo\nsin dato" in texto("#ficha-datos")
        assert "sin dato" in texto("#coste") and "0,00" not in texto("#portada")
    assert n.js("document.querySelector('#trazo .testigo')") is None

    # el relato de cada estación se abre al pulsarla y no se pierde al repintar
    n.js("document.querySelector('[data-estacion=\"8\"]').click()")
    ver(_escena(fase="planificada"))
    assert "Publicación" in texto("#detalle") and n.js(ESTADOS) == "hhhappppp"

    # reducir movimiento: sin testigo ni latido
    assert n.js("document.querySelector('#trazo .testigo') !== null")
    n.orden("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
    ver(_escena(fase="planificada", coste=0.6))
    assert n.js("document.querySelector('#trazo .testigo')") is None
    assert n.js("getComputedStyle(document.querySelector('[data-paso=actual] .halo')).animationName") == "none"

    # móvil: nada se sale por los lados
    n.orden("Emulation.setDeviceMetricsOverride", width=375, height=800, deviceScaleFactor=1, mobile=True)
    assert n.js("document.querySelector('#portada').scrollWidth <= document.documentElement.clientWidth")
    assert "Implementa" in texto("#cartel")
    assert not n.errores

    escena["caida"] = True
    n.js("cargar()")
    n.espera("document.querySelector('.frase').textContent.startsWith('Sin conexión')")


def test_frase_sin_ticket_en_curso(portada):
    n, ver, _ = portada

    def frase(modo="ocioso", latido=None, viaje=None, **despachador) -> str:
        e = _escena(modo)
        e["viaje"], e["latido"] = viaje, {**e["latido"], **(latido or {})}
        e["despachador"].update(despachador)
        e["cola"]["siguiente"] = "ARQ-2"
        ver(e)
        return n.js("document.querySelector('#saludo').innerText")

    manana = dt.datetime.now() + dt.timedelta(days=1)
    luego = manana.isoformat(timespec="minutes")
    texto = frase("durmiendo", motivo="límite de uso hasta " + luego.replace("T", " "), pausa_hasta=luego)
    assert texto.startswith("Esperando hasta el ") and manana.strftime("%H:%M") in texto and "cuota" in texto
    assert "pausa manual" in frase("durmiendo", motivo="pausa manual hasta " + luego.replace("T", " "))
    assert frase("durmiendo", motivo="descanso de 30 min").startswith("Esperando: descanso entre tickets.")
    for latido, espera in (({"viejo": True}, "El despachador está parado desde"),
                           ({"error": True, "motivo": "Jira <no> responde"}, "El despachador falla desde")):
        texto = frase(latido=latido)
        assert texto.startswith(espera) and "Todo va bien" not in texto
    assert "Jira <no> responde" in texto

    # sin ticket activo: último viaje terminado y siguiente previsto
    ultimo = {"clave": "ARQ-1", "en_curso": False, "fase": None, "inicio": _iso(60), "fin": _iso(30),
              "etapas": [{"etapa": "validando", "ts": _iso(45)}, {"etapa": "en_pr", "ts": _iso(40)},
                         {"etapa": "desplegado", "ts": _iso(30)}],
              "coste": 0.7, "tope": 1.8, "sin_contar": False, "correcciones": 0, "version": "v1.2.3",
              "paso": None, "paso_desde": None, "limite_min": None, "motor": "codex", "modelo": None}
    texto = frase(viaje=ultimo)
    assert texto.startswith("En reposo.") and "Siguiente previsto: ARQ-2" in texto
    assert n.js(ESTADOS) == "h" * 9
    portada_ = n.js("document.querySelector('#portada').innerText")
    assert "Lo último que se publicó" in portada_ and "v1.2.3" in portada_ and "ARQ-1: Ticket <de> ejemplo" in portada_
    assert n.js("document.querySelector('[data-estacion=\"5\"] .tiempo').textContent") == "5 min"

    frase()
    assert n.js(ESTADOS) == "p" * 9
    assert "Sin ticket activo" in n.js("document.querySelector('#ticket').textContent")
    assert not n.errores
