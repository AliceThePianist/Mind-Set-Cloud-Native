"""Plan y configuracion aprobada de SQS/DLQ/Lambda y HTTP API existentes, sin borrados."""

import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import zipfile
from urllib.parse import urlsplit

from ci_cd import contexto_autorizado
from pipeline_aws import aws, AwsError

CONFIRMACION = "CONFIGURAR_CLOUD_MINDSET"


def ausente(servicio, operacion, codigos, *args):
    try:
        return aws(servicio, operacion, *args)
    except AwsError as error:
        # AccessDenied nunca significa recurso inexistente: no intentar crearlo.
        if error.codigo not in codigos:
            raise
        return None


def validar_config(config):
    if not re.fullmatch(r"i-[0-9a-f]{8,17}", config["manager_instance_id"]):
        raise ValueError("Configurar el ID real del manager")
    sqs, funcion, gateway = (config[k] for k in ("sqs", "lambda", "gateway"))
    for nombre in (sqs["origen"], sqs["dlq"], funcion["nombre"]):
        if not re.fullmatch(r"mindset-[A-Za-z0-9_-]{1,57}", nombre):
            raise ValueError("Usar nombres explicitos mindset-* de colas estandar y funcion")
    if sqs["origen"] == sqs["dlq"]:
        raise ValueError("La cola origen y DLQ deben ser distintas")
    if (not re.fullmatch(r"arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9_+=,.@/-]+", funcion["rol_arn"])
            or funcion["runtime"] not in ("python3.12", "python3.13", "python3.14")):
        raise ValueError("Rol existente o runtime Python invalido")
    for objeto, clave in ((sqs, "permitir_crear"), (funcion, "permitir_crear"),
                          (funcion, "activar_consumidor"), (gateway, "configurar")):
        if type(objeto[clave]) is not bool:
            raise ValueError("Las autorizaciones deben ser booleanos JSON")
    rutas = gateway["rutas"]
    if not re.fullmatch(r"[a-z0-9]+", gateway["api_id"]) or len(rutas) != 9:
        raise ValueError("Configurar HTTP API real y sus nueve rutas existentes")
    if len({r["route_key"] for r in rutas}) != 9:
        raise ValueError("Las nueve rutas deben ser distintas")
    for ruta in rutas:
        if (not re.fullmatch(r"(?:GET|POST|PUT|PATCH|DELETE|ANY) /api/(?:usuarios|diario|profesionales|citas)(?:/[A-Za-z0-9_{}+/-]+)?", ruta["route_key"])
                or ".." in ruta["route_key"] or not re.fullmatch(r"[a-z0-9]+", ruta["integration_id"])):
            raise ValueError("Ruta o integracion fuera de los endpoints publicos MindSet")
    return config


def plan(config):
    cuenta = aws("sts", "get-caller-identity")["Account"]
    region = os.environ["AWS_REGION"]
    if not re.fullmatch(r"[a-z]{2}-[a-z]+-[0-9]", region) or ":" + cuenta + ":" not in config["lambda"]["rol_arn"]:
        raise ValueError("Region o cuenta del rol no coinciden con el entorno")
    manager = aws("ec2", "describe-instances", "--instance-ids", config["manager_instance_id"])["Reservations"][0]["Instances"][0]
    if manager["State"]["Name"] != "running" or not manager.get("PublicIpAddress"):
        raise ValueError("El manager debe estar en ejecucion con IPv4 publica")
    g = config["gateway"]
    api = aws("apigatewayv2", "get-api", "--api-id", g["api_id"])
    stage = aws("apigatewayv2", "get-stage", "--api-id", g["api_id"], "--stage-name", g["stage"])
    rutas = aws("apigatewayv2", "get-routes", "--api-id", g["api_id"])["Items"]
    if api["ProtocolType"] != "HTTP" or {r["RouteKey"] for r in rutas} != {r["route_key"] for r in g["rutas"]}:
        raise ValueError("La API o sus nueve rutas no coinciden; no se crean ni eliminan rutas")
    if g["configurar"] and not stage.get("AutoDeploy"):
        raise ValueError("Para actualizar integraciones se requiere el stage con AutoDeploy ya habilitado")
    integraciones = {}
    for ruta in g["rutas"]:
        actual = next(r for r in rutas if r["RouteKey"] == ruta["route_key"])
        uri = urlsplit(ruta["uri"])
        if (actual.get("Target") != "integrations/" + ruta["integration_id"]
                or uri.scheme not in ("http", "https") or uri.hostname != manager["PublicIpAddress"]
                or uri.port not in (None, 80, 443) or uri.username or uri.password or uri.query or uri.fragment
                or ".." in uri.path or "%" in uri.path
                or not re.fullmatch(r"/?|/api/(?:usuarios|diario|profesionales|citas)(?:/[A-Za-z0-9_{}+/-]+)?", uri.path)):
            raise ValueError("Destino de ruta invalido; usar Nginx del manager y conservar el path publico")
        iid = ruta["integration_id"]
        if iid in integraciones and integraciones[iid]["deseada"] != ruta["uri"]:
            raise ValueError("Una integracion compartida no puede recibir destinos distintos")
        if iid not in integraciones:
            dato = aws("apigatewayv2", "get-integration", "--api-id", g["api_id"], "--integration-id", iid)
            if dato["IntegrationType"] != "HTTP_PROXY" or dato.get("ConnectionType", "INTERNET") != "INTERNET":
                raise ValueError("Solo se admite el proxy HTTP publico ya acordado")
            integraciones[iid] = {"actual": dato["IntegrationUri"], "deseada": ruta["uri"]}
    colas = {}
    for clave in ("dlq", "origen"):
        nombre = config["sqs"][clave]
        cola = ausente("sqs", "get-queue-url", {"AWS.SimpleQueueService.NonExistentQueue", "QueueDoesNotExist"}, "--queue-name", nombre)
        atributos = aws("sqs", "get-queue-attributes", "--queue-url", cola["QueueUrl"], "--attribute-names", "All")["Attributes"] if cola else {}
        arn = "arn:aws:sqs:" + region + ":" + cuenta + ":" + nombre
        if atributos and (atributos["QueueArn"] != arn or atributos.get("FifoQueue") == "true" or atributos.get("KmsMasterKeyId")):
            raise ValueError("Cola inesperada, FIFO o KMS personalizado; revisar sin sustituirla")
        colas[clave] = {"url": cola["QueueUrl"] if cola else None, "arn": arn, "atributos": atributos}
    redrive = json.loads(colas["origen"]["atributos"].get("RedrivePolicy", "{}"))
    if redrive and redrive.get("deadLetterTargetArn") != colas["dlq"]["arn"]:
        raise ValueError("La cola ya utiliza otra DLQ; requiere revision del operador")
    nombre = config["lambda"]["nombre"]
    funcion = ausente("lambda", "get-function-configuration", {"ResourceNotFoundException"}, "--function-name", nombre)
    arn_funcion = "arn:aws:lambda:" + region + ":" + cuenta + ":function:" + nombre
    if funcion and (funcion["Role"] != config["lambda"]["rol_arn"] or funcion.get("PackageType", "Zip") != "Zip"):
        raise ValueError("La funcion existente no coincide con el rol o paquete esperado")
    mappings = aws("lambda", "list-event-source-mappings", "--event-source-arn", colas["origen"]["arn"])["EventSourceMappings"]
    if len(mappings) > 1 or any(m["FunctionArn"] != arn_funcion or m.get("FilterCriteria") for m in mappings):
        raise ValueError("Consumidores o filtros inesperados; no competir con otro consumidor")
    grupos = aws("logs", "describe-log-groups", "--log-group-name-prefix", "/aws/lambda/" + nombre).get("logGroups", [])
    grupo_existe = any(g["logGroupName"] == "/aws/lambda/" + nombre for g in grupos)
    print("PLAN_CLOUD_VALIDADO: EC2 y nueve rutas existentes; SQS/DLQ/Lambda inspeccionadas sin mutaciones.")
    print("Colas ausentes:", sum(c["url"] is None for c in colas.values()), "; Lambda ausente:", funcion is None,
          "; cambios de URI propuestos:", sum(i["actual"] != i["deseada"] for i in integraciones.values()))
    return {"colas": colas, "funcion": funcion, "mappings": mappings, "integraciones": integraciones, "grupo_existe": grupo_existe}


def paquete_lambda():
    archivo = Path(__file__).resolve().parent.parent / "aws/lambda/citas_eventos/lambda_function.py"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zip_lambda:
        zip_lambda.writestr(zipfile.ZipInfo("lambda_function.py"), archivo.read_bytes())
    return buffer.getvalue()


def aplicar(config, estado):
    colas, funcion = estado["colas"], config["lambda"]
    if (any(c["url"] is None for c in colas.values()) and not config["sqs"]["permitir_crear"]
            or estado["funcion"] is None and not funcion["permitir_crear"]):
        raise ValueError("Faltan recursos y su creacion no fue autorizada en el manifiesto")
    # Nunca reducir retencion existente: hacerlo podria eliminar mensajes anteriores.
    for clave, retencion in (("dlq", 1209600), ("origen", 345600)):
        cola = colas[clave]
        atributos = {"MessageRetentionPeriod": str(max(retencion, int(cola["atributos"].get("MessageRetentionPeriod", 0)))),
                     "SqsManagedSseEnabled": "true"}
        if clave == "origen":
            atributos.update(VisibilityTimeout="180", ReceiveMessageWaitTimeSeconds="20",
                             RedrivePolicy=json.dumps({"deadLetterTargetArn": colas["dlq"]["arn"], "maxReceiveCount": "5"}))
        if cola["url"] is None:
            cola["url"] = aws("sqs", "create-queue", "--queue-name", config["sqs"][clave], "--attributes", json.dumps(atributos), "--tags", "Project=MindSet")["QueueUrl"]
            time.sleep(1)  # SQS requiere esperar antes de operar sobre una cola recien creada.
        else:
            aws("sqs", "set-queue-attributes", "--queue-url", cola["url"], "--attributes", json.dumps(atributos))
    grupo = "/aws/lambda/" + funcion["nombre"]
    if not estado["grupo_existe"]:
        aws("logs", "create-log-group", "--log-group-name", grupo)
        aws("logs", "put-retention-policy", "--log-group-name", grupo, "--retention-in-days", "7")
    paquete = paquete_lambda()
    campos = {"FunctionName": funcion["nombre"], "Runtime": funcion["runtime"], "Handler": "lambda_function.lambda_handler",
              "Timeout": 15, "MemorySize": 128, "LoggingConfig": {"LogFormat": "Text"}}
    with tempfile.TemporaryDirectory(prefix="mindset-lambda-") as temporal:
        ruta_zip = Path(temporal) / "lambda.zip"
        ruta_zip.write_bytes(paquete)
        binario = "fileb://" + str(ruta_zip)
        if estado["funcion"] is None:
            aws("lambda", "create-function", "--zip-file", binario, payload={**campos, "Role": funcion["rol_arn"]})
            aws("lambda", "wait", "function-active-v2", "--function-name", funcion["nombre"])
        else:
            # Conservar rol, variables y red existentes. No publicar configuraciones privadas en logs.
            aws("lambda", "update-function-configuration", payload={**campos, "RevisionId": estado["funcion"]["RevisionId"]})
            aws("lambda", "wait", "function-updated-v2", "--function-name", funcion["nombre"])
            if estado["funcion"].get("CodeSha256") != base64.b64encode(hashlib.sha256(paquete).digest()).decode("ascii"):
                actual = aws("lambda", "get-function-configuration", "--function-name", funcion["nombre"])
                aws("lambda", "update-function-code", "--zip-file", binario,
                    payload={"FunctionName": funcion["nombre"], "RevisionId": actual["RevisionId"]})
                aws("lambda", "wait", "function-updated-v2", "--function-name", funcion["nombre"])
    mapping = {"BatchSize": 10, "MaximumBatchingWindowInSeconds": 0, "FunctionResponseTypes": ["ReportBatchItemFailures"]}
    if not estado["mappings"]:
        aws("lambda", "create-event-source-mapping", payload={**mapping, "FunctionName": funcion["nombre"],
            "EventSourceArn": colas["origen"]["arn"], "Enabled": funcion["activar_consumidor"]})
    else:
        if funcion["activar_consumidor"]:
            mapping["Enabled"] = True
        aws("lambda", "update-event-source-mapping", payload={**mapping, "UUID": estado["mappings"][0]["UUID"]})
    if config["gateway"]["configurar"]:
        for iid, destinos in estado["integraciones"].items():
            if destinos["actual"] != destinos["deseada"]:
                aws("apigatewayv2", "update-integration", "--api-id", config["gateway"]["api_id"],
                    "--integration-id", iid, "--integration-uri", destinos["deseada"])
    print("CONFIGURACION_CLOUD_SOLICITADA: verificar convergencia del trigger, permisos y flujo real antes de acreditar IE5.")
    print("EC2, PostgreSQL y Nginx conservados; no se purgaron colas ni se confirmaron citas.")


def ejecutar(args):
    contexto_autorizado(os.environ)
    if args.modo == "aplicar" and args.confirmacion != CONFIRMACION:
        raise ValueError("Se requiere autorizacion literal CONFIGURAR_CLOUD_MINDSET")
    config = validar_config(json.loads(os.environ["MINDSET_CLOUD_CONFIG"]))
    estado = plan(config)
    if args.modo == "aplicar":
        aplicar(config, estado)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modo", choices=("plan", "aplicar"), default="plan")
    parser.add_argument("--confirmacion", default="")
    try:
        ejecutar(parser.parse_args())
    except (ValueError, RuntimeError, OSError, KeyError, IndexError) as fallo:
        print("Error:", fallo, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
