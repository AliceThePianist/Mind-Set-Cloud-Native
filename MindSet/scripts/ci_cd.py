"""Manifiesto inmutable y actualizacion de aplicaciones de un Swarm ya operativo."""

import argparse
import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

SERVICIOS = ("ms-usuarios", "ms-diario", "ms-profesionales", "ms-citas")
REPOSITORIO = "AliceThePianist/Mind-Set-Cloud-Native"
RAMA = "refs/heads/features/ci-cd"


def contexto_autorizado(entorno):
    if (entorno.get("GITHUB_REPOSITORY") != REPOSITORIO
            or entorno.get("GITHUB_REF") != RAMA
            or entorno.get("GITHUB_ACTOR") != "AliceThePianist"
            or entorno.get("GITHUB_EVENT_NAME") not in ("push", "workflow_dispatch")):
        raise ValueError("Evento, repositorio, actor o rama no autorizados")


def validar_release(release):
    commit = release.get("commit", "")
    if release.get("version") != 1 or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Version o commit del manifiesto invalido")
    if set(release.get("imagenes", {})) != set(SERVICIOS):
        raise ValueError("El manifiesto debe contener exactamente cuatro aplicaciones")
    for servicio, referencia in release["imagenes"].items():
        prefijo = "ghcr.io/alicethepianist/mindset-" + servicio + "@sha256:"
        if not isinstance(referencia, str) or not re.fullmatch(re.escape(prefijo) + r"[0-9a-f]{64}", referencia):
            raise ValueError("Imagen o digest no autorizado")
    return release


def manifiesto(args):
    imagenes = {}
    archivos = list(args.entrada.glob("imagen-*.json"))
    if len(archivos) != 4:
        raise ValueError("Faltan resultados de publicacion o existen archivos adicionales")
    for archivo in archivos:
        dato = json.loads(archivo.read_text(encoding="utf-8"))
        if dato["commit"] != args.commit or dato["servicio"] in imagenes:
            raise ValueError("Publicaciones de commits distintos o servicio duplicado")
        imagenes[dato["servicio"]] = dato["imagen"]
    release = validar_release({"version": 1, "commit": args.commit, "imagenes": imagenes})
    args.salida.write_text(json.dumps(release, indent=2) + "\n", encoding="utf-8")
    print("Manifiesto de cuatro imagenes verificado. Commit:", args.commit)


def docker(*argumentos):
    resultado = subprocess.run(["docker", *argumentos], capture_output=True, text=True)
    if resultado.returncode:
        # inspect puede incluir variables privadas: no volcar sus salidas completas.
        raise RuntimeError("Fallo Docker en " + " ".join(argumentos[:2]))
    return resultado.stdout


def inspeccionar(*argumentos):
    return json.loads(docker(*argumentos))


def imagen_de(servicio):
    return servicio["Spec"]["TaskTemplate"]["ContainerSpec"]["Image"]


def verificar_precondiciones(servicios):
    por_nombre = {s["Spec"]["Name"]: s for s in servicios}
    if set(por_nombre) != {"mindset_" + s for s in (*SERVICIOS, "postgres")}:
        raise ValueError("Se requiere el stack MindSet completo, activado previamente")
    pg = por_nombre["mindset_postgres"]
    if pg["Spec"]["Mode"]["Replicated"]["Replicas"] != 1:
        raise ValueError("PostgreSQL debe conservar exactamente una replica")
    for servicio in servicios:
        esperado = 2 if servicio["Spec"]["Name"] == "mindset_ms-diario" else 1
        if servicio["Spec"]["Mode"]["Replicated"]["Replicas"] != esperado:
            raise ValueError("Conservar cinco servicios y seis tareas, incluidas dos replicas de Diario")
    return por_nombre


def verificar_persistencia(pg):
    montajes = pg["Spec"]["TaskTemplate"]["ContainerSpec"].get("Mounts", [])
    if not any(m.get("Type") == "volume" and m.get("Source") == "mindset_postgres_data"
               and m.get("Target") == "/var/lib/postgresql/data" for m in montajes):
        raise ValueError("PostgreSQL no utiliza el volumen persistente esperado")


def spec_conservada(servicio):
    spec = copy.deepcopy(servicio["Spec"])
    if spec["Name"] != "mindset_postgres":
        contenedor = spec["TaskTemplate"]["ContainerSpec"]
        contenedor.pop("Image", None)
        etiquetas = contenedor["Labels"] = contenedor.get("Labels") or {}
        etiquetas.pop("org.opencontainers.image.revision", None)
        spec["Labels"] = spec.get("Labels") or {}
        spec["Labels"].pop("mindset.commit", None)
    return spec


def verificar_conservacion(antes, despues):
    actuales = verificar_precondiciones(despues)
    for nombre, previo in antes.items():
        if spec_conservada(previo) != spec_conservada(actuales[nombre]):
            raise RuntimeError("Cambio ajeno a imagen/revision detectado en " + nombre)


def verificar_cluster():
    ids = docker("node", "ls", "-q").split()
    nodos = inspeccionar("node", "inspect", *ids) if ids else []
    roles = sorted(n["Spec"]["Role"] for n in nodos)
    if roles != ["manager", "worker"] or any(
            n["Status"]["State"] != "ready" or n["Spec"]["Availability"] != "active" for n in nodos):
        raise ValueError("Se requieren el manager y worker existentes, Ready y Active")
    red = inspeccionar("network", "inspect", "mindset_backend")[0]
    if red.get("Driver") != "overlay" or red.get("Scope") != "swarm":
        raise ValueError("No se encontro la red overlay mindset_backend")


def esperar_servicio(nombre, imagen, commit, limite=600, replicas_esperadas=None):
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        servicio = inspeccionar("service", "inspect", nombre)[0]
        estado = servicio.get("UpdateStatus", {}).get("State", "completed")
        if estado in ("paused", "rollback_started", "rollback_paused", "rollback_completed"):
            raise RuntimeError("Actualizacion fallida o revertida: " + nombre)
        ids = docker("service", "ps", nombre, "-q", "--no-trunc", "--filter", "desired-state=running").split()
        tareas = inspeccionar("inspect", *ids) if ids else []
        replicas = servicio["Spec"]["Mode"]["Replicated"]["Replicas"]
        if replicas_esperadas is not None and replicas != replicas_esperadas:
            raise RuntimeError("Cambio inesperado de replicas en " + nombre)
        if (estado == "completed" and imagen_de(servicio) == imagen
                and servicio["Spec"].get("Labels", {}).get("mindset.commit") == commit
                and len(tareas) == replicas
                and (nombre != "mindset_ms-diario" or replicas != 2
                     or len({t.get("NodeID") for t in tareas}) == 2)
                and all(t["Status"]["State"] == "running"
                        and t["Spec"]["ContainerSpec"]["Image"] == imagen for t in tareas)):
            return
        time.sleep(5)
    raise RuntimeError("Tiempo agotado verificando " + nombre)


def salud():
    for puerto in range(8081, 8085):
        with urllib.request.urlopen("http://127.0.0.1:" + str(puerto) + "/actuator/health", timeout=10) as respuesta:
            if json.load(respuesta).get("status") != "UP":
                raise RuntimeError("Una aplicacion no esta saludable")
    try:
        urllib.request.urlopen("http://127.0.0.1:8081/api/usuarios/mi-cuenta", timeout=10)
    except urllib.error.HTTPError as fallo:
        if fallo.code == 401:
            return
    raise RuntimeError("La comprobacion sin JWT no devolvio 401")


def desplegar(args):
    release = validar_release(json.loads(args.manifest.read_text(encoding="utf-8")))
    if not re.fullmatch(r"[0-9]+-[0-9]+", args.ejecucion):
        raise ValueError("Identificador de ejecucion invalido")
    if not json.loads(docker("info", "--format", "{{json .Swarm}}"))["ControlAvailable"]:
        raise ValueError("El despliegue requiere el manager Swarm ya configurado")
    servicios = verificar_precondiciones(inspeccionar("service", "inspect", *[
        "mindset_" + s for s in (*SERVICIOS, "postgres")]))
    verificar_persistencia(servicios["mindset_postgres"])
    verificar_cluster()
    if docker("ps", "-q", "--filter", "label=com.docker.compose.project=mindset", "--filter", "is-task=false").strip():
        raise ValueError("Compose activo: realizar primero la transicion manual a Swarm")
    pg_id = docker("ps", "-q", "--filter", "label=com.docker.swarm.service.name=mindset_postgres").split()
    if len(pg_id) != 1:
        raise ValueError("No se encontro la unica tarea PostgreSQL en este manager")
    salud()
    # Descargar/verificar todo antes de cambiar la primera tarea. Requiere paquetes GHCR accesibles.
    for imagen in release["imagenes"].values():
        docker("pull", imagen)
        etiquetas = inspeccionar("image", "inspect", imagen)[0]["Config"].get("Labels", {})
        if etiquetas.get("org.opencontainers.image.revision") != release["commit"]:
            raise ValueError("La revision OCI no coincide con el manifiesto")
    directorio = args.respaldo_dir.expanduser().resolve()
    # No guardar copias en un checkout ni dentro del directorio publico de Nginx.
    if any((p / ".git").exists() for p in (directorio, *directorio.parents)) or str(directorio).startswith("/usr/share/nginx"):
        raise ValueError("El respaldo debe quedar en un directorio privado fuera del repositorio")
    directorio.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directorio, 0o700)
    prefijo = release["commit"] + "-" + args.ejecucion
    respaldo = directorio / (prefijo + ".sql.parcial")
    if any((directorio / (prefijo + sufijo)).exists() for sufijo in
           (".sql.parcial", ".sql", "-imagenes-anteriores.json")):
        raise ValueError("Ya hay evidencia de esta ejecucion; no sobrescribir respaldos")
    with respaldo.open("xb") as archivo:
        os.chmod(respaldo, 0o600)
        resultado = subprocess.run(["docker", "exec", pg_id[0], "pg_dumpall", "-U", "postgres"],
                                   stdout=archivo, stderr=subprocess.PIPE)
    if resultado.returncode or respaldo.stat().st_size == 0:
        raise RuntimeError("Fallo el respaldo; no se actualizaron aplicaciones")
    respaldo.rename(directorio / (prefijo + ".sql"))
    anterior = {s: imagen_de(servicios["mindset_" + s]) for s in SERVICIOS}
    (directorio / (prefijo + "-imagenes-anteriores.json")).write_text(json.dumps(anterior, indent=2), encoding="utf-8")
    for nombre in SERVICIOS:
        referencia = release["imagenes"][nombre]
        docker("service", "update", "--detach=true", "--no-resolve-image", "--image", referencia,
               "--label-add", "mindset.commit=" + release["commit"],
               "--container-label-add", "org.opencontainers.image.revision=" + release["commit"],
               "mindset_" + nombre)
        replicas = servicios["mindset_" + nombre]["Spec"]["Mode"]["Replicated"]["Replicas"]
        esperar_servicio("mindset_" + nombre, referencia, release["commit"], replicas_esperadas=replicas)
        verificar_conservacion(servicios, inspeccionar("service", "inspect", *servicios))
        print("Actualizacion verificada:", nombre, referencia, flush=True)
    salud()
    verificar_cluster()
    print("DESPLIEGUE_VERIFICADO commit=" + release["commit"] + " ejecucion=" + args.ejecucion)
    print("PostgreSQL no se actualizo; pruebas funcionales publicas completas pendientes del operador.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operacion", required=True)
    generar = sub.add_parser("manifiesto")
    generar.add_argument("--entrada", type=Path, required=True)
    generar.add_argument("--salida", type=Path, required=True)
    generar.add_argument("--commit", required=True)
    generar.set_defaults(funcion=manifiesto)
    deploy = sub.add_parser("desplegar")
    deploy.add_argument("--manifest", type=Path, required=True)
    deploy.add_argument("--respaldo-dir", type=Path, required=True)
    deploy.add_argument("--ejecucion", required=True)
    deploy.set_defaults(funcion=desplegar)
    args = parser.parse_args()
    try:
        args.funcion(args)
    except (ValueError, RuntimeError, OSError, KeyError) as fallo:
        print("Error:", fallo, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
