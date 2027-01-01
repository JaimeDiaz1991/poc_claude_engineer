"""ARQ-424: snapshots sintéticos; no representan una ejecución real del Mac."""
import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import supervisor as s  # noqa: E402


def hora(minuto):
    return f"2027-01-01T10:{minuto:02d}:00+01:00"


def intervalo(a, b, **cambios):
    i = {"inicio": hora(a), "fin": hora(b), "observado": hora(a), "confirmado": True,
         "capacidad": "libre", "freno": "ninguno", "evaluacion_completa": True,
         "motores_habilitados": ["codex", "claude", "opencode"],
         "motores": {"codex": "apto", "claude": "cuota", "opencode": "incompatible"},
         "causa": "selector", "causa_confirmada": True}
    i.update(cambios)
    return i


def ventana(*intervalos, fin=10):
    return {"version": 1, "origen": "fixture", "desde": hora(0), "hasta": hora(fin),
            "intervalos": list(intervalos)}


class SupervisorTest(unittest.TestCase):
    def test_oportunidad_selector_y_relevo_sin_contar_motores_dos_veces(self):
        i = intervalo(0, 5, motores={"codex": "apto", "claude": "apto", "opencode": "cuota"})
        j = intervalo(5, 10, causa="relevo_cuota", motores={"codex": "cuota", "claude": "apto", "opencode": "incompatible"})
        entrada = ventana(i, j)
        original = copy.deepcopy(entrada)
        r = s.analizar(entrada)
        self.assertEqual(entrada, original)
        self.assertEqual(r["segundos_observados"]["evitable"], 600)
        self.assertEqual(r["por_motor_no_aditivo"]["codex"]["oportunidad_s"], 300)
        self.assertEqual(r["por_motor_no_aditivo"]["claude"]["oportunidad_s"], 600)
        self.assertEqual(r["ociosidad_pct_ventana_conocida"], 100)
        self.assertEqual(r["propuestas_id"], [])

    def test_esperas_legitimas_no_confundir_con_oportunidad(self):
        for causa in ("manual", "horario", "tope", "seguridad", "ci", "revision_humana", "publicacion"):
            with self.subTest(causa=causa):
                r = s.analizar(ventana(intervalo(0, 10, freno=causa)))
                self.assertEqual(r["segundos_observados"]["legitima"], 600)
                self.assertEqual(r["segundos_observados"]["evitable"], 0)
                self.assertIsNone(r["por_motor_no_aditivo"]["codex"]["oportunidad_s"])

    def test_todos_sin_candidato_cuota_reserva_o_sesion(self):
        for estado in ("sin_candidato", "cuota", "reserva", "incompatible", "pausa"):
            with self.subTest(estado=estado):
                r = s.analizar(ventana(intervalo(0, 10, motores=dict.fromkeys(s.MOTORES, estado))))
                self.assertEqual(r["segundos_observados"]["legitima"], 600)
                self.assertEqual(r["por_motor_no_aditivo"]["codex"]["oportunidad_s"], 0)

    def test_sesion_o_error_no_se_confunde_con_espera_normal_ni_demanda(self):
        for estado, motivo in (("sesion", "motor_sesion"), ("error", "motor_error")):
            with self.subTest(estado=estado):
                motores = {"codex": estado, "claude": "cuota", "opencode": "incompatible"}
                r = s.analizar(ventana(intervalo(0, 10, motores=motores)))
                self.assertEqual(r["segundos_observados"]["bloqueada"], 600)
                self.assertEqual(r["motivos_s"][f"bloqueada:{motivo}"], 600)
                self.assertEqual(r["segundos_observados"]["evitable"], 0)
                self.assertEqual(r["segundos_observados"]["legitima"], 0)

    def test_desconocido_no_es_cero_ni_motor_disponible(self):
        for cambios in ({"confirmado": False}, {"observado": None}, {"capacidad": "desconocida"},
                        {"freno": "desconocido"}, {"evaluacion_completa": False},
                        {"motores_habilitados": None}, {"motores": {"codex": "apto"}},
                        {"motores": dict.fromkeys(s.MOTORES, "desconocido")}):
            with self.subTest(cambios=cambios):
                r = s.analizar(ventana(intervalo(0, 10, **cambios)))
                self.assertEqual(r["segundos_observados"]["desconocida"], 600)
                self.assertIsNone(r["ociosidad_pct_ventana_conocida"])
                self.assertIsNone(r["por_motor_no_aditivo"]["codex"]["oportunidad_s"])

    def test_caducidad_y_huecos(self):
        r = s.analizar(ventana(intervalo(3, 5), intervalo(6, 9, observado=hora(0)), fin=15))
        self.assertEqual(r["segundos_observados"]["evitable"], 300)
        self.assertEqual(r["segundos_observados"]["desconocida"], 600)
        r = s.analizar(ventana(intervalo(5, 12, observado=hora(0)), fin=12))
        self.assertEqual(r["cobertura_s"], 0)
        self.assertEqual(r["motivos_s"]["desconocida:evidencia_caducada"], 420)

    def test_ocupacion_real_no_se_cuenta_como_ocio(self):
        r = s.analizar(ventana(intervalo(0, 4, capacidad="ocupada", motor_efectivo="codex"),
                               intervalo(4, 10, capacidad="ocupada")))
        self.assertEqual(r["segundos_observados"]["ocupada"], 600)
        self.assertEqual(r["por_motor_no_aditivo"]["codex"]["actividad_atribuida_s"], 240)
        self.assertEqual(r["actividad_sin_motor_s"], 360)
        self.assertEqual(r["segundos_observados"]["evitable"], 0)

    def test_checkpoint_recurrente_es_una_propuesta_no_una_ejecucion(self):
        r = s.analizar(ventana(intervalo(0, 2, causa="checkpoint"), intervalo(2, 4, causa="checkpoint"),
                               intervalo(4, 6, capacidad="ocupada"), intervalo(6, 10, causa="checkpoint")))
        self.assertEqual(len(r["propuestas_id"]), 1)
        h = r["propuestas_id"][0]
        self.assertEqual((h["causa"], h["episodios"], h["segundos"]), ("checkpoint", 2, 480))
        self.assertEqual(h["accion"], "proponer_poc_no_ejecutar")

    def test_una_causa_no_confirmada_no_crea_incidente_ni_encargo(self):
        r = s.analizar(ventana(intervalo(0, 10, causa_confirmada=False)))
        self.assertEqual(r["motivos_s"]["evitable:desconocida"], 600)
        self.assertEqual(r["hallazgos"], [])

    def test_modo_fijo_no_inventa_motor_alternativo(self):
        r = s.analizar(ventana(intervalo(0, 10, motores_habilitados=["codex"], motores={"codex": "cuota"})))
        self.assertEqual(r["segundos_observados"]["legitima"], 600)
        self.assertIsNone(r["por_motor_no_aditivo"]["claude"]["oportunidad_s"])

    def test_solapamiento_orden_fechas_sin_zona_y_tipo_invalidos(self):
        for v in (ventana(intervalo(0, 6), intervalo(5, 10)), ventana(intervalo(4, 7), intervalo(0, 2)),
                  ventana(intervalo(0, 10, inicio="2027-01-01T10:00:00")),
                  ventana(intervalo(0, 10, confirmado="true")),
                  ventana(intervalo(0, 10, motores_habilitados=["codex", "codex"]))):
            with self.subTest(v=v), self.assertRaises(ValueError):
                s.analizar(v)

    def test_cli_solo_stdout_y_error_saneado(self):
        cli = [sys.executable, str(Path(s.__file__))]
        ok = subprocess.run(cli, input=json.dumps(ventana(intervalo(0, 10))), text=True, capture_output=True)
        self.assertEqual(ok.returncode, 0)
        self.assertEqual(json.loads(ok.stdout)["modo"], "observacion_offline")
        mal = subprocess.run(cli, input='{"secreto":"valor-privado","secreto":"duplicado"}', text=True, capture_output=True)
        self.assertEqual(mal.returncode, 2)
        self.assertNotIn("valor-privado", mal.stderr)
        self.assertEqual(mal.stdout, "")


if __name__ == "__main__":
    unittest.main()
