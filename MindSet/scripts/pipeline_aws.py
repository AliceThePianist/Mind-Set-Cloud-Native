"""AWS CLI para acceso SSH temporal y aprovisionamiento explicito de un worker nuevo."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

from ci_cd import contexto_autorizado


class AwsError(RuntimeError):
    def __init__(self, servicio, operacion, codigo):
        self.codigo = codigo
        super().__init__("AWS rechazo " + servicio + " " + operacion + " (" + codigo + "); revisar permisos y configuracion")


def aws(*argumentos, payload=None):
    comando = ["aws", *argumentos, "--output", "json", "--no-cli-pager"]
    if payload is not None:
        comando += ["--cli-input-json", json.dumps(payload)]
    p = subprocess.run(comando, capture_output=True, text=True)
    if p.returncode:
        codigo = re.search(r"\(([A-Za-z0-9.]+)\)", p.stderr)
        raise AwsError(argumentos[0], argumentos[1], codigo.group(1) if codigo else "CLIError")
    return json.loads(p.stdout) if p.stdout.strip() else {}


def requerido(nombre, patron):
    valor = os.environ.get(nombre, "")
    if not re.fullmatch(patron, valor):
        raise ValueError("Configurar correctamente " + nombre)
    return valor


def abrir_ssh():
    contexto_autorizado(os.environ)
    instancia_id = requerido("MANAGER_INSTANCE_ID", r"i-[0-9a-f]{8,17}")
    grupo = requerido("SSH_SECURITY_GROUP_ID", r"sg-[0-9a-f]{8,17}")
    instancia = aws("ec2", "describe-instances", "--instance-ids", instancia_id)["Reservations"][0]["Instances"][0]
    if instancia["State"]["Name"] != "running" or instancia.get("PublicIpAddress") != os.environ.get("EC2_HOST"):
        raise ValueError("El host no coincide con la instancia manager en ejecucion")
    if grupo not in {g["GroupId"] for g in instancia["SecurityGroups"]}:
        raise ValueError("El grupo SSH indicado no esta asociado al manager")
    with urllib.request.urlopen("https://checkip.amazonaws.com", timeout=10) as respuesta:
        direccion = ipaddress.ip_address(respuesta.read().decode().strip())
    if direccion.version != 4 or not direccion.is_global:
        raise ValueError("No se obtuvo la IPv4 publica del runner")
    permisos = [{"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22,
                 "IpRanges": [{"CidrIp": str(direccion) + "/32",
                               "Description": "mindset-ci-" + os.environ["GITHUB_RUN_ID"]}]}]
    reglas = aws("ec2", "authorize-security-group-ingress", "--group-id", grupo,
                 "--ip-permissions", json.dumps(permisos))["SecurityGroupRules"]
    regla = reglas[0]["SecurityGroupRuleId"]
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as archivo:
        archivo.write("regla_id=" + regla + "\n")
    print("Regla SSH temporal creada solo para la IPv4 de este runner.")


def cerrar_ssh():
    contexto_autorizado(os.environ)
    grupo = requerido("SSH_SECURITY_GROUP_ID", r"sg-[0-9a-f]{8,17}")
    regla = requerido("REGLA_ID", r"sgr-[0-9a-f]{8,17}")
    aws("ec2", "revoke-security-group-ingress", "--group-id", grupo, "--security-group-rule-ids", regla)
    print("Regla temporal eliminada; las reglas administrativas anteriores se conservaron.")


def solicitud_worker():
    identificador = requerido("WORKER_PROVISION_ID", r"[A-Za-z0-9][A-Za-z0-9-]{0,39}")
    ami_id = requerido("WORKER_AMI_ID", r"ami-[0-9a-f]{8,17}")
    subnet_id = requerido("WORKER_SUBNET_ID", r"subnet-[0-9a-f]{8,17}")
    grupos = os.environ.get("WORKER_SECURITY_GROUP_IDS", "").split(",")
    if not grupos or not all(re.fullmatch(r"sg-[0-9a-f]{8,17}", g) for g in grupos):
        raise ValueError("Configurar WORKER_SECURITY_GROUP_IDS separados por coma, sin espacios")
    clave = requerido("WORKER_KEY_NAME", r"[A-Za-z0-9_.-]{1,100}")
    tipo = os.environ.get("WORKER_INSTANCE_TYPE") or "t3.medium"
    if tipo not in ("t3.medium", "t3.large"):
        raise ValueError("Usar un tipo x86_64 permitido: t3.medium o t3.large")
    imagen = aws("ec2", "describe-images", "--owners", "amazon", "--image-ids", ami_id)["Images"][0]
    if (imagen["Architecture"] != "x86_64" or imagen["State"] != "available"
            or not imagen.get("Name", "").startswith("al2023-ami-")):
        raise ValueError("Seleccionar una AMI Amazon Linux 2023 x86_64 disponible")
    subnet = aws("ec2", "describe-subnets", "--subnet-ids", subnet_id)["Subnets"][0]
    grupos_info = aws("ec2", "describe-security-groups", "--group-ids", *grupos)["SecurityGroups"]
    if any(g["VpcId"] != subnet["VpcId"] for g in grupos_info):
        raise ValueError("Subnet y grupos deben pertenecer a la misma VPC")
    etiquetas = [{"Key": "Project", "Value": "MindSet"}, {"Key": "Role", "Value": "swarm-worker"},
                 {"Key": "ProvisionId", "Value": identificador}]
    return {
        "ImageId": ami_id, "InstanceType": tipo, "MinCount": 1, "MaxCount": 1,
        "KeyName": clave, "ClientToken": "mindset-worker-" + identificador,
        "DisableApiTermination": True, "InstanceInitiatedShutdownBehavior": "stop",
        "NetworkInterfaces": [{"DeviceIndex": 0, "AssociatePublicIpAddress": True,
                                "SubnetId": subnet_id, "Groups": grupos}],
        "BlockDeviceMappings": [{"DeviceName": imagen["RootDeviceName"], "Ebs": {
            "VolumeSize": 20, "VolumeType": "gp3", "Encrypted": True, "DeleteOnTermination": False}}],
        "MetadataOptions": {"HttpTokens": "required", "HttpPutResponseHopLimit": 2},
        "TagSpecifications": [{"ResourceType": r, "Tags": etiquetas} for r in ("instance", "volume")],
    }


def aprovisionar(args):
    contexto_autorizado(os.environ)
    if args.modo == "aplicar" and args.confirmacion != "APROVISIONAR_WORKER_MINDSET":
        raise ValueError("La creacion requiere la confirmacion explicita de aprovisionamiento")
    if os.environ.get("WORKER_EXISTENTE_ID"):
        nodo_id = requerido("WORKER_EXISTENTE_ID", r"i-[0-9a-f]{8,17}")
        nodo = aws("ec2", "describe-instances", "--instance-ids", nodo_id)["Reservations"][0]["Instances"][0]
        if nodo["State"]["Name"] != "running":
            raise ValueError("El worker manual existente debe estar en ejecucion")
        print("WORKER_MANUAL_VALIDADO: no se aprovisiono infraestructura ni se modifico el nodo.")
        return
    solicitud = solicitud_worker()
    identificador = os.environ["WORKER_PROVISION_ID"]
    reservas = aws("ec2", "describe-instances", "--filters",
                   "Name=tag:Project,Values=MindSet", "Name=tag:Role,Values=swarm-worker",
                   "Name=tag:ProvisionId,Values=" + identificador)["Reservations"]
    existentes = [i for r in reservas for i in r["Instances"]]
    if existentes:
        if len(existentes) != 1 or existentes[0]["State"]["Name"] not in ("running", "pending", "stopped", "stopping"):
            raise ValueError("Estado de aprovisionamiento ambiguo; no se crea ni reemplaza otro nodo")
        print("WORKER_EXISTENTE_VERIFICADO instancia=" + existentes[0]["InstanceId"])
        print("No se creo infraestructura nueva en esta ejecucion.")
        return
    if args.modo == "plan":
        print("PLAN_VALIDADO: se crearia un worker nuevo; no se aprovisiono ningun recurso.")
        print("Tipo=" + solicitud["InstanceType"] + "; volumen nuevo cifrado y conservado al terminar.")
        return
    # RunInstances en AWS CLI codifica UserData: entregarlo como texto, sin doble Base64.
    solicitud["UserData"] = (Path(__file__).resolve().parent.parent / "infra/worker-user-data.sh").read_text(encoding="utf-8")
    resultado = aws("ec2", "run-instances", payload=solicitud)
    instancia_id = resultado["Instances"][0]["InstanceId"]
    print("WORKER_CREACION_SOLICITADA instancia=" + instancia_id, flush=True)
    aws("ec2", "wait", "instance-status-ok", "--instance-ids", instancia_id)
    print("WORKER_APROVISIONADO instancia=" + instancia_id)
    print("Checks EC2 correctos; verificar cloud-init/Docker y unirlo manualmente a Swarm.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operacion", required=True)
    sub.add_parser("abrir-ssh")
    sub.add_parser("cerrar-ssh")
    provision = sub.add_parser("aprovisionar")
    provision.add_argument("--modo", choices=("plan", "aplicar"), default="plan")
    provision.add_argument("--confirmacion", default="")
    args = parser.parse_args()
    try:
        if args.operacion == "abrir-ssh":
            abrir_ssh()
        elif args.operacion == "cerrar-ssh":
            cerrar_ssh()
        else:
            aprovisionar(args)
    except (ValueError, RuntimeError, OSError, KeyError, IndexError) as fallo:
        print("Error:", fallo, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
