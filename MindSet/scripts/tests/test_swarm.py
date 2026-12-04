import argparse
import base64
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

RUTA = Path(__file__).resolve().parents[1] / "swarm.py"
spec = importlib.util.spec_from_file_location("swarm_mindset", RUTA)
swarm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(swarm)


class OperacionesSwarmTest(unittest.TestCase):
    def test_etiquetas_mutables_o_invalidas_se_rechazan(self):
        for tag in ("latest", "local", "../otro", "imagen:tag", ""):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                swarm.validar_tag(tag)

    def test_archivos_dentro_del_repo_se_rechazan(self):
        with self.assertRaises(ValueError):
            swarm.fuera_del_repo(swarm.ROOT / "imagenes.tar")

    def test_hash_incorrecto_no_carga_imagenes(self):
        with tempfile.TemporaryDirectory() as carpeta:
            archivo = Path(carpeta) / "imagenes.tar"
            archivo.write_bytes(b"archivo de prueba")
            Path(str(archivo) + ".json").write_text(json.dumps({
                "version": 1, "tag": "swarm-prueba", "sha256": "incorrecto",
                "imagenes": {r: "id-local" for r in swarm.referencias("swarm-prueba")},
            }), encoding="utf-8")
            with patch.object(swarm, "ejecutar") as ejecutar, self.assertRaises(ValueError):
                swarm.cargar(argparse.Namespace(archivo=archivo))
            ejecutar.assert_not_called()

    def test_no_sobrescribe_un_archivo_de_imagenes_existente(self):
        with tempfile.TemporaryDirectory() as carpeta:
            archivo = Path(carpeta) / "imagenes.tar"
            archivo.write_bytes(b"conservar")
            with patch.object(swarm, "ejecutar") as ejecutar, self.assertRaises(ValueError):
                swarm.imagenes(argparse.Namespace(tag="swarm-prueba", archivo=archivo, sin_construir=True))
            ejecutar.assert_not_called()
            self.assertEqual(b"conservar", archivo.read_bytes())

    def test_sqs_activo_sin_url_se_rechaza(self):
        config = {"services": {
            "ms-citas": {"environment": {"JWT_SECRET": "jwt-local", "INTERNAL_API_KEY": "interna-local",
                "SQS_HABILITADO": "true", "AWS_REGION": "us-east-1", "SQS_QUEUE_URL": ""}},
            "postgres": {"environment": {"POSTGRES_PASSWORD": "solo-prueba"}},
        }}
        with patch.object(swarm, "ejecutar", return_value=json.dumps(config)), self.assertRaises(ValueError):
            swarm.entorno_stack("swarm-prueba", "volumen-prueba", 1)

    def test_entorno_conserva_configuracion_sin_ejecutar_archivo_env(self):
        config = {"services": {
            "ms-citas": {"environment": {"JWT_SECRET": "jwt-local", "INTERNAL_API_KEY": "interna-local",
                "SQS_HABILITADO": "false", "AWS_SESSION_TOKEN": "sesion-simulada"}},
            "postgres": {"environment": {"POSTGRES_PASSWORD": "clave-con-$literal"}},
        }}
        with patch.object(swarm, "ejecutar", return_value=json.dumps(config)):
            entorno = swarm.entorno_stack("swarm-prueba", "volumen-prueba", 2)
        self.assertEqual("clave-con-$literal", entorno["POSTGRES_PASSWORD"])
        self.assertEqual("sesion-simulada", entorno["AWS_SESSION_TOKEN"])
        self.assertEqual("2", entorno["DIARIO_REPLICAS"])

    def test_desplegar_sin_respaldo_no_consulta_docker(self):
        with patch.object(swarm, "comprobar") as comprobar, self.assertRaises(ValueError):
            swarm.desplegar(argparse.Namespace(respaldo=None))
        comprobar.assert_not_called()

    def test_un_worker_no_puede_desplegar(self):
        with patch.object(swarm, "entorno_stack", return_value={}), \
                patch.object(swarm, "ejecutar", return_value=json.dumps({"ControlAvailable": False})), \
                self.assertRaises(ValueError):
            swarm.comprobar(argparse.Namespace(tag="swarm-prueba", volumen="volumen-prueba", diario_replicas=1))

    def test_compose_activo_impide_iniciar_otro_postgres(self):
        with tempfile.TemporaryDirectory() as carpeta:
            respaldo = Path(carpeta) / "respaldo.sql"
            respaldo.write_text("respaldo de prueba", encoding="utf-8")
            with patch.object(swarm, "comprobar", return_value={}), \
                    patch.object(swarm, "ejecutar", return_value="compose-pg-activo\n") as ejecutar, \
                    self.assertRaises(ValueError):
                swarm.desplegar(argparse.Namespace(respaldo=respaldo))
            self.assertEqual(1, ejecutar.call_count)

    def test_otro_escritor_del_volumen_impide_desplegar(self):
        with tempfile.TemporaryDirectory() as carpeta:
            respaldo = Path(carpeta) / "respaldo.sql"
            respaldo.write_text("respaldo de prueba", encoding="utf-8")
            otro = {"Config": {"Labels": {}}, "Mounts": [{"Name": "volumen-prueba", "RW": True}]}
            with patch.object(swarm, "comprobar", return_value={}), \
                    patch.object(swarm, "ejecutar", side_effect=["", "otro-postgres\n"]) as ejecutar, \
                    patch.object(swarm, "docker_json", return_value=[otro]), self.assertRaises(ValueError):
                swarm.desplegar(argparse.Namespace(respaldo=respaldo, volumen="volumen-prueba"))
            self.assertEqual(2, ejecutar.call_count)

    def test_tareas_swarm_con_etiquetas_compose_no_ocultan_un_compose_independiente(self):
        for independiente in (False, True):
            with self.subTest(compose_independiente=independiente), tempfile.TemporaryDirectory() as carpeta:
                respaldo = Path(carpeta) / 'respaldo.sql'
                respaldo.write_text('respaldo ficticio', encoding='utf-8')
                postgres = {'Config': {'Labels': {'com.docker.compose.project': 'mindset',
                    'com.docker.swarm.service.name': 'mindset_postgres'}},
                    'Mounts': [{'Name': 'volumen-prueba', 'RW': True}]}
                def ejecutar(comando, entorno=None):
                    if comando[:2] == ['docker', 'ps']:
                        if 'label=com.docker.compose.project=mindset' in comando:
                            encontrados = [] if 'is-task=false' in comando else ['swarm-pg', 'swarm-diario']
                            if independiente: encontrados.append('compose-pg-independiente')
                            return '\n'.join(encontrados)
                        return 'swarm-pg'
                    return ''
                with patch.object(swarm, 'comprobar', return_value={}), \
                        patch.object(swarm, 'ejecutar', side_effect=ejecutar) as comandos, \
                        patch.object(swarm, 'docker_json', return_value=[postgres]) as inspeccionar, \
                        patch('builtins.print'):
                    args = argparse.Namespace(respaldo=respaldo, volumen='volumen-prueba')
                    if independiente:
                        with self.assertRaisesRegex(ValueError, 'Detener primero el Compose'):
                            swarm.desplegar(args)
                        inspeccionar.assert_not_called()
                    else:
                        swarm.desplegar(args)
                        inspeccionar.assert_called_once_with('inspect', 'swarm-pg')
                    despliegues = [c for c in comandos.call_args_list if c.args[0][:3] == ['docker', 'stack', 'deploy']]
                    self.assertEqual(0 if independiente else 1, len(despliegues))


class ArchivoStackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        entorno = os.environ.copy()
        entorno.update(JWT_SECRET=base64.b64encode(b"x" * 32).decode(),
                       INTERNAL_API_KEY="x" * 32, POSTGRES_PASSWORD="solo-prueba",
                       SWARM_IMAGE_TAG="swarm-prueba", DIARIO_REPLICAS="2", SQS_HABILITADO="false",
                       POSTGRES_SWARM_VOLUME="volumen-prueba", AWS_REGION="", SQS_QUEUE_URL="",
                       AWS_ACCESS_KEY_ID="", AWS_SECRET_ACCESS_KEY="", AWS_SESSION_TOKEN="")
        with tempfile.NamedTemporaryFile(mode="w", delete=False) as temporal:
            env_vacio = Path(temporal.name)
        try:
            salida = subprocess.run(["docker", "compose", "--env-file", str(env_vacio),
                "-f", str(swarm.ROOT / "swarm.yaml"), "config", "--format", "json"],
                env=entorno, capture_output=True, text=True, check=True)
            cls.config = json.loads(salida.stdout)
            subprocess.run(["docker", "stack", "config", "-c", str(swarm.ROOT / "swarm.yaml")],
                           env=entorno, capture_output=True, text=True, check=True)
        finally:
            env_vacio.unlink()

    def test_stack_no_depende_de_build_o_depends_on(self):
        self.assertEqual(5, len(self.config["services"]))
        for servicio in self.config["services"].values():
            self.assertNotIn("build", servicio)
            self.assertNotIn("depends_on", servicio)

    def test_postgres_unico_fijado_al_manager_sin_puerto_publico(self):
        pg = self.config["services"]["postgres"]
        self.assertEqual(1, pg["deploy"]["replicas"])
        self.assertIn("node.role==manager", [c.replace(" ", "") for c in pg["deploy"]["placement"]["constraints"]])
        self.assertIn("node.labels.mindset.datos==true", [c.replace(" ", "") for c in pg["deploy"]["placement"]["constraints"]])
        self.assertNotIn("ports", pg)
        self.assertTrue(self.config["volumes"]["postgres_data"]["external"])
        self.assertEqual("volumen-prueba", self.config["volumes"]["postgres_data"]["name"])
        self.assertEqual("stop-first", pg["deploy"]["update_config"]["order"])

    def test_diario_dos_replicas_en_nodos_distintos_con_base_compartida(self):
        diario = self.config["services"]["ms-diario"]
        self.assertEqual(2, diario["deploy"]["replicas"])
        self.assertEqual(1, diario["deploy"]["placement"]["max_replicas_per_node"])
        self.assertIn("postgres:5432/diario_emocional_db", diario["environment"]["SPRING_DATASOURCE_URL"])
        self.assertEqual("overlay", self.config["networks"]["backend"]["driver"])

    def test_citas_conserva_sqs_solo_en_manager(self):
        citas = self.config["services"]["ms-citas"]
        self.assertIn("node.role==manager", [c.replace(" ", "") for c in citas["deploy"]["placement"]["constraints"]])
        for clave in swarm.AWS:
            self.assertIn(clave, citas["environment"])
        for nombre in ("ms-usuarios", "ms-diario", "ms-profesionales"):
            self.assertNotIn("AWS_SECRET_ACCESS_KEY", self.config["services"][nombre]["environment"])

    def test_puertos_ingress_y_jwt_compartido(self):
        for puerto, nombre in enumerate(swarm.SERVICIOS, 8081):
            servicio = self.config["services"][nombre]
            self.assertEqual(puerto, servicio["ports"][0]["target"])
            self.assertEqual("ingress", servicio["ports"][0]["mode"])
            self.assertEqual(self.config["services"]["ms-citas"]["environment"]["JWT_SECRET"],
                             servicio["environment"]["JWT_SECRET"])


if __name__ == "__main__":
    unittest.main()
