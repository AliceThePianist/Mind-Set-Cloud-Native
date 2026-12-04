"""Operaciones manuales Swarm. Python 3.9+, biblioteca estandar; nunca ejecuta .env."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
SERVICIOS = ("ms-usuarios", "ms-diario", "ms-profesionales", "ms-citas")
AWS = ("SQS_HABILITADO", "AWS_REGION", "SQS_QUEUE_URL", "AWS_ACCESS_KEY_ID",
       "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "PROCESAMIENTO_LOCAL_HABILITADO")


def ejecutar(argumentos, entorno=None):
    resultado = subprocess.run(argumentos, env=entorno, capture_output=True, text=True)
    if resultado.returncode:
        # No volcar stdout/stderr de renderizados: pueden contener secretos resueltos.
        raise RuntimeError("Fallo en " + " ".join(argumentos[:3]) + "; revisar el entorno en privado")
    return resultado.stdout


def docker_json(*argumentos):
    return json.loads(ejecutar(["docker", *argumentos]))


def validar_tag(tag):
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", tag) or tag in ("latest", "local"):
        raise ValueError("Usar una etiqueta de version, por ejemplo swarm-<commit>")
    return tag


def referencias(tag):
    validar_tag(tag)
    return ["mindset/" + nombre + ":" + tag for nombre in (*SERVICIOS, "postgres")]


def sha256(archivo):
    resumen = hashlib.sha256()
    with archivo.open("rb") as entrada:
        for bloque in iter(lambda: entrada.read(1024 * 1024), b""):
            resumen.update(bloque)
    return resumen.hexdigest()


def fuera_del_repo(archivo):
    archivo = archivo.resolve()
    if archivo.is_relative_to(ROOT.parent):
        raise ValueError("Guardar imagenes y respaldos fuera del repositorio")
    return archivo


def imagenes(args):
    validar_tag(args.tag)
    archivo = fuera_del_repo(args.archivo)
    manifiesto = Path(str(archivo) + ".json")
    if archivo.exists() or manifiesto.exists():
        raise ValueError("El archivo de salida ya existe; elegir otro nombre sin sobrescribirlo")
    if not archivo.parent.is_dir():
        raise ValueError("Crear primero el directorio privado de salida")
    if not args.sin_construir:
        ejecutar(["docker", "compose", "--project-directory", str(ROOT), "-f",
                  str(ROOT / "compose.yaml"), "--parallel", "1", "build", *SERVICIOS])
    origenes = ["mindset/" + s + ":local" for s in SERVICIOS] + ["postgres:17"]
    ids = {}
    for origen, destino in zip(origenes, referencias(args.tag)):
        imagen = docker_json("image", "inspect", origen)[0]
        if imagen["Os"] != "linux" or imagen["Architecture"] != "amd64":
            raise ValueError("Este ejercicio utiliza imagenes Linux amd64 en ambos nodos")
        ejecutar(["docker", "image", "tag", origen, destino])
        ids[destino] = imagen["Id"]
    ejecutar(["docker", "image", "save", "--output", str(archivo), *ids])
    manifiesto.write_text(json.dumps({"version": 1, "tag": args.tag,
                                     "sha256": sha256(archivo), "imagenes": ids}, indent=2) + "\n",
                          encoding="utf-8")
    print("Imagenes exportadas con SHA-256 y manifiesto:", archivo)


def cargar(args):
    archivo = args.archivo.resolve()
    manifiesto = json.loads(Path(str(archivo) + ".json").read_text(encoding="utf-8"))
    if manifiesto.get("version") != 1 or set(manifiesto["imagenes"]) != set(referencias(manifiesto["tag"])):
        raise ValueError("Manifiesto de imagenes no reconocido")
    if sha256(archivo) != manifiesto["sha256"]:
        raise ValueError("El SHA-256 del archivo no coincide; no se cargaron imagenes")
    ejecutar(["docker", "image", "load", "--input", str(archivo)])
    for nombre, esperado in manifiesto["imagenes"].items():
        if docker_json("image", "inspect", nombre)[0]["Id"] != esperado:
            raise ValueError("La imagen cargada no coincide con el manifiesto: " + nombre)
    print("Cinco imagenes cargadas y verificadas. Etiqueta:", manifiesto["tag"])


def entorno_stack(tag, volumen, replicas):
    validar_tag(tag)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", volumen):
        raise ValueError("Nombre de volumen invalido")
    # Compose interpreta .env como datos; no se usa source, eval ni export de sus lineas.
    compose = json.loads(ejecutar(["docker", "compose", "--project-directory", str(ROOT),
                                  "-f", str(ROOT / "compose.yaml"), "config", "--format", "json"]))
    citas = compose["services"]["ms-citas"]["environment"]
    postgres = compose["services"]["postgres"]["environment"]
    entorno = os.environ.copy()
    entorno.update({"JWT_SECRET": citas["JWT_SECRET"],
                    "INTERNAL_API_KEY": citas["INTERNAL_API_KEY"],
                    "POSTGRES_PASSWORD": postgres["POSTGRES_PASSWORD"],
                    "SWARM_IMAGE_TAG": tag, "POSTGRES_SWARM_VOLUME": volumen,
                    "DIARIO_REPLICAS": str(replicas)})
    for clave in AWS:
        entorno[clave] = str(citas.get(clave, ""))
    if entorno["SQS_HABILITADO"].lower() == "true" and not all(
            entorno[clave].strip() for clave in ("AWS_REGION", "SQS_QUEUE_URL")):
        raise ValueError("SQS habilitado requiere AWS_REGION y SQS_QUEUE_URL")
    return entorno


def comprobar(args):
    entorno = entorno_stack(args.tag, args.volumen, args.diario_replicas)
    swarm = json.loads(ejecutar(["docker", "info", "--format", "{{json .Swarm}} "]))
    if not swarm.get("ControlAvailable"):
        raise ValueError("Ejecutar desde el manager del cluster, no desde un worker")
    nodos_ids = ejecutar(["docker", "node", "ls", "-q"]).split()
    nodos = docker_json("node", "inspect", *nodos_ids)
    preparados = [n for n in nodos if n["Status"]["State"] == "ready"
                  and n["Spec"]["Availability"] == "active"]
    if not any(n["Spec"]["Role"] == "worker" for n in preparados):
        raise ValueError("Se necesita al menos un worker Ready y Active")
    datos = [n for n in nodos if n["Spec"].get("Labels", {}).get("mindset.datos") == "true"]
    if len(datos) != 1 or datos[0]["ID"] != swarm["NodeID"] or datos[0] not in preparados:
        raise ValueError("Solo este manager debe tener mindset.datos=true y estar Ready/Active")
    # inspect no crea un volumen ausente; evita inicializar otra base por error.
    volumen = docker_json("volume", "inspect", args.volumen)[0]
    if volumen["Driver"] != "local":
        raise ValueError("Esta configuracion espera el volumen local existente de PostgreSQL")
    for nombre in referencias(args.tag):
        docker_json("image", "inspect", nombre)
    ejecutar(["docker", "run", "--rm", "--network", "none", "--read-only",
              "--mount", "type=volume,source=" + args.volumen +
              ",target=/var/lib/postgresql/data,readonly", "--entrypoint", "sh",
              "mindset/postgres:" + args.tag, "-c",
              'test "$(cat /var/lib/postgresql/data/PG_VERSION)" = 17 && test -d /var/lib/postgresql/data/base'])
    ejecutar(["docker", "stack", "config", "-c", str(ROOT / "swarm.yaml")], entorno)
    print("Validacion correcta: manager/worker, volumen PostgreSQL 17 existente e imagenes locales.")
    print("No se imprimieron secretos. Confirmar tambien la carga de imagenes en el worker.")
    return entorno


def desplegar(args):
    if not args.respaldo or not fuera_del_repo(args.respaldo).is_file() or args.respaldo.stat().st_size == 0:
        raise ValueError("Indicar --respaldo con un respaldo previo no vacio, fuera del repositorio")
    entorno = comprobar(args)
    activos = ejecutar(["docker", "ps", "-q", "--filter", "label=com.docker.compose.project=mindset", "--filter", "is-task=false"]).split()
    if activos:
        raise ValueError("Detener primero el Compose de MindSet durante la ventana de cambio")
    montajes = ejecutar(["docker", "ps", "-q", "--filter", "volume=" + args.volumen]).split()
    for cid in montajes:
        contenedor = docker_json("inspect", cid)[0]
        propio = contenedor["Config"].get("Labels", {}).get("com.docker.swarm.service.name") == "mindset_postgres"
        if not propio and any(m.get("Name") == args.volumen and m.get("RW") for m in contenedor["Mounts"]):
            raise ValueError("Otro contenedor escribe en el volumen; no iniciar un segundo PostgreSQL")
    ejecutar(["docker", "stack", "deploy", "--resolve-image", "never", "-c", str(ROOT / "swarm.yaml"),
              "mindset"], entorno)
    print("Stack mindset enviado. Revisar convergencia y salud; este comando no acredita el arranque completo.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operacion", required=True)
    exportar = sub.add_parser("imagenes", help="Construir y exportar imagenes versionadas")
    exportar.add_argument("--tag", required=True)
    exportar.add_argument("--archivo", type=Path, required=True)
    exportar.add_argument("--sin-construir", action="store_true", help="Solo imagenes ya comprobadas")
    exportar.set_defaults(funcion=imagenes)
    importar = sub.add_parser("cargar", help="Cargar el archivo y comprobar SHA-256/IDs")
    importar.add_argument("--archivo", type=Path, required=True)
    importar.set_defaults(funcion=cargar)
    for operacion, funcion in (("validar", comprobar), ("desplegar", desplegar)):
        comando = sub.add_parser(operacion)
        comando.add_argument("--tag", required=True)
        comando.add_argument("--volumen", default="mindset_postgres_data")
        comando.add_argument("--diario-replicas", type=int, choices=(1, 2), default=1)
        if operacion == "desplegar":
            comando.add_argument("--respaldo", type=Path, required=True)
        comando.set_defaults(funcion=funcion)
    args = parser.parse_args()
    try:
        args.funcion(args)
    except (RuntimeError, ValueError, OSError, KeyError) as fallo:
        print("Error:", fallo, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
