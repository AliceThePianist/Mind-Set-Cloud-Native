"""Preservacion del Swarm existente y configuracion cloud sin acceso a AWS."""

import argparse
import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ci_cd as cd
import cloud_existente as cloud
import pipeline_aws
from test_ci_cd import servicios, release, AUTORIZADO, SHA
from test_cloud_existente import configuracion, respuesta, ENTORNO


class RecursosExistentesTest(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, ENTORNO, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.salida = patch("sys.stdout", new_callable=io.StringIO)
        self.salida.start()
        self.addCleanup(self.salida.stop)

    def estado(self, cfg=None):
        with patch.object(cloud, "aws", side_effect=respuesta):
            return cloud.plan(cfg or configuracion())

    def test_solo_existentes_nunca_crea_loggroup_ni_trigger_ausente(self):
        cfg = configuracion()
        cfg["solo_existentes"] = True
        for campo in ("grupo_existe", "mappings", "funcion"):
            estado = self.estado()
            estado[campo] = None
            with patch.object(cloud, "aws") as aws, self.assertRaises(ValueError):
                cloud.aplicar(cfg, estado)
            aws.assert_not_called()

    def test_rechaza_creaciones_en_manifiesto_de_recursos_existentes(self):
        cfg = configuracion()
        cfg.update(solo_existentes=True)
        cfg["sqs"]["permitir_crear"] = True
        with self.assertRaises(ValueError):
            cloud.validar_config(cfg)

    def test_cuenta_incorrecta_no_modifica_recursos(self):
        cfg = configuracion()
        cfg["cuenta_aws"] = "999999999999"
        with patch.object(cloud, "aws", side_effect=respuesta) as aws, self.assertRaises(ValueError):
            cloud.plan(cfg)
        self.assertEqual(1, aws.call_count)

    def test_trigger_distinto_del_uuid_aprobado_se_rechaza(self):
        cfg = configuracion()
        cfg["lambda"]["mapping_uuid"] = "otro"
        with patch.object(cloud, "aws", side_effect=respuesta), self.assertRaises(ValueError):
            cloud.plan(cfg)

    def test_no_se_cambian_runtime_timeout_memoria_rol_ni_entorno_lambda(self):
        cfg = configuracion()
        cfg["lambda"].update(mapping_uuid="uuid-prueba", conservar_habilitado=True)
        estado = self.estado(cfg)
        estado["funcion"].update(Runtime="python3.12", Timeout=60, MemorySize=256, Environment={"Variables": {"PRIVADO": "fixture"}})
        with patch.object(cloud, "aws", side_effect=respuesta) as aws:
            cloud.aplicar(cfg, estado)
        self.assertNotIn("update-function-configuration", [c.args[1] for c in aws.call_args_list])
        cola = next(json.loads(c.args[-1]) for c in aws.call_args_list if c.args[1] == "set-queue-attributes" and "VisibilityTimeout" in c.args[-1])
        self.assertGreaterEqual(int(cola["VisibilityTimeout"]), 360)

    def test_codigo_lambda_identico_no_se_vuelve_a_publicar(self):
        estado = self.estado()
        estado["funcion"]["CodeSha256"] = base64.b64encode(hashlib.sha256(cloud.paquete_lambda()).digest()).decode("ascii")
        with patch.object(cloud, "aws", side_effect=respuesta) as aws:
            cloud.aplicar(configuracion(), estado)
        self.assertNotIn("update-function-code", [c.args[1] for c in aws.call_args_list])

    def test_worker_manual_no_se_presenta_como_aprovisionado(self):
        with patch.dict(os.environ, {**AUTORIZADO, "WORKER_EXISTENTE_ID": "i-0123456789abcdef0"}), patch.object(pipeline_aws, "aws", side_effect=respuesta) as aws:
            pipeline_aws.aprovisionar(argparse.Namespace(modo="plan", confirmacion=""))
        self.assertEqual(["describe-instances"], [c.args[1] for c in aws.call_args_list])

    def test_huella_distinta_entre_plan_y_aplicar_bloquea_aws(self):
        with patch.dict(os.environ, {"MINDSET_CLOUD_CONFIG": json.dumps(configuracion()), "PLAN_CONFIG_SHA256": "otra"}), patch.object(cloud, "aws") as aws, self.assertRaises(ValueError):
            cloud.ejecutar(argparse.Namespace(modo="aplicar", confirmacion=cloud.CONFIRMACION))
        aws.assert_not_called()

    def test_validacion_local_no_requiere_identidad_aws(self):
        with patch.dict(os.environ, {"MINDSET_CLOUD_CONFIG": json.dumps(configuracion())}, clear=True), patch.object(cloud, "aws") as aws:
            cloud.ejecutar(argparse.Namespace(modo="validar", confirmacion=""))
        aws.assert_not_called()

    def test_credenciales_expiradas_no_provocan_creacion_alternativa(self):
        with patch.object(cloud, "aws", side_effect=cloud.AwsError("sqs", "get-queue-url", "ExpiredToken")), self.assertRaises(cloud.AwsError):
            cloud.ausente("sqs", "get-queue-url", {"QueueDoesNotExist"})

    def test_manager_worker_manuales_se_consultan_sin_aprovisionar(self):
        cfg = configuracion()
        cfg.update(worker_instance_id="i-11111111111111111", vpc_id="vpc-prueba", manager_ipv4="203.0.113.1", solo_existentes=True)
        def consultar(servicio, operacion, *args, **kwargs):
            if operacion == "describe-instances":
                return {"Reservations": [{"Instances": [{"InstanceId": args[-1], "VpcId": "vpc-prueba", "PublicIpAddress": "203.0.113.1", "State": {"Name": "running"}}]}]}
            return respuesta(servicio, operacion, *args, **kwargs)
        with patch.object(cloud, "aws", side_effect=consultar) as aws:
            cloud.plan(cfg)
        self.assertEqual(2, sum(c.args[1] == "describe-instances" for c in aws.call_args_list))
        self.assertFalse(any(c.args[1].startswith(("create-", "run-", "update-", "set-")) for c in aws.call_args_list))

    def test_estado_correcto_no_necesita_mutaciones(self):
        estado = self.estado()
        for cola in estado["colas"].values():
            cola["atributos"]["SqsManagedSseEnabled"] = "true"
        estado["colas"]["origen"]["atributos"].update(VisibilityTimeout="180", ReceiveMessageWaitTimeSeconds="20",
            RedrivePolicy=json.dumps({"maxReceiveCount": "5", "deadLetterTargetArn": estado["colas"]["dlq"]["arn"]}, separators=(",", ":")))
        estado["funcion"]["CodeSha256"] = base64.b64encode(hashlib.sha256(cloud.paquete_lambda()).digest()).decode("ascii")
        estado["mappings"][0].update(BatchSize=10, MaximumBatchingWindowInSeconds=0, FunctionResponseTypes=["ReportBatchItemFailures"])
        with patch.object(cloud, "aws") as aws:
            cloud.aplicar(configuracion(), estado)
        aws.assert_not_called()


if __name__ == "__main__":
    unittest.main()
