import copy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from lambda_function import lambda_handler


class LambdaCitasTest(unittest.TestCase):
    def setUp(self):
        self.evento = json.loads(Path(__file__).with_name("evento-sqs-ejemplo.json").read_text(encoding="utf-8"))
        self.contexto = SimpleNamespace(aws_request_id="invocacion-local")

    def test_evento_valido_registra_ids_y_no_confirma_citas(self):
        with self.assertLogs("lambda_function", level="INFO") as captura:
            respuesta = lambda_handler(self.evento, self.contexto)
        self.assertEqual({"batchItemFailures": []}, respuesta)
        registro = json.loads(captura.records[0].getMessage())
        self.assertEqual("EVENTO_RECIBIDO", registro["resultado"])
        self.assertEqual("cita-solicitada-31", registro["eventoId"])
        self.assertEqual(31, registro["solicitudId"])
        self.assertEqual("mensaje-local-31", registro["mensajeSqsId"])
        self.assertEqual("invocacion-local", registro["invocacionId"])
        self.assertNotIn("estado", registro)

    def test_un_mensaje_malo_no_reintenta_los_validos_del_lote(self):
        invalido = copy.deepcopy(self.evento["Records"][0])
        invalido.update(messageId="mensaje-malo", body="esto no es JSON")
        self.evento["Records"].append(invalido)
        with self.assertLogs("lambda_function", level="INFO") as captura:
            respuesta = lambda_handler(self.evento, self.contexto)
        self.assertEqual({"batchItemFailures": [{"itemIdentifier": "mensaje-malo"}]}, respuesta)
        self.assertEqual(2, len(captura.records))
        self.assertNotIn("esto no es JSON", " ".join(captura.output))

    def test_contrato_invalido_devuelve_el_id_para_reintentar(self):
        cambios = [
            {"version": 2}, {"version": True}, {"tipo": "OTRO_EVENTO"},
            {"eventoId": ""}, {"solicitudId": 0}, {"solicitudId": True},
            {"ocurridoEn": None},
        ]
        for cambio in cambios:
            with self.subTest(cambio=cambio):
                evento = copy.deepcopy(self.evento)
                cuerpo = json.loads(evento["Records"][0]["body"])
                cuerpo.update(cambio)
                evento["Records"][0]["body"] = json.dumps(cuerpo)
                with self.assertLogs("lambda_function", level="ERROR"):
                    respuesta = lambda_handler(evento, self.contexto)
                self.assertEqual([{"itemIdentifier": "mensaje-local-31"}], respuesta["batchItemFailures"])

    def test_no_imprime_campos_adicionales_del_mensaje(self):
        cuerpo = json.loads(self.evento["Records"][0]["body"])
        cuerpo["comentario"] = "contenido-privado-simulado"
        self.evento["Records"][0]["body"] = json.dumps(cuerpo)
        with self.assertLogs("lambda_function", level="INFO") as captura:
            lambda_handler(self.evento, self.contexto)
        self.assertNotIn("contenido-privado-simulado", " ".join(captura.output))

    def test_reentrega_solo_repite_el_log_sin_efectos_de_negocio(self):
        duplicado = copy.deepcopy(self.evento["Records"][0])
        duplicado["messageId"] = "mensaje-reentregado"
        self.evento["Records"].append(duplicado)
        with self.assertLogs("lambda_function", level="INFO") as captura:
            respuesta = lambda_handler(self.evento, self.contexto)
        self.assertEqual([], respuesta["batchItemFailures"])
        self.assertEqual(["cita-solicitada-31"] * 2,
                         [json.loads(r.getMessage())["eventoId"] for r in captura.records])

    def test_sin_message_id_falla_toda_la_invocacion(self):
        del self.evento["Records"][0]["messageId"]
        with self.assertRaises(ValueError):
            lambda_handler(self.evento, self.contexto)

    def test_evento_de_consola_sin_records_no_aparenta_exito(self):
        for evento in ({}, {"Records": []}, {"Records": "incorrecto"}):
            with self.subTest(evento=evento), self.assertRaises(ValueError):
                lambda_handler(evento, self.contexto)

    def test_origen_distinto_de_sqs_no_se_acepta(self):
        self.evento["Records"][0]["eventSource"] = "aws:sns"
        with self.assertLogs("lambda_function", level="ERROR"):
            respuesta = lambda_handler(self.evento, self.contexto)
        self.assertEqual([{"itemIdentifier": "mensaje-local-31"}], respuesta["batchItemFailures"])


if __name__ == "__main__":
    unittest.main()
