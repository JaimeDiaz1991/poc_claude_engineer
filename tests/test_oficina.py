"""Tests de scripts/oficina.py: lectura del log del despachador, próximo ciclo y tickets."""
import datetime as dt
import re
import sys
import threading
from pathlib import Path

from tests import pagina_oficina

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import oficina  # noqa: E402

LOG_DORMIDO = """[2026-12-09 19:34:19] Salto BOLO-139: bloqueado por BOLO-130.
[2026-12-09 19:44:20] Hay 9 tickets, pero espero: presupuesto de día (7.20 + 0.29 > 6.00 $eq).
Traceback (most recent call last):
[2026-12-09 19:44:21] Salto BOLO-140: bloqueado por BOLO-134.
"""


def test_parsear_log_ignora_trazas():
    ev = oficina.parsear_log(LOG_DORMIDO)
    assert len(ev) == 3 and ev[0]["ts"] == dt.datetime(2026, 12, 9, 19, 34, 19)


def test_durmiendo_por_presupuesto_ignora_saltos():
    d = oficina.estado_despachador(oficina.parsear_log(LOG_DORMIDO))
    assert d["modo"] == "durmiendo" and "presupuesto de día" in d["motivo"] and d["pendientes"] == 9


def test_trabajando_hasta_que_hay_hecho():
    base = "[2026-12-09 10:00:00] Lanzando agente [S, tope 2 $eq] en /x/agentes-lab-worktrees/ARQ-7 (log: /l)\n"
    assert oficina.estado_despachador(oficina.parsear_log(base))["ticket"] == "ARQ-7"
    fin = base + "[2026-12-09 10:20:00] HECHO ARQ-7 → v1.2.0 (https://x)\n"
    d = oficina.estado_despachador(oficina.parsear_log(fin))
    assert d["modo"] == "celebrando" and d["ticket"] == "ARQ-7"


def test_ocioso_y_ocupado():
    assert oficina.estado_despachador(oficina.parsear_log("[2026-12-09 10:00:00] No hay tickets pendientes.\n"))["modo"] == "ocioso"
    assert oficina.estado_despachador(oficina.parsear_log("[2026-12-09 10:00:00] Ya hay un despachador trabajando; salgo.\n"))["modo"] == "ocupado"


def test_sin_log_es_desconocido():
    assert oficina.estado_despachador([])["modo"] == "desconocido"


def test_proximo_ciclo_siempre_en_el_futuro():
    ult = dt.datetime(2026, 12, 9, 19, 44, 20)
    assert oficina.proximo_ciclo(ult, dt.datetime(2026, 12, 9, 19, 49, 0)) == dt.datetime(2026, 12, 9, 19, 54, 20)
    # log atrasado (p. ej. Mac dormido): salta al siguiente múltiplo futuro
    assert oficina.proximo_ciclo(ult, dt.datetime(2026, 12, 9, 20, 5, 0)) == dt.datetime(2026, 12, 9, 20, 14, 20)
    assert oficina.proximo_ciclo(None, dt.datetime(2026, 12, 9, 20, 0, 0)) == dt.datetime(2026, 12, 9, 20, 10, 0)


def test_parsear_tickets_estados_etiquetas_y_tope_de_finalizadas():
    def it(k, est, labels=()):
        return {"key": k, "fields": {"summary": "s", "status": {"name": est}, "labels": list(labels)}}
    datos = [it("A-1", "En curso", ["bloqueado", "talla-propuesta-xs"]), it("A-2", "Tareas por hacer")] + \
            [it(f"A-{n}", "Finalizada") for n in range(3, 10)]
    t = oficina.parsear_tickets(datos, max_finalizadas=4)
    assert t[0]["estado"] == "en_curso" and t[0]["bloqueado"] and t[0]["talla"] == "XS"
    assert t[1]["estado"] == "por_hacer" and not t[1]["bloqueado"]
    assert sum(x["estado"] == "hecho" for x in t) == 4


def test_pagina_escapa_todo_dato_externo_antes_de_innerhtml():
    """Resúmenes de Jira y líneas del log son texto no fiable: la página debe escaparlos (XSS)."""
    html = pagina_oficina.html()
    assert "const esc=" in html
    for crudo in ("${t.resumen}", "${t.resumen.slice", "${t.clave}", "${t.talla}", "${e.msg}", "${e.resumen}", "${e.original}", "${x.url}",
                  "${ds.motivo}"):
        assert crudo not in html.replace("${esc(", ""), f"dato sin escapar: {crudo}"
    assert "${esc(t.resumen)}" in html and "${esc(e.original)}" in html and "a=esc(a);b=esc(b)" in html


def test_entorno_jira_sin_security_no_revienta(monkeypatch):
    """Sin `security` (no macOS) ni token, la oficina sigue viva: sin token, pero sin excepción."""
    monkeypatch.delenv("JIRA_API_TOKEN", raising=False)

    def sin_security(*a, **k):
        raise FileNotFoundError("security")
    monkeypatch.setattr(oficina.subprocess, "run", sin_security)
    assert "JIRA_API_TOKEN" not in oficina._entorno_jira()


def _html() -> str:
    return pagina_oficina.html()


def test_pagina_accesible_y_con_tema_declarado():
    """ARQ-87: guías de modern-web-guidance (accesibilidad, tema, movimiento, rendimiento)."""
    h = _html()
    assert '<meta name="color-scheme" content="light dark">' in h and "color-scheme: light dark" in h
    assert "<h1>" in h and "<main>" in h and 'role="status"' in h and 'aria-live="polite"' in h
    assert 'role="timer"' in h and h.count('aria-hidden="true"') >= 4  # SVG decorativos fuera del árbol
    assert 'role="list"' in h and "<li" in h and 'tabindex="0"' in h  # listas y scroll con teclado


def test_animaciones_solo_con_no_preference_de_movimiento():
    """Por defecto estático: toda `animation:` va dentro de @media (prefers-reduced-motion: no-preference)."""
    import re
    h = _html()
    css = h.split("<style>")[1].split("</style>")[0]
    sin_bloques = re.sub(r"@media\(prefers-reduced-motion:no-preference\)\{(?:[^{}]|\{[^{}]*\})*\}", "", css)
    sin_bloques = re.sub(r"@keyframes [a-z]+\{(?:[^{}]|\{[^{}]*\})*\}", "", sin_bloques)
    assert "animation:" not in sin_bloques, "animación fuera del bloque de movimiento permitido"


def test_pagina_no_repinta_ni_consulta_en_segundo_plano():
    h = _html()
    assert "document.hidden" in h and "huella" in h and "visibilitychange" in h


def test_error_de_red_invalida_la_huella_para_repintar_al_volver():
    """Si cae el servidor y vuelve con el mismo estado, el aviso de error no debe quedarse pegado."""
    h = _html()
    assert 'catch(e){huella="";' in h


def test_reinicio_solo_desde_local_con_cabecera_propia():
    ok = oficina.peticion_local_valida
    assert ok("127.0.0.1", "127.0.0.1:8765", "1")
    assert ok("127.0.0.1", "localhost:8765", "1")
    assert not ok("192.168.1.5", "127.0.0.1:8765", "1")  # otra máquina
    assert not ok("127.0.0.1", "evil.example:8765", "1")  # DNS rebinding
    assert not ok("127.0.0.1", "127.0.0.1:8765", "")  # sin cabecera: formulario o web externa


def test_reiniciar_relanza_con_los_mismos_argumentos(monkeypatch):
    llamadas = []
    monkeypatch.setattr(oficina.os, "execv", lambda *a: llamadas.append(a))
    monkeypatch.setattr(oficina.sys, "argv", ["scripts/oficina.py", "--puerto", "9000"])
    oficina.reiniciar()
    assert llamadas == [(oficina.sys.executable, [oficina.sys.executable, "scripts/oficina.py", "--puerto", "9000"])]


def test_pagina_tiene_boton_reiniciar_con_confirmacion_y_recarga():
    h = _html()
    assert 'id="reiniciar"' in h and "confirm(" in h and '"X-Oficina":"1"' in h and "location.reload()" in h


# --- ARQ-113: Modo Nitro --------------------------------------------------------------------
import http.client  # noqa: E402
import threading  # noqa: E402
def test_limite_desconocido_exige_ejecucion_real(tmp_path):  # ARQ-158
    import json as j
    f, c = tmp_path / "limite.json", tmp_path / "consumo.jsonl"
    ahora = dt.datetime(2026, 12, 11, 17, 40)
    f.write_text(j.dumps({"tipo": "desconocido", "detectado": "2026-12-11T17:30:00", "reinicio": None,
                          "hasta": "2026-12-12T03:00:00", "ticket": "ARQ-1"}))
    assert oficina.leer_limite(f, ahora, c) is None                       # sin consumo.jsonl
    c.write_text(j.dumps({"inicio": "2026-12-10T08:00:00", "clave": "ARQ-1"}) + "\nbasura\n")
    assert oficina.leer_limite(f, ahora, c) is None                       # ejecución lejana
    c.write_text(j.dumps({"inicio": "2026-12-11T17:20:00", "clave": "ARQ-2"}) + "\n")
    assert oficina.leer_limite(f, ahora, c) is None                       # otro ticket
    c.write_text(j.dumps({"inicio": "2026-12-11T17:20:00", "clave": "ARQ-1"}) + "\n")
    assert oficina.leer_limite(f, ahora, c)["tipo"] == "desconocido"      # respaldado


from http.server import ThreadingHTTPServer  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture
def servidor(tmp_path, monkeypatch):
    monkeypatch.setattr(oficina, "NITRO", tmp_path / "logs" / "nitro")
    monkeypatch.setattr(oficina, "CUOTA", tmp_path / "logs" / "cuota.json")
    monkeypatch.setattr(oficina, "HOY_DESDE", tmp_path / "logs" / "hoy-desde")
    monkeypatch.setattr(oficina, "SIN_TOPE_DIA", tmp_path / "logs" / "sin-tope-diario")
    monkeypatch.setattr(oficina, "LIMITE_USO", tmp_path / "logs" / "limite.json")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), oficina.Manejador)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def _post(puerto, ruta, cuerpo, cabeceras=None):
    c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=5)
    h = {"X-Oficina": "1", "Content-Type": "application/json"} if cabeceras is None else cabeceras
    c.request("POST", ruta, body=cuerpo, headers=h)
    r = c.getresponse()
    return r.status, r.read()


def test_cambiar_nitro_crea_y_borra(tmp_path):
    f = tmp_path / "logs" / "nitro"
    oficina.cambiar_nitro(True, f)
    assert f.exists()
    oficina.cambiar_nitro(False, f)
    assert not f.exists()
    oficina.cambiar_nitro(False, f)  # borrar lo inexistente no falla


def test_post_nitro_activa_y_desactiva(servidor):
    import json as j
    status, cuerpo = _post(servidor, "/nitro", j.dumps({"activo": True}))
    assert status == 200 and j.loads(cuerpo) == {"nitro": True} and oficina.NITRO.exists()
    status, cuerpo = _post(servidor, "/nitro", j.dumps({"activo": False}))
    assert status == 200 and j.loads(cuerpo) == {"nitro": False} and not oficina.NITRO.exists()


def test_post_nitro_sin_cabecera_es_403(servidor):
    assert _post(servidor, "/nitro", '{"activo": true}', {"Content-Type": "application/json"})[0] == 403
    assert not oficina.NITRO.exists()


def test_post_ruta_desconocida_es_404(servidor):
    assert _post(servidor, "/otra", "{}")[0] == 404


@pytest.mark.parametrize("cuerpo", ["{roto", "{}", '{"activo": "si"}', '{"activo": 1}',
                                    '{"activo": "false"}', "", "[true]", "null"])
def test_post_nitro_cuerpo_invalido_es_400(servidor, cuerpo):
    assert _post(servidor, "/nitro", cuerpo)[0] == 400
    assert not oficina.NITRO.exists()


def test_guardar_y_leer_cuota_manual(tmp_path):
    f = tmp_path / "logs" / "cuota.json"
    assert oficina.leer_cuota(f) is None
    ahora = dt.datetime(2026, 12, 11, 15, 0)
    c = oficina.guardar_cuota({"sesion": 1, "semana": 99, "reinicio_semana": " vie 11 dic 16:00 "}, f, ahora)
    assert c["semana"] == 99.0 and c["sesion"] == 1.0 and c["origen"] == "manual"
    assert c["anotado"] == "2026-12-11T15:00:00" and c["reinicio_semana"] == "vie 11 dic 16:00"
    assert oficina.leer_cuota(f) == c


@pytest.mark.parametrize("datos", [{}, [], None, {"semana": 101}, {"semana": -1}, {"semana": "99"},
                                   {"sesion": True}, {"otra": 5}])
def test_guardar_cuota_invalida_lanza_error(tmp_path, datos):
    with pytest.raises(ValueError):
        oficina.guardar_cuota(datos, tmp_path / "cuota.json")
    assert not (tmp_path / "cuota.json").exists()


def test_post_cuota_guarda_y_estado_la_expone(servidor):
    import json as j
    status, cuerpo = _post(servidor, "/cuota", j.dumps({"semana": 99, "sesion": 1}))
    assert status == 200 and j.loads(cuerpo)["semana"] == 99.0
    assert oficina.leer_cuota()["origen"] == "manual"


def test_post_cuota_sin_cabecera_es_403_y_invalida_es_400(servidor):
    assert _post(servidor, "/cuota", '{"semana": 5}', {"Content-Type": "application/json"})[0] == 403
    assert _post(servidor, "/cuota", '{"semana": 500}')[0] == 400
    assert _post(servidor, "/cuota", "{roto")[0] == 400
    assert oficina.leer_cuota() is None


def test_cambiar_hoy_reinicia_e_ignora_tope(tmp_path):
    hoy, sin = tmp_path / "hoy-desde", tmp_path / "sin-tope"
    ahora = dt.datetime.now().replace(microsecond=0)
    r = oficina.cambiar_hoy({"accion": "reiniciar"}, ahora, hoy, sin)
    assert r == {"hoy_desde": ahora.isoformat(), "sin_tope_diario": False} and hoy.exists()
    assert oficina.cambiar_hoy({"ignorar": True}, ahora, hoy, sin)["sin_tope_diario"] is True and sin.exists()
    assert oficina.cambiar_hoy({"ignorar": False}, ahora, hoy, sin)["sin_tope_diario"] is False and not sin.exists()
    hoy.write_text("2020-01-01T00:00:00")                      # un reinicio de otro día no cuenta
    assert oficina.leer_hoy_desde(hoy) == ""


@pytest.mark.parametrize("datos", [{}, [], None, {"accion": "borrar"}, {"ignorar": "si"}, {"ignorar": 1},
                                   {"accion": "reiniciar", "ignorar": True}])
def test_cambiar_hoy_invalido_lanza_error(tmp_path, datos):
    with pytest.raises(ValueError):
        oficina.cambiar_hoy(datos, None, tmp_path / "hoy-desde", tmp_path / "sin-tope")
    assert not (tmp_path / "hoy-desde").exists() and not (tmp_path / "sin-tope").exists()


def test_post_hoy_cabecera_y_cuerpo(servidor):
    import json as j
    assert _post(servidor, "/hoy", '{"accion": "reiniciar"}', {"Content-Type": "application/json"})[0] == 403
    assert _post(servidor, "/hoy", "{roto")[0] == 400
    status, cuerpo = _post(servidor, "/hoy", j.dumps({"accion": "reiniciar"}))
    assert status == 200 and j.loads(cuerpo)["hoy_desde"] and oficina.HOY_DESDE.exists()
    status, cuerpo = _post(servidor, "/hoy", j.dumps({"ignorar": True}))
    assert status == 200 and j.loads(cuerpo)["sin_tope_diario"] is True and oficina.SIN_TOPE_DIA.exists()


def test_leer_limite_activo_pasado_o_invalido(tmp_path):
    import json as j
    f = tmp_path / "limite.json"
    ahora = dt.datetime(2026, 12, 11, 16, 30)
    assert oficina.leer_limite(f, ahora) is None                                   # sin fichero
    f.write_text(j.dumps({"tipo": "5h", "detectado": "2026-12-11T16:20:00", "reinicio": "2026-12-11T19:00:00",
                          "hasta": "2026-12-11T19:05:00"}))
    assert oficina.leer_limite(f, ahora) == {"tipo": "5h", "detectado": "2026-12-11T16:20:00",
                                             "reinicio": "2026-12-11T19:00:00", "origen": "limite"}
    assert oficina.leer_limite(f, dt.datetime(2026, 12, 11, 19, 0)) is None        # ya llegó el reinicio
    f.write_text(j.dumps({"tipo": "semana", "detectado": "x", "reinicio": None, "hasta": "2026-12-18T16:05:00"}))
    assert oficina.leer_limite(f, ahora)["reinicio"] == "2026-12-18T16:05:00"       # sin reinicio exacto: la pausa
    for malo in ('{"tipo": "otra", "hasta": "2026-12-18T16:05:00"}', "[]", "basura", '{"tipo": "5h"}'):
        f.write_text(malo)
        assert oficina.leer_limite(f, ahora) is None


def test_pagina_muestra_limite_alcanzado_en_la_cuota():
    html = pagina_oficina.html()
    assert "S.limite" in html and "alcanzado · se reinicia" in html and "lo detectó el despachador" in html  # ARQ-144


def test_estado_incluye_nitro(tmp_path, monkeypatch):
    monkeypatch.setattr(oficina, "NITRO", tmp_path / "nitro")
    monkeypatch.setattr(oficina, "LOG", tmp_path / "no.log")
    monkeypatch.setattr(oficina, "PAUSA", tmp_path / "no-pausa")
    monkeypatch.setitem(oficina._cache, "t", __import__("time").time())
    assert oficina.estado()["despachador"]["nitro"] is False
    (tmp_path / "nitro").touch()
    estado = oficina.estado()["despachador"]
    assert estado["nitro"] is True and estado["nitro_restante"] is None
    assert "sin caducidad" in _html()


def test_duracion_compartida(tmp_path, monkeypatch):
    import despachador as d
    config = tmp_path / "config.json"
    monkeypatch.setattr(oficina, "CONFIG_DESPACHADOR", config)
    monkeypatch.setattr(d, "RUTA_CONFIG", config)
    f = tmp_path / "nitro"
    oficina.cambiar_nitro(True, f)
    inicio = f.stat().st_mtime
    for valor in ("0", "-1", "true", '"2"'):
        config.write_text('{"nitro_horas": ' + valor + '}')
        with pytest.raises(d.config_despachador.ErrorConfig, match="nitro_horas"):
            d.nitro_restante(f)
    config.write_text('{"nitro_horas": null}')
    assert oficina.nitro_restante(f, inicio + 86400) is d.nitro_restante(f, inicio + 86400) is None
    config.write_text('{"nitro_horas": 0.5}')
    assert oficina.nitro_restante(f, inicio) == d.nitro_restante(f, inicio) == 1800
    assert oficina.nitro_restante(f, inicio + 1800) == 0 and f.exists()
    assert d.nitro_restante(f, inicio + 1800) == 0 and not f.exists()


def test_pagina_tiene_boton_nitro_accesible_con_confirmacion():
    h = _html()
    assert 'id="nitro"' in h and "aria-pressed" in h and '"/nitro"' in h and "confirm(" in h
    assert '"X-Oficina":"1"' in h and "S.despachador.nitro" in h or "ds.nitro" in h


def test_pagina_permite_reiniciar_hoy_e_ignorar_tope_diario():
    html = pagina_oficina.html()
    assert 'id="hoy-reiniciar"' in html and 'id="hoy-ignorar"' in html and '"/hoy"' in html  # ARQ-143
    assert "confirm(" in html and "ds.hoy_desde" in html and "ds.sin_tope_diario" in html
    assert "empiezan de cero hoy y la semana" in html and "bloque real de Claude" in html


def test_pagina_muestra_cuando_se_libera_el_presupuesto():
    html = pagina_oficina.html()
    assert "se libera" in html and "Se libera" in html and "liberacion(ds.motivo)" in html  # ARQ-137


def test_pagina_presupuesto_en_dos_bloques_con_anillos():
    html = pagina_oficina.html()
    assert "Cuota de Claude (/usage)" in html and ">Despachador<" in html  # dos bloques separados
    assert "stroke-dasharray" in html and "Math.min(100" in html           # anillos que nunca pasan del 100 %
    assert "Leído de Claude Code" in html and "desactualizado" in html     # la cuota real lleva origen y fecha
    assert "Anotar lo que ves" not in html and "no publica" not in html    # sin entrada manual ni texto falso
    for veredicto in ("Con margen", "Cerca del ritmo", "Ritmo agotado", "Nitro: sin límite de ritmo"):
        assert veredicto in html
    assert "No es tu cuota de /usage" in html
    assert "Math.round(r)" not in html and "S.cuota" in html               # sin % inventados sobre topes


LOG_NITRO_BLOQUEADO = """[2026-12-11 11:15:25] Hay 2 tickets, pero espero: presupuesto de ventana de 5 h (4.27 + 1.03 > 4.00 $eq).
[2026-12-11 11:16:43] Modo Nitro: ignoro presupuesto
[2026-12-11 11:16:44] Siguiente ticket: BOLO-157 [Tarea, M] x
[2026-12-11 11:16:50] Lanzando agente [M, tope 1.80 $eq] en /x/bolometro-worktrees/BOLO-157 (log: /l)
[2026-12-11 11:16:59] BLOQUEADO BOLO-157: depende de CONV-14
"""


def test_estado_tras_bloqueado_no_arrastra_el_aviso_de_presupuesto_viejo():
    d = oficina.estado_despachador(oficina.parsear_log(LOG_NITRO_BLOQUEADO))
    assert d["modo"] == "bloqueado" and d["ticket"] == "BOLO-157" and "presupuesto" not in d["motivo"]


def test_estado_con_nitro_sin_ticket_no_dice_presupuesto_agotado():
    log = LOG_NITRO_BLOQUEADO.splitlines()[0] + "\n[2026-12-11 11:16:43] Modo Nitro: ignoro presupuesto\n"
    d = oficina.estado_despachador(oficina.parsear_log(log))
    assert d["modo"] == "nitro" and "agotado" not in d["motivo"]


def test_mensaje_presupuesto_solo_dice_pasado_si_el_gasto_supera_el_tope():
    html = pagina_oficina.html()
    assert "g>tope" in html and "no cabe en lo que queda de" in html
    # el motivo de «día» ya no se traduce siempre como «me he pasado»
    assert 'test(m))return["Zzz… me he pasado' not in html


def test_aviso_nitro_visible_con_cuenta_atras():
    """ARQ-116: al activar Nitro se ve «se aplicará en la próxima pasada (mm:ss)»; no solo para lectores."""
    h = _html()
    assert 'id="avisonitro"' in h and 'id="avisonitro" class' not in h
    assert "se aplicará en la próxima pasada (" in h and "oculto(an," in h


def _latido(tmp_path, fin, resultado="hecho", motivo=""):
    import json
    r = tmp_path / "latido.json"
    r.write_text(json.dumps({"fin": fin.isoformat(), "resultado": resultado, "motivo": motivo}))
    return r


def test_latido_viejo_avisa_si_no_hay_agente(tmp_path):
    ahora = dt.datetime(2026, 12, 11, 15, 0)
    r = _latido(tmp_path, ahora - dt.timedelta(minutes=30))
    assert oficina.leer_latido(r, ahora)["viejo"] is True
    assert oficina.leer_latido(r, ahora, trabajando=True)["viejo"] is False
    r = _latido(tmp_path, ahora - dt.timedelta(minutes=5))
    assert oficina.leer_latido(r, ahora)["viejo"] is False


def test_latido_con_error_y_sin_fichero(tmp_path):
    ahora = dt.datetime(2026, 12, 11, 15, 0)
    r = _latido(tmp_path, ahora, "error", "AttributeError: boom")
    l = oficina.leer_latido(r, ahora)
    assert l["error"] is True and "boom" in l["motivo"]
    assert oficina.leer_latido(tmp_path / "no.json", ahora) is None


def test_pagina_pinta_los_avisos_del_latido():
    h = _html()
    assert "Despachador con error desde" in h and "Sin pasadas desde" in h and 'id="avisolatido"' in h


# ---------------------------------------------------------------- ARQ-169
import json as _json  # noqa: E402


def _it(k, est="Tareas por hacer", labels=(), prio="Medium", links=(), comentarios=(), desc="", tipo="Tarea"):
    return {"key": k, "fields": {"summary": "s " + k, "status": {"name": est}, "labels": list(labels),
                                 "issuetype": {"name": tipo},
                                 "priority": {"name": prio}, "issuelinks": list(links), "description": desc,
                                 "comment": {"comments": [{"body": b, "created": c} for b, c in comentarios]}}}


def test_talla_confirmada_propuesta_ambas_y_ninguna():
    t = {x["clave"]: x for x in oficina.parsear_tickets([
        _it("A-1", labels=["talla-s"]), _it("A-2", labels=["talla-propuesta-m"]),
        _it("A-3", labels=["talla-propuesta-m", "talla-l"]), _it("A-4")])}
    assert (t["A-1"]["talla"], t["A-1"]["talla_propuesta"]) == ("S", False)
    assert (t["A-2"]["talla"], t["A-2"]["talla_propuesta"]) == ("M", True)
    assert (t["A-3"]["talla"], t["A-3"]["talla_propuesta"]) == ("L", False)
    assert t["A-4"]["talla"] is None and not t["A-4"]["talla_propuesta"]


def test_motivo_y_antiguedad_del_ultimo_comentario_de_bloqueo():
    t = oficina.parsear_tickets([_it("A-1", labels=["bloqueado"], comentarios=[
        ("⛔ viejo", "2026-12-01T10:00:00.000+0000"),
        ("hola", "2026-12-02T10:00:00.000+0000"),
        ("⚠️ CI falló\nmás detalle", "2026-12-03T10:00:00.000+0000")])])[0]
    assert t["motivo_bloqueo"] == "⚠️ CI falló" and t["bloqueado_desde"].startswith("2026-12-03")


def test_motivo_bloqueo_recortado_y_adf():
    adf = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "⛔ " + "x" * 300}]}]}
    t = oficina.parsear_tickets([_it("A-1", comentarios=[(adf, "2026-12-03T10:00:00.000+0000")])])[0]
    assert len(t["motivo_bloqueo"]) == 160


def test_bloqueantes_de_enlaces_sin_terminar():
    def enl(k, cat):
        return {"type": {"inward": "is blocked by", "outward": "blocks"},
                "inwardIssue": {"key": k, "fields": {"status": {"statusCategory": {"key": cat}}}}}
    t = oficina.parsear_tickets([_it("A-1", links=[enl("A-8", "new"), enl("A-9", "done")], desc="depende de AB-7")])[0]
    assert t["bloqueantes"] == ["A-8"] and t["citadas"] == ["AB-7"]


def test_formato_de_jira_cli_issue_type_e_issue_links():
    """ARQ-223: `jira issue list --raw` usa camelCase y el estado anidado trae solo el nombre."""
    def enl(k, estado):
        return {"type": {"inward": "is blocked by", "outward": "blocks"},
                "inwardIssue": {"key": k, "fields": {"status": {"name": estado}}}}
    it = _it("A-1", labels=["talla-s"])
    f = it["fields"]
    del f["issuetype"], f["issuelinks"]
    f["issueType"] = {"name": "Epic"}
    f["issueLinks"] = [enl("A-8", "Tareas por hacer"), enl("A-9", "Finalizada")]
    t = oficina.parsear_tickets([it])[0]
    assert t["epica"] and t["bloqueantes"] == ["A-8"]


def test_tope_de_finalizadas():
    datos = [_it(f"A-{n}", "Finalizada") for n in range(7)]
    assert len(oficina.parsear_tickets(datos, max_finalizadas=4)) == 4


def test_jira_incompleto_no_equivale_a_cola_vacia(monkeypatch):
    with monkeypatch.context() as jira:
        jira.setattr(oficina, "_entorno_jira", lambda: {})
        jira.setattr(oficina, "_buscar_jira", lambda *a, **kw: (_ for _ in ()).throw(OSError("sin red")))
        jira.setattr(oficina.subprocess, "run", lambda *a, **kw: oficina.subprocess.CompletedProcess([], 1))
        lote = oficina.leer_tickets()
    assert lote.incompleto and not lote
    diagnostico = oficina.motor_cola.contrato_motores.DiagnosticoMotor(True, "")
    monkeypatch.setattr(oficina.motor_cola, "diagnosticar_motor", lambda motor: diagnostico)
    cola = oficina._prevision(lote, dt.datetime.now(), "claude", False, False, set(), lote.incompleto)
    assert "Jira" in cola["motivo"] and cola["siguiente"] is None


def test_leer_tickets_pide_abiertos_por_rest_y_4_hechas_por_cli(monkeypatch):
    """ARQ-269: los abiertos van por la API REST paginada; las 4 finalizadas, por jira-cli."""
    monkeypatch.setattr(oficina, "PROYECTOS", ("ARQ",))
    monkeypatch.setattr(oficina, "_entorno_jira", lambda: {})
    monkeypatch.setattr(oficina, "_buscar_jira",
                        lambda jql, env, limite=0: [_it(f"A-{n}") for n in range(220)])
    llamadas = []

    class R:
        returncode = 0

        def __init__(self, s):
            self.stdout = s

    def run(cmd, **k):
        llamadas.append(cmd)
        assert cmd[cmd.index("-q") + 1] == "statusCategory = Done"
        assert cmd[cmd.index("--paginate") + 1] == "0:4"
        return R(_json.dumps([_it("A-900", "Finalizada")]))
    monkeypatch.setattr(oficina.subprocess, "run", run)
    ts = oficina.leer_tickets()
    assert sum(t["estado"] == "por_hacer" for t in ts) == 220 and sum(t["estado"] == "hecho" for t in ts) == 1
    assert len(llamadas) == 1 and all(c[0] == "jira" for c in llamadas)


def test_buscar_jira_sigue_nextpagetoken_sin_repetir(monkeypatch):
    """ARQ-269: la paginación REST sigue el token hasta isLast y devuelve cada ticket una vez."""
    monkeypatch.setattr(oficina, "PAGINA_JIRA", 2)
    monkeypatch.setattr(oficina.motor_cola, "leer_config_jira", lambda env=None: "server: https://x.test\n")
    monkeypatch.setattr(oficina.motor_cola, "resolver_login", lambda env, texto: "u@x.test")
    paginas = [{"issues": [{"key": "A-1"}, {"key": "A-2"}], "nextPageToken": "t1", "isLast": False},
               {"issues": [{"key": "A-3"}], "isLast": True}]
    cuerpos = []

    class Resp:
        def __init__(self, d):
            self.d = d

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return _json.dumps(self.d).encode()
    monkeypatch.setattr(oficina.urllib.request, "urlopen",
                        lambda req, timeout=0: (cuerpos.append(_json.loads(req.data)), Resp(paginas[len(cuerpos) - 1]))[1])
    datos = oficina._buscar_jira("project = A", {"JIRA_API_TOKEN": "x"})
    assert [d["key"] for d in datos] == ["A-1", "A-2", "A-3"]
    assert cuerpos[1].get("nextPageToken") == "t1" and "nextPageToken" not in cuerpos[0]


def _p(k, labels=(), prio="Medium", **kw):
    return oficina.parsear_tickets([_it(k, labels=labels, prio=prio, **kw)])[0]


def test_motivo_no_elegible_cada_caso():
    todos = oficina.parsear_tickets([_it("AB-8", "En curso"), _it("AB-7", "Finalizada")])
    m = lambda t: oficina.motivo_no_elegible(t, todos + [t])  # noqa: E731
    assert m(_p("A-1", ["bloqueado", "talla-s"])) == "bloqueado"
    assert m(_p("A-1", ["talla-s"], desc="depende de AB-8")) == "depende de AB-8"
    assert m(_p("A-1", ["talla-s"], desc="depende de AB-7")) == ""
    assert m(_p("A-1", ["talla-xl"])) == "XL por partir"
    assert m(_p("A-1", ["talla-propuesta-s"])) == "propuesta S?, sin confirmar"
    assert m(_p("A-1")) == "sin talla"
    assert m(_p("A-1", ["talla-m"])) == ""
    assert m(_p("A-1", ["manual", "talla-s"])) == "manual: lo hace una persona"  # ARQ-223
    assert m(_p("A-1", ["aplazado", "talla-s"])) == "aplazado"
    assert m(_p("A-1", ["motor-opencode", "talla-m"])) == ""  # El JQL real no excluye esta etiqueta


def test_cola_despachador_orden_por_prioridad_y_siguiente():
    ts = oficina.parsear_tickets([
        _it("A-1", labels=["talla-s"], prio="Low"), _it("A-2", labels=["bloqueado"]),
        _it("A-3", labels=["talla-s"], prio="High"), _it("A-4"), _it("A-5", "En curso")])
    c = oficina.cola_despachador(ts)
    assert c["siguiente"] == "A-3"
    assert {"clave": "A-2", "motivo": "bloqueado"} in c["esperando"]
    assert {"clave": "A-4", "motivo": "sin talla"} in c["esperando"]
    assert all(e["clave"] != "A-5" for e in c["esperando"])


def test_atencion_agrupa_bloqueados_tallas_y_xl():
    ts = oficina.parsear_tickets([
        _it("A-1", labels=["bloqueado"], comentarios=[("⛔ roto", "2026-12-03T10:00:00.000+0000")]),
        _it("A-2", labels=["talla-propuesta-s"]), _it("A-3", labels=["talla-xl"]), _it("A-4", labels=["talla-s"])])
    a = oficina.atencion(ts)
    assert [x["clave"] for x in a["bloqueados"]] == ["A-1"] and a["bloqueados"][0]["motivo"] == "⛔ roto"
    assert a["tallas"] == [{"clave": "A-2", "talla": "S", "resumen": "s A-2"}]
    assert [x["clave"] for x in a["xl"]] == ["A-3"] and a["total"] == 3


def test_atencion_cuenta_cada_ticket_una_vez():
    """ARQ-282: un ticket bloqueado y XL sale en sus dos grupos, pero suma un solo aviso."""
    ts = oficina.parsear_tickets([
        _it("A-1", labels=["bloqueado", "talla-xl"], comentarios=[("⛔ roto", "2026-12-03T10:00:00.000+0000")])])
    a = oficina.atencion(ts)
    assert len(a["bloqueados"]) == 1 and len(a["xl"]) == 1 and a["total"] == 1
    # La lista «en espera» queda vacía en la página: el motivo no puede decir que están todos ahí.
    assert oficina.cola_despachador(ts)["motivo"] == "Ningún ticket se puede coger ahora"


def test_en_espera_no_repite_lo_que_ya_sale_en_atencion():
    """ARQ-282: el contador usa la cola sin los tickets de Atención (la vista de cola, ARQ-374, los lista todos)."""
    h = pagina_oficina.html()
    assert "enEspera=c.esperando.filter(x=>!enAtencion.has(x.clave))" in h
    assert "${enEspera.length} en espera" in h


def test_atencion_y_cola_ignoran_epicas_y_xl_divididas():
    """ARQ-223: el despachador nunca coge épicas (ARQ-174); una XL con «dividido» ya está partida."""
    ts = oficina.parsear_tickets([
        _it("A-1", labels=["talla-xl", "bloqueado"], tipo="Epic"), _it("A-2", labels=["talla-s"], tipo="Epic"),
        _it("A-3", labels=["talla-xl", "dividido"]), _it("A-4", labels=["talla-xl"])])
    a = oficina.atencion(ts)
    assert a["bloqueados"] == [] and [x["clave"] for x in a["xl"]] == ["A-4"] and a["total"] == 1
    c = oficina.cola_despachador(ts)
    assert {e["clave"] for e in c["esperando"]} == {"A-3", "A-4"} and c["siguiente"] is None
    assert {"clave": "A-3", "motivo": "XL ya dividida"} in c["esperando"]


def test_manual_y_aplazado_no_son_avisos_pero_se_listan_en_espera():
    """ARQ-223: no piden nada ahora; la oficina los lista aparte sin sumarlos al total."""
    ts = oficina.parsear_tickets([_it("A-1", labels=["manual", "talla-s"]), _it("A-2", labels=["aplazado", "talla-l"]),
                                  _it("A-3", labels=["manual", "bloqueado"])])
    a = oficina.atencion(ts)
    assert a["total"] == 0 and a["bloqueados"] == []
    assert [x["clave"] for x in a["en_espera"]] == ["A-1", "A-2", "A-3"]


def test_leer_consumo_devuelve_primera_linea_y_freno(monkeypatch):
    class R:
        returncode = 0
        stdout = "hoy 1.00/6.00 | 5 h 2.00/4.00\nOtra\nFreno actual: 5 h en $eq (4,50/4,00)\n"
    monkeypatch.setattr(oficina.subprocess, "run", lambda *a, **k: R())
    assert oficina.leer_consumo() == ("hoy 1.00/6.00 | 5 h 2.00/4.00", "Freno actual: 5 h en $eq (4,50/4,00)")


def test_leer_consumo_conserva_aviso_de_tope_no_aplicado_a_opencode(monkeypatch):
    class R:
        returncode = 0
        stdout = ("hoy 1.00/6.00\n"
                  "Freno actual: tope diario de tickets total (1 de 1); se libera mañana a las 00:00 "
                  "(no frena con opencode)\n")
    monkeypatch.setattr(oficina.subprocess, "run", lambda *a, **k: R())
    assert oficina.leer_consumo()[1] == R.stdout.splitlines()[1]


def test_estado_expone_freno_cola_y_atencion(monkeypatch):
    ts = oficina.parsear_tickets([_it("A-1", labels=["talla-s"])])
    monkeypatch.setattr(oficina, "leer_tickets", lambda: ts)
    monkeypatch.setattr(oficina, "leer_consumo", lambda: ("hoy 1/2", "Freno actual: ninguno"))
    oficina._cache["t"] = 0
    monkeypatch.setattr(oficina.motor_cola, "motivo_de_pausa", lambda *a, **kw: "")
    monkeypatch.setattr(oficina, "leer_motor", lambda: "claude")
    # Se prueba la cola con Claude disponible, no la instalación/autenticación del host de CI.
    monkeypatch.setattr(oficina.motor_cola, "diagnosticar_motor", lambda motor:
                        oficina.motor_cola.contrato_motores.DiagnosticoMotor(True, ""))
    e = oficina.estado()
    assert e["freno"] == "Freno actual: ninguno" and e["cola"]["siguiente"] == "A-1" and e["atencion"]["total"] == 0
    oficina._cache["t"] = 0


def test_confirmar_talla_argumentos_sin_shell(monkeypatch):
    monkeypatch.setattr(oficina, "_entorno_jira", lambda: {})
    oficina._cache.update(t=1e12, tickets=[_p("ARQ-12", ["talla-propuesta-m"])])
    visto = {}

    class R:
        returncode = 0
        stderr = ""

    def run(cmd, **k):
        visto.update(cmd=cmd, shell=k.get("shell"))
        return R()
    monkeypatch.setattr(oficina.subprocess, "run", run)
    oficina.confirmar_talla("ARQ-12", "s")
    assert visto["cmd"] == ["jira", "issue", "edit", "ARQ-12", "--no-input",
                            "--label", "-talla-propuesta-m", "--label", "+talla-s"] and not visto["shell"]
    assert oficina._cache["t"] == 0


@pytest.mark.parametrize("cuerpo", ['{"clave":"ARQ-1","talla":"xl"}', '{"clave":"ARQ-1","talla":"foo"}',
                                    '{"clave":"ARQ-1","talla":""}', '{"clave":"arq-1","talla":"s"}',
                                    '{"clave":"ZZZ-1","talla":"s"}', "{roto", ""])
def test_post_talla_invalido_es_400(servidor, monkeypatch, cuerpo):
    monkeypatch.setattr(oficina, "confirmar_talla", lambda *a: pytest.fail("no debe llamarse"))
    assert _post(servidor, "/talla", cuerpo)[0] == 400


def test_post_talla_sin_cabecera_403_y_ok_200(servidor, monkeypatch):
    llamadas = []
    monkeypatch.setattr(oficina, "confirmar_talla", lambda c, t: llamadas.append((c, t)))
    assert _post(servidor, "/talla", '{"clave":"ARQ-1","talla":"s"}', {"Content-Type": "application/json"})[0] == 403
    assert not llamadas
    assert _post(servidor, "/talla", '{"clave":"ARQ-1","talla":"s"}')[0] == 200 and llamadas == [("ARQ-1", "s")]


def test_post_talla_fallo_de_jira_es_502(servidor, monkeypatch):
    def falla(c, t):
        raise RuntimeError("jira falló")
    monkeypatch.setattr(oficina, "confirmar_talla", falla)
    assert _post(servidor, "/talla", '{"clave":"ARQ-1","talla":"s"}')[0] == 502


def test_pagina_panel_atencion_cola_y_titulo():
    h = _html()
    assert "Necesita tu atención" in h and "Cola del despachador" in h and "aria-labelledby" in h
    assert 'lista("humanos","PR a la espera de una persona"' in h
    inicio_xl = h.index('lista("grandes","XL por partir"')
    inicio_humanos = h.index('lista("humanos","PR a la espera de una persona"')
    assert "a.xl," in h[inicio_xl:inicio_humanos]
    assert "<summary" in h and "<ul" in h and "Nada pendiente" in h and "Confirmar " in h and "<button" in h
    assert "⚠ Oficina" in h and "document.title" in h and "/talla" in h
    for crudo in ("${x.motivo}", "${x.clave}", "${e.motivo}", "${S.freno}", "${S.cola.siguiente}"):
        assert crudo not in h.replace("${esc(", ""), f"dato sin escapar: {crudo}"


# --- ARQ-172: POST /despertar ---
import fcntl  # noqa: E402
import subprocess  # noqa: E402


class _R:
    def __init__(self, rc=0, err=""):
        self.returncode, self.stderr, self.stdout = rc, err, ""


def test_despertar_cerrojo_tomado_409_sin_launchctl(tmp_path):
    lock = tmp_path / "despachador.lock"
    with open(lock, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        llamadas = []
        res = oficina.despertar(ejecutar=lambda *a, **k: llamadas.append(a), cerrojo=lock)
    assert res == (409, {"estado": "en_curso"}) and llamadas == []


def test_despertar_exito_argv_sin_k(tmp_path):
    llamadas = []
    st, cuerpo = oficina.despertar(ejecutar=lambda a, **k: llamadas.append(a) or _R(), cerrojo=tmp_path / "l",
                                   uid=501, pausa=lambda: "")
    assert st == 202 and cuerpo == {"estado": "lanzado"}
    assert llamadas == [["launchctl", "kickstart", "gui/501/dev.agentes-lab.despachador"]]
    assert "-k" not in llamadas[0]


def test_despertar_fallo_launchctl_503_acotado(tmp_path):
    st, cuerpo = oficina.despertar(ejecutar=lambda a, **k: _R(113, "x" * 500), cerrojo=tmp_path / "l", uid=1)
    assert st == 503 and cuerpo["estado"] == "apagado" and len(cuerpo["detalle"]) == 200


def test_despertar_launchctl_inexistente_503(tmp_path):
    def falla(*a, **k):
        raise FileNotFoundError("launchctl")
    assert oficina.despertar(ejecutar=falla, cerrojo=tmp_path / "l", uid=1)[0] == 503


def test_despertar_avisa_de_pausa(tmp_path):
    st, cuerpo = oficina.despertar(ejecutar=lambda a, **k: _R(), cerrojo=tmp_path / "l", uid=1,
                                   pausa=lambda: "pausa manual hasta 12:00")
    assert st == 202
    assert cuerpo["aviso"] == ("Despertado, pero está en pausa (pausa manual hasta 12:00): "
                               "la pasada terminará sin coger ticket")


def test_motivo_pausa_manual(tmp_path, monkeypatch):
    import horarios
    f = tmp_path / "pausa-manual"
    ahora = dt.datetime.now()
    horarios.escribir_pausa(f, ahora + dt.timedelta(hours=2))
    monkeypatch.setattr(oficina, "PAUSA_MANUAL", f)
    assert oficina.motivo_pausa(ahora).startswith("pausa manual hasta")


def test_post_despertar_sin_cabecera_es_403(servidor):
    assert _post(servidor, "/despertar", "", {"Content-Type": "application/json"})[0] == 403


def test_post_despertar_http_usa_despertar(servidor, monkeypatch):
    monkeypatch.setattr(oficina, "despertar", lambda: (409, {"estado": "en_curso"}))
    st, cuerpo = _post(servidor, "/despertar", "")
    assert st == 409 and _json.loads(cuerpo) == {"estado": "en_curso"}


def test_pagina_tiene_boton_despertar():
    h = pagina_oficina.html()
    assert 'id="despertar"' in h and "⏰ Despertar ya" in h and '"/despertar"' in h and "Despertando…" in h


# --- ARQ-182: motor del despachador (logs/motor) ---
import urllib.error  # noqa: E402
from unittest import mock  # noqa: E402

_ollama_cacheado_real = oficina.ollama_cacheado
_diagnostico_codex_cacheado_real = oficina.diagnostico_codex_cacheado


@pytest.fixture(autouse=True)
def motor_aislado(tmp_path_factory, monkeypatch):
    """Ningún test lee el logs/motor real ni consulta Ollama de verdad."""
    monkeypatch.setattr(oficina, "MOTOR", tmp_path_factory.mktemp("motor") / "logs" / "motor")
    monkeypatch.setattr(oficina, "ollama_cacheado", lambda: False)
    monkeypatch.setattr(oficina, "diagnostico_codex_cacheado",
                        lambda: oficina.motor_cola.contrato_motores.DiagnosticoMotor(False, "CLI ausente"))


@pytest.fixture(autouse=True)
def _aislar_proyectos(monkeypatch, tmp_path_factory):
    monkeypatch.setattr(oficina, "PROYECTOS_FICHERO", tmp_path_factory.mktemp("proy") / "logs" / "proyectos")


def test_cambiar_proyectos_escribe_y_borra(tmp_path):
    f = tmp_path / "logs" / "proyectos"
    claves = oficina.claves_proyectos()
    assert oficina.cambiar_proyectos([claves[0]], f) == [claves[0]]
    assert f.read_text().strip() == claves[0]
    assert oficina.leer_proyectos(f)["activos"] == [claves[0]] or len(claves) == 1
    for vacio in ([], "todos", claves):
        f.write_text(claves[0])
        oficina.cambiar_proyectos(vacio, f)
        assert not f.exists()


@pytest.mark.parametrize("valor", [["ZZZ"], ["../x"], [1], None, 5, {"a": 1}])
def test_cambiar_proyectos_rechaza_invalidos(tmp_path, valor):
    f = tmp_path / "proyectos"
    with pytest.raises(ValueError):
        oficina.cambiar_proyectos(valor, f)
    assert not f.exists()


def test_leer_proyectos_fichero_invalido(tmp_path):
    f = tmp_path / "proyectos"
    f.write_text("ZZZ\n")
    r = oficina.leer_proyectos(f)
    assert r["valido"] is False and r["activos"] == r["disponibles"]


def test_post_proyectos(servidor):
    import json as j
    k = oficina.claves_proyectos()[0]
    status, cuerpo = _post(servidor, "/proyectos", j.dumps({"proyectos": [k]}))
    assert status == 200 and j.loads(cuerpo) == {"proyectos": [k]}
    assert oficina.PROYECTOS_FICHERO.read_text().strip() == k
    assert _post(servidor, "/proyectos", j.dumps({"proyectos": []}))[0] == 200
    assert not oficina.PROYECTOS_FICHERO.exists()


@pytest.mark.parametrize("cuerpo", ["{roto", "{}", '{"proyectos": ["ZZZ"]}', '{"proyectos": 1}', "", "[]"])
def test_post_proyectos_invalido_es_400(servidor, cuerpo):
    assert _post(servidor, "/proyectos", cuerpo)[0] == 400
    assert not oficina.PROYECTOS_FICHERO.exists()


def test_post_proyectos_sin_cabecera_o_host_ajeno_es_403(servidor):
    cuerpo = '{"proyectos": []}'
    assert _post(servidor, "/proyectos", cuerpo, {"Content-Type": "application/json"})[0] == 403
    assert _post(servidor, "/proyectos", cuerpo, {"X-Oficina": "1", "Host": "malo.example:80"})[0] == 403


def test_estado_incluye_proyectos(tmp_path, monkeypatch):
    monkeypatch.setattr(oficina, "LOG", tmp_path / "no.log")
    monkeypatch.setattr(oficina, "PAUSA", tmp_path / "no-pausa")
    monkeypatch.setitem(oficina._cache, "t", __import__("time").time())
    p = oficina.estado()["despachador"]["proyectos"]
    assert p["origen"] == "todos" and p["activos"] == p["disponibles"]


def test_cambiar_motor_escribe_y_borra(tmp_path):
    f = tmp_path / "logs" / "motor"
    oficina.cambiar_motor("opencode", f)
    assert f.read_text().strip() == "opencode"
    assert not (tmp_path / "logs" / "motor.tmp").exists()
    oficina.cambiar_motor("claude", f)
    assert not f.exists()
    oficina.cambiar_motor("claude", f)  # borrar lo inexistente no falla


def test_cambiar_motor_persiste_codex(tmp_path):
    f = tmp_path / "logs" / "motor"
    oficina.cambiar_motor("codex", f)
    assert f.read_text().strip() == "codex"


@pytest.mark.parametrize("valor", ["gpt", "", "../x", None, 1, "OpenCode "])
def test_cambiar_motor_rechaza_lo_que_no_esta_en_la_lista(tmp_path, valor):
    f = tmp_path / "motor"
    f.write_text("opencode")
    with pytest.raises(ValueError):
        oficina.cambiar_motor(valor, f)
    assert f.read_text() == "opencode"


def test_leer_motor(tmp_path, monkeypatch):
    f = tmp_path / "motor"
    monkeypatch.setenv("DESPACHADOR_MOTOR", "opencode")  # el entorno de la oficina no cuenta
    assert oficina.leer_motor(f) == "claude"
    f.write_text("")
    assert oficina.leer_motor(f) == "claude"
    f.write_text("opencode\n")
    assert oficina.leer_motor(f) == "opencode"
    f.write_text("gpt")
    assert oficina.leer_motor(f) == "invalido"


def test_ollama_responde():
    def caido(*a, **k):
        raise urllib.error.URLError("conexión rechazada")
    assert oficina.ollama_responde(caido) is False
    resp = mock.MagicMock(status=200)
    resp.__enter__.return_value = resp
    assert oficina.ollama_responde(lambda *a, **k: resp) is True


def test_ollama_cacheado_no_consulta_en_cada_peticion(monkeypatch):
    llamadas = []
    monkeypatch.setattr(oficina, "ollama_responde", lambda: llamadas.append(1) or True)
    monkeypatch.setitem(oficina._cache_ollama, "t", 0.0)
    assert _ollama_cacheado_real() is True and _ollama_cacheado_real() is True
    assert len(llamadas) == 1


def test_diagnostico_codex_cacheado_preflight_sin_repetir(monkeypatch):
    diagnostico = oficina.motor_cola.contrato_motores.DiagnosticoMotor(True, "app-server listo")
    llamadas = []

    class Adaptador:
        def diagnosticar(self):
            llamadas.append(1)
            return diagnostico

    monkeypatch.setitem(oficina.motor_cola.ADAPTADORES_EJECUCION, "codex-app-server", Adaptador())
    monkeypatch.setitem(oficina._cache_codex, "t", 0.0)
    monkeypatch.setitem(oficina._cache_codex, "diagnostico", None)
    monkeypatch.setattr(oficina, "diagnostico_codex_cacheado", _diagnostico_codex_cacheado_real)
    assert _diagnostico_codex_cacheado_real() == diagnostico
    assert _diagnostico_codex_cacheado_real() == diagnostico
    assert llamadas == [1]


def test_post_motor_cambia_el_fichero(servidor):
    import json as j
    status, cuerpo = _post(servidor, "/motor", j.dumps({"motor": "opencode"}))
    assert status == 200 and j.loads(cuerpo) == {"motor": "opencode", "ollama": False}
    assert oficina.MOTOR.read_text().strip() == "opencode"
    status, cuerpo = _post(servidor, "/motor", j.dumps({"motor": "claude"}))
    assert status == 200 and j.loads(cuerpo)["motor"] == "claude" and not oficina.MOTOR.exists()


def test_post_motor_codex_exige_preflight_disponible(servidor, monkeypatch):
    import json as j
    diagnostico = oficina.motor_cola.contrato_motores.DiagnosticoMotor(False, "app-server offline")
    monkeypatch.setattr(oficina, "diagnostico_codex_cacheado", lambda: diagnostico)
    status, cuerpo = _post(servidor, "/motor", j.dumps({"motor": "codex"}))
    assert status == 503
    assert j.loads(cuerpo) == {"motor": "codex", "codex": {
        "disponible": False, "detalle": "app-server offline"}}
    assert not oficina.MOTOR.exists()


def test_post_motor_codex_persiste_solo_con_preflight_disponible(servidor, monkeypatch):
    import json as j
    diagnostico = oficina.motor_cola.contrato_motores.DiagnosticoMotor(True, "app-server listo")
    monkeypatch.setattr(oficina, "diagnostico_codex_cacheado", lambda: diagnostico)
    status, cuerpo = _post(servidor, "/motor", j.dumps({"motor": "codex"}))
    assert status == 200
    assert j.loads(cuerpo) == {"motor": "codex", "ollama": False,
                               "codex": {"disponible": True, "detalle": "app-server listo"}}
    assert oficina.MOTOR.read_text().strip() == "codex"


@pytest.mark.parametrize("cuerpo", ["{roto", "{}", '{"motor": "x"}', '{"motor": 1}', "", "[]", "null",
                                    '{"motor": "../../etc/passwd"}', '{"motor": "OPENCODE"}'])
def test_post_motor_cuerpo_invalido_es_400(servidor, cuerpo):
    assert _post(servidor, "/motor", cuerpo)[0] == 400
    assert not oficina.MOTOR.exists()


def test_post_motor_cuerpo_demasiado_grande_es_400(servidor):
    assert _post(servidor, "/motor", '{"motor": "opencode", "x": "' + "a" * 2000 + '"}')[0] == 400


def test_post_motor_sin_cabecera_o_host_ajeno_es_403(servidor):
    cuerpo = '{"motor": "opencode"}'
    assert _post(servidor, "/motor", cuerpo, {"Content-Type": "application/json"})[0] == 403
    assert _post(servidor, "/motor", cuerpo, {"X-Oficina": "1", "Host": "malo.example:80"})[0] == 403
    assert not oficina.MOTOR.exists()


def test_estado_incluye_motor_y_ollama(tmp_path, monkeypatch):
    monkeypatch.setattr(oficina, "LOG", tmp_path / "no.log")
    monkeypatch.setattr(oficina, "PAUSA", tmp_path / "no-pausa")
    monkeypatch.setitem(oficina._cache, "t", __import__("time").time())
    ds = oficina.estado()["despachador"]
    assert ds["motor"] == "claude" and ds["ollama"] is False
    assert ds["codex"] == {"disponible": False, "detalle": "CLI ausente"}
    oficina.cambiar_motor("opencode")
    monkeypatch.setattr(oficina, "ollama_cacheado", lambda: True)
    ds = oficina.estado()["despachador"]
    assert ds["motor"] == "opencode" and ds["ollama"] is True


def test_prevision_bloquea_codex_si_falla_diagnostico():
    diag = {"disponible": False, "detalle": "app-server offline"}
    cola = oficina._prevision([], dt.datetime.now(), "codex", False, False, set(), False, diag)
    assert cola["siguiente"] is None
    assert "Codex no disponible: app-server offline" in cola["motivo"]


def test_pagina_tiene_boton_motor_accesible():
    h = _html()
    assert '<fieldset id="motor">' in h and 'id="avisomotor"' in h
    for motor in ("claude", "codex", "opencode"):
        assert f'type="radio" name="motor" value="{motor}"' in h
    assert '"/motor"' in h and "ds.motor" in h and "ds.ollama" in h
    assert "#control :focus-visible" in h
    assert 'id="avisomotor" hidden role="status"' in h
    assert 'codex:"Codex"' in h and 'ds.codex.disponible' in h


def test_prioridad_operativa_y_nombres_de_regiones():
    h = _html()
    orden = ("portada", "salud", "atencion", "cola", "board", "consumo")
    posiciones = [h.index(f'id="{nombre}"') for nombre in orden]
    assert posiciones == sorted(posiciones)
    assert '<section id="portada" aria-labelledby="ticket">' in h and '<h2 id="ticket">' in h
    for nombre in orden[1:3]:
        assert f'aria-labelledby="h-{nombre}"' in h
        assert f'<h2 id="h-{nombre}">' in h


def test_ticket_activo_con_texto_y_estados_distintos():
    h = _html()
    assert "Sin ticket activo" in h and "Trabajando sin clave conocida" in h
    assert ">Activo<" in h


@pytest.mark.parametrize("motivo", [
    "Falló el CI del PR #42 → tests",
    "El revisor sigue pidiendo cambios tras 2 vueltas de corrección.",
    "No se pudo crear la rama",
])
@pytest.mark.parametrize("adf", [False, True])
def test_motivo_real_del_despachador(motivo, adf):
    lineas = ["⛔ El equipo de agentes no pudo completar este ticket.", motivo, "Ver log"]
    cuerpo = "\n\n".join(lineas)
    if adf:
        cuerpo = {"type": "doc", "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": linea}]}
            for linea in lineas
        ]}
    ts = oficina.parsear_tickets([_it("A-1", labels=["bloqueado"], comentarios=[(cuerpo, "fecha")])])
    incidencia, = oficina.atencion(ts)["bloqueados"]
    assert incidencia["motivo"] == motivo
    assert incidencia["desde"] == "fecha"


def test_dependencia_y_finalizada_no_generan_incidencias():
    ts = oficina.parsear_tickets([
        _it("AB-8", "En curso"), _it("AB-9", desc="depende de AB-8"),
        _it("AB-7", "Finalizada", labels=["bloqueado"]),
    ])
    assert oficina.atencion(ts)["total"] == 0
    assert oficina.cola_despachador(ts)["esperando"] == [{"clave": "AB-9", "motivo": "depende de AB-8"}]


def test_panel_distingue_gravedad_y_espera():
    h = _html()
    for texto in ("Fallo de CI", "Cambios solicitados", "Gravedad alta", "Gravedad media",
                  "Motivo no disponible", "Antigüedad desconocida", "Espera por dependencia"):
        assert texto in h
    assert "x.motivo||x.resumen" not in h


def test_revision_sin_comentarios_legibles():
    import re

    motivo = "El revisor pidió cambios pero la review llegó sin texto ni comentarios legibles"
    patron = re.search(r"/(\^El revisor [^/]+)/i", _html())
    assert patron and re.match(patron.group(1), motivo, re.IGNORECASE)


def test_revision_vigente_en_segunda_linea_del_despachador():
    cabecera = "⛔ El equipo de agentes no pudo completar este ticket."
    aviso = "El revisor tiene una petición de cambios vigente y no se ha pronunciado sobre el último commit."
    error = "Tiempo agotado esperando a que se fusione el PR"
    for cuerpo, esperado in [
        (f"{cabecera}\n\n{error}\n{aviso}", aviso),
        (f"{cabecera}\n\n{error}\nVer log\n{aviso}", error),
        (f"⛔ Otro motivo\n{aviso}", "⛔ Otro motivo"),
    ]:
        assert oficina._bloqueo([{"body": cuerpo, "created": "fecha"}]) == (esperado, "fecha")


@pytest.mark.parametrize("motor,ultimo,dia,esperado", [
    ("claude", "AA-9", 6, "BB-2"),
    ("claude", "BB-9", 6, "AA-1"),
    ("claude", "BB-9", 0.4, "BB-2"),
    ("opencode", "BB-9", 6, "BB-2"),
])
def test_prevision_paridad(monkeypatch, motor, ultimo, dia, esperado):
    import despachador as d

    ahora = dt.datetime(2026, 12, 16, 11)
    historial = [{"clave": ultimo, "inicio": "2026-10-10T10:00:00", "coste": 0, "resultado": "ok"}]
    pendientes = [_it("AA-1", labels=["talla-m", "spec-ok"]),
                  _it("BB-2", labels=["talla-xs", "spec-ok"])]
    p = d.Presupuesto(dia=dia)
    monkeypatch.setattr(d, "motor_de", lambda env: motor)
    monkeypatch.setattr(d, "_detalle_ticket", lambda c, registros: c)

    def jira(metodo, ruta, params, **_):
        assert metodo == "GET" and ruta.endswith("search/jql")
        return {"issues": pendientes}

    monkeypatch.setattr(d, "api", jira)
    real = d.siguiente_ticket(historial, p, ahora, exigir_spec=True, sin_cuota_claude=motor == "opencode")
    cola = oficina.cola_despachador(oficina.parsear_tickets(pendientes), registros=historial,
                                    presupuesto=p, ahora=ahora, motor=motor)
    assert cola["siguiente"] == real["clave"] == esperado
    if dia < 1 or motor == "opencode":
        assert cola["esperando"][0]["clave"] == "AA-1"


def test_prevision_frenos_y_preparacion():
    ts = [_p("AA-1", ["talla-s"]), _p("BB-1", ["talla-s", "spec-propuesta"])]
    assert oficina.cola_despachador([])["motivo"]
    assert oficina.cola_despachador(ts, pausa="Pausa hasta 10:30")["motivo"] == "Pausa hasta 10:30"
    c = oficina.cola_despachador(ts, rojos={"AA"})
    assert c["siguiente"] is None and c["motivo"] and len(c["esperando"]) == 2
    assert oficina.cola_despachador(ts, motor="opencode")["siguiente"] is None


@pytest.mark.parametrize("limite", ["", "Límite hasta las 18:30"])
@pytest.mark.parametrize("ollama", [True, False])
def test_prevision_alternativa_local(limite, ollama):
    d = oficina.motor_cola
    texto = "OBJETIVO: mejorar\nFICHEROS: a.py\nHECHO CUANDO: funciona"
    etiquetas = ["motor-opencode", "talla-s"]
    ts = [_p("AA-1", etiquetas, prio="Highest", desc=texto),
          _p("AA-2", etiquetas, desc=texto), _p("BB-1", etiquetas, desc=texto)]
    assert "OBJETIVO" not in str(ts)
    datos = dict(ahora=dt.datetime(2026, 12, 16, 11), limite=limite, ollama=ollama,
                 presupuesto=d.Presupuesto(dia=6 if limite else 0.1),
                 registros=[{"clave": "AA-8", "inicio": "2026-10-10T10:00:00", "coste": 0}])
    cola = oficina.cola_despachador(ts, **datos)
    assert cola["siguiente"] == ("BB-1" if ollama else None)
    assert ("opencode" if ollama else "Ollama") in cola["motivo"]
    assert all(x["clave"] != cola["siguiente"] for x in cola["esperando"])
    assert oficina.cola_despachador(ts, pausa="Pausa manual", **datos)["siguiente"] is None


def test_prevision_descanso_sin_alternativa():
    t = _p("AA-1", ["motor-opencode", "talla-s"], desc="OBJETIVO\nFICHEROS\nHECHO CUANDO: ok")
    c = oficina.cola_despachador([t], ahora=dt.datetime(2026, 12, 16, 11), ollama=True,
                                 presupuesto=oficina.motor_cola.Presupuesto(descanso=600),
                                 registros=[{"clave": "AA-8", "inicio": "2026-12-16T10:59:00", "coste": 0}])
    assert not c["siguiente"] and "descanso" in c["motivo"]


def test_opencode_directo_ignora_limite_claude():
    ticket = _p("AA-1", ["talla-s", "spec-ok"])
    c = oficina.cola_despachador([ticket], motor="opencode", limite="Límite hasta las 18:30", ollama=True)
    assert c["siguiente"] == "AA-1" and not c["motivo"]


def test_resumen_antes_de_las_listas_y_navegacion():
    h = _html()
    assert h.index("<nav") < h.index("<button")
    for nombre in ("board", "atencion", "cola", "consumo"):
        assert f'href="#{nombre}"' in h
    assert h.index('id="prevision"') < h.index('id="atencion"')
    assert "<details" in h and "<summary" in h
    assert "No hay tickets pendientes" not in h
    assert "function fundir(" in h and 'CONSERVAR=["open"' in h  # ARQ-275: lo abierto y el desplazamiento se conservan


# --- ARQ-67: POST /pausar y /reanudar ---
def test_pausa_manual_argv_fijo():
    llamadas = []
    st, cuerpo = oficina.pausa_manual("pausar", 6, ejecutar=lambda a, **k: llamadas.append(a) or _R())
    assert (st, cuerpo) == (200, {"estado": "en_pausa"})
    assert llamadas[0][1:] == [str(oficina.RAIZ / "scripts" / "despachador.py"), "--pausar", "6"]
    st, cuerpo = oficina.pausa_manual("reanudar", ejecutar=lambda a, **k: llamadas.append(a) or _R())
    assert (st, cuerpo) == (200, {"estado": "reanudado"}) and llamadas[1][-1] == "--reanudar"


def test_pausa_manual_rechaza_entradas_libres():
    def nunca(*a, **k):
        raise AssertionError("no debe ejecutar")
    for accion, horas in (("pausar", 7), ("pausar", "3; rm"), ("pausar", True), ("otra", 3)):
        assert oficina.pausa_manual(accion, horas, ejecutar=nunca)[0] == 400


def test_pausa_manual_fallo_502():
    assert oficina.pausa_manual("reanudar", ejecutar=lambda a, **k: _R(1, "x" * 500))[0] == 502


# ARQ-71: contador de días sin incidencias
def _log_racha(*lineas):
    return "\n".join(lineas)


def test_racha_cuenta_desde_ultimo_bloqueado_y_traceback():
    ahora = dt.datetime(2026, 12, 20, 12, 0, 0)
    texto = _log_racha("[2026-12-01 12:00:00] Lanzando agente",
                       "[2026-12-10 12:00:00] BLOQUEADO ARQ-1: Falló el CI del PR",
                       "[2026-12-15 12:00:00] HECHO ARQ-2",
                       "Traceback (most recent call last):",
                       "  File x")
    inc, primero = oficina.incidencias_log(texto)
    assert len(inc) == 2
    r = oficina.racha_sin_incidencias(inc, primero, ahora)
    assert r["dias"] == 5 and r["record"] == 9 and not r["record_batido"]


def test_racha_record_batido_y_sin_log():
    ahora = dt.datetime(2026, 12, 20, 12, 0, 0)
    inc, primero = oficina.incidencias_log("[2026-12-01 12:00:00] BLOQUEADO BOLO-1: x\n[2026-12-02 12:00:00] HECHO ARQ-2")
    assert oficina.racha_sin_incidencias(inc, primero, ahora)["record_batido"] is True
    assert oficina.racha_sin_incidencias(*oficina.incidencias_log(""), ahora)["dias"] == 0


def test_estado_incluye_racha(tmp_path, monkeypatch):
    log = tmp_path / "d.log"
    log.write_text("[2026-12-01 12:00:00] BLOQUEADO ARQ-1: x\n")
    monkeypatch.setattr(oficina, "LOG", log)
    assert oficina.racha_cacheada(dt.datetime(2026, 12, 3, 12, 0, 0))["dias"] == 2


# ARQ-69: horario configurable y escena fuera de horario
def _cfg_franjas(tmp_path, franjas):
    ruta = tmp_path / "despachador.json"
    ruta.write_text(_json.dumps({"modelo": "sonnet", "franjas": franjas}))
    return ruta


def test_proxima_apertura_fin_de_semana(monkeypatch, tmp_path):
    ruta = _cfg_franjas(tmp_path, {"permitidas": [{"dias": ["lun", "mar", "mie", "jue", "vie"], "desde": "09:00", "hasta": "18:00"}]})
    monkeypatch.setattr(oficina, "CONFIG_DESPACHADOR", ruta)
    import horarios
    sabado = dt.datetime(2026, 12, 19, 12, 0, tzinfo=horarios.ZONA)
    r = oficina.leer_franjas(sabado)
    assert r["fuera"] is True and r["vuelve"] == "el lunes a las 09:00"
    lunes = dt.datetime(2026, 12, 21, 10, 0, tzinfo=horarios.ZONA)
    assert oficina.leer_franjas(lunes)["fuera"] is False


def test_html_tiene_panel_y_escena_de_franjas():
    html = _html()
    assert 'id="franjas"' in html and "/ritmo/previa" in html and "pijama" in html


def _gh(prs, codigo=0):
    import json as _j
    return lambda *a, **k: (codigo, _j.dumps(prs), "")


def test_semaforo_pr_estados():
    import oficina
    pr = lambda checks: [{"headRefName": "ARQ-74-algo", "url": "u", "statusCheckRollup": checks}]
    ok = {"name": "tests", "status": "COMPLETED", "conclusion": "SUCCESS"}
    assert oficina.semaforo_pr("ARQ-74", _gh(pr([ok])))["estado"] == "verde"
    assert oficina.semaforo_pr("ARQ-74", _gh(pr([{**ok, "conclusion": "FAILURE"}])))["estado"] == "rojo"
    assert oficina.semaforo_pr("ARQ-74", _gh(pr([{"name": "tests", "status": "IN_PROGRESS"}])))["estado"] == "pendiente"
    assert oficina.semaforo_pr("ARQ-74", _gh(pr([])))["estado"] == "pendiente"
    assert oficina.semaforo_pr("ARQ-74", _gh([]))["estado"] == "sin_pr"
    assert oficina.semaforo_pr("ARQ-74", _gh([], codigo=1))["estado"] == "desconocido"
    assert oficina.semaforo_pr(None) is None


def test_calendario_lee_las_franjas_del_despachador(tmp_path, monkeypatch):
    # ARQ-70 (revisión): las franjas viven en config/despachador.json, no en config_proyecto
    cfg = tmp_path / "despachador.json"
    cfg.write_text(_json.dumps({"franjas": {"permitidas": [{"dias": ["lun"], "desde": "09:00", "hasta": "18:00"}]}}))
    monkeypatch.setattr(oficina, "CONFIG_DESPACHADOR", cfg)
    monkeypatch.setattr(oficina, "LOG", tmp_path / "no.log")
    monkeypatch.setattr(oficina, "CONSUMO", tmp_path / "no.jsonl")
    monkeypatch.setattr(oficina, "leer_cuota", lambda: None)
    c = oficina.calendario_mes("2026-12")
    assert c["franjas"]["permitidas"] == [{"dias": ["lun"], "desde": "09:00", "hasta": "18:00"}]


def test_factoria_sirve_el_informe_con_enlace_a_la_oficina(tmp_path, monkeypatch):
    # ARQ-NET: /factoria reutiliza el informe de consumo y vuelve a la Oficina
    import informe_consumo as ic
    real = ic._despachador()  # módulo real; solo se aíslan los logs y el consumo
    monkeypatch.setattr(real, "LOGS", tmp_path)
    monkeypatch.setattr(real, "leer_consumo", lambda ruta: [])
    pagina = oficina.factoria_html(dt.datetime(2026, 12, 21, 12, 0))
    assert "Consumo semanal" in pagina and 'href="/"' in pagina and "No se pudo generar" not in pagina
    assert "motor y cubo" in pagina
    assert 'href="/factoria"' in _html()


def test_desglose_saco_reparte_cada_registro_en_una_sola_categoria():
    """El saco de la oficina: bucles > descarte > soporte > útil, sin contar dos veces."""
    regs = [
        {"clave": "A-1", "coste": 1.0, "vuelta": 1, "resultado": "ok"},          # bucles
        {"clave": "A-2", "coste": 2.0, "fase": "correccion"},                     # bucles
        {"clave": "A-3", "coste": 0.5, "resultado": "fallo"},                     # descarte
        {"clave": "A-4", "coste": 0.25, "fase": "validacion"},                    # soporte
        {"clave": "A-5", "coste": 0.75, "resultado": "ok", "vuelta": 0},          # útil
        {"clave": "A-6", "coste": None, "resultado": "ok"},                       # sin dato = 0
    ]
    d = oficina.desglose_saco(regs)
    assert d["categorias"] == {"bucles": 3.0, "descarte": 0.5, "soporte": 0.25, "util": 0.75}
    assert d["total"] == 4.5


def test_lista_jira_pagina_mas_de_300_tickets_abiertos(monkeypatch):
    """ARQ-269: más de 300 abiertos se leen completos (sin repetir) por la API REST."""
    total = 350
    def fake_buscar(jql, env, limite=oficina.MAX_ABIERTOS):
        return [{"key": f"ARQ-{i}"} for i in range(min(total, limite))]
    monkeypatch.setattr(oficina, "_buscar_jira", fake_buscar)
    assert len(oficina._lista_jira("ARQ", False, {})) == total

def test_humanos_solo_si_la_pr_sigue_abierta():
    """ARQ-280: un ticket con revision-humana y PR ya fusionada no pide nada a nadie."""
    ts = oficina.parsear_tickets([
        _it("A-1", "En revisión", labels=["revision-humana", "riesgo-alto"]),
        _it("A-2", "En revisión", labels=["revision-humana"])])
    assert [h["clave"] for h in oficina.atencion(ts, {"A-2"})["humanos"]] == ["A-2"]
    assert [h["clave"] for h in oficina.atencion(ts, None)["humanos"]] == ["A-1", "A-2"]
    assert [h["clave"] for h in oficina.atencion(ts, set(), {"A-1"})["humanos"]] == ["A-1"]


def test_claves_con_pr_abierta_lee_rama_o_titulo_en_cada_repo(monkeypatch):
    """ARQ-280: las PR de cada proyecto están en su repo; se consulta cada uno."""
    oficina._prs_abiertas.update(t=0.0, claves=None)
    monkeypatch.setattr(oficina, "_repos_proyectos", lambda: ["/r/arq", "/r/bolo"])
    salidas = {"/r/arq": _json.dumps([{"headRefName": "ARQ-7-x", "title": "algo"}]),
               "/r/bolo": _json.dumps([{"headRefName": "rama", "title": "BOLO-12: arreglo"}])}
    monkeypatch.setattr(oficina.subprocess, "run",
                        lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, salidas[k["cwd"]], ""))
    assert oficina.claves_con_pr_abierta(ahora=1000.0) == {"ARQ-7", "BOLO-12"}


def test_claves_con_pr_abierta_sin_gh_devuelve_none(monkeypatch):
    oficina._prs_abiertas.update(t=0.0, claves=None)
    monkeypatch.setattr(oficina, "_repos_proyectos", lambda: ["/r/arq", "/r/bolo"])
    monkeypatch.setattr(oficina.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess([], 1, "", "x"))
    assert oficina.claves_con_pr_abierta(ahora=1000.0) is None


def test_fase_del_ticket_activo_sigue_el_log():
    lineas = [
        ("Lanzando agente [S, tope 2 $eq] en /x/agentes-lab-worktrees/ARQ-7 (log: /l)", "desarrollo"),
        ("PR abierto ARQ-7 → https://x/pr/1", "ci"),
        ("Lanzando corrección (vuelta 1) [S, tope 2 $eq] en /x/agentes-lab-worktrees/ARQ-7 (log: /l)", "desarrollo"),
        ("PR fusionado: https://x/pr/1 (abc)", "deploy"),
        ("Publicación en GitHub Actions (publicar.yml): espero al run de abc", "deploy"),
        ("Publicado v1.2.0 por Actions: https://x/run", "deploy"),
    ]
    log = ""
    for i, (msg, fase) in enumerate(lineas):
        log += f"[2026-12-09 10:0{i}:00] {msg}\n"
        assert oficina.estado_despachador(oficina.parsear_log(log))["fase"] == fase, msg
    log += "[2026-12-09 10:09:00] HECHO ARQ-7 → v1.2.0 (https://x)\n"
    assert oficina.estado_despachador(oficina.parsear_log(log))["fase"] is None
    assert oficina.fase_de_linea("Lanzando refinado [S] en /x", "ARQ-7") == "planificacion"
    anidada = "[2026-12-09 11:00:00] Lanzando agente [S] en /t/agentes-lab-worktrees/agentes-lab-b2/c1-a/ARQ-8 (log: /l)\n"
    assert oficina.estado_despachador(oficina.parsear_log(anidada))["ticket"] == "ARQ-8"


def test_la_pagina_define_las_funciones_leer_y_pintar_que_llama():
    """ARQ-285: ARQ-197 borró leerFranjas() pero leerRitmo() la seguía llamando; pintar() fallaba
    y la página mostraba «sin conexión» aunque /estado.json respondía."""
    html = pagina_oficina.html()
    llamadas = set(re.findall(r"\b((?:leer|pintar)[A-Z]\w*)\(", html))
    definidas = set(re.findall(r"function\s+((?:leer|pintar)[A-Z]\w*)\s*\(", html))
    definidas |= set(re.findall(r"\b(?:const|let|var)\s+((?:leer|pintar)[A-Z]\w*)\s*=", html))
    assert llamadas - definidas == set()


def test_etiqueta_estado_ignora_solo_lo_que_cambia_por_el_tiempo():
    """ARQ-275: la ETag no depende de «ahora» ni de los segundos de Nitro."""
    def datos(ahora, restante, total=0):
        return {"ahora": ahora, "despachador": {"nitro_restante": restante}, "atencion": {"total": total}}
    base = oficina.etiqueta_estado(datos("a", 119))
    assert oficina.etiqueta_estado(datos("b", 61)) == base
    assert oficina.etiqueta_estado(datos("a", 59)) != base
    assert oficina.etiqueta_estado(datos("a", 119, 1)) != base


def test_la_portada_no_tiene_ajustes_fuera_del_panel():
    """ARQ-277: los ajustes viven en el panel «Control»; en la cabecera, pausa/reanudación y su acceso."""
    pagina = (Path(__file__).resolve().parent.parent / "oficina" / "index.html").read_text(encoding="utf-8")
    ini, fin = pagina.index('<dialog id="control"'), pagina.index("</dialog>")
    fuera = pagina[:ini] + pagina[fin:]
    # ARQ-278: los filtros del tablero no son ajustes (no escriben nada)
    fuera = fuera[:fuera.index('<div id="filtros"')] + fuera[fuera.index('<div id="board"'):]
    # ARQ-374: tampoco los de la vista de cola
    fuera = fuera[:fuera.index('<div id="cola-filtros"')] + fuera[fuera.index('<div id="cola-grupos"'):]
    # ARQ-375: ni los de la vista de eventos
    fuera = fuera[:fuera.index('<div id="eventos-filtros"')] + fuera[fuera.index('<ol id="eventos-lista"'):]
    for control in ("<fieldset", "<input", "<select", 'id="nitro"', 'id="despertar"', 'id="reiniciar"'):
        assert control not in fuera
    for dentro in ('id="motor"', 'id="proyectos"', 'id="enfoque"', 'id="franjas"', 'id="nitro"'):
        assert dentro in pagina[ini:fin]
    for cabecera in ('id="pausar"', 'id="reanudar"', 'id="abrir-control"', 'id="chips"'):
        assert cabecera in fuera


def test_detalle_ticket_con_y_sin_traza(tmp_path, monkeypatch):
    """ARQ-278: fases, coste y enlaces con traza; sin ella, todo «sin dato» (None)."""
    monkeypatch.setattr(oficina.motor_cola, "leer_config_jira", lambda env: "server: https://ejemplo.invalid/\n")
    consumo = tmp_path / "consumo.jsonl"
    consumo.write_text('{"clave": "A-1", "coste": 0.5, "inicio": "2026-01-01T10:00:00"}\n')
    monkeypatch.setattr(oficina, "CONSUMO", consumo)
    traza = {"ticket": "A-1", "etapa": "en_pr", "pr_url": "https://github.com/o/r/pull/1",
             "historial": [{"etapa": "en_pr", "ts": "2026-01-01T10:00:00"}]}
    monkeypatch.setattr(oficina, "_traza_segura", lambda c: traza if c == "A-1" else None)
    d = oficina.detalle_ticket("A-1")
    assert d["etapas"][0]["etapa"] == "en_pr" and d["coste"] == 0.5 and d["pr"] == traza["pr_url"]
    assert d["jira"] == "https://ejemplo.invalid/browse/A-1"
    vacio = oficina.detalle_ticket("A-2")
    assert vacio["etapas"] is None and vacio["coste"] is None and vacio["pr"] is None


def test_atencion_bloqueado_y_dependiente_dice_de_quien():
    base = {"resumen": "r", "estado": "por_hacer", "etiquetas": [], "bloqueado": False}
    ts = [dict(base, clave="A-1", bloqueado=True, etiquetas=["bloqueado"], bloqueantes=["A-2"]),
          dict(base, clave="A-2")]
    assert oficina.atencion(ts)["bloqueados"][0]["depende"] == ["A-2"]

@pytest.mark.parametrize("topes", [{"tope_diario_total": 1}, {"tope_diario_por_proyecto": {"A": 1}}])
@pytest.mark.parametrize("auto", [False, True])
def test_cola_no_anuncia_como_siguiente_lo_frenado_por_el_tope_diario(topes, auto, monkeypatch):
    ahora = dt.datetime(2026, 12, 19, 8, 6)
    d = oficina.motor_cola
    monkeypatch.setattr(d, "preflight_ticket_motor", lambda *args, **kwargs: None)
    ts = oficina.parsear_tickets([_it("A-2", labels=["talla-s", "spec-ok"])])
    registros = [{"clave": "A-1", "inicio": "2026-12-19T01:00:00", "coste": 0.1, "fase": "refinado"}]
    p = d.Presupuesto(**topes)
    c = oficina.cola_despachador(ts, registros=registros, presupuesto=p, ahora=ahora, auto=auto)
    assert c["siguiente"] is None
    assert c["motivo"].startswith("tope diario de tickets")
    assert [x["clave"] for x in c["esperando"]] == ["A-2"]
    assert "se libera mañana a las 00:00" in c["esperando"][0]["motivo"]
    libre = oficina.cola_despachador(ts, registros=registros, presupuesto=p, ahora=ahora, auto=auto, con_topes=False)
    assert libre["siguiente"] == "A-2"
    if auto:
        codex = oficina.cola_despachador(ts, registros=registros, presupuesto=p, ahora=ahora,
                                         motor="codex", auto=True)
        assert codex["siguiente"] == "A-2"

def test_el_estado_sirve_la_cache_mientras_jira_tarda(monkeypatch):
    consultando, terminar = threading.Event(), threading.Event()
    sello = oficina.time.time() - 31
    cerrojo = threading.Lock()
    monkeypatch.setattr(oficina, "_cache", {"t": sello, "tickets": [], "consumo": "anterior", "freno": ""})
    monkeypatch.setattr(oficina, "_cerrojo", cerrojo)
    monkeypatch.setattr(oficina, "leer_consumo", lambda: ("nuevo", ""))

    def consultar_jira():
        consultando.set()
        terminar.wait(3)
        return []

    monkeypatch.setattr(oficina, "leer_tickets", consultar_jira)
    try:
        assert oficina._snapshot_tickets()["consumo"] == "anterior"
        assert consultando.wait(2)
        assert oficina._snapshot_tickets()["consumo"] == "anterior"
    finally:
        terminar.set()
        assert cerrojo.acquire(timeout=3)
        cerrojo.release()
    assert oficina._snapshot_tickets()["consumo"] == "nuevo"


# --- ARQ-372: la confirmación de Nitro sale de la configuración --------------------------------


@pytest.mark.parametrize("horas,frase", [
    ("2", "Se apaga solo a las 2 h."),
    ("1", "Se apaga solo a la 1 h."),
    ("0.5", "Se apaga solo a los 30 min."),
    ("1.5", "Se apaga solo a la 1 h 30 min."),
    ("null", "No caduca: seguirá activo hasta que lo desactives."),
])
def test_aviso_nitro_dice_la_caducidad_configurada(tmp_path, horas, frase):
    config = tmp_path / "config.json"
    config.write_text('{"nitro_horas": ' + horas + '}')
    aviso = oficina.aviso_nitro(config)
    assert frase in aviso
    assert ("No caduca" in aviso) == (horas == "null")


def test_aviso_nitro_enumera_limites_segun_la_configuracion(tmp_path):
    config = tmp_path / "config.json"
    config.write_text('{"reserva_sesion_pct": 12, "reserva_pct": 34, "max_pr_abiertos": 5, '
                      '"tope_diario": {"total": 7}, "pausa_sesion_interactiva": true}')
    ignora, vigente = oficina.aviso_nitro(config).split("Siguen vigentes:")
    for texto in ("presupuesto de ritmo", "12 %", "34 %", "descanso entre tickets y tras fallo", "con Claude, el corte por fallos seguidos", "7 tickets"):
        assert texto in ignora
    for texto in ("5 PR abiertos", "sesión interactiva", "pausa manual", "franjas", "límite real de uso",
                  "tope de gasto por ticket", "Codex", "fallos seguidos con opencode o Codex", "enfoque"):
        assert texto in vigente
    config.write_text('{"max_pr_abiertos": null, "tope_diario": {"total": null}}')
    aviso = oficina.aviso_nitro(config)
    assert "PR abiertos" not in aviso and "tickets al día" not in aviso and "interactiva" not in aviso


def test_sin_configuracion_legible_no_hay_aviso_ni_se_activa_nitro(tmp_path, monkeypatch, servidor):
    config = tmp_path / "config.json"
    config.write_text("{roto")
    monkeypatch.setattr(oficina, "CONFIG_DESPACHADOR", config)
    assert oficina.aviso_nitro() is None
    assert _post(servidor, "/nitro", '{"activo": true}')[0] == 409 and not oficina.NITRO.exists()
    oficina.cambiar_nitro(True)  # apagarlo sí se puede siempre
    assert _post(servidor, "/nitro", '{"activo": false}')[0] == 200 and not oficina.NITRO.exists()


def test_opencode_muestra_tope_agotado_sin_frenar_la_cola():
    ahora = dt.datetime(2026, 12, 19, 8, 6)
    r = [{"clave": "AA-8", "inicio": "2026-12-19T01:00:00", "coste": 0.1, "fase": "refinado"}]
    p = oficina.motor_cola.Presupuesto(tope_diario_total=1)
    cola = oficina.cola_despachador([_p("AA-1", ["talla-s", "spec-ok"])], motor="opencode",
                                     presupuesto=p, ahora=ahora, registros=r, ollama=True)
    assert cola["siguiente"] == "AA-1" and not cola["motivo"]
    assert "total (1 de 1); se libera mañana a las 00:00" in cola["tope_informativo"]
