"""Contratos del plan/configuracion cloud. Todas las llamadas AWS son simuladas."""

import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cloud_existente as cloud
import pipeline_aws

CUENTA = "123456789012"
ROL = "arn:aws:iam::" + CUENTA + ":role/LabRole"
FUNCION = "arn:aws:lambda:us-east-1:" + CUENTA + ":function:mindset-citas-eventos"
ORIGEN = "arn:aws:sqs:us-east-1:" + CUENTA + ":mindset-citas-eventos"
ENTORNO = {"GITHUB_REPOSITORY": "AliceThePianist/Mind-Set-Cloud-Native", "GITHUB_REF": "refs/heads/features/ci-cd",
           "GITHUB_ACTOR": "AliceThePianist", "GITHUB_EVENT_NAME": "push", "AWS_REGION": "us-east-1"}


def configuracion():
    # Endpoints de prueba conocidos del codigo; no representan las nueve rutas reales de AWS.
    keys = ["POST /api/usuarios/registro", "POST /api/usuarios/login", "GET /api/usuarios/mi-cuenta",
            "POST /api/diario/registros", "GET /api/diario/registros", "GET /api/diario/registros/resumen-7-dias",
            "GET /api/profesionales", "POST /api/citas/solicitudes", "GET /api/citas/solicitudes"]
    return {"manager_instance_id": "i-0123456789abcdef0", "sqs": {"origen": "mindset-citas-eventos", "dlq": "mindset-citas-eventos-dlq", "permitir_crear": False},
            "lambda": {"nombre": "mindset-citas-eventos", "rol_arn": ROL, "runtime": "python3.14", "permitir_crear": False, "activar_consumidor": False},
            "gateway": {"api_id": "api123", "stage": "$default", "configurar": False,
                        "rutas": [{"route_key": key, "integration_id": "r" + str(i), "uri": "http://203.0.113.1" + key.split(" ")[1]} for i, key in enumerate(keys)]}}


def respuesta(servicio, operacion, *args, **kwargs):
    if (servicio, operacion) == ("sts", "get-caller-identity"):
        return {"Account": CUENTA}
    if (servicio, operacion) == ("ec2", "describe-instances"):
        return {"Reservations": [{"Instances": [{"State": {"Name": "running"}, "PublicIpAddress": "203.0.113.1"}]}]}
    if operacion == "get-api":
        return {"ProtocolType": "HTTP"}
    if operacion == "get-stage":
        return {"AutoDeploy": True}
    if operacion == "get-routes":
        return {"Items": [{"RouteKey": r["route_key"], "Target": "integrations/" + r["integration_id"]} for r in configuracion()["gateway"]["rutas"]]}
    if operacion == "get-integration":
        ruta = next(r for r in configuracion()["gateway"]["rutas"] if r["integration_id"] == args[-1])
        return {"IntegrationType": "HTTP_PROXY", "IntegrationUri": ruta["uri"]}
    if operacion == "get-queue-url":
        return {"QueueUrl": "https://sqs.us-east-1.amazonaws.com/" + CUENTA + "/" + args[-1]}
    if operacion == "get-queue-attributes":
        nombre = args[1].rsplit("/", 1)[1]
        return {"Attributes": {"QueueArn": "arn:aws:sqs:us-east-1:" + CUENTA + ":" + nombre, "MessageRetentionPeriod": "1209600"}}
    if operacion == "get-function-configuration":
        return {"Role": ROL, "RevisionId": "revision-prueba", "PackageType": "Zip"}
    if operacion == "list-event-source-mappings":
        return {"EventSourceMappings": [{"FunctionArn": FUNCION, "UUID": "uuid-prueba", "State": "Enabled"}]}
    if operacion == "describe-log-groups":
        return {"logGroups": [{"logGroupName": "/aws/lambda/mindset-citas-eventos"}]}
    return {}


class CloudExistenteTest(unittest.TestCase):
    def setUp(self):
        salida = patch("sys.stdout", new_callable=io.StringIO)
        salida.start()
        self.addCleanup(salida.stop)
        entorno = patch.dict(os.environ, ENTORNO, clear=True)
        entorno.start()
        self.addCleanup(entorno.stop)

    def estado(self, cfg=None):
        with patch.object(cloud, "aws", side_effect=respuesta):
            return cloud.plan(cfg or configuracion())

    def test_plan_solo_consulta_sin_mutaciones(self):
        with patch.object(cloud, "aws", side_effect=respuesta) as aws:
            cloud.plan(cloud.validar_config(configuracion()))
        self.assertTrue(all(c.args[1].startswith(("get-", "list-", "describe-")) for c in aws.call_args_list))

    def test_aplicar_sin_confirmacion_no_consulta_aws(self):
        with patch.object(cloud, "aws") as aws, self.assertRaises(ValueError):
            cloud.ejecutar(argparse.Namespace(modo="aplicar", confirmacion="NO"))
        aws.assert_not_called()

    def test_pr_no_accede_a_aws(self):
        with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request"}), patch.object(cloud, "aws") as aws, self.assertRaises(ValueError):
            cloud.ejecutar(argparse.Namespace(modo="plan", confirmacion=""))
        aws.assert_not_called()

    def test_access_denied_nunca_se_interpreta_como_recurso_ausente(self):
        with patch.object(cloud, "aws", side_effect=cloud.AwsError("sqs", "get-queue-url", "AccessDenied")), self.assertRaises(cloud.AwsError):
            cloud.ausente("sqs", "get-queue-url", {"QueueDoesNotExist"}, "--queue-name", "mindset-prueba")

    def test_error_aws_solo_expone_codigo_sin_stderr_privado(self):
        error = subprocess.CompletedProcess([], 1, "", "An error occurred (AccessDenied) when calling; dato-privado")
        with patch.object(pipeline_aws.subprocess, "run", return_value=error), self.assertRaises(pipeline_aws.AwsError) as fallo:
            pipeline_aws.aws("sqs", "get-queue-url")
        self.assertEqual("AccessDenied", fallo.exception.codigo)
        self.assertNotIn("dato-privado", str(fallo.exception))

    def test_no_permite_rutas_internas_o_default(self):
        for key in ("ANY /{proxy+}", "$default", "POST /interno/citas", "GET /api/usuarios/../interno"):
            cfg = configuracion()
            cfg["gateway"]["rutas"][0]["route_key"] = key
            with self.assertRaises(ValueError):
                cloud.validar_config(cfg)

    def test_requiere_rutas_reales_y_autorizaciones_booleanas(self):
        cfg = configuracion()
        cfg["gateway"]["rutas"].clear()
        with self.assertRaises(ValueError):
            cloud.validar_config(cfg)
        cfg = configuracion()
        cfg["sqs"]["permitir_crear"] = "false"
        with self.assertRaises(ValueError):
            cloud.validar_config(cfg)

    def test_destino_ajeno_al_manager_bloquea_plan(self):
        cfg = configuracion()
        cfg["gateway"]["rutas"][0]["uri"] = "http://otro.example/api/usuarios/registro"
        with patch.object(cloud, "aws", side_effect=respuesta), self.assertRaises(ValueError):
            cloud.plan(cfg)

    def test_denegacion_gateway_se_informa_sin_intentar_recrear_api(self):
        def denegar(servicio, operacion, *args, **kwargs):
            if servicio == "apigatewayv2":
                raise cloud.AwsError(servicio, operacion, "AccessDeniedException")
            return respuesta(servicio, operacion, *args, **kwargs)
        with patch.object(cloud, "aws", side_effect=denegar) as aws, self.assertRaises(cloud.AwsError):
            cloud.plan(configuracion())
        self.assertFalse(any(c.args[1].startswith(("create-", "update-", "delete-")) for c in aws.call_args_list))

    def test_ningun_recurso_existente_se_recrea_o_elimina(self):
        estado = self.estado()
        with patch.object(cloud, "aws", side_effect=respuesta) as aws:
            cloud.aplicar(configuracion(), estado)
        self.assertFalse(any(c.args[1].startswith(("create-", "delete-", "purge-")) for c in aws.call_args_list))
        self.assertFalse(any(c.args[0] in ("ec2", "apigatewayv2") for c in aws.call_args_list))

    def test_no_acorta_retencion_de_mensajes_existentes(self):
        estado = self.estado()
        with patch.object(cloud, "aws", side_effect=respuesta) as aws:
            cloud.aplicar(configuracion(), estado)
        cambios = [json.loads(c.args[-1]) for c in aws.call_args_list if c.args[1] == "set-queue-attributes"]
        self.assertTrue(all(int(c.get("MessageRetentionPeriod", "1209600")) >= 1209600 for c in cambios))
        redrive = next(c["RedrivePolicy"] for c in cambios if "RedrivePolicy" in c)
        self.assertEqual("5", json.loads(redrive)["maxReceiveCount"])

    def test_recurso_ausente_sin_autorizacion_no_hace_mutaciones(self):
        estado = self.estado()
        estado["colas"]["origen"]["url"] = None
        with patch.object(cloud, "aws") as aws, self.assertRaises(ValueError):
            cloud.aplicar(configuracion(), estado)
        aws.assert_not_called()

    def test_trigger_existente_no_se_desactiva_por_el_default(self):
        with patch.object(cloud, "aws", side_effect=respuesta) as aws:
            cloud.aplicar(configuracion(), self.estado())
        cambio = next(c.kwargs["payload"] for c in aws.call_args_list if c.args[1] == "update-event-source-mapping")
        self.assertNotIn("Enabled", cambio)
        self.assertEqual(["ReportBatchItemFailures"], cambio["FunctionResponseTypes"])

    def test_recursos_ausentes_se_crean_solo_con_autorizacion_y_trigger_apagado(self):
        estado = self.estado()
        for cola in estado["colas"].values():
            cola["url"] = None
            cola["atributos"] = {}
        estado.update(funcion=None, mappings=[], grupo_existe=False)
        cfg = configuracion()
        cfg["sqs"]["permitir_crear"] = True
        cfg["lambda"]["permitir_crear"] = True
        def crear(servicio, operacion, *args, **kwargs):
            if operacion == "create-queue":
                return {"QueueUrl": "https://sqs.us-east-1.amazonaws.com/" + CUENTA + "/" + args[1]}
            if operacion == "create-function":
                self.assertTrue(args[1].startswith("fileb://"))
                with zipfile.ZipFile(args[1][8:]) as paquete:
                    self.assertEqual(["lambda_function.py"], paquete.namelist())
            return {}
        with patch.object(cloud, "aws", side_effect=crear) as aws, patch.object(cloud.time, "sleep"):
            cloud.aplicar(cfg, estado)
        operaciones = [c.args[1] for c in aws.call_args_list]
        self.assertEqual(2, operaciones.count("create-queue"))
        self.assertEqual(1, operaciones.count("create-function"))
        trigger = next(c.kwargs["payload"] for c in aws.call_args_list if c.args[1] == "create-event-source-mapping")
        self.assertFalse(trigger["Enabled"])
        self.assertFalse(any(o.startswith(("delete-", "purge-")) for o in operaciones))

    def test_activacion_del_consumidor_requiere_el_booleano_explicito(self):
        cfg = configuracion()
        cfg["lambda"]["activar_consumidor"] = True
        estado = self.estado()
        estado["mappings"][0]["State"] = "Disabled"
        with patch.object(cloud, "aws", side_effect=respuesta) as aws:
            cloud.aplicar(cfg, estado)
        trigger = next(c.kwargs["payload"] for c in aws.call_args_list if c.args[1] == "update-event-source-mapping")
        self.assertTrue(trigger["Enabled"])

    def test_gateway_solo_actualiza_integraciones_distintas_si_se_autoriza(self):
        estado = self.estado()
        cfg = configuracion()
        cfg["gateway"]["configurar"] = True
        estado["integraciones"]["r0"]["actual"] = "http://203.0.113.2/api/usuarios/registro"
        with patch.object(cloud, "aws", side_effect=respuesta) as aws:
            cloud.aplicar(cfg, estado)
        cambios = [c for c in aws.call_args_list if c.args[0] == "apigatewayv2"]
        self.assertEqual(1, len(cambios))
        self.assertEqual("update-integration", cambios[0].args[1])

    def test_consumidor_ajeno_se_rechaza(self):
        def ajeno(servicio, operacion, *args, **kwargs):
            if operacion == "list-event-source-mappings":
                return {"EventSourceMappings": [{"FunctionArn": "otra-funcion"}]}
            return respuesta(servicio, operacion, *args, **kwargs)
        with patch.object(cloud, "aws", side_effect=ajeno), self.assertRaises(ValueError):
            cloud.plan(configuracion())

    def test_paquete_lambda_solo_contiene_handler_sin_secretos(self):
        with zipfile.ZipFile(io.BytesIO(cloud.paquete_lambda())) as paquete:
            self.assertEqual(["lambda_function.py"], paquete.namelist())
            self.assertIn(b"EVENTO_RECIBIDO", paquete.read("lambda_function.py"))
        self.assertEqual(cloud.paquete_lambda(), cloud.paquete_lambda())


if __name__ == "__main__":
    unittest.main()
