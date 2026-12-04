"""Preservacion del Swarm existente y configuracion cloud sin acceso a AWS."""

import argparse
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ci_cd as cd
from test_ci_cd import servicios, release, AUTORIZADO, SHA


def stack():
    datos = servicios()
    for dato in datos:
        c = dato["Spec"]["TaskTemplate"]["ContainerSpec"]
        c.update(Env=["DATO_PRIVADO=fixture"], Mounts=[])
    datos[-1]["Spec"]["TaskTemplate"]["ContainerSpec"]["Mounts"] = [{
        "Type": "volume", "Source": "mindset_postgres_data", "Target": "/var/lib/postgresql/data"}]
    return datos


class PreservacionSwarmTest(unittest.TestCase):
    def test_acepta_cinco_servicios_seis_tareas_y_volumen_existente(self):
        datos = stack()
        self.assertEqual(5, len(cd.verificar_precondiciones(datos)))
        cd.verificar_persistencia(datos[-1])

    def test_no_acepta_diario_reducido_a_una_replica(self):
        datos = stack()
        datos[1]["Spec"]["Mode"]["Replicated"]["Replicas"] = 1
        with self.assertRaises(ValueError):
            cd.verificar_precondiciones(datos)

    def test_rechaza_volumen_distinto_sin_intentar_crearlo(self):
        dato = stack()[-1]
        dato["Spec"]["TaskTemplate"]["ContainerSpec"]["Mounts"][0]["Source"] = "otro"
        with self.assertRaises(ValueError):
            cd.verificar_persistencia(dato)

    def test_solo_imagenes_y_revisiones_pueden_cambiar(self):
        datos = stack()
        antes = cd.verificar_precondiciones(datos)
        despues = copy.deepcopy(datos)
        for dato in despues[:-1]:
            dato["Spec"]["Labels"] = {"mindset.commit": SHA}
            c = dato["Spec"]["TaskTemplate"]["ContainerSpec"]
            c.update(Image="imagen-nueva", Labels={"org.opencontainers.image.revision": SHA})
        cd.verificar_conservacion(antes, despues)
        self.assertEqual("imagen-anterior", datos[0]["Spec"]["TaskTemplate"]["ContainerSpec"]["Image"])

    def test_cambio_de_entorno_o_postgres_aborta(self):
        for indice, campo in ((0, "Env"), (4, "Image")):
            datos = stack()
            otros = copy.deepcopy(datos)
            otros[indice]["Spec"]["TaskTemplate"]["ContainerSpec"][campo] = "cambiado"
            with self.assertRaises(RuntimeError):
                cd.verificar_conservacion(cd.verificar_precondiciones(datos), otros)

    def test_rollback_no_puede_presentarse_como_release_exitoso(self):
        with patch.object(cd, "inspeccionar", return_value=[{"UpdateStatus": {"State": "rollback_completed"}}]), self.assertRaises(RuntimeError):
            cd.esperar_servicio("mindset_ms-citas", "nueva", SHA)

    def test_cambio_concurrente_de_replicas_no_es_exito(self):
        dato = stack()[1]
        dato["Spec"]["Mode"]["Replicated"]["Replicas"] = 1
        with patch.object(cd, "inspeccionar", return_value=[dato]), patch.object(cd, "docker", return_value=""), self.assertRaises(RuntimeError):
            cd.esperar_servicio("mindset_ms-diario", "nueva", SHA, replicas_esperadas=2)

    def test_diario_exige_dos_tareas_en_nodos_distintos(self):
        dato = stack()[1]
        dato["Spec"]["Labels"] = {"mindset.commit": SHA}
        tareas = [{"NodeID": n, "Status": {"State": "running"}, "Spec": {"ContainerSpec": {"Image": "imagen-anterior"}}} for n in ("manager", "worker")]
        with patch.object(cd, "inspeccionar", side_effect=[[dato], tareas]), patch.object(cd, "docker", return_value="t1 t2"):
            cd.esperar_servicio("mindset_ms-diario", "imagen-anterior", SHA, replicas_esperadas=2)

    def test_cluster_de_dos_nodos_y_overlay_se_valida_sin_mutaciones(self):
        nodos = [{"Spec": {"Role": rol, "Availability": "active"}, "Status": {"State": "ready"}} for rol in ("manager", "worker")]
        with patch.object(cd, "docker", return_value="a b") as docker, patch.object(cd, "inspeccionar", side_effect=[nodos, [{"Driver": "overlay", "Scope": "swarm"}]]):
            cd.verificar_cluster()
        docker.assert_called_once_with("node", "ls", "-q")

    def test_worker_no_ready_bloquea_actualizacion(self):
        nodos = [{"Spec": {"Role": "manager", "Availability": "active"}, "Status": {"State": "ready"}}]
        with patch.object(cd, "docker", return_value="a"), patch.object(cd, "inspeccionar", return_value=nodos), self.assertRaises(ValueError):
            cd.verificar_cluster()

    def test_etiquetas_ausentes_o_nulas_son_equivalentes(self):
        original = stack()[0]
        original["Spec"]["Labels"] = None
        original["Spec"]["TaskTemplate"]["ContainerSpec"]["Labels"] = None
        nuevo = copy.deepcopy(original)
        nuevo["Spec"]["Labels"] = {"mindset.commit": SHA}
        nuevo["Spec"]["TaskTemplate"]["ContainerSpec"]["Labels"] = {"org.opencontainers.image.revision": SHA}
        self.assertEqual(cd.spec_conservada(original), cd.spec_conservada(nuevo))


class DespliegueSimuladoTest(unittest.TestCase):
    def simular(self, carpeta, fallo_respaldo=False, fallo_servicio=False,
                etiquetas_compose=False, compose_independiente=False):
        datos = stack()
        if etiquetas_compose:
            for dato in datos:
                dato['Spec']['TaskTemplate']['ContainerSpec']['Labels'] = {'com.docker.compose.project': 'mindset'}
        estado = {s['Spec']['Name']: s for s in datos}
        cambios = []
        def docker(*args):
            if args[0] == 'info': return '{"ControlAvailable": true}'
            if args[0] == 'ps':
                if 'label=com.docker.compose.project=mindset' in args:
                    encontrados = list(estado) if etiquetas_compose and 'is-task=false' not in args else []
                    if compose_independiente: encontrados.append('compose-postgres-independiente')
                    return '\n'.join(encontrados)
                return 'pg-container'
            if args[:2] == ('service', 'update'):
                nombre = args[-1]
                self.assertNotEqual('mindset_postgres', nombre)
                cambios.append(nombre)
                spec = estado[nombre]['Spec']
                spec['TaskTemplate']['ContainerSpec']['Image'] = args[args.index('--image')+1]
                spec['TaskTemplate']['ContainerSpec'].setdefault('Labels', {}).update({'org.opencontainers.image.revision': SHA})
                spec['Labels'] = {'mindset.commit': SHA}
            return ''
        def inspect(*args):
            if args[:2] == ('service', 'inspect'): return copy.deepcopy([estado[n] for n in args[2:]])
            if args[:2] == ('image', 'inspect'): return [{'Config': {'Labels': {'org.opencontainers.image.revision': SHA}}}]
            raise AssertionError(args)
        def respaldo(*args, **kwargs):
            if not fallo_respaldo: kwargs['stdout'].write(b'-- respaldo ficticio de prueba\n')
            return SimpleNamespace(returncode=1 if fallo_respaldo else 0)
        ruta = Path(carpeta)
        manifest = ruta/'release.json'
        manifest.write_text(json.dumps(release()), encoding='utf-8')
        salida = io.StringIO()
        with patch.object(cd,'docker',side_effect=docker), patch.object(cd,'inspeccionar',side_effect=inspect), \
                patch.object(cd,'verificar_cluster'), patch.object(cd,'salud'), \
                patch.object(cd.subprocess,'run',side_effect=respaldo) as ejecutar_respaldo, \
                patch.object(cd,'esperar_servicio',side_effect=RuntimeError('rollback simulado') if fallo_servicio else None), \
                patch('sys.stdout',salida):
            args = argparse.Namespace(manifest=manifest, respaldo_dir=ruta/'privado', ejecucion='12-1')
            if compose_independiente:
                with self.assertRaisesRegex(ValueError, 'Compose activo'): cd.desplegar(args)
                ejecutar_respaldo.assert_not_called()
                self.assertNotIn('DESPLIEGUE_VERIFICADO', salida.getvalue())
            elif fallo_respaldo or fallo_servicio:
                with self.assertRaises(RuntimeError): cd.desplegar(args)
                self.assertNotIn('DESPLIEGUE_VERIFICADO', salida.getvalue())
            else: cd.desplegar(args)
        return estado, cambios, ruta/'privado'

    def test_tareas_swarm_con_etiquetas_compose_permiten_actualizar_y_respaldar(self):
        with tempfile.TemporaryDirectory() as carpeta:
            estado, cambios, privado = self.simular(carpeta, etiquetas_compose=True)
            self.assertEqual(4, len(cambios))
            self.assertEqual(2, estado['mindset_ms-diario']['Spec']['Mode']['Replicated']['Replicas'])
            self.assertEqual('imagen-anterior', cd.imagen_de(estado['mindset_postgres']))
            self.assertTrue(all(s['Spec']['TaskTemplate']['ContainerSpec']['Labels']['com.docker.compose.project'] == 'mindset'
                                for s in estado.values()))
            self.assertEqual(1, len(list(privado.glob('*.sql'))))

    def test_compose_independiente_bloquea_antes_de_respaldar_o_actualizar(self):
        with tempfile.TemporaryDirectory() as carpeta:
            _, cambios, privado = self.simular(carpeta, compose_independiente=True)
            self.assertEqual([], cambios)
            self.assertFalse(privado.exists())

    def test_compose_independiente_tambien_bloquea_junto_a_tareas_swarm(self):
        with tempfile.TemporaryDirectory() as carpeta:
            _, cambios, privado = self.simular(carpeta, etiquetas_compose=True, compose_independiente=True)
            self.assertEqual([], cambios)
            self.assertFalse(privado.exists())

    def test_despliegue_conserva_dos_replicas_postgres_entorno_y_respaldo(self):
        with tempfile.TemporaryDirectory() as carpeta:
            estado, cambios, privado = self.simular(carpeta)
            self.assertEqual(4,len(cambios))
            self.assertEqual(2,estado['mindset_ms-diario']['Spec']['Mode']['Replicated']['Replicas'])
            self.assertEqual('imagen-anterior',cd.imagen_de(estado['mindset_postgres']))
            self.assertEqual(['DATO_PRIVADO=fixture'],estado['mindset_ms-citas']['Spec']['TaskTemplate']['ContainerSpec']['Env'])
            self.assertEqual(1,len(list(privado.glob('*.sql'))))
            snapshot = next(privado.glob('*.json')).read_text(encoding='utf-8')
            self.assertNotIn('DATO_PRIVADO',snapshot)

    def test_fallo_de_respaldo_impide_cambiar_cualquier_aplicacion(self):
        with tempfile.TemporaryDirectory() as carpeta:
            _, cambios, _ = self.simular(carpeta,fallo_respaldo=True)
            self.assertEqual([],cambios)

    def test_fallo_o_rollback_no_actualiza_los_servicios_restantes(self):
        with tempfile.TemporaryDirectory() as carpeta:
            _, cambios, privado = self.simular(carpeta,fallo_servicio=True)
            self.assertEqual(['mindset_ms-usuarios'],cambios)
            self.assertEqual(1,len(list(privado.glob('*.sql'))))


if __name__ == "__main__":
    unittest.main()
