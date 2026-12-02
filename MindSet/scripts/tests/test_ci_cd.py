import argparse
import copy
import importlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
cd = importlib.import_module("ci_cd")
cloud = importlib.import_module("pipeline_aws")
SHA = "a" * 40
AUTORIZADO = {"GITHUB_REPOSITORY": cd.REPOSITORIO, "GITHUB_REF": cd.RAMA,
              "GITHUB_ACTOR": "AliceThePianist", "GITHUB_EVENT_NAME": "push"}


def release():
    return {"version": 1, "commit": SHA, "imagenes": {
        s: "ghcr.io/alicethepianist/mindset-" + s + "@sha256:" + str(i) * 64
        for i, s in enumerate(cd.SERVICIOS, 1)}}


def servicios():
    return [{"Spec": {"Name": "mindset_" + s, "Mode": {"Replicated": {"Replicas": 2 if s == "ms-diario" else 1}},
                      "TaskTemplate": {"ContainerSpec": {"Image": "imagen-anterior"}}}}
            for s in (*cd.SERVICIOS, "postgres")]


class AutorizacionTest(unittest.TestCase):
    def test_contexto_explicito_del_propietario_es_valido(self):
        cd.contexto_autorizado(AUTORIZADO)

    def test_pr_fork_otro_actor_o_rama_se_rechazan(self):
        for clave, valor in (("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_EVENT_NAME", "pull_request_target"),
                             ("GITHUB_REPOSITORY", "otro/fork"), ("GITHUB_REF", "refs/heads/otra"),
                             ("GITHUB_ACTOR", "otro-usuario")):
            with self.subTest(clave=clave), self.assertRaises(ValueError):
                cd.contexto_autorizado({**AUTORIZADO, clave: valor})


class ManifiestoTest(unittest.TestCase):
    def test_cuatro_imagenes_por_digest_y_sha_completo(self):
        self.assertEqual(release(), cd.validar_release(release()))

    def test_tag_mutable_y_registro_ajeno_se_rechazan(self):
        for referencia in ("ghcr.io/alicethepianist/mindset-ms-citas:latest",
                           "otro-registro/ms-citas@sha256:" + "a" * 64):
            dato = release()
            dato["imagenes"]["ms-citas"] = referencia
            with self.subTest(referencia=referencia), self.assertRaises(ValueError):
                cd.validar_release(dato)

    def test_no_se_aceptan_versiones_incompletas_o_postgres(self):
        for cambiar in (lambda d: d["imagenes"].pop("ms-citas"),
                        lambda d: d["imagenes"].update(postgres="postgres:17"),
                        lambda d: d.update(commit="sha-corto")):
            dato = release()
            cambiar(dato)
            with self.assertRaises(ValueError):
                cd.validar_release(dato)

    def test_no_mezcla_artefactos_de_commits_distintos(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta)
            for s, imagen in release()["imagenes"].items():
                (ruta / ("imagen-" + s + ".json")).write_text(json.dumps({
                    "servicio": s, "imagen": imagen, "commit": "b" * 40 if s == "ms-citas" else SHA}), encoding="utf-8")
            with self.assertRaises(ValueError):
                cd.manifiesto(argparse.Namespace(entrada=ruta, salida=ruta / "release.json", commit=SHA))


class VerificacionDeployTest(unittest.TestCase):
    def test_no_permite_postgres_replicado(self):
        datos = servicios()
        datos[-1]["Spec"]["Mode"]["Replicated"]["Replicas"] = 2
        with self.assertRaises(ValueError):
            cd.verificar_precondiciones(datos)

    def test_stack_incompleto_no_se_instala_automaticamente(self):
        with self.assertRaises(ValueError):
            cd.verificar_precondiciones(servicios()[:-1])

    def test_servicio_revertido_nunca_se_reporta_como_desplegado(self):
        dato = {"UpdateStatus": {"State": "rollback_completed"}}
        with patch.object(cd, "inspeccionar", return_value=[dato]), self.assertRaises(RuntimeError):
            cd.esperar_servicio("mindset_ms-citas", "imagen-nueva", SHA)

    def test_una_tarea_con_imagen_anterior_no_acredita_actualizacion(self):
        dato = servicios()[0]
        dato["Spec"]["TaskTemplate"]["ContainerSpec"]["Image"] = "imagen-nueva"
        dato["Spec"]["Labels"] = {"mindset.commit": SHA}
        tarea = {"Status": {"State": "running"}, "Spec": {"ContainerSpec": {"Image": "imagen-anterior"}}}
        with patch.object(cd, "inspeccionar", side_effect=[[dato], [tarea]]), \
                patch.object(cd, "docker", return_value="tarea"), \
                patch.object(cd.time, "monotonic", side_effect=[0, 0, 601]), \
                patch.object(cd.time, "sleep"), self.assertRaises(RuntimeError):
            cd.esperar_servicio("mindset_ms-usuarios", "imagen-nueva", SHA)

    def test_digest_y_tareas_correctos_acreditan_actualizacion(self):
        dato = servicios()[0]
        dato["Spec"]["TaskTemplate"]["ContainerSpec"]["Image"] = "imagen-nueva"
        dato["Spec"]["Labels"] = {"mindset.commit": SHA}
        tarea = {"Status": {"State": "running"}, "Spec": {"ContainerSpec": {"Image": "imagen-nueva"}}}
        with patch.object(cd, "inspeccionar", side_effect=[[dato], [tarea]]), \
                patch.object(cd, "docker", return_value="tarea"):
            cd.esperar_servicio("mindset_ms-usuarios", "imagen-nueva", SHA)

    def test_una_sola_tarea_no_acredita_dos_replicas(self):
        dato = servicios()[1]
        dato["Spec"]["Mode"]["Replicated"]["Replicas"] = 2
        dato["Spec"]["TaskTemplate"]["ContainerSpec"]["Image"] = "imagen-nueva"
        dato["Spec"]["Labels"] = {"mindset.commit": SHA}
        tarea = {"Status": {"State": "running"}, "Spec": {"ContainerSpec": {"Image": "imagen-nueva"}}}
        with patch.object(cd, "inspeccionar", side_effect=[[dato], [tarea]]), \
                patch.object(cd, "docker", return_value="tarea"), \
                patch.object(cd.time, "monotonic", side_effect=[0, 0, 601]), \
                patch.object(cd.time, "sleep"), self.assertRaises(RuntimeError):
            cd.esperar_servicio("mindset_ms-diario", "imagen-nueva", SHA)


class AprovisionamientoTest(unittest.TestCase):
    def setUp(self):
        captura = patch("sys.stdout", new_callable=io.StringIO)
        self.salida = captura.start()
        self.addCleanup(captura.stop)
        self.entorno = {**AUTORIZADO, "WORKER_PROVISION_ID": "worker-ep3-prueba"}
        self.solicitud = {"InstanceType": "t3.medium", "ClientToken": "mindset-worker-worker-ep3-prueba"}

    def parametros(self):
        return {**self.entorno, "WORKER_AMI_ID": "ami-0123456789abcdef0", "WORKER_SUBNET_ID": "subnet-0123456789abcdef0",
                "WORKER_SECURITY_GROUP_IDS": "sg-0123456789abcdef0", "WORKER_KEY_NAME": "clave-prueba"}

    def respuestas(self):
        return [{"Images": [{"Architecture": "x86_64", "State": "available", "Name": "al2023-ami-prueba",
                              "RootDeviceName": "/dev/xvda"}]}, {"Subnets": [{"VpcId": "vpc-prueba"}]},
                {"SecurityGroups": [{"VpcId": "vpc-prueba"}]}]

    def test_solicitud_worker_limita_creacion_y_conserva_volumen(self):
        with patch.dict(os.environ, self.parametros(), clear=True), patch.object(cloud, "aws", side_effect=self.respuestas()):
            solicitud = cloud.solicitud_worker()
        self.assertEqual(1, solicitud["MinCount"])
        self.assertEqual(1, solicitud["MaxCount"])
        self.assertTrue(solicitud["DisableApiTermination"])
        self.assertFalse(solicitud["BlockDeviceMappings"][0]["Ebs"]["DeleteOnTermination"])
        self.assertTrue(solicitud["BlockDeviceMappings"][0]["Ebs"]["Encrypted"])
        self.assertEqual("required", solicitud["MetadataOptions"]["HttpTokens"])
        self.assertEqual("mindset-worker-worker-ep3-prueba", solicitud["ClientToken"])

    def test_ami_arm_o_distinta_de_amazon_linux_se_rechaza(self):
        for cambio in ({"Architecture": "arm64"}, {"Name": "ubuntu-prueba"}):
            respuestas = self.respuestas()
            respuestas[0]["Images"][0].update(cambio)
            with patch.dict(os.environ, self.parametros(), clear=True), \
                    patch.object(cloud, "aws", side_effect=respuestas), self.assertRaises(ValueError):
                cloud.solicitud_worker()

    def test_grupos_de_otra_vpc_se_rechazan(self):
        respuestas = self.respuestas()
        respuestas[2]["SecurityGroups"][0]["VpcId"] = "vpc-otra"
        with patch.dict(os.environ, self.parametros(), clear=True), \
                patch.object(cloud, "aws", side_effect=respuestas), self.assertRaises(ValueError):
            cloud.solicitud_worker()

    def test_plan_no_invoca_run_instances(self):
        with patch.dict(os.environ, self.entorno, clear=True), \
                patch.object(cloud, "solicitud_worker", return_value=self.solicitud), \
                patch.object(cloud, "aws", return_value={"Reservations": []}) as aws:
            cloud.aprovisionar(argparse.Namespace(modo="plan", confirmacion=""))
        self.assertTrue(all(c.args[1] != "run-instances" for c in aws.call_args_list))

    def test_sin_confirmacion_no_hay_llamadas_aws(self):
        with patch.dict(os.environ, self.entorno, clear=True), patch.object(cloud, "aws") as aws, self.assertRaises(ValueError):
            cloud.aprovisionar(argparse.Namespace(modo="aplicar", confirmacion="NO"))
        aws.assert_not_called()

    def test_un_worker_existente_no_se_duplica(self):
        respuesta = {"Reservations": [{"Instances": [{"InstanceId": "i-0123456789abcdef0", "State": {"Name": "running"}}]}]}
        with patch.dict(os.environ, self.entorno, clear=True), \
                patch.object(cloud, "solicitud_worker", return_value=self.solicitud), \
                patch.object(cloud, "aws", return_value=respuesta) as aws:
            cloud.aprovisionar(argparse.Namespace(modo="aplicar", confirmacion="APROVISIONAR_WORKER_MINDSET"))
        self.assertEqual(1, aws.call_count)

    def test_varios_workers_no_se_ocultan_como_un_exito(self):
        instancia = {"InstanceId": "i-0123456789abcdef0", "State": {"Name": "running"}}
        with patch.dict(os.environ, self.entorno, clear=True), \
                patch.object(cloud, "solicitud_worker", return_value=self.solicitud), \
                patch.object(cloud, "aws", return_value={"Reservations": [{"Instances": [instancia, instancia]}]}), \
                self.assertRaises(ValueError):
            cloud.aprovisionar(argparse.Namespace(modo="aplicar", confirmacion="APROVISIONAR_WORKER_MINDSET"))

    def test_aplicar_crea_una_vez_y_espera_los_checks(self):
        with patch.dict(os.environ, self.entorno, clear=True), \
                patch.object(cloud, "solicitud_worker", return_value=copy.deepcopy(self.solicitud)), \
                patch.object(cloud, "aws", side_effect=[{"Reservations": []},
                    {"Instances": [{"InstanceId": "i-0123456789abcdef0"}]}, {}]) as aws:
            cloud.aprovisionar(argparse.Namespace(modo="aplicar", confirmacion="APROVISIONAR_WORKER_MINDSET"))
        self.assertEqual("run-instances", aws.call_args_list[1].args[1])
        self.assertEqual("wait", aws.call_args_list[2].args[1])
        self.assertIn("UserData", aws.call_args_list[1].kwargs["payload"])
        self.assertTrue(aws.call_args_list[1].kwargs["payload"]["UserData"].startswith("#!/bin/bash"))

    def test_una_pr_no_puede_abrir_ssh(self):
        with patch.dict(os.environ, {**AUTORIZADO, "GITHUB_EVENT_NAME": "pull_request"}, clear=True), \
                patch.object(cloud, "aws") as aws, self.assertRaises(ValueError):
            cloud.abrir_ssh()
        aws.assert_not_called()

    def test_no_se_revocan_reglas_con_id_invalido(self):
        with patch.dict(os.environ, {**AUTORIZADO, "SSH_SECURITY_GROUP_ID": "sg-0123456789abcdef0", "REGLA_ID": "*"}, clear=True), \
                patch.object(cloud, "aws") as aws, self.assertRaises(ValueError):
            cloud.cerrar_ssh()
        aws.assert_not_called()

    def test_host_distinto_del_manager_no_abre_ssh(self):
        env = {**AUTORIZADO, "MANAGER_INSTANCE_ID": "i-0123456789abcdef0", "SSH_SECURITY_GROUP_ID": "sg-0123456789abcdef0",
               "EC2_HOST": "203.0.113.2"}
        respuesta = {"Reservations": [{"Instances": [{"State": {"Name": "running"}, "PublicIpAddress": "203.0.113.1"}]}]}
        with patch.dict(os.environ, env, clear=True), patch.object(cloud, "aws", return_value=respuesta) as aws, \
                self.assertRaises(ValueError):
            cloud.abrir_ssh()
        self.assertEqual(1, aws.call_count)

    def test_ssh_solo_abre_puerto_22_para_un_32(self):
        with tempfile.TemporaryDirectory() as carpeta:
            salida = Path(carpeta) / "output"
            env = {**AUTORIZADO, "MANAGER_INSTANCE_ID": "i-0123456789abcdef0", "SSH_SECURITY_GROUP_ID": "sg-0123456789abcdef0",
                   "EC2_HOST": "203.0.113.1", "GITHUB_RUN_ID": "1", "GITHUB_OUTPUT": str(salida)}
            instancia = {"Reservations": [{"Instances": [{"State": {"Name": "running"}, "PublicIpAddress": "203.0.113.1",
                           "SecurityGroups": [{"GroupId": "sg-0123456789abcdef0"}]}]}]}
            with patch.dict(os.environ, env, clear=True), \
                    patch.object(cloud, "aws", side_effect=[instancia, {"SecurityGroupRules": [{"SecurityGroupRuleId": "sgr-0123456789abcdef0"}]}]) as aws, \
                    patch.object(cloud.urllib.request, "urlopen", return_value=io.BytesIO(b"8.8.8.8\n")):
                cloud.abrir_ssh()
            permisos = json.loads(aws.call_args_list[1].args[-1])
            self.assertEqual(22, permisos[0]["FromPort"])
            self.assertEqual(22, permisos[0]["ToPort"])
            self.assertEqual("8.8.8.8/32", permisos[0]["IpRanges"][0]["CidrIp"])
            self.assertIn("regla_id=sgr-0123456789abcdef0", salida.read_text())

    def test_cerrar_ssh_revoca_solo_la_regla_creada(self):
        env = {**AUTORIZADO, "SSH_SECURITY_GROUP_ID": "sg-0123456789abcdef0", "REGLA_ID": "sgr-0123456789abcdef0"}
        with patch.dict(os.environ, env, clear=True), patch.object(cloud, "aws") as aws:
            cloud.cerrar_ssh()
        aws.assert_called_once_with("ec2", "revoke-security-group-ingress", "--group-id", "sg-0123456789abcdef0",
                                    "--security-group-rule-ids", "sgr-0123456789abcdef0")


if __name__ == "__main__":
    unittest.main()
